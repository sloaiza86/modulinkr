"""Recuperación de la misma conexión de radio después de una escritura fallida."""
from contextlib import nullcontext
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gateway_service
import identity
import protocol
import radio_rx_parser
from buffer import GatewayBuffer
from sqlite_contention import DatabaseTurns, TransactionRecoveryError, gateway_connect


class ScheduledReader:
    """Entrega un bloque por turno del reloj controlado en las pruebas del bucle."""

    def __init__(self, port):
        self.port = port
        self.lines = radio_rx_parser.SerialLineReader()

    def read(self, timeout):
        return [(line, time.time()) for line in self.lines.read(self.port)]

    def close(self):
        pass


class StorageRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / 'gateway.db')
        service = self.service = gateway_service.GatewayService()
        service.buf = GatewayBuffer(self.path, 100)
        self.addCleanup(service.buf.close)
        self.conn = service.buf.conn
        service.identity = identity.WireIdentity(self.conn)
        self.conn.execute('PRAGMA busy_timeout=1')
        self.other = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.other.close)
        self.turns = DatabaseTurns(self.conn)
        service.ser = Mock()
        service.ser.write.side_effect = len
        service._update_restart_display = lambda now: False
        service._oled_locale = lambda: 'es'
        service._record_wifi_display = Mock()
        self.enterContext(patch.object(gateway_service.wifi_recovery_client, 'request',
                                       return_value={'phase': 'reconnecting'}))

    def test_radio_checkpoint_restarts_wal_without_changing_other_writer(self):
        self.service.db_path = self.path
        self.service.buf_max = 100
        self.other.execute('PRAGMA wal_autocheckpoint=512')

        def check(now):
            conn = self.service.buf.conn
            self.assertEqual(conn.execute('PRAGMA busy_timeout').fetchone(), (25,))
            self.assertEqual(conn.execute('PRAGMA synchronous').fetchone(), (2,))
            self.assertEqual(self.other.execute('PRAGMA wal_autocheckpoint').fetchone(), (512,))
            with self.other:
                self.other.execute('CREATE TABLE wal_probe(value INTEGER)')
                self.other.execute('INSERT INTO wal_probe VALUES(0)')
            self.assertEqual(self.other.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone(), (0, 0, 0))
            # La escritura de la radio no debe consolidar lo que dejó la copia.
            for writer in [self.other] * 31 + [conn]:
                with writer:
                    writer.execute('UPDATE wal_probe SET value=value+1')
            self.service._checkpoint_radio(now + 1, False)
            with self.other:
                self.other.execute('UPDATE wal_probe SET value=value+1')
            self.assertEqual(self.other.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone(), (0, 1, 1))
            self.assertEqual(conn.execute('SELECT value FROM wal_probe').fetchone(), (33,))
            self.assertEqual(conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))
            raise StopIteration

        self.service._portable_radio_tick = check
        with patch.object(gateway_service, 'MqttPublisher'), self.assertRaises(StopIteration):
            self.service.run()

    def test_checkpoint_retries_after_reader_releases_snapshot_without_another_write(self):
        self.conn.execute('PRAGMA wal_autocheckpoint=0')
        self.conn.execute('CREATE TABLE wal_probe(value INTEGER)')
        with self.conn:
            self.conn.execute('INSERT INTO wal_probe VALUES(0)')
        self.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.other.execute('BEGIN')
        self.assertEqual(self.other.execute('SELECT value FROM wal_probe').fetchone(), (0,))
        for _ in range(32):
            with self.conn:
                self.conn.execute('UPDATE wal_probe SET value=value+1')
        self.assertEqual(self.other.execute('SELECT value FROM wal_probe').fetchone(), (0,))
        self.service._checkpoint_radio(1, False)
        self.assertNotEqual(self.service._radio_checkpoint_changes, self.conn.total_changes)
        self.other.rollback()
        self.service._checkpoint_radio(2, False)
        self.assertEqual(self.service._radio_checkpoint_changes, self.conn.total_changes)
        with self.other:
            self.other.execute('UPDATE wal_probe SET value=value+1')
        self.assertEqual(self.other.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone(), (0, 1, 1))
        self.assertEqual(self.other.execute('SELECT value FROM wal_probe').fetchone(), (33,))
        self.assertEqual(self.other.execute('PRAGMA quick_check').fetchall(), [('ok',)])

    def test_radio_backlog_waits_for_restore_permission_before_drain(self):
        queue = self.radio_backlog(48)
        reader = ScheduledReader(self.service.ser)
        with patch.object(gateway_service.setup_state, 'runtime_write_access', return_value=nullcontext(False)):
            self.service._read_radio(reader, queue, self.turns)
        self.service.handle_rx_line.assert_not_called()
        self.assertEqual(len(queue), 48)
        self.assertEqual(self.conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))
        self.service._read_radio(reader, queue, self.turns)
        self.assertEqual(len(queue), 32)
        self.assertEqual(self.conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))

    def radio_backlog(self, count):
        self.conn.execute('PRAGMA wal_autocheckpoint=0')
        self.other.execute('PRAGMA wal_autocheckpoint=512')
        self.enterContext(patch.object(gateway_service.setup_state, 'runtime_write_access',
                                       side_effect=lambda: nullcontext(True)))
        self.service.radio_link_ready = lambda: True
        self.service.handle_rx_line = Mock()
        self.service.ser.in_waiting = 0
        self.service.ser.read.return_value = b''
        queue = self.service.buf.inbox.queue(f'radio:{self.service.net_id}', 256)
        for i in range(count):
            self.assertTrue(queue.append(f'[rx] #{i}'))
        return queue

    def test_radio_drain_returns_to_small_turns_as_the_backlog_falls(self):
        queue = self.radio_backlog(129)
        reader = ScheduledReader(self.service.ser)
        for remaining in (65, 33, 17, 1, 0):
            self.service._read_radio(reader, queue, self.turns)
            self.assertEqual(len(queue), remaining)
        self.assertEqual([args[0][0] for args in self.service.handle_rx_line.call_args_list],
                         [f'[rx] #{i}' for i in range(129)])
        self.assertEqual(self.conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))

    def test_radio_turns_leave_checkpoints_outside_frame_processing(self):
        queue = self.radio_backlog(31)
        reader = ScheduledReader(self.service.ser)
        observed = []

        def read(size):
            observed.append(self.conn.execute('PRAGMA wal_autocheckpoint').fetchone()[0])
            self.assertEqual(self.conn.execute('PRAGMA synchronous').fetchone(), (2,))
            self.assertEqual(self.other.execute('PRAGMA wal_autocheckpoint').fetchone(), (512,))
            return b''

        self.service.ser.read.side_effect = read
        self.service._read_radio(reader, queue, self.turns)
        self.assertEqual(len(queue), 15)
        for i in range(31, 64):
            self.assertTrue(queue.append(f'[rx] #{i}'))
        for remaining in (32, 16, 0):
            self.service._read_radio(reader, queue, self.turns)
            self.assertEqual(len(queue), remaining)
        self.assertEqual(observed, [0, 0, 0, 0])

    def test_radio_checkpoint_retries_after_denial_even_on_empty_queue(self):
        self.radio_backlog(0)
        changes = []

        def authorize(action, name, value, database, source):
            if action == sqlite3.SQLITE_PRAGMA and name == 'wal_checkpoint':
                changes.append(value)
                if len(changes) <= 2:
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.conn.set_authorizer(authorize)
        try:
            with self.assertLogs('modulinkr.gateway', 'WARNING') as logs:
                self.service._checkpoint_radio(10, False)
                self.service._checkpoint_radio(11, False)
            self.assertNotEqual(self.service._radio_checkpoint_changes, self.conn.total_changes)
            with self.assertLogs('modulinkr.gateway', 'INFO') as resumed:
                self.service._checkpoint_radio(12, False)
            self.assertIn('event=radio.checkpoint_resumed', resumed.output[0])
            self.assertEqual(self.service._radio_checkpoint_changes, self.conn.total_changes)
        finally:
            self.conn.set_authorizer(None)
        self.assertEqual(changes, ['PASSIVE', 'PASSIVE', 'PASSIVE'])
        self.assertEqual(len(logs.records), 1)
        self.assertIn(f'sqlite_errorcode={sqlite3.SQLITE_AUTH}', logs.output[0])
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.conn.execute('PRAGMA synchronous').fetchone(), (2,))

    def test_checkpoint_waits_for_restore_permission_and_a_closed_transaction(self):
        self.radio_backlog(0)
        with patch.object(gateway_service.setup_state, 'runtime_write_access', return_value=nullcontext(False)):
            self.service._checkpoint_radio(1, False)
        self.assertEqual(self.service._radio_checkpoint_changes, -1)
        self.conn.execute('BEGIN IMMEDIATE')
        self.service._checkpoint_radio(2, False)
        self.assertEqual(self.service._radio_checkpoint_changes, -1)
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.service._checkpoint_radio(3, False)
        self.assertEqual(self.service._radio_checkpoint_changes, self.conn.total_changes)

    def test_checkpoint_runs_during_sustained_backlog_and_skips_clean_turns(self):
        self.radio_backlog(48)
        self.service._checkpoint_radio(0, True)
        before = self.conn.total_changes
        with self.conn:
            self.conn.execute('INSERT INTO gateway_airtime(ts,toa_ms) VALUES(1,1)')
        self.service._checkpoint_radio(1, True)
        self.assertEqual(self.service._radio_checkpoint_changes, before)
        self.service._checkpoint_radio(5, True)
        self.assertEqual(self.service._radio_checkpoint_changes, before + 1)
        self.service._checkpoint_radio(15, True)
        self.assertEqual(self.service._radio_checkpoint_at, 5)
        with self.conn:
            self.conn.execute('INSERT INTO gateway_airtime(ts,toa_ms) VALUES(2,1)')
        self.service._checkpoint_radio(5.5, False)
        self.assertEqual(self.service._radio_checkpoint_changes, before + 2)

    def test_disconnected_radio_preserves_checkpoint_policy_without_draining(self):
        self.radio_backlog(48)
        self.service.db_path = self.path
        self.service.buf_max = 100
        self.service._portable_radio_tick = Mock()

        def check_disconnect():
            self.assertEqual(self.service.buf.conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))
            self.assertEqual(self.service.handle_rx_line.call_count, 16)

        def reconnect():
            self.assertEqual(self.service.buf.conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))
            queue = self.service.buf.inbox.queue(f'radio:{self.service.net_id}', 256)
            self.assertEqual(len(queue), 32)
            raise StopIteration

        self.service._record_radio_disconnect = Mock(side_effect=check_disconnect)
        self.service.ser.read.side_effect = gateway_service.serial.SerialException('disconnected')
        self.service._open_serial = reconnect
        with patch.object(gateway_service, 'MqttPublisher'), self.assertRaises(StopIteration):
            self.service.run()
        self.service._record_radio_disconnect.assert_called_once()

    def test_full_radio_queue_accepts_one_serial_burst_in_order(self):
        queue = self.radio_backlog(256)
        reader = ScheduledReader(self.service.ser)
        lines = [f'[rx] #{i} len=13 rssi=-100 snr=0 hex=' + '00' * 13 for i in range(256, 320)]
        burst = ('\n'.join(lines) + '\n').encode()
        self.assertEqual(len(burst), 4096)
        self.service.ser.in_waiting = len(burst)
        self.service.ser.read.return_value = burst
        self.service._read_radio(reader, queue, self.turns)
        self.service.ser.read.assert_called_once_with(4096)
        self.assertEqual(self.service.n_drop, 0)
        self.assertEqual(len(queue), 256)
        self.assertEqual(self.service.handle_rx_line.call_count, 64)
        self.service.ser.read.return_value = b''
        for _ in range(10):
            self.service._read_radio(reader, queue, self.turns)
        self.assertFalse(queue)
        received = [call.args[0] for call in self.service.handle_rx_line.call_args_list]
        self.assertEqual(received, [f'[rx] #{i}' for i in range(256)] + lines)
        self.assertEqual(self.conn.execute('PRAGMA wal_autocheckpoint').fetchone(), (0,))

    def test_intermediate_read_preserves_backlog_limit_and_order(self):
        self.radio_backlog(48)
        service = self.service
        service.db_path = self.path
        service.buf_max = 100
        service._portable_radio_tick = Mock(side_effect=[None, StopIteration])
        service.push_radio = Mock()
        service.send_beacon = Mock(return_value=False)
        service.push_oled = Mock()
        service._heartbeat = Mock()
        service._advance_radio_controls = Mock()
        service._drain_runtime_controls = Mock()
        service.ser.in_waiting = 4096
        service.ser.read.side_effect = [b'[rx] #48\n', b'[rx] #49\n']
        clock = Mock(wraps=time)
        clock.monotonic.return_value = 100
        mqtt = Mock()
        mqtt.drain_nbiot.side_effect = lambda: setattr(clock.monotonic, 'return_value', 100.15)
        with patch.object(radio_rx_parser, 'SerialPortReader', ScheduledReader), \
                patch.object(gateway_service, 'MqttPublisher', return_value=mqtt), \
                patch.object(gateway_service, 'time', clock), self.assertRaises(StopIteration):
            service.run()
        self.assertEqual(service.ser.read.call_count, 2)
        mqtt.drain.assert_called_once()
        self.assertEqual(service.handle_rx_line.call_count, 16)
        with self.subTest(stage='restart'):
            buf = GatewayBuffer(self.path, 100)
            self.addCleanup(buf.close)
            queue = buf.inbox.queue(f'radio:{service.net_id}', 256)
            remaining = [row[0] if isinstance(row, list) else row for row in queue.drain()]
            self.assertEqual(remaining, [f'[rx] #{i}' for i in range(16, 50)])

    def test_full_serial_fifo_resumes_in_order_and_stops_without_another_read(self):
        port = self.service.ser
        port.in_waiting = 8192
        port.read.side_effect = [
            b'first\n'.ljust(4096, b'\n'), b'second\n'.ljust(4096, b'\n'), b'third\n', b'fourth\n',
        ]
        with patch.object(radio_rx_parser, 'SERIAL_QUEUE_BLOCKS', 2):
            reader = radio_rx_parser.SerialPortReader(port)
            try:
                for index, expected in enumerate(('first', 'second')):
                    with reader._condition:
                        self.assertTrue(reader._condition.wait_for(lambda: len(reader._blocks) == 2, 2))
                        self.assertEqual(port.read.call_count, index + 2)
                    (line, stamp), = reader.read(0)
                    self.assertIsNotNone(stamp)
                    self.assertEqual(line, expected)
                with reader._condition:
                    self.assertTrue(reader._condition.wait_for(lambda: len(reader._blocks) == 2, 2))
            finally:
                with self.assertLogs('modulinkr.gateway', 'WARNING') as logs:
                    reader.close()
            self.assertIn('pending_bytes=13', logs.output[0])
            self.assertFalse(reader._thread.is_alive())
            self.assertEqual(port.read.call_count, 4)
            self.assertTrue(all(call.args == (4096,) for call in port.read.call_args_list))

    def test_serial_turn_groups_partial_lines_up_to_the_byte_limit(self):
        port = self.service.ser
        port.in_waiting = 4096
        port.read.side_effect = [
            b'a', b'b\nc', b'd\n'.ljust(4092, b'\n'), b'e\n', OSError('disconnected'),
        ]
        clock = Mock()
        clock.time.side_effect = [100, 101, 102, 103]
        with patch.object(radio_rx_parser, 'time', clock):
            reader = radio_rx_parser.SerialPortReader(port)
            self.addCleanup(reader.close)
            reader._thread.join(2)
        self.assertFalse(reader._thread.is_alive())
        self.assertEqual(list(reader.read(0)), [('ab', 101), ('cd', 102)])
        self.assertEqual(list(reader.read(0)), [('e', 103)])
        with self.assertRaisesRegex(OSError, 'disconnected'):
            reader.read(0)

    def test_idle_serial_reader_stops_and_propagates_read_errors(self):
        port = self.service.ser
        port.in_waiting = 0
        started = threading.Event()
        release = threading.Event()

        def read(size):
            started.set()
            release.wait(2)
            raise OSError('input failed')

        port.read.side_effect = read
        reader = radio_rx_parser.SerialPortReader(port)
        try:
            self.assertTrue(started.wait(2))
            self.assertEqual(reader.read(0), ())
            release.set()
            with self.assertRaisesRegex(OSError, 'input failed'):
                reader.read(2)
        finally:
            release.set()
            reader.close()
        self.assertFalse(reader._thread.is_alive())
        port.read.assert_called_once_with(1)
        port.write.assert_not_called()

    def test_serial_reader_failure_at_start_closes_port_and_storage(self):
        self.service.db_path = self.path
        self.service.buf_max = 100
        self.service._portable_radio_tick = Mock()
        with patch.object(gateway_service, 'MqttPublisher'), \
                patch.object(threading.Thread, 'start', side_effect=RuntimeError('start failed')), \
                self.assertRaisesRegex(RuntimeError, 'start failed'):
            self.service.run()
        self.service.ser.close.assert_called_once()
        self.service.mqtt.stop.assert_called_once()
        with self.assertRaises(sqlite3.ProgrammingError):
            self.service.buf.conn.execute('SELECT 1')

    def test_reopening_port_keeps_partial_line_on_old_connection(self):
        service = self.service
        service.db_path = self.path
        service.buf_max = 100
        service._portable_radio_tick = Mock(side_effect=[None] * 8 + [AssertionError('no reconnect')])
        service._record_radio_disconnect = Mock()
        service._drain_runtime_controls = Mock()
        service._advance_radio_controls = Mock()
        service._heartbeat = Mock()
        service.push_oled = Mock()
        service.push_radio = Mock()
        service.send_beacon = Mock(return_value=False)
        old = service.ser
        old.in_waiting = 4096
        old.read.side_effect = [b'first\npartial', gateway_service.serial.SerialException('unplugged')]
        new = Mock(in_waiting=4096)
        new.read.side_effect = [b'second\n', gateway_service.serial.SerialException('unplugged')]
        delivered = []

        def reconnect():
            old.close.assert_called_once()
            if service._record_radio_disconnect.call_count == 2:
                raise StopIteration
            service.ser = new
            return True

        service._open_serial = reconnect
        service.handle_rx_line = lambda line: delivered.append((line, service.ser))
        with patch.object(gateway_service, 'MqttPublisher'), \
                patch.object(gateway_service.setup_state, 'runtime_write_access', side_effect=lambda: nullcontext(True)), \
                self.assertLogs('modulinkr.gateway', 'WARNING') as logs, self.assertRaises(StopIteration):
            service.run()
        self.assertEqual(delivered, [('first', old), ('second', new)])
        self.assertTrue(any('partial_bytes=7' in message for message in logs.output))
        self.assertEqual(service._record_radio_disconnect.call_count, 2)
        new.close.assert_called_once()

    def test_radio_configuration_failure_closes_resources(self):
        self.service.db_path = self.path
        self.service.buf_max = 100
        self.service._portable_radio_tick = Mock(side_effect=AssertionError)
        for setting in ('busy_timeout', 'wal_autocheckpoint'):
            with self.subTest(setting=setting):
                buf = GatewayBuffer(self.path, 100)
                self.addCleanup(buf.close)
                self.service.ser = Mock()

                def authorize(action, name, value, database, source):
                    if action == sqlite3.SQLITE_PRAGMA and name == setting and value is not None:
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                buf.conn.set_authorizer(authorize)
                with patch.object(gateway_service, 'GatewayBuffer', return_value=buf), \
                        patch.object(gateway_service, 'MqttPublisher'), self.assertRaises(sqlite3.DatabaseError) as error:
                    self.service.run()
                self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_AUTH)
                self.service.mqtt.stop.assert_called_once()
                self.service.ser.close.assert_called_once()
                with self.assertRaises(sqlite3.ProgrammingError):
                    buf.conn.execute('SELECT 1')

    def next_frame(self):
        payload = struct.pack('<HBB', 1, 0, 0)
        packet = bytearray([protocol.IDENTITY_SCHEMA_VERSION, 1, 7, 255, 7, 255,
                            1, 0, protocol.FRAME_NODE_PONG, 4, len(payload)])
        node = bytes.fromhex('010203040507')
        packet += node + bytes.fromhex(self.service.identity.uid) + bytes(8) + struct.pack('<I', 1)
        packet += node + struct.pack('<I', 1) + b'\x01\x00\x00' + payload
        packet += struct.pack('<H', protocol.crc16_modbus(packet))
        frame = protocol.parse_frame(packet)
        self.assertTrue(frame['identity_verified'])
        self.assertIs(self.service.identity.conn, self.conn)
        self.assertTrue(self.service.identity.accept(frame))
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.other.execute('SELECT uid FROM identity_bindings WHERE origin=7').fetchone(),
                         (node.hex(),))

    def probe(self, age):
        with self.other:
            return self.other.execute('INSERT INTO node_probe(origin,para_que,created_ts) VALUES(7,1,?)',
                                      (time.time() - age,)).lastrowid

    def states(self):
        return [r[0] for r in self.other.execute('SELECT state FROM node_probe ORDER BY id')]

    def wifi_counts(self):
        return tuple(self.other.execute('SELECT (SELECT COUNT(*) FROM operational_checkpoints WHERE key=?),'
                                        '(SELECT COUNT(*) FROM operational_events WHERE code=?)',
                                        ('gateway.wifi.recovery',) * 2).fetchone())

    def test_oled_busy_then_frame_and_refresh(self):
        self.other.execute('BEGIN IMMEDIATE')
        self.service.push_oled()
        self.other.rollback()
        self.service.ser.write.assert_called_once()
        self.assertEqual(self.wifi_counts(), (0, 0))
        self.next_frame()
        self.service.push_oled()
        self.service.push_oled()
        self.assertEqual(self.wifi_counts(), (1, 1))

    def test_expiry_busy_then_frame_and_radio_controls(self):
        self.probe(500)
        self.other.execute('BEGIN IMMEDIATE')
        self.service.probe_tick(10)
        self.other.rollback()
        self.assertEqual(self.states(), ['pending'])
        self.next_frame()
        self.service.migration_radio_profile = 'nuevo'
        with patch.object(gateway_service.setup_state, 'runtime_write_access', return_value=nullcontext(True)):
            self.assertTrue(self.turns.run('radio_controls', self.service._advance_radio_controls, 11))
        self.assertEqual(self.states(), ['timeout'])
        self.assertFalse(self.conn.in_transaction)

    def test_expiry_out_of_space_recovers_without_partial_changes(self):
        self.probe(500)
        second = self.probe(500)
        # Se limita solo la base de prueba. SQLite puede revertir toda la transacción por su cuenta.
        self.conn.execute('CREATE TABLE payload(data BLOB)')
        self.conn.execute(f"""CREATE TEMP TRIGGER fill_storage BEFORE UPDATE ON node_probe
            WHEN NEW.id={second} BEGIN INSERT INTO payload VALUES(zeroblob(4194304)); END""")
        limit = self.conn.execute('PRAGMA max_page_count').fetchone()[0]
        pages = self.conn.execute('PRAGMA page_count').fetchone()[0]
        self.conn.execute(f'PRAGMA max_page_count={pages}')
        with self.assertRaises(sqlite3.OperationalError) as failure:
            self.service.probe_tick(10)
        self.assertEqual(failure.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.states(), ['pending', 'pending'])
        self.conn.execute(f'PRAGMA max_page_count={limit}')
        self.conn.execute('DROP TRIGGER fill_storage')
        self.next_frame()
        self.service.probe_tick(11)
        self.assertEqual(self.states(), ['timeout', 'timeout'])

    def test_expiry_trigger_aborts_second_write(self):
        self.probe(500)
        second = self.probe(500)
        self.other.execute(f"""CREATE TRIGGER stop_expiry BEFORE UPDATE ON node_probe
            WHEN NEW.id={second} BEGIN SELECT RAISE(ABORT,'expiry_rejected'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'expiry_rejected'):
            self.service.probe_tick(10)
        self.assertEqual(self.states(), ['pending', 'pending'])
        self.assertFalse(self.conn.in_transaction)
        self.other.execute('DROP TRIGGER stop_expiry')
        self.next_frame()
        self.service.probe_tick(11)
        self.assertEqual(self.states(), ['timeout', 'timeout'])

    def test_oled_mid_write_failure(self):
        self.other.execute("""CREATE TRIGGER stop_wifi BEFORE INSERT ON operational_events
            BEGIN SELECT RAISE(ABORT,'wifi_rejected'); END""")
        self.service.push_oled()
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.wifi_counts(), (0, 0))
        self.next_frame()

    def test_oled_read_only_then_frame(self):
        self.conn.execute('PRAGMA query_only=ON')
        with self.assertLogs(gateway_service.LOG, level='WARNING') as output:
            self.service.push_oled()
        self.assertIn(f'event=wifi.recovery.log_unavailable sqlite_errorcode={sqlite3.SQLITE_READONLY}',
                      ' '.join(output.output))
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.wifi_counts(), (0, 0))
        self.conn.execute('PRAGMA query_only=OFF')
        self.next_frame()
        self.service.push_oled()
        self.assertEqual(self.wifi_counts(), (1, 1))

    def test_oled_busy_commit_then_frame(self):
        self.other.close()
        self.assertEqual(self.conn.execute('PRAGMA journal_mode=DELETE').fetchone(), ('delete',))
        self.other = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.other.close)
        self.other.execute('BEGIN')
        self.wifi_counts()
        trace = []
        self.conn.set_trace_callback(trace.append)
        self.service.push_oled()
        self.conn.set_trace_callback(None)
        self.other.rollback()
        self.assertIn('COMMIT', trace)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.wifi_counts(), (0, 0))
        self.next_frame()
        self.service.push_oled()
        self.assertEqual(self.wifi_counts(), (1, 1))

    def test_external_transaction_keeps_only_its_changes(self):
        self.probe(500)
        self.other.execute("""CREATE TRIGGER stop_wifi BEFORE INSERT ON operational_events
            BEGIN SELECT RAISE(ABORT,'wifi_rejected'); END""")
        self.conn.execute("UPDATE node_probe SET detail='external'")
        self.service.push_oled()
        self.assertTrue(self.conn.in_transaction)
        self.assertIsNone(self.conn.execute("SELECT key FROM operational_checkpoints WHERE key='gateway.wifi.recovery'").fetchone())
        self.service.buf.expire_probes(1)
        self.assertTrue(self.conn.in_transaction)
        self.assertEqual(self.states(), ['pending'])
        self.assertEqual(self.conn.execute('SELECT detail FROM node_probe').fetchone(), ('el nodo no contesto al sondeo',))
        self.conn.rollback()
        self.assertEqual(self.states(), ['pending'])

    def test_non_transient_turn_rejects_partial_result(self):
        self.probe(500)
        def operation():
            self.conn.execute("UPDATE node_probe SET state='done'")
            self.conn.execute('SELECT * FROM missing_table')
        with self.assertRaisesRegex(sqlite3.OperationalError, 'missing_table'):
            self.turns.run('radio_controls', operation)
        self.assertFalse(self.turns.waits)
        self.assertFalse(self.conn.in_transaction)
        self.next_frame()
        self.assertEqual(self.states(), ['pending'])

    def test_busy_turn_preserves_external_transaction(self):
        self.conn.execute('CREATE TEMP TABLE live (id INTEGER)')
        self.conn.executemany('INSERT INTO live VALUES (?)', [(1,), (2,)])
        reader = self.conn.execute('SELECT id FROM live')
        self.assertFalse(self.turns.run('cleanup', self.conn.execute, 'DROP TABLE live'))
        reader.close()
        self.assertTrue(self.conn.in_transaction)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM live').fetchone(), (2,))
        self.conn.rollback()

    def test_probe_reservation_precedes_transmission(self):
        self.probe(0)
        service = self.service
        service._config_hop = lambda origin: origin
        service._gw_sec_ts = lambda: 0
        service.sec_key = None
        def transmit(frame, **options):
            self.other.execute('BEGIN IMMEDIATE')
            return True
        service._tx = Mock(side_effect=transmit)
        service.probe_tick(10)
        self.other.rollback()
        service.probe_tick(11)
        service._tx.assert_called_once()
        self.assertEqual(self.states(), ['asking'])
        self.other.execute('BEGIN IMMEDIATE')
        response = dict(origin_id=7, probe_req=service._probe_req, probe_ready=True)
        self.assertFalse(self.turns.run('radio_receive', service.probe_on_pong, response))
        self.other.rollback()
        self.next_frame()
        service.probe_on_pong(response)
        self.assertEqual(self.states(), ['done'])
        self.assertFalse(service._pending_probes)

    def test_mid_status_write_and_independent_update(self):
        self.other.execute("""CREATE TRIGGER stop_parent BEFORE UPDATE OF parent_updated ON node_status
            BEGIN SELECT RAISE(ABORT,'invalid_parent'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'invalid_parent'):
            self.service.buf.status_update(7, 'heartbeat', parent_id=2)
        self.assertFalse(self.conn.in_transaction)
        self.next_frame()
        self.assertEqual(self.other.execute('SELECT count(*) FROM node_status WHERE origin=7').fetchone(), (0,))
        self.service.buf.status_update(7, 'heartbeat')
        self.assertEqual(self.other.execute('SELECT parent_id FROM node_status WHERE origin=7').fetchone(), (None,))

    def test_read_error_is_not_an_empty_queue(self):
        import gateway_metrics
        import operational_events
        import firmware_network
        publisher = Mock(buf=self.service.buf)
        with self.conn:
            self.conn.execute('CREATE TABLE IF NOT EXISTS firmware_campaign_runtime(key TEXT,updated_at REAL)')
        self.other.close()
        self.assertEqual(self.conn.execute('PRAGMA journal_mode=DELETE').fetchone(), ('delete',))
        self.other = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.other.close)
        self.other.execute('BEGIN EXCLUSIVE')
        for operation, args in ((operational_events.publish, (publisher,)),
                                (gateway_metrics.publish_observations, (publisher,)),
                                (firmware_network.enabled, (self.conn,)),
                                (identity.blocking_reason, (self.conn, 7))):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(sqlite3.OperationalError) as failure:
                    operation(*args)
                self.assertEqual(failure.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.other.rollback()
        publisher._publish.assert_not_called()
        self.next_frame()

    @staticmethod
    def io_error():
        error = sqlite3.OperationalError('disk I/O error')
        error.sqlite_errorcode = sqlite3.SQLITE_IOERR_WRITE
        return error

    def test_failed_close_does_not_schedule_a_retry_on_a_discarded_connection(self):
        self.probe(5)
        for code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_IOERR_WRITE):
            with self.subTest(code=code):
                conn = gateway_connect(self.path)
                self.addCleanup(conn.close)
                turns = DatabaseTurns(conn)
                close = conn.close
                failure = sqlite3.OperationalError('close_failed')
                failure.sqlite_errorcode = code

                def fail_close():
                    close()
                    raise failure

                def write():
                    with conn:
                        conn.execute("UPDATE node_probe SET state='done'")
                        raise self.io_error()

                with patch.object(conn, 'rollback', side_effect=self.io_error()) as rollback, \
                        patch.object(conn, 'close', side_effect=fail_close) as closing, \
                        self.assertRaises(TransactionRecoveryError) as caught:
                    turns.run('probe', write, retry_io=True)
                self.assertEqual(rollback.call_count, 2)
                closing.assert_called_once_with()
                self.assertIs(caught.exception.connection, conn)
                self.assertIs(caught.exception.__cause__, failure)
                self.assertFalse(turns.waits)
                self.assertEqual(self.states(), ['pending'])

    def test_io_retry_preserves_rejection_and_does_not_change_a_newer_attempt(self):
        for campaign in (False, True):
            for replaced in (False, True):
                with self.subTest(campaign=campaign, replaced=replaced):
                    with self.conn:
                        self.conn.execute('DELETE FROM fw_bcast_install')
                        self.conn.execute('DELETE FROM fw_bcast')
                        self.conn.execute("""INSERT INTO fw_bcast
                            (id,xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts,target)
                            VALUES(1,123,'image','1.2.3',160,?,128,10,?,10,11,?)""",
                            ('01' * 32, 'ready' if campaign else 'installing', None if campaign else 1))
                        if campaign:
                            self.conn.execute("""INSERT INTO fw_bcast_install(bcast_id,origin,created_ts,updated_ts,state)
                                VALUES(1,1,10,11,'installing')""")
                    table = 'fw_bcast_install' if campaign else 'fw_bcast'
                    query = f'SELECT state,updated_ts,detail FROM {table}'
                    self.service._radio_received_at = 12
                    event = 'install_rejection_1_123'
                    with patch.object(type(self.conn), 'commit', side_effect=self.io_error()):
                        self.service._record_install_rejection(dict(origin_id=1, fw_xfer=123, fw_status=1,
                                                                    fw_detail='invalid_image'))
                    self.assertFalse(self.conn.in_transaction)
                    self.assertEqual(self.other.execute(query).fetchone(), ('installing', 11, None))
                    self.assertIn(event, self.service._radio_writes)
                    if replaced:
                        with self.other:
                            self.other.execute(f'UPDATE {table} SET updated_ts=13')
                    with patch('sqlite_contention.time.monotonic', return_value=time.monotonic() + 1):
                        self.service._retry_radio_event(event)
                    state, stamp, detail = self.other.execute(query).fetchone()
                    if replaced:
                        self.assertEqual((state, stamp, detail), ('installing', 13, None))
                    else:
                        self.assertEqual((state, stamp), ('failed', 12))
                        self.assertTrue(detail.endswith('invalid_image'))
                    self.assertFalse(self.service._radio_writes)
                    self.assertFalse(self.service._radio_turns.waits)
                    self.service.ser.write.assert_not_called()

    def test_radio_identity_io_retry_keeps_observation_without_repeating_link_reset(self):
        service = self.service
        service._reset_radio_link = Mock()
        query = 'SELECT version,ts FROM radio_identity'
        with patch.object(time, 'monotonic', return_value=100) as clock, patch.object(time, 'time', return_value=10):
            with patch.object(type(self.conn), 'execute', side_effect=self.io_error()) as attempt:
                service.handle_rx_line('ModuLinkr/gateway-radio v1.2.3')
                self.assertIn('radio_identity', service._radio_writes)
                service._retry_radio_event('radio_identity')
                attempt.assert_called_once()
                clock.return_value += 1
                service._retry_radio_event('radio_identity')
                self.assertEqual(attempt.call_count, 2)
            self.assertEqual(self.other.execute(query).fetchall(), [])
            clock.return_value += 1
            service._retry_radio_event('radio_identity')
        self.assertEqual(self.other.execute(query).fetchall(), [('1.2.3', 10)])
        service._reset_radio_link.assert_called_once()
        self.assertFalse(service._radio_turns.waits)
        self.assertFalse(service._radio_writes)

    def test_radio_write_does_not_report_recovery_after_a_terminal_failure(self):
        error = sqlite3.OperationalError('busy')
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        store = Mock(side_effect=[error, sqlite3.IntegrityError('constraint')])
        with self.assertLogs('modulinkr', 'INFO') as logs:
            self.service._save_radio_event('radio_identity', store)
            with patch.object(time, 'monotonic', return_value=time.monotonic() + 1):
                self.service._retry_radio_event('radio_identity')
        self.assertTrue(any('event=radio.write_failed' in line for line in logs.output))
        self.assertFalse(any('event=sqlite.resumed' in line for line in logs.output))
        self.assertFalse(self.service._radio_turns.waits)
        self.assertFalse(self.service._radio_writes)

    def test_io_retry_requires_explicit_opt_in_and_only_repeats_the_receipt(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.turns.run('controls', Mock(side_effect=self.io_error()))
        self.assertFalse(self.turns.waits)

        def wrapped():
            try:
                raise self.io_error()
            except sqlite3.Error:
                raise ValueError('unavailable') from None

        store = Mock(side_effect=wrapped)
        self.service._save_radio_event('replacement_receipt', store)
        self.assertIn('replacement_receipt', self.service._radio_writes)
        store.side_effect = None
        with patch.object(time, 'monotonic', return_value=time.monotonic() + 1):
            self.service._retry_radio_event('replacement_receipt')
        self.assertEqual(store.call_count, 2)
        self.assertFalse(self.service._radio_writes)

    def test_disconnect_io_retry_clears_old_radio_and_reports_once_before_reopening(self):
        service = self.service
        service.db_path, service.buf_max = self.path, 100
        service._drain_runtime_controls = Mock()
        service._heartbeat = Mock()
        clock = self.enterContext(patch.object(time, 'monotonic', return_value=100))
        original = service._record_radio_disconnect
        pulses = []

        def disconnect():
            if service._record_radio_disconnect.call_count == 1:
                with self.other:
                    self.other.execute("INSERT INTO radio_identity VALUES(1,'old','port',10)")
                raise self.io_error()
            original()

        def advance(_):
            pulses.append(service._heartbeat.call_count)
            clock.return_value += 1

        service._record_radio_disconnect = Mock(side_effect=disconnect)
        service._open_serial = Mock(return_value=False)
        service._portable_radio_tick = Mock(side_effect=[None, None, None, StopIteration])
        with patch.object(gateway_service, 'MqttPublisher'), \
                patch.object(radio_rx_parser, 'SerialPortReader') as reader, \
                patch.object(time, 'sleep', side_effect=advance), self.assertRaises(StopIteration):
            reader.return_value.read.side_effect = gateway_service.serial.SerialException('unplugged')
            service.run()
        self.assertEqual(service._record_radio_disconnect.call_count, 2)
        service._open_serial.assert_called_once()
        self.assertEqual(pulses, [1, 2])
        self.assertIsNone(self.other.execute('SELECT version FROM radio_identity').fetchone())

    def test_install_status_failure_never_repeats_frame(self):
        import test_firmware_install_check as fixture
        for campaign in (False, True):
            with self.subTest(campaign=campaign):
                install = fixture.InstallTests()
                self.addCleanup(install.doCleanups)
                install.setUp()
                conn = install.buf.conn
                conn.execute('PRAGMA busy_timeout=1')
                other = sqlite3.connect(install.buf.db_path, timeout=0)
                self.addCleanup(other.close)
                tick = install.gw.bcast_install_tick
                table = 'fw_bcast'
                if campaign:
                    with conn:
                        conn.execute("UPDATE fw_bcast SET target=NULL,state='ready'")
                        conn.execute("INSERT INTO fw_bcast_install(bcast_id,origin,state,created_ts) VALUES(1,1,'pending',?)",
                                     (time.time(),))
                    tick = install.gw.campaign_broadcast_install_tick
                    table = 'fw_bcast_install'
                tick(10)
                install.reply()
                def accept(frame):
                    self.assertEqual(frame[protocol.OFF_FRAME_TYPE], protocol.FRAME_FW_INSTALL)
                    other.execute('BEGIN IMMEDIATE')
                    return True
                install.gw._tx = Mock(side_effect=accept)
                with self.assertRaises(sqlite3.OperationalError):
                    tick(12)
                other.rollback()
                self.assertFalse(conn.in_transaction)
                self.assertEqual(other.execute(f'SELECT state FROM {table}').fetchone(), ('installing',))
                tick(15)
                install.gw._tx.assert_called_once()

    def test_assignment_receipt_is_not_posted_twice(self):
        import mqtt_identity_service
        with self.conn:
            self.conn.execute("""INSERT INTO identity_address_assignments
                (operation_id,uid,previous_origin,origin,previous_boot,expires,config_hash,supernode,state,mqtt_pending)
                VALUES ('operation','010203040507',6,7,1,1,'hash',0,'confirmed',1)""")
        worker = mqtt_identity_service.MqttIdentityService(self.path, self.service.identity.uid, Mock())
        worker.request = Mock(return_value=dict(operation_id='operation', state='confirmed', policy_applied=True))
        self.other.execute("""CREATE TRIGGER stop_confirmation BEFORE UPDATE ON identity_address_assignments
            BEGIN SELECT RAISE(ABORT,'assignment_failed'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'assignment_failed'):
            worker.synchronize_address_assignments()
        self.assertEqual(self.other.execute('SELECT mqtt_pending FROM identity_address_assignments').fetchone(), (1,))
        self.other.execute('DROP TRIGGER stop_confirmation')
        worker.synchronize_address_assignments()
        worker.request.assert_called_once()
        self.assertEqual(self.other.execute('SELECT mqtt_pending FROM identity_address_assignments').fetchone(), (0,))

    def test_firmware_request_retries_after_definite_rejection(self):
        import firmware_network as network
        import firmware_network_wire as wire
        with self.conn:
            network.initialize(self.conn)
            identity.observe(self.conn, 7, '010203040507', 1)
            self.conn.execute("""INSERT INTO firmware_network_requests
                (campaign_id,device_uid,op,body,via,path_json,expires,wire)
                VALUES ('job','010203040507',?,X'','nbiot','[7]',2000,X'01')""", (wire.RELEASE,))
        self.other.execute("""CREATE TRIGGER stop_dispatch BEFORE UPDATE OF attempts ON firmware_network_requests
            BEGIN SELECT RAISE(ABORT,'dispatch_failed'); END""")
        self.service.mqtt = Mock(connected=True)
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'dispatch_failed'), self.conn:
            network._transmit(self.service, 1000, reserve=True)
        self.service.mqtt.publish_command.assert_not_called()
        self.other.execute('DROP TRIGGER stop_dispatch')
        self.service.mqtt.publish_command.side_effect = [False, True]
        with self.conn:
            self.assertFalse(network._transmit(self.service, 1001, reserve=True))
        reservation = 'SELECT sent_at, attempts FROM firmware_network_requests'
        self.assertEqual(self.other.execute(reservation).fetchone(), (0, 0))
        with self.conn:
            self.assertTrue(network._transmit(self.service, 1002, reserve=True))
        self.assertEqual(self.other.execute(reservation).fetchone(), (1002, 1))
        self.assertEqual(self.service.mqtt.publish_command.call_count, 2)

    def test_uncertain_publication_keeps_the_attempt_until_protocol_retry(self):
        import firmware_network as network
        import firmware_network_wire as wire
        import mesh_config
        from mqtt_publisher import MqttPublisher, PublicationOutcome

        publisher = MqttPublisher(self.service.buf)
        publisher.connected = True
        publisher.deployment = self.service.identity.uid
        self.service.mqtt = publisher
        publisher.publish_command_outcome = Mock(return_value=PublicationOutcome.UNKNOWN)
        with self.conn:
            network.initialize(self.conn)
            identity.observe(self.conn, 7, '010203040507', 1)
            self.conn.execute("""INSERT INTO firmware_network_requests
                (campaign_id,device_uid,op,body,via,path_json,expires,wire)
                VALUES ('job','010203040507',?,X'','nbiot','[7]',2000,X'01')""", (wire.RELEASE,))
        for now in (1000, 1000.01):
            with self.conn:
                self.assertFalse(network._transmit(self.service, now))
        self.assertEqual(self.other.execute('SELECT attempts FROM firmware_network_requests').fetchone(), (1,))
        publisher.publish_command_outcome.assert_called_once()

        publisher.publish_command_outcome.reset_mock()
        with self.other:
            self.other.execute("""INSERT INTO config_read(origin,created_ts,state,transport,route_json,publisher)
                VALUES(7,1000,'pending','nbiot','[7]',7)""")
        mesh_config.tick(self.service, 1000)
        mesh_config.tick(self.service, 1000.01)
        publisher.publish_command_outcome.assert_called_once()
        self.assertEqual(self.other.execute('SELECT state FROM config_read').fetchone(), ('pending',))
        publisher.publish_command_outcome.return_value = PublicationOutcome.QUEUED
        mesh_config.tick(self.service, 1000 + mesh_config.RETRY_S)
        self.assertEqual(publisher.publish_command_outcome.call_count, 2)
        self.assertEqual(self.other.execute('SELECT state FROM config_read').fetchone(), ('reading',))

    def test_status_read_resumes_after_exclusive_lock(self):
        self.other.close()
        self.conn.execute('PRAGMA journal_mode=DELETE')
        self.other = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.other.close)
        self.other.execute('BEGIN EXCLUSIVE')
        self.assertFalse(self.turns.run('read', self.service.buf.probe_next))
        self.other.rollback()
        self.next_frame()
        self.assertIsNone(self.service.buf.probe_next())

    def test_migration_queue_and_reference_are_atomic(self):
        service = self.service
        migration = service.buf.migration_create(1, {}, {}, 1, 1, 2)
        service.buf.seed_migration_distribution(migration, [7])
        service.migration_load()
        service._patch_network_profile = lambda text, profile: text
        for now, table, state in ((10, 'config_read', 'leyendo'), (20, 'config_push', 'enviando')):
            with self.subTest(table=table):
                self.other.execute("""CREATE TRIGGER stop_reference BEFORE UPDATE ON net_migration_reparto
                    BEGIN SELECT RAISE(ABORT,'reference_failed'); END""")
                with self.assertRaisesRegex(sqlite3.IntegrityError, 'reference_failed'):
                    service.migration_distribution_tick(now)
                self.assertFalse(self.conn.in_transaction)
                self.assertEqual(self.other.execute(f'SELECT count(*) FROM {table}').fetchone(), (0,))
                self.other.execute('DROP TRIGGER stop_reference')
                service.migration_distribution_tick(now + 4)
                self.assertFalse(self.conn.in_transaction)
                self.assertEqual(self.other.execute(f'SELECT count(*) FROM {table}').fetchone(), (1,))
                self.assertEqual(self.other.execute('SELECT state FROM net_migration_reparto').fetchone(), (state,))
                if table == 'config_read':
                    with self.other:
                        self.other.execute("UPDATE config_read SET state='done',config='{}'")

        service.migration_distribution_tick(28)
        self.assertEqual(self.other.execute('SELECT state FROM net_migration_reparto').fetchone(), ('enviando',))
        with self.other:
            self.other.execute("UPDATE config_push SET state='done'")
        service.migration_distribution_tick(32)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.other.execute('SELECT state FROM net_migration_reparto').fetchone(), ('done',))
        self.assertEqual(self.other.execute('SELECT count(*) FROM config_push').fetchone(), (1,))

    def test_quiet_window_is_not_announced_before_reservation(self):
        service = self.service
        service._clock_ok = lambda: True
        service._tx = Mock(return_value=True)
        with self.other:
            self.other.execute("INSERT INTO quiet_req(duration_s,state,created_ts) VALUES(5,'pending',?)", (time.time(),))
        self.other.execute('BEGIN IMMEDIATE')
        with self.assertRaises(sqlite3.OperationalError):
            service.quiet_tick(10)
        self.other.rollback()
        self.assertIsNone(service.quiet)
        self.assertFalse(self.conn.in_transaction)
        service._tx.assert_not_called()
        self.next_frame()
        service.quiet_tick(11)
        self.assertEqual(self.other.execute('SELECT state FROM quiet_req').fetchone(), ('running',))
        service._tx.assert_called_once()

    def test_record_config_commit_after_radio_submission(self):
        service = self.service
        service._config_hop = lambda origin: origin
        service._gw_sec_ts = lambda: 0
        service.sec_key = None
        with self.other:
            self.other.execute("""INSERT INTO config_push(id,origin,config,created_ts,state)
                VALUES(1,7,'{}',?,'sending')""", (time.time(),))
        service.cfg_tx = dict(origin=7, push_id=1, xfer=1, total_len=2, sha=bytes(32),
                              pending=set(), phase='sending', vence=100)
        def transmit(frame, **options):
            self.other.execute('BEGIN IMMEDIATE')
            return True
        service._tx = Mock(side_effect=transmit)
        with self.assertRaises(sqlite3.OperationalError):
            service.config_tick(10)
        self.other.rollback()
        self.assertFalse(self.conn.in_transaction)
        self.next_frame()
        service.config_tick(11)
        self.assertEqual(self.other.execute('SELECT state FROM config_push').fetchone(), ('committing',))
        service._tx.assert_called_once()

    def test_borrowed_turn_rolls_back_only_its_failed_work(self):
        self.probe(500)
        self.conn.execute("UPDATE node_probe SET detail='outer'")
        def operation():
            self.conn.execute("UPDATE node_probe SET state='done'")
            self.conn.execute('SELECT * FROM missing_table')
        with self.assertRaises(sqlite3.OperationalError):
            self.turns.run('probe', operation)
        self.assertTrue(self.conn.in_transaction)
        self.assertEqual(self.conn.execute('SELECT detail,state FROM node_probe').fetchone(), ('outer', 'pending'))
        self.conn.rollback()


class TelemetryCustodyTests(unittest.TestCase):
    def setUp(self):
        from test_return_route import ReturnRouteTests

        receiver = ReturnRouteTests()
        self.addCleanup(receiver.doCleanups)
        receiver.setUp()
        self.service, self.telemetry, self.now = receiver.telemetry_receiver()
        self.conn = receiver.buf.conn
        self.other = receiver.writer()
        self.addCleanup(self.other.close)

    def test_delivery_and_sample_commit_once_before_ack(self):
        commits = 0
        writes = {}

        def trace(sql):
            nonlocal commits
            if sql == 'COMMIT':
                commits += 1
            elif sql.startswith('INSERT INTO delivery_routes'):
                writes['route'] = commits
            elif sql.split()[:3] == ['INSERT', 'INTO', 'buffer']:
                writes['sample'] = commits

        def acknowledge(*args):
            self.assertFalse(self.conn.in_transaction)
            self.assertLess(writes['sample'], commits)
            self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [(7,)])
            self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [(7,)])
            self.assertEqual(args[:4], (1, 2, 7, protocol.ACK_OK))

        self.service.send_ack.side_effect = acknowledge
        self.conn.set_trace_callback(trace)
        try:
            self.telemetry(2, self.now, 7, 23.0, 1)
        finally:
            self.conn.set_trace_callback(None)
        self.service.send_ack.assert_called_once()
        self.assertEqual(writes['route'], writes['sample'])

    def test_failed_sample_rolls_back_route_and_event_before_retry(self):
        self.other.execute("""CREATE TRIGGER reject_sample BEFORE INSERT ON buffer
            BEGIN SELECT RAISE(ABORT, 'sample unavailable'); END""")
        self.telemetry(2, self.now, 7, 23.0, 1)
        self.service.send_ack.assert_not_called()
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [])
        self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [])
        events = "SELECT code FROM operational_events WHERE code='node.route.observed'"
        self.assertEqual(self.other.execute(events).fetchall(), [])
        self.other.execute('DROP TRIGGER reject_sample')
        self.telemetry(2, self.now, 7, 23.0, 2)
        self.service.send_ack.assert_called_once()
        self.assertEqual(self.other.execute(events).fetchall(), [('node.route.observed',)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [(7,)])

    def test_duplicate_updates_delivery_but_conflict_does_not(self):
        path = 'SELECT path_json FROM delivery_routes'
        self.telemetry(2, self.now, 7, 23.0, 1)
        self.telemetry(3, self.now, 7, 99.0, 2)
        self.assertEqual(self.other.execute(path).fetchall(), [('[1, 2, 255]',)])
        self.service.send_ack.assert_called_once()
        self.telemetry(3, self.now, 7, 23.0, 3)
        self.assertEqual(self.other.execute(path).fetchall(), [('[1, 3, 255]',)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [(7,)])
        self.assertEqual(self.service.send_ack.call_args.args[:4], (1, 3, 7, protocol.ACK_OK))

    def test_route_cadence_uses_only_previous_captures(self):
        for seq, age in enumerate((70, 60, 0), 1):
            self.telemetry(2, self.now - age, seq, 23.0, seq)
        self.assertEqual(self.service.send_ack.call_count, 3)
        resumed = "SELECT origin FROM operational_events WHERE code='node.route.resumed'"
        self.assertEqual(self.other.execute(resumed).fetchall(), [(1,)])

    def test_route_failure_preserves_caller_and_allows_retry(self):
        self.telemetry(2, self.now - 1, 7, 23.0, 1)
        sample = dict(self.service.send_ack.call_args.args[-1], ts=self.now, seq=8)
        self.other.execute("""CREATE TRIGGER reject_route BEFORE UPDATE ON delivery_routes
            BEGIN SELECT RAISE(ABORT, 'route unavailable'); END""")
        self.conn.execute('BEGIN IMMEDIATE')
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.buf.accept(sample, -60, 8)
        self.assertTrue(self.conn.in_transaction)
        self.assertEqual(self.conn.execute('SELECT seq FROM delivery_routes').fetchall(), [(7,)])
        self.assertEqual(self.conn.execute('SELECT seq FROM buffer').fetchall(), [(7,)])
        self.conn.rollback()
        self.other.execute('DROP TRIGGER reject_route')
        self.assertTrue(self.service.buf.accept(sample, -60, 8))
        self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [(8,)])

    def test_busy_delivery_leaves_no_sample_until_retry(self):
        self.telemetry(2, self.now - 1, 7, 23.0, 1)
        sample = dict(self.service.send_ack.call_args.args[-1], ts=self.now, seq=8)
        self.other.execute('BEGIN IMMEDIATE')
        with self.assertRaises(sqlite3.OperationalError) as error:
            self.service.buf.accept(sample, -60, 8)
        self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertFalse(self.conn.in_transaction)
        self.assertTrue(self.other.in_transaction)
        self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [(7,)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [(7,)])
        self.other.rollback()
        self.assertTrue(self.service.buf.accept(sample, -60, 8))
        self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [(8,)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer ORDER BY seq').fetchall(), [(7,), (8,)])

    def test_denied_sample_commit_rolls_back_both_writes(self):
        self.telemetry(2, self.now - 1, 7, 23.0, 1)
        sample = dict(self.service.send_ack.call_args.args[-1], ts=self.now, seq=8)

        def authorize(action, name, value, database, source):
            if action == sqlite3.SQLITE_TRANSACTION and name == 'COMMIT':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.conn.set_authorizer(authorize)
        try:
            with self.assertRaises(sqlite3.DatabaseError) as error:
                self.service.buf.accept(sample, -60, 8)
            self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_AUTH)
        finally:
            self.conn.set_authorizer(None)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [(7,)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [(7,)])
        self.assertTrue(self.service.buf.accept(sample, -60, 8))
        self.assertEqual(self.other.execute('SELECT seq FROM delivery_routes').fetchall(), [(8,)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer ORDER BY seq').fetchall(), [(7,), (8,)])

    def test_port_reads_during_commit_but_only_service_persists_and_acknowledges(self):
        service = self.service
        frames = []
        with patch.object(service, 'handle_rx_line', side_effect=frames.append):
            for seq in (1, 2):
                self.telemetry(2, self.now, seq, 23.0, seq)
        chunks = iter([(frames[0] + '\n' + frames[1][:10]).encode(), (frames[1][10:] + '\n').encode()])
        committing = threading.Event()
        captured = threading.Event()
        during_commit = []
        worker = []
        owner = threading.get_ident()

        def read(size):
            if not committing.wait(2):
                raise TimeoutError('commit missing')
            data = next(chunks, None)
            if data is None:
                captured.set()
                raise gateway_service.serial.SerialException('unplugged')
            worker.append((threading.get_ident(), size))
            return data

        def trace(sql):
            if sql == 'COMMIT':
                committing.set()
                during_commit.append(captured.wait(2))

        service.ser = Mock(in_waiting=8192)
        service.ser.read.side_effect = read
        acks = []

        def acknowledge(*args):
            self.assertEqual(threading.get_ident(), owner)
            self.assertFalse(self.conn.in_transaction)
            seq = args[2]
            self.assertEqual(self.other.execute('SELECT seq FROM buffer WHERE seq=?', (seq,)).fetchone(), (seq,))
            acks.append((seq, service._radio_received_at))

        service.send_ack.side_effect = acknowledge
        clock = Mock()
        clock.time.side_effect = [self.now, self.now + 0.1]
        with patch.object(radio_rx_parser, 'time', clock):
            reader = radio_rx_parser.SerialPortReader(service.ser)
            self.addCleanup(reader.close)
            self.conn.set_trace_callback(trace)
            try:
                with self.conn:
                    self.conn.execute('INSERT INTO gateway_airtime(ts,toa_ms) VALUES(1,1)')
                self.assertEqual(during_commit, [True])
            finally:
                self.conn.set_trace_callback(None)
        self.assertEqual(len(worker), 2)
        self.assertEqual(len({t for t, _ in worker}), 1)
        self.assertTrue(all(t != owner and size == 4096 for t, size in worker))
        self.assertEqual(acks, [])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer').fetchall(), [])
        service.ser.write.assert_not_called()
        turns = DatabaseTurns(self.conn)
        # Ambos bloques caben en un turno, aunque la última línea esté partida.
        service._read_radio(reader, [], turns)
        self.assertEqual(len(acks), 2)
        self.assertEqual(acks, [(1, self.now), (2, self.now + 0.1)])
        with self.assertRaisesRegex(gateway_service.serial.SerialException, 'unplugged'):
            service._read_radio(reader, [], turns)

    def test_slow_tasks_poll_serial_and_resume_with_ordered_acks(self):
        service = self.service
        frames = []
        with patch.object(service, 'handle_rx_line', side_effect=frames.append):
            for seq in range(1, 5):
                self.telemetry(2, self.now, seq, 23.0, seq)
        burst = ('\n'.join(frames) + '\n').encode()
        split = burst.index(b'[rx] #3') + 12
        chunks = iter((burst[:split], burst[split:]))
        clock = Mock(wraps=time)
        elapsed = 0
        clock.monotonic.side_effect = lambda: 100 + elapsed / 1000
        polls, tasks, acks = [], [], []

        def read(size):
            self.assertFalse(service.buf.conn.in_transaction)
            polls.append(elapsed)
            return next(chunks, b'')

        def task(name, duration):
            def run(*args):
                nonlocal elapsed
                tasks.append(name)
                elapsed += duration
            return run

        def transmit(frame, *, confirmed, reply, sent):
            self.assertTrue(reply)
            self.assertEqual(frame[protocol.OFF_FRAME_TYPE], protocol.FRAME_ACK)
            self.assertFalse(service.buf.conn.in_transaction)
            seq = confirmed['seq']
            self.assertEqual(self.other.execute('SELECT seq FROM buffer WHERE seq=?', (seq,)).fetchone(), (seq,))
            acks.append((seq, elapsed))
            sent()
            return True

        service.db_path = service.buf.db_path
        service.buf_max = 100
        service.ser = Mock(in_waiting=4096)
        service.ser.read.side_effect = read
        service._radio_rx_ready = True
        service._tx = transmit
        service._gw_sec_ts = lambda: 0
        service.send_ack = gateway_service.GatewayService.send_ack.__get__(service)
        service._portable_radio_tick = Mock(side_effect=[None, StopIteration])
        service._update_restart_display = lambda now: False
        service.push_radio = Mock()
        service.send_beacon = Mock(return_value=False)
        service._drain_runtime_controls = task('controls', 140)
        service._advance_radio_controls = task('radio_controls', 120)
        service._heartbeat = task('heartbeat', 10)
        service.push_oled = task('oled', 10)
        mqtt = Mock()
        mqtt.drain_nbiot = task('receive', 130)
        mqtt.drain = task('publish', 150)
        with patch.object(radio_rx_parser, 'SerialPortReader', ScheduledReader), \
                patch.object(gateway_service, 'MqttPublisher', return_value=mqtt), \
                patch.object(gateway_service, 'time', clock), \
                patch.object(gateway_service.setup_state, 'runtime_write_access', side_effect=lambda: nullcontext(True)), \
                self.assertRaises(StopIteration):
            service.run()
        self.assertEqual(tasks, ['receive', 'controls', 'publish', 'radio_controls', 'heartbeat', 'oled'])
        self.assertEqual(polls, [0, 130, 270, 420, 540])
        self.assertEqual(acks, [(1, 0), (2, 130), (3, 270), (4, 420)])
        self.assertEqual(self.other.execute('SELECT seq FROM buffer ORDER BY seq').fetchall(), [(1,), (2,), (3,), (4,)])
