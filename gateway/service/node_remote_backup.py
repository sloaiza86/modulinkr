"""Autenticación y custodia de configuraciones confirmadas por radio."""

from __future__ import annotations

from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
from sqlite_contention import gateway_connect, transaction as write_scope
import struct
import time
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import identity
from node_config_outbox import MAX_CONFIG_BYTES, NodeConfigOutbox, OutboxError, _load_key


KEY_TABLE = 'node_remote_backup_keys'
WORK_TABLE = 'node_remote_backup_work'
RECOVERY_TABLE = 'node_gateway_recovery_enrollments'
RECOVERY_AUTHORITY_TABLE = 'node_gateway_recovery_authorities'
LOCAL_KEY_PATH = Path('node-remote-backup/key')
FETCH = 1
ACK = 2
RECOVERY_IDENTITY = 3
USB_ACK = 4
RECOVERY_IDENTITY_RESPONSE = 6
RECOVERY_PUBLIC_BYTES = 65
RETRY_SECONDS = 30
REQUEST_SECONDS = 90
AUTH_DOMAIN = b'modulinkr-config-backup-auth-v1'
SEAL_DOMAIN = b'modulinkr-config-backup-seal-v1'
COMMIT_DOMAIN = b'modulinkr-config-backup-commit-v1'
QUERY_DOMAIN = b'modulinkr-config-backup-query-v1'
RESPONSE_DOMAIN = b'modulinkr-config-backup-response-v1'
KEY_DOMAIN = b'modulinkr-config-backup-local-key-v1'
RESPONSE = struct.Struct('<BI32s')
QUERY = struct.Struct('<II16s16sB')
MAX_RESPONSE_BYTES = 12 + RESPONSE.size + MAX_CONFIG_BYTES + 16
_OPERATION = re.compile(r'[0-9a-f]{32}')
_DIGEST = re.compile(r'[0-9a-f]{64}')
_ACTIVE_STATES = frozenset(('waiting', 'pending', 'unknown', 'ack_pending', 'usb_ack_pending'))
_CAPTURED_STATES = frozenset(('ack_pending', 'usb_captured', 'delivered'))
_RESULT_STATES = {0: 'unknown', 1: 'pending', 3: 'reverted', 4: 'failed'}


class RemoteBackupError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Target:
    deployment_id: str
    gateway_uid: str
    node_id: int
    device_uid: str

    def __post_init__(self):
        if (not all(identity.valid_uid(uid) for uid in (self.deployment_id, self.gateway_uid, self.device_uid))
                or type(self.node_id) is not int or not 1 <= self.node_id <= 254
                or self.device_uid == self.gateway_uid):
            raise RemoteBackupError('node_remote_backup_identity_invalid')

    def binding(self):
        return self.deployment_id, self.gateway_uid, self.node_id, self.device_uid

    def wire(self):
        return bytes.fromhex(self.deployment_id) + bytes.fromhex(self.device_uid) + bytes([self.node_id])


def ensure_schema(conn):
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {KEY_TABLE} (
        deployment_id TEXT NOT NULL, gateway_uid TEXT NOT NULL, node_id INTEGER NOT NULL,
        device_uid TEXT NOT NULL, gateway_epoch REAL NOT NULL, device_epoch REAL NOT NULL,
        encrypted BLOB NOT NULL, active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1)),
        PRIMARY KEY(deployment_id, gateway_uid, node_id)
    )''')
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {WORK_TABLE} (
        deployment_id TEXT NOT NULL, gateway_uid TEXT NOT NULL, node_id INTEGER NOT NULL,
        device_uid TEXT NOT NULL, gateway_epoch REAL NOT NULL, device_epoch REAL NOT NULL,
        operation_id TEXT NOT NULL, push_id INTEGER UNIQUE, state TEXT NOT NULL,
        commit_hash BLOB, effective_hash BLOB, confirmed_boot INTEGER,
        request_id INTEGER, challenge BLOB, action INTEGER, next_at REAL NOT NULL DEFAULT 0,
        PRIMARY KEY(deployment_id, operation_id)
    )''')
    conn.execute(f'''CREATE INDEX IF NOT EXISTS node_remote_backup_due
        ON {WORK_TABLE}(deployment_id, gateway_uid, next_at, push_id)
        WHERE state IN ('waiting','unknown','pending','ack_pending')''')
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {RECOVERY_TABLE} (
        deployment_id TEXT NOT NULL, gateway_uid TEXT NOT NULL, node_id INTEGER NOT NULL,
        device_uid TEXT NOT NULL, gateway_epoch REAL NOT NULL, device_epoch REAL NOT NULL,
        operation_id TEXT NOT NULL UNIQUE, request_id INTEGER, challenge BLOB,
        next_at REAL NOT NULL DEFAULT 0, transport TEXT, boot_id INTEGER, public_key BLOB,
        delivered INTEGER NOT NULL DEFAULT 0 CHECK(delivered IN (0,1)),
        PRIMARY KEY(deployment_id, gateway_uid, node_id)
    )''')
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {RECOVERY_AUTHORITY_TABLE} (
        deployment_id TEXT NOT NULL, gateway_uid TEXT NOT NULL, public_key BLOB NOT NULL,
        PRIMARY KEY(deployment_id, gateway_uid)
    )''')


def _exists(conn, name):
    return conn.execute('SELECT 1 FROM sqlite_schema WHERE name=? AND type=\'table\'', (name,)).fetchone() is not None


