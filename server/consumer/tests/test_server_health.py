"""Disponibilidad local del Servidor, caducidad y alcance de las comprobaciones."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import monitor_service
import server_health as health


class ServerHealthTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(health, 'COMPOSE_STATE', self.root))
        self.now = 2000000000
        self.consumer = {'mqtt_connected': True, 'write_error': False, 'checked_at': self.now}
        self.db = MagicMock()
        self.db.conn.return_value.cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)

    def marker(self, name, data, age=0):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        os.utime(path, (self.now - age, self.now - age))
        return path

    def test_stalled_alarm_projection_is_detected_until_publication_resumes(self):
        self.marker('api/heartbeat-evaluation', '')
        self.marker('api/heartbeat-delivery', '')
        self.marker('api/heartbeat-projection', '', age=120)
        self.assertFalse(health.compose_health('alarms', self.now))
        self.marker('api/heartbeat-projection', '')
        self.assertTrue(health.compose_health('alarms', self.now))

    def test_native_active_unit_requires_all_three_current_workers(self):
        self.marker('heartbeat-evaluation', '')
        self.marker('heartbeat-delivery', '')
        with patch.object(health, 'ALARM_DIRECTORY', self.root), \
                patch.object(health, 'unit_states', side_effect=lambda: {'alarms': 'up'}), \
                patch.object(health, 'probe', return_value='up'):
            def observed():
                return health.observe(self.db, self.consumer, self.now, 'native')['alarms']
            self.assertEqual(observed(), 'down')
            self.marker('heartbeat-projection', '')
            self.assertEqual(observed(), 'up')
            self.marker('heartbeat-delivery', '', age=60)
            self.assertEqual(observed(), 'down')

    def test_api_checks_the_actual_access_control_response(self):
        with patch.object(health, 'HTTPConnection') as client:
            response = client.return_value.getresponse.return_value
            response.status = 401
            response.read.return_value = b'{"error":{"code":"proxy_identity_required"}}'
            self.assertEqual(health.probe(8081, '/api/v1/system/status'), 'up')
            response.read.return_value = b'{"error":{"code":"invalid"}}'
            self.assertEqual(health.probe(8081, '/api/v1/system/status'), 'down')
            response.status = 200
            response.read.return_value = b'{"status":"UP"}'
            self.assertEqual(health.probe(9183, '/health/ready'), 'up')

    def test_native_dynamic_keycloak_and_private_consumer_do_not_mask_public_failure(self):
        units = {'api': 'up', 'identity': 'up', 'proxy': 'up', 'authority': 'up', 'alarms': 'down'}
        with patch.object(health, 'unit_states', return_value=units), \
                patch.dict(os.environ, {'MODULINKR_KEYCLOAK_MANAGEMENT_PORT': '9183'}), \
                patch.object(health, 'probe', side_effect=lambda port, *_: 'down' if port == 8883 else 'up') as probe:
            states = health.observe(self.db, self.consumer, self.now, 'native')
        probe.assert_any_call(9183, '/health/ready')
        probe.assert_any_call(8444, None)
        probe.assert_any_call(443)
        self.assertEqual(states['mqtt'], 'down')
        self.assertEqual(states['consumer'], 'up')
        self.assertEqual(states['database'], 'up')
        self.assertEqual(states['alarms'], 'down')

    def test_disabled_failed_and_absent_services_are_distinct(self):
        def unit(key, active, enabled, load='loaded'):
            return f'Id={health.UNITS[key]}\nLoadState={load}\nActiveState={active}\nUnitFileState={enabled}'
        blocks = [unit('api', 'active', 'enabled'), unit('identity', 'failed', 'enabled'),
                  unit('updates', 'inactive', 'disabled'), unit('external_database', 'inactive', '', 'not-found')]
        with patch.object(health.subprocess, 'run') as run:
            run.return_value.stdout = '\n\n'.join(blocks)
            self.assertEqual(health.unit_states(), {'api': 'up', 'identity': 'down', 'updates': 'disabled'})

    def test_compose_uses_fresh_worker_signals_and_respects_disabled_access(self):
        self.marker('health-alarms', '', age=90)
        self.marker('health-certificates', '', age=10)
        state = {'enabled': False, 'connected': False, 'checked_at': self.now}
        self.marker('external-mqtt/health.json', state)
        self.marker('query/ready', 'disabled')
        with patch.object(health, 'probe', return_value='up') as probe:
            states = health.observe(self.db, self.consumer, self.now, 'compose')
            self.assertEqual(states['alarms'], 'down')
            self.assertEqual(states['certificates'], 'up')
            self.assertEqual(states['external_mqtt'], 'disabled')
            self.assertEqual(states['external_database'], 'disabled')
            self.assertEqual(health.observe(self.db, self.consumer, self.now+15, 'compose')['external_mqtt'], 'down')
            self.marker('external-mqtt/health.json', dict(state, enabled=True))
            self.marker('query/ready', 'enabled')
            states = health.observe(self.db, self.consumer, self.now, 'compose')
            self.assertEqual(states['external_mqtt'], 'down')
            self.assertEqual(states['external_database'], 'up')
            self.assertFalse(any(call.args[0] == 8885 for call in probe.call_args_list))
            self.marker('external-mqtt/health.json', dict(state, enabled=True, connected=True))
            self.assertEqual(health.observe(self.db, self.consumer, self.now, 'compose')['external_mqtt'], 'up')
            self.assertEqual(health.observe(self.db, self.consumer, self.now+20, 'compose')['external_database'], 'down')

    def test_compose_checks_current_work_after_startup(self):
        self.marker('consumer/runtime-started', str(self.now - 1))
        self.marker('consumer/status.json', dict(self.consumer, started_at=self.now - 2))
        self.assertFalse(health.compose_health('consumer', self.now))
        self.marker('consumer/status.json', dict(self.consumer, started_at=self.now))
        self.assertTrue(health.compose_health('consumer', self.now))
        self.assertFalse(health.compose_health('consumer', self.now + 91))
        self.marker('api/heartbeat-delivery', '')
        self.assertFalse(health.compose_health('alarms', self.now))
        self.marker('api/heartbeat-evaluation', '')
        self.assertFalse(health.compose_health('alarms', self.now))
        self.marker('api/heartbeat-projection', '')
        self.assertTrue(health.compose_health('alarms', self.now))
        self.assertFalse(health.compose_health('alarms', self.now + 60))

    def test_acknowledgement_after_publication_never_republishes_a_saved_observation(self):
        status = self.marker('consumer/status.json', self.consumer)
        history = status.parent / 'server-health.sqlite'
        queue = monitor_service.ObservationQueue()
        sent = []

        def publish(db, payload, rows):
            sent.extend(rows)
            if len(sent) == 1:
                writer.execute('BEGIN IMMEDIATE')

        writer = sqlite3.connect(history)
        self.addCleanup(writer.close)
        connect = sqlite3.connect
        with (patch.object(health, 'observe', return_value=dict.fromkeys(health.CORE, 'up')),
              patch.object(health, 'publish_summary'), patch.object(monitor_service, 'publish', publish),
              patch.object(health.sqlite3, 'connect', side_effect=lambda path, timeout, **kw: connect(path, timeout=0, **kw)),
              patch.object(monitor_service.time, 'time', return_value=self.now) as clock):
            with self.assertLogs(monitor_service.LOG, level='WARNING') as blocked, self.assertRaises(sqlite3.OperationalError):
                monitor_service.measure(self.db, self.root, None, status, queue=queue)
            self.assertTrue(any('event=sqlite.busy phase=server_health_ack' in line for line in blocked.output))
            writer.rollback()
            clock.return_value += 30
            with self.assertLogs(monitor_service.LOG, level='INFO') as recovered:
                monitor_service.measure(self.db, self.root, None, status, queue=queue)
            self.assertTrue(any('event=sqlite.resumed phase=server_health_ack' in line for line in recovered.output))
        self.assertEqual(sent, [(self.now, 1), (self.now + 30, 1)])
        self.assertEqual(health.pending(history), [])

    def test_storage_contention_keeps_original_observation_times_until_delivery(self):
        path = self.root / 'server-health.sqlite'
        queue = monitor_service.ObservationQueue()
        up = dict.fromkeys(health.CORE, 'up')
        down = dict(up, database='down')
        queue.record(path, up, self.now)
        health.acknowledge(path, health.pending(path))
        connect = sqlite3.connect
        writer = connect(path)
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')
        with patch.object(health.sqlite3, 'connect', side_effect=lambda path, timeout, **kw: connect(path, timeout=0, **kw)):
            self.assertIsNone(queue.record(path, down, self.now + 30))
            self.assertIsNone(queue.record(path, up, self.now + 60))
        writer.rollback()
        result = monitor_service.ObservationQueue().record(path, up, self.now + 90)
        self.assertEqual(result['unavailable_seconds'], 30)
        self.assertEqual(health.pending(path), [(self.now + 30, 0), (self.now + 60, 1), (self.now + 90, 1)])
        with sqlite3.connect(str(path) + '.pending.sqlite') as pending:
            self.assertEqual(pending.execute('SELECT count(*) FROM pending').fetchone()[0], 0)

    def test_database_failure_is_recorded_outside_postgresql_and_survives_recovery(self):
        self.db.conn.side_effect = OSError('database_unreachable')
        status = self.marker('consumer/status.json', self.consumer)
        (self.root / 'monitor').mkdir()
        with patch.object(health, 'probe', return_value='up'), \
                patch.dict(os.environ, {'MODULINKR_SERVER_PLATFORM': 'compose'}), \
                patch.object(monitor_service.time, 'time', return_value=self.now) as clock:
            sample = monitor_service.measure(self.db, self.root, None, status)
            self.db.rollback.assert_called_once()
            self.assertEqual(sample['services']['database'], 'down')
            self.db.conn.return_value.commit.assert_not_called()
            local = json.loads((self.root / 'monitor/summary.json').read_text())
            self.assertEqual(set(local), {'services', 'server_availability'})
            self.assertEqual(local['services']['database'], 'down')
            self.assertEqual(health.pending(status.parent / 'server-health.sqlite'), [(self.now, 0)])
            self.db.conn.side_effect = None
            clock.return_value += 30
            monitor_service.measure(self.db, self.root, None, status)
            clock.return_value += 30
            recovered = monitor_service.measure(self.db, self.root, None, status)
            self.assertEqual(recovered['server_availability']['percentage'], 50)
            self.assertEqual(recovered['server_availability']['unavailable_seconds'], 30)
            self.assertEqual(health.pending(status.parent / 'server-health.sqlite'), [])

    def test_existing_samples_and_failed_commit_are_retried_after_the_local_window(self):
        status = self.marker('consumer/status.json', self.consumer)
        path = status.parent / 'server-health.sqlite'
        with sqlite3.connect(path) as sqlite:
            sqlite.execute('CREATE TABLE observations(at REAL PRIMARY KEY, up INTEGER)')
            sqlite.execute('INSERT INTO observations VALUES(?,NULL)', (self.now-90,))
        states = dict.fromkeys(health.CORE, 'up')
        with patch.object(health, 'observe', return_value=states), patch.object(health, 'publish_summary'), \
                patch.object(monitor_service.time, 'time', return_value=self.now) as clock:
            self.db.conn.return_value.commit.side_effect = OSError('interrupted')
            with self.assertRaises(OSError):
                monitor_service.measure(self.db, self.root, None, status)
            self.assertEqual(health.pending(path), [(self.now-90, None), (self.now, 1)])
            self.db.conn.return_value.commit.side_effect = None
            clock.return_value += health.WINDOW + 60
            sample = monitor_service.measure(self.db, self.root, None, status)
            self.assertIsNone(sample['server_availability']['percentage'])
            self.assertEqual(health.pending(path), [])
            cursor = self.db.conn.return_value.cursor.return_value.__enter__.return_value
            batch = [call.args[1] for call in cursor.execute.call_args_list if 'server_availability_observations' in call.args[0]]
            self.assertEqual(json.loads(batch[-1][0]), [[self.now-90,None],[self.now,1],[clock.return_value,1]])

    def test_24_hour_window_excludes_gaps_and_keeps_downtime(self):
        start = self.now - health.WINDOW
        rows = [(start - 30, 1), (start + 30, 0), (start + 45, None), (self.now - 30, 1)]
        result = health.summary(rows, self.now)
        self.assertEqual(result['available_seconds'], 45)
        self.assertEqual(result['unavailable_seconds'], 15)
        self.assertEqual(result['unknown_seconds'], health.WINDOW - 60)
        self.assertEqual(result['percentage'], 75)
        self.assertIsNone(health.summary([], self.now)['percentage'])
        full = [(at, int(at >= start + 3600)) for at in range(start, self.now, 30)]
        result = health.summary(full, self.now)
        self.assertEqual(result['coverage'], 100)
        self.assertEqual(result['percentage'], 95.83)
        self.assertEqual(result['unavailable_seconds'], 3600)

    def test_history_does_not_count_an_optional_service_as_server_failure(self):
        states = {name: 'up' for name in health.CORE}
        history = self.root / 'status.sqlite'
        health.record(history, dict(states, external_mqtt='down'), self.now)
        health.record(history, dict(states, consumer='unknown'), self.now + 30)
        result = health.record(history, states, self.now + 60)
        self.assertEqual(result['percentage'], 100)
        self.assertEqual(result['available_seconds'], 30)
        with sqlite3.connect(history) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM observations').fetchone()[0], 3)
