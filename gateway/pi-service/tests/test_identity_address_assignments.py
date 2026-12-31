"""Comprueba el cambio de número del Atom con registro local y tramas reales."""

import json
import struct
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import identity
import protocol
from buffer import GatewayBuffer, lora_return_path
from mqtt_publisher import MqttPublisher


UID = '010203040501'
RELAY_UID = '010203040503'
OTHER_UID = '010203040505'
OPERATION = '22' * 16
DIGEST = '33' * 32
OLD_TAG = '44' * 8
NEW_TAG = '55' * 8
KEY = bytes(range(16))


class AddressAssignmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'gateway.sqlite'
        self.buf = GatewayBuffer(str(self.path))
        self.addCleanup(self.buf.close)
        self.conn = self.buf.conn
        self.wire = identity.WireIdentity(self.conn)
        self.counter = 0
        with self.conn:
            self.assertTrue(identity.observe(self.conn, 1, UID, 11))
            self.assertTrue(identity.observe(self.conn, 3, RELAY_UID, 8))
            self.buf.catalog_upsert(1, self.catalog(1, 11, OLD_TAG))

    def catalog(self, origin=7, boot=12, tag=NEW_TAG):
        return dict(device_uid=UID, boot_id=boot, catalog_tag=tag, catalog_node=origin,
                    node_name='Sensor', fw_version='0.0.137',
                    reads=[{'id': 'temp', 'name': 'Temperatura', 'unit': 'C'}])

    def prepare(self, *, supernode=False):
        with self.conn:
            identity.prepare_address_change(self.conn, OPERATION, UID, 1, 7, DIGEST, supernode)

    def frame(self, kind, *, origin=7, uid=UID, boot=12, tag=NEW_TAG,
              hop=None, tx_uid=None, tx_boot=None, capture=None):
        self.counter += 1
        hop = origin if hop is None else hop
        tx_uid = uid if tx_uid is None else tx_uid
        tx_boot = boot if tx_boot is None else tx_boot
        if kind == protocol.FRAME_NODE_REGISTER:
            body = b'\x00\x01catalog'
        elif kind == protocol.FRAME_TELEMETRY:
            body = struct.pack('<IfB', int(time.time()) if capture is None else capture, 23.5, 0)
        else:
            body = struct.pack('<I', 120)
        header = bytes((0x40, 1, hop, 255, origin, 255, self.counter, 0, kind, 4, len(body)))
        header += bytes.fromhex(uid + self.wire.uid + tag) + struct.pack('<I', boot)
        header += bytes.fromhex(tx_uid) + struct.pack('<I', tx_boot) + self.counter.to_bytes(3, 'little')
        stamp = struct.pack('<I', int(time.time()))
        packet = header + stamp + protocol._aesccm(KEY).encrypt(header[35:48], body, header + stamp)
        packet += struct.pack('<H', protocol.crc16_modbus(packet))
        parsed = protocol.parse_frame(packet, KEY)
        self.assertNotIn('error', parsed)
        return parsed

    def candidate(self, **wire_options):
        packet = self.frame(protocol.FRAME_NODE_REGISTER, **wire_options)
        with self.conn:
            return self.wire.candidate_catalog(packet, self.catalog(packet['origin_id'], packet['boot_id'],
                                                                  packet['catalog_tag']))

    def assignments(self):
        return self.conn.execute('SELECT origin,uid,boot,conflict FROM identity_bindings WHERE origin<255 ORDER BY origin').fetchall()

    def journal(self):
        return self.conn.execute('''SELECT state,candidate_boot,usb_confirmed,mqtt_pending
            FROM identity_address_assignments WHERE operation_id=?''', (OPERATION,)).fetchone()

    def test_preparation_reserves_the_new_address_and_blocks_commands_to_old_or_new(self):
        self.prepare()
        self.prepare()
        self.assertEqual(self.journal(), ('prepared', None, 0, 0))
        self.assertTrue(identity.operations_blocked(self.conn, 1))
        self.assertTrue(identity.operations_blocked(self.conn, 7))
        self.assertFalse(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT, uid=OTHER_UID)))
        self.assertEqual(self.assignments(), [(1, UID, 11, 0), (3, RELAY_UID, 8, 0)])
        with self.assertRaises(ValueError):
            self.wire.frame_destination(1, protocol.FRAME_MODBUS_WRITE)
        with self.assertRaises(ValueError):
            self.wire.frame_destination(7, protocol.FRAME_WELCOME)
        with self.assertRaises(ValueError):
            with self.conn:
                identity.prepare_address_change(self.conn, OPERATION, UID, 1, 7, '66'*32, False)

    def test_only_valid_candidate_and_post_registration_traffic_moves_operational_address(self):
        self.prepare(supernode=True)
        self.assertFalse(self.candidate(boot=11))
        self.assertFalse(self.candidate(uid=OTHER_UID))
        self.assertFalse(self.candidate(tx_uid=OTHER_UID))
        self.assertTrue(self.candidate(hop=3, tx_uid=RELAY_UID, tx_boot=8))
        self.assertEqual(self.wire.frame_destination(7, protocol.FRAME_WELCOME), UID)
        self.assertEqual(self.journal(), ('prepared', 12, 0, 0))
        self.assertIsNone(self.buf.catalog_get(7))
        self.assertEqual(self.buf.catalog_get(1)['catalog_tag'], OLD_TAG)
        self.assertFalse(self.wire.accept(self.frame(protocol.FRAME_TELEMETRY, capture=0)))
        self.assertFalse(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT, tag='99'*8)))
        self.assertEqual(self.journal(), ('prepared', 12, 0, 0))

        received_at = time.time()
        historical = self.frame(protocol.FRAME_TELEMETRY, origin=1, boot=11, tag=OLD_TAG)
        self.assertTrue(self.wire.accept(historical))
        self.assertTrue(self.buf.accept(historical, -40, 9))
        other_path = self.frame(protocol.FRAME_HEARTBEAT, origin=3, uid=RELAY_UID, boot=8, hop=1,
                                tx_uid=UID, tx_boot=11)
        self.assertTrue(self.wire.accept(other_path))
        other_path['path'] = [3, 1, 255]
        self.assertTrue(self.buf.learn_lora_return_route(other_path, received_at))
        self.assertEqual(lora_return_path(self.conn, 3, received_at), (1, [255, 1, 3]))

        proof = self.frame(protocol.FRAME_HEARTBEAT)
        self.assertTrue(self.wire.accept(proof))
        self.assertEqual(self.journal(), ('confirmed', 12, 0, 1))
        self.assertEqual(self.assignments(), [(3, RELAY_UID, 8, 0), (7, UID, 12, 0)])
        self.assertFalse(identity.operations_blocked(self.conn, 7))
        self.assertIsNone(self.buf.catalog_get(1))
        self.assertEqual(self.buf.catalog_get(7)['catalog_tag'], NEW_TAG)
        self.assertEqual(self.conn.execute('SELECT uid,origin FROM identity_catalogs ORDER BY origin').fetchall(),
                         [(UID, 1), (UID, 7)])
        self.assertEqual([(sample['origin_id'], sample['device_uid']) for sample in self.buf.fetch_pending()], [(1, UID)])
        self.assertEqual(lora_return_path(self.conn, 3, received_at), (None, None))
        self.assertTrue(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT)))
        self.assertEqual(self.assignments(), [(3, RELAY_UID, 8, 0), (7, UID, 12, 0)])

    def test_exact_usb_receipt_survives_restart_and_confirms_verified_candidate(self):
        self.prepare()
        self.assertTrue(self.candidate())
        reopened = GatewayBuffer(str(self.path))
        self.addCleanup(reopened.close)
        self.conn = reopened.conn
        with self.conn:
            identity.record_address_receipt(self.conn, OPERATION, UID, 7, '77'*32, 'confirmed')
        self.assertEqual(self.journal(), ('prepared', 12, 0, 0))
        with self.conn:
            identity.record_address_receipt(self.conn, OPERATION, UID, 7, DIGEST, 'confirmed')
            identity.record_address_receipt(self.conn, OPERATION, UID, 7, DIGEST, 'confirmed')
        self.assertEqual(self.journal(), ('confirmed', 12, 1, 0))
        self.assertEqual(self.assignments(), [(3, RELAY_UID, 8, 0), (7, UID, 12, 0)])

    def test_rollback_at_old_address_and_expiry_keep_the_original_binding(self):
        self.prepare(supernode=True)
        self.assertTrue(self.candidate())
        rollback = self.frame(protocol.FRAME_HEARTBEAT, origin=1, boot=13, tag=OLD_TAG)
        self.assertTrue(self.wire.accept(rollback))
        self.assertEqual(self.journal(), ('cancelled', 12, 0, 1))
        self.assertFalse(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT)))
        with self.conn:
            identity.prepare_address_change(self.conn, '33'*16, UID, 1, 7, DIGEST, False)
        expires, = self.conn.execute('SELECT expires FROM identity_address_assignments WHERE operation_id=?',
                                     ('33'*16,)).fetchone()
        with patch('identity.time.time', return_value=expires + 1):
            self.assertIsNone(identity.pending_address_change(self.conn, 7))
            self.assertFalse(self.candidate(boot=14))
        self.assertEqual(self.assignments(), [(1, UID, 13, 0), (3, RELAY_UID, 8, 0)])

    def test_reboot_before_installing_usb_configuration_keeps_reservation(self):
        self.prepare()
        self.assertTrue(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT, origin=1, boot=12, tag=OLD_TAG)))
        self.assertEqual(self.journal(), ('prepared', None, 0, 0))
        self.assertFalse(self.candidate(boot=12))
        self.assertTrue(self.candidate(boot=13))
        self.assertTrue(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT, boot=13)))
        self.assertEqual(self.assignments(), [(3, RELAY_UID, 8, 0), (7, UID, 13, 0)])

    def test_delayed_frame_at_retired_address_does_not_flag_current_occupant(self):
        delayed = self.frame(protocol.FRAME_TELEMETRY, origin=1, boot=11, tag=OLD_TAG)
        self.prepare()
        self.assertTrue(self.candidate())
        self.assertTrue(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT)))
        with self.conn:
            self.conn.execute('UPDATE identity_address_assignments SET published=1 WHERE operation_id=?', (OPERATION,))
            self.assertTrue(identity.observe(self.conn, 1, OTHER_UID, 2))
        self.assertFalse(self.wire.accept(delayed))
        self.assertEqual(self.assignments(), [(1, OTHER_UID, 2, 0), (3, RELAY_UID, 8, 0), (7, UID, 12, 0)])
        self.assertFalse(identity.blocked(self.conn, 1))
        current_claim = self.frame(protocol.FRAME_HEARTBEAT, origin=1, boot=13, tag=OLD_TAG)
        self.assertFalse(self.wire.accept(current_claim))
        self.assertTrue(identity.blocked(self.conn, 1))

    def test_broker_ack_does_not_replace_committed_vm_receipt(self):
        with self.conn:
            self.conn.execute('UPDATE node_catalog SET published=1 WHERE origin_id=1')
            self.conn.execute('UPDATE identity_catalogs SET published=1 WHERE uid=?', (UID,))
        self.prepare()
        self.assertTrue(self.candidate())
        self.assertTrue(self.wire.accept(self.frame(protocol.FRAME_HEARTBEAT)))
        publisher = MqttPublisher(self.buf)
        publisher.authentication = 'client_certificate'
        with patch.object(publisher, '_publish', return_value=True) as publish:
            publisher._drain_catalogs()
        self.assertEqual(publish.call_count, 1)
        topic, payload = publish.call_args.args
        self.assertTrue(topic.endswith('/255/assignment/' + UID))
        self.assertEqual(json.loads(payload)['operation_id'], OPERATION)
        self.assertFalse(identity.observe(self.conn, 1, OTHER_UID, 2))
        receipt = dict(schema_version='4.0', operation_id=OPERATION, device_uid=UID, boot_id=12, catalog_tag=NEW_TAG)
        receipt_topic = topic.replace('/assignment/', '/assignment-receipt/')
        for content, retained in ((dict(receipt, boot_id=11), False), (receipt, True), (receipt, False)):
            publisher._on_message(None, None, SimpleNamespace(topic=receipt_topic, qos=1, retain=retained,
                                                               payload=json.dumps(content).encode()))
            publisher.drain_nbiot()
            self.assertEqual(self.conn.execute('SELECT published FROM identity_address_assignments').fetchone()[0],
                             int(not retained and content['boot_id'] == 12))
        with self.conn:
            self.assertTrue(identity.observe(self.conn, 1, OTHER_UID, 2))


if __name__ == '__main__':
    unittest.main()