def _operation(value):
    if not isinstance(value, str) or not _OPERATION.fullmatch(value) or value == '0' * 32:
        raise RemoteBackupError('node_remote_backup_operation_invalid')
    return bytes.fromhex(value)


def _uint32(value, *, nonzero=False):
    if type(value) is not int or not int(nonzero) <= value <= 0xffffffff:
        raise RemoteBackupError('node_remote_backup_request_invalid')
    return value


def _sha_bytes(value):
    if isinstance(value, str) and _DIGEST.fullmatch(value):
        return bytes.fromhex(value)
    if type(value) is bytes and len(value) == 32:
        return value
    raise RemoteBackupError('node_remote_backup_configuration_invalid')


def _scope(target, operation, challenge, request_id):
    return target.wire() + _operation(operation) + challenge + struct.pack('<I', request_id)


def _mac(key, domain):
    return hmac.digest(key, domain, 'sha256')


def _query(key, target, operation, challenge, request_id, mask, action, authority=b'', *, usb_digest=b''):
    fields = QUERY.pack(request_id, mask, _operation(operation), challenge, action)
    scope = _scope(target, operation, challenge, request_id)
    return fields + authority + _mac(_mac(key, AUTH_DOMAIN),
                                     QUERY_DOMAIN + scope + fields[4:8] + bytes([action]) + authority + usb_digest)


def _open_response(key, target, operation, challenge, request_id, action, sealed, authority=b''):
    aad = RESPONSE_DOMAIN + _scope(target, operation, challenge, request_id) + bytes([action]) + authority
    try:
        clear = AESGCM(_mac(key, SEAL_DOMAIN)).decrypt(sealed[:12], sealed[12:], aad)
    except InvalidTag:
        raise RemoteBackupError('node_remote_backup_response_invalid') from None
    return (*RESPONSE.unpack_from(clear), clear[RESPONSE.size:])


def _recovery_row(conn, target, operation, epochs):
    row = conn.execute(f'''SELECT request_id,challenge,next_at,public_key FROM {RECOVERY_TABLE}
        WHERE operation_id=? AND deployment_id=? AND gateway_uid=? AND node_id=? AND device_uid=?
            AND gateway_epoch=? AND device_epoch=?''', (operation, *target.binding(), *epochs)).fetchone()
    if row is None:
        raise RemoteBackupError('node_remote_backup_identity_invalid')
    return row


def _authority_key(conn, deployment, gateway):
    row = conn.execute(f'''SELECT public_key FROM {RECOVERY_AUTHORITY_TABLE}
        WHERE deployment_id=? AND gateway_uid=?''', (deployment, gateway)).fetchone()
    return row[0] if row is not None else None


def _blocked(conn, origin):
    try:
        return bool(identity.operations_blocked(conn, origin))
    except (ValueError, TypeError, AttributeError):
        return True


def _epochs(conn, target):
    bindings = conn.execute('''SELECT origin, uid, first_seen FROM identity_bindings
        WHERE origin IN (255,?) AND conflict=0 AND boot>0 ORDER BY origin''', (target.node_id,)).fetchall()
    if (len(bindings) != 2 or bindings[0][1] != target.device_uid or bindings[1][1] != target.gateway_uid
            or _blocked(conn, target.node_id)):
        raise RemoteBackupError('node_remote_backup_identity_invalid')
    return bindings[1][2], bindings[0][2]


def _job(conn, target, operation, epochs, *, required=True):
    _operation(operation)
    jobs = conn.execute(f'''SELECT * FROM {WORK_TABLE}
        WHERE deployment_id=? AND operation_id=?''', (target.deployment_id, operation))
    result = jobs.fetchone()
    if result is None:
        if required:
            raise RemoteBackupError('node_remote_backup_operation_unknown')
        return None
    row = dict(zip((column[0] for column in jobs.description), result))
    if tuple(row[key] for key in ('gateway_uid', 'node_id', 'device_uid', 'gateway_epoch', 'device_epoch')) != (
            target.gateway_uid, target.node_id, target.device_uid, *epochs):
        raise RemoteBackupError('node_remote_backup_identity_invalid')
    return row


def _job_args(target, operation):
    return target.deployment_id, operation


def _object_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError()
        value[key] = item
    return value


def _invalid_constant(_):
    raise ValueError()


