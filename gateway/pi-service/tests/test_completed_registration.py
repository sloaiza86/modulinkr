"""Comprueba la recuperación del WELCOME tras guardar un catálogo recibido por relé."""
import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from buffer import GatewayBuffer
from gateway_service import GatewayService, REGISTER_FRAGMENT_BYTES
import identity
import protocol
from test_catalog_relay import catalog
from test_nbiot_observation import publisher


class CompletedRegistrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = GatewayService()
        self.service.buf = GatewayBuffer(str(Path(folder.name) / 'gateway.db'))
        self.addCleanup(self.service.buf.close)
        self.service.send_welcome = Mock()
        self.service.sf, self.service.bw_khz, self.service.max_ttl = 12, 125, 4
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service.sec_key = bytes(16)
        blob = catalog()
        self.parts = [blob[i:i + REGISTER_FRAGMENT_BYTES] for i in range(0, len(blob), REGISTER_FRAGMENT_BYTES)]
        self.assertGreater(len(self.parts), 1)
        self.tag = hashlib.sha256(blob).hexdigest()[:16]
        self.uid = '000000000001'
        self.now = 100.
        clock = patch('gateway_service.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def part(self, index, **fields):
        parsed = dict(origin_id=1, hop_src=2, frag_idx=index, frag_total=len(self.parts),
                      catalog_frag=self.parts[index], device_uid=self.uid, boot_id=3,
                      catalog_tag=self.tag, identity_verified=True)
        self.service._handle_register(dict(parsed, **fields))

    def completed(self, **fields):
        for index in reversed(range(len(self.parts))):
            self.part(index, **fields)
        self.service.send_welcome.assert_called_once_with(1, fields.get('hop_src', 2), protocol.ACK_OK)
        self.service.send_welcome.reset_mock()

    def test_matches_a_single_nonzero_index_via_current_hop_without_writing_again(self):
        self.completed()
        saved = self.service.reg_completed[1]
        expires = saved.expires
        self.service.buf.mark_catalog_published(1)
        with patch.object(self.service.buf, 'catalog_upsert', wraps=self.service.buf.catalog_upsert) as write:
            for index in range(len(self.parts)):
                self.part(index)
            self.service.send_welcome.assert_not_called()
            for hop in (3, 4):
                self.now = saved.retry_after
                self.part(len(self.parts) - 1, hop_src=hop)
                self.service.send_welcome.assert_called_once_with(1, hop, protocol.ACK_OK)
                self.service.send_welcome.reset_mock()
            write.assert_not_called()
        self.assertEqual(self.service.n_reg, 1)
        self.assertFalse(self.service.buf.fetch_pending_catalogs())
        self.assertEqual(saved.expires, expires)
        self.assertFalse(self.service.reg_partial)

    def test_no_shortcut_for_different_bytes_shape_identity_or_unverified_packet(self):
        self.completed()
        saved = self.service.reg_completed[1]
        self.now = saved.retry_after
        for fields in (dict(catalog_frag=b'x'), dict(catalog_frag=self.parts[1]),
                       dict(frag_total=len(self.parts) + 1), dict(catalog_tag='0'*16),
                       dict(boot_id=2), dict(device_uid='000000000002'), dict(identity_verified=False)):
            with self.subTest(fields=list(fields)):
                self.service.reg_partial.clear()
                self.service.reg_completed[1] = saved
                self.part(0, **fields)
                self.service.send_welcome.assert_not_called()
        self.service.reg_partial.clear()
        self.service.reg_completed[1] = saved
        self.part(0, boot_id=4)
        self.assertIs(self.service.reg_completed[1], saved)
        self.part(1)
        self.service.send_welcome.assert_not_called()
        self.assertIn((1, self.uid, 4, self.tag), self.service.reg_partial)

    def test_delayed_radio_round_keeps_the_replacement_received_by_mqtt(self):
        self.completed()
        saved = self.service.reg_completed[1]
        self.now = saved.retry_after
        self.service.identity = identity.WireIdentity(self.service.buf.conn)
        mqtt = publisher.MqttPublisher(self.service.buf)
        old = b''.join(self.parts)
        updated = old[:1] + b'9' + old[2:]
        tag = hashlib.sha256(updated).hexdigest()[:16]
        chunks = [updated[i:i+160] for i in range(0, len(updated), 160)]
        for i, chunk in enumerate(chunks):
            mqtt._catalog_q.append(dict(node_id=1, device_uid=self.uid, boot_id=4,
                                        catalog_tag=tag, frag_idx=i, frag_total=len(chunks),
                                        catalog_fragment=chunk.hex()))
        mqtt.drain_nbiot()
        self.assertEqual(self.service.buf.catalog_get(1)['catalog_tag'], tag)

        with patch.object(self.service, '_handle_register', wraps=self.service._handle_register) as handled:
            for i, fragment in enumerate(self.parts):
                body = bytes((i, len(self.parts))) + fragment
                header = bytearray((0x40, self.service.net_id, 2, 255, 1, 255, 0, 0,
                                    protocol.FRAME_NODE_REGISTER, 4, len(body)))
                header += bytes.fromhex(self.uid + self.service.identity.uid + self.tag)
                header += struct.pack('<I', 3) + bytes.fromhex('000000000002')
                header += struct.pack('<I', 16) + (i+1).to_bytes(3, 'little')
                stamp = struct.pack('<I', 1)
                encrypted = protocol._aesccm(self.service.sec_key).encrypt(bytes(header[35:48]), body, bytes(header)+stamp)
                frame = header + stamp + encrypted
                frame += struct.pack('<H', protocol.crc16_modbus(frame))
                self.service.handle_rx_line(f'[rx] #1 len={len(frame)} rssi=-60 snr=8 hex={frame.hex()}')
            self.assertEqual(handled.call_count, len(self.parts))
        self.service.send_welcome.assert_not_called()
        self.assertFalse(self.service.reg_partial)
        self.assertIs(self.service.reg_completed[1], saved)
        self.assertEqual(self.service.buf.catalog_get(1)['catalog_tag'], tag)

    def test_expiry_falls_back_to_normal_reassembly_and_new_boot_is_not_acknowledged_early(self):
        self.completed()
        self.now = self.service.reg_completed[1].expires
        self.part(1)
        self.assertFalse(self.service.reg_completed)
        self.assertEqual(set(self.service.reg_partial[1, self.uid, 3, self.tag].fragments), {1})
        self.part(0, boot_id=4)
        self.service.send_welcome.assert_not_called()
        for index in range(1, len(self.parts)):
            self.part(index, boot_id=4)
        self.service.send_welcome.assert_called_once_with(1, 2, protocol.ACK_OK)
        self.assertEqual(self.service.reg_completed[1].identity[1], 4)

    def test_fast_and_direct_registrations_keep_the_previous_behavior(self):
        for sf, hop in ((7, 2), (12, 1)):
            with self.subTest(sf=sf, hop=hop):
                self.service.sf = sf
                self.completed(hop_src=hop)
                self.assertFalse(self.service.reg_completed)
                self.part(1, hop_src=hop)
                self.service.send_welcome.assert_not_called()
                self.service.reg_partial.clear()

    def test_profile_change_discards_completed_set(self):
        self.completed()
        self.service.push_radio = Mock()
        self.service._apply_profile(dict(network_id=self.service.net_id, freq_hz=self.service.freq_hz,
                                         sf=7, bw_khz=125, max_ttl=4))
        self.assertFalse(self.service.reg_completed)
