"""Fallos locales antes y después de efectos externos del Servidor."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from api import external_mqtt_worker as worker, mqtt_policy
from api.equipment_registry_publication import BUSY, EquipmentRegistryPublication, EquipmentRegistryPublicationError
from api.errors import ApiError
from api.user_store import UserStore
import test_external_mqtt as external
import test_update_schedules as schedules
import test_viewer_certificates as viewer
import test_user_management as users


class SQLiteApiRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'registry.sqlite'

    def fixture(self, case):
        fixture = case()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        return fixture

    def test_user_database_reports_open_and_format_failures(self):
        store = UserStore(self.path)
        self.path.write_bytes(b'broken' * 100)
        with self.assertRaises(ApiError) as error:
            store.recovery_allowed('test')
        self.assertEqual((error.exception.status_code, error.exception.detail), (503, 'user_store_unavailable'))
        self.assertEqual(self.path.read_bytes(), b'broken' * 100)
        store.filename = str(self.root)
        with self.assertRaises(ApiError) as error:
            store.recovery_allowed('test')
        self.assertEqual(error.exception.detail, 'user_store_unavailable')

    def test_failed_policy_reads_close_connections_even_with_a_retained_traceback(self):
        self.path.touch()
        raw = sqlite3.connect
        opened = []

        def capture(*args, **kwargs):
            connection = raw(*args, **kwargs)
            self.addCleanup(connection.close)
            opened.append(connection)
            return connection

        settings = SimpleNamespace(registry_path=self.path)
        with patch.object(sqlite3, 'connect', capture), patch.object(mqtt_policy, 'managed_issuers', return_value={'a': 1}):
            for read, value in ((mqtt_policy.policy_snapshot, self.path), (mqtt_policy.retained_sources, self.path),
                                (mqtt_policy.consumer_revocations, settings), (mqtt_policy.equipment_revocations, settings)):
                with self.subTest(read=read.__name__):
                    try:
                        read(value)
                    except sqlite3.OperationalError:
                        with self.assertRaises(sqlite3.ProgrammingError):
                            opened[-1].execute('SELECT 1')
                    else:
                        self.fail('missing schema accepted')
        self.assertEqual(len(opened), 4)

    def test_publication_does_not_commit_unrelated_work_or_reserve_remotely(self):
        writer = Mock()
        writer.reserve.return_value = dict(generation=1, committed=False)
        publication = EquipmentRegistryPublication(self.path, writer, deployment_id='ab' * 6, epoch='ef' * 16)
        with publication.using() as session:
            db = session.connection
            db.execute("INSERT INTO publication_receipts VALUES(?,9)", ('aa' * 16,))
            with self.assertRaisesRegex(EquipmentRegistryPublicationError, BUSY):
                session.begin('12' * 16)
            self.assertTrue(db.in_transaction)
            writer.reserve.assert_not_called()
            self.assertEqual(db.execute('SELECT generation FROM publication_receipts').fetchall(), [(9,)])
            db.rollback()
            session.begin('12' * 16)
            writer.reserve.assert_called_once()

    def test_verification_request_is_durable_before_the_provider_sends_mail(self):
        fixture = self.fixture(users.ManagementTests)
        fixture.provider.people['viewer']['email'] = 'viewer@example.invalid'
        fixture.provider.email_available = Mock(return_value=True)
        fixture.provider.email = Mock()
        db = self.enterContext(closing(sqlite3.connect(fixture.store.filename)))
        db.execute("""CREATE TRIGGER reject_audit BEFORE INSERT ON management_audit
                      BEGIN SELECT RAISE(ABORT,'audit_failed'); END""")

        def request():
            return fixture.service.mutate('viewer', fixture.principal, 'verify_email', {'revision': 1, 'data': {}})

        with self.assertRaises((ApiError, sqlite3.Error)):
            request()
        fixture.provider.email.assert_not_called()
        self.assertEqual(db.execute('SELECT revision FROM management_state').fetchone()[0], 1)
        db.execute('DROP TRIGGER reject_audit')
        request()
        with self.assertRaises(ApiError):
            request()
        fixture.provider.email.assert_called_once()
        self.assertEqual(db.execute('SELECT action FROM management_audit').fetchall(), [('verify_email',)])

    def test_schedule_commit_failure_does_not_launch_worker(self):
        fixture = self.fixture(schedules.ScheduleTests)
        fixture.post('reserve')
        fixture.clock.time.return_value = schedules.DUE
        path = fixture.root / 'update-schedules.sqlite'
        reader = self.enterContext(closing(sqlite3.connect(path)))
        reader.execute('BEGIN')
        self.assertEqual(reader.execute('SELECT state FROM reservations').fetchall(), [('scheduled',)])
        raw = sqlite3.connect

        def connect(*args, **kwargs):
            connection = raw(*args, **kwargs)
            connection.execute('PRAGMA busy_timeout=1')
            return connection

        with patch.object(sqlite3, 'connect', connect):
            fixture.post('execute', status=503)
        fixture.worker.assert_not_called()
        reader.rollback()
        self.assertEqual(reader.execute('SELECT state FROM reservations').fetchall(), [('scheduled',)])
        fixture.post('execute')
        fixture.worker.assert_called_once()
        self.assertEqual(reader.execute('SELECT state FROM reservations').fetchall(), [('accepted',)])

    def test_manual_install_waits_for_expiry_commit_and_excludes_new_reservations(self):
        fixture = self.fixture(schedules.ScheduleTests)
        fixture.post('reserve')
        fixture.clock.time.return_value = schedules.DUE + 61
        path = fixture.root / 'update-schedules.sqlite'
        peer = self.enterContext(closing(sqlite3.connect(path, timeout=0)))
        peer.execute('BEGIN')
        self.assertEqual(peer.execute('SELECT state FROM reservations').fetchall(), [('scheduled',)])
        raw = sqlite3.connect

        def connect(*args, **kwargs):
            connection = raw(*args, **kwargs)
            connection.execute('PRAGMA busy_timeout=1')
            return connection

        def submit():
            return fixture.client.post('/api/v1/updates/server-management', headers=fixture.human,
                                       json={'action': 'install', 'sha256': 'c' * 64})

        with patch.object(sqlite3, 'connect', connect):
            self.assertEqual(submit().status_code, 503)
        fixture.worker.assert_not_called()
        peer.rollback()
        self.assertEqual(peer.execute('SELECT state FROM reservations').fetchall(), [('scheduled',)])

        def accepted(_):
            with closing(raw(path, timeout=0)) as contender:
                self.assertEqual(contender.execute('SELECT state FROM reservations').fetchall(), [('missed',)])
                with self.assertRaises(sqlite3.OperationalError):
                    contender.execute('BEGIN IMMEDIATE')
            return {'accepted': True}

        fixture.worker.side_effect = accepted
        self.assertEqual(submit().status_code, 200)
        fixture.worker.assert_called_once()

    def test_viewer_storage_failure_after_issuance_cannot_repeat_the_signature(self):
        viewer.ViewerCertificateTests.setUpClass()
        fixture = self.fixture(viewer.ViewerCertificateTests)
        request = viewer.make_request()
        operation = uuid4().hex

        def issued(*args):
            result = fixture.sign(*args)
            with fixture.registry.connection() as conn:
                conn.execute("""CREATE TRIGGER reject_result BEFORE UPDATE OF certificate ON viewer_certificate_requests
                                BEGIN SELECT RAISE(ABORT,'storage_failed'); END""")
            return result

        fixture.issuer.issue.side_effect = issued
        self.assertEqual(fixture.post(request, operation).status_code, 503)
        fixture.issuer.issue.side_effect = fixture.sign
        with fixture.registry.connection() as conn:
            conn.execute('DROP TRIGGER reject_result')
        self.assertEqual(fixture.post(request, operation).status_code, 409)
        with fixture.registry.connection() as conn:
            conn.execute('UPDATE viewer_certificate_requests SET lease_until=0')
        self.assertEqual(fixture.post(request, operation).status_code, 409)
        fixture.issuer.issue.assert_called_once()
        self.assertEqual(fixture.post(request, uuid4().hex).status_code, 200)

    def test_mqtt_reconnect_does_not_repeat_rejection_after_failed_local_ack(self):
        with self.subTest(topics='short'):
            fixture = self.fixture(external.ExternalTests)
            self._check_mqtt_rejection(fixture, 'test/set/entrada/setpt', 'test/result/entrada/setpt')
        with self.subTest(topics='legacy'):
            fixture = self.fixture(external.ExternalTests)
            fixture.client, _ = fixture.store.add(external.DEPLOYMENT, 'Anterior', [], [fixture.write], fixture.points)
            base = f'{worker.PREFIX}/{fixture.client}'
            self._check_mqtt_rejection(fixture, f'{base}/commands/{fixture.write}', f'{base}/results/{fixture.write}')

    def _check_mqtt_rejection(self, fixture, topic, result_topic):
        self.assertEqual(fixture.accept(), 'pending')
        fixture.now += 1
        fixture.request['value'] = 1.2
        client = Mock()
        client.loop_start.side_effect = lambda: client.on_subscribe(client, None, 1, [Mock(is_failure=False)], None)
        with closing(worker.Inbox(fixture.store.path)) as inbox:
            queue = inbox.queue('external_commands', 64)
            queue.append(('previous', 7, fixture.now, topic, fixture.request))
            inbox.db.execute("""CREATE TRIGGER reject_delete BEFORE DELETE ON pending
                                BEGIN SELECT RAISE(ABORT,'storage_failed'); END""")
        steps = []

        def advance(_):
            with closing(sqlite3.connect(str(fixture.store.path) + '.pending.sqlite')) as conn:
                steps.append(conn.execute('SELECT count(*) FROM pending').fetchone()[0])
                if len(steps) == 1:
                    conn.execute('DROP TRIGGER reject_delete')
                else:
                    raise KeyboardInterrupt

        with (
            patch.object(worker.mqtt, 'Client', return_value=client),
            patch.object(worker, 'ExternalStore', return_value=fixture.store),
            patch.object(worker, 'Database'),
            patch.object(worker, 'POLICY', self.root),
            patch.object(worker, 'policy_files'),
            patch.object(worker, 'SOCKET', Mock(is_socket=lambda: True)),
            patch.object(worker, 'catalog', return_value=fixture.points),
            patch.object(worker, 'samples', return_value=[]),
            patch.object(worker, 'time', SimpleNamespace(time=lambda: fixture.now, sleep=advance)),
            self.assertRaises(KeyboardInterrupt),
        ):
            worker.run(Mock(registry_path=self.path), self.root / 'status')
        self.assertEqual(steps, [1, 0])
        client.publish.assert_called_once()
        self.assertEqual(client.publish.call_args.args[0], result_topic)
        result = json.loads(client.publish.call_args.args[1])
        self.assertEqual((result['state'], result['reason'], result['request_id']),
                         ('rejected', 'conflict', fixture.request['request_id']))
        client.ack.assert_not_called()
