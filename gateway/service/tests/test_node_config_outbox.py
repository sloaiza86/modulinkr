from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mesh_config import public_configuration_hash
from node_config_outbox import (
    OUTBOX_TABLE, NodeConfigOutbox, OutboxDeliveryError, OutboxError, ensure_schema, export_backup_key,
    has_pending_backup, install_backup_key, read_backup_key, verify_backup_pending,
)


SCOPE = 'ab01ab02ab03'
OTHER_SCOPE = 'ab11ab12ab13'
DEVICE = 'ab21ab22ab23'
OTHER_DEVICE = 'ab31ab32ab33'


def receipt(node_id, body):
    return dict(node_id=node_id, revision=body['expected_revision'] + 1, device_uid=body['device_uid'],
                operation_id=body['operation_id'], credentials_complete=body['credentials_complete'],
                configuration_hash=public_configuration_hash(json.dumps(body['configuration'])))


class TestNodeConfigOutbox(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.db = Path(self.temporary.name) / 'buffer.db'
        self.now = 42
        self.outbox = NodeConfigOutbox(self.db, clock=lambda: self.now)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('PRAGMA journal_mode=WAL')
            ensure_schema(conn)

    def enqueue(self, number, *, scope=SCOPE, node_id=1, device=DEVICE, name='Sensor', **kwargs):
        return self.outbox.enqueue(
            scope, node_id, device,
            {'node': {'id': node_id, 'deployment_id': scope, 'device_uid': device, 'name': name},
             'transport': {'nbiot': {'apn_pass': 'fixture-only-secret-marker'}}},
            credentials_complete=True, operation_id=f'{number:032x}', **kwargs)

    def test_idle_poll_does_not_need_the_writer_lock(self):
        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            self.assertIsNone(self.outbox.deliver_one(SCOPE, self.fail))

    def test_restarts_after_server_commits_and_response_is_lost(self):
        first = self.enqueue(1)
        second = self.enqueue(2, name='Nuevo nombre')
        sent = []

        def send_then_disconnect(node_id, body):
            sent.append((node_id, body))
            raise OutboxDeliveryError(503, 'fixture-only-secret-marker')

        result = self.outbox.deliver_one(SCOPE, send_then_disconnect)
        self.assertEqual(result['state'], 'retrying')
        self.assertNotIn('fixture-only-secret-marker', str(result))
        self.assertIsNone(self.outbox.deliver_one(SCOPE, receipt))
        self.outbox = NodeConfigOutbox(self.db, clock=lambda: self.now)
        self.now += 60

        def retry(node_id, body):
            sent.append((node_id, body))
            return receipt(node_id, body)

        self.assertEqual(self.outbox.deliver_one(SCOPE, retry)['operation_id'], first)
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(self.outbox.deliver_one(SCOPE, retry)['operation_id'], second)
        self.assertEqual([body['expected_revision'] for _, body in sent], [0, 0, 1])
        self.assertEqual(self.outbox.status(SCOPE, 1)['confirmed']['revision'], 2)
        self.assertIsNone(self.outbox.status(SCOPE, 1)['pending'])

    def enqueue_adoption_after_restoring_server(self):
        for number in (1, 2):
            self.enqueue(number)
            self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['state'], 'synced')
        previous = self.outbox.status(SCOPE, 1)['confirmed']
        reference = dict(revision=1, device_uid=DEVICE, operation_id='a' * 32, configuration_hash='b' * 64)
        operation = self.enqueue(3, expected_revision=1, expected_backup=reference, source_operation_id='c' * 32)
        return previous, operation

    def test_explicit_adoption_replaces_the_local_head_at_the_same_revision_when_current(self):
        previous, operation = self.enqueue_adoption_after_restoring_server()
        events = []
        saved = None

        def send(node_id, payload):
            nonlocal saved
            events.append(('POST', node_id))
            saved = receipt(node_id, payload)
            return saved

        def read_revision(node_id, revision):
            events.append(('GET', node_id, revision))
            self.assertIsNotNone(saved)
            return saved

        result = self.outbox.deliver_one(SCOPE, send, read_revision=read_revision)
        self.assertEqual(events, [('POST', 1), ('GET', 1, None)])
        self.assertEqual((result['state'], result['operation_id']), ('synced', operation))
        state = self.outbox.status(SCOPE, 1)
        self.assertEqual(state['confirmed']['revision'], previous['revision'])
        self.assertEqual(state['confirmed']['operation_id'], operation)
        self.assertEqual(state['confirmed']['configuration_hash'], saved['configuration_hash'])
        self.assertEqual(state['confirmed']['configuration_hash'], previous['configuration_hash'])
        self.assertIsNone(state['pending'])

    def test_explicit_adoption_retries_the_same_post_when_the_current_head_check_fails(self):
        previous, operation = self.enqueue_adoption_after_restoring_server()
        posts, reads = [], []
        saved = None

        def send(node_id, payload):
            nonlocal saved
            posts.append((node_id, payload))
            saved = receipt(node_id, payload)
            return saved

        def read_revision(node_id, revision):
            reads.append((node_id, revision))
            if len(reads) == 1:
                raise OutboxDeliveryError(503, 'node_configuration_delivery_unavailable')
            return saved

        result = self.outbox.deliver_one(SCOPE, send, read_revision=read_revision)
        self.assertEqual(result['state'], 'retrying')
        self.assertEqual(self.outbox.status(SCOPE, 1)['confirmed'], previous)
        with closing(sqlite3.connect(self.db)) as conn:
            encrypted = conn.execute(f'SELECT encrypted FROM {OUTBOX_TABLE} WHERE operation_id=?',
                                     (operation,)).fetchone()[0]
        self.assertIsInstance(encrypted, bytes)

        self.outbox = NodeConfigOutbox(self.db, clock=lambda: self.now)
        self.now += 60
        result = self.outbox.deliver_one(SCOPE, send, read_revision=read_revision)
        self.assertEqual(reads, [(1, None), (1, None)])
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0], posts[1])
        self.assertEqual((result['state'], result['operation_id']), ('synced', operation))
        self.assertEqual(self.outbox.status(SCOPE, 1)['confirmed']['operation_id'], operation)

    def test_historical_adoption_receipt_does_not_replace_the_local_head(self):
        previous, operation = self.enqueue_adoption_after_restoring_server()
        reads = []
        current = {**previous, 'node_id': 1, 'revision': previous['revision'] + 1, 'operation_id': 'd' * 32}

        def read_revision(node_id, revision):
            reads.append((node_id, revision))
            return current

        result = self.outbox.deliver_one(SCOPE, receipt, read_revision=read_revision)
        self.assertEqual(reads, [(1, None)])
        self.assertEqual((result['state'], result['operation_id']), ('synced', operation))
        state = self.outbox.status(SCOPE, 1)
        self.assertEqual(state['confirmed'], previous)
        self.assertIsNone(state['pending'])

    def test_encrypts_pending_configuration_and_retains_operation_receipt(self):
        operation = self.enqueue(1)
        with closing(sqlite3.connect(self.db)) as conn:
            body = conn.execute('SELECT encrypted FROM node_config_outbox').fetchone()[0]
        self.assertNotIn(b'fixture-only-secret-marker', body)
        for file in self.db.parent.glob('buffer.db*'):
            self.assertNotIn(b'fixture-only-secret-marker', file.read_bytes())
        self.assertEqual(self.outbox.key_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.outbox.key_path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['state'], 'synced')
        self.assertEqual(self.enqueue(1), operation)
        self.assertIsNone(self.outbox.deliver_one(SCOPE, receipt))
        with self.assertRaisesRegex(OutboxError, '^node_configuration_operation_conflict$'):
            self.enqueue(1, name='Otro contenido')
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertIsNone(conn.execute('SELECT encrypted FROM node_config_outbox').fetchone()[0])

    def test_usb_recapture_reuses_base_of_latest_confirmed_operation_after_restore(self):
        confirmed = self.enqueue(1)
        requests = []

        def server(node_id, body):
            requests.append((node_id, body))
            return receipt(node_id, body)

        self.assertEqual(self.outbox.deliver_one(SCOPE, server)['state'], 'synced')
        # La copia conserva la última revisión confirmada y omite los envíos ya resueltos.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(f"DELETE FROM {OUTBOX_TABLE} WHERE state='synced'")
        self.assertEqual(self.enqueue(1), confirmed)
        subsequent = self.enqueue(2, name='Nuevo nombre')

        self.assertEqual(self.outbox.deliver_one(SCOPE, server)['operation_id'], confirmed)
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(self.outbox.deliver_one(SCOPE, server)['operation_id'], subsequent)
        self.assertEqual([body['expected_revision'] for _, body in requests], [0, 0, 1])
        self.assertEqual(self.outbox.status(SCOPE, 1)['confirmed']['revision'], 2)

    def test_conflict_blocks_only_this_node_and_never_adopts_remote_revision(self):
        first = self.enqueue(1)
        second = self.enqueue(2)
        other_node = self.enqueue(3, node_id=2)
        other_scope = self.enqueue(1, scope=OTHER_SCOPE)
        calls = []

        def server(node_id, body):
            calls.append((node_id, body['expected_revision']))
            if node_id == 1:
                raise OutboxDeliveryError(409, 'node_configuration_revision_conflict')
            return receipt(node_id, body)

        self.assertEqual(self.outbox.deliver_one(SCOPE, server)['state'], 'conflict')
        self.assertEqual(self.outbox.deliver_one(SCOPE, server)['operation_id'], other_node)
        self.assertIsNone(self.outbox.deliver_one(SCOPE, server))
        self.assertEqual(self.outbox.deliver_one(OTHER_SCOPE, receipt)['operation_id'], other_scope)
        pending = self.outbox.status(SCOPE, 1)['pending']
        self.assertEqual(pending['pending_count'], 2)
        self.assertEqual(pending['code'], 'node_configuration_revision_conflict')
        self.assertFalse(self.outbox.dismiss_conflict(SCOPE, 1, second))
        self.assertTrue(self.outbox.dismiss_conflict(SCOPE, 1, first))
        self.assertEqual(self.outbox.deliver_one(SCOPE, server)['operation_id'], second)
        self.assertEqual(calls, [(1, 0), (2, 0), (1, 0)])

    def test_requires_revision_and_previous_uid_for_replacement(self):
        with self.assertRaisesRegex(OutboxError, '^node_configuration_invalid$'):
            self.enqueue(1, device=OTHER_DEVICE, previous_device_uid=DEVICE)
        operation = self.enqueue(1, device=OTHER_DEVICE, previous_device_uid=DEVICE, expected_revision=8)

        def server(node_id, body):
            self.assertEqual(body['previous_device_uid'], DEVICE)
            self.assertEqual(body['expected_revision'], 8)
            return receipt(node_id, body)

        outcome = self.outbox.deliver_one(SCOPE, server)
        self.assertEqual((outcome['state'], outcome['operation_id']), ('synced', operation))
        self.assertEqual(self.outbox.status(SCOPE, 1)['confirmed']['device_uid'], OTHER_DEVICE)

    def test_recoverable_key_failures_and_unconfirmed_receipt(self):
        self.enqueue(1)
        key = self.outbox.key_path
        saved = key.rename(key.with_name('temporarily-unavailable'))
        with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_key_unavailable$'):
            self.enqueue(2)
        self.assertFalse(key.exists())
        unavailable = self.outbox.deliver_one(SCOPE, lambda *_: self.fail('No debe entregar sin clave'))
        self.assertEqual(unavailable['code'], 'node_configuration_queue_key_unavailable')
        saved.rename(key)
        self.now += 60
        outcome = self.outbox.deliver_one(SCOPE, lambda node_id, body: dict(receipt(node_id, body), revision=50))
        self.assertEqual(outcome['code'], 'node_configuration_receipt_invalid')
        self.assertIsNone(self.outbox.status(SCOPE, 1)['confirmed'])
        self.now += 60
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['state'], 'synced')

    def test_receipt_must_match_public_configuration_and_preserve_confirmed_credentials(self):
        operation = self.enqueue(1)
        for mismatch in ({'configuration_hash': 'a' * 64}, {'credentials_complete': False}):
            with self.subTest(mismatch=mismatch):
                result = self.outbox.deliver_one(SCOPE, lambda node, body: {**receipt(node, body), **mismatch})
                self.assertEqual((result['state'], result['code']), ('retrying', 'node_configuration_receipt_invalid'))
                self.assertIsNone(self.outbox.status(SCOPE, 1)['confirmed'])
                with closing(sqlite3.connect(self.db)) as conn:
                    retained = conn.execute(f'SELECT encrypted FROM {OUTBOX_TABLE} WHERE operation_id=?',
                                            (operation,)).fetchone()[0]
                self.assertIsInstance(retained, bytes)
                self.now += 60
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['state'], 'synced')
        self.assertIsNone(self.outbox.deliver_one(SCOPE, receipt))
        self.assertEqual(self.outbox.status(SCOPE, 1)['confirmed']['operation_id'], operation)

    def test_expired_lease_and_parallel_delivery(self):
        first = self.enqueue(1)
        self.enqueue(2)
        other = self.enqueue(3, node_id=2)
        worker = NodeConfigOutbox(self.db, clock=lambda: self.now)

        def interrupted(node_id, body):
            self.assertEqual(worker.deliver_one(SCOPE, receipt)['operation_id'], other)
            self.assertIsNone(worker.deliver_one(SCOPE, receipt))
            raise RuntimeError('worker interrupted')

        # La terminación del proceso deja la concesión en SQLite hasta su vencimiento.
        with self.assertRaisesRegex(RuntimeError, 'worker interrupted'):
            self.outbox.deliver_one(SCOPE, interrupted)
        self.assertIsNone(worker.deliver_one(SCOPE, receipt))
        self.now += 61
        self.assertEqual(worker.deliver_one(SCOPE, receipt)['operation_id'], first)

    def test_terminal_failure_keeps_status_until_operator_discards(self):
        first = self.enqueue(1)
        second = self.enqueue(2)

        def reject(node_id, body):
            raise OutboxDeliveryError(422, 'node_configuration_invalid')

        self.assertEqual(self.outbox.deliver_one(SCOPE, reject)['state'], 'failed')
        self.assertIsNone(self.outbox.deliver_one(SCOPE, receipt))
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            self.assertTrue(self.outbox.dismiss_conflict(SCOPE, 1, first, conn=conn))
            conn.rollback()
        self.assertEqual(self.outbox.status(SCOPE, 1)['pending']['operation_id'], first)
        self.assertTrue(self.outbox.dismiss_conflict(SCOPE, 1, first))
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['operation_id'], second)

    def test_key_preparation_failure_leaves_no_pending_row_or_temp_file(self):
        with patch('node_config_outbox.os.link', side_effect=OSError('fixture-only-secret-marker')):
            with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_key_unavailable$'):
                self.enqueue(1)
        self.assertEqual(list(self.outbox.key_path.parent.iterdir()), [])
        self.assertIsNone(self.outbox.status(SCOPE, 1)['pending'])
        self.enqueue(1)
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['state'], 'synced')

    def test_busy_database_preserves_record_and_caller_transaction_rolls_back(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            self.enqueue(1, conn=conn)
            with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_unavailable$'):
                self.enqueue(2)
            conn.rollback()
        self.assertIsNone(self.outbox.status(SCOPE, 1)['pending'])
        operation = self.enqueue(1)
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['operation_id'], operation)

    def test_backup_copies_only_unsettled_revisions_in_the_requested_scope(self):
        with closing(sqlite3.connect(':memory:')) as empty:
            self.assertFalse(has_pending_backup(empty, SCOPE))
            self.assertIsNone(empty.execute('SELECT name FROM sqlite_schema').fetchone())
        self.enqueue(1)
        self.enqueue(2, scope=OTHER_SCOPE)
        self.assertEqual(self.outbox.deliver_one(SCOPE, receipt)['state'], 'synced')
        operation = self.enqueue(3)

        def terminal(*_args):
            raise OutboxDeliveryError(422, 'node_configuration_invalid')

        self.assertEqual(self.outbox.deliver_one(SCOPE, terminal)['state'], 'failed')
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertTrue(has_pending_backup(conn, SCOPE))
        self.assertTrue(self.outbox.dismiss_conflict(SCOPE, 1, operation))
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertFalse(has_pending_backup(conn, SCOPE))
            self.assertTrue(has_pending_backup(conn, OTHER_SCOPE))

    def test_backup_validates_body_hmac_and_safe_fields_before_import(self):
        self.enqueue(1, expected_revision=3)
        self.outbox.enqueue(SCOPE, 2, DEVICE, {'node': {'id': 2, 'deployment_id': SCOPE}},
                            credentials_complete=True, operation_id='2' * 32)
        self.outbox._claim(SCOPE)
        self.outbox._claim(SCOPE)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(f'SELECT * FROM {OUTBOX_TABLE} ORDER BY id').fetchall()
        key = read_backup_key(self.outbox.key_path)
        verify_backup_pending(iter(rows), SCOPE, key)
        self.assertEqual(rows[1]['expected_revision'], 0)
        reset = dict(rows[1], state='pending', lease_token=None, next_at=0)
        verify_backup_pending([reset], SCOPE, key)
        mutated = [dict(rows[0], **fields) for fields in (
            {'scope': OTHER_SCOPE}, {'node_id': 2}, {'id': 0}, {'device_uid': OTHER_DEVICE},
            {'operation_id': 'a' * 32}, {'request_mac': bytes(32)},
            {'encrypted': rows[0]['encrypted'][:-1] + bytes([rows[0]['encrypted'][-1] ^ 1])},
            {'expected_revision': 4}, {'state': 'synced'}, {'state': 'discarded'}, {'lease_token': None},
            {'next_at': float('inf')}, {'attempts': 0}, {'code': 'fixture-only-secret-marker'},
        )]
        for row in mutated:
            with self.subTest(fields={field for field in row if row[field] != rows[0][field]}):
                with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_unreadable$'):
                    verify_backup_pending([row], SCOPE, key)
        with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_unreadable$'):
            verify_backup_pending([rows[0], rows[0]], SCOPE, key)
        with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_unreadable$'):
            verify_backup_pending(rows, SCOPE, bytes(32))

    def test_backup_preserves_an_explicit_adoption_reference(self):
        reference = dict(revision=3, device_uid=DEVICE, operation_id='a' * 32, configuration_hash='b' * 64)
        source = 'c' * 32
        operation = self.enqueue(1, expected_revision=3, expected_backup=reference, source_operation_id=source)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(f'SELECT * FROM {OUTBOX_TABLE}').fetchone()
        key = read_backup_key(self.outbox.key_path)
        verify_backup_pending([row], SCOPE, key)
        self.assertEqual(self.outbox.adoption_source(SCOPE, 1, operation, row['encrypted']), source)

        def send(node_id, payload):
            self.assertEqual(payload['expected_backup'], reference)
            self.assertNotIn('source_operation_id', payload)
            return receipt(node_id, payload)

        self.assertEqual(self.outbox.deliver_one(SCOPE, send)['state'], 'synced')

    def test_backup_key_is_private_and_never_overwrites_a_different_destination_key(self):
        self.enqueue(1)
        root = self.db.parent
        stage = root / 'stage'
        stage.mkdir(mode=0o700)
        exported = stage / 'key'
        export_backup_key(self.db, exported)
        key = read_backup_key(exported)
        self.assertEqual(key, read_backup_key(self.outbox.key_path))
        self.assertEqual(exported.stat().st_mode & 0o777, 0o600)
        link = stage / 'link'
        link.symlink_to(exported)
        with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_key_unavailable$'):
            read_backup_key(link)
        exported.chmod(0o644)
        with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_key_unavailable$'):
            read_backup_key(exported)
        exported.chmod(0o600)
        with closing(sqlite3.connect(self.db)) as conn:
            with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_transaction_required$'):
                install_backup_key(self.db, key, conn)
            conn.execute('BEGIN IMMEDIATE')
            install_backup_key(self.db, key, conn)
            with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_key_conflict$'):
                install_backup_key(self.db, b'\x11' * 32, conn)
            self.assertEqual(read_backup_key(self.outbox.key_path), key)

    def test_backup_key_is_resynchronized_after_publication_before_sqlite_commit(self):
        self.enqueue(1)
        key = read_backup_key(self.outbox.key_path)
        destination = self.db.parent / 'replacement'
        destination.mkdir(mode=0o700)
        db = destination / 'buffer.db'
        restored = NodeConfigOutbox(db)
        with closing(sqlite3.connect(self.db)) as source:
            source.row_factory = sqlite3.Row
            row = source.execute(f'SELECT * FROM {OUTBOX_TABLE}').fetchone()
        verify_backup_pending([row], SCOPE, key)

        def stage(conn):
            conn.execute('BEGIN IMMEDIATE')
            ensure_schema(conn)
            fields = ','.join(row.keys())
            placeholders = ','.join('?' for _ in row.keys())
            conn.execute(f'INSERT INTO {OUTBOX_TABLE}({fields}) VALUES({placeholders})', tuple(row))

        with closing(sqlite3.connect(db)) as conn:
            stage(conn)
            with patch('node_config_outbox._sync_key_directories', side_effect=OSError('interrupted')):
                with self.assertRaisesRegex(OutboxError, '^node_configuration_queue_key_unavailable$'):
                    install_backup_key(db, key, conn)
            conn.rollback()
            self.assertEqual(read_backup_key(restored.key_path), key)
            # Un corte entre el enlace y su limpieza puede dejar el mismo archivo con otro nombre.
            os.link(restored.key_path, restored.key_path.with_name('remaining-temporary-link'))
            stage(conn)
            with patch('node_config_outbox.os.link', side_effect=AssertionError('unexpected key replacement')):
                install_backup_key(db, key, conn)
            conn.commit()
        self.assertEqual(restored.deliver_one(SCOPE, receipt)['operation_id'], row['operation_id'])


if __name__ == '__main__':
    unittest.main()
