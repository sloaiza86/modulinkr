"""Comprueba la recuperación de sustituciones con PostgreSQL temporal."""

import hashlib
import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from deploy.server import backup_restore


DEPLOYMENT = '010203040506'
SCHEMA = 'ml_' + DEPLOYMENT
ARCHIVED = 'aabbccddee01'
INTERMEDIATE = 'aabbccddee02'
CURRENT = 'aabbccddee03'
UNRELATED = 'aabbccddee04'
TAGS = {ARCHIVED: '0011223344556601', INTERMEDIATE: '0011223344556602',
        CURRENT: '0011223344556603', UNRELATED: '0011223344556604'}
FIRST_CUTOFF = 1735689700
SECOND_CUTOFF = 1735689800
LIVE = 'modulinkr'
CANDIDATE = 'ml_candidate'


class TemporaryPostgres(backup_restore.Postgres):
    def __init__(self, live, candidate):
        self.databases = {LIVE: live, CANDIDATE: candidate}

    def sql(self, database, sql):
        connection = self.databases[database]
        if sql.startswith('BEGIN;'):
            try:
                connection.execute_script(sql)
            except RuntimeError as error:
                connection.rollback()
                raise backup_restore.BackupError('server_backup_command_failed') from error
            return ''
        rows = connection.query(sql)['rows']
        return '\n'.join(row[0] if isinstance(row[0], str) else json.dumps(row[0]) for row in rows)


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),
                     'Se requiere PostgreSQL temporal en MODULINKR_TEST_PGLITE.')
