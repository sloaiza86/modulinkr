"""Cola de configuraciones confirmadas que esperan la recepción del Servidor."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import closing, contextmanager
import hmac
import json
from math import isfinite
import os
from pathlib import Path
import re
import sqlite3
from sqlite_contention import gateway_connect, transaction as write_scope
import stat
from tempfile import NamedTemporaryFile
import time
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from mesh_config import public_configuration_hash


OUTBOX_TABLE = 'node_config_outbox'
SYNC_HEAD_TABLE = 'node_config_sync_head'
KEY_RELATIVE_PATH = Path('node-config-outbox/key')
MAX_CONFIG_BYTES = 16_384
MAX_REVISION = 2**63 - 1
LEASE_SECONDS = 60
_UID = re.compile(r'[0-9a-f]{12}')
_OPERATION = re.compile(r'[0-9a-f]{32}')
_DIGEST = re.compile(r'[0-9a-f]{64}')
_SERVER_CODES = frozenset((
    'node_configuration_revision_conflict', 'node_configuration_device_mismatch',
    'node_configuration_operation_conflict', 'node_configuration_invalid',
    'node_configuration_credentials_incomplete', 'node_configuration_too_large',
    'node_configuration_gateway_required', 'api_deployment_mismatch',
))
_PENDING_STATES = frozenset(('pending', 'sending', 'retrying', 'conflict', 'failed', 'archived'))
_PENDING_CODES = _SERVER_CODES | {
    'node_configuration_delivery_unavailable', 'node_configuration_receipt_invalid',
    'node_configuration_queue_key_unavailable', 'node_configuration_queue_unreadable',
}
_PENDING_COLUMNS = frozenset((
    'id', 'scope', 'node_id', 'device_uid', 'operation_id', 'expected_revision', 'request_mac',
    'encrypted', 'state', 'code', 'attempts', 'next_at', 'lease_token',
))
_BODY_FIELDS = frozenset(('device_uid', 'configuration', 'credentials_complete', 'expected_revision',
                          'previous_device_uid'))
_ADOPTION_FIELDS = frozenset(('expected_backup', 'source_operation_id'))
_REVISION_FIELDS = frozenset(('revision', 'device_uid', 'operation_id', 'configuration_hash'))
_KEY_ERROR = 'node_configuration_queue_key_unavailable'
_BACKUP_ERROR = 'node_configuration_queue_unreadable'


class OutboxError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class OutboxDeliveryError(Exception):
    """Traslada únicamente un código permitido y el estado HTTP del adaptador."""

    def __init__(self, status: int, code: str = ''):
        self.status = status
        self.code = code if code in _SERVER_CODES else 'node_configuration_delivery_unavailable'
        super().__init__(self.code)


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {OUTBOX_TABLE} (
        id INTEGER PRIMARY KEY,
        scope TEXT NOT NULL, node_id INTEGER NOT NULL,
        device_uid TEXT NOT NULL, operation_id TEXT NOT NULL,
        expected_revision INTEGER, request_mac BLOB NOT NULL, encrypted BLOB,
        state TEXT NOT NULL DEFAULT 'pending', code TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        next_at REAL NOT NULL DEFAULT 0, lease_token TEXT,
        UNIQUE(scope, operation_id)
    )''')
    conn.execute(f'''CREATE INDEX IF NOT EXISTS node_config_outbox_unresolved
        ON {OUTBOX_TABLE}(scope, node_id, id) WHERE state NOT IN ('synced', 'discarded')''')
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {SYNC_HEAD_TABLE} (
        scope TEXT NOT NULL, node_id INTEGER NOT NULL,
        device_uid TEXT NOT NULL, operation_id TEXT NOT NULL,
        revision INTEGER NOT NULL, configuration_hash TEXT NOT NULL,
        credentials_complete INTEGER NOT NULL,
        PRIMARY KEY(scope, node_id)
    )''')


def _valid_uid(value):
    return isinstance(value, str) and _UID.fullmatch(value) and value != '000000000000'


def _validate_node(scope, node_id):
    if not _valid_uid(scope) or type(node_id) is not int or not 1 <= node_id <= 254:
        raise OutboxError('node_configuration_invalid')


def _canonical_json(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(',', ':')).encode('utf-8')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise OutboxError('node_configuration_invalid') from None


def _authentication_data(scope, node_id, operation_id):
    return f'node-config-outbox-v1:{scope}:{node_id}:{operation_id}'.encode('ascii')


def _request_mac(key, binding, data):
    return hmac.digest(key, b'node-config-outbox-request-v1\0' + binding + b'\0' + data, 'sha256')


def _valid_revision(value):
    return value is None or type(value) is int and 0 <= value < MAX_REVISION


def _configuration_body(scope, node_id, device_uid, configuration, *, credentials_complete, expected_revision,
                        previous_device_uid, expected_backup=None, source_operation_id=None):
    if (not _valid_uid(device_uid) or type(credentials_complete) is not bool
            or not isinstance(configuration, dict) or not _valid_revision(expected_revision)
            or (previous_device_uid is not None and (not _valid_uid(previous_device_uid)
                or previous_device_uid == device_uid or not credentials_complete or not expected_revision))):
        raise OutboxError('node_configuration_invalid')
    node = configuration.get('node')
    if (not isinstance(node, dict) or type(node.get('id')) is not int or node['id'] != node_id
            or node.get('deployment_id') != scope or node.get('device_uid', device_uid) != device_uid):
        raise OutboxError('node_configuration_invalid')
    if len(_canonical_json(configuration)) > MAX_CONFIG_BYTES:
        raise OutboxError('node_configuration_too_large')
    body = dict(device_uid=device_uid, configuration=configuration, credentials_complete=credentials_complete,
                expected_revision=expected_revision, previous_device_uid=previous_device_uid)
    if expected_backup is not None or source_operation_id is not None:
        if (not isinstance(expected_backup, dict) or expected_backup.keys() != _REVISION_FIELDS
                or type(expected_backup['revision']) is not int or expected_backup['revision'] != expected_revision
                or expected_backup['revision'] <= 0 or expected_backup['device_uid'] != (previous_device_uid or device_uid)
                or not isinstance(expected_backup['operation_id'], str)
                or not _OPERATION.fullmatch(expected_backup['operation_id'])
                or not isinstance(expected_backup['configuration_hash'], str)
                or not _DIGEST.fullmatch(expected_backup['configuration_hash'])
                or not isinstance(source_operation_id, str) or not _OPERATION.fullmatch(source_operation_id)):
            raise OutboxError('node_configuration_invalid')
        body.update(expected_backup=expected_backup, source_operation_id=source_operation_id)
    return _canonical_json(body)


def _read_key(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), 'rb') as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != 32):
            raise OutboxError(_KEY_ERROR)
        key = source.read(33)
    if len(key) != 32:
        raise OutboxError(_KEY_ERROR)
    return key


def _check_key_directory(path, *, create):
    if create:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    info = path.parent.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise OutboxError(_KEY_ERROR)


def _sync_key_directories(path):
    for directory in (path.parent, path.parent.parent):
        descriptor = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _publish_key(path, key):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temp_path = temporary.name
        try:
            os.fchmod(temporary.fileno(), 0o600)
            temporary.write(key)
            temporary.flush()
            os.fsync(temporary.fileno())
            try:
                os.link(temp_path, path, follow_symlinks=False)
            except FileExistsError:
                pass
        finally:
            os.unlink(temp_path)


def _load_key(path: Path, *, create: bool):
    try:
        _check_key_directory(path, create=create)
        try:
            key = _read_key(path)
        except FileNotFoundError:
            if not create:
                raise
            _publish_key(path, AESGCM.generate_key(bit_length=256))
            key = _read_key(path)
        if create:
            _sync_key_directories(path)
        return key
    except OSError:
        raise OutboxError(_KEY_ERROR) from None


def read_backup_key(path: Path) -> bytes:
    return _load_key(path, create=False)


def _install_key(path, key, *, create_directory):
    if type(key) is not bytes or len(key) != 32:
        raise OutboxError(_KEY_ERROR)
    try:
        _check_key_directory(path, create=create_directory)
        try:
            existing = _read_key(path)
        except FileNotFoundError:
            _publish_key(path, key)
            existing = _read_key(path)
        if not hmac.compare_digest(existing, key):
            raise OutboxError('node_configuration_queue_key_conflict')
        _sync_key_directories(path)
    except OSError:
        raise OutboxError(_KEY_ERROR) from None


def export_backup_key(database: Path, destination: Path) -> None:
    key = read_backup_key(database.parent / KEY_RELATIVE_PATH)
    _install_key(destination, key, create_directory=False)


def check_backup_key(database: Path, key: bytes) -> None:
    path = database.parent / KEY_RELATIVE_PATH
    try:
        _check_key_directory(path, create=False)
        existing = _read_key(path)
    except FileNotFoundError:
        return
    except OSError:
        raise OutboxError(_KEY_ERROR) from None
    if not hmac.compare_digest(existing, key):
        raise OutboxError('node_configuration_queue_key_conflict')


def install_backup_key(database: Path, key: bytes, conn: sqlite3.Connection) -> None:
    if not conn.in_transaction:
        raise OutboxError('node_configuration_queue_transaction_required')
    # La clave se sincroniza antes de confirmar SQLite. Un reintento conserva la misma clave.
    _install_key(database.parent / KEY_RELATIVE_PATH, key, create_directory=True)


def has_pending_backup(conn: sqlite3.Connection, scope: str) -> bool:
    if not _valid_uid(scope):
        raise OutboxError('node_configuration_invalid')
    if not conn.execute("SELECT 1 FROM sqlite_schema WHERE name=? AND type='table'", (OUTBOX_TABLE,)).fetchone():
        return False
    return conn.execute(f"SELECT 1 FROM {OUTBOX_TABLE} WHERE scope=? AND state NOT IN ('synced','discarded') LIMIT 1",
                        (scope,)).fetchone() is not None


def _verify_pending_row(row, scope, key, cipher):
    if set(row.keys()) != _PENDING_COLUMNS or row['scope'] != scope:
        raise OutboxError(_BACKUP_ERROR)
    node_id, operation = row['node_id'], row['operation_id']
    row_id, state, code = row['id'], row['state'], row['code']
    attempts, next_at, lease = row['attempts'], row['next_at'], row['lease_token']
    expected, mac, encrypted = row['expected_revision'], row['request_mac'], row['encrypted']
    _validate_node(scope, node_id)
    if (type(row_id) is not int or not 1 <= row_id <= MAX_REVISION
            or not isinstance(operation, str) or not _OPERATION.fullmatch(operation)
            or state not in _PENDING_STATES or (code is not None and code not in _PENDING_CODES)
            or type(attempts) is not int or not 0 <= attempts < MAX_REVISION
            or type(next_at) not in (int, float) or not isfinite(next_at) or next_at < 0
            or (state in ('sending', 'retrying')) != (next_at > 0)
            or (state == 'sending') != (lease is not None)
            or (lease is not None and (not isinstance(lease, str) or not _OPERATION.fullmatch(lease)))
            or (state not in ('pending', 'archived') and not attempts) or (attempts and expected is None)
            or (state == 'archived' and (attempts or expected is not None or code is not None))
            or (state in ('retrying', 'conflict', 'failed') and code is None)
            or not _valid_revision(expected)
            or type(mac) is not bytes or len(mac) != 32
            or type(encrypted) is not bytes or not 28 < len(encrypted) <= MAX_CONFIG_BYTES + 512):
        raise OutboxError(_BACKUP_ERROR)
    binding = _authentication_data(scope, node_id, operation)
    data = cipher.decrypt(encrypted[:12], encrypted[12:], binding)
    body = json.loads(data)
    if (not isinstance(body, dict) or body.keys() not in (_BODY_FIELDS, _BODY_FIELDS | _ADOPTION_FIELDS)
            or body['device_uid'] != row['device_uid']):
        raise OutboxError(_BACKUP_ERROR)
    # El primer intento puede completar la revisión que no se fijó al encolar.
    original_revision = body['expected_revision']
    if (((original_revision is not None or not attempts) and original_revision != expected)
            or _configuration_body(scope, node_id, **body) != data
            or not hmac.compare_digest(mac, _request_mac(key, binding, data))):
        raise OutboxError(_BACKUP_ERROR)
    return row_id, operation


def verify_backup_pending(rows: Iterable[Mapping[str, object] | sqlite3.Row], scope: str, key: bytes) -> None:
    if not _valid_uid(scope):
        raise OutboxError(_BACKUP_ERROR)
    if type(key) is not bytes or len(key) != 32:
        raise OutboxError(_KEY_ERROR)
    cipher = AESGCM(key)
    ids, operations = set(), set()
    try:
        for row in rows:
            row_id, operation = _verify_pending_row(row, scope, key, cipher)
            if row_id in ids or operation in operations:
                raise OutboxError(_BACKUP_ERROR)
            ids.add(row_id)
            operations.add(operation)
    except (AttributeError, IndexError, InvalidTag, KeyError, OverflowError, TypeError, ValueError, RecursionError):
        raise OutboxError(_BACKUP_ERROR) from None


class NodeConfigOutbox:
    def __init__(self, db_path: Path | str, *, key_path: Path | str | None = None, clock=time.time):
        self.db_path = Path(db_path)
        self.key_path = Path(key_path) if key_path is not None else self.db_path.parent / KEY_RELATIVE_PATH
        self.clock = clock

    @contextmanager
    def _connection(self, *, write=False):
        try:
            with closing(gateway_connect(self.db_path, timeout=2)) as conn, conn:
                conn.row_factory = sqlite3.Row
                if write:
                    conn.execute('PRAGMA synchronous=FULL')
                    conn.execute('BEGIN IMMEDIATE')
                    ensure_schema(conn)
                else:
                    conn.execute('BEGIN')
                yield conn
        except sqlite3.Error:
            raise OutboxError('node_configuration_queue_unavailable') from None

    def initialize(self):
        """Prepara las tablas para consultas antes de la primera entrega."""
        with self._connection(write=True):
            pass

    @contextmanager
    def _transaction(self, conn):
        if conn is not None and not conn.in_transaction:
            raise OutboxError('node_configuration_queue_transaction_required')
        try:
            with (self._connection(write=True) if conn is None else write_scope(conn)) as transaction:
                if conn is not None:
                    ensure_schema(transaction)
                yield transaction
        except sqlite3.Error:
            raise OutboxError('node_configuration_queue_unavailable') from None

    def enqueue(self, scope, node_id, device_uid, configuration, *, credentials_complete,
                operation_id, expected_revision=None, previous_device_uid=None, expected_backup=None,
                source_operation_id=None, conn=None):
        """Registra el cambio en una transacción propia o en la que confirma al nodo."""
        _validate_node(scope, node_id)
        if not isinstance(operation_id, str) or not _OPERATION.fullmatch(operation_id):
            raise OutboxError('node_configuration_invalid')
        data = _configuration_body(scope, node_id, device_uid, configuration, credentials_complete=credentials_complete,
                                   expected_revision=expected_revision, previous_device_uid=previous_device_uid,
                                   expected_backup=expected_backup, source_operation_id=source_operation_id)
        binding = _authentication_data(scope, node_id, operation_id)
        with self._transaction(conn) as transaction:
            key = _load_key(self.key_path, create=not transaction.execute(
                f'SELECT 1 FROM {OUTBOX_TABLE} LIMIT 1').fetchone())
            request_mac = _request_mac(key, binding, data)
            existing = transaction.execute(f'''SELECT request_mac FROM {OUTBOX_TABLE}
                WHERE scope=? AND operation_id=?''', (scope, operation_id)).fetchone()
            if existing is not None:
                if not hmac.compare_digest(existing[0], request_mac):
                    raise OutboxError('node_configuration_operation_conflict')
            else:
                nonce = os.urandom(12)
                encrypted = nonce + AESGCM(key).encrypt(nonce, data, binding)
                transaction.execute(f'''INSERT INTO {OUTBOX_TABLE}(
                    scope,node_id,device_uid,operation_id,expected_revision,request_mac,encrypted)
                    VALUES(?,?,?,?,?,?,?)''',
                    (scope, node_id, device_uid, operation_id, expected_revision, request_mac, encrypted))
        return operation_id

    def adoption_source(self, scope, node_id, operation_id, encrypted):
        key = _load_key(self.key_path, create=False)
        binding = _authentication_data(scope, node_id, operation_id)
        try:
            body = json.loads(AESGCM(key).decrypt(encrypted[:12], encrypted[12:], binding))
            return body.get('source_operation_id')
        except (InvalidTag, ValueError, TypeError, AttributeError, RecursionError):
            raise OutboxError(_BACKUP_ERROR) from None

    def _claim(self, scope):
        now = self.clock()
        # El sondeo vacío no debe competir con la radio por el turno de escritura.
        # La reserva posterior vuelve a comprobar el estado dentro de la transacción.
        with self._connection() as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (OUTBOX_TABLE,)).fetchone() and not conn.execute(
                    f"""SELECT 1 FROM {OUTBOX_TABLE} WHERE scope=? AND next_at<=?
                        AND state IN ('pending','retrying','sending') LIMIT 1""", (scope, now)).fetchone():
                return None
        with self._connection(write=True) as conn:
            # La recaptura de la misma operación conserva la base que verifica el Servidor.
            row = conn.execute(f'''SELECT q.*, coalesce(q.expected_revision,
                CASE WHEN h.operation_id=q.operation_id AND h.device_uid=q.device_uid
                     THEN h.revision-1 ELSE h.revision END, 0) AS revision_base,
                h.revision AS confirmed_revision, h.device_uid AS confirmed_device_uid,
                h.operation_id AS confirmed_operation_id, h.configuration_hash AS confirmed_configuration_hash
                FROM {OUTBOX_TABLE} q LEFT JOIN {SYNC_HEAD_TABLE} h USING(scope,node_id)
                WHERE q.scope=? AND q.state IN ('pending','retrying','sending') AND q.next_at<=?
                  AND q.id=(SELECT min(p.id) FROM {OUTBOX_TABLE} p
                            WHERE p.scope=q.scope AND p.node_id=q.node_id
                              AND p.state NOT IN ('synced','discarded','archived'))
                ORDER BY q.id LIMIT 1''', (scope, now)).fetchone()
            if row is None:
                return None
            token = uuid4().hex
            conn.execute(f'''UPDATE {OUTBOX_TABLE} SET state='sending', expected_revision=?,
                lease_token=?, next_at=?, attempts=attempts+1 WHERE id=?''',
                (row['revision_base'], token, now + LEASE_SECONDS, row['id']))
        return row, token

    @staticmethod
    def _valid_receipt(receipt, row, configuration_hash, credentials_complete):
        return (isinstance(receipt, dict) and type(receipt.get('revision')) is int
                and receipt['revision'] == row['revision_base'] + 1
                and type(receipt.get('node_id')) is int and receipt['node_id'] == row['node_id']
                and receipt.get('operation_id') == row['operation_id']
                and receipt.get('device_uid') == row['device_uid']
                and type(receipt.get('credentials_complete')) is bool
                and (not credentials_complete or receipt['credentials_complete'])
                and receipt.get('configuration_hash') == configuration_hash)

    def _close(self, row, token, state, code=None, receipt=None, *, replace_confirmed=False):
        next_at = self.clock() + min(300, 2 ** min(9, row['attempts'] + 1)) if state == 'retrying' else 0
        with self._connection(write=True) as conn:
            updated = conn.execute(f'''UPDATE {OUTBOX_TABLE} SET state=?, code=?, next_at=?,
                lease_token=NULL, encrypted=CASE WHEN ?='synced' THEN NULL ELSE encrypted END
                WHERE id=? AND lease_token=?''', (state, code, next_at, state, row['id'], token))
            if updated.rowcount == 0:
                return None
            if receipt is not None:
                conn.execute(f'''INSERT INTO {SYNC_HEAD_TABLE}(
                    scope,node_id,device_uid,operation_id,revision,configuration_hash,credentials_complete)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(scope,node_id) DO UPDATE SET
                    device_uid=excluded.device_uid, operation_id=excluded.operation_id,
                    revision=excluded.revision, configuration_hash=excluded.configuration_hash,
                    credentials_complete=excluded.credentials_complete
                    WHERE excluded.revision>{SYNC_HEAD_TABLE}.revision OR (
                        ? AND ({SYNC_HEAD_TABLE}.revision, {SYNC_HEAD_TABLE}.device_uid,
                            {SYNC_HEAD_TABLE}.operation_id, {SYNC_HEAD_TABLE}.configuration_hash)=(?,?,?,?))''',
                    (row['scope'], row['node_id'], row['device_uid'], row['operation_id'],
                     receipt['revision'], receipt['configuration_hash'], receipt['credentials_complete'],
                     replace_confirmed, row['confirmed_revision'], row['confirmed_device_uid'],
                     row['confirmed_operation_id'], row['confirmed_configuration_hash']))
        return dict(node_id=row['node_id'], operation_id=row['operation_id'], state=state, code=code)

    def deliver_one(self, scope, send, *, read_revision=None):
        """Entrega a un adaptador con tiempo de espera menor a la concesión local."""
        if not _valid_uid(scope):
            raise OutboxError('node_configuration_invalid')
        claim = self._claim(scope)
        if claim is None:
            return None
        row, token = claim
        try:
            key = _load_key(self.key_path, create=False)
        except OutboxError as exc:
            return self._close(row, token, 'retrying', exc.code)
        try:
            data = row['encrypted']
            binding = _authentication_data(scope, row['node_id'], row['operation_id'])
            body = json.loads(AESGCM(key).decrypt(data[:12], data[12:], binding))
            configuration_hash = public_configuration_hash(_canonical_json(body['configuration']))
            credentials_complete = body['credentials_complete']
            explicit_revision = body['expected_revision'] is not None
        except (InvalidTag, ValueError, TypeError, KeyError):
            return self._close(row, token, 'failed', 'node_configuration_queue_unreadable')
        try:
            # Una adopción explícita ya comprobó su base en el Servidor.
            if (read_revision is not None and not explicit_revision
                    and row['confirmed_revision'] == row['revision_base']):
                remote = read_revision(row['node_id'], row['revision_base'])
                if remote is None or any(remote.get(field) != row['confirmed_' + field] for field in _REVISION_FIELDS):
                    raise OutboxDeliveryError(409, 'node_configuration_revision_conflict')
            body.pop('source_operation_id', None)
            body.update(operation_id=row['operation_id'], expected_revision=row['revision_base'])
            receipt = send(row['node_id'], body)
        except OutboxDeliveryError as exc:
            if exc.status == 409:
                return self._close(row, token, 'conflict', exc.code)
            if 400 <= exc.status < 500 and exc.status not in (408, 425, 429):
                return self._close(row, token, 'failed', exc.code)
            return self._close(row, token, 'retrying', exc.code)
        except OSError:
            return self._close(row, token, 'retrying', 'node_configuration_delivery_unavailable')
        if not self._valid_receipt(receipt, row, configuration_hash, credentials_complete):
            return self._close(row, token, 'retrying', 'node_configuration_receipt_invalid')
        replace_confirmed = False
        if (explicit_revision and read_revision is not None and row['confirmed_revision'] is not None
                and receipt['revision'] <= row['confirmed_revision']
                and any(receipt[field] != row['confirmed_' + field] for field in _REVISION_FIELDS)):
            # Un recibo reenviado puede pertenecer a una revisión anterior de la misma rama.
            try:
                latest = read_revision(row['node_id'], None)
            except OutboxDeliveryError as exc:
                return self._close(row, token, 'retrying', exc.code)
            except OSError:
                return self._close(row, token, 'retrying', 'node_configuration_delivery_unavailable')
            replace_confirmed = latest is not None and all(
                latest.get(field) == receipt[field] for field in _REVISION_FIELDS)
        return self._close(row, token, 'synced', receipt=receipt, replace_confirmed=replace_confirmed)

    def status(self, scope, node_id):
        """Devuelve el estado visible y la última revisión recibida, sin contenido."""
        _validate_node(scope, node_id)
        with self._connection() as conn:
            confirmed = conn.execute(f'''SELECT revision,device_uid,operation_id,configuration_hash,credentials_complete
                FROM {SYNC_HEAD_TABLE} WHERE scope=? AND node_id=?''', (scope, node_id)).fetchone()
            pending = conn.execute(f'''SELECT state,code,operation_id,count(*) OVER () AS pending_count
                FROM {OUTBOX_TABLE} WHERE scope=? AND node_id=? AND state NOT IN ('synced','discarded','archived')
                ORDER BY id LIMIT 1''', (scope, node_id)).fetchone()
        metadata = dict(confirmed) if confirmed else None
        if metadata is not None:
            metadata['credentials_complete'] = bool(metadata['credentials_complete'])
        return dict(node_id=node_id, confirmed=metadata, pending=dict(pending) if pending else None)

    def dismiss_conflict(self, scope, node_id, operation_id, *, conn=None):
        """Retira una operación terminal por decisión del operador. Conserva su identidad."""
        _validate_node(scope, node_id)
        if not isinstance(operation_id, str) or not _OPERATION.fullmatch(operation_id):
            raise OutboxError('node_configuration_invalid')
        with self._transaction(conn) as transaction:
            result = transaction.execute(f'''UPDATE {OUTBOX_TABLE} SET state='discarded', encrypted=NULL
                WHERE scope=? AND node_id=? AND operation_id=? AND state IN ('conflict','failed')''',
                (scope, node_id, operation_id))
            return result.rowcount == 1
