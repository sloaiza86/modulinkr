"""Comprueba la entrega local de correos de identidad con permiso de un solo uso."""
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identity_mail import MAIL_HEADER, MAIL_PATH, MAX_BODY_BYTES
from api.identities import IdentityRegistry
from api.smtp_settings import SmtpInput
from api.user_provider import ManagementSettings
from smtp_fixture import smtp_sink
from test_security import CertificateFactory, LocalIssuer, NoDatabase


DEPLOYMENT = '112233445566'
OTHER_DEPLOYMENT = '112233445577'
MESSAGE = dict(recipient='fixture@example.invalid', subject='Verifica tu correo',
               text='Contenido de prueba', html='<p>Contenido de prueba</p>')


class IdentityMailTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        factory = CertificateFactory()
        root = self.directory / 'root.pem'
        root.write_text(factory.root())
        management = self.directory / 'user-management.json'
        management.touch(mode=0o600)
        settings = Settings(str(self.directory / 'registry.sqlite'), secrets.token_urlsafe(40), ca_root=str(root),
                            user_management_config=str(management))
        registry = IdentityRegistry(settings.registry_path)
        with patch.object(ManagementSettings, 'load', return_value=SimpleNamespace(store_path=self.directory / 'users.sqlite')), \
                patch('api.app.KeycloakManagement'):
            self.app = create_app(settings, NoDatabase(), registry, LocalIssuer(factory))
        self.relay = self.app.state.identity_mail
        self.client = self.enterContext(TestClient(self.app, client=('127.0.0.1', 50000), follow_redirects=False))

    def configure(self, deployment=DEPLOYMENT, **changes):
        values = dict(revision=0, host='127.0.0.1', port=465, security='tls',
                      sender_address='sender@example.invalid', sender_name='ModuLinkr', username='')
        return self.app.state.smtp_store.save(deployment, SmtpInput(**(values | changes)))[1]

    def deliver(self, nonce, **changes):
        return self.client.post(MAIL_PATH, headers={MAIL_HEADER: nonce}, json=MESSAGE | changes)

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {'error': {'code': code}})

    def test_wrong_or_missing_nonce_denied_without_creating_smtp_configuration(self):
        self.assertFalse(self.relay.available(DEPLOYMENT))
        with self.assertRaises(ApiError) as rejected:
            with self.relay.reserve(DEPLOYMENT, MESSAGE['recipient']):
                self.fail('reserve unexpectedly succeeded')
        self.assertEqual(rejected.exception.detail, 'user_email_unavailable')
        with patch('api.identity_mail.send_mail') as send:
            self.assert_error(self.client.post(MAIL_PATH, json=MESSAGE), 404, 'identity_mail_unavailable')
            self.assert_error(self.deliver(secrets.token_hex(32)), 404, 'identity_mail_unavailable')
            self.assert_error(self.deliver('malformed'), 404, 'identity_mail_unavailable')
            send.assert_not_called()
        self.assertFalse((self.directory / 'smtp.sqlite').exists())
        self.assert_error(self.client.get(MAIL_PATH), 401, 'proxy_identity_required')
        self.assert_error(self.client.post('/api/v1/internal/identity-mail', json=MESSAGE), 401, 'proxy_identity_required')

    def test_requires_exactly_one_nonce_and_loopback_peer(self):
        configuration = self.configure()
        with patch('api.identity_mail.send_mail') as send, self.relay.reserve(DEPLOYMENT, MESSAGE['recipient']) as nonce:
            headers = [(MAIL_HEADER, nonce), (MAIL_HEADER, nonce)]
            self.assert_error(self.client.post(MAIL_PATH, headers=headers, json=MESSAGE), 404, 'identity_mail_unavailable')
            with TestClient(self.app, client=('192.0.2.1', 50000)) as remote:
                spoofed = {MAIL_HEADER: nonce, 'x-forwarded-for': '127.0.0.1'}
                self.assert_error(remote.post(MAIL_PATH, headers=spoofed, json=MESSAGE), 404, 'identity_mail_unavailable')
            send.assert_not_called()
            accepted = self.deliver(nonce)
            self.assertEqual((accepted.status_code, accepted.content), (204, b''))
            self.assert_error(self.deliver(nonce), 404, 'identity_mail_unavailable')
        self.assert_error(self.deliver(nonce), 404, 'identity_mail_unavailable')
        send.assert_called_once_with(configuration, MESSAGE['recipient'], MESSAGE['subject'],
                                     MESSAGE['text'], html=MESSAGE['html'])

    def test_recipient_mismatch_consumes_nonce_without_sending(self):
        self.configure()
        with patch('api.identity_mail.send_mail') as send, self.assertRaises(ApiError) as rejected:
            with self.relay.reserve(DEPLOYMENT, MESSAGE['recipient']) as nonce:
                response = self.deliver(nonce, recipient='other@example.invalid')
                self.assert_error(response, 502, 'user_email_delivery_failed')
                for value in (nonce, MESSAGE['recipient'], MESSAGE['text'], 'other@example.invalid'):
                    self.assertNotIn(value, response.text)
                self.assert_error(self.deliver(nonce), 404, 'identity_mail_unavailable')
        self.assertEqual(rejected.exception.detail, 'user_email_delivery_failed')
        send.assert_not_called()

    def test_expired_grant_and_large_message_do_not_send(self):
        self.configure()
        with patch('api.identity_mail.send_mail') as send:
            for expired in (False, True):
                with self.assertRaises(ApiError):
                    with self.relay.reserve(DEPLOYMENT, MESSAGE['recipient']) as nonce:
                        if expired:
                            self.relay.pending[nonce].expires = -1
                            self.assert_error(self.deliver(nonce), 404, 'identity_mail_unavailable')
                        else:
                            too_large = self.deliver(nonce, html='a' * MAX_BODY_BYTES)
                            self.assert_error(too_large, 413, 'identity_mail_message_too_large')
                            self.assert_error(self.deliver(nonce), 404, 'identity_mail_unavailable')
            send.assert_not_called()

    def test_sends_text_and_html_only_with_scoped_smtp_configuration(self):
        pool = self.directory / 'sink'
        pool.mkdir()
        with smtp_sink(pool, 'tls') as sink, patch.dict(os.environ, {'SSL_CERT_FILE': str(sink.root_certificate)}):
            options = dict(port=sink.port, username=sink.username, password=sink.password)
            self.configure(OTHER_DEPLOYMENT, sender_address='other-deployment@example.invalid', **options)
            self.assertFalse(self.relay.available(DEPLOYMENT))
            self.configure(DEPLOYMENT, sender_address='selected-deployment@example.invalid', **options)
            with self.relay.reserve(DEPLOYMENT, MESSAGE['recipient']) as nonce:
                response = self.deliver(nonce)
                self.assertEqual((response.status_code, response.content), (204, b''))
                self.assert_error(self.deliver(nonce), 404, 'identity_mail_unavailable')
            self.assertEqual(len(sink.messages), 1)
            delivery = sink.messages[0]
            self.assertTrue(delivery['secured'] and delivery['authenticated'])
            self.assertEqual(delivery['sender'], 'selected-deployment@example.invalid')
            self.assertEqual(delivery['recipient'], MESSAGE['recipient'])
            mail = BytesParser(policy=policy.default).parsebytes(delivery['data'])
            self.assertEqual(mail.get_content_type(), 'multipart/alternative')
            self.assertEqual(mail['subject'], MESSAGE['subject'])
            self.assertEqual(mail.get_body(preferencelist=('plain',)).get_content().strip(), MESSAGE['text'])
            self.assertEqual(mail.get_body(preferencelist=('html',)).get_content().strip(), MESSAGE['html'])


if __name__ == '__main__':
    unittest.main()
