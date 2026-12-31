"""Comprueba el reensamblado del catálogo LoRa y sus plazos de recepción."""
import hashlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buffer import GatewayBuffer
from gateway_service import GatewayService, REGISTER_FRAGMENT_BYTES, REGISTER_MAX_FRAGMENTS
import identity
import protocol
from test_catalog_relay import catalog


class RegisterReassemblyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = GatewayService()
        self.service.buf = GatewayBuffer(str(Path(folder.name) / 'gateway.db'))
        self.addCleanup(self.service.buf.close)
        self.service.identity = identity.WireIdentity(self.service.buf.conn)
        self.service.send_welcome = Mock()
        self.service.sf, self.service.bw_khz, self.service.max_ttl = 7, 125, 4
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service.sec_key = None
        self.uid = '000000000001'
        self.blob = catalog()
        self.tag = hashlib.sha256(self.blob).hexdigest()[:16]
        self.now = 100.0
        clock = patch('gateway_service.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def part(self, index, total, data, *, uid=None, boot=1, tag=None, hop=1, verified=True):
        self.service._handle_register(dict(origin_id=1, hop_src=hop, frag_idx=index, frag_total=total,
                                           catalog_frag=data, device_uid=uid or self.uid, boot_id=boot,
                                           catalog_tag=tag or self.tag, identity_verified=verified,
                                           dest_id=255, dest_uid=self.service.identity.uid,
                                           tx_uid=(uid or self.uid) if hop == 1 else f'{hop:012x}',
                                           tx_boot=boot))

    def pending(self, *, uid=None, boot=1, tag=None):
        return self.service.reg_partial[1, uid or self.uid, boot, tag or self.tag]

    def radio_part(self, index, total, data, boot=1, *, uid=None, counter=None,
                   hop=1, hop_dst=255, tx_uid=None, dest_uid=None):
        uid = uid or self.uid
        payload = bytes([index, total]) + data
        packet = bytearray([0x40, self.service.net_id, hop, hop_dst, 1, 255, 0, 0, protocol.FRAME_NODE_REGISTER, 4, len(payload)])
        packet += bytes.fromhex(uid + (dest_uid or self.service.identity.uid) + self.tag) + struct.pack('<I', boot)
        packet += bytes.fromhex(tx_uid or uid) + struct.pack('<I', boot) + (counter or index + 1).to_bytes(3, 'little')
        if self.service.sec_key is None:
            packet += payload
        else:
            stamp = struct.pack('<I', 1)
            packet += stamp + protocol._aesccm(self.service.sec_key).encrypt(bytes(packet[35:48]),
                                                                             payload, bytes(packet) + stamp)
        packet += struct.pack('<H', protocol.crc16_modbus(packet))
        self.service.handle_rx_line(f'[rx] #1 len={len(packet)} rssi=-60 snr=8 hex={packet.hex()}')

    def test_slow_out_of_order_catalog_is_stored_and_welcome_repeated_on_reregistration(self):
        parts = [self.blob[i:i + REGISTER_FRAGMENT_BYTES] for i in range(0, len(self.blob), REGISTER_FRAGMENT_BYTES)]
        self.assertGreater(len(parts), 1)
        for _ in range(2):
            for index in reversed(range(len(parts))):
                self.radio_part(index, len(parts), parts[index])
                self.now += 19
        self.assertEqual(self.service.n_reg, 2)
        self.assertEqual(self.service.send_welcome.call_count, 2)
        self.service.send_welcome.assert_called_with(1, 1, protocol.ACK_OK)
        stored = self.service.buf.catalog_get(1)
        self.assertEqual((stored['device_uid'], stored['boot_id'], stored['catalog_tag']), (self.uid, 1, self.tag))
        self.assertFalse(self.service.reg_partial)

    def test_serial_registration_requires_the_current_radio_profile(self):
        profile = self.service._desired_radio_profile()
        for unconfirmed in (None, (*profile[:2], 12, profile[3])):
            with self.subTest(profile=unconfirmed):
                self.service._radio_profile = unconfirmed
                self.radio_part(0, 2, self.blob[:100])
                self.assertFalse(self.service.reg_partial)
                self.assertEqual(self.service.n_rx, 0)
        self.service._radio_profile = profile
        self.radio_part(0, 2, self.blob[:100])
        self.assertEqual(self.pending().fragments, {0: self.blob[:100]})
        self.assertEqual(self.service.n_rx, 1)

    def test_duplicate_does_not_extend_inactivity_and_invalid_fragment_clears_round(self):
        self.part(0, 3, self.blob[:100])
        part = self.pending()
        initial = part.idle_deadline
        self.now = initial - 1
        self.part(0, 3, self.blob[:100])
        self.assertEqual((part.idle_deadline, part.fragments), (initial, {0: self.blob[:100]}))
        with self.assertLogs('modulinkr.gateway', level='WARNING'):
            self.part(0, 3, b'changed')
        self.assertFalse(self.service.reg_partial)
        for index, total, fragment in ((1, 4, b'inconsistent total'), (3, 3, b'invalid index'),
                                       (1, 3, b''), (1, 3, b'a' * (REGISTER_FRAGMENT_BYTES + 1))):
            self.part(0, 3, self.blob[:100])
            self.part(index, total, fragment)
            self.assertFalse(self.service.reg_partial)
        self.part(0, 3, self.blob[:100])
        self.part(1, 3, self.blob[100:200])
        self.part(2, 3, self.blob[200:])
        self.service.send_welcome.assert_called_once_with(1, 1, protocol.ACK_OK)

    def test_authenticated_radio_round_does_not_bind_until_valid_and_can_retry(self):
        self.service.sec_key = bytes(range(16))
        uid, other_uid = self.uid, '000000000002'
        blob = self.blob
        self.radio_part(0, 2, blob[:150], boot=4, counter=1)
        self.radio_part(0, 2, blob[:150], boot=99, uid=other_uid, counter=1)
        self.radio_part(2, 2, b'malformed', boot=99, uid=other_uid, counter=2)
        self.radio_part(0, 2, b'conflict', boot=4, counter=2)
        self.assertFalse(self.service.reg_partial)
        self.assertEqual(self.service.buf.conn.execute('SELECT origin FROM identity_bindings').fetchall(), [(255,)])
        self.assertEqual(self.service.buf.conn.execute("SELECT count(*) FROM identity_quarantine WHERE reason='catalog_conflict'").fetchone(), (2,))
        self.service.send_welcome.assert_not_called()
        self.radio_part(0, 2, blob[:150], boot=4, counter=3)
        self.radio_part(1, 2, blob[150:], boot=4, counter=4)
        self.assertEqual(self.service.buf.conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=1').fetchone(), (uid, 4, 0))
        self.service.send_welcome.assert_called_once_with(1, 1, protocol.ACK_OK)

    def test_wrong_destination_and_unrelated_hop_cannot_poison_the_round(self):
        self.service.sec_key = bytes(range(16))
        self.radio_part(0, 2, self.blob[:150], counter=1)
        self.radio_part(0, 2, b'bad', counter=2, dest_uid='000000000099')
        self.radio_part(0, 2, b'bad', counter=3, hop_dst=2)
        self.radio_part(0, 2, b'bad', counter=4, tx_uid='000000000002')
        self.assertEqual(self.pending().fragments, {0: self.blob[:150]})
        self.radio_part(1, 2, self.blob[150:], counter=5)
        self.service.send_welcome.assert_called_once_with(1, 1, protocol.ACK_OK)

    def test_inactivity_and_absolute_deadline_release_memory_during_silence(self):
        self.part(0, 6, b'zero')
        initial = self.pending()
        self.now = initial.idle_deadline
        self.service._expire_registrations(self.now)
        self.assertFalse(self.service.reg_partial)
        self.part(1, 6, b'one')
        part = self.pending()
        absolute = part.deadline
        for index in (2, 3):
            self.now = part.idle_deadline - 1
            self.part(index, 6, bytes([index]))
        self.assertEqual(part.deadline, absolute)
        self.assertGreater(part.idle_deadline, absolute)
        self.now = absolute
        self.service._expire_registrations(self.now)
        self.assertFalse(self.service.reg_partial)
        self.service.send_welcome.assert_not_called()

    def test_session_uid_and_tag_do_not_mix_and_older_session_does_not_erase_progress(self):
        self.part(1, 2, self.blob[150:], uid='000000000002')
        self.part(1, 2, self.blob[150:], tag='1122334455667788')
        self.part(1, 2, self.blob[150:], boot=1)
        self.part(0, 2, self.blob[:150], boot=2)
        self.part(1, 2, self.blob[150:], boot=1)
        self.service.send_welcome.assert_not_called()
        self.assertEqual(self.pending(boot=2).fragments, {0: self.blob[:150]})
        self.part(1, 2, self.blob[150:], boot=2)
        self.service.send_welcome.assert_called_once_with(1, 1, protocol.ACK_OK)
        self.assertEqual(self.service.buf.catalog_get(1)['boot_id'], 2)

    def test_many_reboots_can_start_a_fresh_round_without_waiting_for_expiry(self):
        for boot in range(1, 7):
            self.part(0, 2, self.blob[:150], boot=boot)
        self.part(1, 2, self.blob[150:], boot=6)
        self.assertEqual(self.service.buf.catalog_get(1)['boot_id'], 6)
        self.assertFalse(self.service.reg_partial)
        self.service.send_welcome.assert_called_once_with(1, 1, protocol.ACK_OK)

    def test_receiver_bounds_fragment_count_bytes_and_verifies_hash_and_declared_node(self):
        self.part(0, REGISTER_MAX_FRAGMENTS + 1, b'data')
        self.part(0, 1, b'data', verified=False)
        self.assertFalse(self.service.reg_partial)
        for index in range(REGISTER_MAX_FRAGMENTS):
            self.part(index, REGISTER_MAX_FRAGMENTS, b'a' * REGISTER_FRAGMENT_BYTES)
        self.assertFalse(self.service.reg_partial)
        self.part(0, 2, self.blob[:150], boot=2, tag='1122334455667788')
        self.part(1, 2, self.blob[150:], boot=2, tag='1122334455667788')
        other = catalog(node=2)
        tag = hashlib.sha256(other).hexdigest()[:16]
        self.part(0, 2, other[:150], tag=tag)
        self.part(1, 2, other[150:], tag=tag)
        self.service.send_welcome.assert_not_called()
        self.assertIsNone(self.service.buf.catalog_get(1))
        self.assertFalse(self.service.reg_partial)

    def test_late_round_or_different_tag_cannot_displace_a_newer_catalog(self):
        self.part(0, 2, self.blob[:150], boot=4)
        self.part(1, 2, self.blob[150:], boot=4, tag='1122334455667788')
        self.assertEqual(self.pending(boot=4).fragments, {0: self.blob[:150]})
        self.part(1, 2, self.blob[150:], boot=4)
        for boot, tag in ((3, self.tag), (4, '1122334455667788')):
            self.part(0, 2, self.blob[:150], boot=boot, tag=tag)
            self.part(1, 2, self.blob[150:], boot=boot, tag=tag)
        self.assertFalse(self.service.reg_partial)
        self.assertEqual(self.service.buf.catalog_get(1)['boot_id'], 4)
        self.service.send_welcome.assert_called_once_with(1, 1, protocol.ACK_OK)

    def test_newer_catalog_stored_by_another_transport_supersedes_current_assembly(self):
        self.part(0, 2, self.blob[:150], boot=3)
        latest_blob = catalog(version='0.0.89+test')
        latest_tag = hashlib.sha256(latest_blob).hexdigest()[:16]
        latest = protocol.parse_catalog(latest_blob)
        latest.update(device_uid=self.uid, boot_id=4, catalog_tag=latest_tag)
        self.service.buf.catalog_upsert(1, latest)
        self.part(1, 2, self.blob[150:], boot=3)
        self.service.send_welcome.assert_not_called()
        self.assertFalse(self.service.reg_partial)
        current = self.service.buf.catalog_get(1)
        self.assertEqual((current['boot_id'], current['catalog_tag']), (4, latest_tag))
        self.assertEqual(self.service.buf.conn.execute('SELECT count(*) FROM identity_catalogs').fetchone(), (2,))

    def test_slow_registration_survives_busy_retries_and_releases_stalled_catalog(self):
        self.service.sf = 12
        self.service.sec_key = bytes(16)
        # Tiempos relativos del registro de seis fragmentos del Atom 1 a SF12.
        # Entre el índice 4 y la siguiente ronda llegaron dos índices ya conocidos.
        start = self.now
        arrivals = [(0.000, 0), (11.018, 1), (33.070, 3), (44.103, 4),
                    (66.193, 0), (189.766, 1), (254.274, 0), (277.142, 1), (303.261, 3)]
        for elapsed, index in arrivals:
            self.now = start + elapsed
            self.part(index, 6, bytes([index]), boot=136)
        part = self.pending(boot=136)
        self.assertEqual(set(part.fragments), {0, 1, 3, 4})
        idle_s = self.service._register_idle_s(1, 1, 6)
        self.assertAlmostEqual(part.idle_deadline, start + 44.103 + idle_s)
        self.assertAlmostEqual(part.deadline, start + 2 * idle_s)
        self.assertLess(part.idle_deadline, part.deadline)
        self.now = part.idle_deadline
        self.service._expire_registrations(self.now)
        self.assertFalse(self.service.reg_partial)
        self.service.send_welcome.assert_not_called()

    def test_fast_registration_still_uses_its_original_budget(self):
        for secure in (False, True):
            self.service.sec_key = bytes(16) if secure else None
            overhead = protocol.IDENTITY_HEADER_BYTES + 2 + (8 if secure else 0)
            air_s = protocol.toa_ms(overhead + protocol.IDENTITY_MAX_PAYLOAD, 7, 125) / 1000
            for hop_src, hops in ((1, 1), (2, 5)):
                expected = 60.5 + 6 * (2 + hops * (2 * air_s + 0.5))
                self.assertEqual(self.service._register_idle_s(1, hop_src, 6), expected)

    def test_profile_route_and_catalog_length_affect_the_bounded_window(self):
        short = self.service._register_idle_s(1, 1, 2)
        direct = self.service._register_idle_s(1, 1, 12)
        self.assertGreater(direct, short)
        self.service.sf = 12
        self.service.sec_key = bytes(range(16))
        slow = self.service._register_idle_s(1, 1, 12)
        self.assertGreater(slow, direct)
        full_frame_s = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + 184, 12, 125) / 1000
        welcome_s = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + 5, 12, 125) / 1000
        tx_result = 2 * full_frame_s + 0.5
        tx_series = tx_result + 3 * (tx_result + 1.5 * full_frame_s)
        self.assertAlmostEqual(slow, 60.5 + 12 * (1 + 0.5 + welcome_s + tx_series) + tx_series + 2)
        self.assertGreater(self.service._register_idle_s(1, 2, 12), slow)
        self.part(0, 3, self.blob[:100])
        self.service.push_radio = Mock()
        self.service._apply_profile(dict(network_id=self.service.net_id, freq_hz=self.service.freq_hz,
                                         sf=7, bw_khz=125, max_ttl=4))
        self.assertFalse(self.service.reg_partial)


if __name__ == '__main__':
    unittest.main()
