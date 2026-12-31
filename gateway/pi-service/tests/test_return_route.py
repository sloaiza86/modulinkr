"""Regresión de la ruta de retorno con el buffer SQLite y métodos del servicio."""
import ast
from contextlib import nullcontext
import sqlite3
from pathlib import Path
import sys
import struct
import tempfile
import time
import types
import unittest
import logging
from unittest.mock import Mock, patch


SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
import protocol
import identity
from buffer import GatewayBuffer, lora_return_path


# Se ejecutan los métodos originales sin abrir puertos serie ni conexiones MQTT.
source = ast.parse((SERVICE / "gateway_service.py").read_text())
service_class = next(n for n in source.body
                     if isinstance(n, ast.ClassDef) and n.name == "GatewayService")
names = {"_update_node_status", "_config_hop", "probe_tick", "_next_gw_seq"}
methods = [n for n in service_class.body
           if isinstance(n, ast.FunctionDef) and n.name in names]
assert {n.name for n in methods} == names
namespace = {"protocol": protocol, "time": time,
             "LOG": logging.getLogger(__name__), "PROBE_TIMEOUT_S": 6.0}
exec(compile(ast.Module(body=methods, type_ignores=[]),
             str(SERVICE / "gateway_service.py"), "exec"), namespace)


class ReturnRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.buf = GatewayBuffer(str(Path(tmp.name) / "buffer.db"))
        self.addCleanup(self.buf.close)
        for node in (1, 2, 3):
            identity.observe(self.buf.conn, node, f'{node:012x}', 1)
        self.buf.conn.commit()
        self.counter = 0
        self.sent = []
        self.gateway = types.SimpleNamespace(
            buf=self.buf, cfg_tx=None, cfg_rx=None,
            migration_note_rx=lambda origin: None,
            _probe_chk=time.monotonic() - 1, _probe_req=0, _pending_probes={},
            gw_seq=0, net_id=1, max_ttl=6, sec_key=None,
            _gw_sec_ts=lambda: 0, _tx=lambda frame, *, sent: self.sent.append(frame),
        )
        for name in names:
            setattr(self.gateway, name, types.MethodType(namespace[name], self.gateway))

    def receive(self, hop_src, origin=1, hop_dst=255, dest_id=255,
                frame_type=protocol.FRAME_TELEMETRY, *, admitted=True, received_at=None, **extra):
        self.counter += 1
        frame = {
            "origin_id": origin, "hop_src": hop_src,
            "hop_dst": hop_dst, "dest_id": dest_id,
            "frame_type": frame_type, "frame_type_name": "test",
            "identity_verified": True, "device_uid": f'{origin:012x}', "boot_id": 1,
            "tx_uid": f'{hop_src:012x}', "tx_boot": 1, "tx_counter": self.counter,
            **extra,
        }
        self.gateway._update_node_status(frame, -23.0, 12.5)
        if admitted:
            self.buf.learn_lora_return_route(frame, received_at)

    def test_relay_status_commits_once_and_preserves_signal_at_origin(self):
        db = self.buf.conn
        self.buf.status_update(1, 'direct', rssi=-75, snr=3, parent_id=3, hop_count=2, hop_src=3)
        prior = db.execute('SELECT signal_at FROM node_status WHERE origin=1').fetchone()[0]
        commits = []
        db.set_trace_callback(lambda sql: commits.append(sql) if sql == 'COMMIT' else None)
        try:
            self.receive(2, admitted=False)
        finally:
            db.set_trace_callback(None)
        self.assertEqual(commits, ['COMMIT'])
        origin, relay = db.execute("""SELECT last_seen, last_frame_type, rssi, snr, signal_at,
            parent_id, hop_count, last_hop_src FROM node_status WHERE origin IN (1,2) ORDER BY origin""")
        self.assertEqual(origin, (relay[0], 'test', -75, 3, prior, 3, 2, 3))
        self.assertEqual(relay[1:5], ('test', -23, 12.5, relay[0]))

    def test_relay_status_failure_rolls_back_both_nodes_before_ack(self):
        service, telemetry, now = self.telemetry_receiver()
        db = self.buf.conn
        db.execute("""CREATE TEMP TRIGGER reject_origin BEFORE INSERT ON node_status
            WHEN NEW.origin=1 BEGIN SELECT RAISE(ABORT,'invalid_origin'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'invalid_origin'):
            telemetry(2, now, 7, 23.0, 1)
        self.assertFalse(db.in_transaction)
        self.assertIsNone(db.execute('SELECT 1 FROM node_status WHERE origin IN (1,2)').fetchone())
        self.assertEqual(self.buf.count(), 0)
        service.send_ack.assert_not_called()
        db.execute('DROP TRIGGER reject_origin')
        telemetry(2, now, 7, 23.0, 2)
        self.assertEqual(self.buf.count(), 1)
        service.send_ack.assert_called_once()
        self.assertEqual(service.send_ack.call_args.args[:4], (1, 2, 7, protocol.ACK_OK))

    def test_relay_status_recovers_after_writer_contention(self):
        writer = self.writer()
        with writer:
            writer.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError) as caught:
                self.receive(2, admitted=False)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            self.assertFalse(self.buf.conn.in_transaction)
            self.assertIsNone(writer.execute('SELECT 1 FROM node_status WHERE origin IN (1,2)').fetchone())
        self.receive(2, admitted=False)
        self.assertEqual(writer.execute('SELECT count(*) FROM node_status WHERE origin IN (1,2)').fetchone(), (2,))

    def test_direct_uplink_records_the_direct_route(self):
        self.receive(1)
        route = self.buf.conn.execute(
            "SELECT hop FROM lora_return_routes WHERE origin=1").fetchone()[0]
        self.assertEqual(route, 1)

    def test_direct_uplink_replaces_a_persisted_relay_route(self):
        self.buf.status_update(1, "TELEMETRY", parent_id=255, hop_count=1, hop_src=2)
        self.receive(1)
        self.assertEqual(self.buf.hop_for(1), 1)

    def test_switching_back_to_relay_preserves_multihop(self):
        for hop in (2, 1, 2):
            self.receive(hop)
            self.assertEqual(self.buf.hop_for(1), hop)

    def test_overheard_direct_uplink_does_not_create_a_shortcut(self):
        self.receive(2)
        self.receive(1, hop_dst=2)
        self.assertEqual(self.buf.hop_for(1), 2)
        row = self.buf.conn.execute(
            "SELECT rssi, last_seen FROM node_status WHERE origin=1").fetchone()
        self.assertEqual(row[0], -23.0)
        self.assertGreater(row[1], 0)

    def test_overheard_relay_does_not_overwrite_the_return_route(self):
        self.receive(2)
        self.receive(3, hop_dst=2)
        self.assertEqual(self.buf.hop_for(1), 2)

    def test_traffic_for_another_destination_does_not_change_the_route(self):
        self.receive(2)
        self.receive(3, dest_id=2)
        self.assertEqual(self.buf.hop_for(1), 2)

    def test_beacon_updates_topology_without_replacing_the_uplink_route(self):
        self.receive(2)
        self.receive(1, origin=255, hop_dst=0, dest_id=0,
                     frame_type=protocol.FRAME_BEACON, parent=255, hop_count=1)
        self.assertEqual(self.buf.hop_for(1), 2)
        self.assertEqual(self.buf.conn.execute(
            "SELECT parent_id, hop_count FROM node_status WHERE origin=1"
        ).fetchone(), (255, 1))

    def test_probe_uses_the_corrected_route(self):
        self.receive(2)
        self.receive(1)
        self.buf.conn.execute(
            "INSERT INTO node_probe(origin, para_que, created_ts, state) "
            "VALUES(1, 2, ?, 'pending')", (time.time(),))
        self.buf.conn.commit()
        self.gateway.probe_tick(time.monotonic())
        self.assertEqual(len(self.sent), 1)
        frame = self.sent[0]
        self.assertEqual(frame[protocol.OFF_FRAME_TYPE], protocol.FRAME_NODE_PING)
        self.assertEqual(frame[protocol.OFF_DEST_ID], 1)
        self.assertEqual(frame[protocol.OFF_HOP_DST], 1)

    def test_rejected_telemetry_preserves_route_but_updates_heard_status(self):
        self.receive(2)
        self.receive(3, admitted=False)
        self.assertEqual(self.buf.hop_for(1), 2)
        self.assertIsNotNone(self.buf.conn.execute("SELECT last_seen FROM node_status WHERE origin=3").fetchone())

    def test_future_and_late_samples_do_not_replace_route(self):
        now = int(time.time())
        self.receive(2, received_at=now, ts=now, seq=30, path=[1, 2, 255])
        self.receive(3, received_at=now + .1, ts=now + 1, seq=31, path=[1, 3, 255])
        self.receive(3, received_at=now + .2, ts=now - 1, seq=29, path=[1, 3, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now + .3), (2, [255, 2, 1]))
        self.receive(3, received_at=now + 1, ts=now + 1, seq=31, path=[1, 3, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now + 1), (3, [255, 3, 1]))

    def test_fresh_packet_reestablishes_route_after_gateway_clock_moves_back(self):
        now = int(time.time())
        self.receive(2, received_at=now + 60, ts=now + 59, seq=30, path=[1, 2, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now), (None, None))
        self.receive(2, received_at=now, ts=now, seq=31, path=[1, 2, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now), (2, [255, 2, 1]))

    def test_command_route_requires_current_session_of_the_origin_and_relay(self):
        now = time.time()
        self.receive(2, received_at=now, path=[1, 2, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now), (2, [255, 2, 1]))
        identity.observe(self.buf.conn, 2, '000000000002', 2)
        self.assertEqual(lora_return_path(self.buf.conn, 1, now), (None, None))
        self.receive(2, received_at=now, tx_boot=2, path=[1, 2, 255])
        identity.observe(self.buf.conn, 1, '000000000001', 2)
        self.assertEqual(lora_return_path(self.buf.conn, 1, now), (None, None))
        self.receive(1, received_at=now, boot_id=2, tx_boot=2, frame_type=protocol.FRAME_HEARTBEAT)
        self.assertEqual(lora_return_path(self.buf.conn, 1, now), (1, [255, 1]))

    def test_expired_and_replayed_evidence_do_not_create_fresh_route(self):
        now = time.time() - 136
        self.receive(2, received_at=now, tx_counter=10, path=[1, 2, 255])
        self.receive(2, received_at=now + 136, tx_counter=10, path=[1, 2, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now + 136), (None, None))
        self.assertEqual(self.buf.hop_for(1), 2)
        self.receive(2, received_at=now + 137, tx_counter=11, path=[1, 2, 255])
        self.assertEqual(lora_return_path(self.buf.conn, 1, now + 137), (2, [255, 2, 1]))

    def test_firmware_response_cannot_replace_a_fresh_route_on_another_hop(self):
        now = time.time()
        self.receive(1, received_at=now)
        response = dict(identity_verified=True, origin_id=1, hop_src=2, dest_id=255, hop_dst=255,
                        device_uid='000000000001', boot_id=1, tx_uid='000000000002', tx_boot=1, tx_counter=2)
        self.assertFalse(self.buf.learn_lora_return_route(response, now + 1, preserve_current=True))
        self.assertEqual(lora_return_path(self.buf.conn, 1, now + 1), (1, [255, 1]))
        self.assertTrue(self.buf.learn_lora_return_route(response, now + 135, preserve_current=True))
        self.assertEqual(lora_return_path(self.buf.conn, 1, now + 135), (2, None))

    def telemetry_receiver(self):
        from gateway_service import GatewayService

        service = GatewayService()
        service.buf = self.buf
        service.identity = identity.WireIdentity(self.buf.conn)
        key = bytes(range(16))
        service.sec_key = key
        service._radio_profile = service._desired_radio_profile()
        service.send_ack = Mock()
        tag = '0102030405060708'
        self.buf.catalog_upsert(1, dict(device_uid='000000000001', catalog_tag=tag, boot_id=1,
                                        catalog_node=1, reads=[dict(unit='°C')], raw_modbus=dict(signature=12)))
        now = int(time.time())

        def telemetry(hop, stamp, seq, value, counter, *, boot=1, tag=tag, sender_boot=None):
            sample = struct.pack('<IfB', stamp, value, 0)
            trace = bytes([1, hop] if hop != 1 else [1])
            payload = bytes((len(sample), len(trace), 0)) + sample + trace
            header = bytes((0x40, service.net_id, hop, 255, 1, 255, seq & 255, seq >> 8,
                            protocol.FRAME_TELEMETRY_ROUTE, 4, len(payload)))
            header += bytes.fromhex('000000000001' + service.identity.uid + tag) + struct.pack('<I', boot)
            header += hop.to_bytes(6, 'big') + struct.pack('<I', sender_boot or boot) + counter.to_bytes(3, 'little')
            if service.sec_key:
                sec = struct.pack('<I', now)
                body = header + sec + protocol._aesccm(key).encrypt(header[35:48], payload, header + sec)
            else:
                body = header + payload
            packet = body + struct.pack('<H', protocol.crc16_modbus(body))
            service.handle_rx_line(f'[rx] #{counter} len={len(packet)} rssi=-60 snr=8 hex={packet.hex()}')

        return service, telemetry, now

    def test_authenticated_sample_renews_catalog_after_sequence_wrap(self):
        from modbus_raw import catalog_matches_binding, catalog_revision

        service, send, now = self.telemetry_receiver()
        db = self.buf.conn
        previous = self.buf.catalog_get(1)
        send(1, now - 11, 65533, 23.0, 98001)
        self.buf.mark_catalog_published(1)
        send(1, now - 1, 0, 23.1, 1, boot=2)
        current = self.buf.catalog_get(1)
        self.assertEqual(current, dict(previous, boot_id=2))
        self.assertTrue(catalog_matches_binding(db, 1, current))
        self.assertFalse(catalog_matches_binding(db, 1, previous))
        self.assertNotEqual(catalog_revision(previous), catalog_revision(current))
        self.assertEqual(db.execute('SELECT published FROM node_catalog WHERE origin_id=1').fetchone(), (0,))
        self.buf.mark_catalog_published(1)
        send(1, now, 3, 23.2, 4, boot=2)
        self.assertEqual(db.execute('SELECT published FROM node_catalog WHERE origin_id=1').fetchone(), (1,))
        self.assertEqual(db.execute('SELECT boot_id,seq FROM buffer ORDER BY ts').fetchall(),
                         [(1, 65533), (2, 0), (2, 3)])
        self.assertEqual(service.send_ack.call_count, 3)

    def test_old_relayed_repeated_or_plain_samples_do_not_renew_catalog(self):
        service, send, now = self.telemetry_receiver()
        previous = self.buf.catalog_get(1)
        send(2, now - 1, 2, 23.0, 2, boot=2)
        send(1, now - 1, 2, 23.0, 3, boot=2)
        send(1, now - 600, 4, 23.0, 4, boot=2)
        send(1, now - 1, 5, 23.0, 5, boot=1, sender_boot=2)
        service.sec_key = None
        send(1, now, 6, 23.0, 6, boot=2)
        self.assertEqual(self.buf.conn.execute('SELECT boot FROM identity_bindings WHERE origin=1').fetchone(), (2,))
        self.assertEqual(self.buf.count(), 4)
        self.assertEqual(self.buf.catalog_get(1), previous)

    def test_only_the_current_catalog_can_continue_in_a_new_session(self):
        _, send, now = self.telemetry_receiver()
        old = self.buf.catalog_get(1)
        previous = dict(old, boot_id=2, catalog_tag='0102030405060709')
        self.assertTrue(self.buf.catalog_upsert(1, previous))
        send(1, now, 5, 23.0, 6, boot=3, tag=old['catalog_tag'])
        self.assertEqual(self.buf.count(), 1)
        self.assertEqual(self.buf.catalog_get(1), previous)
        send(1, now, 6, 23.0, 7, boot=3, tag=previous['catalog_tag'])
        self.assertEqual(self.buf.catalog_get(1), dict(previous, boot_id=3))

    def test_conflicts_and_a_pending_configuration_prevent_renewal(self):
        _, send, now = self.telemetry_receiver()
        db = self.buf.conn
        previous = self.buf.catalog_get(1)
        with db:
            db.execute("INSERT INTO config_push(origin,config,created_ts) VALUES(1,'{}',?)", (now,))
        send(1, now, 1, 23.0, 1, boot=2)
        self.assertEqual(self.buf.catalog_get(1), previous)
        with db:
            db.execute("UPDATE config_push SET state='cancelled' WHERE origin=1")
        for seq, kind in enumerate(('catalog_missing', 'catalog_mismatch', 'catalog_conflict'), 2):
            with self.subTest(kind=kind):
                with db:
                    identity.incident(db, kind, 1, kind)
                send(1, now, seq, 23.0, seq, boot=2)
                self.assertEqual(self.buf.catalog_get(1), previous)
                with db:
                    self.assertEqual(db.execute('''UPDATE identity_incidents SET active=0
                        WHERE origin=1 AND kind=? AND active=1''', (kind,)).rowcount, 1)
        self.assertEqual(self.buf.count(), 4)
        with db:
            identity.observe(db, 1, '000000000009', 2)
        send(1, now, 5, 23.0, 5, boot=2)
        self.assertEqual(self.buf.count(), 4)
        self.assertEqual(self.buf.catalog_get(1), previous)

    def test_missing_fingerprint_or_different_channel_count_prevents_renewal(self):
        _, send, now = self.telemetry_receiver()
        previous = self.buf.catalog_get(1)
        self.buf.catalog_upsert(1, dict(previous, reads=previous['reads'] * 2))
        send(1, now, 1, 23.0, 1, boot=2)
        self.assertEqual(self.buf.catalog_get(1)['boot_id'], 1)
        empty = dict(previous, boot_id=2, catalog_tag='0' * 16)
        self.assertTrue(self.buf.catalog_upsert(1, empty))
        send(1, now, 2, 23.0, 2, boot=3, tag=empty['catalog_tag'])
        self.assertEqual(self.buf.catalog_get(1), empty)

    def test_renewal_failure_keeps_sample_and_retries_only_on_new_data(self):
        service, send, now = self.telemetry_receiver()
        db = self.buf.conn
        db.execute("""CREATE TEMP TRIGGER reject_renewal BEFORE UPDATE ON node_catalog
            BEGIN SELECT RAISE(ABORT,'storage_error'); END""")
        send(1, now, 1, 23.0, 1, boot=2)
        service.send_ack.assert_called_once()
        self.assertEqual(service.send_ack.call_args.args[3], protocol.ACK_OK)
        self.assertFalse(db.in_transaction)
        self.assertEqual(self.buf.count(), 1)
        self.assertIsNone(db.execute('SELECT 1 FROM lora_return_routes WHERE origin=1').fetchone())
        db.execute('DROP TRIGGER reject_renewal')
        send(1, now, 1, 23.0, 2, boot=2)
        self.assertEqual(self.buf.catalog_get(1)['boot_id'], 1)
        send(1, now, 2, 23.0, 3, boot=2)
        self.assertEqual(self.buf.count(), 2)
        self.assertEqual(self.buf.catalog_get(1)['boot_id'], 2)

    def writer(self):
        self.buf.conn.execute('PRAGMA busy_timeout=25')
        writer = sqlite3.connect(self.buf.db_path)
        self.addCleanup(writer.close)
        return writer

    def run_without_port(self, service, tick):
        service.db_path = self.buf.db_path
        service.buf_max = 100
        service.report_stats = Mock()
        service._portable_radio_tick = Mock()
        service._open_serial = Mock(return_value=False)
        service._heartbeat = Mock()
        service._drain_runtime_controls = Mock()
        with patch('gateway_service.MqttPublisher'), \
                patch('gateway_service.setup_state.runtime_write_access', side_effect=lambda: nullcontext(True)), \
                patch('gateway_service.time.sleep', side_effect=tick):
            self.assertEqual(service.run(), 0)

    def test_loop_recovers_route_after_custody_without_replaying_sample_or_ack(self):
        service, telemetry, stamp = self.telemetry_receiver()
        writer = self.writer()
        sleep = time.sleep
        turns = []

        def tick(_):
            turns.append(len(service.buf.pending_routes))
            if len(turns) == 1:
                accept = service.buf.accept

                def lock_after_sample(*args):
                    result = accept(*args)
                    writer.execute('BEGIN IMMEDIATE')
                    return result

                with patch.object(service.buf, 'accept', side_effect=lock_after_sample):
                    telemetry(2, stamp, 7, 23.0, 1)
            elif len(turns) == 2:
                self.assertIsNone(self.buf.conn.execute('SELECT hop FROM lora_return_routes').fetchone())
                writer.commit()
                sleep(0.06)
            else:
                raise KeyboardInterrupt

        with self.assertLogs('modulinkr', level='INFO') as captured:
            self.run_without_port(service, tick)
        self.assertEqual(turns, [0, 1, 0])
        self.assertTrue(any('phase=lora_return_routes sqlite_errorcode=5' in line for line in captured.output))
        self.assertTrue(any('recovered=1' in line for line in captured.output))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM buffer').fetchone(), (1,))
        self.assertEqual(lora_return_path(self.buf.conn, 1, time.time()), (2, [255, 2, 1]))
        self.assertEqual(service.n_rx, 1)
        service.send_ack.assert_called_once()

    @staticmethod
    def observation(hop=2, counter=1, **fields):
        return dict(origin_id=1, hop_src=hop, hop_dst=255, dest_id=255, identity_verified=True,
                    device_uid='000000000001', boot_id=1, tx_uid=f'{hop:012x}', tx_boot=1,
                    tx_counter=counter, **fields)

    def test_restart_recovers_only_observation_with_original_path_time(self):
        service, telemetry, stamp = self.telemetry_receiver()
        writer = self.writer()
        accept = self.buf.accept

        def lock_after_sample(*args):
            result = accept(*args)
            writer.execute('BEGIN IMMEDIATE')
            return result

        with patch.object(self.buf, 'accept', side_effect=lock_after_sample):
            telemetry(2, stamp, 7, 23.0, 1)
        writer.commit()
        self.assertEqual(len(self.buf.pending_routes), 1)
        _, payload = self.buf.pending_routes.batch(1)[0]
        self.assertNotIn(b'reads', payload)
        self.buf.close()
        self.run_without_port(service, Mock(side_effect=KeyboardInterrupt))
        with sqlite3.connect(service.db_path) as conn:
            self.addCleanup(conn.close)
            self.assertEqual(conn.execute('SELECT count(*) FROM buffer').fetchone(), (1,))
            self.assertEqual(lora_return_path(conn, 1, time.time()), (2, [255, 2, 1]))
        service.send_ack.assert_called_once()

    def test_latest_valid_observation_survives_replay_preserve_and_wrap(self):
        stamp = int(time.time()) - 10
        writer = self.writer()
        writer.execute('BEGIN IMMEDIATE')
        learn = self.buf.learn_lora_return_route
        learn(self.observation(ts=stamp, seq=65535), stamp)
        learn(self.observation(3, 5, path=[1, 3, 255], ts=stamp, seq=0), stamp+1)
        learn(self.observation(3, 6), stamp+2)
        learn(self.observation(3, 5), stamp+3)
        learn(self.observation(2, 7), stamp+4, preserve_current=True)
        learn(self.observation(2, 8, ts=stamp, seq=65535), stamp+5)
        writer.commit()
        self.buf.flush_lora_return_routes(1)
        row = self.buf.conn.execute('SELECT hop,tx_counter,observed_at,path_at,capture_seq FROM lora_return_routes')
        self.assertEqual(row.fetchall(), [(3, 6, stamp+2, stamp+1, 0)])
        self.assertEqual(lora_return_path(self.buf.conn, 1, stamp+136), (3, None))

    def test_expired_or_replaced_observation_is_not_restored(self):
        writer = self.writer()
        now = time.time()
        writer.execute('BEGIN IMMEDIATE')
        learn = self.buf.learn_lora_return_route
        learn(self.observation(3), now-600)
        learn(self.observation(3, 2, path=[1, 2, 3, 255]), now-5)
        learn(self.observation(2, 3), now-4)
        learn(self.observation(3, 4, network_id=2), now-3)
        learn(self.observation(3, 5, dest_uid='0000000000ff'), now-2)
        writer.commit()
        with self.buf.conn:
            identity.observe(self.buf.conn, 2, '000000000002', 2)
        self.buf.flush_lora_return_routes(1)
        self.assertFalse(self.buf.pending_routes)
        self.assertIsNone(self.buf.conn.execute('SELECT hop FROM lora_return_routes').fetchone())

    def test_locked_table_recovers_after_restart_from_original_observation(self):
        from gateway_service import GatewayService
        uri = Path(self.buf.db_path).as_uri() + '?cache=shared'
        reader = sqlite3.connect(uri, uri=True)
        self.addCleanup(reader.close)
        other = sqlite3.connect(uri, uri=True)
        self.addCleanup(other.close)
        reader.execute('BEGIN')
        reader.execute('SELECT * FROM lora_return_routes').fetchall()
        stamp = time.time() - 136
        with patch.object(self.buf, 'conn', other), self.assertLogs('modulinkr.routes') as captured:
            self.buf.learn_lora_return_route(self.observation(path=[1, 2, 255]), stamp)
        self.assertIn('sqlite_errorcode=262', captured.output[0])
        reader.rollback()
        self.run_without_port(GatewayService(), Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(self.buf.conn.execute('SELECT observed_at,path_at FROM lora_return_routes').fetchone(),
                         (stamp, stamp))
        self.assertEqual(self.buf.hop_for(1), 2)
        self.assertEqual(lora_return_path(self.buf.conn, 1, time.time()), (None, None))

    def test_crash_after_commit_does_not_replace_a_newer_route(self):
        from gateway_service import GatewayService
        writer = self.writer()
        writer.execute('BEGIN IMMEDIATE')
        self.buf.learn_lora_return_route(self.observation(), time.time()-2)
        writer.commit()
        with patch.object(self.buf.pending_routes, 'confirm', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.buf.flush_lora_return_routes(1)
        self.assertEqual(self.buf.hop_for(1), 2)
        with self.buf.conn:
            self.buf.conn.execute('UPDATE lora_return_routes SET hop=3,hop_uid=?,observed_at=?',
                                  ('000000000003', time.time()))
        self.run_without_port(GatewayService(), Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(self.buf.hop_for(1), 3)
        self.assertFalse(self.buf.pending_routes.batch(1))

    def test_origin_identity_replaced_during_wait(self):
        writer = self.writer()
        writer.execute('BEGIN IMMEDIATE')
        self.buf.learn_lora_return_route(self.observation())
        writer.commit()
        with self.buf.conn:
            self.buf.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=1', ('000000000004',))
        self.buf.flush_lora_return_routes(1)
        self.assertIsNone(self.buf.conn.execute('SELECT hop FROM lora_return_routes').fetchone())

    def test_radio_version_retry_saves_latest_without_repeating_link_reset(self):
        from gateway_service import GatewayService
        service = GatewayService()
        writer = self.writer()
        service._reset_radio_link = Mock()
        turns = []

        def tick(_):
            turns.append(len(service._radio_writes))
            if len(turns) == 1:
                writer.execute('BEGIN IMMEDIATE')
                service.handle_rx_line('ModuLinkr/gateway-radio v1.2.3')
                service.handle_rx_line('[fw] version=1.2.4')
                writer.commit()
                time_wait(0.06)
            else:
                raise KeyboardInterrupt

        time_wait = time.sleep
        self.run_without_port(service, tick)
        service._reset_radio_link.assert_called_once()
        self.assertEqual(turns, [0, 0])
        self.assertEqual(self.buf.conn.execute('SELECT version FROM radio_identity').fetchone(), ('1.2.4',))

    def test_permanent_failure_is_not_retried(self):
        self.buf.conn.execute('DROP TABLE lora_return_routes')
        with self.assertLogs('modulinkr.routes') as captured:
            self.assertFalse(self.buf.learn_lora_return_route(self.observation()))
        self.assertIn('sqlite_errorcode=1 retry=false', captured.output[0])
        self.assertFalse(self.buf.pending_routes)

    def test_debug_reports_reading_counts_without_values(self):
        _, telemetry, now = self.telemetry_receiver()
        with self.assertLogs('modulinkr.gateway', level='DEBUG') as captured:
            telemetry(1, now, 7, 23.0, 1)
        readings = [row for row in captured.records if 'event=telemetry.received' in row.getMessage()]
        self.assertEqual([row.levelno for row in readings], [logging.DEBUG])
        self.assertIn('readings=1 failed=0', readings[0].getMessage())
        self.assertNotIn('23.000', ' '.join(captured.output))

    def test_real_receive_keeps_route_and_returns_duplicate_ack_on_the_actual_hop(self):
        service, telemetry, now = self.telemetry_receiver()
        telemetry(1, now, 7, 23.0, 1)
        self.assertEqual(service.send_ack.call_args.args[:4], (1, 1, 7, protocol.ACK_OK))
        telemetry(2, now, 7, 99.0, 2)
        self.assertEqual(service.send_ack.call_count, 1)
        telemetry(2, now, 7, 23.0, 3)
        self.assertEqual(service.send_ack.call_args.args[:4], (1, 2, 7, protocol.ACK_OK))
        telemetry(2, now + 60, 8, 24.0, 4)
        telemetry(2, now - 1, 6, 22.0, 5)
        self.assertEqual(service.send_ack.call_count, 4)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM buffer').fetchone(), (3,))
        self.assertEqual(lora_return_path(self.buf.conn, 1, time.time()), (1, [255, 1]))


if __name__ == "__main__":
    unittest.main()
