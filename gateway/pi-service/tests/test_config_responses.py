"""Comprueba cómo se asocian las respuestas de configuración LoRa."""
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import protocol
from gateway_service import CFG_GET_MAX_TRIES, CFG_GET_RETRY_S, GatewayService


class ConfigResponseTests(unittest.TestCase):
    def setUp(self):
        self.service = GatewayService()
        self.service.buf = Mock()
        self.service.buf.conn.execute.return_value.fetchone.return_value = None
        self.service.sec_key = None
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service._update_node_status = Mock()
        self.service.cfg_tx = dict(push_id=7, origin=1, xfer=22, chunks=[b'a', b'b'],
                                   pending={0, 1}, phase='sending')
        self.service.cfg_rx = dict(read_id=8, origin=1, req=23, tries=0, total=0, frags={})

    def receive(self, frame_type, payload, *, origin=1, hop=1):
        gateway = protocol.ADDR_GATEWAY
        frame = bytearray([protocol.IDENTITY_SCHEMA_VERSION, self.service.net_id, hop, gateway,
                           origin, gateway, 1, 0, frame_type, 4, len(payload)])
        frame += origin.to_bytes(6, 'big') + gateway.to_bytes(6, 'big') + bytes(8)
        frame += struct.pack('<I', 1) + hop.to_bytes(6, 'big') + struct.pack('<I', 1) + b'\x01\x00\x00'
        frame += payload
        frame += struct.pack('<H', protocol.crc16_modbus(frame))
        self.service.handle_rx_line(f'[rx] #1 len={len(frame)} rssi=-60 snr=8 hex={frame.hex()}')
        self.assertEqual(self.service.n_drop, 0)

    def test_ack_requires_the_origin_transfer_and_a_valid_map(self):
        push = self.service.cfg_tx
        for origin, transfer, total, mask in ((2, 22, 2, 3), (1, 21, 2, 3),
                                               (1, 22, 3, 3), (1, 22, 2, 7)):
            with self.subTest(origin=origin, transfer=transfer, total=total, mask=mask):
                self.receive(protocol.FRAME_CONFIG_ACK, struct.pack('<IBI', transfer, total, mask),
                             origin=origin, hop=2)
                self.assertEqual(push['pending'], {0, 1})
        self.receive(protocol.FRAME_CONFIG_ACK, struct.pack('<IBI', 22, 2, 1), hop=2)
        self.assertEqual(push['pending'], {1})
        push['phase'] = 'waiting'
        self.receive(protocol.FRAME_CONFIG_ACK, struct.pack('<IBI', 22, 2, 3), hop=2)
        self.assertEqual(push['pending'], set())
        push['phase'] = 'committing'
        self.receive(protocol.FRAME_CONFIG_ACK, struct.pack('<IBI', 22, 2, 1), hop=2)
        self.assertEqual(push['pending'], set())

    def test_write_result_requires_commit_and_the_expected_node(self):
        result = struct.pack('<IB', 22, 0)
        self.receive(protocol.FRAME_CONFIG_RESULT, result, hop=2)
        self.service.buf.config_push_state.assert_not_called()
        self.service.cfg_tx['phase'] = 'committing'
        self.receive(protocol.FRAME_CONFIG_RESULT, result, origin=2, hop=2)
        self.receive(protocol.FRAME_CONFIG_RESULT, struct.pack('<IB', 21, 0), hop=2)
        self.receive(protocol.FRAME_CONFIG_RESULT, struct.pack('<IB', 22, 255), hop=2)
        self.service.buf.config_push_state.assert_not_called()
        self.receive(protocol.FRAME_CONFIG_RESULT, result, hop=2)
        self.service.buf.config_push_state.assert_called_once_with(7, 'done', 'aplicado')

    def test_read_data_requires_get_and_the_expected_node(self):
        fragment = struct.pack('<IBBH', 23, 0, 1, 0) + b'{}'
        self.receive(protocol.FRAME_CONFIG_DATA, fragment, hop=2)
        self.service.cfg_rx['tries'] = 1
        self.receive(protocol.FRAME_CONFIG_DATA, fragment, origin=2, hop=2)
        self.service.buf.config_read_progress.assert_not_called()
        self.service.buf.config_read_state.assert_not_called()
        self.receive(protocol.FRAME_CONFIG_DATA, fragment, hop=2)
        self.service.buf.config_read_state.assert_called_once_with(
            8, 'done', config='{}', detail='2 B en 1 fragmentos')

    def test_read_error_can_close_read_without_a_commit(self):
        failure = struct.pack('<IB', 23, 6) + b'configuration exceeds 32 fragments'
        self.receive(protocol.FRAME_CONFIG_RESULT, failure, hop=2)
        self.service.cfg_rx['tries'] = 1
        self.receive(protocol.FRAME_CONFIG_RESULT, failure, origin=2, hop=2)
        self.service.buf.config_read_state.assert_not_called()
        self.receive(protocol.FRAME_CONFIG_RESULT, failure, hop=2)
        self.service.buf.config_read_state.assert_called_once_with(
            8, 'failed', config=None, detail='demasiado grande: configuration exceeds 32 fragments')
        self.service.buf.config_push_state.assert_not_called()

    def prepare_read(self):
        service = self.service
        service.buf.hop_for.return_value = 1
        service.buf.catalog_get.return_value = None
        service._tx = Mock(return_value=True)
        service._gw_sec_ts = Mock(return_value=1)
        service.cfg_rx.update(next_ms=0, vence=service._operation_timeout_s(
            1, CFG_GET_MAX_TRIES * CFG_GET_RETRY_S))
        return service

    def fragment(self, at, index, *, request=23, origin=1):
        # Cada fragmento contiene un byte de un documento de 18 bytes.
        data = b'{"value":"abcdef"}'
        payload = struct.pack('<IBBH', request, index, len(data), index) + data[index:index + 1]
        with patch('gateway_service.time.monotonic', return_value=at):
            self.receive(protocol.FRAME_CONFIG_DATA, payload, origin=origin, hop=2)

    def test_read_reserves_retries_for_missing_fragments(self):
        service = self.prepare_read()
        # El primer intento se pierde. Llegan 17 fragmentos y el 15 se adelanta al 14.
        arrivals = (21.90, 25.88, 29.88, 33.89, 37.93, 42.32, 43.95, 47.98, 51.97,
                    56.03, 60.04, 64.04, 68.07, 72.09, 82.27, 80.31, 86.23)
        events = [(at, i) for i, at in enumerate(arrivals)]
        events.extend((at, None) for at in (0.51, 20.55, 40.76, 60.77, 80.87, 100.87))
        with patch.object(protocol, 'build_config_get', wraps=protocol.build_config_get) as build:
            for at, index in sorted(events):
                if index is None:
                    service.config_read_tick(at)
                else:
                    self.fragment(at, index)
            service.buf.config_read_state.assert_not_called()
            self.assertEqual(service._tx.call_count, 2)
            self.fragment(103, 16)
            self.fragment(104, 17, request=22)
            self.fragment(105, 17, origin=2)
            service.config_read_tick(106.22)
            self.assertEqual(service._tx.call_count, 2)
            service.config_read_tick(106.24)
            self.assertEqual([call.args[2:4] for call in build.call_args_list],
                             [(23, 0), (23, 0), (23, (1 << 17) - 1)])
            self.fragment(107, 17)
        service.buf.config_read_state.assert_called_once_with(
            8, 'done', config='{"value":"abcdef"}', detail='18 B en 18 fragmentos')

    def test_read_without_progress_still_exhausts_attempts(self):
        service = self.prepare_read()
        for i in range(CFG_GET_MAX_TRIES + 1):
            service.config_read_tick(i * CFG_GET_RETRY_S)
        self.assertEqual(service._tx.call_count, CFG_GET_MAX_TRIES)
        self.assertEqual(service.buf.config_read_state.call_args.args, (8, 'failed'))

    def test_read_progress_does_not_extend_absolute_deadline(self):
        service = self.prepare_read()
        deadline = service.cfg_rx['vence']
        service.config_read_tick(0)
        for i in range(1, 14):
            self.fragment(i * 15, i)
            service.config_read_tick(i * 15)
            self.assertIsNotNone(service.cfg_rx)
        self.assertEqual(service._tx.call_count, 1)
        service.config_read_tick(deadline + 0.1)
        self.assertEqual(service.buf.config_read_state.call_args.args, (8, 'failed'))
        self.assertIsNone(service.cfg_rx)
