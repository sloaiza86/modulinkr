"""Comprueba el aislamiento de un candidato en el registro ordinario."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from buffer import GatewayBuffer
from gateway_service import GatewayService, REGISTER_FRAGMENT_BYTES
import identity
import operational_events
import protocol
from test_catalog_relay import catalog
from server.api.node_replacement_ticket import Claims, Phase, sign


class NodeReplacementRegistrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        environment = patch.dict('os.environ', {
            'MODULINKR_IDENTITY_CONFIG': str(Path(folder.name) / 'identity.json'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.now = 100.0
        clock = patch('gateway_service.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.service = GatewayService()
        self.service.buf = GatewayBuffer(str(Path(folder.name) / 'gateway.db'))
        self.addCleanup(self.service.buf.close)
        self.service.identity = identity.WireIdentity(self.service.buf.conn)
        self.service.ser = Mock()
        self.service.ser.write.side_effect = len
        self.service.sec_key = bytes(range(16))
        self.service.sf, self.service.bw_khz = 7, 125
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service._radio_rx_ready = True
        self.service._gw_epoch = lambda: 0
        self.service._gw_sec_ts = lambda: 0
        self.conn = self.service.buf.conn
        self.old_uid = '010101010101'
        self.new_uid = '020202020202'
        self.node = 1
        self.fragment_counter = 0

    def send_catalog(self, uid, boot, *, catalog_node=None, hop=None, tx_uid=None, version='0.0.90'):
        blob = catalog(self.node if catalog_node is None else catalog_node, version=version)
        tag = hashlib.sha256(blob).hexdigest()[:16]
        chunks = [blob[i:i + REGISTER_FRAGMENT_BYTES] for i in range(0, len(blob), REGISTER_FRAGMENT_BYTES)]
        for index, chunk in enumerate(chunks):
            self.fragment_counter += 1
            body = bytes([index, len(chunks)]) + chunk
            frame = bytearray([0x40, self.service.net_id, hop or self.node, 255, self.node, 255, 0, 0,
                               protocol.FRAME_NODE_REGISTER, 4, len(body)])
            frame += bytes.fromhex(uid + self.service.identity.uid + tag)
            frame += struct.pack('<I', boot)
            frame += bytes.fromhex(tx_uid or uid)
            frame += struct.pack('<I', boot) + self.fragment_counter.to_bytes(3, 'little')
            stamp = struct.pack('<I', 1)
            key = self.service.sec_key
            frame += stamp + protocol._aesccm(key).encrypt(bytes(frame[35:48]), body, bytes(frame) + stamp)
            frame += struct.pack('<H', protocol.crc16_modbus(frame))
            self.service.handle_rx_line(f'[rx] #1 len={len(frame)} rssi=-60 snr=8 hex={frame.hex()}')
        return tag

    def reserve(self):
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            reserved = identity.reserve_node_replacement(
                self.conn, deployment_id=self.service.identity.uid, origin=self.node, previous_uid=self.old_uid,
                uid=self.new_uid, owner='lab')
        return reserved.operation_id

    def prepare(self, operation):
        config_hash = 'b' * 64
        code = 'node.config.usb.requested'
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            identity.prepare_node_replacement(self.conn, operation, config_hash, 1, self.old_uid, 'node',
                                              revision_operation_id='ab' * 16, revision_configuration_hash='cd' * 32)
            operational_events.append(self.conn, code, origin=self.node, device_uid=self.new_uid,
                                      data={'config_hash': config_hash, 'operation_id': operation,
                                            'state': 'requested', 'kind': 'node'},
                                      event_id=uuid.uuid5(uuid.UUID(hex=operation), code).hex)

    def holder(self):
        return {
            'identity': self.conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=1').fetchone(),
            'catalog': self.service.buf.catalog_get(self.node),
            'status': self.conn.execute('SELECT * FROM node_status WHERE origin=1').fetchall(),
            'routes': self.conn.execute('SELECT * FROM lora_return_routes WHERE origin=1').fetchall(),
        }

    def send_reply(self):
        self.service._flush_radio_replies()
        if self.service.ser.write.call_args is None:
            return None
        command, operation, payload = self.service.ser.write.call_args.args[0].decode().split()
        self.assertEqual(command, 'TX')
        frame = bytes.fromhex(payload)
        self.service.handle_rx_line(f'[tx] id={operation} len={len(frame)} tx=0 rx=0 total=1')
        self.now = self.service.radio_tx_available_at + .001
        return protocol.parse_frame(frame, self.service.sec_key)

    def test_candidate_cannot_receive_an_operational_welcome_or_change_routes(self):
        self.send_catalog(self.old_uid, 10)
        before = self.holder()
        self.assertEqual(before['identity'], (self.old_uid, 10, 0))
        self.assertEqual(len(self.service._radio_replies), 1)
        operation = self.reserve()
        self.send_catalog(self.new_uid, 2)
        self.assertEqual(len(self.service._radio_replies), 1)
        self.assertEqual(identity.node_replacement_registration(self.conn, self.node, self.new_uid),
                         (operation, self.new_uid, None, None))
        self.assertEqual(self.holder(), before)
        self.prepare(operation)
        self.send_catalog(self.new_uid, 2, hop=2, tx_uid='030303030303')
        self.assertEqual(len(self.service._radio_replies), 1)
        self.send_catalog(self.new_uid, 2)
        self.assertEqual(identity.node_replacement_registration(self.conn, self.node, self.new_uid),
                         (operation, self.new_uid, None, None))
        self.assertEqual(self.holder(), before)
        self.assertEqual(len(self.service._radio_replies), 1)
        self.assertFalse(self.service._radio_acks)
        reply = self.send_reply()
        self.assertEqual((reply['frame_type'], reply['dest_uid']), (protocol.FRAME_WELCOME, self.old_uid))
        self.assertFalse(self.service._radio_replies)
        self.assertEqual(self.holder(), before)

    def test_reserved_hardware_cannot_register_at_another_number(self):
        self.send_catalog(self.old_uid, 10)
        self.assertEqual(self.send_reply()['dest_uid'], self.old_uid)
        self.service.ser.write.reset_mock()
        self.reserve()
        self.node = 2
        self.send_catalog(self.new_uid, 2)
        self.assertIsNone(self.conn.execute('SELECT uid FROM identity_bindings WHERE origin=2').fetchone())
        self.assertFalse(self.service._radio_replies)
        with self.conn:
            self.assertFalse(identity.observe(self.conn, 2, self.new_uid, 2))
        self.send_catalog('030303030303', 2)
        self.assertEqual(self.send_reply()['dest_uid'], '030303030303')

    def test_cutover_retires_queued_operations_without_sending_them_to_the_candidate(self):
        self.send_catalog(self.old_uid, 10)
        self.assertEqual(self.send_reply()['dest_uid'], self.old_uid)
        with self.conn:
            self.assertTrue(identity.observe(self.conn, 2, '030303030303', 3))
            self.conn.execute('INSERT INTO node_maintenance(id,origin,action,created,expires) VALUES (10,1,1,?,?)',
                              (self.now, int(self.now) + 60))
            push = self.conn.execute('''INSERT INTO config_push(origin,config,created_ts,state,transport,route_json,publisher)
                VALUES (2,'{}',?,'sending','nbiot','[1,2]',1)''', (self.now,)).lastrowid
        self.service._cellular_config = {('config_push',push): {}}
        operation = self.reserve()
        self.prepare(operation)
        self.send_catalog(self.new_uid, 2)
        self.assertFalse(self.service._radio_replies)
        self.assertEqual(self.conn.execute('SELECT state FROM node_maintenance WHERE id=10').fetchone(), ('queued',))
        self.assertEqual(self.conn.execute('SELECT state FROM config_push WHERE id=?', (push,)).fetchone(), ('sending',))

        # El nodo anterior conserva acceso hasta que se confirme el reemplazo.
        self.service._advance_radio_controls(self.now + 1)
        command, ticket, payload = self.service.ser.write.call_args.args[0].decode().split()
        prior = bytes.fromhex(payload)
        frame = protocol.parse_frame(prior, self.service.sec_key)
        self.assertEqual((frame['dest_uid'], frame['frame_type']),
                         (self.old_uid, protocol.FRAME_NODE_MAINTENANCE))
        self.service.handle_rx_line(f'[tx] id={ticket} len={len(prior)} tx=0 rx=0 total=1')
        self.assertEqual(self.conn.execute('SELECT state FROM node_maintenance WHERE id=10').fetchone(), ('sent',))

        authority = ec.generate_private_key(ec.SECP256R1())
        public = authority.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        root = bytes.fromhex(self.service.identity.uid)
        permit = sign(authority, Claims(Phase.PERMIT, root, root, self.node, bytes.fromhex(self.old_uid),
            bytes.fromhex(self.new_uid), bytes.fromhex(operation), 1, 100, 200, bytes.fromhex('b' * 64)))
        raw = catalog(self.node)
        descriptor = protocol.parse_catalog(raw) | {'node_id': self.node, 'device_uid': self.new_uid,
            'boot_id': 2, 'catalog_tag': hashlib.sha256(raw).hexdigest()[:16]}
        with self.conn:
            self.conn.execute('BEGIN IMMEDIATE')
            replacement = identity.node_replacement(self.conn, operation)
            identity.store_node_replacement_permit(self.conn, replacement, 2, public, permit)
            identity.set_verified_replacement_catalog(self.conn, replacement, descriptor)
            identity.record_node_replacement_cutover(self.conn, replacement, 'fixture-intent')
            identity.activate_node_replacement(self.conn, replacement, 'prueba')
            identity.finish_node_replacement_cutover(self.conn, replacement, 'fixture-intent')
        self.service.ser.write.reset_mock()
        self.now += 20
        self.service._advance_radio_controls(self.now)
        self.service.ser.write.assert_not_called()
        self.assertEqual(self.holder()['identity'], (self.new_uid, 2, 0))
        self.assertEqual(self.conn.execute('SELECT state FROM node_maintenance WHERE id=10').fetchone(), ('failed',))
        self.assertEqual(self.conn.execute('SELECT state FROM config_push WHERE id=?', (push,)).fetchone(), ('failed',))
        self.assertFalse(self.service._cellular_config)