class ServerReplacementRestoreTests(unittest.TestCase):
    def setUp(self):
        from server.consumer.tests.test_physical_ingest import Database, binary_catalog, identity_ingest

        self.consumer = identity_ingest
        self.binary_catalog = binary_catalog
        self.live = Database()
        self.addCleanup(self.live.close)
        self.candidate = Database()
        self.addCleanup(self.candidate.close)
        self.postgres = TemporaryPostgres(self.live, self.candidate)
        self.metrics = dict.fromkeys(('reg_ok', 'reg_synced', 'reg_bad', 'inserted', 'dup',
                                      'quarantined', 'materialized', 'msg_bad'), 0)
        for db in self.postgres.databases.values():
            db.query('SET SESSION AUTHORIZATION postgres')
            self.register(db, ARCHIVED)
            self.sample(db, ARCHIVED, 1, FIRST_CUTOFF - 10)
            self.revision(db, ARCHIVED, 1)

    @staticmethod
    def rows(db, sql, *params):
        return db.query(sql, params)['rows']

    def catalog(self, uid, origin, tag):
        return dict(schema_version='4.0', deployment_id=DEPLOYMENT, node_id=origin,
                    device_uid=uid, catalog_tag=tag or TAGS[uid], boot_id=1, name='Sensor',
                    reads=[dict(id='temp', name='Temperatura', unit='C', scale=1)])

    def register(self, db, uid, *, origin=1, tag=None, historical=False):
        self.consumer.register(db, origin, self.catalog(uid, origin, tag), self.metrics, historical=historical)

    def replace(self, db, uid, previous, cutoff, *, operation=None):
        operation = operation or f'{cutoff:016x}{uid}{previous[-4:]}'
        payload = dict(self.catalog(uid, 1, None), operation_id=operation, replaces_uid=previous,
                       identity_resolution='usb_configuration_replacement', writes=[], location=None, fw_version='0.0.96')
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                           allow_nan=False).encode()).hexdigest()
        self.assertTrue(self.consumer.apply_replacement_catalog(db, operation, payload, digest, self.metrics))
        self.rows(db, f'''UPDATE {SCHEMA}.identity_node_replacements
            SET cutoff_at=to_timestamp($1) + interval '123456 microseconds'
            WHERE operation_id=$2''', cutoff, operation)
        return operation, payload, digest

    def receipts(self, db):
        return self.rows(db, f'''SELECT operation_id,catalog_digest
                                 FROM {SCHEMA}.identity_node_replacements ORDER BY replacement_id''')

    def sample(self, db, uid, seq, ts, *, origin=1, tag=None):
        message = dict(origin=origin, device_uid=uid, boot_id=1, catalog_tag=tag or TAGS[uid],
                       seq=seq, ts=ts, v=[float(seq)])
        self.consumer.telemetry(db, 255, dict(deployment_id=DEPLOYMENT, samples=[message]), self.metrics)

    def revision(self, db, uid, revision):
        self.rows(db, '''INSERT INTO modulinkr_configuration.node_config_revisions
            (deployment_id,node_id,revision,device_uid,operation_id,schema_version,configuration_hash,
             configuration_redacted,configuration_encrypted,request_mac,credentials_complete)
            VALUES($1,1,$2,$3,$4,'3.8',$5,'{}'::jsonb,decode('00','hex'),decode($5,'hex'),true)''',
                  DEPLOYMENT, revision, uid, f'{revision:032x}', 'ab' * 32)

    def identity(self, db):
        nodes = self.rows(db, f'SELECT node_id,device_uid FROM {SCHEMA}.nodes ORDER BY node_id')
        cuts = self.rows(db, f'''SELECT retired_uid,replacement_uid,(cutoff_at AT TIME ZONE 'UTC')::text || '+00'
                                 FROM {SCHEMA}.identity_node_replacements ORDER BY replacement_id''')
        catalogs = self.rows(db, f'''SELECT device_uid,tag,channel_ids,catalog_json FROM {SCHEMA}.identity_catalogs
                                          ORDER BY device_uid,tag''')
        channels = self.rows(db, f'''SELECT channel_id,node_id,read_id,position,active_to::text
                                          FROM {SCHEMA}.channels ORDER BY channel_id''')
        return nodes, cuts, catalogs, channels

    def history(self, db):
        samples = self.rows(db, f'SELECT * FROM {SCHEMA}.samples ORDER BY sample_id')
        values = self.rows(db, f'SELECT * FROM {SCHEMA}.sample_values ORDER BY sample_id,channel_id')
        quarantine = self.rows(db, f'SELECT * FROM {SCHEMA}.quarantine ORDER BY quarantine_id')
        revisions = self.rows(db, 'SELECT * FROM modulinkr_configuration.node_config_revisions ORDER BY revision')
        return samples, values, quarantine, revisions

    def activate(self, db, enabled, operation, instant):
        result = self.rows(db, 'SELECT modulinkr_configuration.set_node_active($1,1,$2,$3,$4)',
                           DEPLOYMENT, ARCHIVED, operation, enabled)
        self.assertIsNotNone(result[0][0])
        self.rows(db, """UPDATE modulinkr_configuration.node_activation_changes
            SET changed_at=$1 WHERE operation_id=$2""", instant, operation)

    def test_preserves_activation_history_across_server_restore(self):
        history = self.history(self.candidate)
        self.activate(self.live, False, '1' * 32, FIRST_CUTOFF)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.identity(self.candidate)[0], [[1, None]])
        self.assertEqual(self.rows(self.candidate, f"""SELECT DISTINCT extract(epoch FROM active_to)::bigint
            FROM {SCHEMA}.channels"""), [[FIRST_CUTOFF]])
        self.activate(self.live, True, '2' * 32, FIRST_CUTOFF)
        for _ in range(2):
            self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.identity(self.candidate)[0], [[1, ARCHIVED]])
        self.assertEqual(self.rows(self.candidate, f"""SELECT count(*) FROM {SCHEMA}.channels
            WHERE active_to IS NULL"""), [[1]])
        self.assertEqual(self.rows(self.candidate, """SELECT operation_id,active,changed_at
            FROM modulinkr_configuration.node_activation_changes ORDER BY change_id"""),
            [['1' * 32, False, FIRST_CUTOFF], ['2' * 32, True, FIRST_CUTOFF]])
        self.assertEqual(self.history(self.candidate), history)

    def test_failing_second_activation_does_not_apply_the_first(self):
        self.activate(self.live, False, '1' * 32, FIRST_CUTOFF)
        self.activate(self.live, True, '2' * 32, SECOND_CUTOFF)
        self.rows(self.candidate, f"DELETE FROM {SCHEMA}.node_location_configs")
        before = self.identity(self.candidate)
        with self.assertRaises(backup_restore.BackupError):
            self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.identity(self.candidate), before)
        self.assertEqual(self.postgres.activation_history(CANDIDATE), {})

    def test_diverging_activation_history_stops_restore(self):
        self.activate(self.live, False, '1' * 32, FIRST_CUTOFF)
        self.activate(self.candidate, False, '2' * 32, FIRST_CUTOFF)
        before = self.identity(self.candidate)
        with self.assertRaisesRegex(backup_restore.BackupError, 'server_backup_identity_history_conflict'):
            self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.identity(self.candidate), before)

    def test_preserves_two_exact_cuts_and_remaps_new_channels_without_importing_history(self):
        self.register(self.candidate, UNRELATED, origin=2)
        self.sample(self.candidate, UNRELATED, 2, FIRST_CUTOFF - 9, origin=2)
        self.sample(self.candidate, INTERMEDIATE, 3, FIRST_CUTOFF + 5)
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.sample(self.live, INTERMEDIATE, 4, FIRST_CUTOFF + 10)
        self.revision(self.live, INTERMEDIATE, 2)
        self.replace(self.live, CURRENT, INTERMEDIATE, SECOND_CUTOFF)
        self.sample(self.live, CURRENT, 5, SECOND_CUTOFF + 10)
        self.revision(self.live, CURRENT, 3)
        original_history = self.history(self.candidate)
        original_nodes, _, original_catalogs, _ = self.identity(self.candidate)
        live_nodes, live_cuts, live_catalogs, _ = self.identity(self.live)
        original_channels = {row[0]: row[2][0] for row in original_catalogs}
        live_channels = {row[0]: row[2][0] for row in live_catalogs}
        self.assertEqual(original_channels[UNRELATED], live_channels[INTERMEDIATE])
        self.assertEqual(live_nodes, [[1, CURRENT]])
        self.assertEqual(len(original_history[2]), 1)

        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        restored_nodes, restored_cuts, restored_catalogs, _ = self.identity(self.candidate)
        self.assertEqual(restored_nodes, [[1, CURRENT], original_nodes[1]])
        self.assertEqual(restored_cuts, live_cuts)
        self.assertEqual(self.receipts(self.candidate), self.receipts(self.live))
        self.assertTrue(all(operation and digest for operation, digest in self.receipts(self.candidate)))
        self.assertEqual([row[2] for row in restored_cuts],
                         ['2025-01-01 00:01:40.123456+00', '2025-01-01 00:03:20.123456+00'])
        self.assertEqual(self.history(self.candidate), original_history)
        restored_channels = {row[0]: row[2][0] for row in restored_catalogs}
        self.assertEqual(restored_channels[ARCHIVED], original_channels[ARCHIVED])
        self.assertEqual(restored_channels[UNRELATED], original_channels[UNRELATED])
        self.assertNotEqual(restored_channels[INTERMEDIATE], live_channels[INTERMEDIATE])
        self.assertEqual(len(set(restored_channels.values())), 4)
        self.assertEqual(self.rows(self.candidate, f'''SELECT channel_id FROM {SCHEMA}.channels
                            WHERE node_id=1 AND active_to IS NULL'''), [[restored_channels[CURRENT]]])
        self.assertEqual(self.rows(self.candidate, f'''SELECT device_uid,catalog_tag FROM {SCHEMA}.node_location_configs
                            WHERE device_uid=$1''', CURRENT), [[CURRENT, TAGS[CURRENT]]])
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.identity(self.candidate)[1], live_cuts)
        self.assertEqual(self.history(self.candidate), original_history)

        for uid, seq, timestamp in ((ARCHIVED, 7, FIRST_CUTOFF),
                                    (ARCHIVED, 7, FIRST_CUTOFF),
                                    (ARCHIVED, 8, FIRST_CUTOFF + 1),
                                    (INTERMEDIATE, 9, SECOND_CUTOFF),
                                    (INTERMEDIATE, 10, SECOND_CUTOFF + 1),
                                    (CURRENT, 11, SECOND_CUTOFF + 1)):
            self.sample(self.candidate, uid, seq, timestamp)
        stored = self.rows(self.candidate, f'''SELECT s.seq,s.device_uid,v.channel_id FROM {SCHEMA}.samples s
                           JOIN {SCHEMA}.sample_values v USING(sample_id) WHERE s.seq>=7 ORDER BY s.seq''')
        self.assertEqual(stored, [[7, ARCHIVED, restored_channels[ARCHIVED]],
                                  [9, INTERMEDIATE, restored_channels[INTERMEDIATE]],
                                  [11, CURRENT, restored_channels[CURRENT]]])
        self.assertEqual(self.metrics['dup'], 1)

    def test_rejects_divergent_replacement_before_mutating_candidate(self):
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.replace(self.candidate, UNRELATED, ARCHIVED, FIRST_CUTOFF)
        original = self.identity(self.candidate), self.history(self.candidate)
        with self.assertRaisesRegex(backup_restore.BackupError, 'server_backup_identity_history_conflict'):
            self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual((self.identity(self.candidate), self.history(self.candidate)), original)

    def test_receipt_reconstruction_in_upgraded_archive_remains_idempotent(self):
        for db in self.postgres.databases.values():
            operation, payload, digest = self.replace(db, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.candidate.execute_script(f'''ALTER TABLE {SCHEMA}.identity_node_replacements
            DROP COLUMN operation_id, DROP COLUMN catalog_digest;''')
        migrations = Path(__file__).resolve().parents[3] / 'server/db/migrations'
        self.candidate.execute_script((migrations / '018_replacement_catalog_receipts.sql').read_text())
        self.assertEqual(self.receipts(self.candidate), [[None, None]])
        self.replace(self.live, CURRENT, INTERMEDIATE, SECOND_CUTOFF)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.receipts(self.candidate), self.receipts(self.live))
        identity = self.identity(self.candidate)
        self.assertTrue(self.consumer.apply_replacement_catalog(self.candidate, operation, payload, digest, self.metrics))
        self.assertEqual(self.identity(self.candidate), identity)

    def test_legacy_live_cut_does_not_remove_archived_receipt_or_prevent_projection(self):
        for db in self.postgres.databases.values():
            operation, _, digest = self.replace(db, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.replace(self.live, CURRENT, INTERMEDIATE, SECOND_CUTOFF)
        self.live.execute_script(f'''ALTER TABLE {SCHEMA}.identity_node_replacements
            DROP COLUMN operation_id, DROP COLUMN catalog_digest;''')
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.receipts(self.candidate), [[operation, digest], [None, None]])
        self.assertEqual(self.identity(self.candidate)[0], [[1, CURRENT]])

    def test_first_receipt_for_an_archived_cut_materializes_snapshot_quarantine(self):
        for db in self.postgres.databases.values():
            operation, payload, digest = self.replace(db, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
            self.rows(db, f'''UPDATE {SCHEMA}.identity_node_replacements
                SET operation_id=NULL,catalog_digest=NULL''')
        self.register(self.candidate, UNRELATED)
        self.sample(self.candidate, INTERMEDIATE, 2, FIRST_CUTOFF + 1)
        quarantine = f'SELECT reason,received_at::text FROM {SCHEMA}.quarantine WHERE seq=2'
        original_quarantine = self.rows(self.candidate, quarantine)
        self.assertEqual(original_quarantine[0][0], 'identity_conflict')
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.receipts(self.candidate), [[None, None]])
        self.assertEqual(self.rows(self.candidate, quarantine), original_quarantine)
        identity = self.identity(self.candidate)
        samples = f'SELECT device_uid,received_at::text FROM {SCHEMA}.samples WHERE seq=2'
        for _ in range(2):
            self.assertTrue(self.consumer.apply_replacement_catalog(self.candidate, operation, payload, digest, self.metrics))
            self.assertEqual(self.receipts(self.candidate), [[operation, digest]])
            self.assertEqual(self.rows(self.candidate, samples), [[INTERMEDIATE, original_quarantine[0][1]]])
            self.assertEqual(self.rows(self.candidate, quarantine), [])
            self.assertEqual(self.identity(self.candidate), identity)

    def test_receipt_is_preserved_when_both_servers_have_the_same_history(self):
        for db in self.postgres.databases.values():
            operation, _, digest = self.replace(db, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.rows(self.candidate, f'UPDATE {SCHEMA}.identity_node_replacements SET operation_id=NULL,catalog_digest=NULL')
        original = self.identity(self.candidate), self.history(self.candidate)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.receipts(self.candidate), [[operation, digest]])
        self.assertEqual((self.identity(self.candidate), self.history(self.candidate)), original)

    def test_conflicting_receipts_for_the_same_cut_reject_restore(self):
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.replace(self.candidate, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF, operation='e' * 32)
        original = self.receipts(self.candidate), self.identity(self.candidate)
        with self.assertRaisesRegex(backup_restore.BackupError, 'server_backup_identity_history_conflict'):
            self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual((self.receipts(self.candidate), self.identity(self.candidate)), original)

    def test_a_resolved_conflict_from_the_copy_does_not_block_the_confirmed_replacement(self):
        for db in self.postgres.databases.values():
            self.register(db, UNRELATED)
            self.assertEqual(self.rows(db, f'SELECT kind FROM {SCHEMA}.identity_incidents'), [['node_conflict']])
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.rows(self.candidate, f'SELECT kind FROM {SCHEMA}.identity_incidents'), [])
        self.sample(self.candidate, INTERMEDIATE, 2, FIRST_CUTOFF + 1)
        self.assertEqual(self.rows(self.candidate, f'SELECT device_uid FROM {SCHEMA}.samples WHERE seq=2'),
                         [[INTERMEDIATE]])

    def test_a_live_conflict_still_blocks_data_from_the_replacement(self):
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.register(self.live, UNRELATED)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        query = f'SELECT kind, detail, created_at::text FROM {SCHEMA}.identity_incidents'
        self.assertEqual(self.rows(self.candidate, query), self.rows(self.live, query))
        self.sample(self.candidate, INTERMEDIATE, 2, FIRST_CUTOFF + 1)
        self.assertEqual(self.rows(self.candidate, f'SELECT reason FROM {SCHEMA}.quarantine WHERE seq=2'),
                         [['identity_conflict']])

    def test_a_live_conflict_is_preserved_when_the_replacement_precedes_the_copy(self):
        for db in self.postgres.databases.values():
            self.replace(db, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.register(self.live, UNRELATED)
        original_identity = self.identity(self.candidate)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.identity(self.candidate), original_identity)
        self.sample(self.candidate, INTERMEDIATE, 2, FIRST_CUTOFF + 1)
        self.assertEqual(self.rows(self.candidate, f'SELECT reason FROM {SCHEMA}.quarantine WHERE seq=2'),
                         [['identity_conflict']])

    def test_archive_replay_materializes_a_sample_already_quarantined_in_the_copy(self):
        delayed_tag = '001122334455660a'
        for db in self.postgres.databases.values():
            self.sample(db, ARCHIVED, 2, FIRST_CUTOFF - 1, tag=delayed_tag)
            self.assertEqual(self.rows(db, f'SELECT reason FROM {SCHEMA}.quarantine'), [['no_channels']])
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.register(self.live, ARCHIVED, tag=delayed_tag, historical=True)
        self.assertEqual(self.rows(self.live, f'SELECT count(*) FROM {SCHEMA}.samples WHERE seq=2'), [[1]])
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.rows(self.candidate, f'SELECT count(*) FROM {SCHEMA}.samples WHERE seq=2'), [[0]])
        for _ in range(2):
            self.register(self.candidate, ARCHIVED, tag=delayed_tag, historical=True)
        self.assertEqual(self.rows(self.candidate, f'SELECT count(*) FROM {SCHEMA}.samples WHERE seq=2'), [[1]])
        self.assertEqual(self.rows(self.candidate, f'SELECT count(*) FROM {SCHEMA}.quarantine WHERE seq=2'), [[0]])

    def test_active_catalog_materializes_a_sample_already_quarantined_in_the_copy(self):
        samples = f'SELECT device_uid FROM {SCHEMA}.samples WHERE seq=2'
        quarantine = f'SELECT reason FROM {SCHEMA}.quarantine WHERE seq=2'
        for db in self.postgres.databases.values():
            self.sample(db, INTERMEDIATE, 2, FIRST_CUTOFF + 1)
            self.assertEqual(self.rows(db, quarantine), [['no_channels']])
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.assertEqual(self.rows(self.live, samples), [[INTERMEDIATE]])
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual(self.rows(self.candidate, samples), [])
        self.assertEqual(self.rows(self.candidate, quarantine), [['no_channels']])
        for _ in range(2):
            self.register(self.candidate, INTERMEDIATE)
        self.assertEqual(self.rows(self.candidate, samples), [[INTERMEDIATE]])
        self.assertEqual(self.rows(self.candidate, quarantine), [])

    def test_confirmed_replacement_replay_rechecks_snapshot_quarantine_and_preserves_cutoffs(self):
        from server.consumer.consumer_service import Consumer, STATS_KEYS

        received = '2025-01-05 13:15:23.987654+00'
        before_cut = dict(origin=1, device_uid=INTERMEDIATE, boot_id=1, catalog_tag=TAGS[INTERMEDIATE],
                          seq=2, ts=FIRST_CUTOFF + 1, v=[17.5], st=[3])
        after_cut = dict(before_cut, seq=3, ts=SECOND_CUTOFF + 1)
        self.consumer.telemetry(self.candidate, 255, dict(deployment_id=DEPLOYMENT, samples=[before_cut, after_cut]),
                                self.metrics)
        self.rows(self.candidate, f'UPDATE {SCHEMA}.quarantine SET received_at=$1::timestamptz', received)
        operation, payload, digest = self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        self.replace(self.live, CURRENT, INTERMEDIATE, SECOND_CUTOFF)
        self.register(self.live, UNRELATED)
        self.postgres.preserve_replacements(LIVE, CANDIDATE)
        original_identity, original_receipts = self.identity(self.candidate), self.receipts(self.candidate)
        quarantine = f'SELECT seq,reason,received_at::text FROM {SCHEMA}.quarantine ORDER BY seq'
        samples = f'''SELECT s.seq,s.device_uid,s.source,s.received_at::text,s.read_statuses,v.value
            FROM {SCHEMA}.samples s JOIN {SCHEMA}.sample_values v USING(sample_id)
            WHERE s.seq>1 ORDER BY s.seq'''
        consumer = Consumer.__new__(Consumer)
        consumer.db = self.candidate
        consumer.deployment = DEPLOYMENT
        consumer.authentication = 'client_certificate'
        consumer.stats = dict.fromkeys(STATS_KEYS, 0)
        consumer.status = Mock()
        client = Mock()
        client.publish.return_value.rc = 0
        base = f'modulinkr/v2/{DEPLOYMENT}/255'
        content = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
        message = SimpleNamespace(topic=f'{base}/replacement-catalog/{operation}', qos=1,
                                  retain=False, mid=1, payload=content + b' ')
        consumer._on_message(client, None, message)
        client.publish.assert_not_called()
        message.payload = content
        consumer._on_message(client, None, message)
        client.publish.assert_called_once()
        self.assertEqual(self.rows(self.candidate, samples), [])
        self.assertEqual(self.rows(self.candidate, quarantine),
                         [[2, 'no_channels', received], [3, 'no_channels', received]])
        self.assertEqual(self.rows(self.candidate, f'SELECT kind FROM {SCHEMA}.identity_incidents'),
                         [['node_conflict']])

        self.rows(self.candidate, f'DELETE FROM {SCHEMA}.identity_incidents WHERE kind=$1', 'node_conflict')
        for _ in range(2):
            consumer._on_message(client, None, message)
        self.assertEqual(client.publish.call_count, 3)
        for sent in client.publish.call_args_list:
            self.assertEqual(sent.args[0], f'{base}/replacement-catalog-receipt/{operation}')
            self.assertEqual(json.loads(sent.args[1])['digest'], digest)
        self.assertEqual(self.rows(self.candidate, samples), [[2, INTERMEDIATE, 'lora', received, [3], 17.5]])
        self.assertEqual(self.rows(self.candidate, quarantine), [[3, 'no_channels', received]])
        self.assertEqual((self.identity(self.candidate), self.receipts(self.candidate)),
                         (original_identity, original_receipts))

    def test_rejects_a_later_number_assignment_before_mutating_candidate(self):
        self.replace(self.live, INTERMEDIATE, ARCHIVED, FIRST_CUTOFF)
        data = self.binary_catalog(7)
        envelope = dict(schema_version='4.0', deployment_id=DEPLOYMENT, node_id=7,
                        device_uid=INTERMEDIATE, boot_id=2, catalog_tag=hashlib.sha256(data).hexdigest()[:16])
        parsed = self.consumer.parse_binary_catalog(data, envelope)
        assignment = {key: parsed[key] for key in self.consumer.ASSIGNMENT_CATALOG_FIELDS}
        assignment.update(previous_origin=1, operation_id='7' * 32)
        self.assertTrue(self.consumer.apply_assignment(self.live, INTERMEDIATE, assignment, self.metrics))
        original = self.identity(self.candidate), self.history(self.candidate)
        with self.assertRaisesRegex(backup_restore.BackupError, 'server_backup_identity_history_conflict'):
            self.postgres.preserve_replacements(LIVE, CANDIDATE)
        self.assertEqual((self.identity(self.candidate), self.history(self.candidate)), original)
