"""Recuperación del visor ante fallos reales de SQLite."""
from contextlib import closing
from pathlib import Path
from threading import Event
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]

import assistant_api
from assistant_identity import principal
from gateway_observations import GatewayObservations, initialize
import integration_commands as commands
import lirki_reports as reports
from lirki_store import Conversations
import maintenanceapi
import netapi
import netstatus


class DiagnosticSearchTests(unittest.TestCase):
    def setUp(self):
        import diagnosticsapi
        from gateway_diagnostics import DiagnosticStore
        self.api = diagnosticsapi
        self.enterContext(patch.object(self.api, '_projection', {}))
        self.enterContext(patch.object(self.api, '_deferred', {}))
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'diagnostic.sqlite'
        self.enterContext(patch.object(diagnosticsapi, 'DB_PATH', path))
        self.store = DiagnosticStore(path)
        self.now = time.time()
        with closing(self.store.connect()) as conn, conn:
            conn.executemany('''INSERT INTO diagnostic_lines(cursor,occurred,source,boot,priority,message)
                                VALUES(?,?,'web','boot',6,?)''',
                             ((str(i), self.now, f'item {i}' if i % 4 == 0 else f'normal {i}') for i in range(2400)))

    def search(self, text, admin=False):
        from types import SimpleNamespace
        request = SimpleNamespace(state=SimpleNamespace(identity_can_manage=admin))
        return self.api.lines(request, text)

    def test_plans_for_recent_hits_unindexed_history_and_candidate_ranges(self):
        connect = sqlite3.connect
        queries = []

        def trace(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_trace_callback(queries.append)
            return conn

        def plans(term):
            queries.clear()
            with patch.object(sqlite3, 'connect', trace):
                self.assertIn('lines', self.search(term))
            with closing(self.store.connect()) as db:
                return [row[3] for query in queries if 'diagnostic_lines' in query
                        for row in db.execute('EXPLAIN QUERY PLAN ' + query)]

        self.assertTrue(any('SCAN diagnostic_lines' in step for step in plans('absent')))
        self.store.index_pending()
        self.api.refresh_projection()
        fast = plans('WEB')
        self.assertTrue(any('diagnostic_time' in step for step in fast))
        self.assertFalse(any('SCAN diagnostic_lines' in step for step in fast))
        filtered = plans('absent')
        self.assertTrue(any('SEARCH diagnostic_lines USING INTEGER PRIMARY KEY' in step for step in filtered))
        self.assertFalse(any('SCAN diagnostic_lines' in step for step in filtered))
        # Las coincidencias no requieren una segunda consulta por identificador.
        self.assertEqual(plans('item'), filtered)

    def test_search_combines_equal_timestamps_and_preserves_visibility(self):
        hidden = ['event=diagnostic.trace ', 'event=diagnostic.changed ', 'event=diagnostic.change_failed ',
                  'event=quarantine.deletion_confirmed ']
        operations = ['event=lirki.action restart', 'event=lirki.equipment edit']
        messages = [prefix + 'private' for prefix in hidden] + [op + ' actor=private' for op in operations]
        with closing(self.store.connect()) as conn, conn:
            conn.executemany("UPDATE diagnostic_lines SET occurred=?,source='wifi',message=? WHERE id=?",
                             ((self.now - 1, msg, i) for i, msg in enumerate(messages, 1)))
            conn.execute("INSERT INTO diagnostic_lines VALUES(NULL,'late',?,'web','boot',3,'item late')",
                         (self.now - 8 * 86400,))
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual([r['message'] for r in self.search('ITEM')['lines']],
                         [f'item {i}' for i in range(2396, 396, -4)])
        self.assertEqual(self.search('late')['lines'], [])
        self.assertEqual(self.search('private')['lines'], [])
        self.assertEqual([r['message'] for r in self.search('private', True)['lines']], messages[::-1])
        self.assertEqual([r['message'] for r in self.search('WIFI')['lines']], operations[::-1])
        self.assertEqual([r['message'] for r in self.search('editwifi')['lines']], [operations[1]])

    def test_limit_applies_across_recent_and_indexed_results(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='rare ' || id WHERE id<=700 OR id=2400")
            conn.execute("UPDATE diagnostic_lines SET occurred=? WHERE id=700", (self.now - 1,))
        self.store.index_pending()
        self.api.refresh_projection()
        expected = ['rare 2400'] + [f'rare {i}' for i in range(699, 200, -1)]
        self.assertEqual([r['message'] for r in self.search('RARE')['lines']], expected)

    def test_new_and_invalidated_ranges_remain_searchable(self):
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(self.search('needle')['lines'], [])
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='needle revised' WHERE id=2")
            conn.execute("INSERT INTO diagnostic_lines VALUES(NULL,'new',?,'web','boot',4,'needle delayed')",
                         (self.now - 60,))
        expected = ['needle revised', 'needle delayed']
        self.assertEqual([r['message'] for r in self.search('needle')['lines']], expected)
        self.store.index_pending()
        self.assertEqual([r['message'] for r in self.search('needle')['lines']], expected)
        self.api.refresh_projection()
        self.assertEqual([r['message'] for r in self.search('needle')['lines']], expected)

    def test_query_reopens_read_only_after_collector_recovers_the_journal(self):
        import subprocess
        # Un proceso de prueba termina con páginas sin confirmar en el disco.
        script = """import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=5')
db.execute("UPDATE diagnostic_lines SET message='unfinished'")
os._exit(0)"""
        subprocess.run([sys.executable, '-IB', '-c', script, str(self.api.DB_PATH)], check=True, timeout=10)
        journal = Path(str(self.api.DB_PATH) + '-journal')
        self.assertTrue(journal.exists())
        with closing(sqlite3.connect(self.api.DB_PATH.as_uri() + '?mode=ro', uri=True)) as reader:
            with self.assertRaises(sqlite3.OperationalError) as error:
                reader.execute('SELECT count(*) FROM diagnostic_lines')
        self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_READONLY_ROLLBACK)

        def recover(delay):
            self.assertTrue(journal.exists())
            with closing(self.store.connect()) as writer, writer:
                writer.execute('BEGIN EXCLUSIVE')
                self.assertEqual(writer.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 2400)

        with patch.object(self.api.time, 'sleep', side_effect=recover) as wait:
            rows = self.search('item 2396')['lines']
        wait.assert_called_once_with(0.05)
        self.assertEqual([row['message'] for row in rows], ['item 2396'])
        self.assertFalse(journal.exists())
        self.assertEqual(self.search('unfinished')['lines'], [])

    def test_rollback_wait_is_bounded_and_other_read_errors_fail_immediately(self):
        for code, count in [(sqlite3.SQLITE_READONLY_ROLLBACK, 4), (sqlite3.SQLITE_READONLY, 1),
                            (sqlite3.SQLITE_IOERR, 1), (sqlite3.SQLITE_CORRUPT, 1)]:
            error = sqlite3.OperationalError()
            error.sqlite_errorcode = code
            with self.subTest(code=code), patch.object(sqlite3, 'connect', side_effect=error) as connect, \
                    patch.object(self.api.time, 'sleep') as wait:
                response = self.search('item')
                self.assertEqual((response.status_code, response.body), (503, b'{"error":"diagnostics_read_failed"}'))
                self.assertEqual(connect.call_count, count)
                self.assertEqual(wait.call_count, count - 1)

    def test_projection_waits_briefly_for_rollback_before_the_normal_interval(self):
        stop = Event()
        error = sqlite3.OperationalError()
        error.sqlite_errorcode = sqlite3.SQLITE_READONLY_ROLLBACK
        waits = []

        def advance(delay):
            waits.append(delay)
            if delay >= 30 or len(waits) > 4:
                stop.set()

        with patch.object(self.api, 'refresh_projection', side_effect=error), patch.object(stop, 'wait', advance), \
                self.assertLogs(self.api.LOG, 'INFO'):
            self.api._update(stop)
        self.assertEqual(waits, [0.05, 0.15, 0.4, 30])

    def test_interrupted_search_discards_recent_hits_and_releases_reader(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='needle' WHERE id IN (2,2400)")
        self.store.index_pending()
        self.api.refresh_projection()
        connect = sqlite3.connect

        def interrupt(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_trace_callback(lambda sql: conn.interrupt() if 'json_each' in sql else None)
            return conn

        with patch.object(sqlite3, 'connect', interrupt):
            result = self.search('needle')
        self.assertNotIsInstance(result, dict)
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.body, b'{"error":"diagnostics_read_failed"}')
        with closing(connect(self.api.DB_PATH, timeout=0)) as conn, conn:
            conn.execute('BEGIN EXCLUSIVE')
            conn.execute("INSERT INTO diagnostic_lines VALUES(NULL,'new',?,'web','boot',4,'needle new')",
                         (self.now + 1,))
        self.assertEqual([r['message'] for r in self.search('needle')['lines']], ['needle new', 'needle', 'needle'])


    def test_sparse_ids_and_overlapping_dates_use_only_the_newest_keys(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='hit ' || id, occurred=? + (id%11) WHERE id<=1376",
                         (self.now - 30,))
            conn.executemany("INSERT INTO diagnostic_lines VALUES(?,?,?,'web','boot',6,?)",
                             ((i, str(i), self.now - 19, f'hit {i}') for i in (-4, 8000000, 9000000)))
        expected = self.search('HiT')
        self.assertEqual(len(expected['lines']), 500)
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {0, 1, 2, 8000000 // 1024})
        with patch.object(self.api, '_search', wraps=self.api._search) as sql:
            self.assertEqual(self.search('HiT'), expected)
            self.assertEqual(sql.call_count, 2)
            self.assertEqual(sql.call_args.kwargs['ranges'],
                             [(-(1 << 63), -1), (3072, 7999487), (8000512, (1 << 63) - 1)])
        self.assertNotIn('id', expected['lines'][0])

    def test_latest_date_stops_before_an_older_block_with_higher_ids(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='hit ' || id,occurred=? WHERE id<=1376",
                         (self.now - 20,))
            conn.execute("UPDATE diagnostic_lines SET occurred=? WHERE id<=1023", (self.now - 10,))
            conn.execute("UPDATE diagnostic_lines SET occurred=? WHERE id BETWEEN 1377 AND 2047", (self.now - 30,))
            conn.executemany("INSERT INTO diagnostic_lines VALUES(?,?,?,'web','boot',6,'new')",
                             ((i, str(i), self.now) for i in range(2401, 3072)))
        self.store.index_pending()
        self.api.refresh_projection()
        with patch.object(self.api.zlib, 'decompress', wraps=self.api.zlib.decompress) as decompress:
            hits = self.search('hit')['lines']
        self.assertEqual([r['message'] for r in hits], [f'hit {i}' for i in range(1023, 523, -1)])
        self.assertEqual(decompress.call_count, 1)

    def test_changed_during_paging_is_discarded_without_blocking_writer(self):
        self.store.index_pending()
        connect = sqlite3.connect
        wrote = False

        def reader(*args, **kwargs):
            def trace(query):
                nonlocal wrote
                if not wrote and 'id>=65 ' in query and 'LIMIT 64' in query:
                    with closing(connect(self.api.DB_PATH, timeout=0)) as writer, writer:
                        writer.execute("UPDATE diagnostic_lines SET message='replacement' WHERE id=1")
                    self.store.index_pending()
                    wrote = True

            conn = connect(*args, **kwargs)
            conn.set_trace_callback(trace)
            return conn

        with patch.object(sqlite3, 'connect', reader):
            self.api.refresh_projection()
        self.assertTrue(wrote)
        self.assertEqual(set(self.api._projection), {1})
        self.assertEqual(self.search('replacement')['lines'][0]['message'], 'replacement')
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {0, 1})

    def _restore_during_build(self, *, empty=False, busy=False):
        writer = self.enterContext(closing(sqlite3.connect(self.api.DB_PATH, timeout=0)))
        backup = self.enterContext(closing(sqlite3.connect(':memory:')))
        with writer:
            if empty:
                writer.execute('DELETE FROM diagnostic_lines WHERE id BETWEEN 1088 AND 2047 AND id<>1100')
            original = 'marker original' if empty else 'event=diagnostic.trace marker original'
            writer.execute('UPDATE diagnostic_lines SET message=?,occurred=? WHERE id=1100', (original, self.now - 20))
        self.store.index_pending()

        def check_backup(status, remaining, total):
            if (status & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                self.fail(f'Unexpected SQLite backup contention ({status})')

        writer.backup(backup, progress=check_backup)
        expected = self.search('marker')
        version = backup.execute('SELECT version FROM diagnostic_blocks WHERE block=1').fetchone()[0]
        build = self.api._build
        stop = Event()
        changed = False

        def change(query):
            nonlocal changed
            # La primera página termina en 1087. En la siguiente solo queda
            # la fila 1100 cuando se ensaya el final de bloque vacío.
            if 'id>=1088 ' in query and 'LIMIT 64' in query and not changed:
                with writer:
                    if empty:
                        writer.execute('DELETE FROM diagnostic_lines WHERE id=1100')
                    else:
                        writer.execute("UPDATE diagnostic_lines SET message='marker changed' WHERE id=1100")
                changed = True

        def replace(conn, block, stamp, *args):
            if block != 1 or changed:
                return build(conn, block, stamp, *args)
            self.assertEqual(stamp, version)
            conn.set_trace_callback(change)
            try:
                return build(conn, block, stamp, *args)
            finally:
                conn.set_trace_callback(None)
                if not conn.in_transaction:
                    if busy:
                        writer.execute('BEGIN EXCLUSIVE')
                    else:
                        backup.backup(writer, progress=check_backup)

        def release(delay):
            if delay == 30:
                stop.set()
            else:
                self.assertEqual(delay, 0.05)
                self.assertTrue(writer.in_transaction)
                writer.rollback()
                backup.backup(writer, progress=check_backup)
            return stop.is_set()

        with patch.object(self.api, '_build', replace):
            if busy:
                with patch.object(stop, 'wait', release), self.assertLogs(self.api.LOG, 'INFO') as logs:
                    self.api._update(stop)
                self.assertIn('projection_busy type=OperationalError code=5', ' '.join(logs.output))
                self.assertIn('projection_recovered', ' '.join(logs.output))
            else:
                self.api.refresh_projection()
        self.assertTrue(changed)
        self.assertEqual(writer.execute('SELECT version FROM diagnostic_blocks WHERE block=1').fetchone()[0], version)
        with patch.object(self.api, '_projection', {}):
            self.assertEqual(self.search('marker'), expected)
        self.assertEqual(self.search('marker'), expected)
        self.assertEqual([r['message'] for r in self.search('marker', True)['lines']], [original])
        self.assertNotIn(version, self.api._deferred)
        self.api.refresh_projection()
        self.assertEqual(self.api._projection[1].version, version)
        self.assertEqual(self.search('marker'), expected)

    def test_restore_cannot_publish_a_changed_page_under_the_original_version(self):
        self._restore_during_build()

    def test_restore_after_busy_cannot_reuse_a_changed_page(self):
        self._restore_during_build(busy=True)

    def test_restore_cannot_truncate_a_block_on_an_empty_last_page(self):
        self._restore_during_build(empty=True)

    def test_unsupported_block_remains_available_to_sql(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message=? WHERE id=2", ('w' * 40000,))
            conn.execute("UPDATE diagnostic_lines SET message='marker' WHERE id=1")
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {1})
        self.assertEqual(len(self.search('marker')['lines']), 1)

    def test_expired_data_and_clock_rollback(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='due',occurred=? WHERE id=3", (self.now - 604790,))
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(len(self.search('due')['lines']), 1)
        with patch.object(self.api.time, 'time', return_value=self.now + 15):
            self.assertEqual(self.search('due')['lines'], [])
            self.api.refresh_projection()
            self.assertGreater(self.api._projection[0].oldest, self.now - 604790)
        self.assertEqual(len(self.search('due')['lines']), 1)
        with patch.object(self.api.time, 'time', return_value=self.now + 604801):
            self.api.refresh_projection()
            self.assertEqual(self.api._projection, {})

    def test_memory_limits_leave_uncovered_rows_searchable(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message=? WHERE id<1024", ('z' * 700,))
            conn.execute("UPDATE diagnostic_lines SET message='marker' WHERE id IN (1,1024)")
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {1})
        self.assertEqual(len(self.search('marker')['lines']), 2)
        with patch.object(self.api, '_build', wraps=self.api._build) as build:
            self.api.refresh_projection()
            build.assert_not_called()
        with patch.object(self.api, '_projection', {}), patch.object(self.api, '_MAX_CACHE', 100):
            self.api.refresh_projection()
            self.assertEqual(self.api._projection, {})
            self.assertEqual(len(self.search('marker')['lines']), 2)
            with patch.object(self.api, '_build', wraps=self.api._build) as build:
                self.api.refresh_projection()
                build.assert_not_called()
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='short' WHERE id<1024")
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {0, 1})

    def test_distinct_boot_ids_count_towards_uncompressed_limit(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message=?,boot=printf('%0256d',id) WHERE id<1024",
                         ('payload' * 40,))
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {1})
        expected = self.search('payload')
        self.assertEqual(len(expected['lines']), 500)
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET boot='shared' WHERE id<1024")
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {0, 1})
        self.assertLessEqual(len(self.api.zlib.decompress(self.api._projection[0].data)), self.api._MAX_RAW)
        self.assertEqual(self.search('payload')['lines'], [dict(r, boot='shared') for r in expected['lines']])

    def _close_many_blocks(self):
        with closing(self.store.connect()) as conn, conn:
            conn.executemany("""INSERT INTO diagnostic_lines(id,cursor,occurred,source,boot,priority,message)
                                VALUES(?,?,?,'web','boot',6,?)""",
                             ((i * 1024, str(i * 1024), self.now - i, f'marker {i}') for i in range(3, 17)))
        self.store.index_pending()

    def test_parallel_refresh_rechecks_versions_before_using_completed_blocks(self):
        self._close_many_blocks()
        build = self.api._build
        finished = Event()

        def change(conn, block, *args):
            if block == 15:
                self.assertTrue(finished.wait(2))
                self.assertEqual(self.api._projection, {})
                with closing(self.store.connect()) as writer, writer:
                    writer.execute("UPDATE diagnostic_lines SET message='changed' WHERE id=?", (14 * 1024,))
            result = build(conn, block, *args)
            if block == 14:
                finished.set()
            return result

        with patch.object(self.api, '_build', change):
            self.api.refresh_projection()
        self.assertEqual(list(self.api._projection), [15, *range(13, -1, -1)])
        self.assertEqual(self.search('marker 14')['lines'], [])
        self.assertEqual([r['message'] for r in self.search('changed')['lines']], ['changed'])

    def test_parallel_refresh_preserves_cache_priority_and_sql_coverage(self):
        self._close_many_blocks()
        expected = self.search('marker')
        self.api.refresh_projection()
        limit = len(self.api._projection[15].data)
        with patch.object(self.api, '_projection', {}), patch.object(self.api, '_MAX_CACHE', limit):
            self.api.refresh_projection()
            self.assertEqual(list(self.api._projection), [15])
            self.assertEqual(self.search('marker'), expected)

    def test_parallel_refresh_recovers_from_busy_in_another_reader(self):
        self._close_many_blocks()
        build = self.api._build
        stop = Event()
        waits = []

        def locked(conn, block, *args):
            if block == 14 and not waits:
                error = sqlite3.OperationalError('database is locked')
                error.sqlite_errorcode = sqlite3.SQLITE_BUSY
                raise error
            return build(conn, block, *args)

        def release(delay):
            waits.append(delay)
            if len(waits) == 1:
                self.assertEqual(list(self.api._projection), [15])
                with closing(sqlite3.connect(self.api.DB_PATH, timeout=0)) as writer, writer:
                    writer.execute('BEGIN EXCLUSIVE')
            else:
                stop.set()

        with patch.object(self.api, '_build', locked), patch.object(stop, 'wait', release):
            self.api._update(stop)
        self.assertEqual(waits, [0.05, 30])
        self.assertEqual(list(self.api._projection), list(range(15, -1, -1)))

    def test_small_refresh_does_not_start_other_readers(self):
        self.store.index_pending()
        with patch.object(self.api, 'ThreadPoolExecutor') as pool:
            self.api.refresh_projection()
            pool.assert_not_called()
        self.assertEqual(list(self.api._projection), [1, 0])

    def test_busy_before_versions_closes_reader_and_keeps_valid_blocks(self):
        self.store.index_pending()
        self.api.refresh_projection()
        previous = self.api._projection.copy()
        readers = []
        connect = sqlite3.connect

        def track(*args, **kwargs):
            reader = connect(*args, **kwargs)
            readers.append(reader)
            return reader

        def release(delay):
            if delay == 30:
                stop.set()
                return
            self.assertTrue(0 < delay < 1)
            with self.assertRaises(sqlite3.ProgrammingError):
                readers[-1].execute('SELECT 1')
            self.assertIs(self.api._projection[1], previous[1])
            writer.execute("UPDATE diagnostic_lines SET message='new marker' WHERE id=1")
            writer.commit()
            self.store.index_pending()
            self.assertEqual(self.search('new marker')['lines'][0]['message'], 'new marker')
            return False

        stop = Event()
        with closing(connect(self.api.DB_PATH, timeout=0)) as writer:
            writer.execute('BEGIN EXCLUSIVE')
            with patch.object(sqlite3, 'connect', track), patch.object(stop, 'wait', release), \
                    self.assertLogs(self.api.LOG, 'INFO') as logs:
                self.api._update(stop)
        self.assertIs(self.api._projection[1], previous[1])
        self.assertNotEqual(self.api._projection[0].version, previous[0].version)
        events = ' '.join(logs.output)
        self.assertIn('type=OperationalError code=5', events)
        self.assertEqual(events.count('projection_recovered'), 1)
        self.assertNotIn('new marker', events)

    def test_busy_during_build_resumes_at_interrupted_block(self):
        self.store.index_pending()
        build = self.api._build
        attempts = []
        stop = Event()

        def lock_next(conn, block, *args):
            attempts.append(block)
            if attempts == [1, 0]:
                writer.execute('BEGIN EXCLUSIVE')
            return build(conn, block, *args)

        def release(delay):
            if delay == 30:
                stop.set()
                return
            self.assertEqual(set(self.api._projection), {1})
            writer.rollback()
            return False

        with closing(sqlite3.connect(self.api.DB_PATH, timeout=0)) as writer, \
                patch.object(self.api, '_build', lock_next), patch.object(stop, 'wait', release), \
                self.assertLogs(self.api.LOG, 'INFO') as logs:
            self.api._update(stop)
        self.assertEqual(attempts, [1, 0, 0])
        self.assertEqual(set(self.api._projection), {0, 1})
        self.assertIn('code=5', ' '.join(logs.output))

    def test_busy_retry_stops_without_another_read(self):
        self.store.index_pending()
        stop = Event()

        def cancel(delay):
            stop.set()
            return True

        with closing(sqlite3.connect(self.api.DB_PATH)) as writer, patch.object(stop, 'wait', cancel), \
                patch.object(self.api, '_versions', wraps=self.api._versions) as versions, \
                self.assertLogs(self.api.LOG, 'INFO') as logs:
            writer.execute('BEGIN EXCLUSIVE')
            self.api._update(stop)
        self.assertTrue(stop.is_set())
        self.assertEqual(versions.call_count, 1)
        self.assertNotIn('projection_recovered', ' '.join(logs.output))

    def test_persistent_busy_keeps_projection_until_next_short_cycle(self):
        self.store.index_pending()
        self.api.refresh_projection()
        previous = self.api._projection.copy()
        stop = Event()
        waits = []

        def advance(delay):
            waits.append(delay)
            self.assertIs(self.api._projection[0], previous[0])
            self.assertIs(self.api._projection[1], previous[1])
            if delay >= 1:
                writer.rollback()
            if delay >= 30 or len(waits) > 5:
                stop.set()
            return stop.is_set()

        with closing(sqlite3.connect(self.api.DB_PATH, timeout=0)) as writer, \
                patch.object(stop, 'wait', advance), self.assertLogs(self.api.LOG, 'INFO') as logs:
            writer.execute('BEGIN EXCLUSIVE')
            self.api._update(stop)
        self.assertEqual(waits, [0.05, 0.15, 0.4, 1, 30])
        events = ' '.join(logs.output)
        self.assertIn('projection_delayed type=OperationalError code=5', events)
        self.assertEqual(events.count('projection_recovered'), 1)
        self.assertNotIn('projection_failed', events)

    def test_permanent_error_waits_for_normal_cycle_and_recovers_privately(self):
        self.store.index_pending()
        stop = Event()
        waits = []
        invalid = self.api.DB_PATH.with_name('private-file.db')
        invalid.write_bytes(b'not a database' * 100)
        healthy = self.api.DB_PATH

        def advance(delay):
            waits.append(delay)
            self.api.DB_PATH = healthy
            if len(waits) == 2:
                stop.set()
            return stop.is_set()

        with patch.object(self.api, 'DB_PATH', invalid), patch.object(stop, 'wait', advance), \
                self.assertLogs(self.api.LOG, 'INFO') as logs:
            self.api._update(stop)
        self.assertEqual(waits, [30, 30])
        self.assertEqual(set(self.api._projection), {0, 1})
        events = ' '.join(logs.output)
        self.assertIn('projection_failed type=DatabaseError code=26', events)
        self.assertEqual(events.count('projection_recovered'), 1)
        self.assertNotIn('private-file', events)
        self.assertNotIn('not a database', events)

    def test_exact_bytes_match_sql_for_roles_controls_and_unicode(self):
        messages = ['ßÉÿþ漢字🚀\x00A\nB\tC\x1e\x1f', 'event=lirki.action abrir actor=privado',
                    'event=diagnostic.trace privado', 'event=lirki.equipment editar actor=oculto',
                    'sqlite.busy sqlite.busy', '32', '32', '\x00', 'e\u0301', 'fin']
        with closing(self.store.connect()) as conn, conn:
            conn.executemany("UPDATE diagnostic_lines SET message=?,source='WiFi' WHERE id=?",
                             ((text, key) for key, text in enumerate(messages, 1)))
        terms = ['ÿþ', '漢字🚀', 'ßé', 'ßÉ', '\x00a\nb\tc', '\x1e\x1fWiFi', 'ABRIRWiFi', 'editarwifi',
                 'privado', 'oculto', 'sqlite.BUSY', '32', '\x00', 'e\u0301', 'é', 'finwifi', '1', 'WiFi32']
        expected = {(term, admin): self.search(term, admin) for term in terms for admin in (True, False)}
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {0, 1})
        with patch.object(self.api.json, 'loads', side_effect=AssertionError('unexpected JSON decoding')):
            for (term, admin), result in expected.items():
                with self.subTest(term=term, admin=admin):
                    self.assertEqual(self.search(term, admin), result)

    def test_full_output_matches_sql_even_after_writes_and_replacements(self):
        rows = [
            ('A\x00⭐', 'TÉST\x00', 7, 'event=lirki.action 🔧 FIX actor=private'),
            ('', 'TÉST\x00', 0, 'event=diagnostic.trace Fix'),
            ('β', 'Other', -1, 'fIx\x00Ü\n'),
            ('Web', '', 3, 'FIX'),
            ('WiFi', 'Other', 6, 'event=lirki.equipment Fix actor=secret'),
        ]
        with closing(self.store.connect()) as conn, conn:
            conn.executemany("UPDATE diagnostic_lines SET source=?,boot=?,priority=?,message=? WHERE id=?",
                             (row + (key,) for key, row in enumerate(rows, 1)))
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(set(self.api._projection), {0, 1})

        def compare():
            for admin in (False, True):
                for term in ('fix', 'fixa\x00⭐', 'fixwifi', 'secret', 'TÉST', 'Private', '\x00Ü\nβ'):
                    with patch.object(self.api, '_projection', {}):
                        expected = self.search(term, admin)
                    self.assertEqual(self.search(term, admin), expected)

        compare()
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET boot='changed',priority=5 WHERE id=1")
            conn.execute("UPDATE diagnostic_lines SET message='event=diagnostic.changed FIX' WHERE id=3")
            conn.execute("DELETE FROM diagnostic_lines WHERE id=4")
        compare()
        self.store.index_pending()
        compare()
        self.api.refresh_projection()
        compare()

    def test_writer_can_commit_during_decompression_without_mixing_snapshots(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='needle before' WHERE id IN (1,2400)")
        self.store.index_pending()
        self.api.refresh_projection()
        expected = self.search('needle')
        decompress = self.api.zlib.decompress
        changed = False

        def write(data):
            nonlocal changed
            if not changed:
                with closing(sqlite3.connect(self.api.DB_PATH, timeout=0)) as writer, writer:
                    writer.execute('BEGIN EXCLUSIVE')
                    writer.execute("UPDATE diagnostic_lines SET message='needle after' WHERE id IN (1,2400)")
                self.store.index_pending()
                self.api.refresh_projection()
                changed = True
            return decompress(data)

        with patch.object(self.api.zlib, 'decompress', write):
            self.assertEqual(self.search('needle'), expected)
        self.assertTrue(changed)
        self.assertEqual([r['message'] for r in self.search('needle')['lines']], ['needle after'] * 2)

    def test_failed_decode_restarts_the_whole_search_in_a_new_snapshot(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='needle before' WHERE id IN (2,2400)")
        self.store.index_pending()
        self.api.refresh_projection()

        def fail(data):
            with closing(sqlite3.connect(self.api.DB_PATH, timeout=0)) as writer, writer:
                writer.execute("UPDATE diagnostic_lines SET message='needle after' WHERE id IN (2,2400)")
            raise self.api.zlib.error()

        with patch.object(self.api.zlib, 'decompress', fail):
            self.assertEqual([r['message'] for r in self.search('needle')['lines']], ['needle after'] * 2)

    def test_unsupported_output_fields_use_sql_without_coercion(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET priority=3.25,message='unusual' WHERE id=1")
            conn.execute("UPDATE diagnostic_lines SET boot=?,message='unusual' WHERE id=1024", ('é' * 129,))
        expected = self.search('unusual')
        self.store.index_pending()
        self.api.refresh_projection()
        self.assertEqual(self.api._projection, {})
        self.assertEqual(self.search('unusual'), expected)

    def test_cold_refresh_finds_versions_published_after_second_attempt(self):
        from threading import Thread
        stop, second, ready = Event(), Event(), Event()
        refresh = self.api.refresh_projection
        attempts = []

        def observe(stop):
            result = refresh(stop)
            attempts.append(len(self.api._projection))
            if len(attempts) == 2:
                second.set()
            if self.api._projection:
                ready.set()
            return result

        with patch.object(self.api, 'refresh_projection', observe):
            worker = Thread(target=self.api._update, args=(stop,))
            worker.start()
            try:
                self.assertTrue(second.wait(3))
                self.store.index_pending()
                self.assertTrue(ready.wait(3))
                self.assertEqual(attempts[:3], [0, 0, 2])
            finally:
                stop.set()
                worker.join(3)
            self.assertFalse(worker.is_alive())

    def test_cold_search_releases_reader_and_restarts_after_write(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='needle before' WHERE id=2400")

        def publish(timeout):
            with closing(sqlite3.connect(self.api.DB_PATH, timeout=0)) as writer, writer:
                writer.execute('BEGIN EXCLUSIVE')
                writer.execute("UPDATE diagnostic_lines SET message='needle ' || id WHERE id IN (1,2400)")
            self.store.index_pending()
            self.api.refresh_projection()
            return True

        with patch.object(self.api, '_startup_done', Event(), create=True) as startup, \
                patch.object(startup, 'wait', side_effect=publish) as wait:
            self.assertEqual(len(self.search('web')['lines']), 500)
            wait.assert_not_called()
            rows = self.search('needle')['lines']
            self.assertEqual([row['message'] for row in rows], ['needle 2400', 'needle 1'])
            wait.assert_called_once_with(2)

    def test_cold_search_falls_back_once_without_versions(self):
        expected = self.search('item')
        with patch.object(self.api, '_startup_done', Event(), create=True) as startup, \
                patch.object(startup, 'wait', return_value=False) as wait:
            self.assertEqual(self.search('item'), expected)
            wait.assert_called_once_with(2)

    def test_cold_search_with_partial_filters_does_not_wait_for_full_projection(self):
        self.store.index_pending()
        self.store.index_search()
        with closing(self.store.connect()) as conn, conn:
            conn.execute('DELETE FROM diagnostic_pairs WHERE block=1')
        with patch.object(self.api, '_startup_done', Event()), \
                patch.object(self.api._startup_done, 'wait', side_effect=AssertionError):
            self.assertEqual(self.search('zz-none')['lines'], [])

    def test_paged_search_releases_writer_and_rechecks_edited_and_recent_rows(self):
        with closing(self.store.connect()) as db, db:
            db.executemany("INSERT INTO diagnostic_lines VALUES(?,?,?,'web','boot',6,?)",
                           ((i, str(i), self.now, 'row') for i in range(2401, 6401)))
            db.execute("UPDATE diagnostic_lines SET message='needle before' WHERE id=1100")
            db.execute("UPDATE diagnostic_lines SET message='event=lirki.action hidden actor=needle' WHERE id=3400")
        self.store.index_pending()
        writer = self.enterContext(closing(sqlite3.connect(self.api.DB_PATH, timeout=0)))
        reader = self.enterContext(closing(self.store.connect()))
        reader.row_factory = sqlite3.Row
        seen = []

        def update(sql):
            if sql == 'BEGIN':
                seen.append(sql)
                if len(seen) == 3:
                    with writer:
                        writer.execute('BEGIN EXCLUSIVE')
                        writer.execute("UPDATE diagnostic_lines SET message='needle after' WHERE id=1100")
                        writer.execute("INSERT INTO diagnostic_lines VALUES(NULL,'recent',?,'web','boot',6,'needle new')",
                                       (self.now + 1,))

        reader.set_trace_callback(update)
        with reader:
            rows = self.api._read_lines(reader, 'needle', False)
        self.assertGreater(len(seen), 3)
        self.assertEqual([r['message'] for r in rows], ['needle new', 'needle after'])

    def test_cold_pages_merge_ties_and_hidden_values_at_the_global_limit(self):
        with closing(self.store.connect()) as db, db:
            db.executemany("INSERT INTO diagnostic_lines VALUES(?,?,?,'web','boot',6,?)",
                           ((i, str(i), self.now - (i % 5), f'hit {i}' if i % 3 == 0 else 'other')
                            for i in range(2401, 9001)))
            db.execute("UPDATE diagnostic_lines SET message='event=lirki.action xyz actor=hit' WHERE id%11=0")
            db.execute("UPDATE diagnostic_lines SET message='event=diagnostic.trace hit' WHERE id%13=0")
        expected = [self.search('HiT', admin) for admin in (False, True)]
        self.assertNotEqual(*expected)
        self.assertEqual([len(x['lines']) for x in expected], [500, 500])
        self.store.index_pending()
        self.assertEqual([self.search('hit', admin) for admin in (False, True)], expected)

    def test_cold_missing_term_skips_sealed_ranges_without_waiting(self):
        self.store.index_pending()
        self.store.index_search()
        with patch.object(self.api, '_startup_done', Event()) as startup, \
                patch.object(startup, 'wait', side_effect=AssertionError), \
                patch.object(self.api, '_search', wraps=self.api._search) as sql:
            self.assertEqual(self.search('zz-none')['lines'], [])
            self.assertEqual(sql.call_args.kwargs['ranges'], [(-(1 << 63), -1), (2048, (1 << 63) - 1)])
        with closing(self.store.connect()) as conn, conn:
            conn.execute("UPDATE diagnostic_lines SET message='zz-none' WHERE id=1")
        self.assertEqual([r['message'] for r in self.search('ZZ-none')['lines']], ['zz-none'])

    def test_cold_filters_keep_permissions_message_boundaries_and_partial_projection(self):
        with closing(self.store.connect()) as conn, conn:
            conn.executemany("UPDATE diagnostic_lines SET message=?,source='wifi' WHERE id=?", [
                ('event=lirki.action editZ actor=hidden', 2),
                ('event=diagnostic.trace private', 3),
                ('¡Árbol! 37%_x', 4),
                ('nominal', 1024)])
        terms = ['ZwIfI', 'HIDDEN', 'private', 'Ár', '37%_', 'Xw', 'l', '', 'item', 'NaLwI', 'niño']
        expected = {(term, admin): self.search(term, admin) for term in terms for admin in (False, True)}
        self.assertEqual(expected['ZwIfI', False]['lines'][0]['message'], 'event=lirki.action editZ')
        self.assertEqual(expected['HIDDEN', False]['lines'], [])
        self.store.index_pending()
        self.store.index_search()
        for cached in (False, True):
            if cached:
                self.api.refresh_projection()
                self.api._projection.pop(0)
            for args, result in expected.items():
                with self.subTest(search=args, cached=cached):
                    self.assertEqual(self.search(*args), result)

    def test_damaged_missing_or_failed_filter_cannot_hide_a_match(self):
        expected = self.search('item 0')
        self.assertTrue(expected['lines'])
        self.store.index_pending()
        self.store.index_search()
        with patch.object(self.api, 'excluded_blocks', side_effect=sqlite3.OperationalError):
            self.assertEqual(self.search('item 0'), expected)
        with closing(self.store.connect()) as conn:
            with conn:
                conn.execute('UPDATE diagnostic_pairs SET pairs=zeroblob(length(pairs)) WHERE block=0')
            self.assertEqual(self.search('item 0'), expected)
            self.store.index_search()
            with conn:
                conn.execute('DELETE FROM diagnostic_pairs WHERE block=0')
            self.assertEqual(self.search('item 0'), expected)
            conn.execute('DROP TABLE diagnostic_pairs')
        self.assertEqual(self.search('item 0'), expected)

    def test_cold_refresh_returns_to_normal_interval_for_small_database(self):
        with closing(self.store.connect()) as conn, conn:
            conn.execute('DELETE FROM diagnostic_lines WHERE id > 300')
        stop = Event()
        waits = []

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 7:
                stop.set()

        with patch.object(stop, 'wait', wait):
            self.api._update(stop)
        self.assertEqual(waits, [1, 1, 2, 4, 8, 30, 30])

    def test_startup_retries_once_when_collector_publishes_late(self):
        from unittest.mock import Mock
        stop = Mock()
        waits = []

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 1:
                self.store.index_pending()

        stop.wait.side_effect = wait
        stop.is_set.side_effect = lambda: len(waits) >= 3
        self.api._update(stop)
        self.assertEqual(waits, [1, 30, 30])
        self.assertEqual(set(self.api._projection), {0, 1})

    def test_projection_failure_and_missing_metadata_use_sql(self):
        expected = self.search('item')
        self.store.index_pending()
        self.api.refresh_projection()
        with patch.object(self.api, 'indexed_blocks', side_effect=sqlite3.OperationalError):
            self.assertEqual(self.search('item'), expected)
        self.api._projection[0] = self.api._projection[0]._replace(data=b'invalid')
        self.assertEqual(self.search('item'), expected)
        invalid = self.api.zlib.compress(b'boot\xff1 1 4 9 3\xfeitemweb\xff')
        self.api._projection[0] = self.api._projection[0]._replace(data=invalid)
        self.assertEqual(self.search('item'), expected)
        with closing(self.store.connect()) as conn, conn:
            conn.execute('DROP TABLE diagnostic_blocks')
        self.assertEqual(self.search('item'), expected)
        self.api.refresh_projection()
        self.assertEqual(self.api._projection, {})

    def test_router_refreshes_on_start_and_joins_worker_on_exit(self):
        import threading
        self.store.index_pending()
        ready = threading.Event()
        threads = []
        refresh = self.api.refresh_projection

        def update(stop):
            threads.append(threading.current_thread())
            refresh(stop)
            ready.set()

        app = FastAPI()
        app.include_router(self.api.router)
        with patch.object(self.api, 'refresh_projection', update), TestClient(app):
            self.assertTrue(ready.wait(3))
            self.assertEqual(set(self.api._projection), {0, 1})
        self.assertFalse(threads[0].is_alive())
        self.assertEqual(self.api._projection, {})


class ViewerStorageTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'viewer.db'
        self.db = self.enterContext(closing(sqlite3.connect(self.path, timeout=0)))
        self.enterContext(patch.object(netstatus, 'DB_PATH', str(self.path)))

    def test_failed_schema_does_not_mark_history_as_migrated(self):
        self.db.execute('CREATE TABLE private_chats(x)')
        with self.assertRaises(sqlite3.OperationalError):
            Conversations(self.path)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone(), (0,))
        self.assertIsNone(self.db.execute("SELECT name FROM sqlite_master WHERE name='chats'").fetchone())
        self.db.execute('DROP TABLE private_chats')
        self.assertEqual(Conversations(self.path).history('user', 1), [])

    def test_report_checks_access_before_reading_and_before_publishing(self):
        store = Conversations(self.path)
        actor = principal('site', 'user')
        point = {'key': 'point', 'label': {}}
        due = reports.schedule(store, actor, point, 'daily', 'UTC', 12)['due']
        with (patch.object(reports.cloud_runtime, 'request') as permission,
              patch.object(reports.data, 'inventory', return_value=[point]) as inventory,
              patch.object(reports.data, 'history', return_value={'rows': [{'value': 12}]}) as history):
            permission.return_value = {'allowed': False}
            self.assertFalse(reports.generate_one(store, None, due, issuer='site'))
            permission.assert_called_once_with('POST', 'identity/report-access', body={'actor': actor}, timeout=10)
            inventory.assert_not_called()
            history.assert_not_called()
            permission.side_effect = [{'allowed': True}, {'allowed': False}]
            self.assertFalse(reports.generate_one(store, None, due + 86400, issuer='site'))
            history.assert_called_once()
            self.assertEqual(reports.summaries(store, actor)[0]['runs'], [])
            permission.side_effect = None
            permission.return_value = {'allowed': True}
            self.assertTrue(reports.generate_one(store, None, due + 172800, issuer='site'))
            run, = reports.summaries(store, actor)[0]['runs']
            self.assertEqual(run['period'], [due + 86400, due + 172800])

    def test_read_failure_preserves_due_report_until_the_claim_expires(self):
        self.enterContext(patch.object(reports, 'report_allowed', return_value=True))
        store = Conversations(self.path)
        actor = principal('site', 'user')
        due = reports.schedule(store, actor, {'key': 'point', 'label': {}}, 'daily', 'UTC', 12)['due']
        class Source:
            def snapshot(inner):
                self.db.execute('SELECT * FROM unavailable')
        with self.assertRaises(sqlite3.OperationalError):
            reports.generate_one(store, Source(), due, issuer='site')
        self.assertEqual(self.db.execute('SELECT due,claimed FROM schedules').fetchone(), (due, due))
        self.assertFalse(reports.generate_one(store, Source(), due + 1, issuer='site'))
        with patch.object(reports.data, 'inventory', return_value=[{'key': 'point'}]), \
             patch.object(reports.data, 'history', return_value={'rows': [{'value': 12}]}):
            self.assertTrue(reports.generate_one(store, Source(), due + 301, issuer='site'))
            self.assertFalse(reports.generate_one(store, Source(), due + 302, issuer='site'))
        self.assertEqual(self.db.execute('SELECT count(*), json_extract(result,"$.row.value") FROM report_runs').fetchone(), (1, 12))

    def test_maintenance_and_link_reads_reject_locks(self):
        self.db.execute('CREATE TABLE node_maintenance(state,created)')
        self.db.execute("INSERT INTO node_maintenance VALUES('sent',?)", (time.time(),))
        self.db.commit()
        self.db.execute('BEGIN EXCLUSIVE')
        with patch.object(netstatus, 'gateway_connect', side_effect=lambda path, **kw: sqlite3.connect(path, uri=True, timeout=0)):
            with self.assertRaises(HTTPException) as rejection:
                maintenanceapi.pending()
            self.assertEqual(rejection.exception.status_code, 503)
            with self.assertRaises(sqlite3.OperationalError):
                netstatus.gateway_link_state()
        self.db.commit()
        self.assertTrue(maintenanceapi.pending())

    def test_migration_with_two_recipients_is_atomic(self):
        self.db.executescript("""
            CREATE TABLE node_status(origin,last_seen);
            CREATE TABLE net_migration(id INTEGER PRIMARY KEY,apply_at,old_profile,new_profile,state,
                recov_win_s,recov_per_s,recov_until,created_ts);
            CREATE TABLE net_migration_reparto(migration_id,origin,state,updated_ts);
            CREATE TRIGGER reject_second BEFORE INSERT ON net_migration_reparto WHEN NEW.origin=2
                BEGIN SELECT RAISE(ABORT,'second'); END;
        """)
        self.db.executemany('INSERT INTO node_status VALUES(?,?)', [(n,time.time()) for n in (1,2)])
        self.db.commit()
        profile = dict(network_id=10, freq_hz=868100000, sf=7, bw_khz=125, max_ttl=4, sec_key='')
        body = dict(region='EU868', network_id=11, frequency_hz=868100000, sf=7, bw_khz=125,
                    max_ttl=4, security_enabled=False, apply_at=int(time.time())+600)
        with patch.object(netapi, 'DB_PATH', str(self.path)), \
             patch.object(netapi, '_current_network_profile', return_value=(profile, None)), \
             patch.object(netapi.registry_radio, 'reserve', return_value=None):
            failed = netapi._programar_migracion(body)
            self.assertEqual(self.db.execute('SELECT count(*) FROM net_migration').fetchone(), (0,))
            self.assertEqual(failed.status_code, 503)
            self.db.execute('DROP TRIGGER reject_second')
            result = netapi._programar_migracion(body)
            self.assertEqual(result['reparto'], [1,2])
            self.assertEqual(self.db.execute('SELECT origin FROM net_migration_reparto ORDER BY origin').fetchall(), [(1,), (2,)])

    def test_sample_survives_failure_after_insert_and_restart(self):
        initialize(self.db)
        self.db.execute("""CREATE TRIGGER reject_display BEFORE INSERT ON gateway_display_status
                        BEGIN SELECT RAISE(ABORT,'display'); END""")
        collector = GatewayObservations()
        self.addCleanup(collector.close)
        now = 2000000000
        with self.assertRaises(sqlite3.IntegrityError):
            collector.record(self.path, None, now)
        self.assertFalse(collector.queue.inbox.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM gateway_observations').fetchone(), (0,))
        collector.close()
        self.db.execute('DROP TRIGGER reject_display')
        collector.record(self.path, None, now + 1)
        collector.record(self.path, None, now + 2)
        self.assertEqual(self.db.execute('SELECT ts FROM gateway_observations').fetchall(), [(now,)])
        self.assertEqual(self.db.execute('SELECT observed_at FROM gateway_display_status').fetchall(), [(now,)])

    def test_receipt_error_does_not_resend_acknowledged_results(self):
        self.db.execute(commands.SCHEMA)
        self.db.execute('CREATE TABLE modbus_commands(id,origin,state,attempts,verified_ts,verification_conflict,action_json)')
        for route, prefix in commands.CLIENT_PREFIX.items():
            with self.subTest(route=route):
                self.db.execute("INSERT INTO integration_commands VALUES(?,?,?,?,?,?,?,NULL)",
                                ('deployment', prefix, prefix+'client', 'point', None, time.time()+30, 'rejected'))
                self.db.execute("""CREATE TRIGGER reject_result BEFORE UPDATE ON integration_commands
                                BEGIN SELECT RAISE(ABORT,'result'); END""")
                self.db.commit()
                with patch.object(commands.cloud_runtime, 'request', return_value={'state': 'rejected'}) as send:
                    with self.assertRaises(sqlite3.IntegrityError):
                        commands.report('deployment', None, route)
                    self.db.execute('DROP TRIGGER reject_result')
                    commands.report('deployment', None, route)
                    self.assertEqual(send.call_count, 1)
                    self.assertEqual(self.db.execute('SELECT reported FROM integration_commands WHERE command_id=?',
                                                     (prefix,)).fetchone(), ('rejected',))

    def test_chat_database_failure_has_no_cache_or_sql_detail(self):
        app = FastAPI()
        app.router.route_class = assistant_api.AssistantRoute
        @app.get('/api/ai/chat/test')
        async def read_chat():
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('SELECT * FROM unavailable')
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get('/api/ai/chat/test')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(response.json(), {'detail': 'chat_data_unavailable'})

    def test_analysis_releases_worker_and_recovers_failed_status_without_rerunning(self):
        from assistant_sessions import Sessions
        import threading
        sessions = Sessions(self.path)
        item = sessions.create('user', 'part', None, 'draft', 'device')
        calls = []
        def execute(snapshot, notify):
            calls.append(snapshot['id'])
            self.db.execute("""CREATE TRIGGER reject_status BEFORE UPDATE ON sessions
                            BEGIN SELECT RAISE(ABORT,'status'); END""")
            return {}
        with patch.object(threading.Thread, 'start', threading.Thread.run):
            sessions.start(item['id'], 'user', 1, 'catalog', execute)
        self.assertFalse(sessions.worker.locked())
        self.db.execute('DROP TRIGGER reject_status')
        recovered = sessions.read(item['id'], 'user')
        self.assertEqual((recovered['status'], recovered['error']), ('failed', 'execution_interrupted'))
        self.assertEqual(sessions.read(item['id'], 'user'), recovered)
        self.assertEqual(calls, [item['id']])

    def test_campaign_storage_error_cannot_free_the_radio(self):
        import otaapi
        self.db.execute('CREATE TABLE fw_bcast(id,state)')
        self.db.execute("INSERT INTO fw_bcast VALUES(1,'offering')")
        self.db.execute('CREATE TABLE firmware_campaign_jobs(bcast_id)')
        with patch.object(otaapi, '_firmware_checks_busy', return_value=False), \
             patch.object(otaapi, '_firmware_install_status', return_value={}):
            with self.assertRaises(sqlite3.OperationalError):
                otaapi._ota_busy(self.db)

    def test_registry_retries_only_the_local_receipt_after_a_profile_write(self):
        from test_equipment_registry_radio import EquipmentRegistryRadioTest
        case = EquipmentRegistryRadioTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        registry = netapi.registry_radio
        result = case.client.post('/api/net/migracion', json=case.body)
        self.assertEqual(result.status_code, 200)
        with case.buffer.conn as db:
            db.execute("UPDATE net_migration SET state='cerrada'")
            db.execute(f"""CREATE TRIGGER reject_save BEFORE INSERT ON {registry.TABLE}
                        BEGIN SELECT RAISE(ABORT,'save'); END""")
        self.assertEqual(case.client.get('/api/net/migracion').status_code, 503)
        self.assertEqual(case.events.count('write profile'), 1)
        case.current.return_value = case.new
        db.execute('DROP TRIGGER reject_save')
        self.assertEqual(case.client.get('/api/net/migracion').status_code, 200)
        case.now += 1
        case.heartbeat()
        db.execute(f"""CREATE TRIGGER reject_delete BEFORE DELETE ON {registry.TABLE}
                    BEGIN SELECT RAISE(ABORT,'delete'); END""")
        self.assertEqual(case.client.get('/api/net/migracion').status_code, 503)
        self.assertIsNotNone(registry.pending(case.database))
        db.execute('DROP TRIGGER reject_delete')
        self.assertEqual(case.client.get('/api/net/migracion').status_code, 200)
        self.assertIsNone(registry.pending(case.database))
        self.assertEqual(case.events, ['status', 'reserve', 'write profile', 'commit'])

    def test_consumed_chat_confirmation_is_not_sent_twice_on_lost_receipt(self):
        import test_lirki
        case = test_lirki.ChatTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        reply = case.ask(test_lirki.CHANGE)
        with closing(sqlite3.connect(case.directory / 'lirki.sqlite3')) as db:
            db.execute("""CREATE TRIGGER reject_receipt BEFORE UPDATE ON turns
                        WHEN json_extract(NEW.turn,'$.answer.kind')='sent'
                        BEGIN SELECT RAISE(ABORT,'receipt'); END""")
            response = case.decide(reply)
            self.assertEqual(response.status_code, 503)
            db.execute('DROP TRIGGER reject_receipt')
            self.assertEqual(case.decide(reply).status_code, 409)
            self.assertEqual(len(case.gateway.sent), 1)
            self.assertEqual(db.execute("SELECT json_extract(turn,'$.answer.kind') FROM turns").fetchall(),
                             [('unconfirmed',)])

    def test_backup_cannot_report_an_empty_queue_after_a_read_failure(self):
        import backup_api
        with patch.object(backup_api.cloud_runtime, 'deployment_id', return_value='1'*12):
            self.db.execute('BEGIN EXCLUSIVE')
            connect = sqlite3.connect
            with patch.object(sqlite3, 'connect', side_effect=lambda path, **kw: connect(path, uri=True, timeout=0)):
                with self.assertRaises(HTTPException) as rejection:
                    backup_api._gateway_has_pending_node_configurations()
            self.assertEqual(rejection.exception.status_code, 503)
            self.db.commit()
            self.assertFalse(backup_api._gateway_has_pending_node_configurations())

    def test_failed_migration_estimate_cannot_schedule_the_minimum_interval(self):
        self.db.execute('CREATE TABLE node_status(origin,last_seen)')
        self.db.execute('INSERT INTO node_status VALUES(1,?)', (time.time(),))
        self.db.commit()
        with patch.object(netapi, 'DB_PATH', str(self.path)):
            with self.assertRaises(sqlite3.OperationalError):
                netapi._estimate_distribution_lead_time_s()
            self.db.execute('CREATE TABLE node_catalog(origin_id,catalog_json)')
            self.assertGreaterEqual(netapi._estimate_distribution_lead_time_s(),
                                    netapi.MIN_MIGRATION_LEAD_TIME_S)
