"""Comprueba el alcance de las reglas, episodios y destinatarios de correo."""
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import quote

from fastapi.testclient import TestClient

from api.alarm_routes import AlarmRecipients
from api.alarm_store import AlarmObservation
from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.user_management import UserManagement
from api.user_policy import ADMIN_ROLE, FACTOR_ROLE, USER_ROLE
from api.user_store import UserStore
from test_security import CertificateFactory, LocalIssuer, NoDatabase


GATEWAY = '112233445566'
OTHER = '112233445599'
NODE = 'aabbccddeeff'
ADMIN = 'fixture-admin'
RECIPIENT = 'fixture-operator'
ADDRESS = 'operator@example.invalid'
BASE = '/api/v1/alarms'


class ApiLoggingTests(unittest.TestCase):
    def test_uvicorn_emits_administrative_events_once_without_debug_details(self):
        # Se aísla la configuración de los registros del proceso que ejecuta las pruebas.
        script = """
import sys
import uvicorn
sys.path.insert(0, 'api/tests')
uvicorn.Config('api.app:create_app', factory=True, access_log=False, proxy_headers=False)
from test_alarm_routes import AlarmRoutesTests
from api.external_mcp import LOG
fixture = AlarmRoutesTests()
try:
    fixture.setUp()
    LOG.info('event=administrative_test')
    LOG.debug('event=debug_test')
finally:
    fixture.doCleanups()
"""
        output = subprocess.run([sys.executable, '-B', '-c', script], cwd=Path(__file__).resolve().parents[2],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(output.returncode, 0, output.stderr)
        logs = output.stdout + output.stderr
        self.assertEqual(logs.count('event=administrative_test'), 1)
        self.assertNotIn('event=debug_test', logs)


class AlarmRoutesTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        factory = CertificateFactory()
        authority = self.directory / 'root.pem'
        authority.write_text(factory.root())
        settings = Settings(str(self.directory / 'registry.sqlite'), 'fixture-proxy-' * 4, ca_root=str(authority))
        self.registry = IdentityRegistry(settings.registry_path)
        self.users = {
            ADMIN: self.user(ADMIN, 'operator-admin@example.invalid'),
            RECIPIENT: self.user(RECIPIENT, ADDRESS),
            'unverified': self.user('unverified', 'unverified@example.invalid', emailVerified=False),
            'disabled': self.user('disabled', 'disabled@example.invalid', enabled=False),
            'unmanaged': self.user('unmanaged', 'unmanaged@example.invalid'),
            'reader-denied': self.user('reader-denied', 'reader-denied@example.invalid'),
            'service': self.user('service', 'service@example.invalid', serviceAccountClientId='fixture-agent'),
        }
        provider = self.provider = Mock()
        provider.settings.gateway_clients = {'main': {'deployment_id': GATEWAY}}
        provider.call.side_effect = self.lookup
        provider.user_path.side_effect = lambda user: '/users/' + user
        provider.users.side_effect = lambda: list(self.users.values())
        provider.roles.side_effect = lambda user: ({ADMIN_ROLE, USER_ROLE, FACTOR_ROLE} if user == ADMIN else
                                                   set() if user == 'unmanaged' else {USER_ROLE})
        provider.verify.side_effect = self.verify
        provider.sessions.return_value = [{'id': 'fixture-session'}]
        accounts = UserStore(self.directory / 'users.sqlite')
        with accounts.connection(write=True) as conn:
            account = accounts.metadata(conn, 'reader-denied')
            accounts.save(conn, 'reader-denied', dict(account, overrides={'readings.view': 'deny'}))
        service = UserManagement(provider, accounts)
        self.app = create_app(settings, NoDatabase(), self.registry, LocalIssuer(factory), user_management=service)
        self.app.state.alarm_sources = Mock()
        self.app.state.alarm_sources.choices.return_value = {
            'nodes': [{'device_uid': NODE, 'origin': 'lora', 'name': 'Nodo 1'}],
            'channels': [{'device_uid': NODE, 'channel_id': 17, 'read_id': 1, 'name': 'Temperatura', 'unit': '°C'}],
            'components': ['gateway_radio'], 'certificates': ['gateway_api'],
            'resources': ['server_memory', 'gateway_cpu'],
        }
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.headers = {}
        for uid in (GATEWAY, OTHER):
            certificate = factory.identity(uid, 'gateway_api')
            self.registry.register(certificate, uid, uid, 'gateway_api')
            self.headers[uid] = {'x-modulinkr-proxy-key': settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                                 'x-modulinkr-client-cert': quote(certificate), 'authorization': 'Bearer fixture-admin'}

    @staticmethod
    def user(subject, email, **overrides):
        return dict(id=subject, username=subject, firstName='Cuenta ' + subject, enabled=True, email=email,
                    emailVerified=True) | overrides

    def lookup(self, path):
        user = self.users.get(path.rsplit('/', 1)[-1])
        if user is None:
            raise ApiError(404, 'user_record_missing')
        return user

    @staticmethod
    def verify(bearer, principal):
        if bearer not in (ADMIN, RECIPIENT):
            raise ApiError(401, 'user_identity_invalid')
        return {'sub': bearer, 'sid': 'fixture-session'}

    @staticmethod
    def rule(**overrides):
        return dict(name='Temperatura máxima', recipient_ids=[RECIPIENT],
                    condition={'kind': 'measurement_high', 'device_uid': NODE, 'channel_id': 17, 'threshold': 60}) | overrides

    def post(self, **overrides):
        return self.client.post(BASE + '/rules', headers=self.headers[GATEWAY], json=self.rule(**overrides))

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {'error': {'code': code}})

    def test_requires_gateway_identity_and_alarm_management(self):
        self.assert_error(self.client.get(BASE), 401, 'proxy_identity_required')
        no_user = {key: value for key, value in self.headers[GATEWAY].items() if key != 'authorization'}
        self.assert_error(self.client.get(BASE, headers=no_user), 401, 'user_identity_required')
        viewer = self.headers[GATEWAY] | {'authorization': 'Bearer fixture-operator'}
        options = self.client.get(BASE + '/options', headers=viewer)
        self.assertEqual(options.status_code, 200)
        self.assertFalse(any(options.json().values()))
        self.assert_error(self.client.post(BASE + '/rules', headers=viewer, json=self.rule()), 403,
                          'user_operation_forbidden')
        self.app.state.alarm_sources.choices.assert_called_once_with(GATEWAY)

    def test_resource_thresholds_are_scoped_to_administrators_and_current_resources(self):
        condition = dict(kind='resource_high', component='server_memory', threshold=87.5, hysteresis=2)
        viewer = self.headers[GATEWAY] | {'authorization': 'Bearer fixture-operator'}
        self.assert_error(self.client.post(BASE + '/rules', headers=viewer, json=self.rule(condition=condition)),
                          403, 'user_operation_forbidden')
        for invalid in (dict(threshold=-1), dict(threshold=100), dict(hysteresis=90), dict(after_seconds=1)):
            self.assert_error(self.post(condition=condition | invalid), 422, 'request_invalid')
        for component in ('gateway_radio', 'gateway_memory', 'unknown'):
            self.assertEqual(self.post(condition=dict(condition, component=component)).status_code, 409)
        self.assertEqual(self.post(condition=dict(kind='infrastructure_failure', component='gateway_cpu')).status_code, 409)
        self.assertEqual(self.post(condition=condition, pending_seconds=90).json()['condition'], condition)
        draft = dict(name='Memoria', condition=condition, notify_recovery=True)
        self.app.state.alarm_sources.notification_target.return_value = {}
        preview = self.client.post(BASE + '/preview', headers=self.headers[GATEWAY], json=draft)
        for message in preview.json().values():
            self.assertIn('87,5 %', message['body'])
            self.assertIn('Memoria del Servidor', message['body'])

    def test_rule_changes_identify_actor_and_rule_without_contact_details(self):
        with self.assertLogs('modulinkr.api', level='INFO') as records:
            created = self.post().json()
            key = dict(id=created['id'], revision=created['revision'])
            removed = self.client.post(BASE + '/rules/remove', headers=self.headers[GATEWAY], json=key)
            self.assertEqual(removed.status_code, 200)
        actions = [line for line in records.output if created['id'] in line]
        self.assertEqual(len(actions), 2)
        for line in actions:
            self.assertIn('actor=' + ADMIN, line)
            self.assertIn('deployment=' + GATEWAY, line)
            self.assertNotIn(ADDRESS, line)
            self.assertNotIn('Bearer', line)

    def test_remove_requires_an_administrator_and_the_current_revision(self):
        rule = self.post().json()
        key = dict(id=rule['id'], revision=rule['revision'])
        path = BASE + '/rules/remove'
        headers = self.headers[GATEWAY]
        viewer = headers | {'authorization': 'Bearer fixture-operator'}
        self.assertEqual(self.client.post(path, headers=viewer, json=key).status_code,403)
        self.assertEqual(self.client.post(path, headers=headers, json=key | dict(revision=2)).status_code,409)
        self.assertEqual(self.client.post(path, headers=headers, json=key).json(),dict(id=key['id'],removed=True))
        self.assertEqual(self.client.get(BASE, headers=headers).json()['rules'],[])
        self.assertEqual(self.client.post(path, headers=headers, json=key).status_code,404)

    def test_options_never_expose_email_and_require_one_deployment_binding(self):
        response = self.client.get(BASE + '/options', headers=self.headers[GATEWAY])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual({r['id'] for r in response.json()['recipients']}, {ADMIN, RECIPIENT})
        self.assertNotIn('@example.invalid', response.text)
        recipients = AlarmRecipients(self.app.state.user_management)
        self.assertEqual(recipients.resolve(GATEWAY, RECIPIENT), ADDRESS)
        self.assertIsNone(recipients.resolve(OTHER, RECIPIENT))
        self.assertIsNone(recipients.resolve(GATEWAY, 'deleted-account'))
        self.provider.settings.gateway_clients['other'] = {'deployment_id': OTHER}
        self.assertEqual(recipients.choices(GATEWAY), [])
        self.assertIsNone(recipients.resolve(GATEWAY, RECIPIENT))

    def test_rule_validation_rejects_non_finite_conditions_stale_bindings_and_addresses(self):
        condition = self.rule()['condition']
        for changes in ({'threshold': '61'}, {'threshold': True}, {'hysteresis': -1}, {'after_seconds': 60},
                        {'threshold': -1.7e308, 'hysteresis': 1.7e308},
                        {'channel_id': 0}, {'component': 'gateway_radio'}):
            with self.subTest(changes=changes):
                self.assert_error(self.post(condition=condition | changes), 422, 'request_invalid')
        self.assert_error(self.post(condition=condition | {'device_uid': '001122334455'}), 409,
                          'alarm_source_unavailable')
        self.assert_error(self.post(recipient_ids=[RECIPIENT, RECIPIENT]), 422, 'request_invalid')
        self.assert_error(self.post(recipient_ids=[ADDRESS]), 422, 'request_invalid')
        self.assert_error(self.post(recipient_ids=['unverified']), 409, 'alarm_recipient_unavailable')
        self.assert_error(self.post(name='   '), 422, 'request_invalid')
        self.assertFalse(self.app.state.alarm_store.path.exists())

    def test_preview_renders_draft_for_the_administrator_without_saving_or_using_smtp(self):
        path = BASE + '/preview'
        condition = self.rule()['condition']
        draft = dict(name='Alarma de la sala', condition=condition, notify_recovery=True)
        viewer = self.headers[GATEWAY] | {'authorization': 'Bearer fixture-operator'}
        self.assert_error(self.client.post(path, json=draft), 401, 'proxy_identity_required')
        self.assert_error(self.client.post(path, headers=viewer, json=draft), 403, 'user_operation_forbidden')
        target = self.app.state.alarm_sources.notification_target
        target.return_value = dict(origin=2, node='Sala técnica', reading='Temperatura', unit='°C')
        with patch('api.alarm_routes.time') as clock, patch.object(self.app.state.smtp_store, 'load') as smtp:
            clock.time.return_value = 1767225660
            response = self.client.post(path, headers=self.headers[GATEWAY], json=draft)
            smtp.assert_not_called()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        target.assert_called_once_with(GATEWAY, condition | {'hysteresis': 0})
        messages = response.json()
        self.assertEqual(messages['opened']['subject'], 'Alarma activa en ModuLinkr')
        self.assertEqual(messages['recovered']['subject'], 'Alarma resuelta en ModuLinkr')
        for message in messages.values():
            self.assertIn('Alarma de la sala', message['body'])
            self.assertIn('Nodo: Sala técnica (nodo 2)', message['body'])
            self.assertIn('Lectura: Temperatura', message['body'])
            self.assertIn('Umbral: 60 °C', message['body'])
            self.assertIn('01/01/2026 a las 00:01 UTC', message['body'])
            self.assertIn('Referencia DEMO-001', message['body'])
        self.assertFalse(self.app.state.alarm_store.path.exists())
        self.assertFalse(self.app.state.smtp_store.path.exists())

    def test_preview_checks_the_source_and_only_renders_recovery_when_selected(self):
        path = BASE + '/preview'
        headers = self.headers[GATEWAY]
        condition = self.rule()['condition']
        draft = dict(name='Temperatura máxima', condition=condition, notify_recovery=False)
        self.assert_error(self.client.post(path, headers=headers, json=draft | {'recipient_ids': [RECIPIENT]}),
                          422, 'request_invalid')
        self.assert_error(self.client.post(path, headers=headers, json=draft | {'name': '  '}),
                          422, 'request_invalid')
        self.assert_error(self.client.post(path, headers=headers, json=draft | {'condition': condition | {'channel_id': 18}}),
                          409, 'alarm_source_unavailable')
        sources = self.app.state.alarm_sources
        sources.notification_target.assert_not_called()
        sources.notification_target.return_value = dict(origin=2, node='Sala técnica', reading='Temperatura', unit='°C')
        response = self.client.post(path, headers=headers, json=draft)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()['recovered'])

    def test_revision_and_disabling_existing_rule_after_recipient_becomes_ineligible(self):
        created = self.post().json()
        self.assertEqual(created['revision'], 1)
        self.assertTrue(created['enabled'] and created['notify_recovery'])
        self.assertEqual(created['condition']['hysteresis'], 0)
        self.assertEqual(created['pending_seconds'], 0)
        self.users[RECIPIENT]['enabled'] = False
        disabled = self.post(id=created['id'], revision=1, enabled=False).json()
        self.assertEqual(disabled['revision'], 2)
        self.assertFalse(disabled['enabled'])
        self.assert_error(self.post(id=created['id'], revision=1, enabled=False), 409, 'alarm_rule_revision_conflict')
        self.assert_error(self.post(id=created['id'], revision=2, enabled=True), 409, 'alarm_recipient_unavailable')

    def test_snapshots_are_read_only_and_episode_scope_is_enforced(self):
        response = self.client.get(BASE, headers=self.headers[GATEWAY])
        self.assertEqual(response.json(), dict(rules=[], active=[], history=[], smtp_state='unconfigured'))
        store = self.app.state.alarm_store
        self.assertFalse(store.path.exists())
        self.assertFalse(self.app.state.smtp_store.path.exists())
        rule = self.post().json()
        now = int(time.time())
        store.record(GATEWAY, rule['id'], 1, AlarmObservation(True, 'threshold_exceeded', now, 61), now)
        snapshot = self.client.get(BASE, headers=self.headers[GATEWAY]).json()
        self.assertEqual(snapshot['rules'], [rule])
        self.assertEqual(len(snapshot['active']), 1)
        path = BASE + '/episodes/' + snapshot['active'][0]['id']
        detail = self.client.get(path, headers=self.headers[GATEWAY]).json()
        self.assertEqual(detail['deliveries'][0]['recipient_id'], RECIPIENT)
        viewer = self.headers[GATEWAY] | {'authorization': 'Bearer fixture-operator'}
        visible = self.client.get(BASE, headers=viewer).json()
        self.assertEqual(visible['rules'], [])
        self.assertEqual(visible['active'], snapshot['active'])
        options = self.client.get(BASE + '/options', headers=viewer).json()
        self.assertEqual(options['recipients'], [])
        self.assertEqual(options['channels'][0]['name'], 'Temperatura')
        self.assertEqual(self.client.get(path, headers=viewer).json()['deliveries'], [])
        self.assertNotIn(ADDRESS, str(detail))
        self.assert_error(self.client.get(path, headers=self.headers[OTHER]), 404, 'alarm_episode_missing')
        self.assertEqual(self.client.get(BASE, headers=self.headers[OTHER]).json()['rules'], [])
