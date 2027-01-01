import json
from hashlib import sha256
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

from backup_snapshot import (
    DATABASE_MEMBER, NODE_CONFIG_KEY_MEMBER, GatewaySnapshotError, capture_gateway, merge_gateway_database,
    restore_preferences, copy_database,
)
from buffer import GatewayBuffer, HealthOutbox
import identity
from mesh_config import public_configuration_hash
from node_config_outbox import OUTBOX_TABLE, SYNC_HEAD_TABLE, NodeConfigOutbox, OutboxDeliveryError
from operational_events import append


DEPLOYMENT = '001122334455'
OTHER_DEPLOYMENT = '001122334466'
DEVICE = 'aabbccddeeff'
PENDING = '2' * 32
REPLACEMENT_TABLE = 'identity_node_replacements'


class GatewayBackupTest(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.root = Path(storage.name)
        self.stage = self.root / 'stage'
        self.stage.mkdir()
        self.source = self.root / 'source' / 'data.db'
        self.target = self.root / 'target' / 'data.db'
        self.prefs = self.root / 'settings.json'
        self.prefs.write_text(json.dumps({'locale': 'es', 'gateway_name': 'Planta Norte', 'timezone': 'UTC',
                                         'mqtt_shadow': {'password': 'fixture'}}))
        for path in (self.source, self.target):
            path.parent.mkdir()
            with closing(sqlite3.connect(path)) as database:
                database.executescript('''
                    CREATE TABLE identity_bindings(origin INTEGER PRIMARY KEY, uid TEXT NOT NULL);
                    CREATE TABLE identity_catalogs(origin INTEGER PRIMARY KEY, name TEXT NOT NULL);
                    CREATE TABLE buffer(origin_id INTEGER PRIMARY KEY, payload BLOB NOT NULL);
                    CREATE TABLE config_push(operation_id INTEGER PRIMARY KEY, configuration TEXT);
                    CREATE TABLE radio_identity(uid TEXT PRIMARY KEY);
                    CREATE TABLE node_remote_backup_keys(encrypted BLOB NOT NULL);
                    CREATE TABLE node_remote_backup_work(operation_id TEXT NOT NULL);
                ''')
        with closing(sqlite3.connect(self.source)) as database:
            database.executescript('''
                INSERT INTO identity_bindings VALUES(1, 'node'), (255, 'old-gateway');
                INSERT INTO identity_catalogs VALUES(1, 'Temperature');
                INSERT INTO buffer VALUES(1, X'010203'), (255, X'04');
                INSERT INTO config_push VALUES(1, 'fixture-secret');
                INSERT INTO radio_identity VALUES('old-radio');
                INSERT INTO node_remote_backup_keys VALUES(X'012345');
                INSERT INTO node_remote_backup_work VALUES('fixture-radio-operation');
            ''')
        with closing(sqlite3.connect(self.target)) as database:
            database.executescript("INSERT INTO identity_bindings VALUES(255, 'new-gateway');")

    def test_copy_under_exclusive_lock_times_out_and_can_retry(self):
        source = self.root / 'busy.db'
        dest = self.root / 'test.db'
        with closing(sqlite3.connect(source)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute('CREATE TABLE data(id INTEGER PRIMARY KEY)')
            writer.execute('INSERT INTO data VALUES(1)')
            writer.commit()
        with closing(sqlite3.connect(dest)) as blocked:
            blocked.execute('BEGIN EXCLUSIVE')
            with patch('backup_snapshot.time.monotonic', side_effect=[0, 121]):
                with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_database_busy'):
                    copy_database(source, dest)
            blocked.rollback()
        copy_database(source, dest)
        with closing(sqlite3.connect(dest)) as checked:
            self.assertEqual(checked.execute('SELECT * FROM data').fetchall(), [(1,)])

    def test_capture_finishes_while_wal_writes_continue(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('INSERT INTO buffer VALUES(2, zeroblob(4194304))')
            ticks = 0

            def clock():
                nonlocal ticks
                ticks += 1
                # Cada comprobación del plazo tras un bloque coincide con una escritura.
                if ticks > 1:
                    live.execute('UPDATE identity_catalogs SET name = ? WHERE origin = 1', (str(ticks),))
                return ticks / 1000

            with patch('backup_snapshot.time') as timer:
                timer.monotonic.side_effect = clock
                files = capture_gateway(self.stage, database=self.source, preferences=self.prefs)
            self.assertGreaterEqual(timer.sleep.call_count, 15)
            self.assertLessEqual(sum(call.args[0] for call in timer.sleep.call_args_list), 1.1)
            self.assertNotEqual(live.execute('SELECT name FROM identity_catalogs WHERE origin = 1').fetchone(),
                                ('Temperature',))
            with closing(sqlite3.connect(files[DATABASE_MEMBER])) as saved:
                self.assertEqual(saved.execute('SELECT name FROM identity_catalogs WHERE origin = 1').fetchone(),
                                 ('Temperature',))

    def test_flush_error_removes_the_private_copy_and_allows_a_fresh_attempt(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('INSERT INTO buffer VALUES(2, zeroblob(2097152))')
            with patch('backup_snapshot.os.fdatasync', create=True, side_effect=OSError('full')):
                with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_database_failed'):
                    capture_gateway(self.stage, database=self.source, preferences=self.prefs)
            self.assertEqual(list((self.stage / DATABASE_MEMBER).parent.iterdir()), [])
            live.execute('INSERT INTO buffer VALUES(3, zeroblob(8))')
            retry = self.root / 'retry'
            retry.mkdir()
            files = capture_gateway(retry, database=self.source, preferences=self.prefs)
            with closing(sqlite3.connect(files[DATABASE_MEMBER])) as saved:
                self.assertEqual(saved.execute('SELECT max(origin_id) FROM buffer').fetchone()[0], 3)

    def test_background_pacing_adapts_to_the_current_copy(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('INSERT INTO buffer VALUES(2, zeroblob(4194304))')
            for name, sync, expected in (('slow', 0.024, 0.052), ('fast', 0.001, 0.041)):
                with self.subTest(name=name), patch('backup_snapshot.time') as timer:
                    now = 0.0

                    def advance(seconds):
                        nonlocal now
                        now += seconds

                    timer.monotonic.side_effect = lambda: now
                    timer.sleep.side_effect = advance
                    with patch('backup_snapshot.os.fdatasync', create=True,
                               side_effect=lambda fd: advance(sync)) as flush:
                        copy_database(self.source, self.root / f'{name}.db', background=True)
                    self.assertGreaterEqual(flush.call_count, 15)
                    self.assertEqual(timer.sleep.call_count, flush.call_count)
                    self.assertAlmostEqual(now, flush.call_count * (sync + expected))

    def test_background_pacing_averages_a_flush_spike(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('INSERT INTO buffer VALUES(2, zeroblob(4194304))')
            with patch('backup_snapshot.time') as timer:
                # El primer bloque tarda 20 ms en sincronizarse. Los demás terminan al instante.
                timer.monotonic.side_effect = [0.0, 0.0] + [0.020] * 100
                with patch('backup_snapshot.os.fdatasync', create=True):
                    copy_database(self.source, self.root / 'spike.db', background=True)
            delays = [call.args[0] for call in timer.sleep.call_args_list]
            self.assertAlmostEqual(delays[0], 0.052)
            self.assertAlmostEqual(delays[1], 0.050)
            self.assertAlmostEqual(delays[-1], 0.040 + 0.020 / len(delays))

    def test_slow_page_writes_do_not_add_an_extra_pause(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('INSERT INTO buffer VALUES(2, zeroblob(4194304))')
            with patch('backup_snapshot.time') as timer:
                timer.monotonic.side_effect = range(120)
                copy_database(self.source, self.root / 'slow-writes.db', background=True)
            timer.sleep.assert_not_called()

    def test_pacing_leaves_time_for_the_remaining_pages(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('INSERT INTO buffer VALUES(2, zeroblob(4194304))')
            with patch('backup_snapshot.time') as timer:
                timer.monotonic.side_effect = [0.0] + [119.99] * 100
                copy_database(self.source, self.root / 'slow.db', background=True)
            self.assertGreater(timer.sleep.call_count, 0)
            self.assertLessEqual(sum(call.args[0] for call in timer.sleep.call_args_list), 0.005)

    def test_small_backup_and_restore_validation_do_not_wait_between_pages(self):
        with closing(sqlite3.connect(self.source, isolation_level=None)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            with patch('backup_snapshot.time.sleep') as wait:
                capture_gateway(self.stage, database=self.source, preferences=self.prefs)
                live.execute('INSERT INTO buffer VALUES(2, zeroblob(4194304))')
                copy_database(self.source, self.root / 'validation.db')
            wait.assert_not_called()

    def test_capture_includes_committed_wal_and_discards_active_commands(self):
        with closing(sqlite3.connect(self.source)) as database:
            database.execute('PRAGMA journal_mode=WAL')
            database.execute("INSERT INTO buffer VALUES(2, X'0506')")
            database.commit()
            database.execute("INSERT INTO buffer VALUES(3, X'07')")
            files = capture_gateway(self.stage, database=self.source, preferences=self.prefs)
        self.assertEqual(restore_preferences(self.stage), {'locale': 'es', 'gateway_name': 'Planta Norte', 'timezone': 'UTC'})
        with closing(sqlite3.connect(files[DATABASE_MEMBER])) as captured:
            tables = {row[0] for row in captured.execute('SELECT name FROM sqlite_schema')}
            self.assertEqual(tables, {'buffer', 'identity_bindings', 'identity_catalogs'})
            self.assertEqual(captured.execute('SELECT origin_id FROM buffer ORDER BY origin_id').fetchall(), [(1,), (2,)])
        result = merge_gateway_database(self.stage, database=self.target)
        self.assertEqual(result['buffer'], 2)
        with closing(sqlite3.connect(self.target)) as restored:
            self.assertEqual(restored.execute('SELECT * FROM identity_bindings ORDER BY origin').fetchall(),
                             [(1, 'node'), (255, 'new-gateway')])
            self.assertEqual(restored.execute('SELECT * FROM config_push').fetchall(), [])

    def test_pending_health_keeps_its_gateway_and_limit_on_restore(self):
        source, target = self.root / 'before.db', self.root / 'after.db'
        wire = dict(device_uid=DEVICE, boot_id=1, dest_uid=DEPLOYMENT, hl_fault_name='none',
                    hl_reset_reason=1, hl_boots=1, hl_reinits=0, hl_resets=0, hl_reboots=0,
                    hl_tx_psend=1, hl_tx_done=1, hl_rx_valid=2)
        with closing(GatewayBuffer(str(source))) as gateway, gateway.conn as conn:
            queue = HealthOutbox(conn)
            for probes in range(129):
                queue.enqueue(DEPLOYMENT, 1, dict(wire, hl_probes=probes))
            queue.enqueue(OTHER_DEPLOYMENT, 2, dict(wire, hl_probes=5))
            conn.commit()
            expected = queue.pending(DEPLOYMENT, DEPLOYMENT)[0][1:]
            capture_gateway(self.stage, database=source, preferences=self.prefs, deployment_id=DEPLOYMENT)
        with closing(GatewayBuffer(str(target))) as gateway:
            for _ in range(2):
                counts = merge_gateway_database(self.stage, database=target, deployment_id=DEPLOYMENT,
                                                operation='a' * 32)
                self.assertEqual(counts['mqtt_health_outbox'], 128)
            queue = HealthOutbox(gateway.conn)
            self.assertEqual(queue.pending(DEPLOYMENT, OTHER_DEPLOYMENT), [])
            self.assertEqual(queue.pending(OTHER_DEPLOYMENT, DEPLOYMENT), [])
            pending = queue.pending(DEPLOYMENT, DEPLOYMENT)[0]
            self.assertEqual(pending[1:], expected)
            self.assertFalse(queue.confirm(DEPLOYMENT, OTHER_DEPLOYMENT, pending[0], pending[2]))
            self.assertTrue(queue.confirm(DEPLOYMENT, DEPLOYMENT, pending[0], pending[2]))
            self.assertEqual(gateway.conn.execute('SELECT count(*) FROM mqtt_health_outbox').fetchone(), (127,))

    def test_invalid_health_scope_and_excess_abort_the_whole_restore(self):
        source, target = self.root / 'before.db', self.root / 'after.db'
        with closing(GatewayBuffer(str(source))) as gateway, gateway.conn as conn:
            self.assertTrue(identity.observe(conn, 1, DEVICE, 1))
            payload = json.dumps(dict(node_id=1, deployment_id=DEPLOYMENT, device_uid=DEVICE))
            conn.execute("""INSERT INTO mqtt_health_outbox(origin,deployment_id,gateway_uid,payload)
                VALUES(1,?,?,?)""", (DEPLOYMENT, DEPLOYMENT, payload))
            conn.commit()
            files = capture_gateway(self.stage, database=source, preferences=self.prefs, deployment_id=DEPLOYMENT)
        with closing(GatewayBuffer(str(target))) as gateway, closing(sqlite3.connect(files[DATABASE_MEMBER])) as db:
            db.execute("UPDATE mqtt_health_outbox SET deployment_id=?", (OTHER_DEPLOYMENT,))
            db.commit()
            for invalid in ('scope', 'capacity'):
                if invalid == 'capacity':
                    db.execute("UPDATE mqtt_health_outbox SET deployment_id=?", (DEPLOYMENT,))
                    db.executemany("INSERT INTO mqtt_health_outbox VALUES(?,1,?,?,?)",
                                   [(idx, DEPLOYMENT, DEPLOYMENT, payload) for idx in range(2, 130)])
                    db.commit()
                with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_schema_incompatible'):
                    merge_gateway_database(self.stage, database=target, deployment_id=DEPLOYMENT)
                self.assertIsNone(gateway.conn.execute('SELECT 1 FROM identity_bindings WHERE origin=1').fetchone())
                self.assertIsNone(gateway.conn.execute('SELECT 1 FROM mqtt_health_outbox').fetchone())

    def test_refuses_existing_data_and_rolls_back_imported_rows(self):
        capture_gateway(self.stage, database=self.source, preferences=self.prefs)
        with closing(sqlite3.connect(self.target)) as database:
            database.executescript("INSERT INTO buffer VALUES(10, X'FF');")
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_target_not_empty'):
            merge_gateway_database(self.stage, database=self.target)
        with closing(sqlite3.connect(self.target)) as database:
            self.assertEqual(database.execute('SELECT * FROM identity_bindings').fetchall(), [(255, 'new-gateway')])
            self.assertEqual(database.execute('SELECT * FROM buffer').fetchall(), [(10, b'\xff')])

    def test_registered_catalog_restores_only_original_events_and_preserves_live_triggers(self):
        source_path = self.root / 'registered.db'
        target_path = self.root / 'replacement.db'
        source = GatewayBuffer(str(source_path))
        self.addCleanup(source.close)
        target = GatewayBuffer(str(target_path))
        self.addCleanup(target.close)
        node_catalog = {'device_uid': DEVICE, 'catalog_tag': '0011223344556677',
                        'node_name': 'Temperature', 'reads': [{'id': 'temp', 'name': 'Temperature', 'unit': 'C'}]}
        with source.conn:
            self.assertTrue(identity.observe(source.conn, 2, DEVICE, 1))
            self.assertTrue(source.catalog_upsert(2, node_catalog))
            self.assertTrue(source.conn.in_transaction)
        original_events = source.conn.execute('SELECT event_id,code FROM operational_events ORDER BY event_id').fetchall()
        self.assertEqual([code for _, code in original_events], ['node.registered'])
        capture_gateway(self.stage, database=source_path, preferences=self.prefs)

        with target.conn:
            existing = append(target.conn, 'node.registered', origin=2, source='node.catalog')
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_target_not_empty'):
            merge_gateway_database(self.stage, database=target_path)
        self.assertIsNone(target.catalog_get(2))
        self.assertEqual(target.conn.execute('SELECT event_id FROM operational_events').fetchall(), [(existing,)])
        with target.conn:
            target.conn.execute('DELETE FROM operational_events WHERE event_id=?', (existing,))

        result = merge_gateway_database(self.stage, database=target_path)
        self.assertEqual(result['operational_events'], 1)
        self.assertEqual(target.catalog_get(2), node_catalog)
        self.assertEqual(target.conn.execute('SELECT event_id,code FROM operational_events ORDER BY event_id').fetchall(),
                         original_events)

        next_device = 'aabbccddee03'
        with target.conn:
            self.assertTrue(identity.observe(target.conn, 3, next_device, 1))
            self.assertTrue(target.catalog_upsert(3, {**node_catalog, 'device_uid': next_device}))
            self.assertTrue(target.conn.in_transaction)
        self.assertEqual(target.conn.execute('SELECT origin,code FROM operational_events ORDER BY origin').fetchall(),
                         [(2, 'node.registered'), (3, 'node.registered')])

    def test_refuses_incompatible_backup(self):
        capture_gateway(self.stage, database=self.source, preferences=self.prefs)
        with closing(sqlite3.connect(self.stage / DATABASE_MEMBER)) as captured:
            captured.execute('PRAGMA user_version=999')
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_schema_incompatible'):
            merge_gateway_database(self.stage, database=self.target)

    def test_resume_matches_operation_and_the_exact_database_snapshot(self):
        capture_gateway(self.stage, database=self.source, preferences=self.prefs)
        operation = '0' * 32
        imported = merge_gateway_database(self.stage, database=self.target, operation=operation)
        self.assertEqual(merge_gateway_database(self.stage, database=self.target, operation=operation), imported)
        with closing(sqlite3.connect(self.stage / DATABASE_MEMBER)) as captured, captured:
            captured.execute("UPDATE buffer SET payload=X'99'")
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_operation_conflict'):
            merge_gateway_database(self.stage, database=self.target, operation=operation)

    def _seed_replacement_catalogs(self):
        replacements = (
            ('1' * 32, DEPLOYMENT, 1, 'aabbccddee01', 'aabbccddee02', 2, 'applied', True),
            ('2' * 32, DEPLOYMENT, 1, 'aabbccddee02', 'aabbccddee03', 3, 'applied', False),
            ('3' * 32, OTHER_DEPLOYMENT, 2, 'aabbccddee04', 'aabbccddee05', 4, 'applied', False),
            ('4' * 32, DEPLOYMENT, 1, 'aabbccddee03', 'aabbccddee06', 5, 'reserved', False),
        )
        for path in (self.source, self.target):
            with closing(sqlite3.connect(path)) as connection, connection:
                identity.init(connection)
        expected = []
        with closing(sqlite3.connect(self.source)) as connection, connection:
            for operation, scope, origin, previous_uid, uid, boot, state, acknowledged in replacements:
                tag = f'{boot:016x}'
                raw = json.dumps(dict(node_id=origin, device_uid=uid, boot_id=boot, catalog_tag=tag,
                                      node_name='Sensor', fw_version='0.0.96'))
                fields = operation, scope, origin, previous_uid, uid, boot, tag, raw
                resolution = None
                if state == 'applied':
                    resolution = connection.execute('''INSERT INTO identity_resolutions(origin,uid,reason,created,
                        replaced_uid) VALUES(?,?,?,?,?)''',
                        (origin, uid, identity.REPLACEMENT_RESOLUTION, boot, previous_uid)).lastrowid
                digest = None
                if acknowledged:
                    payload = identity.replacement_catalog_payload(identity.ReplacementCatalog(*fields))
                    digest = sha256(payload.encode()).hexdigest()
                connection.execute(f'''INSERT INTO {REPLACEMENT_TABLE}(operation_id,deployment_id,origin,
                    previous_uid,uid,candidate_boot,candidate_tag,candidate_catalog,resolution_id,
                    catalog_receipt_digest,state,owner,config_hash)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,'owner_fixture','preparation_fixture')''',
                    (*fields, resolution, digest, state))
                if scope == DEPLOYMENT and state == 'applied':
                    expected.append((*fields, resolution, digest))
            connection.execute('''INSERT INTO identity_node_replacement_permits VALUES(?,5,X'01',X'02')''',
                               ('4' * 32,))
            connection.execute('''INSERT INTO identity_node_replacement_cutover_intents VALUES(1,?,?)''',
                               ('4' * 32, '{"attempt":"fixture"}'))
        return expected

    def test_round_trip_retains_replacement_notices_and_receipt_status_only_for_its_deployment(self):
        expected = self._seed_replacement_catalogs()
        files = capture_gateway(self.stage, database=self.source, preferences=self.prefs, deployment_id=DEPLOYMENT)
        with closing(sqlite3.connect(files[DATABASE_MEMBER])) as snapshot:
            self.assertEqual(snapshot.execute(f'SELECT * FROM {REPLACEMENT_TABLE} ORDER BY resolution_id').fetchall(),
                             expected)
            tables = {name for name, in snapshot.execute('SELECT name FROM sqlite_schema')}
            self.assertNotIn('identity_node_replacement_permits', tables)
            self.assertNotIn('identity_node_replacement_cutover_intents', tables)
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_schema_incompatible'):
            merge_gateway_database(self.stage, database=self.target, deployment_id=OTHER_DEPLOYMENT)
        result = merge_gateway_database(self.stage, database=self.target, deployment_id=DEPLOYMENT,
                                        operation='5' * 32)
        self.assertEqual(result[REPLACEMENT_TABLE], 2)
        self.assertEqual(merge_gateway_database(self.stage, database=self.target, deployment_id=DEPLOYMENT,
                                                operation='5' * 32), result)
        with closing(sqlite3.connect(self.target)) as restored:
            pending = identity.pending_replacement_catalogs(restored, DEPLOYMENT)
            self.assertEqual(pending, [identity.ReplacementCatalog(*expected[1][:8])])
            self.assertEqual(restored.execute(f'''SELECT operation_id,state,owner,config_hash,resolution_id,
                catalog_receipt_digest FROM {REPLACEMENT_TABLE} ORDER BY resolution_id''').fetchall(),
                [(row[0], 'applied', '', None, *row[8:]) for row in expected])

    def test_rejects_replacement_notice_with_wrong_catalog_receipt_or_resolution(self):
        confirmed, _ = self._seed_replacement_catalogs()
        files = capture_gateway(self.stage, database=self.source, preferences=self.prefs, deployment_id=DEPLOYMENT)
        with closing(sqlite3.connect(files[DATABASE_MEMBER])) as snapshot:
            for field, value, original in (('catalog_receipt_digest', 'b' * 64, confirmed[9]),
                                           ('resolution_id', 99, confirmed[8])):
                with snapshot:
                    snapshot.execute(f'UPDATE {REPLACEMENT_TABLE} SET {field}=? WHERE operation_id=?',
                                     (value, confirmed[0]))
                with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_schema_incompatible'):
                    merge_gateway_database(self.stage, database=self.target, deployment_id=DEPLOYMENT)
                with snapshot:
                    snapshot.execute(f'UPDATE {REPLACEMENT_TABLE} SET {field}=? WHERE operation_id=?',
                                     (original, confirmed[0]))
        with closing(sqlite3.connect(self.target)) as restored:
            self.assertEqual(restored.execute(f'SELECT count(*) FROM {REPLACEMENT_TABLE}').fetchone()[0], 0)
            self.assertEqual(restored.execute('SELECT * FROM identity_bindings').fetchall(), [(255, 'new-gateway')])

    def _seed_node_configurations(self):
        configuration = {'schema_version': '3.8', 'node': {'id': 1, 'deployment_id': DEPLOYMENT},
                         'transport': {'lora': {'security': {'key': 'be' * 16}}}}
        outbox = NodeConfigOutbox(self.source)
        outbox.initialize()
        with closing(sqlite3.connect(self.source)) as database, database:
            database.executemany(f'INSERT INTO {SYNC_HEAD_TABLE} VALUES (?,1,?,?,3,?,1)',
                                 [(scope, DEVICE, '1' * 32, 'f' * 64) for scope in (DEPLOYMENT, OTHER_DEPLOYMENT)])
        outbox.enqueue(DEPLOYMENT, 1, DEVICE, configuration, credentials_complete=True, operation_id=PENDING)
        return configuration, outbox

    def test_backup_without_ciphering_keeps_only_the_confirmed_reference_for_its_deployment(self):
        self._seed_node_configurations()
        files = capture_gateway(self.stage, database=self.source, preferences=self.prefs, deployment_id=DEPLOYMENT)
        self.assertNotIn(NODE_CONFIG_KEY_MEMBER, files)
        with closing(sqlite3.connect(files[DATABASE_MEMBER])) as snapshot:
            self.assertEqual(snapshot.execute(f'SELECT scope FROM {SYNC_HEAD_TABLE}').fetchall(), [(DEPLOYMENT,)])
            self.assertIsNone(snapshot.execute('SELECT name FROM sqlite_schema WHERE name=?', (OUTBOX_TABLE,)).fetchone())
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_schema_incompatible'):
            merge_gateway_database(self.stage, database=self.target, deployment_id=OTHER_DEPLOYMENT)
        result = merge_gateway_database(self.stage, database=self.target, deployment_id=DEPLOYMENT)
        self.assertEqual(result[SYNC_HEAD_TABLE], 1)
        restored = NodeConfigOutbox(self.target)
        self.assertEqual(restored.status(DEPLOYMENT, 1)['confirmed']['revision'], 3)
        self.assertIsNone(restored.status(DEPLOYMENT, 1)['pending'])
        self.assertFalse(restored.key_path.exists())

    def test_restored_pending_configuration_preserves_the_original_delivery(self):
        configuration, original = self._seed_node_configurations()

        def disconnected(_node_id, _payload):
            raise OutboxDeliveryError(503)

        self.assertEqual(original.deliver_one(DEPLOYMENT, disconnected)['state'], 'retrying')
        files = capture_gateway(self.stage, database=self.source, preferences=self.prefs,
                                deployment_id=DEPLOYMENT, include_pending=True)
        self.assertIn(NODE_CONFIG_KEY_MEMBER, files)
        replacement = self.root / 'replacement' / 'data.db'
        replacement.parent.mkdir()
        with closing(sqlite3.connect(self.target)) as empty, closing(sqlite3.connect(replacement)) as second:
            empty.backup(second)
        operation = '4' * 32
        result = merge_gateway_database(self.stage, database=self.target, operation=operation, deployment_id=DEPLOYMENT)
        self.assertEqual(result[OUTBOX_TABLE], 1)
        target_key = NodeConfigOutbox(self.target).key_path
        target_key.unlink()
        self.assertEqual(merge_gateway_database(self.stage, database=self.target, operation=operation,
                                               deployment_id=DEPLOYMENT), result)
        self.assertEqual(target_key.read_bytes(), files[NODE_CONFIG_KEY_MEMBER].read_bytes())
        with self.assertRaisesRegex(GatewaySnapshotError, 'gateway_backup_operation_conflict'):
            merge_gateway_database(self.stage, database=self.target, operation=operation, deployment_id=OTHER_DEPLOYMENT)
        another_stage = self.root / 'backup-after-replacement'
        another_stage.mkdir()
        capture_gateway(another_stage, database=self.target, preferences=self.prefs,
                        deployment_id=DEPLOYMENT, include_pending=True)
        self.assertEqual(merge_gateway_database(another_stage, database=replacement,
                                               deployment_id=DEPLOYMENT)[OUTBOX_TABLE], 1)
        restored = NodeConfigOutbox(replacement)

        def acknowledge(node_id, payload):
            self.assertEqual((node_id, payload['operation_id'], payload['expected_revision']), (1, PENDING, 3))
            self.assertEqual(payload['configuration'], configuration)
            return dict(node_id=1, operation_id=PENDING, device_uid=DEVICE, revision=4,
                        credentials_complete=True, configuration_hash=public_configuration_hash(json.dumps(configuration)))

        self.assertEqual(restored.deliver_one(DEPLOYMENT, acknowledge)['state'], 'synced')
        self.assertIsNone(restored.deliver_one(DEPLOYMENT, acknowledge))
        self.assertEqual(restored.status(DEPLOYMENT, 1)['confirmed']['revision'], 4)
