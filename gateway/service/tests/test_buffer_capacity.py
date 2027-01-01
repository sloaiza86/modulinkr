"""Comprobaciones de capacidad y conservación de la cola local."""

from contextlib import closing
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backup_snapshot import capture_gateway, merge_gateway_database
from buffer import GatewayBuffer, buffer_totals
import firmware_campaigns
import identity
import operational_events


DEPLOYMENT = '111122223333'
DEVICE = 'aabbccddeeff'
TAG = 'a' * 16


def capture(store, seq, seconds=5):
    sample = dict(identity_verified=True, origin_id=3, device_uid=DEVICE, boot_id=1, catalog_tag=TAG,
                  seq=seq, ts=1700000000 + seconds * seq, reads=[19.5], schema_version=4, frame_type=1,
                  hop_src=3, ttl=1)
    return store.accept(sample, -50, 8)


class CapacityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = str(Path(directory.name) / "samples.db")
        self.store = GatewayBuffer(self.database)
        self.addCleanup(self.store.conn.close)

    def captures(self, origin, interval, count=10):
        self.store.conn.executemany(
            """INSERT INTO buffer(origin_id,ts,seq,t_recv,reads_json) VALUES(?,?,?,?,?)""",
            ((origin, 100000 + interval * seq, seq, 200000, '[21,15]') for seq in range(count)))
        self.store.conn.commit()

    def test_only_buffer_startup_builds_history_indexes_and_restores_cache_limit(self):
        conn = self.store.conn
        with closing(sqlite3.connect(self.database)) as other:
            cache = other.execute("PRAGMA cache_size").fetchone()
        self.assertEqual(conn.execute("PRAGMA cache_size").fetchone(), cache)
        conn.execute("DROP INDEX operational_controls_device")
        operational_events.install_operation_triggers(conn)
        query = "SELECT 1 FROM sqlite_master WHERE type='index' AND name='operational_controls_device'"
        self.assertIsNone(conn.execute(query).fetchone())
        self.store.close()
        with closing(GatewayBuffer(self.database)) as restarted:
            self.assertEqual(restarted.conn.execute(query).fetchone(), (1,))
            self.assertEqual(restarted.conn.execute("PRAGMA cache_size").fetchone(), cache)

    def test_delivery_cascade_and_firmware_references_are_enforced_after_restart(self):
        self.store.close()
        with closing(GatewayBuffer(self.database)) as restarted:
            conn = restarted.conn
            with conn:
                firmware_campaigns.initialize(conn)
                conn.execute("""INSERT INTO modbus_raw_requests
                    (id,origin,device_uid,node_name,slave_id,signature,body,request_hex,created,expires,updated)
                    VALUES(1,3,?,'Sensor',1,1,X'00','00',1,2,1)""", (DEVICE,))
                conn.execute("INSERT INTO modbus_raw_delivery(request_id) VALUES(1)")
                conn.execute("DELETE FROM modbus_raw_requests WHERE id=1")
                self.assertIsNone(conn.execute("SELECT 1 FROM modbus_raw_delivery").fetchone())
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("""INSERT INTO firmware_campaign_targets
                        VALUES('missing',?,3,NULL,NULL,'pending',X'',0)""", (DEVICE,))
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_notice_identity_only_searches_later_changes_at_its_origin(self):
        conn = self.store.conn
        with conn:
            conn.execute("INSERT INTO identity_bindings VALUES(3,?,1,1,1,0)", (DEVICE,))
            conn.executemany("INSERT INTO identity_resolutions(origin,uid,reason,created) VALUES(?,?,?,?)",
                             ((n % 200 + 1, DEVICE, 'accepted', n) for n in range(4000)))
        conn.set_progress_handler(lambda: 1, 200)
        try:
            self.assertEqual(operational_events.historical_uid(conn, 3, 3802), DEVICE)
            self.assertIsNone(operational_events.historical_uid(conn, 3, 3801))
        finally:
            conn.set_progress_handler(None, 0)

    def test_capacity_follows_distinct_capture_rates_not_delivery_bursts(self):
        self.captures(1, 30)
        self.captures(2, 60)
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=2**30), 4320)
        self.assertEqual(self.store.adjust_capacity(hours=48, free_bytes=2**30), 8640)
        capacity, dropped = self.store.conn.execute("SELECT capacity, dropped FROM buffer_runtime").fetchone()
        self.assertEqual((capacity, dropped), (8640, 0))

    def test_keep_backlog_when_rate_slows_or_space_runs_low(self):
        self.captures(1, 1, 1500)
        self.assertLess(self.store.adjust_capacity(hours=24, free_bytes=20*1024**2), 86400)
        self.assertGreaterEqual(self.store.max_entries, 1500)
        self.store._enforce_cap()
        self.assertEqual(self.store.pending_publish(), 1500)
        self.store.conn.close()
        restored = GatewayBuffer(self.database)
        self.addCleanup(restored.conn.close)
        self.assertGreaterEqual(restored.adjust_capacity(hours=1, free_bytes=0), 1500)
        self.assertEqual(restored.pending_publish(), 1500)

    def test_failure_to_measure_disk_does_not_reduce_capacity(self):
        self.captures(1, 5)
        previous = self.store.adjust_capacity(hours=24, free_bytes=2**30)
        with patch("buffer.shutil.disk_usage", side_effect=OSError):
            self.assertEqual(self.store.adjust_capacity(hours=24), previous)

    def test_initial_target_respects_the_space_budget_and_never_uses_an_old_measurement(self):
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=5000*2048), 500)
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=0), 1)
        self.restore(1000)
        self.store.conn.execute('UPDATE buffer SET ts=1700005000-(1000-seq)*120')
        self.store.conn.commit()
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=2**31), 1000)
        with patch('buffer.shutil.disk_usage', side_effect=OSError):
            self.assertEqual(self.store.adjust_capacity(hours=24), 1000)
            self.assertTrue(capture(self.store, 1001))
        self.assertEqual(self.store.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (1000, 1))

    def test_invalid_configuration_cannot_silently_discard_all_samples(self):
        for hours in (0,-1):
            with self.assertRaises(ValueError):
                self.store.adjust_capacity(hours=hours, free_bytes=2**30)
        with self.assertRaises(ValueError):
            GatewayBuffer(self.database, max_entries=0)

    def test_cold_start_and_gaps(self):
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=2**30), 1000)
        self.captures(1, 60)
        self.store.conn.execute("UPDATE buffer SET ts=1000000 WHERE seq=9")
        self.store.conn.commit()
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=2**30), 1440)
        self.assertEqual(self.store.telemetry_interval_s(), 60.0)

    def test_constraint_failures_are_not_duplicates_and_leave_no_partial_capture(self):
        self.restore(1)
        conn = self.store.conn
        conn.execute("""CREATE TEMP TRIGGER fail_sample BEFORE INSERT ON buffer WHEN NEW.seq=2
                        BEGIN SELECT RAISE(ABORT,'private-detail'); END""")
        with self.assertLogs('modulinkr.routes', level='ERROR') as events:
            self.assertIsNone(capture(self.store, 2))
            self.assertFalse(conn.in_transaction)
            conn.execute('DROP TRIGGER fail_sample')
            with patch('buffer.node_locations.store_sqlite', side_effect=sqlite3.IntegrityError('private-detail')):
                self.assertIsNone(capture(self.store, 2))
        self.assertNotIn('private-detail', ' '.join(events.output))
        self.assertEqual(len(events.output), 2)
        self.assertFalse(conn.in_transaction)
        self.assertEqual(self.store.pending_publish(), 1)
        self.assertIs(capture(self.store, 2), True)
        self.assertIs(capture(self.store, 2), False)
        self.assertEqual(self.store.pending_publish(), 2)
        self.assertFalse(conn.in_transaction)

    def test_unverified_duplicate_uses_all_columns_of_the_sample_primary_key(self):
        record = dict(origin_id=1, ts=100, seq=7, schema_version=4, frame_type=1,
                      hop_src=1, ttl=4, reads=[1])
        self.assertIs(self.store.accept(record, -50, 8), True)
        self.assertIs(self.store.accept(record, -50, 8), False)
        self.assertFalse(self.store.conn.in_transaction)
        self.assertIs(self.store.accept(dict(record, boot_id=1), -50, 8), True)
        self.assertEqual(self.store.pending_publish(), 2)

    def restore(self, count):
        root = Path(self.database).parent
        original, stage = root / 'original.db', root / 'stage'
        stage.mkdir()
        with closing(GatewayBuffer(str(original), max_entries=10000)) as source:
            with source.conn as conn:
                self.assertTrue(identity.observe(conn, 255, DEPLOYMENT, 1))
                self.assertTrue(identity.observe(conn, 3, DEVICE, 1))
            self.assertTrue(source.catalog_upsert(3, dict(device_uid=DEVICE, boot_id=1, catalog_tag=TAG,
                                                         reads=[dict(id='temp', unit='C')])))
            for seq in range(1, count+1):
                self.assertTrue(capture(source, seq))
            capture_gateway(stage, database=original, preferences=root/'prefs', deployment_id=DEPLOYMENT)
        with self.store.conn as conn:
            self.assertTrue(identity.observe(conn, 255, '444455556666', 1))
        merge_gateway_database(stage, database=Path(self.database), deployment_id=DEPLOYMENT)
        self.assertEqual(self.store.pending_publish(), count)

    def test_first_sample_after_live_gateway_replacement_preserves_restored_backlog(self):
        self.store.adjust_capacity(hours=24, free_bytes=2**31)
        self.restore(1500)
        with patch('buffer.shutil.disk_usage', return_value=SimpleNamespace(free=2**31)):
            self.assertTrue(capture(self.store, 1501))
        self.assertEqual(self.store.pending_publish(), 1501)
        self.assertEqual(self.store.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (17280, 0))
        self.store.close()
        with closing(GatewayBuffer(self.database)) as restarted:
            self.assertEqual(restarted.max_entries, 17280)
            with patch('buffer.shutil.disk_usage', side_effect=OSError):
                self.assertEqual(restarted.adjust_capacity(hours=24), 17280)
                self.assertTrue(capture(restarted, 1502))
            self.assertEqual(restarted.pending_publish(), 1502)

    def test_unavailable_disk_measurement_preserves_only_the_restored_excess(self):
        self.store.adjust_capacity(hours=24, free_bytes=2**31)
        self.restore(1000)
        with patch('buffer.shutil.disk_usage', side_effect=OSError):
            self.assertTrue(capture(self.store, 1001))
            self.assertEqual(self.store.pending_publish(), 1001)
            self.assertTrue(capture(self.store, 1002))
            self.assertEqual(self.store.pending_publish(), 1001)
        self.assertEqual(self.store.conn.execute('SELECT dropped FROM buffer_runtime').fetchone()[0], 1)

    def test_acknowledgement_before_first_capture_detects_a_live_restore(self):
        self.store.adjust_capacity(hours=24, free_bytes=2**31)
        self.restore(1500)
        with patch('buffer.shutil.disk_usage', return_value=SimpleNamespace(free=2**31)) as measure:
            self.assertEqual(self.store.mark_published([(3, 1700000005, 1, DEVICE, 1)]), 1)
            self.assertTrue(capture(self.store, 1501))
            self.assertEqual(self.store.pending_publish(), 1500)
            self.assertEqual(self.store.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(),
                             (17280, 0))
            measure.assert_called_once()

    def test_restart_recovers_restored_excess_before_the_first_disk_measurement(self):
        self.restore(1005)
        self.store.close()
        with closing(GatewayBuffer(self.database)) as restarted:
            self.assertEqual(restarted.max_entries, 1005)
            self.assertEqual(restarted.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (1005, 0))
            with patch('buffer.shutil.disk_usage', side_effect=OSError):
                self.assertEqual(restarted.adjust_capacity(hours=24), 1005)
            self.assertEqual(restarted.adjust_capacity(hours=24, free_bytes=2**31), 17280)
            self.assertTrue(capture(restarted, 1006))
            self.assertEqual(restarted.pending_publish(), 1006)

    def test_normal_growth_never_extends_an_exhausted_automatic_limit(self):
        self.restore(999)
        self.assertEqual(self.store.adjust_capacity(hours=1, free_bytes=2**31), 1000)
        for seq in range(1000, 1004):
            self.assertTrue(capture(self.store, seq))
        self.assertEqual(self.store.pending_publish(), 1000)
        self.assertEqual(self.store.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (1000, 3))

    def test_explicit_limit_still_applies_after_automatic_adjustment(self):
        self.restore(10)
        self.store.adjust_capacity(hours=24, free_bytes=2**31)
        self.store.close()
        with closing(GatewayBuffer(self.database, max_entries=10)) as fixed:
            self.assertTrue(capture(fixed, 11))
            self.assertEqual(fixed.pending_publish(), 10)
            self.assertEqual(fixed.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (10, 1))

    def test_ack_releases_writer_before_counting_samples(self):
        self.captures(1, 60, 1000)
        with closing(sqlite3.connect(self.database, timeout=0)) as other:
            def count(conn):
                with other:
                    other.execute('BEGIN IMMEDIATE')
                    self.assertEqual(other.execute('SELECT sum(published) FROM buffer').fetchone(), (1,))
                    self.assertEqual(buffer_totals(other), (1000, 999))
                return buffer_totals(conn)

            with patch('buffer.buffer_totals', side_effect=count) as measure:
                self.assertEqual(self.store.mark_published([(1, 100000, 0)]), 1)
            measure.assert_called()

    def test_totals_follow_external_commits_rollbacks_and_duplicates(self):
        self.captures(1, 60, 100)
        with closing(sqlite3.connect(self.database)) as other:
            other.execute("UPDATE buffer SET published=1 WHERE seq<50")
            other.execute("DELETE FROM buffer WHERE seq>=90")
            self.assertEqual(buffer_totals(other), (90, 40))
            self.assertEqual(buffer_totals(self.store.conn), (100, 100))
            other.rollback()
            other.execute("INSERT OR IGNORE INTO buffer SELECT * FROM buffer")
            other.execute("UPDATE buffer SET published=1 WHERE seq<50")
            other.execute("UPDATE buffer SET published=0 WHERE seq<10")
            other.execute("DELETE FROM buffer WHERE seq<20")
            other.commit()
        self.assertEqual(buffer_totals(self.store.conn), (80, 50))
        with closing(GatewayBuffer(self.database)) as restarted:
            self.assertEqual((restarted.count(), restarted.pending_publish()), (80, 50))

    def test_existing_database_is_counted_once_and_missing_trigger_recovers(self):
        self.captures(1, 60, 70)
        conn = self.store.conn
        with conn:
            for name in ('publish', 'delete', 'insert'):
                conn.execute(f'DROP TRIGGER buffer_count_{name}')
            conn.execute('DROP TABLE buffer_counts')
            conn.execute("UPDATE buffer SET published=1 WHERE seq<20")
        self.assertEqual(buffer_totals(conn), (70, 50))
        with closing(GatewayBuffer(self.database)) as fresh:
            self.assertEqual(buffer_totals(fresh.conn), (70, 50))
        with conn:
            conn.execute('DROP TRIGGER buffer_count_delete')
            conn.execute("DELETE FROM buffer WHERE seq<30")
        with closing(GatewayBuffer(self.database)) as repaired:
            self.assertEqual(buffer_totals(repaired.conn), (40, 40))
        with patch('buffer._count_samples', side_effect=AssertionError('unexpected full count')):
            with closing(GatewayBuffer(self.database)) as reopened:
                self.assertEqual(buffer_totals(reopened.conn), (40, 40))

    def test_regular_polls_skip_old_samples_and_completed_configurations(self):
        self.captures(1, 60, 3000)
        self.captures(8, 30, 2000)
        conn = self.store.conn
        with conn:
            for table in ('config_push', 'config_read'):
                conn.executemany(f"""INSERT INTO {table}(origin,config,state,created_ts)
                    VALUES(1,'{{}}','done',?)""", ((i,) for i in range(500)))
        # Si se recorre el histórico en cada sondeo, SQLite agota este presupuesto.
        conn.set_progress_handler(lambda: 1, 1200)
        try:
            self.assertEqual(self.store.telemetry_interval_s(), 30)
            self.assertEqual(self.store.pending_publish(), 5000)
            self.assertIsNone(self.store.config_read_next())
            self.assertIsNone(self.store.config_push_next())
        finally:
            conn.set_progress_handler(None, 0)

    def test_lower_fixed_limit_releases_restored_excess_as_acknowledgements_arrive(self):
        self.restore(1500)
        self.store.close()
        with closing(GatewayBuffer(self.database, max_entries=1000)) as fixed:
            self.assertEqual(fixed.pending_publish(), 1500)
            self.assertTrue(capture(fixed, 1501))
            self.assertEqual(fixed.pending_publish(), 1500)
            self.assertEqual(fixed.fetch_pending(1)[0]['seq'], 2)
            for first, last, expected in [(2, 102, 1400), (102, 505, 1000)]:
                keys = [(3, 1700000000 + 5*seq, seq, DEVICE, 1) for seq in range(first, last)]
                self.assertEqual(fixed.mark_published(keys), last - first)
                self.assertEqual(fixed.count(), expected)
            self.assertEqual(fixed.pending_publish(), 997)
            self.assertTrue(capture(fixed, 1502))
            self.assertEqual(fixed.count(), 1000)
            self.assertEqual(fixed.pending_publish(), 998)
            self.assertEqual(fixed.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (1000, 1))

    def test_faster_capture_near_capacity_uses_measured_space_before_next_timer(self):
        self.restore(1000)
        self.store.conn.execute('UPDATE buffer SET ts=1700005000-(1000-seq)*120')
        self.store.conn.commit()
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=2**31), 1000)
        with patch('buffer.shutil.disk_usage', side_effect=AssertionError('unexpected disk query')):
            for seq in range(1001, 1013):
                self.assertTrue(capture(self.store, seq))
        self.assertEqual(self.store.pending_publish(), 1012)
        self.assertEqual(self.store.max_entries, 17280)
        self.assertEqual(self.store.conn.execute('SELECT dropped FROM buffer_runtime').fetchone(), (0,))

    def test_faster_capture_never_expands_beyond_disk_budget(self):
        self.restore(1000)
        self.store.conn.execute('UPDATE buffer SET ts=1700005000-(1000-seq)*120')
        self.store.conn.commit()
        self.assertEqual(self.store.adjust_capacity(hours=24, free_bytes=9020*2048), 1000)
        with patch('buffer.shutil.disk_usage', side_effect=AssertionError('unexpected disk query')):
            for seq in range(1001, 1005):
                self.assertTrue(capture(self.store, seq))
        self.assertEqual(self.store.pending_publish(), 1002)
        self.assertEqual(self.store.conn.execute('SELECT capacity,dropped FROM buffer_runtime').fetchone(), (1002, 2))
