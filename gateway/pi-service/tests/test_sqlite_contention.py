"""Contención entre conexiones reales a la base del Gateway, sin radio ni broker."""
from contextlib import nullcontext
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_modbus_raw as raw
import gateway_metrics
import node_commands
import node_maintenance
import raw_commands
from gateway_service import GatewayService
from mqtt_publisher import MqttPublisher, PublicationOutcome
from sqlite_contention import DatabaseTurns


class StorageTests(unittest.TestCase):
    def setUp(self):
        fixture = raw.RawTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.f = fixture.f
        self.conn = self.f.buf.conn
        self.conn.execute('PRAGMA busy_timeout=1')
        self.writer = sqlite3.connect(self.f.buf.db_path, timeout=0)
        self.addCleanup(self.writer.close)
        self.turns = DatabaseTurns(self.conn)
        self.clock = self.enterContext(patch('sqlite_contention.time.monotonic', return_value=100))

    def test_slow_read_includes_fetch_but_excludes_time_between_calls(self):
        cursor = self.conn.cursor().execute("SELECT ? UNION ALL SELECT ?", ("private data", "private row"))
        with patch("sqlite_contention.time.perf_counter", side_effect=[1, 1.06, 9, 9.16]):
            with self.assertNoLogs("modulinkr.sqlite", level="WARNING"):
                self.assertEqual(next(cursor), ("private data",))
            with self.assertLogs("modulinkr.sqlite", level="WARNING") as log:
                self.assertEqual(cursor.fetchall(), [("private row",)])
        self.assertIn("phase=fetch", log.output[0])
        self.assertIn("cpu_ms=", log.output[0])
        self.assertIn("duration_ms=220", log.output[0])
        self.assertNotIn("private", log.output[0])
        self.assertNotIn("SELECT", log.output[0])

    def test_slow_transaction_reports_outcome_without_parameters(self):
        self.conn.execute('CREATE TABLE private_data(value TEXT)')
        with self.assertLogs('modulinkr.sqlite', level='WARNING') as log:
            with self.conn:
                self.conn.execute('INSERT INTO private_data VALUES (?)', ('sensitive',))
                self.clock.return_value += 1
            self.conn.execute('BEGIN IMMEDIATE')
            self.clock.return_value += 2
            self.conn.rollback()
        self.assertEqual(len(log.output), 2)
        self.assertIn('duration_ms=1000 outcome=commit', log.output[0])
        self.assertIn('duration_ms=2000 outcome=rollback', log.output[1])
        for line in log.output:
            self.assertIn('operation=', line)
            self.assertIn('finish_ms=0', line)
            self.assertNotIn('private_data', line)
            self.assertNotIn('sensitive', line)

    def test_slow_wait_preserves_busy_error_and_reports_separately(self):
        self.writer.execute('BEGIN IMMEDIATE')
        self.clock.side_effect = [100, 100.25]
        with self.assertLogs('modulinkr.sqlite', level='WARNING') as log:
            with self.assertRaises(sqlite3.OperationalError) as raised:
                self.conn.execute('BEGIN IMMEDIATE')
        self.assertEqual(raised.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertIn('event=sqlite.wait_failed', log.output[0])
        self.assertIn('duration_ms=250', log.output[0])

    def release(self):
        self.writer.rollback()
        self.clock.return_value += 1

    def test_empty_queues_are_read_only_even_while_another_writer_is_active(self):
        with self.conn:
            self.conn.execute('DELETE FROM modbus_commands')
            self.conn.execute('DELETE FROM modbus_raw_requests')
        self.writer.execute('BEGIN IMMEDIATE')
        statements = []
        self.conn.set_trace_callback(statements.append)
        node_commands.tick(self.f.svc, self.f.now)
        raw_commands.tick(self.f.svc, self.f.now)
        self.assertTrue(statements)
        self.assertTrue(all(sql.lstrip().startswith('SELECT') for sql in statements), statements)

    def test_main_loop_recovers_without_restarting_or_republishing(self):
        with self.conn:
            self.conn.execute('DELETE FROM modbus_raw_requests')
        gateway = GatewayService()
        gateway.db_path = self.f.buf.db_path
        gateway.buf_max = 100
        gateway._clock_ok = lambda: True
        gateway.report_stats = Mock()
        gateway._portable_radio_tick = Mock()
        gateway._run_campaign_tick = Mock()
        client = Mock(enabled=True, connected=True, deployment='0000000000ff')
        client.command_in_flight.return_value = False
        client.publish_command_outcome.side_effect = self.f.mqtt.publish_command_outcome
        cycles = []

        def without_radio():
            if not cycles:
                self.writer.execute('BEGIN IMMEDIATE')
            return False

        gateway._open_serial = without_radio

        def advance(_):
            cycles.append(self.f.state()[0])
            self.release()
            if len(cycles) == 3:
                raise KeyboardInterrupt

        with patch('gateway_service.MqttPublisher', return_value=client), \
                patch('gateway_service.WireIdentity', return_value=None), \
                patch('gateway_service.setup_state.runtime_write_access', side_effect=lambda: nullcontext(True)), \
                patch('gateway_service.time.sleep', side_effect=advance):
            self.assertEqual(gateway.run(), 0)
        self.assertEqual(cycles, ['queued', 'sent', 'sent'])
        self.assertEqual(len(self.f.cell), 1)
        client.start.assert_called_once()
        client.stop.assert_called_once()

    def test_idle_control_cycles_do_not_request_write_access(self):
        with self.conn:
            self.conn.execute('DELETE FROM modbus_commands')
            self.conn.execute('DELETE FROM modbus_raw_requests')
        gateway = GatewayService()
        gateway.buf = self.f.buf
        gateway.mqtt = Mock(enabled=False, connected=False)
        gateway.ser = Mock()
        gateway.sec_key = None
        gateway._clock_ok = lambda: True
        self.writer.execute('BEGIN IMMEDIATE')
        with patch('gateway_service.setup_state.runtime_write_access', side_effect=lambda: nullcontext(True)):
            gateway._drain_runtime_controls(lambda: None)
            gateway._advance_radio_controls(self.f.now)
            gateway.ota_auto_tick()
        gateway.ser.write.assert_not_called()
        self.assertFalse(self.conn.in_transaction)

    def test_maintenance_reserves_before_sending_and_releases_a_refused_attempt(self):
        with self.conn:
            self.conn.execute('INSERT INTO node_maintenance(id,origin,action,created,expires) VALUES(1,1,1,1000,1060)')
        service = self.f.svc
        service._config_hop = lambda origin: 1
        service._tx = Mock(return_value=False)
        self.writer.execute('BEGIN IMMEDIATE')
        self.assertFalse(self.turns.run('maintenance', node_maintenance.tick, service, 1001))
        service._tx.assert_not_called()
        self.release()
        self.assertTrue(self.turns.run('maintenance', node_maintenance.tick, service, 1002))
        self.assertEqual(self.writer.execute('SELECT state,attempts FROM node_maintenance').fetchone(), ('queued', 0))
        service._tx.return_value = True
        node_maintenance.tick(service, 1003)
        node_maintenance.tick(service, 1004)
        self.assertEqual(service._tx.call_count, 2)
        self.assertEqual(self.writer.execute('SELECT state,attempts FROM node_maintenance').fetchone(), ('sent', 1))

    def test_pending_writes_wait_without_an_open_transaction_or_duplicate_attempt(self):
        self.writer.execute('BEGIN IMMEDIATE')
        for module in (node_commands, raw_commands):
            with self.assertLogs('modulinkr.sqlite', level='INFO') as logs:
                self.assertFalse(self.turns.run('controls', module.tick, self.f.svc, self.f.now))
                self.assertFalse(self.conn.in_transaction)
                self.assertEqual(self.f.sent, [])
                self.assertFalse(self.turns.run('controls', self.fail))
                self.clock.return_value += 1
                self.assertFalse(self.turns.run('controls', module.tick, self.f.svc, self.f.now))
                self.release()
                self.assertTrue(self.turns.run('controls', module.tick, self.f.svc, self.f.now))
                self.assertTrue(self.turns.run('controls', module.tick, self.f.svc, self.f.now + 1))
            self.assertEqual(len(self.f.sent), 1)
            self.f.sent.clear()
            self.assertEqual(len(logs.output), 2)
            self.assertIn('event=sqlite.busy', logs.output[0])
            self.assertIn('event=sqlite.resumed', logs.output[1])
            self.assertIn('duration_ms=2000 attempts=2', logs.output[1])
            self.writer.execute('BEGIN IMMEDIATE')

    def test_lock_after_usb_send_does_not_repeat_the_write_on_resume(self):
        def send(frame, **kwargs):
            self.f.record_transmission(frame, **kwargs)
            self.writer.execute('BEGIN IMMEDIATE')
            self.assertEqual(self.writer.execute('SELECT state,attempts FROM modbus_commands').fetchone(),
                             ('sent', 1))
            self.conn.execute('INSERT INTO gateway_airtime(ts,toa_ms) VALUES(1,1)')

        self.f.svc._tx = send
        self.assertFalse(self.turns.run('controls', node_commands.tick, self.f.svc, self.f.now))
        self.release()
        self.assertTrue(self.turns.run('controls', node_commands.tick, self.f.svc, self.f.now + 1))
        self.assertEqual(len(self.f.sent), 1)
        self.assertEqual(self.f.state(), ('sent', 'lora', 1))

    def test_only_a_definite_transport_refusal_releases_the_reservation(self):
        self.f.svc._tx = Mock(return_value=False)
        node_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.f.state(), ('queued', '', 0))
        self.f.svc.ser = None
        publish = Mock(side_effect=[PublicationOutcome.NOT_SENT, PublicationOutcome.UNKNOWN])
        self.f.mqtt.publish_command_outcome = publish
        node_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.f.state(), ('queued', '', 0))
        node_commands.tick(self.f.svc, self.f.now)
        node_commands.tick(self.f.svc, self.f.now + 1)
        self.assertEqual(publish.call_count, 2)
        self.assertEqual(self.f.state(), ('sent', 'nbiot', 1))

    def test_mqtt_ack_requires_storage_and_recovery_does_not_repeat_the_request(self):
        self.f.svc.ser = None
        node_commands.tick(self.f.svc, self.f.now)
        mqtt = MqttPublisher(self.f.buf)
        packet = Mock(mid=31, qos=1, retain=False, topic=f'{mqtt.topic_prefix}/3/cmd/response',
                      payload=json.dumps(self.f.result(origin=1, deployment_id=mqtt.deployment,
                                                       schema_version='4.0')).encode())
        client = Mock()
        with patch.object(mqtt._command_q, 'append', side_effect=sqlite3.OperationalError()):
            mqtt._on_message(client, None, packet)
        client.ack.assert_not_called()
        mqtt._command_q.byte_limit = 1
        mqtt._on_message(client, None, packet)
        client.ack.assert_not_called()
        legacy = Mock(spec=['disconnect'])
        mqtt._credential_signature = ('previous',)
        mqtt._on_message(legacy, None, packet)
        legacy.disconnect.assert_called_once_with()
        self.assertIsNone(mqtt._credential_signature)
        mqtt._command_q.byte_limit = 4096
        mqtt._on_message(client, None, packet)
        client.ack.assert_called_once_with(31, 1)
        resumed = MqttPublisher(self.f.buf)
        self.assertEqual(len(resumed._command_q), 1)
        resumed.drain_commands(self.f.svc)
        self.assertEqual(self.f.state()[0], 'confirmed')
        self.assertFalse(resumed._command_q)
        self.assertEqual(len(self.f.cell), 1)

    def test_confirmation_remains_queued_until_persisted(self):
        self.f.svc.ser = None
        node_commands.tick(self.f.svc, self.f.now)
        mqtt = MqttPublisher(self.f.buf)
        mqtt._command_q.append((3, self.f.result(origin=1)))
        self.writer.execute('BEGIN IMMEDIATE')
        self.assertFalse(self.turns.run('controls', mqtt.drain_commands, self.f.svc))
        self.assertEqual(len(mqtt._command_q), 1)
        self.release()
        self.assertTrue(self.turns.run('controls', mqtt.drain_commands, self.f.svc))
        self.assertFalse(mqtt._command_q)
        self.assertEqual(self.f.state()[0], 'confirmed')
        self.assertEqual(len(self.f.cell), 1)

    def test_mqtt_telemetry_survives_contention(self):
        mqtt = MqttPublisher(self.f.buf)
        mqtt._catalog_expiry_check = float('inf')
        stamp = int(self.f.now)
        mqtt._nbiot_q.append((3, [(1, stamp, '{}', 1, [1, 2, 3], stamp)], self.f.now))
        self.writer.execute('BEGIN IMMEDIATE')
        self.assertFalse(self.turns.run('mqtt_receive', mqtt.drain_nbiot))
        self.assertEqual(len(mqtt._nbiot_q), 1)
        self.release()
        self.assertTrue(self.turns.run('mqtt_receive', mqtt.drain_nbiot))
        self.assertFalse(mqtt._nbiot_q)
        self.assertEqual(self.conn.execute('SELECT captured_ts FROM nbiot_last').fetchall(), [(stamp,)])

    def test_busy_radio_queue_preserves_order_and_continues_reading_the_port(self):
        reader = Mock()
        reader.read.side_effect = [
            [('[rx] #1', self.f.now), ('[tx] ok', self.f.now)], [('[rx] #2', self.f.now)], (), (),
        ]
        self.f.svc.radio_link_ready = Mock(return_value=True)
        pending = self.f.buf.inbox.queue('radio', 4)
        handled = []

        def receive(line):
            if line.startswith('[rx]'):
                with self.conn:
                    self.conn.execute('INSERT INTO gateway_airtime(ts,toa_ms) VALUES(?,1)', (int(line[-1]),))
            handled.append(line)

        self.f.svc.handle_rx_line = receive
        self.writer.execute('BEGIN IMMEDIATE')
        for _ in range(2):
            GatewayService._read_radio(self.f.svc, reader, pending, self.turns)
        self.assertEqual(handled, ['[tx] ok'])
        self.assertEqual(len(pending), 2)
        self.release()
        pending = self.f.buf.inbox.queue('radio', 4)
        self.f.svc.radio_link_ready.return_value = False
        GatewayService._read_radio(self.f.svc, reader, pending, self.turns)
        self.assertEqual(len(pending), 2)
        self.f.svc.radio_link_ready.return_value = True
        GatewayService._read_radio(self.f.svc, reader, pending, self.turns)
        self.assertEqual(handled, ['[tx] ok', '[rx] #1', '[rx] #2'])
        self.assertFalse(pending)

    def test_radio_sample_and_broker_receipt_wait_for_durable_storage(self):
        self.assertEqual(self.conn.execute('PRAGMA synchronous').fetchone()[0], 2)
        service = self.f.svc
        service.send_ack = Mock()
        service._radio_acks = {}
        service.recent_acks = {}
        service._reply_pending = GatewayService._reply_pending.__get__(service)
        stamp = int(self.f.now)
        sample = dict(origin_id=1, hop_src=1, seq=101, ts=stamp, ttl=1, schema_version=1,
                      frame_type=1, reads=[23.5])
        self.writer.execute('BEGIN IMMEDIATE')
        self.assertFalse(self.turns.run('receive', GatewayService._handle_telemetry, service, sample, -65, 8))
        service.send_ack.assert_not_called()
        self.assertEqual(self.f.buf.pending_publish(), 0)
        self.release()
        self.assertTrue(self.turns.run('receive', GatewayService._handle_telemetry, service, sample, -65, 8))
        service.send_ack.assert_called_once()
        self.assertEqual(self.f.buf.pending_publish(), 1)
        mqtt = MqttPublisher(self.f.buf)
        mqtt._publishing['topic'] = dict(info=Mock(is_published=lambda: True),
            confirmed=lambda: self.f.buf.mark_published([(1, stamp, 101, '', 0)]))
        self.writer.execute('BEGIN IMMEDIATE')
        self.assertFalse(self.turns.run('receipt', mqtt.poll_publications))
        self.assertIn('topic', mqtt._publishing)
        self.assertEqual(self.f.buf.pending_publish(), 1)
        self.release()
        self.assertTrue(self.turns.run('receipt', mqtt.poll_publications))
        self.assertFalse(mqtt._publishing)
        self.assertEqual(self.f.buf.pending_publish(), 0)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM buffer').fetchone()[0], 1)

    def test_deferred_airtime_uses_the_actual_transmission_time_once(self):
        self.f.svc.radio_link_ready = lambda: True
        self.writer.execute('BEGIN IMMEDIATE')
        with patch.object(gateway_metrics.time, 'time', return_value=self.f.now) as clock:
            gateway_metrics.record(self.f.svc, 123)
            self.release()
            clock.return_value += 5
            gateway_metrics.record(self.f.svc, 200)
            gateway_metrics.record(self.f.svc)
        self.assertEqual(self.conn.execute('SELECT ts,toa_ms FROM gateway_airtime ORDER BY ts').fetchall(),
                         [(self.f.now, 123), (self.f.now + 5, 200)])

    def test_storage_initialization_waits_for_the_writer_before_starting(self):
        self.writer.execute('BEGIN IMMEDIATE')
        with patch('sqlite_contention.time.sleep', side_effect=lambda delay: self.release()) as delay:
            self.turns.initialize(self.conn.execute, 'BEGIN IMMEDIATE')
        delay.assert_called_once()
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.assertFalse(self.turns.waits)

    def test_metrics_never_commit_another_operation(self):
        self.f.svc.radio_link_ready = lambda: True
        self.conn.execute('BEGIN IMMEDIATE')
        self.conn.execute('DELETE FROM modbus_commands')
        gateway_metrics.record(self.f.svc, 18)
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        gateway_metrics.record(self.f.svc)
        self.assertEqual(self.f.state()[0], 'queued')
        self.assertEqual(self.conn.execute('SELECT toa_ms FROM gateway_airtime').fetchall(), [(18,)])

    def test_table_lock_resumes_after_the_reader_closes(self):
        with self.conn:
            self.conn.execute('CREATE TEMP TABLE pending(id INTEGER)')
            self.conn.executemany('INSERT INTO pending VALUES(?)', [(1,), (2,)])
        cursor = self.conn.execute('SELECT * FROM pending')
        self.assertFalse(self.turns.run('maintenance', self.conn.execute, 'DROP TABLE pending'))
        cursor.close()
        self.clock.return_value += 1
        self.assertTrue(self.turns.run('maintenance', self.conn.execute, 'DROP TABLE pending'))

    def test_non_contention_error_propagates(self):
        with self.assertRaisesRegex(sqlite3.OperationalError, 'no such table'):
            self.turns.run('controls', self.conn.execute, 'SELECT * FROM missing_table')
        self.assertFalse(self.turns.waits)
