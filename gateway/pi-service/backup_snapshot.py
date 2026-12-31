"""Datos del Gateway que se pueden trasladar a un equipo de reemplazo."""

from __future__ import annotations

import json
from hashlib import file_digest, sha256
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from contextlib import closing, nullcontext
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import identity
from backup_radio_profile import (RADIO_KEY_MEMBER, RADIO_PROFILE_MEMBER, RadioBackupError,
                                  capture_radio_profile, read_radio_profile)
from gateway_recovery_link import RADIO_RECOVERY_KEYS_MEMBER, RADIO_RECOVERY_MEMBER, RadioRecovery
from node_config_outbox import (OUTBOX_TABLE, SYNC_HEAD_TABLE, OutboxError, ensure_schema,
                               export_backup_key, install_backup_key, read_backup_key, verify_backup_pending)
from protocol import valid_gateway_name, valid_oled_locale
from sqlite_contention import gateway_connect


DATABASE_MEMBER = 'gateway/data.sqlite3'
PREFERENCES_MEMBER = 'gateway/preferences.json'
NODE_CONFIG_KEY_MEMBER = 'gateway/node-config-outbox.key'
GATEWAY_MEMBERS = frozenset((DATABASE_MEMBER, PREFERENCES_MEMBER))
GATEWAY_OPTIONAL_MEMBERS = frozenset((RADIO_PROFILE_MEMBER, RADIO_KEY_MEMBER, RADIO_RECOVERY_MEMBER))
GATEWAY_ENCRYPTED_MEMBERS = frozenset((NODE_CONFIG_KEY_MEMBER, RADIO_RECOVERY_KEYS_MEMBER))
SCHEMA_VERSION = 1
BACKUP_TIMEOUT_S = 120
BACKUP_CHUNK_BYTES = 256 * 1024
BACKUP_MIN_INTERVAL_S = 0.040
BACKUP_MAX_INTERVAL_S = 0.052
NODE_CONFIG_TABLES = frozenset((SYNC_HEAD_TABLE, OUTBOX_TABLE))
HEALTH_TABLE = 'mqtt_health_outbox'
REPLACEMENT_TABLE = 'identity_node_replacements'
REPLACEMENT_FIELDS = ('operation_id', 'deployment_id', 'origin', 'previous_uid', 'uid',
                      'candidate_boot', 'candidate_tag', 'candidate_catalog', 'resolution_id',
                      'catalog_receipt_digest')
REPLACEMENT_COLUMNS = ', '.join(REPLACEMENT_FIELDS)
SCOPED_TABLES = NODE_CONFIG_TABLES | {REPLACEMENT_TABLE, HEALTH_TABLE, 'identity_node_activations'}

# Se conservan datos de nodos y trabajos de sincronización central confirmados.
# Las colas de control, sesiones de radio y la propia identidad del Gateway
# se reconstruyen con el hardware y las credenciales del equipo de destino.
PORTABLE_TABLES = {
    'identity_bindings': 'origin BETWEEN 1 AND 254',
    'identity_node_activations': 'deployment_id = ? AND origin BETWEEN 1 AND 254',
    HEALTH_TABLE: 'deployment_id = ? AND origin BETWEEN 1 AND 254',
    'identity_sightings': 'origin BETWEEN 1 AND 254',
    'identity_incidents': 'origin BETWEEN 1 AND 254',
    'identity_resolutions': 'origin BETWEEN 1 AND 254',
    REPLACEMENT_TABLE: "deployment_id = ? AND state = 'applied' AND resolution_id IS NOT NULL",
    'identity_catalogs': 'origin BETWEEN 1 AND 254',
    'identity_address_assignments': "state = 'confirmed'",
    'node_catalog': 'origin_id BETWEEN 1 AND 254',
    'node_locations': 'origin BETWEEN 1 AND 254',
    'buffer': 'origin_id BETWEEN 1 AND 254',
    'nbiot_sample_evidence': 'origin BETWEEN 1 AND 254',
    'sample_identity_conflicts': 'origin BETWEEN 1 AND 254',
    'operational_events': 'origin BETWEEN 1 AND 254',
    'bacnet_config': '1',
    'bacnet_points': '1',
    SYNC_HEAD_TABLE: 'scope = ? AND node_id BETWEEN 1 AND 254',
    OUTBOX_TABLE: "scope = ? AND node_id BETWEEN 1 AND 254 AND state NOT IN ('synced', 'discarded')",
}
REQUIRED_TABLES = frozenset(('identity_bindings', 'identity_catalogs', 'buffer'))
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')
DEVICE_UID = re.compile(r'[0-9a-f]{12}\Z')
OPERATION_ID = re.compile(r'[0-9a-f]{32}\Z')
CONFIG_HASH = re.compile(r'[0-9a-f]{64}\Z')


