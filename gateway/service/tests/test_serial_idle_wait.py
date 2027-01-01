"""Comprueba el plazo serie con un terminal virtual, sin usar la radio."""

import os
from pathlib import Path
import pty
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gateway_service
from gateway_service import GatewayService
from radio_rx_parser import MAX_FRAME_BYTES, SERIAL_LINE_MAX, SerialLineReader, parse_rx


class SerialIdleWaitTests(unittest.TestCase):
    def test_radio_open_failure_is_counted_until_recovery_without_logging_raw_errors(self):
        gateway = SimpleNamespace(port='virtual', baud=115200, buf=Mock(), ser=None)
        failure = gateway_service.serial.SerialException('private-detail')
        with patch.object(gateway_service.serial, 'Serial', side_effect=[
                failure, failure, failure, Mock(), failure]), \
                patch.object(gateway_service.time, 'monotonic') as clock, \
                self.assertLogs('modulinkr.gateway', level='WARNING') as logs:
            for stamp, expected in [(1, False), (2, False), (61, False), (62, True), (63, False)]:
                clock.return_value = stamp
                self.assertEqual(GatewayService._open_serial(gateway), expected)
        self.assertNotIn('private-detail', ' '.join(logs.output))
        self.assertEqual(len(logs.output), 3)
        for line, count in zip(logs.output, (1, 3, 1)):
            self.assertIn('event=radio.open_failed', line)
            self.assertIn(f'attempts={count}', line)
            self.assertIn('retry=true', line)

    def test_short_idle_wait_preserves_the_next_serial_bytes(self):
        peer_fd, gateway_fd = pty.openpty()
        self.addCleanup(os.close, peer_fd)
        self.addCleanup(os.close, gateway_fd)
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE radio_identity (version TEXT)")
        conn.execute("INSERT INTO radio_identity VALUES ('previous')")
        gateway = SimpleNamespace(
            port=os.ttyname(gateway_fd), baud=115200,
            buf=SimpleNamespace(conn=conn), ser=None,
        )
        self.assertTrue(GatewayService._open_serial(gateway))
        self.addCleanup(gateway.ser.close)

        self.assertEqual(gateway.ser.timeout, 0.05)
        self.assertEqual(gateway.ser.read(1), b"")

        reader = SerialLineReader()
        os.write(peer_fd, b"[tx] id=0123456789abcdef len=69")
        self.assertEqual(list(reader.read(gateway.ser)), [])
        self.assertEqual(list(reader.read(gateway.ser)), [])
        os.write(peer_fd, b" tx=0 rx=0 total=1\r\n")
        self.assertEqual(list(reader.read(gateway.ser)),
                         ["[tx] id=0123456789abcdef len=69 tx=0 rx=0 total=1"])
        self.assertIsNone(conn.execute("SELECT 1 FROM radio_identity").fetchone())

    def test_overlong_line_is_discarded_until_newline_and_invalid_utf8_is_skipped(self):
        reader = SerialLineReader()
        self.assertEqual(list(reader.feed(b"x" * SERIAL_LINE_MAX)), [])
        self.assertEqual(list(reader.feed(b"x")), [])
        self.assertEqual(list(reader.feed(b"[wifi] retry\n\xff[fw] version=0.4.1\n[fw] ve")), [])
        self.assertEqual(list(reader.feed(b"rsion=0.4.1\r\n")), ["[fw] version=0.4.1"])
        self.assertEqual(list(reader.feed(b"x" * SERIAL_LINE_MAX + b"\n")), ["x" * SERIAL_LINE_MAX])

    def test_rx_envelope_requires_exact_lengths_and_finite_signal_fields(self):
        frame = bytes(range(MAX_FRAME_BYTES))
        valid = f"[rx] #4294967295 len={len(frame)} rssi=-100.5 snr=-7.0 hex={frame.hex()}"
        self.assertEqual(parse_rx(valid), (frame, -100.5, -7.0))
        for malformed in (
            valid + " trailing", "prefix " + valid, valid[:-1], valid + "00",
            valid.replace("4294967295", "4294967296"), valid.replace("len=242", "len=241"),
            valid.replace("-100.5", "nan"), valid.replace("-7.0", "--7.0"),
            "[rx] #1 len=12 rssi=-100 snr=7 hex=" + "00" * 12
        ):
            with self.subTest(line=malformed[:64]):
                self.assertIsNone(parse_rx(malformed))
