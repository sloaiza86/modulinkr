"""Conflictos reales de identidad, destino, cifrado y persistencia local."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import identity
import protocol
from buffer import GatewayBuffer
from setup_state import open_restore_lock

NODE='010203040501'
OTHER='010203040502'
TAG='1020304050607080'


def uplink(root,uid=NODE,boot=1,seq=7,ts=1000,value=21.0,key=None,*,payload=None,frame_type=0,
           hop_src=1,hop_dst=255,dest_id=255,ttl=4):
    if payload is None:
        payload=struct.pack('<IfB',ts,value,0)
    header=bytearray([0x40,1,hop_src,hop_dst,1,dest_id,seq&255,seq>>8,frame_type,ttl,len(payload)])
    header+=bytes.fromhex(uid)+bytes.fromhex(root)+bytes.fromhex(TAG)+struct.pack('<I',boot)
    header+=bytes.fromhex(uid)+struct.pack('<I',boot)+(seq+1).to_bytes(3,'little')
    if key:
        sec=struct.pack('<I',1000)
        header+=sec+protocol._aesccm(key).encrypt(bytes(header[35:48]),payload,bytes(header)+sec)
    else: header+=payload
    header+=struct.pack('<H',protocol.crc16_modbus(header))
    return bytes(header)


class FrameDispatchTests(unittest.TestCase):
    def setUp(self):
        from gateway_service import GatewayService

        self.calls = Mock()
        self.service = GatewayService()
        self.service.sec_key = None
        self.service.net_id = 1
        self.service.ack_window_s = 1.0
        self.service.gateway_recovery = None
        self.service.identity = self.calls.identity
        self.service.buf = self.calls.buffer
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service._update_node_status = self.calls.status
        self.service.mqtt = self.calls.mqtt
        self.service.mqtt.deployment = OTHER
        self.service.send_ack = self.calls.ack
        self.calls.identity.accept.return_value = True

    def receive(self, **fields):
        self.calls.reset_mock()
        self.service._handle_node_frame(uplink(OTHER, **fields), -60, 8)
        return [call[0] for call in self.calls.mock_calls]

    def test_only_admitted_samples_learn_routes_and_receive_positive_ack(self):
        observed = ['identity.accept', 'status']
        self.assertEqual(self.receive(hop_dst=2), observed)
        self.assertEqual(self.receive(dest_id=2), observed)
        self.calls.identity.accept.return_value = False
        self.assertEqual(self.receive(), ['identity.accept'])
        self.calls.identity.accept.return_value = True
        for admitted in (None, True, False):
            with self.subTest(admitted=admitted):
                self.calls.buffer.accept.return_value = admitted
                expected = observed + ['buffer.accept']
                if admitted is not None:
                    expected += ['buffer.learn_lora_return_route', 'ack']
                self.assertEqual(self.receive(), expected)
                if admitted is not None:
                    self.assertEqual(self.calls.ack.call_args.args[:4], (1, 1, 7, protocol.ACK_OK))
        self.assertEqual(self.service.n_dup, 1)

    def test_routed_sample_preserves_payload_and_suppresses_recent_ack_after_custody(self):
        sample = struct.pack('<IfB', 1000, 21.0, 0)
        payload = bytes([9, 2, 3]) + sample + bytes([1, 2, 1, 2, 255])
        self.calls.buffer.accept.return_value = False
        self.service.recent_acks[(1, NODE, 1, 1000, 7)] = 100
        with patch('gateway_service.time.monotonic', return_value=100):
            calls = self.receive(frame_type=protocol.FRAME_TELEMETRY_ROUTE, hop_src=2, payload=payload)
        self.assertEqual(calls, ['identity.accept', 'status', 'buffer.accept', 'buffer.learn_lora_return_route'])
        frame = self.calls.buffer.accept.call_args.args[0]
        self.assertEqual((frame['path'], frame['reads'], frame['st']), ([1, 2, 255], [21.0], [0]))
        self.assertEqual((frame['payload'], frame['payload_length']), (payload, len(payload)))
        self.assertEqual(self.service.n_acksup, 1)

    def test_heartbeat_reports_airtime_before_optional_cellular_state_without_ack(self):
        payload = struct.pack('<I', 12345)
        expected = ['identity.accept', 'status', 'buffer.learn_lora_return_route', 'buffer.airtime_report']
        self.assertEqual(self.receive(frame_type=protocol.FRAME_HEARTBEAT, payload=payload), expected)
        self.calls.buffer.airtime_report.assert_called_once_with(1, 12345)
        self.assertEqual(self.receive(frame_type=protocol.FRAME_HEARTBEAT, payload=payload + bytes([3, 24])),
                         expected + ['buffer.nbiot_update'])
        self.calls.buffer.nbiot_update.assert_called_once_with(1, 3, 24)

    def test_node_health_is_published_only_after_storage(self):
        payload = bytes(24) + bytes([3]) + struct.pack('<I', 1000)
        for stored in (False, True):
            with self.subTest(stored=stored):
                self.calls.buffer.set_health.return_value = stored
                expected = ['identity.accept', 'status', 'buffer.set_health']
                if stored:
                    expected += ['buffer.set_mb_debug', 'mqtt.drain_health']
                self.assertEqual(self.receive(frame_type=protocol.FRAME_NODE_HEALTH, payload=payload), expected)
        self.calls.buffer.set_mb_debug.assert_called_once_with(1, 3)

    def test_two_readings_match_the_wire_example(self):
        # El vector de frame-format.md §6.6 conserva la cabecera y el CRC
        # originales para comprobar la recepción sin reconstruir la trama.
        frame = bytes.fromhex(
            '40 01 01 FF 01 FF 2A 00 25 04 12 02 00 00 00 00 '
            '01 02 00 00 00 00 FF 11 22 33 44 55 66 77 88 07 '
            '00 00 00 02 00 00 00 00 01 07 00 00 00 64 00 00 '
            '0E 01 00 40 35 E3 6A 00 00 C4 41 00 00 70 42 00 00 01 5C 42'
        )
        result = protocol.parse_frame(frame)
        self.assertNotIn('error', result)
        self.assertEqual((result['schema_str'], result['seq'], result['boot_id']), ('4.0', 42, 7))
        self.assertEqual((result['reads'], result['st'], result['path']), ([24.5, 60.0], [0, 0], [1, 255]))

    def test_binary_responses_keep_their_fields_and_reject_short_payloads(self):
        for kind, payload, expected in (
            (protocol.FRAME_CONFIG_ACK, '341200000303000000', dict(cfg_xfer=4660, cfg_total=3, cfg_mask=3)),
            (protocol.FRAME_CONFIG_DATA, '3412000001032000ab', dict(cfg_req=4660, cfg_idx=1, cfg_total=3,
                                                                  cfg_offset=32, cfg_chunk=b'\xab')),
            (protocol.FRAME_CONFIG_RESULT, '3412000000', dict(cfg_xfer=4660, cfg_status=0, cfg_detail='')),
            (protocol.FRAME_FW_STATUS, '341200000004000000', dict(fw_xfer=4660, fw_written=1024, fw_state=0)),
            (protocol.FRAME_FW_RESULT, '3412000005', dict(fw_xfer=4660, fw_status=5, fw_detail='')),
            (protocol.FRAME_MODBUS_DEBUG, '0121010101aabbcc0100000002000000',
             dict(mb_dev=1, mb_status=1, mb_exception=2, mb_req=b'\xaa', mb_resp=b'\xbb',
                  mb_purged=b'\xcc', mb_purged_total=1, mb_resync_total=2)),
        ):
            with self.subTest(kind=kind):
                body = bytes.fromhex(payload)
                result = protocol.parse_frame(uplink(OTHER, frame_type=kind, payload=body))
                self.assertNotIn('error', result)
                self.assertEqual({key: result[key] for key in expected}, expected)
                short = protocol.parse_frame(uplink(OTHER, frame_type=kind, payload=body[:-1]))
                self.assertEqual(short['error_code'], 'invalid_payload')


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'state.db'
        self.buf=GatewayBuffer(str(self.path)); self.addCleanup(self.buf.close)
        self.wire=identity.WireIdentity(self.buf.conn)
        self.catalog=dict(device_uid=NODE,catalog_tag=TAG,reads=[dict(id='temp',name='Temperatura',unit='C')])
        self.buf.catalog_upsert(1,self.catalog)

    def parsed(self,**kwargs):
        return protocol.parse_frame(uplink(self.wire.uid,**kwargs),kwargs.get('key'))

    def test_development_rows_are_archived_without_incident_or_operational_backlog(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        self.buf.conn.execute("INSERT INTO buffer(origin_id,ts,seq,t_recv,reads_json) VALUES(2,100,1,100,'[20]')")
        identity.incident(self.buf.conn,'legacy_pending',0,'Datos de desarrollo')
        identity.incident(self.buf.conn,'unverified',2,'Formato de desarrollo')
        self.buf.conn.commit(); self.buf.close()
        self.buf=GatewayBuffer(str(self.path)); self.addCleanup(self.buf.close)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM buffer').fetchone()[0],0)
        self.assertEqual(self.buf.conn.execute('SELECT reads_json FROM buffer_development_archive').fetchone()[0],'[20]')
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_incidents WHERE active=1').fetchone()[0],0)

    def test_configuration_clone_is_latched_across_restart(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        self.assertFalse(self.wire.accept(self.parsed(uid=OTHER)))
        self.assertTrue(identity.blocked(self.buf.conn,1))
        self.buf.close()
        self.buf=GatewayBuffer(str(self.path)); self.addCleanup(self.buf.close)
        self.assertTrue(identity.blocked(self.buf.conn,1))
        self.assertFalse(identity.observe(self.buf.conn,1,NODE,2))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_incidents').fetchone()[0],1)

    def test_retired_node_cannot_block_the_replacement_at_the_same_address(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        with self.buf.conn:
            self.buf.conn.execute('UPDATE identity_bindings SET uid=?,boot=0 WHERE origin=1', (OTHER,))
            self.buf.conn.execute('''INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid)
                VALUES(1,?,'replacement',10,?)''', (OTHER, NODE))
        self.assertFalse(self.wire.accept(self.parsed(uid=NODE, boot=5)))
        self.assertEqual(self.buf.conn.execute('SELECT conflict FROM identity_bindings WHERE origin=1').fetchone(), (0,))
        self.assertTrue(self.wire.accept(self.parsed(uid=OTHER, boot=1)))
        self.assertEqual(self.buf.conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=1').fetchone(),
                         (OTHER, 0))

    def test_node_replacement_reservation_keeps_live_identity_and_discards_only_its_candidate(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        conn = self.buf.conn
        self.buf.status_update(1, 'TELEMETRY', parent_id=255)
        now = time.time()
        self.buf.observe_route(1, int(now), 7, 'lora', 255, [1, 255], now)
        queries = {
            'binding': 'SELECT * FROM identity_bindings WHERE origin=1',
            'catalog': 'SELECT * FROM node_catalog WHERE origin_id=1',
            'delivery': 'SELECT * FROM delivery_routes WHERE origin=1',
            'status': 'SELECT * FROM node_status WHERE origin=1',
        }
        before = {name: conn.execute(query).fetchall() for name, query in queries.items()}
        scope = dict(deployment_id=self.wire.uid, origin=1, previous_uid=NODE, uid=OTHER, owner='operator')
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            active = identity.reserve_node_replacement(conn, **scope)
        with sqlite3.connect(self.path) as reopened:
            reopened.execute('BEGIN IMMEDIATE')
            self.assertEqual(identity.node_replacement(reopened, active.operation_id), active)
            self.assertEqual(identity.reserve_node_replacement(reopened, **scope), active)
        self.assertFalse(identity.observe(conn, 1, OTHER, 1))
        self.assertEqual({name: conn.execute(query).fetchall() for name, query in queries.items()}, before)
        self.assertIsNone(conn.execute('SELECT 1 FROM identity_sightings WHERE origin=1 AND uid=?', (OTHER,)).fetchone())
        self.assertIsNone(conn.execute('SELECT 1 FROM identity_resolutions WHERE origin=1').fetchone())
        self.assertTrue(self.wire.accept(self.parsed(boot=2)))
        self.assertFalse(identity.blocked(conn, 1))
        self.assertFalse(identity.observe(conn, 1, '010203040503', 1))
        self.assertTrue(identity.blocked(conn, 1))

    def test_node_replacement_rejects_other_claims_and_changed_binding(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        conn = self.buf.conn
        second = '010203040503'
        scope = dict(deployment_id=self.wire.uid, origin=1, previous_uid=NODE, uid=OTHER, owner='operator')
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            self.assertTrue(identity.observe(conn, 2, second, 1))
            for changes, error in (
                ({'origin': 255}, 'node_replacement_invalid'),
                ({'uid': '000000000000'}, 'node_replacement_invalid'),
                ({'uid': second}, 'node_replacement_conflict'),
            ):
                with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, error):
                    identity.reserve_node_replacement(conn, **(scope | changes))
            identity.reserve_node_replacement(conn, **scope)
            for changes in ({'owner': 'other'}, {'origin': 2, 'previous_uid': second},
                            {'uid': '010203040504'}):
                with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'node_replacement_conflict'):
                    identity.reserve_node_replacement(conn, **(scope | changes))
            conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=1', (second,))
            with self.assertRaisesRegex(ValueError, 'node_replacement_conflict'):
                identity.reserve_node_replacement(conn, **scope)

    def test_node_replacement_and_normal_renumbering_are_exclusive(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        conn = self.buf.conn
        scope = dict(deployment_id=self.wire.uid, origin=1, previous_uid=NODE, uid=OTHER, owner='operator')
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            identity.prepare_address_change(conn, 'a' * 32, NODE, 1, 2, 'b' * 64, False)
            with self.assertRaisesRegex(ValueError, 'node_replacement_conflict'):
                identity.reserve_node_replacement(conn, **scope)
            identity.cancel_address_change(conn, 'a' * 32, NODE, 2, 'b' * 64)
            identity.reserve_node_replacement(conn, **scope)
            with self.assertRaisesRegex(ValueError, 'node_replacement_conflict'):
                identity.prepare_address_change(conn, 'c' * 32, NODE, 1, 2, 'd' * 64, False)

    def test_quarantine_keeps_hashes_without_configuration_secrets(self):
        identity.quarantine(self.buf.conn,dict(origin_id=1,payload=b'secret-config',config={'password':'secret-config'}),'identity_unverified')
        saved=self.buf.conn.execute('SELECT payload_json FROM identity_quarantine').fetchone()[0]
        self.assertNotIn('secret-config',saved)
        self.assertIn(hashlib.sha256(b'secret-config').hexdigest(),saved)

    def test_verified_catalog_recovers_only_missing_identity_incidents(self):
        for kind in ('unverified','catalog_missing','node_conflict'):
            identity.incident(self.buf.conn,kind,1,'pendiente')
        self.buf.catalog_upsert(1,self.catalog)
        self.assertEqual(self.buf.conn.execute('SELECT kind FROM identity_incidents WHERE active=1').fetchall(),[('node_conflict',)])

    def test_cloned_configuration_cannot_replace_catalog_or_data(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        self.assertTrue(self.buf.accept(self.parsed(),-60,8))
        self.assertFalse(self.wire.accept(self.parsed(uid=OTHER,value=99)))
        self.assertEqual(self.buf.catalog_get(1)['device_uid'],NODE)
        self.assertEqual(self.buf.fetch_pending()[0]['v'],[21.0])

    def test_duplicate_sample_does_not_leave_a_transaction_open_for_the_next_frame(self):
        first = self.parsed()
        self.assertTrue(self.wire.accept(first))
        self.assertTrue(self.buf.accept(first, -60, 8))
        self.assertTrue(self.wire.accept(self.parsed()))
        self.assertFalse(self.buf.accept(self.parsed(), -61, 7))
        self.assertFalse(self.buf.conn.in_transaction)
        next_frame = self.parsed(seq=8, ts=1001, value=22)
        self.assertTrue(self.wire.accept(next_frame))
        self.assertTrue(self.buf.accept(next_frame, -60, 8))
        self.assertEqual([row['v'] for row in self.buf.fetch_pending()], [[21.0], [22.0]])

    def test_ack_is_bound_to_hardware_boot_and_capture(self):
        self.assertTrue(self.wire.accept(self.parsed(boot=9)))
        ack=protocol.build_ack(1,1,7,0,1,1,4)
        encoded=protocol.identity_frame(ack,self.wire,confirmed=self.parsed(boot=9))
        parsed=protocol.parse_frame(encoded)
        self.assertEqual((parsed['dest_uid'],parsed['ack_boot'],parsed['ack_ts']),(NODE,9,1000))

    def test_restore_lock_leaves_node_custody_and_radio_control_intact(self):
        from gateway_service import GatewayService

        service = GatewayService()
        key = bytes(range(16))
        service.buf, service.identity, service.sec_key = self.buf, self.wire, key
        service.net_id = 1
        service.ser = Mock()
        service.ser.write.side_effect = len
        desired = service._desired_radio_profile()
        profile_operation = 'a' * 16
        service._pending_radio_profile = (profile_operation, desired, float('inf'))
        net_id, frequency, sf, bandwidth, power, band = desired
        profile = (f'[radio] id={profile_operation} net_id={net_id} freq_hz={frequency} sf={sf} '
                   f'bw_khz={bandwidth} status=0 rx=0 valid=1 tx_dbm={power} band={band}')
        frame = uplink(self.wire.uid, boot=9, key=key)
        line = f'[rx] #1 len={len(frame)} rssi=-60 snr=8 hex={frame.hex()}'
        root = Path(self.tmp.name)
        jobs = root / 'backups/jobs'
        jobs.parent.mkdir(mode=0o700)
        jobs.mkdir(mode=0o700)
        with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(root / 'identity.json')}), \
                patch.object(service._serial_startup, 'send_once') as startup:
            with open_restore_lock(jobs, fcntl.LOCK_EX, create=True):
                service.handle_rx_line(profile)
                startup.assert_called_once_with(service.ser)
                self.assertTrue(service.radio_link_ready())
                service.handle_rx_line(line)
                service._flush_radio_replies()
                self.assertEqual(self.buf.count(), 0)
                self.assertIsNone(self.buf.conn.execute('SELECT uid FROM identity_bindings WHERE origin=1').fetchone())
                self.assertFalse(service._radio_acks)
                service.ser.write.assert_not_called()

            service.handle_rx_line(line)
            service.handle_rx_line(line)
            self.assertEqual(self.buf.conn.execute('SELECT device_uid,boot_id,ts,seq FROM buffer').fetchall(),
                             [(NODE, 9, 1000, 7)])
            self.assertEqual(len(service._radio_acks), 1)
            with open_restore_lock(jobs, fcntl.LOCK_EX):
                service._flush_radio_replies()
                service.ser.write.assert_not_called()
                self.assertEqual(len(service._radio_acks), 1)

            service._flush_radio_replies()
            service.ser.write.assert_called_once()
            _, operation_id, frame_hex = service.ser.write.call_args.args[0].decode().split()
            ack = protocol.parse_frame(bytes.fromhex(frame_hex), key)
            self.assertEqual((ack['dest_uid'], ack['ack_boot'], ack['ack_ts'], ack['ack_seq'], ack['ack_status']),
                             (NODE, 9, 1000, 7, protocol.ACK_OK))
            with open_restore_lock(jobs, fcntl.LOCK_EX):
                service.handle_rx_line(f'[tx] id={operation_id} len={len(frame_hex) // 2} tx=0 rx=0 total=1')
                self.assertEqual(service.n_ack, 1)
                self.assertTrue(service.radio_link_ready())

    def test_telemetry_rejection_keeps_physical_identity_and_zero_capture_time(self):
        from gateway_service import GatewayService

        service = GatewayService()
        service.buf, service.identity, service.sec_key = self.buf, self.wire, None
        service.ser = Mock()
        service.ser.write.side_effect = len
        service._radio_profile = service._desired_radio_profile()
        service._radio_rx_ready = True
        now = 100.0
        with patch('gateway_service.time.monotonic', side_effect=lambda: now):
            for index, (ts, status) in enumerate(((0, protocol.ACK_DECODE_ERROR), (1000, protocol.ACK_OK)), 1):
                frame = uplink(self.wire.uid, boot=9, ts=ts)
                service.handle_rx_line(f'[rx] #{index} len={len(frame)} rssi=-60 snr=8 hex={frame.hex()}')
                service._flush_radio_replies()
                _, operation_id, frame_hex = service.ser.write.call_args.args[0].decode().split()
                ack = protocol.parse_frame(bytes.fromhex(frame_hex))
                self.assertNotIn('error', ack)
                self.assertEqual((ack['dest_uid'], ack['ack_boot'], ack['ack_seq'], ack['ack_ts'], ack['ack_status']),
                                 (NODE, 9, 7, ts, status))
                service.handle_rx_line(f'[tx] id={operation_id} len={len(frame_hex) // 2} tx=0 rx=0 total={index}')
                self.assertEqual(self.buf.conn.execute('SELECT ts FROM buffer').fetchall(), [] if ts == 0 else [(ts,)])
                now = service.radio_tx_available_at + .1

    def test_raw_turn_query_preserves_direct_address_payload_and_destination_identity(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        payload = struct.pack('<IIIHBBIB', 123, 0x10203040, 1300, 141, 17, 1, 0x20212223, 2)
        for key in (None, bytes(range(16))):
            with self.subTest(encrypted=bool(key)):
                query = protocol.build_modbus_raw_query(1, payload, 11, 1, 1, key, 1000)
                packet = protocol.identity_frame(query, self.wire, key)
                parsed = protocol.parse_frame(packet, key)
                self.assertNotIn('error', parsed)
                self.assertEqual((parsed['frame_type'], parsed['ttl'], parsed['seq'], parsed['payload']),
                                 (protocol.FRAME_MODBUS_RAW_QUERY, 1, 11, payload))
                self.assertEqual((parsed['hop_src'], parsed['origin_id'], parsed['hop_dst'], parsed['dest_id']),
                                 (255, 255, 1, 1))
                self.assertEqual((parsed['device_uid'], parsed['dest_uid']), (self.wire.uid, NODE))
        for origin, data, ttl in ((0, payload, 1), (255, payload, 1), (1, payload[:-1], 1), (1, payload, 2)):
            with self.subTest(origin=origin, length=len(data), ttl=ttl), self.assertRaises(ValueError):
                protocol.build_modbus_raw_query(origin, data, 11, 1, ttl)

    def test_ready_requires_an_authenticated_direct_return_to_this_gateway(self):
        key = bytes(range(16))
        payload = struct.pack('<IIHBB', 123, 0x10203040, 141, 17, 2)
        options = dict(key=key, frame_type=protocol.FRAME_MODBUS_RAW_READY, payload=payload, ttl=1)
        parsed = self.parsed(**options)
        self.assertNotIn('error', parsed)
        self.assertTrue(self.wire.accept(parsed))
        self.assertEqual((parsed['payload'], parsed['device_uid'], parsed['dest_uid']), (payload, NODE, self.wire.uid))
        for change in (dict(hop_src=2), dict(hop_dst=2), dict(dest_id=2), dict(payload=payload[:-1])):
            with self.subTest(change=change):
                self.assertEqual(self.parsed(**{**options, **change})['error'], 'raw_ready_invalid')
        wrong_root = protocol.parse_frame(uplink(OTHER, **options), key)
        self.assertFalse(self.wire.accept(wrong_root))

    def test_raw_query_waits_for_catalog_after_identity_resolution(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        self.buf.conn.execute("INSERT INTO identity_resolutions(origin,uid,reason,created) "
                              "SELECT 1,?,'confirmed',t_updated+1 FROM node_catalog WHERE origin_id=1", (NODE,))
        self.buf.conn.commit()
        self.assertFalse(identity.blocked(self.buf.conn, 1))
        self.assertTrue(identity.operations_blocked(self.buf.conn, 1))
        frame = protocol.build_modbus_raw_query(1, bytes(21), 1, 1, 1)
        with self.assertRaises(ValueError):
            protocol.identity_frame(frame, self.wire)

    def test_write_serialization_refuses_a_destination_reassigned_after_queueing(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        frame = protocol.build_modbus_write(1, [255, 1], bytes(31), 1, 1, 1)
        packet = protocol.identity_frame(frame, self.wire, expected_destination_uid=NODE)
        self.assertEqual(packet[17:23].hex(), NODE)
        self.buf.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=1', (OTHER,))
        with self.assertRaisesRegex(ValueError, 'command_destination_uid_mismatch|configuración pertenece a otro equipo'):
            protocol.identity_frame(frame, self.wire, expected_destination_uid=NODE)

    def test_raw_turn_capability_checks_the_catalog_and_firmware_version(self):
        capability = dict(raw_modbus=dict(signature=15, devices=[]))
        for version in ('0.0.98', '0.0.98+0123456789ab', '0.0.100', '0.1.0'):
            with self.subTest(version=version):
                self.assertTrue(protocol.supports_raw_turns(dict(**capability, fw_version=version)))
        for version in (None, 98, '0.0.97+0123456789ab', '0.0', '0.0.98+bad'):
            with self.subTest(version=version):
                self.assertFalse(protocol.supports_raw_turns(dict(**capability, fw_version=version)))
        for catalog in (None, {}, dict(fw_version='0.0.98'), dict(fw_version='0.0.98', raw_modbus={})):
            self.assertFalse(protocol.supports_raw_turns(catalog))

    def test_expired_raw_turn_skips_serial_and_valid_turn_writes_before_persisting_airtime(self):
        from gateway_service import DutyBudget, GatewayService
        self.assertTrue(self.wire.accept(self.parsed()))
        service = GatewayService()
        service.buf, service.identity, service.sec_key = self.buf, self.wire, bytes(range(16))
        service.cfg_tx = service.cfg_rx = service.bcast = None
        service.ser, service.duty = Mock(), DutyBudget()
        service.ser.write.side_effect = len
        service.sf, service.bw_khz = 7, 125
        service._radio_profile = service._desired_radio_profile()
        service._radio_rx_ready = True
        service.gw_tx_ms = service.radio_tx_commands = service.radio_control_tx_commands = 0
        service.radio_tx_available_at = 0
        data = protocol.build_modbus_raw(1, [255, 1], bytes(13), 11, 1, 1, service.sec_key, 1000)
        with patch('gateway_service.time.monotonic', return_value=100), patch('gateway_service.gateway_metrics.record') as record:
            self.assertFalse(service._tx(data, latest_start=100))
            self.assertEqual(service.radio_tx_commands, 0)
            self.assertEqual(service.duty.used_ms(100), 0)
            service.ser.write.assert_not_called()
            record.assert_not_called()
            record.side_effect = lambda *_: service.ser.write.assert_called_once()
            service._tx(data, latest_start=101)
        self.assertEqual(service.radio_tx_commands, 1)
        call, = service.ser.write.call_args.args
        prefix, operation_id, encoded = call.decode('ascii').strip().split()
        self.assertEqual(prefix, 'TX')
        self.assertRegex(operation_id, r'^[0-9a-f]{16}$')
        parsed = protocol.parse_frame(bytes.fromhex(encoded), service.sec_key)
        self.assertNotIn('error', parsed)
        self.assertEqual((parsed['frame_type'], parsed['dest_uid']), (protocol.FRAME_MODBUS_RAW, NODE))
        record.assert_called_once_with(service, service.duty.used_ms(100))

    def test_service_cannot_transmit_a_command_to_a_conflicted_id(self):
        from gateway_service import GatewayService
        self.wire.accept(self.parsed())
        self.wire.accept(self.parsed(uid=OTHER))
        service=GatewayService()
        service.ser=Mock()
        service._radio_profile = service._desired_radio_profile()
        service._radio_rx_ready = True
        service.buf=self.buf; service.identity=self.wire; service.sec_key=None
        service.cfg_tx=service.cfg_rx=service.bcast=None
        frame=protocol.build_node_ping(1,1,1,1,1,1,4)
        self.assertFalse(service._tx(frame))
        service.ser.write.assert_not_called()

    def test_other_network_cannot_claim_an_identity_or_raise_a_conflict(self):
        from gateway_service import GatewayService
        service=GatewayService()
        service.buf=self.buf; service.identity=self.wire; service.sec_key=None
        service.net_id=1; service.n_rx=0
        service._radio_profile = service._desired_radio_profile()
        foreign=bytearray(uplink(self.wire.uid,uid=OTHER))
        foreign[1]=2;foreign[-2:]=struct.pack('<H',protocol.crc16_modbus(foreign[:-2]))
        service.handle_rx_line('[rx] #1 len='+str(len(foreign))+' rssi=-60 snr=8 hex='+foreign.hex())
        self.assertEqual(service.n_rx, 1)
        self.assertIsNone(self.buf.conn.execute('SELECT uid FROM identity_bindings WHERE origin=1').fetchone())
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_incidents').fetchone()[0],0)

    def test_service_cancels_a_queued_incompatible_image(self):
        from gateway_service import GatewayService
        service=GatewayService.__new__(GatewayService)
        service.buf=self.buf; service.identity=self.wire
        service.cfg_tx=service.cfg_rx=service.bcast=None
        self.buf.conn.execute("INSERT INTO fw_bcast(xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts) VALUES(1,'old','0.0.81',160,?,128,10,'pending',1,1)",('00'*32,))
        self.buf.conn.commit()
        service._identity_operations_blocked()
        self.assertEqual(self.buf.conn.execute('SELECT state FROM fw_bcast').fetchone()[0],'failed')

    def test_cipher_authenticates_physical_destination(self):
        key=bytes(range(16)); frame=uplink(self.wire.uid,key=key)
        parsed=protocol.parse_frame(frame,key)
        self.assertNotIn('error',parsed)
        changed=bytearray(frame); changed[17]^=1
        changed[-2:]=struct.pack('<H',protocol.crc16_modbus(changed[:-2]))
        self.assertTrue(protocol.parse_frame(bytes(changed),key)['mic_fail'])

    def test_radio_drop_logs_only_count_authentication_failures_as_invalid_mic(self):
        from gateway_service import GatewayService

        key = bytes(range(16))
        service = GatewayService()
        service.buf, service.identity, service.sec_key = self.buf, self.wire, key
        service.net_id = 1
        service.ser = Mock()
        service.ser.write.side_effect = len
        service._radio_profile = service._desired_radio_profile()
        service._radio_rx_ready = True
        valid = uplink(self.wire.uid, key=key)
        invalid_frames = (
            ('invalid_length', valid[:20]),
            ('invalid_length', valid[:-1]),
            ('invalid_crc', valid[:-1] + bytes([valid[-1] ^ 1])),
            ('invalid_identity', uplink(self.wire.uid, boot=0, key=key)),
            ('invalid_payload', uplink(self.wire.uid, key=key, payload=b'')),
            ('invalid_mic', uplink(self.wire.uid, key=bytes(reversed(key)))),
        )

        def receive(frame):
            service.handle_rx_line(f'[rx] #1 len={len(frame)} rssi=-60 snr=8 hex={frame.hex()}')
            service._flush_radio_replies()

        for index, (reason, frame) in enumerate(invalid_frames, 1):
            with self.subTest(reason=reason), self.assertLogs('modulinkr.gateway', 'WARNING') as logs:
                receive(frame)
                self.assertEqual(len(logs.records), 1)
                message = logs.records[0].getMessage()
                self.assertIn(f'event=frame.dropped reason={reason} ', message)
                self.assertNotIn('hex=', message)
                self.assertEqual((service.n_drop, service.n_micfail), (index, int(reason == 'invalid_mic')))
                self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM buffer').fetchone()[0], 0)
                service.ser.write.assert_not_called()

        receive(valid)
        self.assertEqual((service.n_drop, service.n_micfail), (len(invalid_frames), 1))
        self.assertEqual(self.buf.conn.execute('SELECT ts FROM buffer').fetchall(), [(1000,)])
        service.ser.write.assert_called_once()
        _, _, frame_hex = service.ser.write.call_args.args[0].decode().split()
        ack = protocol.parse_frame(bytes.fromhex(frame_hex), key)
        self.assertEqual((ack['ack_status'], ack['ack_ts'], ack['dest_uid']), (protocol.ACK_OK, 1000, NODE))

    def test_clock_or_seq_reset_does_not_merge_boots(self):
        for boot,value in ((1,21.0),(2,22.0)):
            parsed=self.parsed(boot=boot,value=value)
            self.assertTrue(self.wire.accept(parsed))
            self.assertTrue(self.buf.accept(parsed,-60,8))
        self.assertEqual(len(self.buf.fetch_pending()),2)
        first=self.buf.fetch_pending()[0]
        self.buf.mark_published([(1,1000,7,NODE,first['boot_id'])])
        self.assertEqual(len(self.buf.fetch_pending()),1)

    def test_same_sample_with_changed_values_is_quarantined(self):
        first=self.parsed(); self.assertTrue(self.wire.accept(first))
        self.assertTrue(self.buf.accept(first,-60,8))
        self.assertIsNone(self.buf.accept(self.parsed(value=99),-60,8))
        self.assertEqual(self.buf.fetch_pending()[0]['v'],[21.0])
        self.assertEqual(self.buf.conn.execute('SELECT kind FROM identity_incidents').fetchone()[0],'sample_conflict')

    def test_same_sample_over_different_lora_routes_is_stored_once(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        for seq, paths in ((7, [None, [1, 2], [1, 3, 4]]),
                           (8, [[1, 2], None, [1, 3, 4]])):
            for index, path in enumerate(paths):
                if path is None:
                    parsed = self.parsed(seq=seq)
                    parsed['path'] = [1, 255]
                else:
                    body = struct.pack('<IfB', 1000, 21.0, 0)
                    tagged = bytes([len(body), len(path), 0]) + body + bytes(path)
                    parsed = self.parsed(seq=seq, payload=tagged, hop_src=path[-1],
                                         frame_type=protocol.FRAME_TELEMETRY_ROUTE)
                self.assertNotIn('error', parsed)
                self.assertIs(self.buf.accept(parsed, -60, 8), index == 0)
        self.assertEqual([row['v'] for row in self.buf.fetch_pending()], [[21.0], [21.0]])
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_incidents').fetchone()[0], 0)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone()[0], 0)
        self.assertEqual(json.loads(self.buf.conn.execute('SELECT path_json FROM delivery_routes').fetchone()[0]), [1, 3, 4, 255])

    def test_same_sample_with_changed_status_or_catalog_is_quarantined(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        alternate = '0011223344556677'
        self.buf.catalog_upsert(1, dict(self.catalog, catalog_tag=alternate))
        self.assertTrue(self.buf.accept(self.parsed(), -60, 8))
        self.assertIsNone(self.buf.accept(self.parsed(payload=struct.pack('<IfB', 1000, 21.0, 2)), -60, 8))
        self.assertIsNone(self.buf.accept(dict(self.parsed(), catalog_tag=alternate), -60, 8))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone()[0], 2)

    def test_assignment_is_reserved_even_when_equipment_is_offline(self):
        self.assertTrue(self.wire.accept(self.parsed()))
        self.buf.conn.execute('BEGIN IMMEDIATE')
        with self.assertRaises(ValueError): identity.check_assignment(self.buf.conn,1,OTHER)
        self.buf.conn.rollback()
        identity.check_assignment(self.buf.conn,2,OTHER); self.buf.conn.commit()
        with self.assertRaises(ValueError): identity.check_assignment(self.buf.conn,2,NODE)

    def test_buffer_restore_does_not_reuse_crypto_session(self):
        old=self.wire.boot
        self.buf.conn.execute("DELETE FROM identity_meta WHERE key='tx_boot'")
        self.buf.conn.commit()
        restarted=identity.WireIdentity(self.buf.conn)
        self.assertGreater(restarted.boot,old)
        nonces=[]
        for clock in (2000,1000,1000):
            encoded=protocol.identity_frame(protocol.build_beacon(1,1,4,clock,bytes(16),clock),restarted,bytes(16))
            nonces.append(encoded[35:48])
        self.assertEqual(len(set(nonces)),3)

    def test_legacy_frame_is_never_misrepresented_as_verified(self):
        raw=protocol.build_beacon(1,1,4,1000)
        self.assertFalse(self.wire.accept(protocol.parse_frame(raw)))
        self.assertIn('error',protocol.parse_frame(raw))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone()[0],0)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_incidents').fetchone()[0],0)

    def test_catalog_versions_survive_replacement(self):
        newer=dict(self.catalog,catalog_tag='aabbccddeeff0011',reads=[dict(id='temp',name='Temperatura',unit='F')])
        self.buf.catalog_upsert(1,newer)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_catalogs').fetchone()[0],2)

    def test_second_gateway_blocks_all_destinations(self):
        identity.observe(self.buf.conn,255,OTHER,1); self.buf.conn.commit()
        self.assertTrue(identity.blocked(self.buf.conn,1))
        with self.assertRaises(ValueError): protocol.identity_frame(protocol.build_beacon(1,1,4,1000),self.wire)

    def test_quarantine_does_not_grow_for_the_same_retry(self):
        parsed=self.parsed(uid=OTHER)
        for _ in range(3): identity.quarantine(self.buf.conn,parsed,'test_conflict')
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone()[0],1)


if __name__=='__main__': unittest.main()
