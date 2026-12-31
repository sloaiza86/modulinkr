"""Prueba custodia local y el formato de copia confirmado con datos sintéticos."""

from contextlib import closing, contextmanager
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import identity
from mesh_config import public_configuration_hash
from node_config_outbox import OUTBOX_TABLE
from node_remote_backup import (
    KEY_TABLE, WORK_TABLE, RemoteBackupError, RemoteNodeBackups, Target,
)


DEPLOYMENT = '010203040506'
GATEWAY = '010203040507'
NODE_UID = '112233445566'
OPERATION = '31' * 16
PUSH = struct.pack('<IH32sI', 782, 222, bytes.fromhex('a0' * 32), 0)


class RemoteNodeBackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.database = Path(self.directory) / 'buffer.sqlite'
        self.target = Target(DEPLOYMENT, GATEWAY, 7, NODE_UID)
        self.now = 12.0
        self.backups = RemoteNodeBackups(self.database, clock=lambda: self.now)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            identity.init(conn)
            conn.executemany('INSERT INTO identity_bindings VALUES (?,?,1,1,1,0)',
                             ((255, GATEWAY), (7, NODE_UID)))
            conn.execute('''CREATE TABLE config_push(id INTEGER PRIMARY KEY,origin INTEGER,state TEXT,transport TEXT,
                           detail TEXT,updated_ts REAL)''')
            conn.execute('CREATE TABLE node_catalog(origin_id INTEGER PRIMARY KEY,t_updated REAL,catalog_json TEXT)')
        self.config = {
            'schema_version': '3.8',
            'node': {'id': 7, 'deployment_id': DEPLOYMENT, 'type': 'super_node', 'name': 'Medición'},
            'transport': {'lora': {'security': {'enabled': True, 'key': '41' * 16}}, 'mesh': {},
                          'nbiot': {'apn_user': 'sample-login', 'apn_pass': 'sample-pass'}, 'mqtt': {}},
            'modbus': {},
        }
        self.raw = json.dumps(self.config, ensure_ascii=False).encode()
        self.digest = hashlib.sha256(self.raw).digest()

    @contextmanager
    def write(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            yield conn

    def query(self, sql, args=()):
        with closing(sqlite3.connect(self.database)) as conn:
            return conn.execute(sql, args).fetchall()

    def provision(self, *, activate=True):
        with self.write() as conn:
            key = self.backups.usb_key(self.target, conn=conn)
            if activate:
                self.assertTrue(self.backups.confirm_usb_key(self.target, hashlib.sha256(key).hexdigest(), conn=conn))
        return key

    def push(self, operation=OPERATION, push_id=11, transport='lora', payload=PUSH):
        with self.write() as conn:
            conn.execute("INSERT INTO config_push(id,origin,state,transport) VALUES(?,7,'done',?)", (push_id, transport))
            self.assertEqual(self.backups.register_push(push_id, self.target, operation, conn=conn), operation)
            self.assertEqual(self.backups.operation_for_push(conn, push_id), operation)
        return self.backups.prepare_commit(self.target, operation, payload)

    def response(self, key, query, state, *, boot=11, digest=None, raw=None):
        request, _, operation, challenge, action = struct.unpack('<II16s16sB', query[:-32])
        context = (bytes.fromhex(DEPLOYMENT + NODE_UID) + b'\x07' + operation + challenge
                   + struct.pack('<I', request) + bytes([action]))
        data = struct.pack('<BI32s', state, boot, self.digest if digest is None else digest)
        data += b'' if raw is None else raw
        seal_key = hmac.digest(key, b'modulinkr-config-backup-seal-v1', 'sha256')
        nonce = AESGCM.generate_key(128)[:12]
        return nonce + AESGCM(seal_key).encrypt(nonce, data, b'modulinkr-config-backup-response-v1' + context)

    def test_scheduled_configuration_consumes_no_radio_until_due(self):
        self.provision()
        due = int(self.now) + 600
        self.push(payload=PUSH[:-4] + struct.pack('<I', due))
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'))
        self.assertIsNone(self.backups.build_get(self.target, OPERATION, 401))
        self.now = due
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'), (self.target, OPERATION, 11))
        self.assertEqual(len(self.backups.build_get(self.target, OPERATION, 401)), 73)

    def test_usb_ack_requires_durable_copy_and_authenticated_matching_receipt(self):
        import operational_events
        key = self.provision()
        usb = '45' * 16
        with self.write() as conn:
            conn.execute("ALTER TABLE node_catalog ADD node_name TEXT")
            operational_events.initialize(conn)
            operational_events.append(conn, 'node.config.usb.confirmed', origin=7, device_uid=NODE_UID,
                data=dict(operation_id=usb, config_hash=self.digest.hex(), state='confirmed', kind='node'))
            self.backups.outbox.enqueue(DEPLOYMENT, 7, NODE_UID, self.config,
                                        credentials_complete=True, operation_id=usb, conn=conn)
        self.push()
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'), (self.target, usb, 11))
        query = self.backups.build_get(self.target, usb, 53)
        context = bytes.fromhex(DEPLOYMENT + NODE_UID) + bytes([7]) + bytes.fromhex(usb) + query[24:40] + query[:4]
        auth = hmac.digest(key, b'modulinkr-config-backup-auth-v1', 'sha256')
        self.assertEqual(query[40], 4)
        self.assertEqual(query[41:], hmac.digest(auth, b'modulinkr-config-backup-query-v1' + context
                         + query[4:8] + bytes([4]) + self.digest, 'sha256'))
        with self.assertRaises(RemoteBackupError):
            self.backups.accept_response(self.target, usb, 53, self.response(key, query, 5, digest=b'a' * 32))
        self.assertEqual(self.backups.accept_response(self.target, usb, 53, self.response(key, query, 5)), 'delivered')
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'), (self.target, OPERATION, 11))
        self.assertEqual(self.query(f'SELECT operation_id FROM {OUTBOX_TABLE}'), [(usb,)])

    def test_no_remote_ack_if_the_stored_usb_copy_disappears_before_transmission(self):
        import operational_events
        self.provision()
        usb = '45' * 16
        with self.write() as conn:
            conn.execute("ALTER TABLE node_catalog ADD node_name TEXT")
            operational_events.initialize(conn)
            operational_events.append(conn, 'node.config.usb.confirmed', origin=7, device_uid=NODE_UID,
                data=dict(operation_id=usb, config_hash=self.digest.hex(), state='confirmed', kind='node'))
            self.backups.outbox.enqueue(DEPLOYMENT, 7, NODE_UID, self.config,
                                        credentials_complete=True, operation_id=usb, conn=conn)
        self.push(transport='nbiot')
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='nbiot'), (self.target, usb, 11))
        with self.write() as conn:
            conn.execute(f"UPDATE {OUTBOX_TABLE} SET state='discarded',encrypted=NULL WHERE operation_id=?", (usb,))
        self.assertIsNone(self.backups.build_get(self.target, usb, 99))
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='nbiot'), (self.target, OPERATION, 11))

    def test_wire_and_fragment_query_keep_exact_scope_and_challenge(self):
        key = self.provision()
        scope = bytes.fromhex(DEPLOYMENT + NODE_UID) + b'\x07'
        auth_key = hmac.digest(key, b'modulinkr-config-backup-auth-v1', 'sha256')
        operation = bytes.fromhex(OPERATION)
        suffix = self.push()
        self.assertEqual(PUSH + suffix, PUSH + operation + hmac.digest(
            auth_key, b'modulinkr-config-backup-commit-v1' + scope + PUSH + operation, 'sha256'))
        self.assertEqual(self.backups.prepare_commit(self.target, OPERATION, PUSH), suffix)
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'), (self.target, OPERATION, 11))
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='nbiot'))

        request = 999
        first = self.backups.build_get(self.target, OPERATION, request)
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'))
        self.assertIsNone(self.backups.build_get(self.target, OPERATION, request + 1))
        self.assertEqual(first, self.backups.build_get(self.target, OPERATION, request))
        fragment = self.backups.build_get(self.target, OPERATION, request, 8)
        context = scope + operation + first[24:40] + struct.pack('<I', request)
        fields = struct.pack('<II16s16sB', request, 8, operation, first[24:40], 1)
        self.assertEqual(fragment, fields + hmac.digest(auth_key,
            b'modulinkr-config-backup-query-v1' + context + struct.pack('<IB', 8, 1), 'sha256'))

    def test_confirmed_radio_snapshot_is_durable_and_acknowledged_once_per_operation(self):
        key = self.provision()
        self.push()
        first = self.backups.build_get(self.target, OPERATION, 100)
        receipt = self.response(key, first, 2, raw=self.raw)
        self.assertEqual(self.backups.accept_response(self.target, OPERATION, 100, receipt), 'ack_pending')
        self.backups = RemoteNodeBackups(self.database, clock=lambda: self.now)
        with self.write() as conn:
            self.assertEqual(self.backups.capture_usb(self.target, OPERATION, self.raw, self.digest, conn=conn),
                             'ack_pending')
        self.assertEqual(self.query(f'SELECT count(*) FROM {OUTBOX_TABLE}'), [(1,)])
        self.assertNotIn(key, self.query(f'SELECT encrypted FROM {KEY_TABLE}')[0][0])
        self.assertNotIn(b'sample-pass', self.query(f'SELECT encrypted FROM {OUTBOX_TABLE}')[0][0])

        ack = self.backups.build_get(self.target, OPERATION, 101)
        self.assertEqual(ack[40], 2)
        self.assertEqual(self.backups.accept_response(self.target, OPERATION, 101, self.response(key, ack, 5)),
                         'delivered')
        self.assertEqual(self.backups.status(self.target, OPERATION)['state'], 'delivered')
        self.assertIsNone(self.backups.build_get(self.target, OPERATION, 102))
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'))

        def send(node_id, payload):
            self.assertEqual((node_id, payload['operation_id'], payload['credentials_complete'], payload['configuration']),
                             (7, OPERATION, True, self.config))
            return dict(revision=1, node_id=node_id, operation_id=OPERATION, device_uid=NODE_UID,
                        credentials_complete=True, configuration_hash=public_configuration_hash(json.dumps(self.config)))

        self.assertEqual(self.backups.outbox.deliver_one(DEPLOYMENT, send)['state'], 'synced')

    def test_pending_key_does_not_enable_radio_and_usb_receipt_needs_exact_json(self):
        key = self.provision(activate=False)
        self.assertEqual(self.provision(activate=False), key)
        self.assertEqual(self.push(), bytes.fromhex(OPERATION))
        self.assertEqual(self.backups.status(self.target, OPERATION)['state'], 'usb_required')
        with self.write() as conn:
            with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_key_mismatch'):
                self.backups.confirm_usb_key(self.target, 'ac' * 32, conn=conn)
        self.assertEqual(self.provision(), key)
        self.assertEqual(self.backups.prepare_commit(self.target, OPERATION, PUSH), bytes.fromhex(OPERATION))
        self.assertIsNone(self.backups.build_get(self.target, OPERATION, 400))
        with self.write() as conn:
            with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_configuration_invalid'):
                self.backups.capture_usb(self.target, OPERATION, self.raw + b' ', self.digest, conn=conn)
            self.assertEqual(self.backups.capture_usb(self.target, OPERATION, self.raw, self.digest, conn=conn),
                             'usb_captured')
        self.assertEqual(self.query(f'SELECT count(*) FROM {OUTBOX_TABLE}'), [(1,)])

    def test_deferred_and_reverted_receipts_never_archive_configuration(self):
        key = self.provision()
        self.push(transport='nbiot')
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'))
        fetch = self.backups.build_get(self.target, OPERATION, 801)
        self.assertEqual(self.backups.accept_response(self.target, OPERATION, 801, self.response(key, fetch, 1)),
                         'pending')
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='nbiot'))
        self.now += 30
        self.assertEqual(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='nbiot'), (self.target, OPERATION, 11))
        fetch = self.backups.build_get(self.target, OPERATION, 802)
        self.assertEqual(self.backups.accept_response(self.target, OPERATION, 802, self.response(key, fetch, 3)),
                         'reverted')
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='nbiot'))
        self.assertFalse(self.query("SELECT name FROM sqlite_schema WHERE name=?", (OUTBOX_TABLE,)))

    def test_transport_timeout_releases_request_and_keeps_stale_receipt_out_of_outbox(self):
        key = self.provision()
        self.push()
        first = self.backups.build_get(self.target, OPERATION, 100)
        self.backups.defer(self.target, OPERATION, 100)
        self.now += 30
        second = self.backups.build_get(self.target, OPERATION, 100)
        self.assertNotEqual(first, second)
        stale = self.response(key, first, 2, raw=self.raw)
        with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_response_invalid'):
            self.backups.accept_response(self.target, OPERATION, 100, stale)
        incomplete = dict(self.config, transport={**self.config['transport'], 'lora': {'security': {'enabled': True}}})
        raw = json.dumps(incomplete).encode()
        sealed = self.response(key, second, 2, digest=hashlib.sha256(raw).digest(), raw=raw)
        with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_configuration_invalid'):
            self.backups.accept_response(self.target, OPERATION, 100, sealed)
        self.assertFalse(self.query("SELECT name FROM sqlite_schema WHERE name=?", (OUTBOX_TABLE,)))
        self.assertEqual(self.backups.accept_response(self.target, OPERATION, 100, self.response(key, second, 2, raw=self.raw)),
                         'ack_pending')

    def test_scope_epoch_and_gateway_replacement_exclude_old_keys_and_allow_usb_capture(self):
        key = self.provision()
        self.push()
        with self.write() as conn:
            conn.execute('UPDATE identity_bindings SET first_seen=2 WHERE origin=7')
        self.assertIsNone(self.backups.next_due(DEPLOYMENT, GATEWAY, transport='lora'))
        with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_identity_invalid'):
            self.backups.build_get(self.target, OPERATION, 900)
        self.assertNotEqual(self.provision(), key)

        new_gateway = '010203040599'
        target = Target(DEPLOYMENT, new_gateway, 7, NODE_UID)
        new_operation = '79' * 16
        with self.write() as conn:
            conn.execute('UPDATE identity_bindings SET uid=?,first_seen=3 WHERE origin=255', (new_gateway,))
            result = self.backups.capture_usb(target, new_operation, self.raw, self.digest, conn=conn)
            self.assertEqual(result, 'usb_captured')
        self.assertEqual(self.query(f'SELECT operation_id,push_id FROM {WORK_TABLE} WHERE operation_id=?',
                                    (new_operation,)), [(new_operation, None)])
        self.assertEqual(self.query(f'SELECT count(*) FROM {OUTBOX_TABLE}'), [(1,)])

    def test_ack_and_enqueue_are_one_transaction_even_with_an_external_caller(self):
        key = self.provision()
        self.push()
        first = self.backups.build_get(self.target, OPERATION, 200)
        receipt = self.response(key, first, 2, raw=self.raw)
        with self.write() as conn:
            conn.execute("UPDATE config_push SET state='failed',detail='sin resultado del nodo' WHERE id=11")
            conn.execute(f'''CREATE TRIGGER reject_backup_status BEFORE UPDATE OF effective_hash ON {WORK_TABLE}
                BEGIN SELECT RAISE(ABORT,'test failure'); END''')
            with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_storage_unavailable'):
                self.backups.accept_response(self.target, OPERATION, 200, receipt, conn=conn)
            self.assertFalse(conn.execute("SELECT name FROM sqlite_schema WHERE name=?", (OUTBOX_TABLE,)).fetchall())
            self.assertEqual(conn.execute(f'SELECT state,request_id FROM {WORK_TABLE}').fetchone(), ('waiting', 200))
            self.assertEqual(conn.execute('SELECT state FROM config_push WHERE id=11').fetchone(), ('failed',))
            conn.execute('DROP TRIGGER reject_backup_status')
        self.assertEqual(self.backups.accept_response(self.target, OPERATION, 200, receipt), 'ack_pending')
        self.assertEqual(self.query('SELECT state,detail,updated_ts FROM config_push WHERE id=11'), [('done', None, self.now)])

    def test_unavailable_radio_key_does_not_prevent_verified_usb_capture(self):
        self.provision()
        self.assertEqual(len(self.push()), 48)
        self.backups.master_path.chmod(0o644)
        following = 'aa' * 16
        self.assertEqual(self.push(following, push_id=12), bytes.fromhex(following))
        with self.assertRaisesRegex(RemoteBackupError, 'node_remote_backup_key_unavailable'):
            self.backups.prepare_commit(self.target, OPERATION, PUSH)
        with self.write() as conn:
            self.assertEqual(self.backups.capture_usb(self.target, OPERATION, self.raw, self.digest, conn=conn),
                             'usb_captured')
        self.assertEqual(self.query(f'SELECT count(*) FROM {OUTBOX_TABLE}'), [(1,)])


if __name__ == '__main__':
    unittest.main()
