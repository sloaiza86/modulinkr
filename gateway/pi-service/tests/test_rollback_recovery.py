"""Fallos de limpieza de SQLite con el servicio y dos conexiones independientes."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import firmware_network
import identity
import test_firmware_campaign_timer as campaigns
import test_sqlite_contention as contention
import test_storage_recovery as storage
from sqlite_contention import transaction


class RollbackRecoveryTests(unittest.TestCase):
    def fixture(self, case):
        result = case()
        self.addCleanup(result.doCleanups)
        result.setUp()
        return result

    def fail_rollback(self, conn, code=sqlite3.SQLITE_IOERR, *, persistent=False):
        rollback = conn.rollback
        attempts = []

        def fail():
            attempts.append(conn.in_transaction)
            if persistent or len(attempts) == 1:
                error = sqlite3.OperationalError('rollback_interrupted')
                error.sqlite_errorcode = code
                raise error
            return rollback()

        self.enterContext(patch.object(conn, 'rollback', fail))
        return attempts

    def deny(self, conn, action, operation, *, persistent=False):
        attempts = []

        def authorize(kind, verb, *args):
            if (kind, verb) == (action, operation):
                attempts.append(verb)
                if persistent or len(attempts) == 1:
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorize)
        return attempts

    def test_usb_send_survives_busy_and_failed_rollback(self):
        for code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_IOERR):
            with self.subTest(code=code):
                fixture = self.fixture(contention.StorageTests)
                attempts = self.fail_rollback(fixture.conn, code)
                fixture.test_lock_after_usb_send_does_not_repeat_the_write_on_resume()
                self.assertEqual(attempts, [True, True])
                self.assertFalse(fixture.conn.in_transaction)
                fixture.f.buf.status_heartbeat(True, True, True)
                self.assertEqual(fixture.writer.execute('SELECT lora_link FROM gateway_status').fetchone(), (1,))
                self.assertEqual(fixture.writer.execute('SELECT COUNT(*) FROM gateway_airtime').fetchone(), (0,))
                self.assertEqual(len(fixture.f.sent), 1)

    def test_turn_rejects_partial_result_if_cleanup_fails_once(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        attempts = self.fail_rollback(fixture.conn, sqlite3.SQLITE_BUSY)

        def operation():
            fixture.conn.execute("UPDATE node_probe SET state='done'")
            fixture.conn.execute('SELECT * FROM missing_table')

        with self.assertRaisesRegex(sqlite3.OperationalError, 'missing_table'):
            fixture.turns.run('probe', operation)
        self.assertEqual(attempts, [True, True])
        fixture.next_frame()
        self.assertEqual(fixture.states(), ['pending'])

    def test_failed_identity_observation_then_frame(self):
        for failure in (ValueError, sqlite3.OperationalError):
            with self.subTest(failure=failure):
                fixture = self.fixture(storage.StorageRecoveryTests)
                fixture.probe(5)
                attempts = self.fail_rollback(fixture.conn)

                def reject(conn, *args):
                    conn.execute("UPDATE node_probe SET state='done'")
                    raise failure('observation_failed')

                with patch.object(identity, 'observe', reject):
                    error = ValueError if failure is ValueError else identity.RadioSessionUnavailable
                    with self.assertRaises(error):
                        fixture.service.identity._observe_session()
                self.assertEqual(attempts, [True, True])
                fixture.next_frame()
                self.assertEqual(fixture.states(), ['pending'])

    def test_failed_frame_then_next_frame(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        attempts = self.fail_rollback(fixture.conn)
        fixture.other.execute("""CREATE TRIGGER stop_identity BEFORE INSERT ON identity_sightings
            BEGIN SELECT RAISE(ABORT,'frame_denied'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'frame_denied'):
            fixture.next_frame()
        self.assertEqual(attempts, [True, True])
        self.assertFalse(fixture.conn.in_transaction)
        self.assertIsNone(fixture.other.execute('SELECT uid FROM identity_bindings WHERE origin=7').fetchone())
        fixture.other.execute('DROP TRIGGER stop_identity')
        fixture.next_frame()

    def test_campaign_resumes_after_two_failures(self):
        fixture = self.fixture(campaigns.FirmwareCampaignTimerTests)
        attempts = self.fail_rollback(fixture.conn)
        fixture.writer.execute('BEGIN IMMEDIATE')

        def update(service, images):
            service.buf.conn.execute("UPDATE firmware_campaigns SET state='cancelled'")

        with patch.object(firmware_network, 'tick', update):
            fixture.tick_at(fixture.failure_at)
        self.assertTrue(fixture.writer.in_transaction)
        self.assertEqual(attempts, [True, True])
        fixture.writer.rollback()
        fixture.tick_at(fixture.failure_at + 1)
        self.assertFalse(fixture.conn.in_transaction)
        self.assertEqual(fixture.conn.execute('PRAGMA busy_timeout').fetchone(), (fixture.initial_timeout_ms,))
        self.assertEqual(fixture.writer.execute('SELECT campaign_id FROM firmware_campaign_incidents WHERE resolved_at IS NOT NULL').fetchall(),
                         [(fixture.scheduled_id,)])

    def test_native_rollback_denied_once_on_context_exit(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        attempts = self.deny(fixture.conn, sqlite3.SQLITE_TRANSACTION, 'ROLLBACK')
        with self.assertRaisesRegex(ValueError, 'cancelled'), fixture.conn:
            fixture.conn.execute("UPDATE node_probe SET state='done'")
            raise ValueError('cancelled')
        self.assertEqual(len(attempts), 2)
        fixture.next_frame()
        self.assertEqual(fixture.states(), ['pending'])

    def test_failed_commit_and_failed_cleanup_do_not_retry_commit(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.other.close()
        self.assertEqual(fixture.conn.execute('PRAGMA journal_mode=DELETE').fetchone(), ('delete',))
        fixture.other = self.enterContext(closing(sqlite3.connect(fixture.path, timeout=0)))
        fixture.probe(5)
        fixture.other.execute('BEGIN')
        self.assertEqual(fixture.states(), ['pending'])
        attempts = self.deny(fixture.conn, sqlite3.SQLITE_TRANSACTION, 'ROLLBACK')
        trace = []
        fixture.conn.set_trace_callback(trace.append)
        with self.assertRaises(sqlite3.OperationalError) as failed, fixture.conn:
            fixture.conn.execute("UPDATE node_probe SET state='done'")
        self.assertEqual(failed.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertEqual(trace.count('COMMIT'), 1)
        self.assertEqual(len(attempts), 2)
        fixture.other.rollback()
        fixture.next_frame()
        self.assertEqual(fixture.states(), ['pending'])

    def test_savepoint_cleanup_retains_the_callers_changes(self):
        for verb in ('ROLLBACK', 'RELEASE'):
            with self.subTest(verb=verb):
                fixture = self.fixture(storage.StorageRecoveryTests)
                fixture.probe(5)
                conn = fixture.conn
                with conn:
                    conn.execute("UPDATE node_probe SET detail='outer'")
                    attempts = self.deny(conn, sqlite3.SQLITE_SAVEPOINT, verb)
                    with self.assertRaisesRegex(ValueError, 'cancelled'), transaction(conn):
                        conn.execute("UPDATE node_probe SET state='done'")
                        raise ValueError('cancelled')
                    self.assertTrue(conn.in_transaction)
                    self.assertEqual(len(attempts), 2)
                    self.assertEqual(conn.execute('SELECT detail,state FROM node_probe').fetchone(), ('outer', 'pending'))
                    fixture.service.buf.status_heartbeat(True, True, True)
                    self.assertTrue(conn.in_transaction)
                self.assertEqual(fixture.other.execute('SELECT detail,state FROM node_probe').fetchone(), ('outer', 'pending'))
                fixture.next_frame()

    def test_release_failure_does_not_publish_nested_write(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        with fixture.conn:
            fixture.conn.execute("UPDATE node_probe SET detail='outer'")
            self.deny(fixture.conn, sqlite3.SQLITE_SAVEPOINT, 'RELEASE')
            with self.assertRaises(sqlite3.DatabaseError), transaction(fixture.conn):
                fixture.conn.execute("UPDATE node_probe SET state='done'")
            self.assertTrue(fixture.conn.in_transaction)
        self.assertEqual(fixture.other.execute('SELECT detail,state FROM node_probe').fetchone(), ('outer', 'pending'))
        fixture.next_frame()

    def test_persistent_failure_blocks_partial_results(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        self.fail_rollback(fixture.conn, sqlite3.SQLITE_BUSY, persistent=True)

        def operation():
            fixture.conn.execute("UPDATE node_probe SET state='done'")
            raise ValueError('cancelled')

        with self.assertRaisesRegex(RuntimeError, 'sqlite_transaction_cleanup_failed'):
            fixture.turns.run('probe', operation)
        with self.assertRaises(sqlite3.ProgrammingError):
            fixture.conn.execute('SELECT state FROM node_probe')
        self.assertEqual(fixture.states(), ['pending'])
        self.assertFalse(fixture.turns.waits)

    def test_persistent_release_failure_preserves_earlier_writes(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        with fixture.conn:
            fixture.conn.execute("UPDATE node_probe SET detail='outer'")
            self.deny(fixture.conn, sqlite3.SQLITE_SAVEPOINT, 'RELEASE', persistent=True)
            with self.assertRaisesRegex(RuntimeError, 'sqlite_savepoint_release_failed'):
                with transaction(fixture.conn):
                    fixture.conn.execute("UPDATE node_probe SET state='done'")
            self.assertTrue(fixture.conn.in_transaction)
            self.assertEqual(fixture.conn.execute('SELECT detail,state FROM node_probe').fetchone(), ('outer', 'pending'))
        self.assertEqual(fixture.other.execute('SELECT detail,state FROM node_probe').fetchone(), ('outer', 'pending'))
        fixture.next_frame()

    def test_persistent_savepoint_rollback_cannot_leak_a_partial_change(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        fixture.conn.execute("UPDATE node_probe SET detail='unconfirmed'")
        self.deny(fixture.conn, sqlite3.SQLITE_SAVEPOINT, 'ROLLBACK', persistent=True)
        with self.assertRaisesRegex(RuntimeError, 'sqlite_transaction_cleanup_failed'):
            with transaction(fixture.conn):
                fixture.conn.execute("UPDATE node_probe SET state='done'")
                raise ValueError('cancelled')
        with self.assertRaises(sqlite3.ProgrammingError):
            fixture.conn.commit()
        self.assertEqual(fixture.states(), ['pending'])

    def test_lost_commit_result_does_not_schedule_a_second_write(self):
        fixture = self.fixture(storage.StorageRecoveryTests)
        fixture.probe(5)
        commit = fixture.conn.commit

        def lose_result():
            commit()
            error = sqlite3.OperationalError('lost_result')
            error.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise error

        with patch.object(fixture.conn, 'commit', side_effect=lose_result) as finish:
            with self.assertRaisesRegex(sqlite3.DatabaseError, 'sqlite_commit_outcome_unknown'):
                fixture.turns.run('status', fixture.service.buf.status_heartbeat, True, True, True)
            finish.assert_called_once()
        self.assertFalse(fixture.turns.waits)
        self.assertEqual(fixture.other.execute('SELECT lora_link FROM gateway_status').fetchone(), (1,))
        fixture.next_frame()
