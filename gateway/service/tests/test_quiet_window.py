"""Comprueba el cierre de las ventanas de silencio con una radio simulada."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from buffer import GatewayBuffer
from gateway_service import GatewayService, QUIET_LEAD_S
import protocol


class QuietWindowTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.buffer = GatewayBuffer(str(Path(directory) / "buffer.db"))
        self.addCleanup(self.buffer.close)
        self.clock = self.enterContext(patch("time.time", return_value=100000))
        self.enterContext(patch.object(protocol, "build_quiet", return_value=b""))
        self.frames = []
        self.service = self.start_service()

    def start_service(self):
        radio = object.__new__(GatewayService)
        radio.buf = self.buffer
        radio.quiet = None
        radio.net_id = 1
        radio.max_ttl = 4
        radio.sec_key = None
        radio._clock_ok = lambda: True
        radio._next_gw_seq = lambda: 1
        radio._gw_sec_ts = lambda: 0
        radio._tx = lambda data: self.frames.append(data) is None
        return radio

    def request_window(self, duration=10):
        db = self.buffer.conn
        with db:
            row = db.execute("INSERT INTO quiet_req (duration_s, created_ts) VALUES (?, ?)",
                             (duration, self.clock()))
        return row.lastrowid

    def state(self, identifier):
        return self.buffer.conn.execute(
            "SELECT state FROM quiet_req WHERE id=?", (identifier,)).fetchone()[0]

    def advance(self, seconds):
        self.clock.return_value += seconds
        self.service.quiet_tick(self.clock())

    def test_only_announced_window_is_completed_and_releases_next_request(self):
        first = self.request_window()
        self.advance(0)
        self.assertEqual(self.state(first), "running")
        self.advance(QUIET_LEAD_S + 9)
        self.assertEqual(self.state(first), "running")
        self.advance(1)
        self.assertEqual(self.state(first), "done")
        self.assertIsNone(self.service.quiet)
        second = self.request_window()
        self.advance(1)
        self.assertEqual(self.state(second), "running")
        self.assertEqual(len(self.frames), 2)

    def test_no_transmission_does_not_count_as_success(self):
        self.service._tx = lambda data: False
        identifier = self.request_window()
        self.advance(0)
        self.advance(QUIET_LEAD_S + 10)
        self.assertEqual(self.state(identifier), "failed")

    def test_restart_waits_without_repeating_the_announcement(self):
        identifier = self.request_window()
        self.advance(0)
        self.service = self.start_service()
        self.advance(QUIET_LEAD_S + 9)
        self.assertEqual(self.state(identifier), "running")
        self.advance(1)
        self.assertEqual(self.state(identifier), "failed")
        self.assertEqual(len(self.frames), 1)

    def test_actual_shortened_duration_controls_completion(self):
        identifier = self.request_window(900)
        self.advance(0)
        duration = self.service.quiet["dur"]
        self.assertLess(duration, 900)
        self.service._firmware_network_busy = True
        self.advance(QUIET_LEAD_S + duration)
        self.assertEqual(self.state(identifier), "done")
