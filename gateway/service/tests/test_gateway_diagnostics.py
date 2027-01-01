from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
import gateway_diagnostics as diagnostics
from gateway_diagnostics import DiagnosticStore, entry, _store_operation


def record(cursor='one', message='[INFO] Conexión recuperada', stamp=100):
    return {'__CURSOR':cursor, '__REALTIME_TIMESTAMP':str(stamp*1000000), '_SYSTEMD_UNIT':'modulinkr-gateway.service', '_BOOT_ID':'boot-one', 'PRIORITY':'6', 'MESSAGE':message}


class DiagnosticTests(unittest.TestCase):
    def test_only_allowed_sources_and_real_metadata(self):
        self.assertEqual(entry(record())[2:5], ('modulinkr-gateway.service', 'boot-one', 6))
        self.assertIsNone(entry({**record(), '_SYSTEMD_UNIT':'unrelated.service'}))
        self.assertEqual(entry({**record(), '_TRANSPORT':'kernel', '_SYSTEMD_UNIT':''})[2], 'kernel')

    def test_credentials_and_configuration_are_not_retained(self):
        for message in ('psk=private-fixture', 'CFG:DATA private-fixture', '{"transport": {"x": "private-fixture"}}', 'Authorization: private-fixture', 'Clave WiFi: private-fixture'):
            self.assertNotIn('private-fixture', entry(record(message=message))[-1])
        self.assertNotIn('private-fixture', entry(record(message='mqtt://user:private-fixture@host'))[-1])

    def test_wifi_sources_keep_only_allowlisted_reasons_from_sensitive_messages(self):
        for unit in ('NetworkManager.service', 'wpa_supplicant.service'):
            for reason in ('no-secrets', 'ssid-not-found', 'supplicant-timeout', 'WRONG_KEY', 'AUTH_FAILED'):
                with self.subTest(unit=unit, reason=reason):
                    value = entry({**record(message="psk=private-fixture reason='" + reason + "'"), '_SYSTEMD_UNIT':unit})
                    self.assertEqual(value[2], unit)
                    self.assertIn('network_reason=' + reason, value[-1])
                    self.assertNotIn('private-fixture', value[-1])
            for reason in ('private-fixture', 'WRONG_KEYprivate-fixture'):
                value = entry({**record(message='psk=private-fixture reason=' + reason), '_SYSTEMD_UNIT':unit})
                self.assertNotIn('network_reason=', value[-1])
                self.assertNotIn('private-fixture', value[-1])
        self.assertNotIn('network_reason=', entry(record(message='psk=private-fixture reason=WRONG_KEY'))[-1])

    def test_busy_database_preserves_line_and_cursor_together(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = DiagnosticStore(Path(directory) / 'logs.sqlite')
        writer = store.connect()
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')

        def unlock(delay):
            self.assertIsNone(store.cursor())
            writer.rollback()

        with patch.object(store, 'connect', side_effect=lambda: sqlite3.connect(store.path, timeout=0)), \
                patch('gateway_diagnostics.time.sleep', side_effect=unlock) as sleep:
            _store_operation(store.ingest, record(), 100)
            sleep.assert_called_once()
        self.assertEqual(store.cursor(), 'one')
        self.assertEqual(writer.execute('SELECT cursor FROM diagnostic_lines').fetchall(), [('one',)])

    def test_cursor_dedup_and_age_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory)/'logs.sqlite', max_age=10)
            store.ingest(record(), now=100)
            store.ingest(record(), now=100)
            with store.connect() as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 1)
            self.assertEqual(store.cursor(), 'one')
            store.prune(now=111)
            with store.connect() as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 0)

    def test_replay_skips_expired_lines_and_keeps_the_exact_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory)/'logs.sqlite', max_age=10)
            store.ingest(record('boundary', stamp=90), now=100)
            store.ingest(record('expired', stamp=89), now=100)
            self.assertEqual(store.cursor(), 'expired')
            with store.connect() as connection:
                self.assertEqual(connection.execute('SELECT cursor FROM diagnostic_lines').fetchall(), [('boundary',)])

    def test_timestamp_overflow_does_not_interrupt_collection(self):
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory)/'logs.sqlite')
            store.ingest(record('invalid', stamp=10**400), now=100)
            self.assertEqual(store.cursor(), 'invalid')
            store.ingest(record('valid'), now=100)
            self.assertEqual(store.cursor(), 'valid')
            with store.connect() as connection:
                self.assertEqual(connection.execute('SELECT cursor FROM diagnostic_lines').fetchall(), [('valid',)])

    def test_size_rotation_preserves_newest_without_wal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'logs.sqlite'
            store = DiagnosticStore(path, max_bytes=256*1024)
            for index in range(120):
                store.ingest(record(str(index), 'x'*8192, index+1), now=121)
            self.assertLessEqual(path.stat().st_size, 256*1024)
            self.assertFalse(Path(str(path)+'-wal').exists())
            with store.connect() as connection:
                self.assertEqual(connection.execute('SELECT cursor FROM diagnostic_lines ORDER BY id DESC LIMIT 1').fetchone()[0], '119')
                self.assertLess(connection.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 120)

    def test_filtered_record_still_advances_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory)/'logs.sqlite')
            store.ingest({**record(), '_SYSTEMD_UNIT':'unrelated.service'}, now=100)
            self.assertEqual(store.cursor(), 'one')


class DiagnosticBlockTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = DiagnosticStore(Path(directory) / 'logs.sqlite')
        self.db = self.enterContext(closing(self.store.connect()))

    def insert(self, rows):
        with self.db:
            self.db.executemany("""INSERT INTO diagnostic_lines VALUES(?,?,100,'web','boot',6,?)""",
                                ((key, str(key), text) for key, text in rows))

    def blocks(self):
        with self.db:
            self.db.execute('BEGIN')
            return diagnostics.indexed_blocks(self.db)

    def test_busy_commit_keeps_one_insert_and_one_cursor_update(self):
        reader = self.db
        reader.execute('BEGIN')
        reader.execute('SELECT id FROM diagnostic_lines').fetchall()
        commits = []
        writes = []

        class Capture(sqlite3.Connection):
            def commit(connection):
                try:
                    super().commit()
                except sqlite3.OperationalError as error:
                    commits.append((error.sqlite_errorcode, connection.in_transaction))
                    reader.rollback()
                    raise
                commits.append((sqlite3.SQLITE_OK, connection.in_transaction))

        def connect():
            conn = sqlite3.connect(self.store.path, timeout=0, factory=Capture)
            conn.set_trace_callback(lambda sql: writes.append(sql) if sql.startswith('INSERT') else None)
            return conn

        with patch.object(self.store, 'connect', connect):
            self.store.ingest(record(), 100)
        self.assertEqual(commits, [(sqlite3.SQLITE_BUSY, True), (sqlite3.SQLITE_OK, False)])
        self.assertEqual(len(writes), 2)
        self.assertEqual(self.store.cursor(), 'one')
        self.assertEqual(reader.execute('SELECT cursor FROM diagnostic_lines').fetchall(), [('one',)])

    def test_failed_confirmation_does_not_repeat_an_io_error(self):
        commits = []

        class Broken(sqlite3.Connection):
            def commit(connection):
                commits.append(connection.in_transaction)
                error = sqlite3.OperationalError()
                error.sqlite_errorcode = sqlite3.SQLITE_IOERR
                raise error

        with patch.object(self.store, 'connect', lambda: sqlite3.connect(self.store.path, factory=Broken)):
            with self.assertRaises(sqlite3.OperationalError):
                _store_operation(self.store.ingest, record(), 100)
        self.assertEqual(commits, [True])
        self.assertIsNone(self.store.cursor())
        self.assertEqual(self.db.execute('SELECT cursor FROM diagnostic_lines').fetchall(), [])
        self.db.execute('BEGIN EXCLUSIVE')
        self.db.rollback()

    def test_slow_reader_does_not_exclude_new_readers_during_retries(self):
        self.insert([(1, 'closed'), (1024, 'open')])
        self.assertLessEqual(self.db.execute('PRAGMA busy_timeout').fetchone()[0], 50)

        def between_attempts(delay):
            # El primer lector sigue abierto. Otro lector debe poder entrar y
            # la operación fallida debe haber soltado la reserva de escritura.
            with closing(sqlite3.connect(self.store.path, timeout=0)) as other:
                self.assertEqual(other.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 2)
                self.assertIsNone(other.execute('SELECT cursor FROM collector_state').fetchone())
                other.execute('BEGIN IMMEDIATE')
            self.db.rollback()

        for operation, args in [(self.store.index_pending, ()), (self.store.ingest, (record('next'), 100))]:
            with self.subTest(operation=operation.__name__):
                self.db.execute('BEGIN')
                self.db.execute('SELECT id FROM diagnostic_lines LIMIT 1').fetchone()
                with patch.object(diagnostics.time, 'sleep', side_effect=between_attempts) as sleep, \
                        self.assertLogs(diagnostics.LOG, 'INFO') as logs:
                    _store_operation(operation, *args)
                sleep.assert_called_once()
                self.assertIn('sqlite.resumed phase=' + operation.__name__, ' '.join(logs.output))
        self.assertEqual(self.store.cursor(), 'next')
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 3)
        self.assertEqual([block for block, _ in self.blocks()], [0])

    def test_pair_index_uses_free_pages_and_does_not_rewrite_valid_filters(self):
        self.insert([(1, 'reading'), (1023, 'test'), (1024, 'service')])
        self.store.index_pending()
        size = self.store.path.stat().st_size
        DiagnosticStore(self.store.path, size + 65536).index_search()
        self.assertIsNone(diagnostics._pair_table(self.db))
        self.store.index_search(deadline=0)
        self.assertIsNone(diagnostics._pair_table(self.db))
        self.store.index_search()
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_pairs').fetchone()[0], 1)
        self.assertLessEqual(self.store.path.stat().st_size, self.store.max_bytes - 65536)
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 3)
        with patch.object(diagnostics, '_block_pairs', side_effect=AssertionError):
            self.db.execute('BEGIN IMMEDIATE')
            self.store.index_search()
            self.db.rollback()
        with self.db:
            self.db.execute("UPDATE diagnostic_lines SET message='seal invalidated' WHERE id=1")
        self.store.index_search()
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_pairs').fetchone()[0], 0)

    def test_sequence_filter_rejects_missing_terms_with_common_pairs(self):
        self.insert([(1, 'alpha.bravo charlie.alpha 123456789012345'), (1024, 'open')])
        self.store.index_pending()
        self.store.index_search()
        with self.db:
            self.db.execute('BEGIN')
            versions = dict(diagnostics.indexed_blocks(self.db))
            self.assertEqual(self.db.execute('SELECT length(pairs) FROM diagnostic_pairs').fetchone(), (160,))
            for term in ('alpha.alpha', '1234567890123456'):
                self.assertEqual(diagnostics.excluded_blocks(self.db, versions, term), {0})
            for term in ('ALPHA.bravo', 'charlie.ALPHA', '123456789012345'):
                self.assertFalse(diagnostics.excluded_blocks(self.db, versions, term))

    def test_sequence_filter_keeps_overlaps_and_both_lirki_boundaries(self):
        self.insert([(1, 'event=lirki.action NORTH. actor=agent'),
                     (2, 'event=lirki.equipment ' + '1' * 16 + ' actor=other'),
                     (3, 'alpha.bravo.charlie'), (1024, 'open')])
        with self.db:
            self.db.execute("UPDATE diagnostic_lines SET source='SOUTH' WHERE id=1")
            self.db.execute("UPDATE diagnostic_lines SET source=? WHERE id=2", ('2' * 16,))
        self.store.index_pending()
        self.store.index_search()
        with self.db:
            self.db.execute('BEGIN')
            versions = dict(diagnostics.indexed_blocks(self.db))
            self.assertEqual(set(diagnostics._search_masks(self.db, versions)), {0})
            for term in ('north.south', 'agentSOUTH', '1' * 16 + '2' * 16,
                         'alpha.bravo', 'bravo.charlie', 'alpha.bravo.charlie'):
                self.assertFalse(diagnostics.excluded_blocks(self.db, versions, term), term)
        for text in (b'alpha.bravo.charlie', b'1' * 32):
            for split in range(1, len(text)):
                page = b' ' * (diagnostics._WINDOW - split) + text
                self.assertLessEqual(diagnostics._pairs(text), diagnostics._pairs(page))

    def test_old_filter_is_ignored_until_rebuilt(self):
        self.insert([(1, 'hello.world'), (1024, 'open')])
        self.store.index_pending()
        self.store.index_search()
        old = bytes(c - 97 if 97 <= c <= 122 else 26 if 48 <= c <= 57 else 27 + c % 5
                    for c in bytes(range(256)).lower())
        version = dict(self.blocks())[0]
        symbols = b'hello.worldweb'.translate(old)
        data = diagnostics._mask(set(zip(symbols, symbols[1:]))).to_bytes(128, 'big')
        with patch.object(diagnostics, '_ALPHABET', old):
            previous = data + diagnostics._fingerprint(0, version, data)
        with self.db:
            self.db.execute('UPDATE diagnostic_pairs SET pairs=?', (previous,))
        with self.db:
            self.db.execute('BEGIN')
            self.assertFalse(diagnostics._search_masks(self.db, {0: version}))
            self.assertFalse(diagnostics.excluded_blocks(self.db, {0: version}, 'hello.world'))
        self.store.index_search()
        with self.db:
            self.db.execute('BEGIN')
            self.assertEqual(set(diagnostics._search_masks(self.db, {0: version})), {0})
            self.assertFalse(diagnostics.excluded_blocks(self.db, {0: version}, 'hello.world'))

    def test_search_filter_commit_drops_stale_data_and_retains_other_blocks(self):
        self.insert([(1, 'old'), (1024, 'same'), (2048, 'open')])
        self.store.index_pending()
        original = diagnostics._block_pairs

        def change(connection, block, version):
            raw = original(connection, block, version)
            if block == 0:
                with self.db:
                    self.db.execute("UPDATE diagnostic_lines SET message='new' WHERE id=1")
                self.store.index_pending()
            return raw

        with patch.object(diagnostics, '_block_pairs', change):
            self.store.index_search()
        self.assertEqual(self.db.execute('SELECT block FROM diagnostic_pairs').fetchall(), [(1,)])
        self.store.index_search()
        with self.db:
            self.db.execute('BEGIN')
            versions = dict(diagnostics.indexed_blocks(self.db))
            self.assertEqual(diagnostics.excluded_blocks(self.db, versions, 'new'), {1})
        self.assertEqual(self.db.execute('PRAGMA quick_check').fetchone()[0], 'ok')

    def test_busy_retries_only_rebuild_changed_or_unfinished_blocks(self):
        self.insert([(1, 'kept'), (1024, 'edit'), (2048, 'stable'), (3072, 'open')])
        self.store.index_pending()
        build = diagnostics._block_pairs
        attempts = []

        def collide(connection, block, version):
            if block == 0 and not self.db.in_transaction and 0 not in attempts:
                self.db.execute('BEGIN EXCLUSIVE')
            attempts.append(block)
            return build(connection, block, version)

        def release(delay):
            self.db.rollback()
            with self.db:
                self.db.execute("UPDATE diagnostic_lines SET message='changed' WHERE id=1024")
            self.store.index_pending()

        with patch.object(diagnostics, '_block_pairs', collide), \
                patch.object(diagnostics.time, 'sleep', release), self.assertLogs(diagnostics.LOG, 'INFO'):
            _store_operation(self.store.index_search)
        self.assertEqual(attempts, [2, 1, 0, 1, 0])
        with self.db:
            self.db.execute('BEGIN')
            versions = dict(diagnostics.indexed_blocks(self.db))
            self.assertEqual(set(diagnostics._search_masks(self.db, versions)), {0, 1, 2})
            self.assertNotIn(1, diagnostics.excluded_blocks(self.db, versions, 'changed'))

    def test_prepared_filters_survive_rollbacks_but_never_consume_the_write_reserve(self):
        self.insert([(1, 'first'), (1024, 'closed'), (2048, 'open')])
        self.store.index_pending()
        self.db.execute('BEGIN IMMEDIATE')
        with self.assertRaises(sqlite3.OperationalError) as caught:
            self.store.index_search()
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.db.rollback()
        self.assertIsNone(diagnostics._pair_table(self.db))
        with patch.object(diagnostics, '_block_pairs', side_effect=AssertionError):
            size = self.store.path.stat().st_size
            self.store.max_bytes = size + 65536
            self.store.index_search()
            self.assertEqual(self.store.path.stat().st_size, size)
            self.store.max_bytes += 8192
            self.store.index_search()
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_pairs').fetchone()[0], 2)
        self.assertLessEqual(self.store.path.stat().st_size, self.store.max_bytes - 65536)

    def test_interrupted_filter_rebuild_releases_reservation_and_recovers(self):
        self.insert([(1, 'closed'), (1024, 'open')])
        self.store.index_pending()
        self.db.execute('BEGIN IMMEDIATE')

        def unlock(delay):
            self.db.rollback()
            with closing(sqlite3.connect(self.store.path, timeout=0)) as writer, writer:
                writer.execute('BEGIN EXCLUSIVE')
                self.assertIsNone(diagnostics._pair_table(writer))

        with patch.object(diagnostics.time, 'sleep', side_effect=unlock) as sleep, \
                self.assertLogs(diagnostics.LOG, 'INFO') as logs:
            _store_operation(self.store.index_search)
        sleep.assert_called_once()
        self.assertIn('sqlite.resumed phase=index_search', ' '.join(logs.output))
        self.assertEqual(self.db.execute('SELECT block FROM diagnostic_pairs').fetchall(), [(0,)])

    def test_concurrent_growth_rolls_back_filters_without_consuming_write_space(self):
        self.insert([(1, 'closed'), (1024, 'open')])
        self.store.index_pending()
        self.store.max_bytes = self.store.path.stat().st_size + 65536 + 2 * 4096
        original = diagnostics._block_pairs

        def grow(connection, block, version):
            item = original(connection, block, version)
            self.insert([(1025, 'x' * 8192)])
            return item

        with patch.object(diagnostics, '_block_pairs', grow):
            self.store.index_search()
        self.assertIsNone(diagnostics._pair_table(self.db))
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 3)
        self.assertEqual(self.db.execute('PRAGMA quick_check').fetchone()[0], 'ok')

    def test_only_closed_blocks_in_a_read_snapshot_and_no_rewrite(self):
        self.store.index_pending()
        self.insert([(1, 'a'), (1023, 'b'), (1024, 'c'), (2048, 'open')])
        self.assertEqual(self.blocks(), [])
        self.store.index_pending()
        self.assertEqual(diagnostics.BLOCK_SIZE, 1024)
        self.assertEqual(diagnostics.indexed_blocks(self.db), [])
        blocks = self.blocks()
        self.assertEqual([block for block, _ in blocks], [0, 1])
        self.assertEqual(len({version for _, version in blocks}), 2)
        for _, version in blocks:
            self.assertIsInstance(version, bytes)
            self.assertEqual(len(version), 16)
        with closing(sqlite3.connect(self.store.path.as_uri() + '?mode=ro', uri=True)) as reader, reader:
            reader.row_factory = sqlite3.Row
            reader.execute('BEGIN')
            self.assertEqual(diagnostics.indexed_blocks(reader), blocks)
        version = self.db.execute('PRAGMA data_version').fetchone()
        self.store.index_pending()
        self.assertEqual(self.db.execute('PRAGMA data_version').fetchone(), version)
        self.assertEqual(self.blocks(), blocks)
        with self.db:
            self.db.execute('DELETE FROM diagnostic_lines WHERE id=2048')
        self.assertEqual(self.blocks(), blocks[:1])

    def test_changes_invalidate_old_and_new_blocks_atomically(self):
        self.insert([(1, 'a'), (1024, 'b'), (2048, 'open')])
        self.store.index_pending()
        before = self.blocks()
        self.db.execute('UPDATE diagnostic_lines SET id=1025 WHERE id=1')
        self.assertEqual(diagnostics.indexed_blocks(self.db), [])
        self.db.rollback()
        self.assertEqual(self.blocks(), before)
        with self.db:
            self.db.execute("UPDATE diagnostic_lines SET message='changed' WHERE id=1")
        self.assertEqual(self.blocks(), before[1:])
        self.store.index_pending()
        self.assertNotEqual(self.blocks()[0], before[0])
        self.insert([(1025, 'added')])
        self.assertEqual([block for block, _ in self.blocks()], [0])
        self.store.index_pending()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO diagnostic_lines VALUES(1026,'1',100,'web','boot',6,'new')")
        self.assertEqual(self.blocks(), [])

    def test_rotation_and_reused_identifiers_get_new_versions(self):
        self.insert([(1, 'first'), (1024, 'second'), (2048, 'third')])
        self.store.index_pending()
        before = dict(self.blocks())
        self.store.prune(now=101 + self.store.max_age)
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_blocks').fetchone()[0], 0)
        self.insert([(1, 'new first'), (1024, 'new second'), (2048, 'new third')])
        self.assertEqual(self.blocks(), [])
        self.store.index_pending()
        after = dict(self.blocks())
        self.assertEqual(after.keys(), before.keys())
        self.assertTrue(set(before.values()).isdisjoint(after.values()))

    def test_sparse_identifiers_and_bounded_result(self):
        high = 2**63 - 1
        self.insert([(-2**63, 'low'), (1, 'a'), (high - 1024, 'b'), (high, 'open')])
        self.store.index_pending()
        self.assertEqual([key for key, _ in self.blocks()], [0, high // 1024 - 1])
        self.insert((i * 1024, 'filler') for i in range(1, 200))
        self.store.index_pending()
        self.assertEqual(len(self.blocks()), diagnostics._MAX_BLOCKS)
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_blocks').fetchone()[0],
                         diagnostics._MAX_BLOCKS)
        self.assertEqual(self.blocks()[-1][0], high // 1024 - 1)

    def test_invalid_metadata_and_missing_trigger_do_not_authorize_reuse(self):
        self.insert([(1, 'a'), (1024, 'b'), (2048, 'open')])
        self.store.index_pending()
        with self.db:
            self.db.execute('UPDATE diagnostic_blocks SET version=(SELECT version FROM diagnostic_blocks WHERE block=0)')
        self.assertEqual(self.blocks(), [])
        self.db.execute('PRAGMA ignore_check_constraints=ON')
        with self.db:
            self.db.execute("UPDATE diagnostic_blocks SET version=zeroblob(8192) WHERE block=0")
        self.assertEqual([key for key, _ in self.blocks()], [1])
        self.db.execute('DROP TRIGGER block_update')
        self.store.index_pending()
        self.assertEqual(self.blocks(), [])

    def test_existing_database_keeps_rows_cursor_and_write_reserve(self):
        self.insert((i, 'trace') for i in range(1, 4097))
        self.store.ingest(record('saved'), now=100)
        before = self.db.execute('SELECT id,cursor,message FROM diagnostic_lines ORDER BY id').fetchall()
        size = self.store.path.stat().st_size
        self.assertFalse(diagnostics._schema(self.db))
        for margin in (61440, 65536):
            DiagnosticStore(self.store.path, size + margin).index_pending()
            self.assertFalse(diagnostics._schema(self.db))
            self.assertEqual(self.store.path.stat().st_size, size)
        maximum = size + 65536 + 4096
        store = DiagnosticStore(self.store.path, maximum)
        store.index_pending()
        self.assertEqual(len(self.blocks()), 4)
        self.assertEqual(self.db.execute('SELECT id,cursor,message FROM diagnostic_lines ORDER BY id').fetchall(), before)
        self.assertLessEqual(self.store.path.stat().st_size, maximum - 65536)
        self.assertEqual(store.cursor(), 'saved')
        store.ingest(record('next', '🙂' * 8192), now=100)
        self.assertEqual(store.cursor(), 'next')
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], len(before) + 1)
        self.assertLessEqual(self.store.path.stat().st_size, maximum)
        self.assertEqual(self.db.execute('PRAGMA quick_check').fetchone()[0], 'ok')

    def test_concurrent_growth_cancels_only_auxiliary_write(self):
        self.insert([(1, 'first'), (1024, 'open')])
        self.store.max_bytes = self.store.path.stat().st_size + 65536 + 4096
        connect = self.store.connect

        def grow(statement):
            if statement == 'BEGIN IMMEDIATE':
                self.insert([(1025, 'x' * 8192)])

        def observe():
            db = connect()
            db.set_trace_callback(grow)
            return db

        with patch.object(self.store, 'connect', observe):
            self.store.index_pending()
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 3)
        self.assertFalse(diagnostics._schema(self.db))
        self.store.max_bytes = diagnostics.MAX_BYTES
        self.store.index_pending()
        self.assertEqual(len(self.blocks()), 1)

    def maintenance_loop(self):
        with patch.object(diagnostics.threading, 'Thread') as thread, \
                patch.object(DiagnosticStore, 'cursor', side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                diagnostics.collect(self.store.path)
        thread.assert_called_once()
        return thread.call_args.kwargs['target']

    def test_index_retries_after_busy_before_the_next_prune(self):
        rotate = self.maintenance_loop()
        self.insert([(1, 'closed'), (1024, 'open')])
        self.db.execute('BEGIN IMMEDIATE')

        def unlock(delay):
            if self.db.in_transaction:
                self.db.rollback()
                self.assertLess(delay, 1)
            else:
                raise StopIteration

        with patch.object(DiagnosticStore, 'connect', new=lambda store: sqlite3.connect(store.path, timeout=0)), \
                patch.object(diagnostics.time, 'sleep', side_effect=unlock), \
                self.assertLogs(diagnostics.LOG, 'INFO') as logs, self.assertRaises(StopIteration):
            rotate()
        self.assertEqual([block for block, _ in self.blocks()], [0])
        self.assertIn('sqlite.resumed phase=index_pending', ' '.join(logs.output))
        self.assertNotIn('diagnostic.index_failed', ' '.join(logs.output))

    def test_busy_index_still_allows_scheduled_pruning(self):
        rotate = self.maintenance_loop()
        self.insert([(1, 'closed'), (1024, 'open')])
        self.db.execute('BEGIN IMMEDIATE')
        elapsed = 0

        def advance(delay):
            nonlocal elapsed
            elapsed += delay
            self.assertLessEqual(elapsed, 60)

        with patch.object(DiagnosticStore, 'connect', new=lambda store: sqlite3.connect(store.path, timeout=0)), \
                patch.object(diagnostics.time, 'monotonic', side_effect=lambda: elapsed), \
                patch.object(diagnostics.time, 'sleep', side_effect=advance), \
                patch.object(DiagnosticStore, 'prune', side_effect=StopIteration) as prune, \
                self.assertLogs(diagnostics.LOG, 'INFO') as logs, self.assertRaises(StopIteration):
            rotate()
        prune.assert_called_once()
        self.assertEqual(elapsed, 60)
        self.assertIn('diagnostic.index_deferred phase=index_pending', ' '.join(logs.output))
        self.assertNotIn('diagnostic.index_failed', ' '.join(logs.output))
        self.assertNotIn('sqlite.resumed', ' '.join(logs.output))

    def run_busy_search(self, release, stop):
        rotate = self.maintenance_loop()
        self.insert([(1, 'closed'), (1024, 'open')])
        self.store.index_pending()
        self.db.execute('BEGIN IMMEDIATE')
        elapsed = 0
        prunes = []
        prune = DiagnosticStore.prune

        def advance(delay):
            nonlocal elapsed
            elapsed += delay
            self.assertLessEqual(elapsed, stop)
            if elapsed >= release and self.db.in_transaction:
                self.db.rollback()

        def maintain(store):
            prune(store, now=100)
            prunes.append(elapsed)
            if elapsed >= stop:
                raise StopIteration

        with patch.object(DiagnosticStore, 'connect', new=lambda store: sqlite3.connect(store.path, timeout=0)), \
                patch.object(diagnostics.time, 'monotonic', new=lambda: elapsed), \
                patch.object(diagnostics.time, 'sleep', new=advance), \
                patch.object(DiagnosticStore, 'prune', new=maintain), \
                patch.object(diagnostics, '_block_pairs', wraps=diagnostics._block_pairs) as build, \
                self.assertLogs(diagnostics.LOG, 'INFO') as logs, self.assertRaises(StopIteration):
            rotate()
        self.assertEqual(prunes, list(range(60, stop + 1, 60)))
        build.assert_called_once()
        self.assertEqual(self.db.execute('SELECT block FROM diagnostic_pairs').fetchall(), [(0,)])
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_lines').fetchone()[0], 2)
        events = ' '.join(logs.output)
        self.assertEqual(events.count('sqlite.busy phase=index_search'), 1)
        self.assertEqual(events.count('sqlite.resumed phase=index_search'), 1)
        resumed = events.split('sqlite.resumed phase=index_search ')[1]
        self.assertGreaterEqual(int(resumed.split('duration_ms=')[1].split()[0]), release * 1000)
        self.assertLess(int(resumed.split('attempts=')[1].split()[0]), 100)
        return events

    def test_three_prunes_keep_one_busy_search_until_recovery(self):
        events = self.run_busy_search(207, 240)
        self.assertEqual(events.count('diagnostic.index_deferred'), 3)
        self.assertNotIn('diagnostic.index_failed', events)

    def test_persistent_busy_search_reports_failure_and_can_still_recover(self):
        events = self.run_busy_search(255, 300)
        self.assertIn('diagnostic.index_failed sqlite_errorcode=5 phase=index_search', events)
        self.assertLess(events.index('diagnostic.index_failed'), events.index('sqlite.resumed'))

    def test_capture_retry_limit_keeps_replay_cursor(self):
        self.store.ingest(record('previous'), now=100)
        self.db.execute('BEGIN IMMEDIATE')
        elapsed = 0

        def advance(delay):
            nonlocal elapsed
            elapsed += delay
            self.assertLessEqual(elapsed, 60)

        with patch.object(self.store, 'connect', new=lambda: sqlite3.connect(self.store.path, timeout=0)), \
                patch.object(diagnostics.time, 'monotonic', new=lambda: elapsed), \
                patch.object(diagnostics.time, 'sleep', new=advance), \
                self.assertLogs(diagnostics.LOG, 'ERROR') as logs, self.assertRaises(sqlite3.OperationalError) as caught:
            _store_operation(self.store.ingest, record('next'), 100)
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertIn('sqlite.retry_exhausted phase=ingest', logs.output[0])
        self.assertEqual(self.store.cursor(), 'previous')
        self.db.rollback()
        self.store.ingest(record('next'), now=100)
        self.assertEqual(self.store.cursor(), 'next')
        self.assertEqual(self.db.execute('SELECT cursor FROM diagnostic_lines ORDER BY id').fetchall(),
                         [('previous',), ('next',)])

    def test_startup_builds_only_one_page_per_cycle_and_skips_full_store(self):
        self.insert([(i * 1024 + 1, 'line') for i in range(24)])
        self.store.index_pending()
        with patch.object(diagnostics, '_block_pairs', wraps=diagnostics._block_pairs) as build:
            self.store.index_search(deadline=diagnostics.time.monotonic() + 60)
            self.assertEqual(build.call_count, 20)
            limit = self.store.max_bytes
            self.store.max_bytes = self.store.path.stat().st_size + 65536
            self.store.index_search()
            self.assertEqual(build.call_count, 20)
            self.store.max_bytes = limit
            self.store.index_search(deadline=diagnostics.time.monotonic() + 60)
            self.assertEqual(build.call_count, 23)
        self.assertEqual(self.db.execute('SELECT count(*) FROM diagnostic_pairs').fetchone()[0], 23)

    def test_index_failure_does_not_stop_existing_maintenance_thread(self):
        rotate = self.maintenance_loop()
        with patch.object(DiagnosticStore, 'index_pending', side_effect=[sqlite3.OperationalError(), None]) as index, \
                patch.object(DiagnosticStore, 'prune') as prune, \
                patch.object(diagnostics.time, 'sleep', side_effect=[None, StopIteration]), \
                self.assertLogs(diagnostics.LOG, 'WARNING'), self.assertRaises(StopIteration):
            rotate()
        self.assertEqual(index.call_count, 2)
        prune.assert_called_once()

    def test_prune_io_error_does_not_end_index_maintenance(self):
        rotate = self.maintenance_loop()
        error = sqlite3.OperationalError()
        error.sqlite_errorcode = sqlite3.SQLITE_IOERR_WRITE
        with patch.object(DiagnosticStore, 'prune', side_effect=[error, None]) as prune, \
                patch.object(DiagnosticStore, 'index_pending') as index, \
                patch.object(diagnostics.time, 'sleep', side_effect=[None, None, StopIteration]), \
                self.assertLogs(diagnostics.LOG, 'WARNING') as logs, self.assertRaises(StopIteration):
            rotate()
        self.assertEqual(prune.call_count, 2)
        self.assertEqual(index.call_count, 3)
        self.assertEqual(len(logs.output), 1)
        self.assertIn(f'diagnostic.prune_failed sqlite_errorcode={error.sqlite_errorcode}', logs.output[0])


if __name__ == '__main__':
    unittest.main()
