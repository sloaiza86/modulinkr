"""Revalida una reserva sin conservar la sesión del administrador."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import secrets
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote

from fastapi.testclient import TestClient

from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.user_management import UserManagement
from api.user_policy import ADMIN_ROLE
from api.user_store import UserStore
from test_security import CertificateFactory, LocalIssuer, NoDatabase
from test_user_management import Provider


BASE = '/api/v1/updates/schedules'
DEPLOYMENT = '010203040506'
DUE = 1900000020
PLAN = dict(operation_id='a' * 32, component='server', sha256='b' * 64, scheduled_at=DUE)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        settings = Settings(str(self.root / 'registry.sqlite'), secrets.token_urlsafe(48))
        self.registry = registry = IdentityRegistry(settings.registry_path)
        factory = CertificateFactory()
        self.provider = Provider()
        self.provider.settings = SimpleNamespace(gateway_clients={'gateway': {'deployment_id': DEPLOYMENT}})
        self.store = UserStore(self.root / 'users.sqlite')
        self.management = UserManagement(self.provider, self.store)
        app = create_app(settings, NoDatabase(), registry, LocalIssuer(factory), user_management=self.management)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.headers = []
        for uid in (DEPLOYMENT, '111213141516'):
            pem = factory.identity(uid, 'gateway_api')
            registry.register(pem, uid, DEPLOYMENT, 'gateway_api')
            self.headers.append({'x-modulinkr-proxy-key': settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                                 'x-modulinkr-client-cert': quote(pem)})
        self.human = dict(self.headers[0], authorization='Bearer admin_a')
        self.clock = self.enterContext(patch('api.update_routes.time'))
        self.clock.time.return_value = DUE - 300
        self.worker = self.enterContext(patch('api.update_routes.server_worker', return_value={'accepted': True}))

    def post(self, action, *, headers=None, status=200, **changes):
        if headers is None:
            headers = self.headers[0] if action == 'execute' else self.human
        result = self.client.post(BASE, headers=headers, json=dict(PLAN, action=action, **changes))
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def state(self):
        result = self.client.get(BASE, headers=self.headers[0], params=dict(operation_id=PLAN['operation_id']))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        return result.json()['state']

    def test_poll_reads_without_waiting_for_a_writer_and_expires_afterwards(self):
        self.assertEqual(self.post('reserve')['state'], 'scheduled')
        writer = sqlite3.connect(self.client.app.state.update_schedules, timeout=0)
        self.addCleanup(writer.close)
        with writer:
            writer.execute('BEGIN IMMEDIATE')
            self.assertEqual(self.state(), 'scheduled')
        self.clock.time.return_value = DUE + 60
        self.assertEqual(self.state(), 'missed')
        self.worker.assert_not_called()

    def test_scoped_once_even_after_logout_and_concurrent_execution(self):
        self.assertEqual(self.state(), 'unknown')
        self.post('reserve', headers=self.headers[0], status=401)
        self.post('reserve', headers=dict(self.human, authorization='Bearer viewer'), status=403)
        self.assertEqual(self.post('reserve')['state'], 'scheduled')
        self.assertEqual(self.post('reserve')['state'], 'scheduled')
        self.post('reserve', operation_id='d' * 32, status=409)
        self.post('execute', status=409)
        self.provider.logout('admin_a')
        self.clock.time.return_value = DUE
        self.post('execute', headers=self.headers[1], status=403)
        self.post('execute', component='gateway', status=409)
        self.post('execute', sha256='f' * 64, status=409)
        self.post('execute', scheduled_at=DUE+60, status=409)
        def execute(_):
            return self.client.post(BASE, headers=self.headers[0], json=dict(PLAN, action='execute')).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(execute, (1, 2))), [200, 409])
        self.assertEqual(self.state(), 'accepted')
        self.worker.assert_called_once_with(dict(action='install', sha256=PLAN['sha256'], scheduled_at=DUE))
        content = (self.root / 'update-schedules.sqlite').read_bytes()
        self.assertNotIn(b'Bearer ', content)
        self.assertNotIn(b'admin_a-session', content)

    def test_gateway_replacement_cancels_the_previous_reservation_without_inheriting_it(self):
        self.post('reserve')
        new_admin = dict(self.headers[1], authorization='Bearer admin_a')
        self.post('reserve', operation_id='d'*32, headers=new_admin, status=403)
        self.assertEqual(self.state(), 'scheduled')
        with self.registry.connection() as conn:
            conn.execute("""INSERT INTO gateway_replacements(operation_id,deployment_id,previous_device_uid,
                device_uid,api_csr_hash,mqtt_csr_hash,challenge,expires_at,activated_at,state)
                VALUES(?,?,?,'111213141516','','','',0,1,'activated')""", ('1'*32, DEPLOYMENT, DEPLOYMENT))
        self.post('execute', headers=self.headers[0], status=403)
        self.assertEqual(self.post('reserve', operation_id='d'*32, headers=new_admin)['state'], 'scheduled')
        with sqlite3.connect(self.root / 'update-schedules.sqlite') as db:
            self.assertEqual(db.execute('SELECT state FROM reservations WHERE operation_id=?',
                                        (PLAN['operation_id'],)).fetchone()[0], 'cancelled')
        self.worker.assert_not_called()

    def test_expired_minute_is_missed_even_when_permissions_check_was_slow(self):
        self.post('reserve')
        self.clock.time.return_value = DUE + 59
        def roles(subject):
            self.clock.time.return_value = DUE + 60
            return self.provider.mapping[subject]
        with patch.object(self.provider, 'roles', side_effect=roles):
            self.post('execute', status=409)
        self.assertEqual(self.state(), 'missed')
        self.worker.assert_not_called()

    def test_delegation_is_checked_at_registration_and_execution(self):
        headers = dict(self.headers[0],authorization='Bearer viewer')
        self.post('reserve',headers=headers,status=403)
        def grant(value):
            with self.store.connection(write=True) as conn:
                profile = self.store.metadata(conn,'viewer')
                self.store.save(conn,'viewer',dict(profile,overrides={'updates.install':value}))
        grant('allow')
        self.assertEqual(self.post('reserve',headers=headers)['state'],'scheduled')
        grant('deny')
        self.clock.time.return_value = DUE
        self.post('execute',status=403)
        self.assertEqual(self.state(),'denied')
        self.worker.assert_not_called()

    def test_removing_the_user_role_cancels_the_delegated_schedule(self):
        with self.store.connection(write=True) as conn:
            profile = self.store.metadata(conn, 'viewer')
            self.store.save(conn, 'viewer', dict(profile, overrides={'updates.install': 'allow'}))
        headers = dict(self.headers[0], authorization='Bearer viewer')
        self.assertEqual(self.post('reserve', headers=headers)['state'], 'scheduled')
        self.provider.mapping['viewer'].clear()
        self.clock.time.return_value = DUE
        self.post('execute', status=403)
        self.assertEqual(self.state(), 'denied')
        self.worker.assert_not_called()

    def test_registration_is_not_a_permanent_grant(self):
        self.post('reserve')
        self.provider.mapping['admin_a'].discard(ADMIN_ROLE)
        self.clock.time.return_value = DUE
        with self.assertLogs('modulinkr.api', level='WARNING') as logs:
            self.assertEqual(self.post('execute', status=403)['error']['code'], 'update_schedule_denied')
        self.assertIn('reason=update_schedule_denied', logs.output[0])
        self.assertEqual(self.state(), 'denied')
        self.worker.assert_not_called()

    def test_account_disabled_in_keycloak(self):
        self.post('reserve')
        self.provider.people['admin_a']['enabled'] = False
        self.clock.time.return_value = DUE
        self.post('execute', status=403)
        self.worker.assert_not_called()

    def test_provider_outage_never_starts_installation(self):
        self.post('reserve')
        self.clock.time.return_value = DUE
        with patch.object(self.provider, 'call', side_effect=ApiError(503, 'user_provider_unavailable')):
            self.post('execute', status=503)
        self.worker.assert_not_called()
        self.clock.time.return_value = DUE + 61
        self.assertEqual(self.state(), 'missed')

    def test_cancellation_and_gateway_execution_leave_server_worker_idle(self):
        self.post('reserve')
        self.post('cancel', headers=self.headers[0], status=401)
        self.assertEqual(self.post('cancel')['state'], 'cancelled')
        params = dict(operation_id='d' * 32, component='gateway')
        self.post('reserve', **params)
        self.clock.time.return_value = DUE
        self.post('execute', status=409)
        self.assertEqual(self.post('execute', **params)['state'], 'accepted')
        self.post('execute', status=409, **params)
        self.worker.assert_not_called()

    def test_lost_worker_response_keeps_authorization_consumed_and_auditable(self):
        self.worker.side_effect = ApiError(503, 'update_server_management_unavailable')
        with self.assertLogs('modulinkr.api', level='INFO') as logs:
            self.post('reserve')
            self.clock.time.return_value = DUE
            self.post('execute', status=503)
        self.assertIn('action=reserve actor=admin_a state=scheduled', logs.output[0])
        self.assertIn(f'action=execute actor={DEPLOYMENT} state=accepted', logs.output[1])
        self.assertIn('result=unknown retry=false', logs.output[2])
        for line in logs.output:
            self.assertIn('operation=' + PLAN['operation_id'], line)
            self.assertNotIn(PLAN['sha256'], line)
            self.assertNotIn('Bearer', line)
        self.assertEqual(self.state(), 'accepted')
        self.post('execute', status=409)
        self.worker.assert_called_once()

    def test_rejected_package_is_not_reported_as_started(self):
        self.post('reserve')
        self.clock.time.return_value = DUE
        self.worker.return_value = {'error': 'update_package_not_downloaded'}
        with self.assertLogs('modulinkr.api', level='WARNING') as logs:
            self.assertEqual(self.post('execute', status=409)['error']['code'], 'update_package_not_downloaded')
        self.assertIn('result=rejected retry=false', logs.output[0])
        self.assertEqual(self.state(), 'failed')
        self.post('execute', status=409)
        self.worker.assert_called_once()
