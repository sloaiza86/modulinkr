"""Comprueba permisos, configuración y entrega SMTP con un receptor local."""
from contextlib import nullcontext
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import secrets
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote
from uuid import uuid4

from fastapi.testclient import TestClient

from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from smtp_fixture import smtp_sink
from test_security import CertificateFactory, LocalIssuer, NoDatabase


GATEWAY = '112233445566'
OTHER_GATEWAY = '112233445599'
PATH = '/api/v1/smtp'


class SmtpSettingsTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.factory = CertificateFactory()
        root = self.directory / 'root.pem'
        root.write_text(self.factory.root())
        self.settings = Settings(str(self.directory / 'registry.sqlite'), 'fixture-proxy-' * 4, ca_root=str(root))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.management = Mock()
        self.management.store.connection.side_effect = lambda: nullcontext(None)
        self.management.actor.return_value = {'user': {'id': 'fixture-admin'}}
        self.app = create_app(self.settings, NoDatabase(), self.registry, LocalIssuer(self.factory),
                              user_management=self.management)
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.headers = self.gateway_headers(GATEWAY)
        self.password = secrets.token_urlsafe(16)
        self.configuration = dict(revision=0, host='smtp.example.invalid', port=587, security='starttls',
                                  sender_address='sender@example.invalid', sender_name='ModuLinkr', username='sender')
        self.test_request = dict(revision=1, recipient='recipient@example.invalid', request_id=uuid4().hex)

    def gateway_headers(self, uid, deployment=None):
        certificate = self.factory.identity(uid, 'gateway_api')
        self.registry.register(certificate, uid, deployment or uid, 'gateway_api')
        return {'x-modulinkr-proxy-key': self.settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                'x-modulinkr-client-cert': quote(certificate), 'authorization': 'Bearer fixture'}

    def save(self, **changes):
        return self.client.post(PATH, headers=self.headers, json=self.configuration | changes)

    def send(self, **changes):
        return self.client.post(PATH + '/test', headers=self.headers, json=self.test_request | changes)

    def get(self):
        return self.client.get(PATH, headers=self.headers)

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {'error': {'code': code}})

    def local_smtp(self, security='starttls', *, trust=True, **options):
        directory = self.directory / uuid4().hex
        directory.mkdir()
        sink = self.enterContext(smtp_sink(directory, security, **options))
        if trust:
            self.enterContext(patch.dict(os.environ, {'SSL_CERT_FILE': str(sink.root_certificate)}))
        return sink

    def configure_sink(self, sink, security='starttls', **changes):
        response = self.save(host=sink.hostname, port=sink.port, security=security,
                             **(dict(username=sink.username, password=sink.password) | changes))
        self.assertEqual(response.status_code, 200, response.text)

    def test_unconfigured_read_is_side_effect_free_and_admin_only(self):
        self.assertEqual(self.get().json(), dict(revision=0, state='unconfigured', settings=dict(
            host='', port=587, security='starttls', sender_address='', sender_name='', username='',
            password_configured=False)))
        self.assertFalse((self.directory / 'smtp.sqlite').exists())
        self.management.actor.assert_called_with('fixture', unittest.mock.ANY, None, admin=True)
        self.headers.pop('authorization')
        self.assert_error(self.get(), 401, 'user_identity_required')
        self.headers['authorization'] = 'Bearer fixture'
        self.management.actor.side_effect = ApiError(403, 'user_administration_required')
        self.assert_error(self.get(), 403, 'user_administration_required')
        self.assert_error(self.save(password=self.password), 403, 'user_administration_required')
        self.assert_error(self.send(), 403, 'user_administration_required')
        self.assertFalse((self.directory / 'smtp.sqlite').exists())

    def test_mtls_and_own_deployment_required(self):
        self.assert_error(self.client.get(PATH), 401, 'proxy_identity_required')
        self.headers = self.gateway_headers(OTHER_GATEWAY, GATEWAY)
        self.assert_error(self.get(), 403, 'permission_denied')
        self.management.actor.assert_not_called()

    def test_save_preserves_password_only_for_same_relay_and_authentication(self):
        self.assert_error(self.save(), 400, 'smtp_password_required')
        response = self.save(password=self.password)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.get().json(), response.json())
        self.assertNotIn(self.password, response.text)
        self.assertNotIn('password', response.json()['settings'])
        self.assertTrue(response.json()['settings']['password_configured'])
        self.assertEqual(stat.S_IMODE((self.directory / 'smtp.sqlite').stat().st_mode), 0o600)
        self.assert_error(self.save(password='fixture-new'), 409, 'smtp_revision_conflict')
        for change in ({'host': 'new.example.invalid'}, {'port': 465}, {'security': 'tls'}, {'username': 'other'}):
            self.assert_error(self.save(revision=1, **change), 400, 'smtp_password_required')
        self.assertEqual(self.app.state.smtp_store.load(GATEWAY)[1].password, self.password)
        self.assertEqual(self.save(revision=1, sender_name='Nuevo nombre', password='').json()['revision'], 2)
        self.assertEqual(self.app.state.smtp_store.load(GATEWAY)[1].password, self.password)
        result = self.save(revision=2, username='').json()
        self.assertEqual(result['revision'], 3)
        self.assertFalse(result['settings']['password_configured'])
        self.assertEqual(self.app.state.smtp_store.load(GATEWAY)[1].password, '')

    def test_deployments_have_independent_revisions_and_inventories(self):
        self.assertEqual(self.save(password=self.password).json()['revision'], 1)
        self.headers = self.gateway_headers(OTHER_GATEWAY)
        self.assertEqual(self.get().json()['revision'], 0)
        self.assertEqual(self.save(username='', sender_address='another@example.invalid').json()['revision'], 1)
        self.assertEqual(self.app.state.smtp_store.load(GATEWAY)[1].sender_address, self.configuration['sender_address'])

    def test_request_validation_does_not_expose_password_or_change_settings(self):
        invalid = self.save(host='https://not-a-host.invalid/x', password=self.password)
        self.assert_error(invalid, 422, 'request_invalid')
        self.assertNotIn(self.password, invalid.text)
        self.assert_error(self.save(sender_address='sender@example.invalid\r\nBcc: copy@example.invalid', password=self.password),
                          422, 'request_invalid')
        self.assert_error(self.send(revision=0, recipient='receiver: bad'), 422, 'request_invalid')
        self.assert_error(self.send(revision=0), 409, 'smtp_not_configured')
        self.assertEqual(self.get().json()['state'], 'unconfigured')

    def test_starttls_authentication_and_delivery_are_replayed_without_resend(self):
        sink = self.local_smtp()
        self.configure_sink(sink)
        self.assert_error(self.send(revision=0), 409, 'smtp_revision_conflict')
        result = self.send()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {'state': 'accepted'})
        self.assertEqual(self.send().json(), result.json())
        self.assert_error(self.send(recipient='another@example.invalid'), 409, 'smtp_test_conflict')
        self.assert_error(self.send(request_id=uuid4().hex), 429, 'smtp_test_rate_limited')
        self.assertEqual(sink.authenticated, [True])
        self.assertEqual(len(sink.messages), 1)
        message = sink.messages[0]
        self.assertTrue(message['secured'])
        self.assertEqual(message['sender'], self.configuration['sender_address'])
        self.assertEqual(message['recipient'], self.test_request['recipient'])
        parsed = BytesParser(policy=policy.default).parsebytes(message['data'])
        self.assertEqual(parsed['Subject'], 'Correo de prueba de ModuLinkr')
        self.assertNotIn(sink.password, parsed.get_content())

    def test_implicit_tls_without_authentication(self):
        sink = self.local_smtp('tls', require_auth=False)
        self.configure_sink(sink, 'tls', username='', password='')
        self.assertEqual(self.send().json(), {'state': 'accepted'})
        self.assertEqual(len(sink.messages), 1)
        self.assertTrue(sink.messages[0]['secured'])
        self.assertFalse(sink.messages[0]['authenticated'])
        self.assertFalse(sink.authenticated)

    def test_untrusted_ca_does_not_send_authentication_or_message(self):
        sink = self.local_smtp(trust=False)
        self.configure_sink(sink)
        self.assert_error(self.send(), 502, 'smtp_tls_failed')
        self.assertFalse(sink.authenticated or sink.messages)

    def test_authentication_rejection_is_stable_and_secret_free(self):
        sink = self.local_smtp()
        self.configure_sink(sink, password=self.password)
        first = self.send()
        self.assert_error(first, 502, 'smtp_auth_failed')
        self.assertNotIn(self.password, first.text)
        self.assert_error(self.send(), 502, 'smtp_auth_failed')
        self.assertEqual(sink.authenticated, [False])
        self.assertFalse(sink.messages)

    def test_recipient_rejection_does_not_send_content(self):
        sink = self.local_smtp(reject_recipient=True)
        self.configure_sink(sink)
        self.assert_error(self.send(), 502, 'smtp_recipient_rejected')
        self.assertFalse(sink.messages)

    def test_explicit_data_rejection_is_distinct_from_ambiguous_disconnect(self):
        sink = self.local_smtp(reject_data=True)
        self.configure_sink(sink)
        self.assert_error(self.send(), 502, 'smtp_delivery_rejected')
        self.assertFalse(sink.messages)

    def test_ambiguous_disconnect_after_data_never_replays_delivery(self):
        sink = self.local_smtp(disconnect_after_data=True)
        self.configure_sink(sink)
        self.assert_error(self.send(), 502, 'smtp_test_unconfirmed')
        self.assert_error(self.send(), 502, 'smtp_test_unconfirmed')
        self.assertEqual(len(sink.messages), 1)

    def test_rejects_unprotected_database_before_read_or_write(self):
        path = self.directory / 'smtp.sqlite'
        path.touch(mode=0o644)
        path.chmod(0o644)
        self.assert_error(self.get(), 503, 'smtp_store_unavailable')
        self.assert_error(self.save(password=self.password), 503, 'smtp_store_unavailable')
        self.assertEqual(path.read_bytes(), b'')