class GatewaySnapshotError(ValueError):
    """Error de compatibilidad o del estado local del Gateway."""


def _identifier(name: str) -> str:
    if not IDENTIFIER.fullmatch(name):
        raise GatewaySnapshotError('gateway_backup_schema_incompatible')
    return f'"{name}"'


def _database_uri(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise GatewaySnapshotError('gateway_backup_database_missing')
    return path.absolute().as_uri() + '?mode=ro'


def _tables(connection: sqlite3.Connection, schema: str) -> set[str]:
    return {row[1] for row in connection.execute(f'PRAGMA {_identifier(schema)}.table_list')
            if row[2] == 'table' and row[1] in PORTABLE_TABLES}


def _safe_preferences(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise GatewaySnapshotError('gateway_backup_preferences_invalid')
    preferences = {}
    if 'gateway_name' in raw:
        if not valid_gateway_name(raw['gateway_name']):
            raise GatewaySnapshotError('gateway_backup_preferences_invalid')
        preferences['gateway_name'] = raw['gateway_name'].strip()
    if 'locale' in raw:
        if not isinstance(raw['locale'], str) or not valid_oled_locale(raw['locale']):
            raise GatewaySnapshotError('gateway_backup_preferences_invalid')
        preferences['locale'] = raw['locale']
    if 'timezone' in raw:
        try:
            zone = raw['timezone']
            if not isinstance(zone, str):
                raise ValueError
            if zone != 'auto':
                ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise GatewaySnapshotError('gateway_backup_preferences_invalid') from error
        preferences['timezone'] = zone
    return preferences


def _load_preferences(path: Path) -> dict[str, str]:
    if path.is_symlink() or path.stat().st_size > 64 * 1024:
        raise GatewaySnapshotError('gateway_backup_preferences_invalid')
    try:
        return _safe_preferences(json.loads(path.read_text(encoding='utf-8')))
    except (ValueError, UnicodeError) as error:
        raise GatewaySnapshotError('gateway_backup_preferences_invalid') from error


def copy_database(database: Path, temporary: Path, *, background=False) -> None:
    """Fija una lectura coherente y limita la espera al crear o comprobar una copia."""
    previous = time.monotonic()
    deadline = previous + BACKUP_TIMEOUT_S
    sync_time = 0.0
    blocks = 0

    def progress(status: int, remaining: int, total: int) -> None:
        nonlocal previous, sync_time, blocks
        copied = time.monotonic()
        throttle = paced and status == sqlite3.SQLITE_OK and remaining and total > 4 * pages
        if throttle:
            # Se descarga solo el archivo temporal. Así se evitan las ráfagas de
            # escritura que retrasan las consultas simultáneas en la microSD.
            try:
                getattr(os, 'fdatasync', os.fsync)(pending.fileno())
            except OSError as error:
                raise GatewaySnapshotError('gateway_backup_database_failed') from error
        flushed = time.monotonic() if throttle else copied
        available = deadline - flushed
        if available <= 0:
            raise GatewaySnapshotError('gateway_backup_database_busy')
        if throttle:
            # La media de esta copia conserva el descanso de la tarjeta lenta sin
            # imponerlo al disco rápido. La sincronización no cuenta como descanso.
            sync_time += flushed - copied
            blocks += 1
            interval = min(BACKUP_MAX_INTERVAL_S, BACKUP_MIN_INTERVAL_S + sync_time / blocks)
            pause = min(interval - (copied - previous), available * pages / (2 * total))
            if pause > 0:
                time.sleep(pause)
            previous = time.monotonic()

    with closing(sqlite3.connect(_database_uri(database), uri=True)) as source:
        # En WAL se fija la lectura para que cada medida nueva no reinicie la copia.
        wal = source.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
        if wal:
            source.execute('BEGIN')
            source.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone()
        paced = background and wal
        pages = BACKUP_CHUNK_BYTES // source.execute('PRAGMA page_size').fetchone()[0] if paced else 256
        # El descriptor auxiliar se cierra después de SQLite para conservar sus bloqueos.
        output = temporary.open('xb') if paced else nullcontext()
        with output as pending, closing(sqlite3.connect(temporary)) as coherent:
            source.backup(coherent, pages=pages, progress=progress)


def _copy_database(database: Path, snapshot: Path, temporary: Path, deployment_id, include_pending: bool) -> bool:
    copy_database(database, temporary, background=True)
    with closing(sqlite3.connect(snapshot, isolation_level=None, uri=True)) as portable:
        portable.execute('PRAGMA trusted_schema = OFF')
        portable.execute('ATTACH DATABASE ? AS source', (_database_uri(temporary),))
        tables = _tables(portable, 'source')
        if not REQUIRED_TABLES <= tables:
            raise GatewaySnapshotError('gateway_backup_schema_incompatible')
        if deployment_id is None:
            tables -= SCOPED_TABLES
        if REPLACEMENT_TABLE in tables and not set(REPLACEMENT_FIELDS) <= _columns(portable, REPLACEMENT_TABLE, 'source'):
            tables.remove(REPLACEMENT_TABLE)
        if not include_pending:
            tables.discard(OUTBOX_TABLE)
        portable.execute('BEGIN')
        for table in sorted(tables):
            quoted = _identifier(table)
            parameters = (deployment_id,) if table in SCOPED_TABLES else ()
            where = PORTABLE_TABLES[table]
            if table in (OUTBOX_TABLE, REPLACEMENT_TABLE, HEALTH_TABLE) and not portable.execute(
                    f'SELECT 1 FROM source.{quoted} WHERE {where} LIMIT 1', parameters).fetchone():
                continue
            fields = REPLACEMENT_COLUMNS if table == REPLACEMENT_TABLE else '*'
            portable.execute(f'CREATE TABLE {quoted} AS SELECT {fields} FROM source.{quoted} '
                             f'WHERE {where}', parameters)
        if REPLACEMENT_TABLE in _tables(portable, 'main'):
            _validate_replacement_catalogs(portable, 'main', deployment_id)
        portable.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')
        portable.execute('COMMIT')
        return OUTBOX_TABLE in _tables(portable, 'main')


def capture_gateway(stage: Path, *, database: Path, preferences: Path, include_radio_profile=False,
                    include_radio_key=True, deployment_id: str | None = None, gateway_uid: str | None = None,
                    include_pending=False, include_radio_recovery_keys=False) -> dict[str, Path]:
    """Captura una instantánea SQLite coherente en un directorio privado."""
    snapshot = stage / DATABASE_MEMBER
    settings = stage / PREFERENCES_MEMBER
    snapshot.parent.mkdir(mode=0o700)
    temporary = snapshot.parent / 'sqlite-working-copy'
    try:
        radio = read_radio_profile(database) if include_radio_profile else None
        if any(value is not None and not _valid_device_uid(value) for value in (deployment_id, gateway_uid)):
            raise GatewaySnapshotError('gateway_backup_schema_incompatible')
        captured_pending = _copy_database(database, snapshot, temporary, deployment_id, include_pending)
        values = _load_preferences(preferences) if preferences.exists() else {}
        settings.write_text(json.dumps(values, sort_keys=True) + '\n', encoding='utf-8')
        files = {DATABASE_MEMBER: snapshot, PREFERENCES_MEMBER: settings}
        if captured_pending:
            key = stage / NODE_CONFIG_KEY_MEMBER
            export_backup_key(database, key)
            with closing(sqlite3.connect(_database_uri(snapshot), uri=True)) as captured:
                captured.row_factory = sqlite3.Row
                verify_backup_pending(captured.execute(f'SELECT * FROM {OUTBOX_TABLE}'), deployment_id, read_backup_key(key))
            files[NODE_CONFIG_KEY_MEMBER] = key
        if include_radio_profile:
            if include_radio_key and deployment_id is not None and gateway_uid is not None:
                try:
                    files.update(RadioRecovery(database).capture_backup(
                        stage, deployment=deployment_id, gateway=gateway_uid, current_key=bytes.fromhex(radio.key),
                        include_keys=include_radio_recovery_keys))
                except ValueError as error:
                    raise GatewaySnapshotError(str(error)) from None
            files.update(capture_radio_profile(stage, database, include_key=include_radio_key, previous=radio))
        return files
    except (RadioBackupError, OutboxError) as error:
        raise GatewaySnapshotError(str(error)) from None
    except sqlite3.Error as error:
        raise GatewaySnapshotError('gateway_backup_database_failed') from error
    finally:
        temporary.unlink(missing_ok=True)


def restore_preferences(stage: Path) -> dict[str, str]:
    """Devuelve preferencias portables previamente verificadas con la copia."""
    return _load_preferences(stage / PREFERENCES_MEMBER)


def _columns(connection: sqlite3.Connection, table: str, schema: str) -> set[str]:
    return {row[1] for row in connection.execute(
        f'PRAGMA {_identifier(schema)}.table_xinfo({_identifier(table)})') if row[6] == 0}


def _valid_device_uid(value) -> bool:
    return isinstance(value, str) and value != '000000000000' and DEVICE_UID.fullmatch(value) is not None


def _validate_sync_heads(target, deployment_id):
    rows = target.execute(f'''SELECT scope,node_id,device_uid,operation_id,revision,configuration_hash,
                           credentials_complete FROM backup.{SYNC_HEAD_TABLE} LIMIT 255''').fetchall()
    if len(rows) > 254:
        raise GatewaySnapshotError('gateway_backup_schema_incompatible')
    for scope, node, uid, operation, revision, digest, complete in rows:
        if (scope != deployment_id or type(node) is not int or not 1 <= node <= 254 or not _valid_device_uid(uid)
                or not isinstance(operation, str) or not OPERATION_ID.fullmatch(operation)
                or type(revision) is not int or revision < 1
                or not isinstance(digest, str) or not CONFIG_HASH.fullmatch(digest)
                or type(complete) is not int or complete not in (0, 1)):
            raise GatewaySnapshotError('gateway_backup_schema_incompatible')


def _restore_health(target, deployment_id):
    from buffer import HealthOutbox

    if target.execute("""SELECT 1 FROM backup.mqtt_health_outbox GROUP BY origin
            HAVING count(*)>? OR count(*)<>count(DISTINCT id) LIMIT 1""", (HealthOutbox.PER_NODE,)).fetchone():
        raise GatewaySnapshotError('gateway_backup_schema_incompatible')
    if target.execute("""SELECT 1 FROM main.mqtt_health_outbox
            WHERE origin IN (SELECT origin FROM backup.mqtt_health_outbox) LIMIT 1""").fetchone():
        raise GatewaySnapshotError('gateway_backup_target_not_empty')
    for origin, scope, gateway, payload in target.execute("""SELECT origin,deployment_id,gateway_uid,payload
            FROM backup.mqtt_health_outbox"""):
        try:
            report = json.loads(payload)
        except (ValueError, TypeError):
            raise GatewaySnapshotError('gateway_backup_schema_incompatible') from None
        if (scope != deployment_id or type(origin) is not int or not 1 <= origin <= 254
                or not _valid_device_uid(gateway) or not isinstance(report, dict)
                or report.get('deployment_id') != scope or report.get('node_id') != origin
                or not _valid_device_uid(report.get('device_uid'))):
            raise GatewaySnapshotError('gateway_backup_schema_incompatible')
    # Se conserva el Gateway de cada informe y se asignan los identificadores locales por orden de llegada.
    return target.execute("""INSERT INTO main.mqtt_health_outbox(origin,deployment_id,gateway_uid,payload)
        SELECT origin,deployment_id,gateway_uid,payload FROM backup.mqtt_health_outbox ORDER BY id""").rowcount


def _validate_replacement_catalogs(connection, schema, deployment_id):
    if ('identity_resolutions' not in _tables(connection, schema)
            or _columns(connection, REPLACEMENT_TABLE, schema) != set(REPLACEMENT_FIELDS)):
        raise GatewaySnapshotError('gateway_backup_schema_incompatible')
    quoted = _identifier(schema)
    fields = ', '.join(f'n.{field}' for field in REPLACEMENT_FIELDS)
    operations, resolutions = set(), set()
    rows = connection.execute(f'''SELECT {fields}, r.origin, r.uid, r.replaced_uid, r.reason
        FROM {quoted}.{REPLACEMENT_TABLE} n LEFT JOIN {quoted}.identity_resolutions r ON r.id=n.resolution_id''')
    for row in rows:
        replacement = identity.ReplacementCatalog(*row[:8])
        resolution, digest, *linked = row[8:]
        payload = identity.replacement_catalog_payload(replacement)
        if (payload is None or replacement.deployment_id != deployment_id or replacement.operation_id in operations
                or type(replacement.origin) is not int or type(replacement.candidate_boot) is not int
                or type(resolution) is not int or resolution < 1 or resolution in resolutions
                or linked != [replacement.origin, replacement.uid, replacement.previous_uid,
                              identity.REPLACEMENT_RESOLUTION]
                or digest is not None and digest != sha256(payload.encode('utf-8')).hexdigest()):
            raise GatewaySnapshotError('gateway_backup_schema_incompatible')
        operations.add(replacement.operation_id)
        resolutions.add(resolution)


def _authorize_restore(action, table, _column, schema, trigger):
    # El evento original del catálogo se recupera de la copia en esta transacción.
    if (action == sqlite3.SQLITE_INSERT and table == 'operational_events'
            and schema == 'main' and trigger == 'log_catalog_insert'):
        return sqlite3.SQLITE_IGNORE
    return sqlite3.SQLITE_OK


def merge_gateway_database(stage: Path, *, database: Path, operation: str | None = None,
                           deployment_id: str | None = None) -> dict[str, int]:
    """Importa los datos verificados durante el arranque de un Gateway nuevo."""
    snapshot = stage / DATABASE_MEMBER
    if database.is_symlink() or not database.is_file():
        raise GatewaySnapshotError('gateway_backup_target_missing')
    if operation is not None and (not isinstance(operation, str) or not re.fullmatch(r'[0-9a-f]{32}', operation)):
        raise GatewaySnapshotError('gateway_backup_operation_invalid')
    try:
        source_uri = _database_uri(snapshot)
        key_path = stage / NODE_CONFIG_KEY_MEMBER
        pending_key = read_backup_key(key_path) if os.path.lexists(key_path) else None
        if operation is not None:
            descriptor = os.open(snapshot, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise GatewaySnapshotError('gateway_backup_database_invalid')
                digest = file_digest(stream, 'sha256').hexdigest()
            if pending_key is not None:
                digest = sha256(bytes.fromhex(digest) + pending_key).hexdigest()
        with closing(gateway_connect(database, isolation_level=None, uri=True)) as target:
            target.execute('PRAGMA trusted_schema = OFF')
            target.execute('PRAGMA foreign_keys = ON')
            target.execute('ATTACH DATABASE ? AS backup', (source_uri,))
            target.execute('BEGIN IMMEDIATE')
            sources = _tables(target, 'backup')
            if sources & SCOPED_TABLES:
                if not _valid_device_uid(deployment_id):
                    raise GatewaySnapshotError('gateway_backup_schema_incompatible')
                if operation is not None:
                    digest = sha256(bytes.fromhex(digest) + deployment_id.encode('ascii')).hexdigest()
            if operation is not None:
                target.execute('''CREATE TABLE IF NOT EXISTS gateway_backup_imports (
                    operation TEXT PRIMARY KEY, digest TEXT NOT NULL, rows TEXT NOT NULL
                )''')
                marker = target.execute('SELECT digest,rows FROM gateway_backup_imports WHERE operation=?',
                                        (operation,)).fetchone()
                if marker is not None:
                    if marker[0] != digest:
                        raise GatewaySnapshotError('gateway_backup_operation_conflict')
                    if pending_key is not None:
                        install_backup_key(database, pending_key, target)
                    return json.loads(marker[1])
            if target.execute('PRAGMA backup.user_version').fetchone()[0] != SCHEMA_VERSION:
                raise GatewaySnapshotError('gateway_backup_schema_incompatible')
            if target.execute('PRAGMA backup.quick_check').fetchall() != [('ok',)]:
                raise GatewaySnapshotError('gateway_backup_database_invalid')
            if (OUTBOX_TABLE in sources) != (pending_key is not None):
                raise GatewaySnapshotError('gateway_backup_schema_incompatible')
            if sources & NODE_CONFIG_TABLES:
                ensure_schema(target)
            if not REQUIRED_TABLES <= sources or sources - _tables(target, 'main'):
                raise GatewaySnapshotError('gateway_backup_schema_incompatible')
            target.set_authorizer(_authorize_restore)
            counts = {}
            for table in PORTABLE_TABLES:
                if table not in sources:
                    continue
                where = PORTABLE_TABLES[table]
                quoted = _identifier(table)
                parameters = (deployment_id,) if table in SCOPED_TABLES else ()
                if table == REPLACEMENT_TABLE:
                    _validate_replacement_catalogs(target, 'backup', deployment_id)
                    if not set(REPLACEMENT_FIELDS) <= _columns(target, table, 'main'):
                        raise GatewaySnapshotError('gateway_backup_schema_incompatible')
                if target.execute(f'SELECT 1 FROM main.{quoted} WHERE {where} LIMIT 1', parameters).fetchone():
                    raise GatewaySnapshotError('gateway_backup_target_not_empty')
                if table == REPLACEMENT_TABLE:
                    counts[table] = target.execute(f'''INSERT INTO main.{quoted} ({REPLACEMENT_COLUMNS}, owner, state)
                        SELECT {REPLACEMENT_COLUMNS}, '', 'applied' FROM backup.{quoted}''').rowcount
                    continue
                columns = _columns(target, table, 'backup')
                if not columns or columns != _columns(target, table, 'main'):
                    raise GatewaySnapshotError('gateway_backup_schema_incompatible')
                if table == HEALTH_TABLE:
                    counts[table] = _restore_health(target, deployment_id)
                    continue
                if table == SYNC_HEAD_TABLE:
                    _validate_sync_heads(target, deployment_id)
                elif table == OUTBOX_TABLE:
                    pending = target.cursor()
                    pending.row_factory = sqlite3.Row
                    verify_backup_pending(pending.execute(f'SELECT * FROM backup.{quoted}'), deployment_id, pending_key)
                fields = ', '.join(_identifier(column) for column in sorted(columns))
                counts[table] = target.execute(
                    f'INSERT INTO main.{quoted} ({fields}) '
                    f'SELECT {fields} FROM backup.{quoted} WHERE {where}', parameters).rowcount
            if pending_key is not None:
                target.execute(f'''UPDATE main.{OUTBOX_TABLE} SET next_at=0, lease_token=NULL,
                    state='pending'
                    WHERE scope=? AND state IN ('pending', 'retrying', 'sending')''', (deployment_id,))
            if operation is not None:
                target.execute('INSERT INTO gateway_backup_imports VALUES (?,?,?)',
                               (operation, digest, json.dumps(counts, sort_keys=True)))
            if pending_key is not None:
                install_backup_key(database, pending_key, target)
            target.execute('COMMIT')
            return counts
    except OutboxError as error:
        raise GatewaySnapshotError(str(error)) from None
    except sqlite3.Error as error:
        raise GatewaySnapshotError('gateway_backup_database_failed') from error
