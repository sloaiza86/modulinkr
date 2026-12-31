"""Diagnóstico y observación de versión en el enlace serie del Gateway."""
import logging
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gateway_service import GatewayService, LOG


class DiagnosticForwardingTests(unittest.TestCase):
    def test_radio_errors_keep_severity_and_device_clock(self):
        gateway = GatewayService()
        with self.assertLogs(LOG, level="DEBUG") as captured:
            gateway.handle_rx_line(
                "up=0000000012.300s ERROR    radio.config             event=radio.setfrequency_failed err=-1")
        self.assertEqual(len(captured.records), 1)
        self.assertEqual(captured.records[0].levelno, logging.ERROR)
        self.assertIn("event=radio.setfrequency_failed err=-1", captured.output[0])
        self.assertIn("source_time=up=0000000012.300s", captured.output[0])

    def test_radio_receive_errors_are_logged_without_accepting_a_frame(self):
        gateway = GatewayService()
        with self.assertLogs(LOG, level="WARNING") as captured:
            gateway.handle_rx_line("[rx] CRC PHY mismatch (errs=4)")
            gateway.handle_rx_line("[rx] err code=-12 (errs=5)")
        self.assertEqual([record.getMessage() for record in captured.records], [
            "event=radio.rx_error reason=invalid_phy_crc errors=4",
            "event=radio.rx_error reason=driver_error status=-12 errors=5",
        ])
        self.assertEqual(gateway.n_rx, 0)
        self.assertEqual(gateway.n_drop, 0)

    def test_invalid_radio_receive_diagnostics_are_ignored(self):
        gateway = GatewayService()
        with self.assertNoLogs(LOG, level="WARNING"):
            gateway.handle_rx_line("[rx] CRC PHY mismatch (errs=4294967296)")
            gateway.handle_rx_line("[rx] err code=-32769 (errs=1)")
            gateway.handle_rx_line("[rx] err code=-12 (errs=1) trailing")

    def test_version_observation_changes_only_for_valid_replies_and_boot_invalidates_profile(self):
        gateway = GatewayService()
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE radio_identity(id INTEGER PRIMARY KEY, version TEXT, port TEXT, ts REAL)")
        gateway.buf = SimpleNamespace(conn=conn)
        gateway._radio_profile = gateway._desired_radio_profile()
        gateway._radio_rx_ready = True

        def identity_row():
            return conn.execute("SELECT version, port, ts FROM radio_identity").fetchone()

        with patch("gateway_service.time.time", return_value=100):
            gateway.handle_rx_line("[fw] version=0.4.1")
        self.assertEqual(identity_row(), ("0.4.1", gateway.port, 100))
        self.assertTrue(gateway._radio_rx_ready)
        with patch("gateway_service.time.time", return_value=110):
            gateway.handle_rx_line("FW?")
            gateway.handle_rx_line("[fw] version=0.4.2 trailing")
        self.assertEqual(identity_row(), ("0.4.1", gateway.port, 100))
        with patch("gateway_service.time.time", return_value=115):
            gateway.handle_rx_line("  ModuLinkr/gateway-radio  v0.4.2")
        self.assertEqual(identity_row(), ("0.4.2", gateway.port, 115))
        self.assertIsNone(gateway._radio_profile)
        self.assertFalse(gateway._radio_rx_ready)