def _configuration(target, raw, expected_hash):
    if type(raw) is str and len(raw) <= MAX_CONFIG_BYTES:
        try:
            raw = raw.encode('utf-8')
        except UnicodeError:
            raise RemoteBackupError('node_remote_backup_configuration_invalid') from None
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_CONFIG_BYTES
            or not hmac.compare_digest(hashlib.sha256(raw).digest(), expected_hash)):
        raise RemoteBackupError('node_remote_backup_configuration_invalid')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_object_pairs, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise RemoteBackupError('node_remote_backup_configuration_invalid') from None
    if not isinstance(data, dict):
        raise RemoteBackupError('node_remote_backup_configuration_invalid')
    node, transport = data.get('node'), data.get('transport')
    if (data.get('schema_version') != '3.8' or not isinstance(node, dict) or not isinstance(transport, dict)
            or not isinstance(data.get('modbus'), dict) or type(node.get('id')) is not int
            or node['id'] != target.node_id or node.get('device_uid', target.device_uid) != target.device_uid
            or node.get('deployment_id') != target.deployment_id or node.get('type') not in ('node', 'super_node')
            or not all(isinstance(transport.get(name), dict) for name in ('lora', 'mesh'))):
        raise RemoteBackupError('node_remote_backup_configuration_invalid')
    security = transport['lora'].get('security', {})
    if (not isinstance(security, dict) or type(security.get('enabled', False)) is not bool
            or (security.get('enabled') and (not isinstance(security.get('key'), str)
                or re.fullmatch(r'[0-9a-fA-F]{32}', security['key']) is None))):
        raise RemoteBackupError('node_remote_backup_configuration_invalid')
    if node['type'] == 'super_node':
        cellular, mqtt = transport.get('nbiot'), transport.get('mqtt')
        if (not isinstance(cellular, dict) or not isinstance(mqtt, dict) or {'user', 'password'} & mqtt.keys()
                or any(not isinstance(cellular.get(field, ''), str) for field in ('apn_user', 'apn_pass'))):
            raise RemoteBackupError('node_remote_backup_configuration_invalid')
    elif 'nbiot' in transport or 'mqtt' in transport:
        raise RemoteBackupError('node_remote_backup_configuration_invalid')
    return data


_storage_timeout = ContextVar('node_backup_timeout', default=2.0)


@contextmanager
def radio_preparation():
    # La misma copia también se usa desde NB-IoT y USB con sus plazos habituales.
    token = _storage_timeout.set(0.025)
    try:
        yield
    finally:
        _storage_timeout.reset(token)


