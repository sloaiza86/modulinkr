"""Comprueba la respuesta del temporizador OTA cuando SQLite tiene otro escritor."""

import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import firmware_campaigns
import firmware_incidents
import firmware_network
import gateway_service as gateway
from buffer import GatewayBuffer
from identity import WireIdentity


class FirmwareCampaignTimerTests(unittest.TestCase):
    initial_timeout_ms = 1250
    failure_at = 1_800_000_010.0
    image_id = 'a' * 64
    scheduled_id = '1' * 32
    paused_id = '2' * 32

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        database = self.root / 'buffer.db'
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        self.conn = buffer.conn
        self.conn.execute(f'PRAGMA busy_timeout = {self.initial_timeout_ms}')
        self.writer = sqlite3.connect(database)
        self.addCleanup(self.writer.close)

        self.service = gateway.GatewayService.__new__(gateway.GatewayService)
        self.service.buf = buffer
        self.service.identity = WireIdentity(self.conn)
        self.service.sec_key = bytes(16)
        self.service.ser = None
        self.service.mqtt = None
        self.service._clock_ok = lambda: True
        self.service._firmware_network_started = True
        self.service._firmware_network_busy = True
        self.service._campaign_database_busy = False
        self.service._campaign_errors_pending = {}
        self.service._campaign_incident_at = float('-inf')
        self.images = self.root / 'images'

        settings = json.dumps(dict(timezone='UTC', start_time='01:00', end_time='02:00',
                                   starts_at='2099-01-01T00:00:00Z', radio_mode='coexist'))
        with self.conn:
            firmware_campaigns.initialize(self.conn)
            self.conn.execute('INSERT INTO firmware_campaign_images VALUES (?,160,?,160,?)',
                              (self.image_id, '0.0.141+010203040506', self.failure_at - 1))
            for campaign_id, state in ((self.scheduled_id, 'scheduled'), (self.paused_id, 'paused')):
                self.conn.execute('INSERT INTO firmware_campaigns VALUES (?,?,?,?,?,?,?,?,?)',
                                  (campaign_id, self.service.identity.uid, self.image_id, campaign_id,
                                   'b' * 64, settings, state, self.failure_at - 1, self.failure_at - 1))
                self.conn.execute('INSERT INTO firmware_campaign_targets VALUES (?,?,1,NULL,NULL,?,?,?)',
                                  (campaign_id, '000000000001', 'waiting_window', b'\x00', self.failure_at - 1))

    def tick_at(self, timestamp):
        with patch.object(gateway.time, 'time', return_value=timestamp):
            self.service._run_campaign_tick(self.images)

    def switch_scheduled_campaign(self):
        self.writer.execute("UPDATE firmware_campaigns SET state='paused' WHERE campaign_id=?",
                            (self.scheduled_id,))
        self.writer.execute("UPDATE firmware_campaigns SET state='scheduled' WHERE campaign_id=?",
                            (self.paused_id,))

    def test_writer_contention_returns_quickly_without_releasing_radio_reservation(self):
        statements = []
        self.conn.set_trace_callback(statements.append)
        self.addCleanup(self.conn.set_trace_callback, None)
        self.writer.execute('BEGIN IMMEDIATE')

        with self.assertLogs(gateway.LOG, level='WARNING') as logs:
            start = time.perf_counter()
            self.tick_at(self.failure_at)
            elapsed = time.perf_counter() - start

        self.assertLess(elapsed, 0.5)
        self.assertTrue(self.service._firmware_network_busy)
        self.assertEqual(self.conn.execute('PRAGMA busy_timeout').fetchone()[0], self.initial_timeout_ms)
        self.assertFalse(self.conn.in_transaction)
        self.assertTrue(any('event=firmware_campaign.database_busy' in line and 'campaign_count=1' in line
                            and 'sqlite_errorcode=' in line for line in logs.output), logs.output)
        self.assertFalse(any('INSERT' in sql.upper() and 'firmware_campaign_incidents' in sql
                             for sql in statements), statements)
        self.assertFalse(any('firmware_incident_cursor' in sql for sql in statements), statements)

    def test_recovery_records_one_resolved_incident_with_original_campaign_and_times(self):
        self.writer.execute('BEGIN IMMEDIATE')
        with self.assertLogs(gateway.LOG, level='WARNING') as logs:
            self.tick_at(self.failure_at)
            self.tick_at(self.failure_at + 2)
        self.assertEqual(sum('event=firmware_campaign.database_busy' in line for line in logs.output), 1)

        self.switch_scheduled_campaign()
        self.writer.commit()
        recovered_at = self.failure_at + 4
        self.tick_at(recovered_at)
        self.tick_at(recovered_at + 1)

        self.assertEqual(self.conn.execute('''SELECT campaign_id,first_seen,last_seen,resolved_at
            FROM firmware_campaign_incidents WHERE code='execution_failed' ''').fetchall(),
            [(self.scheduled_id, self.failure_at, self.failure_at + 2, recovered_at)])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM operational_events WHERE code='firmware.campaign.incident'")
                         .fetchone()[0], 1)
        self.assertEqual(self.conn.execute('PRAGMA busy_timeout').fetchone()[0], self.initial_timeout_ms)

    def test_contention_attributes_the_incident_after_a_concurrent_campaign_change(self):
        real_tick = firmware_network.tick

        def contend_after_campaign_change(service, images):
            with self.writer:
                self.switch_scheduled_campaign()
            self.writer.execute('BEGIN IMMEDIATE')
            real_tick(service, images)

        with patch.object(firmware_network, 'tick', side_effect=contend_after_campaign_change), \
                self.assertLogs(gateway.LOG, level='WARNING'):
            self.tick_at(self.failure_at)

        self.writer.rollback()
        self.tick_at(self.failure_at + 1)

        self.assertEqual(self.conn.execute('''SELECT campaign_id,first_seen,resolved_at
            FROM firmware_campaign_incidents WHERE code='execution_failed' ''').fetchall(),
            [(self.paused_id, self.failure_at, self.failure_at + 1)])

    def test_recovery_extends_an_existing_incident_closed_during_contention(self):
        first_seen = self.failure_at - 2
        with self.conn:
            incident_id = firmware_incidents.record(
                self.conn, self.scheduled_id, '', 'execution_failed', 'scheduling', first_seen)

        self.writer.execute('BEGIN IMMEDIATE')
        with self.assertLogs(gateway.LOG, level='WARNING'):
            self.tick_at(self.failure_at)
            self.tick_at(self.failure_at + 2)

        cancelled_at = self.failure_at + 3
        with self.writer:
            self.writer.execute("UPDATE firmware_campaigns SET state='cancelled' WHERE campaign_id=?",
                                (self.scheduled_id,))
            firmware_incidents.close(self.writer, self.scheduled_id, cancelled_at, 'cancelled')
        self.tick_at(self.failure_at + 4)

        self.assertEqual(self.conn.execute('''SELECT incident_id,first_seen,last_seen,resolved_at,resolution
            FROM firmware_campaign_incidents WHERE code='execution_failed' ''').fetchall(),
            [(incident_id, first_seen, self.failure_at + 2, cancelled_at, 'campaign_closed')])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM operational_events WHERE code='firmware.campaign.incident'")
                         .fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
