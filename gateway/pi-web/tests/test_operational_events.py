"""Comprueba eventos persistentes, transiciones y exclusión de configuración sensible."""
import json
from pathlib import Path
import sqlite3
import sys
import unittest
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'pi-service'))
import operational_events as events


class EventStoreTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.execute('CREATE TABLE identity_bindings(origin INTEGER PRIMARY KEY,uid TEXT,first_seen REAL NOT NULL)')
        self.conn.execute("INSERT INTO identity_bindings VALUES(7,'000000000007',11)")
        events.initialize(self.conn)

    def rows(self):
        return self.conn.execute('SELECT event_id,code,data_json FROM operational_events ORDER BY rowid').fetchall()

    def test_polling_changes_and_recovery_are_recorded_once(self):
        for at, state in ((1, True), (2, True), (3, False), (4, False), (5, True)):
            events.observe(self.conn, 'mqtt', state, code='gateway.mqtt.changed', observed_at=at)
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual([(json.loads(row[2])['previous'], json.loads(row[2])['current']) for row in rows], [(True, False), (False, True)])

    def test_unknown_state_does_not_invent_a_disconnect(self):
        events.observe(self.conn, 'radio', True, code='gateway.radio.changed', observed_at=1)
        events.observe(self.conn, 'radio', None, code='gateway.radio.changed', observed_at=2)
        events.observe(self.conn, 'radio', True, code='gateway.radio.changed', observed_at=3)
        self.assertEqual(self.rows(), [])

    def test_delayed_route_does_not_replace_the_newer_capture(self):
        for at, path in ((20, [7]), (30, [7, 2]), (25, [7])):
            events.observe(self.conn, 'route.7', path, code='node.route.changed', origin=7, source_at=at, observed_at=40)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(json.loads(self.rows()[0][2])['current'], [7, 2])

    def test_replay_is_idempotent_and_keeps_physical_identity(self):
        for _ in range(2):
            events.append(self.conn, 'write.requested', origin=7, event_id='1'*32, data={'operation_id': 1})
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.conn.execute('SELECT device_uid FROM operational_events').fetchone()[0], '000000000007')

    def test_sensitive_configuration_is_not_serialized(self):
        events.append(self.conn, 'node.config.requested', data={'config': {'password': 'test-secret'}, 'password': 'test-secret', 'config_hash': events.configuration_hash({'interval': 10})})
        blob = self.rows()[0][2]
        self.assertNotIn('test-secret', blob)
        self.assertEqual(list(json.loads(blob)), ['config_hash'])

    def test_configuration_rejection_keeps_the_route_without_raw_diagnostics(self):
        self.conn.execute("""CREATE TABLE config_push(id INTEGER PRIMARY KEY,origin INTEGER,created_ts REAL,
                           state TEXT,transport TEXT,detail TEXT)""")
        events.install_operation_triggers(self.conn)
        self.conn.execute("INSERT INTO config_push VALUES(99,7,123,'pending','nbiot',NULL)")
        self.conn.execute("UPDATE config_push SET state='failed',detail='fallo de escritura: usb_config_backup_pending'")
        data = json.loads(self.conn.execute("SELECT data_json FROM operational_events WHERE code='node.config.state'").fetchone()[0])
        self.assertEqual(data, dict(operation_id=99, state='failed', transport='nbiot', reason='usb_config_backup_pending'))

    def test_initial_event_is_explicit(self):
        events.observe(self.conn, 'web.session', 'session-1', code='web.started', initial=True, data={'planned': False})
        self.assertEqual(len(self.rows()), 1)

    def test_transactional_write_events_do_not_repeat_on_transport_polling(self):
        self.conn.execute('CREATE TABLE modbus_commands(id INTEGER PRIMARY KEY, origin INTEGER, state TEXT, created REAL, updated REAL, action TEXT, device INTEGER, value_json TEXT, transport TEXT)')
        events.install_operation_triggers(self.conn)
        self.conn.execute("INSERT INTO modbus_commands VALUES(1,7,'queued',10,10,'reset',2,'1','')")
        self.conn.execute("UPDATE modbus_commands SET state='sent',updated=12,transport='lora' WHERE id=1")
        self.conn.execute("UPDATE modbus_commands SET updated=13 WHERE id=1")
        self.conn.execute("UPDATE modbus_commands SET state='done',updated=14 WHERE id=1")
        self.assertEqual([r[1] for r in self.rows()], ['write.requested', 'write.state', 'write.state'])
        self.assertEqual(json.loads(self.rows()[-1][2])['action_key'], 'reset')

    def test_rollback_also_rolls_back_the_event(self):
        self.conn.execute('CREATE TABLE node_maintenance(id INTEGER PRIMARY KEY, origin INTEGER, state TEXT, created REAL)')
        events.install_operation_triggers(self.conn)
        self.conn.commit()
        self.conn.execute("INSERT INTO node_maintenance VALUES(1,7,'queued',10)")
        self.conn.rollback()
        self.assertEqual(self.rows(), [])

    def test_mqtt_queue_is_not_confirmed_before_the_broker_acknowledges(self):
        events.append(self.conn, 'write.requested', origin=7)
        publisher = SimpleNamespace(buf=SimpleNamespace(conn=self.conn), deployment='000000000255',
                                    topic_prefix='modulinkr/v2/000000000255', _publish=Mock())
        events.publish(publisher)
        self.assertEqual(self.conn.execute('SELECT published FROM operational_events').fetchone()[0], 0)
        payload = json.loads(publisher._publish.call_args.args[1])
        self.assertEqual(payload['operational_events'][0]['origin'], 7)
        publisher._publish.call_args.kwargs['confirmed']()
        self.assertEqual(self.conn.execute('SELECT published FROM operational_events').fetchone()[0], 1)
        self.assertEqual(self.conn.execute('SELECT stored FROM operational_events').fetchone()[0], 0)
        self.assertEqual(len(self.rows()), 1)

    def test_broker_ack_keeps_retrying_until_the_vm_stores_the_event(self):
        events.append(self.conn, 'write.requested', origin=7)
        publisher = SimpleNamespace(buf=SimpleNamespace(conn=self.conn), deployment='000000000255',
                                    topic_prefix='modulinkr/v2/000000000255', _publish=Mock())
        with patch.object(events.time, 'time', return_value=100):
            events.publish(publisher)
            publisher._publish.call_args.kwargs['confirmed']()
        publisher._publish.reset_mock()
        with patch.object(events.time, 'time', return_value=120):
            events.publish(publisher)
        publisher._publish.assert_not_called()
        with patch.object(events.time, 'time', return_value=131):
            events.publish(publisher)
        publisher._publish.assert_called_once()
        self.conn.execute('UPDATE operational_events SET stored=1')
        publisher._publish.reset_mock()
        with patch.object(events.time, 'time', return_value=200):
            events.publish(publisher)
        publisher._publish.assert_not_called()

    def test_backfill_does_not_invent_historical_intermediate_states(self):
        self.conn.execute('CREATE TABLE node_maintenance(id INTEGER PRIMARY KEY, origin INTEGER, state TEXT, created REAL)')
        self.conn.execute("INSERT INTO node_maintenance VALUES(1,7,'confirmed',10)")
        events.install_operation_triggers(self.conn)
        events.install_operation_triggers(self.conn)
        self.assertEqual([row[1] for row in self.rows()], ['node.maintenance.requested', 'node.maintenance.observed'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM operational_events WHERE device_uid IS NOT NULL').fetchone()[0], 0)


class RealTransitionTests(unittest.TestCase):
    def setUp(self):
        from buffer import GatewayBuffer
        import identity
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.buf = GatewayBuffer(str(Path(temporary.name)/'buffer.db'))
        self.addCleanup(self.buf.close)
        identity.observe(self.buf.conn, 7, '000000000007', 1)
        self.buf.conn.commit()

    def details(self, code):
        return [json.loads(row[0]) for row in self.buf.conn.execute('SELECT data_json FROM operational_events WHERE code=? ORDER BY rowid', (code,))]

    def test_old_sessions_do_not_invent_another_reboot_when_replayed(self):
        import identity
        for boot in (2, 2, 1, 2):
            identity.observe(self.buf.conn, 7, '000000000007', boot)
        self.assertEqual(len(self.details('node.boot.observed')), 1)

    def test_supernode_reports_loss_recovery_and_unknown_without_poll_duplicates(self):
        for stamp, flags in ((1000,3),(1001,3),(1002,0),(1003,0),(1004,12)):
            with patch.object(time, 'time', return_value=stamp):
                self.buf.nbiot_update(7, flags, 20)
        self.buf.mqtt_seen(7, received_at=1005)
        for field in ('nbiot','mqtt'):
            self.assertEqual([row['current'] for row in self.details('node.'+field+'.state')], [True,False,True])

    def test_health_distinguishes_a_recorded_maintenance_request(self):
        for stamp, boots in ((1000,1),(1010,2),(1020,3),(1021,2),(1022,3)):
            if stamp == 1020:
                self.buf.conn.execute("INSERT INTO node_maintenance(id,origin,action,state,created,expires) VALUES(1,7,1,'confirmed',1015,1100)")
            with patch.object(time, 'time', return_value=stamp):
                self.buf.set_health(7, 0, 3, boots, 0, 0, 0, 0)
        reports = self.details('node.boot.reported')
        self.assertEqual([row['planned'] for row in reports], [False,True])
        self.assertEqual([row['reason'] for row in reports], [3,3])

    def test_radio_health_is_ordered_and_bound_to_the_current_physical_session(self):
        import identity
        import netstatus

        uid = '000000000007'
        recovery = dict(attempted_at=1000, verified_at=1017, cause='tx_pending_count', reset='sent')

        def report(seq, *, boot=1, counters_since=100, **details):
            return self.buf.set_health(7, 1, 3, 5, 0, 1, 2, 0, counters_since,
                                       wire=dict(device_uid=uid, boot_id=boot, seq=seq, **details))

        def health():
            return netstatus.network_state()['nodes'][0]['health']

        with patch.object(netstatus, 'DB_PATH', self.buf.conn.execute('PRAGMA database_list').fetchone()[2]):
            self.assertTrue(report(1, hl_radio_recovery=recovery))
            self.assertIsNone(health()['radio_boots_observed'])
            self.assertIsNone(health()['radio_link_recovered_at'])
            self.assertEqual(health()['radio_recovery'], recovery)
            self.assertTrue(report(3, hl_radio_boots_observed=0, hl_radio_boots_since=900,
                                   hl_radio_link_recovered_at=1030, hl_radio_recovery=recovery))
            self.assertFalse(report(2, hl_radio_boots_observed=8))
            self.assertFalse(report(3, hl_radio_boots_observed=9))
            self.assertEqual(health()['radio_boots_observed'], 0)
            self.assertEqual(health()['radio_boots_since'], 900)
            self.assertEqual(health()['radio_link_recovered_at'], 1030)

            self.assertTrue(self.buf.set_health(7, 1, 3, 0, 0, 0, 0, 0, 200))
            self.assertIsNone(health()['radio_boots_observed'])
            self.assertEqual(health()['radio_recovery'], recovery)
            self.assertFalse(report(4, hl_radio_boots_observed=3))
            self.assertTrue(report(5, counters_since=200, hl_radio_boots_observed=0, hl_radio_boots_since=200))
            self.assertEqual(health()['radio_boots_observed'], 0)
            self.assertEqual(health()['radio_boots_since'], 200)

            identity.observe(self.buf.conn, 7, uid, 2)
            self.buf.conn.commit()
            self.assertIsNone(health()['radio_boots_observed'])
            self.assertFalse(report(6, hl_radio_boots_observed=10))
            self.assertTrue(report(1, boot=2, counters_since=200, hl_radio_boots_observed=1))
            self.assertEqual(health()['radio_boots_observed'], 1)

            self.buf.conn.execute("UPDATE identity_bindings SET uid='000000000008' WHERE origin=7")
            self.buf.conn.commit()
            self.assertIsNone(health()['radio_boots_observed'])
            self.assertFalse(report(7, boot=2, counters_since=200, hl_radio_boots_observed=11))

    def test_radio_health_migration_preserves_the_existing_health_report(self):
        from buffer import GatewayBuffer
        import netstatus

        db = self.buf.conn.execute('PRAGMA database_list').fetchone()[2]
        self.buf.set_health(7, 1, 3, 7, 0, 1, 2, 0, 100)
        for name in ('hl_device_uid', 'hl_boot_id', 'hl_report_seq', 'hl_radio_boots_observed',
                     'hl_radio_boots_since', 'hl_radio_link_recovered_at', 'hl_radio_recovery'):
            self.buf.conn.execute(f'ALTER TABLE node_status DROP COLUMN {name}')
        self.buf.conn.commit()
        with patch.object(netstatus, 'DB_PATH', db), patch.object(netstatus.time, 'time', return_value=time.time()):
            initial = netstatus.network_state()['nodes'][0]['health']
            migrated = GatewayBuffer(db)
            self.addCleanup(migrated.close)
            self.assertEqual(netstatus.network_state()['nodes'][0]['health'], initial)
            self.assertEqual(initial['boots'], 7)
            self.assertEqual(initial['counters_since'], 100)
            self.assertIsNone(initial['radio_boots_observed'])


if __name__ == '__main__':
    unittest.main()