class RemoteNodeBackups:
    def __init__(self, db_path, *, outbox=None, clock=time.time):
        self.db_path = Path(db_path)
        self.master_path = self.db_path.parent / LOCAL_KEY_PATH
        self.outbox = outbox if outbox is not None else NodeConfigOutbox(self.db_path)
        self.clock = clock

    def initialize(self):
        with self._transaction(None, write=True):
            pass

    @contextmanager
    def _transaction(self, conn, *, write=False):
        try:
            if conn is None:
                with closing(gateway_connect(self.db_path, timeout=_storage_timeout.get())) as owned, owned:
                    if write:
                        owned.execute('PRAGMA synchronous=FULL')
                    owned.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                    if write:
                        ensure_schema(owned)
                    yield owned
                return
            if not write:
                yield conn
                return
            if not conn.in_transaction:
                raise RemoteBackupError('node_remote_backup_transaction_required')
            with write_scope(conn):
                ensure_schema(conn)
                yield conn
        except sqlite3.Error:
            raise RemoteBackupError('node_remote_backup_storage_unavailable') from None

    def _master(self, *, create=False):
        try:
            return _mac(_load_key(self.master_path, create=create), KEY_DOMAIN)
        except OutboxError:
            raise RemoteBackupError('node_remote_backup_key_unavailable') from None

    @staticmethod
    def _key_aad(target, epochs):
        return KEY_DOMAIN + target.wire() + bytes.fromhex(target.gateway_uid) + struct.pack('<dd', *epochs)

    def _key(self, conn, target, epochs, *, active_only=True):
        row = conn.execute(f'''SELECT encrypted,active FROM {KEY_TABLE}
            WHERE deployment_id=? AND gateway_uid=? AND node_id=? AND device_uid=?
                AND gateway_epoch=? AND device_epoch=?''', (*target.binding(), *epochs)).fetchone()
        if row is None or (active_only and not row[1]):
            return None
        try:
            sealed = row[0]
            key = AESGCM(self._master()).decrypt(sealed[:12], sealed[12:], self._key_aad(target, epochs))
        except (InvalidTag, TypeError, ValueError):
            raise RemoteBackupError('node_remote_backup_key_unavailable') from None
        if len(key) != 32:
            raise RemoteBackupError('node_remote_backup_key_unavailable')
        return key

    def _store_key(self, conn, target, epochs, key):
        nonce = os.urandom(12)
        sealed = nonce + AESGCM(self._master(create=True)).encrypt(nonce, key, self._key_aad(target, epochs))
        conn.execute(f'''INSERT INTO {KEY_TABLE}
            (deployment_id,gateway_uid,node_id,device_uid,gateway_epoch,device_epoch,encrypted) VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(deployment_id,gateway_uid,node_id) DO UPDATE SET device_uid=excluded.device_uid,
            gateway_epoch=excluded.gateway_epoch,device_epoch=excluded.device_epoch,encrypted=excluded.encrypted,active=0''',
            (*target.binding(), *epochs, sealed))

    def _key_or_usb(self, conn, target, epochs):
        try:
            return self._key(conn, target, epochs)
        except RemoteBackupError as exc:
            if exc.code != 'node_remote_backup_key_unavailable':
                raise
            return None

    def usb_key(self, target, *, conn):
        """Prepara la clave para una sesión USB ya autenticada por el llamador."""
        if conn is None:
            raise RemoteBackupError('node_remote_backup_transaction_required')
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            key = self._key(transaction, target, epochs, active_only=False)
            if key is None:
                key = AESGCM.generate_key(bit_length=256)
                self._store_key(transaction, target, epochs, key)
            return key

    def confirm_usb_key(self, target, expected_hash, *, conn):
        """Activa el secreto después de verificar en USB la huella instalada."""
        if conn is None:
            raise RemoteBackupError('node_remote_backup_transaction_required')
        digest = _sha_bytes(expected_hash)
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            key = self._key(transaction, target, epochs, active_only=False)
            if key is None or not hmac.compare_digest(hashlib.sha256(key).digest(), digest):
                raise RemoteBackupError('node_remote_backup_key_mismatch')
            transaction.execute(f'''UPDATE {KEY_TABLE} SET active=1
                WHERE deployment_id=? AND gateway_uid=? AND node_id=?''', target.binding()[:3])
        return True

    def register_push(self, push_id, target, operation_id, *, conn):
        if conn is None:
            raise RemoteBackupError('node_remote_backup_transaction_required')
        _operation(operation_id)
        if type(push_id) is not int or push_id <= 0:
            raise RemoteBackupError('node_remote_backup_request_invalid')
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            push = transaction.execute('SELECT origin FROM config_push WHERE id=?', (push_id,)).fetchone()
            if push is None or push[0] != target.node_id:
                raise RemoteBackupError('node_remote_backup_identity_invalid')
            row = _job(transaction, target, operation_id, epochs, required=False)
            other = self.operation_for_push(transaction, push_id)
            if ((row is not None and row['push_id'] != push_id)
                    or (other is not None and other != operation_id)):
                raise RemoteBackupError('node_remote_backup_operation_conflict')
            if row is None:
                self._insert_work(transaction, target, epochs, operation_id, push_id, 'registered')
                self._schedule_usb_ack(transaction, target, epochs)
        return operation_id

    @staticmethod
    def _registered_usb(conn, target, epochs):
        # El comprobante por sí solo no acredita que el Gateway conserve la copia.
        if not _exists(conn, 'node_config_outbox') or not _exists(conn, 'operational_events'):
            return
        if not conn.execute(f'''SELECT 1 FROM {KEY_TABLE} WHERE deployment_id=? AND gateway_uid=?
                AND node_id=? AND device_uid=? AND gateway_epoch=? AND device_epoch=? AND active=1''',
                (*target.binding(), *epochs)).fetchone():
            return
        row = conn.execute('''SELECT o.operation_id, json_extract(e.data_json,'$.config_hash')
            FROM node_config_outbox o JOIN operational_events e ON e.origin=o.node_id
            AND e.device_uid=o.device_uid AND e.code='node.config.usb.confirmed'
            AND json_valid(e.data_json) AND json_extract(e.data_json,'$.operation_id')=o.operation_id
            AND json_extract(e.data_json,'$.state')='confirmed' AND json_extract(e.data_json,'$.kind')='node'
            WHERE o.scope=? AND o.node_id=? AND o.device_uid=? AND e.occurred_at>=?
            AND (o.state='synced' OR (o.encrypted IS NOT NULL AND o.state IN ('pending','retrying','sending','archived')))
            ORDER BY o.id DESC LIMIT 1''', (target.deployment_id, target.node_id, target.device_uid, max(epochs))).fetchone()
        if not row or not isinstance(row[1], str) or not _DIGEST.fullmatch(row[1]) or not _OPERATION.fullmatch(row[0]):
            return
        return row[0], bytes.fromhex(row[1])

    def _schedule_usb_ack(self, conn, target, epochs):
        receipt = self._registered_usb(conn, target, epochs)
        if not receipt:
            return
        operation, digest = receipt
        conn.execute(f'''INSERT OR IGNORE INTO {WORK_TABLE}
            (deployment_id,gateway_uid,node_id,device_uid,gateway_epoch,device_epoch,operation_id,state,effective_hash)
            VALUES(?,?,?,?,?,?,?,'usb_ack_pending',?)''', (*target.binding(), *epochs, operation, digest))
        conn.execute(f'''UPDATE {WORK_TABLE} SET state='usb_ack_pending',next_at=0
            WHERE deployment_id=? AND operation_id=? AND state='usb_ack_deferred' AND effective_hash=?''',
            (target.deployment_id, operation, digest))

    @staticmethod
    def _insert_work(conn, target, epochs, operation_id, push_id, state):
        conn.execute(f'''INSERT INTO {WORK_TABLE}
            (deployment_id,gateway_uid,node_id,device_uid,gateway_epoch,device_epoch,operation_id,push_id,state)
            VALUES(?,?,?,?,?,?,?,?,?)''', (*target.binding(), *epochs, operation_id, push_id, state))

    @staticmethod
    def operation_for_push(conn, push_id):
        if not _exists(conn, WORK_TABLE):
            return None
        row = conn.execute(f'SELECT operation_id FROM {WORK_TABLE} WHERE push_id=?', (push_id,)).fetchone()
        return row[0] if row is not None else None

    def prepare_commit(self, target, operation_id, payload42, *, conn=None):
        operation = _operation(operation_id)
        if type(payload42) is not bytes or len(payload42) != 42:
            raise RemoteBackupError('node_remote_backup_request_invalid')
        commit_hash = hashlib.sha256(payload42).digest()
        apply_at = struct.unpack_from('<I', payload42, 38)[0]
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            row = _job(transaction, target, operation_id, epochs)
            if row['push_id'] is None or row['commit_hash'] not in (None, commit_hash):
                raise RemoteBackupError('node_remote_backup_operation_conflict')
            if row['state'] in _CAPTURED_STATES or row['state'] in ('reverted', 'failed'):
                raise RemoteBackupError('node_remote_backup_operation_conflict')
            if row['state'] == 'usb_required':
                return operation
            key = (self._key_or_usb(transaction, target, epochs) if row['commit_hash'] is None
                   else self._key(transaction, target, epochs))
            if row['commit_hash'] is None:
                state = 'waiting' if key is not None else 'usb_required'
                transaction.execute(f'''UPDATE {WORK_TABLE} SET commit_hash=?,state=?,next_at=?
                    WHERE deployment_id=? AND operation_id=?''',
                    (commit_hash, state, apply_at, *_job_args(target, operation_id)))
            if key is None:
                if row['commit_hash'] is not None:
                    raise RemoteBackupError('node_remote_backup_key_unavailable')
                return operation
            return operation + _mac(_mac(key, AUTH_DOMAIN), COMMIT_DOMAIN + target.wire() + payload42 + operation)

    def next_due(self, deployment_id, gateway_uid, *, transport, conn=None):
        if not identity.valid_uid(deployment_id) or not identity.valid_uid(gateway_uid) or transport not in ('lora', 'nbiot'):
            raise RemoteBackupError('node_remote_backup_request_invalid')
        with self._transaction(conn) as transaction:
            if not _exists(transaction, WORK_TABLE):
                return None
            rows = transaction.execute(f'''SELECT w.node_id,w.device_uid,w.operation_id,p.id
                FROM {WORK_TABLE} w JOIN config_push p ON p.origin=w.node_id AND p.id=CASE
                    WHEN w.state='usb_ack_pending' THEN (SELECT max(id) FROM config_push WHERE origin=w.node_id)
                    ELSE w.push_id END
                JOIN identity_bindings g ON g.origin=255 AND g.uid=w.gateway_uid AND g.first_seen=w.gateway_epoch
                JOIN identity_bindings n ON n.origin=w.node_id AND n.uid=w.device_uid AND n.first_seen=w.device_epoch
                WHERE w.deployment_id=? AND w.gateway_uid=? AND w.next_at<=?
                    AND (w.state='usb_ack_pending' OR (w.state IN ('waiting','pending','unknown','ack_pending') AND w.commit_hash IS NOT NULL))
                    AND p.transport=? AND (p.state IN ('done','failed') OR (p.transport='lora' AND p.state='committing'))
                    AND g.conflict=0 AND n.conflict=0 AND g.boot>0 AND n.boot>0
                ORDER BY w.next_at,w.push_id''', (deployment_id, gateway_uid, self.clock(), transport))
            for node_id, device_uid, operation, push in rows:
                if not _blocked(transaction, node_id):
                    return Target(deployment_id, gateway_uid, node_id, device_uid), operation, push
        return None

    def recovery_targets(self, deployment_id, gateway_uid, *, conn):
        if not _exists(conn, RECOVERY_AUTHORITY_TABLE) or _authority_key(conn, deployment_id, gateway_uid) is None:
            return ()
        rows = conn.execute(f'''SELECT k.node_id,k.device_uid,r.transport
            FROM {KEY_TABLE} k
            JOIN identity_bindings g ON g.origin=255 AND g.uid=k.gateway_uid AND g.first_seen=k.gateway_epoch
            JOIN identity_bindings n ON n.origin=k.node_id AND n.uid=k.device_uid AND n.first_seen=k.device_epoch
            LEFT JOIN {RECOVERY_TABLE} r ON r.deployment_id=k.deployment_id AND r.gateway_uid=k.gateway_uid
                AND r.node_id=k.node_id AND r.device_uid=k.device_uid
                AND r.gateway_epoch=k.gateway_epoch AND r.device_epoch=k.device_epoch
            WHERE k.deployment_id=? AND k.gateway_uid=? AND k.active=1
                AND g.conflict=0 AND n.conflict=0 AND g.boot>0 AND n.boot>0
                AND r.public_key IS NULL AND (r.operation_id IS NULL OR r.next_at<=?)
            ORDER BY COALESCE(r.next_at,0),k.node_id''', (deployment_id, gateway_uid, self.clock()))
        return tuple((Target(deployment_id, gateway_uid, origin, uid), transport) for origin, uid, transport in rows
                     if not _blocked(conn, origin))

    def start_recovery(self, target, transport):
        if transport not in ('lora', 'nbiot'):
            raise RemoteBackupError('node_remote_backup_request_invalid')
        with self._transaction(None, write=True) as conn:
            epochs = _epochs(conn, target)
            if _authority_key(conn, target.deployment_id, target.gateway_uid) is None:
                return None
            conn.execute(f'''INSERT INTO {RECOVERY_TABLE}
                (deployment_id,gateway_uid,node_id,device_uid,gateway_epoch,device_epoch,operation_id)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(deployment_id,gateway_uid,node_id) DO UPDATE SET
                    device_uid=excluded.device_uid,gateway_epoch=excluded.gateway_epoch,
                    device_epoch=excluded.device_epoch,operation_id=excluded.operation_id,
                    request_id=NULL,challenge=NULL,next_at=0,boot_id=NULL,public_key=NULL,delivered=0
                WHERE device_uid<>excluded.device_uid OR gateway_epoch<>excluded.gateway_epoch
                    OR device_epoch<>excluded.device_epoch''', (*target.binding(), *epochs, uuid4().hex))
            row = conn.execute(f'''SELECT operation_id FROM {RECOVERY_TABLE}
                WHERE deployment_id=? AND gateway_uid=? AND node_id=? AND public_key IS NULL
                    AND next_at<=?''', (target.deployment_id, target.gateway_uid, target.node_id,
                                        self.clock())).fetchone()
            if row is None:
                return None
            if self._key_or_usb(conn, target, epochs) is None:
                conn.execute(f'UPDATE {RECOVERY_TABLE} SET next_at=? WHERE operation_id=?',
                             (self.clock() + RETRY_SECONDS, row[0]))
                return None
            conn.execute(f'UPDATE {RECOVERY_TABLE} SET transport=? WHERE operation_id=?', (transport, row[0]))
            return target, row[0], None

    def build_recovery_get(self, target, operation, request_id, mask=0):
        _uint32(request_id, nonzero=True)
        _uint32(mask)
        with self._transaction(None, write=True) as conn:
            epochs = _epochs(conn, target)
            current, challenge, deadline, public = _recovery_row(conn, target, operation, epochs)
            now = self.clock()
            if public is not None or (deadline > now and current != request_id):
                return None
            if deadline <= now:
                if mask:
                    raise RemoteBackupError('node_remote_backup_request_invalid')
                challenge = os.urandom(16)
            key = self._key(conn, target, epochs)
            authority = _authority_key(conn, target.deployment_id, target.gateway_uid)
            if key is None or authority is None:
                raise RemoteBackupError('node_remote_backup_key_unavailable')
            conn.execute(f'''UPDATE {RECOVERY_TABLE} SET request_id=?,challenge=?,next_at=?
                WHERE operation_id=?''', (request_id, challenge, now + REQUEST_SECONDS, operation))
            return _query(key, target, operation, challenge, request_id, mask, RECOVERY_IDENTITY, authority)

    def defer_recovery(self, target, operation, request_id):
        _uint32(request_id, nonzero=True)
        with self._transaction(None, write=True) as conn:
            current, _, _, public = _recovery_row(conn, target, operation, _epochs(conn, target))
            if public is None and current in (None, request_id):
                conn.execute(f'''UPDATE {RECOVERY_TABLE} SET request_id=NULL,challenge=NULL,next_at=?
                    WHERE operation_id=?''', (self.clock() + RETRY_SECONDS, operation))

    def accept_recovery(self, target, operation, request_id, sealed):
        _uint32(request_id, nonzero=True)
        if type(sealed) is not bytes or len(sealed) != 12 + RESPONSE.size + RECOVERY_PUBLIC_BYTES + 16:
            raise RemoteBackupError('node_remote_backup_response_invalid')
        with self._transaction(None, write=True) as conn:
            epochs = _epochs(conn, target)
            current, challenge, deadline, public = _recovery_row(conn, target, operation, epochs)
            if current != request_id or deadline <= self.clock() or public is not None:
                raise RemoteBackupError('node_remote_backup_response_stale')
            key = self._key(conn, target, epochs)
            authority = _authority_key(conn, target.deployment_id, target.gateway_uid)
            if key is None or authority is None:
                raise RemoteBackupError('node_remote_backup_key_unavailable')
            code, boot, digest, body = _open_response(
                key, target, operation, challenge, request_id, RECOVERY_IDENTITY, sealed, authority)
            observed = conn.execute('SELECT boot FROM identity_bindings WHERE origin=?',
                                    (target.node_id,)).fetchone()
            if (code != RECOVERY_IDENTITY_RESPONSE or observed != (boot,) or boot == 0
                    or body[0] != 4 or not hmac.compare_digest(digest, hashlib.sha256(body).digest())):
                raise RemoteBackupError('node_remote_backup_response_invalid')
            try:
                ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), body)
            except ValueError:
                raise RemoteBackupError('node_remote_backup_response_invalid') from None
            conn.execute(f'''UPDATE {RECOVERY_TABLE} SET boot_id=?,public_key=?,next_at=0,
                request_id=NULL,challenge=NULL WHERE operation_id=?''', (boot, body, operation))

    def needs_recovery_authority(self, deployment_id, gateway_uid):
        with self._transaction(None) as conn:
            if not _exists(conn, RECOVERY_AUTHORITY_TABLE) or _authority_key(conn, deployment_id, gateway_uid) is not None:
                return False
            return conn.execute(f'''SELECT 1 FROM {KEY_TABLE} k
                JOIN identity_bindings g ON g.origin=255 AND g.uid=k.gateway_uid AND g.first_seen=k.gateway_epoch
                JOIN identity_bindings n ON n.origin=k.node_id AND n.uid=k.device_uid AND n.first_seen=k.device_epoch
                WHERE k.deployment_id=? AND k.gateway_uid=? AND k.active=1
                    AND g.conflict=0 AND n.conflict=0 AND g.boot>0 AND n.boot>0 LIMIT 1''',
                                (deployment_id, gateway_uid)).fetchone() is not None

    def install_recovery_authority(self, deployment_id, gateway_uid, public):
        if (not identity.valid_uid(deployment_id) or not identity.valid_uid(gateway_uid)
                or type(public) is not bytes or len(public) != RECOVERY_PUBLIC_BYTES or public[0] != 4):
            raise RemoteBackupError('node_gateway_recovery_authority_invalid')
        try:
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
        except ValueError:
            raise RemoteBackupError('node_gateway_recovery_authority_invalid') from None
        with self._transaction(None, write=True) as conn:
            physical = conn.execute('SELECT uid FROM identity_bindings WHERE origin=255 AND conflict=0 AND boot>0').fetchone()
            if physical != (gateway_uid,):
                raise RemoteBackupError('node_remote_backup_identity_invalid')
            current = _authority_key(conn, deployment_id, gateway_uid)
            if current is not None and current != public:
                raise RemoteBackupError('node_gateway_recovery_authority_changed')
            conn.execute(f'INSERT OR IGNORE INTO {RECOVERY_AUTHORITY_TABLE} VALUES(?,?,?)',
                         (deployment_id, gateway_uid, public))

    def deliver_recovery(self, deployment_id, send):
        if not identity.valid_uid(deployment_id):
            raise RemoteBackupError('node_remote_backup_identity_invalid')
        with self._transaction(None) as conn:
            if not _exists(conn, RECOVERY_TABLE):
                return False
            rows = conn.execute(f'''SELECT r.gateway_uid,r.node_id,r.device_uid,r.operation_id,r.boot_id,r.public_key
                FROM {RECOVERY_TABLE} r
                JOIN identity_bindings g ON g.origin=255 AND g.uid=r.gateway_uid AND g.first_seen=r.gateway_epoch
                JOIN identity_bindings n ON n.origin=r.node_id AND n.uid=r.device_uid AND n.first_seen=r.device_epoch
                WHERE r.deployment_id=? AND r.public_key IS NOT NULL AND r.delivered=0 AND r.next_at<=?
                    AND g.conflict=0 AND n.conflict=0 AND g.boot>0 AND n.boot>=r.boot_id
                ORDER BY r.next_at,r.node_id''', (deployment_id, self.clock()))
            row = next((row for row in rows if not _blocked(conn, row[1])), None)
            if row is None:
                return False
        gateway, node, uid, operation, boot, public = row
        target = Target(deployment_id, gateway, node, uid)
        with self._transaction(None, write=True) as conn:
            epochs = _epochs(conn, target)
            _recovery_row(conn, target, operation, epochs)
            now = self.clock()
            claimed = conn.execute(f'''UPDATE {RECOVERY_TABLE} SET next_at=?
                WHERE operation_id=? AND next_at<=? AND delivered=0''',
                                   (now + REQUEST_SECONDS, operation, now)).rowcount
        if not claimed:
            return False
        record = dict(node_id=node, device_uid=uid, boot_id=boot, public_key=public.hex())
        response = send(record)
        if not isinstance(response, dict) or response.get('state') != 'enrolled' or any(
                response.get(field) != value for field, value in record.items()):
            raise RemoteBackupError('node_gateway_recovery_receipt_invalid')
        with self._transaction(None, write=True) as conn:
            _recovery_row(conn, target, operation, _epochs(conn, target))
            conn.execute(f'UPDATE {RECOVERY_TABLE} SET delivered=1 WHERE operation_id=?', (operation,))
        return True

    def build_get(self, target, operation_id, request_id, mask=0, *, conn=None):
        _uint32(request_id, nonzero=True)
        _uint32(mask)
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            row = _job(transaction, target, operation_id, epochs)
            if row['state'] not in _ACTIVE_STATES:
                return None
            action = {'ack_pending': ACK, 'usb_ack_pending': USB_ACK}.get(row['state'], FETCH)
            if action == USB_ACK and self._registered_usb(transaction, target, epochs) != (operation_id, row['effective_hash']):
                self._finish_request(transaction, target, operation_id, 'usb_ack_deferred')
                return None
            key = self._key(transaction, target, epochs)
            if key is None:
                raise RemoteBackupError('node_remote_backup_key_unavailable')
            now = self.clock()
            if (row['request_id'], row['action']) == (request_id, action) and row['next_at'] > now:
                challenge = row['challenge']
                transaction.execute(f'UPDATE {WORK_TABLE} SET next_at=? WHERE deployment_id=? AND operation_id=?',
                                    (now + REQUEST_SECONDS, *_job_args(target, operation_id)))
            elif row['next_at'] > now:
                return None
            else:
                if mask:
                    raise RemoteBackupError('node_remote_backup_request_invalid')
                challenge = os.urandom(16)
                transaction.execute(f'''UPDATE {WORK_TABLE} SET request_id=?,challenge=?,action=?,next_at=?
                    WHERE deployment_id=? AND operation_id=?''',
                    (request_id, challenge, action, now + REQUEST_SECONDS, *_job_args(target, operation_id)))
            return _query(key, target, operation_id, challenge, request_id, mask, action,
                          usb_digest=row['effective_hash'] if action == USB_ACK else b'')

    def defer(self, target, operation_id, request_id, *, conn=None):
        _uint32(request_id, nonzero=True)
        with self._transaction(conn, write=True) as transaction:
            row = _job(transaction, target, operation_id, _epochs(transaction, target))
            if row['request_id'] == request_id:
                state = 'usb_ack_deferred' if row['action'] == USB_ACK else row['state']
                self._finish_request(transaction, target, operation_id, state, self.clock() + RETRY_SECONDS)

    @staticmethod
    def _finish_request(conn, target, operation_id, state, next_at=0):
        if state in ('reverted', 'failed', 'ack_pending', 'usb_captured') and _exists(conn, 'operational_events'):
            row = conn.execute(f"""SELECT p.id,p.transport FROM {WORK_TABLE} w JOIN config_push p ON p.id=w.push_id
                WHERE w.deployment_id=? AND w.operation_id=? AND w.state NOT IN ('ack_pending','usb_captured','delivered')""",
                _job_args(target, operation_id)).fetchone()
            if row:
                import operational_events
                applied = state in ('ack_pending', 'usb_captured')
                operational_events.append(conn, 'node.config.state', origin=target.node_id,
                    source='operation', device_uid=target.device_uid, level='info' if applied else 'error',
                    data=dict(operation_id=row[0], transport=row[1], state='applied' if applied else 'rejected',
                              reason=None if applied else state))
        conn.execute(f'''UPDATE {WORK_TABLE} SET state=?,request_id=NULL,challenge=NULL,action=NULL,next_at=?
            WHERE deployment_id=? AND operation_id=?''', (state, next_at, *_job_args(target, operation_id)))

    def _capture(self, conn, target, operation_id, raw, digest, state, boot=None):
        config = _configuration(target, raw, digest)
        try:
            self.outbox.enqueue(target.deployment_id, target.node_id, target.device_uid, config,
                                credentials_complete=True, operation_id=operation_id, conn=conn)
        except OutboxError as exc:
            code = ('node_remote_backup_operation_conflict' if exc.code == 'node_configuration_operation_conflict'
                    else 'node_remote_backup_queue_unavailable')
            raise RemoteBackupError(code) from None
        conn.execute(f'''UPDATE {WORK_TABLE} SET effective_hash=?,confirmed_boot=?
            WHERE deployment_id=? AND operation_id=?''', (digest, boot, *_job_args(target, operation_id)))
        # La lectura autenticada también resuelve un resultado de aplicación perdido.
        conn.execute(f'''UPDATE config_push SET state='done',detail=NULL,updated_ts=?
            WHERE origin=? AND state IN ('committing','failed','done') AND id=(
                SELECT push_id FROM {WORK_TABLE} WHERE deployment_id=? AND operation_id=? AND commit_hash IS NOT NULL
            )''', (self.clock(), target.node_id, *_job_args(target, operation_id)))
        self._finish_request(conn, target, operation_id, state)
        return state

    def capture_usb(self, target, operation_id, raw, expected_hash, *, conn):
        """Recibe el JSON y el comprobante ya verificados por USB por el llamador."""
        if conn is None:
            raise RemoteBackupError('node_remote_backup_transaction_required')
        digest = _sha_bytes(expected_hash)
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            row = _job(transaction, target, operation_id, epochs, required=False)
            if row is None:
                self._insert_work(transaction, target, epochs, operation_id, None, 'registered')
            elif row['state'] in ('reverted', 'failed') or row['effective_hash'] not in (None, digest):
                raise RemoteBackupError('node_remote_backup_operation_conflict')
            elif row['state'] in _CAPTURED_STATES:
                _configuration(target, raw, digest)
                return row['state']
            state = 'usb_captured'
            if (row is not None and row['commit_hash'] is not None and row['state'] != 'usb_required'
                    and self._key_or_usb(transaction, target, epochs) is not None):
                state = 'ack_pending'
            return self._capture(transaction, target, operation_id, raw, digest, state)

    def accept_response(self, target, operation_id, request_id, sealed, *, conn=None):
        _uint32(request_id, nonzero=True)
        if type(sealed) is not bytes or not 12 + RESPONSE.size + 16 <= len(sealed) <= MAX_RESPONSE_BYTES:
            raise RemoteBackupError('node_remote_backup_response_invalid')
        with self._transaction(conn, write=True) as transaction:
            epochs = _epochs(transaction, target)
            row = _job(transaction, target, operation_id, epochs)
            now = self.clock()
            if row['request_id'] != request_id or row['next_at'] <= now or row['action'] not in (FETCH, ACK, USB_ACK):
                raise RemoteBackupError('node_remote_backup_response_stale')
            key = self._key(transaction, target, epochs)
            if key is None:
                raise RemoteBackupError('node_remote_backup_key_unavailable')
            code, boot, digest, body = _open_response(
                key, target, operation_id, row['challenge'], request_id, row['action'], sealed)
            if (code not in (0, 1, 2, 3, 4, 5) or bool(body) != (code == 2)
                    or (code in (2, 5) and (boot == 0 or not any(digest)))):
                raise RemoteBackupError('node_remote_backup_response_invalid')
            if row['action'] == USB_ACK:
                if code != 5 or row['effective_hash'] != digest:
                    raise RemoteBackupError('node_remote_backup_response_invalid')
                state = 'delivered'
            elif row['action'] == ACK:
                if code == 0:
                    self._finish_request(transaction, target, operation_id, 'ack_pending', now + RETRY_SECONDS)
                    return 'ack_pending'
                if (code != 5 or row['effective_hash'] != digest
                        or row['confirmed_boot'] not in (None, boot)):
                    raise RemoteBackupError('node_remote_backup_response_invalid')
                state = 'delivered'
            elif code == 2:
                return self._capture(transaction, target, operation_id, body, digest, 'ack_pending', boot)
            else:
                state = 'usb_required' if code == 5 else _RESULT_STATES[code]
            retry_at = now + RETRY_SECONDS if state in ('pending', 'unknown') else 0
            self._finish_request(transaction, target, operation_id, state, retry_at)
            return state

    def status(self, target, operation_id, *, conn=None):
        with self._transaction(conn) as transaction:
            if not _exists(transaction, WORK_TABLE):
                return None
            row = _job(transaction, target, operation_id, _epochs(transaction, target), required=False)
            if row is None:
                return None
            return dict(operation_id=operation_id, push_id=row['push_id'], state=row['state'],
                        boot_id=row['confirmed_boot'])
