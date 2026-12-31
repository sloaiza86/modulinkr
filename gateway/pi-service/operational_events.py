"""Registro inmutable de operaciones y cambios observados del despliegue."""
from __future__ import annotations

from sqlite_contention import transaction
import hashlib
from contextlib import closing
from itertools import chain
import json
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
from sqlite_contention import gateway_connect, is_busy
import time
import uuid

WRITE_FILTER = "substr(code,1,6) COLLATE NOCASE='write.'"
# La copia se abre con trusted_schema desactivado. El índice solo acota los
# candidatos con funciones de texto. Las claves escapadas pasan al filtro JSON.
CONTROL_FILTER = rf"""({WRITE_FILTER} OR instr(data_json,'"action_')
    OR instr(data_json,'"device"') OR instr(data_json,'\u'))"""
FIRMWARE_FAILURES = "code IN ('firmware.usb.failed', 'firmware.campaign.blocked')"

FIELDS = frozenset(('operation_id', 'action_key', 'action_fingerprint', 'device',
    'state', 'previous', 'current', 'transport', 'publisher', 'path', 'value',
    'modbus_status', 'exception', 'reason', 'planned', 'boot_id', 'session',
    'name', 'node_name', 'kind', 'unit', 'version', 'config_hash', 'source_at'))
NESTED_FIELDS = frozenset(('fault','reset_reason','boots','probes','reinits','resets','reboots',
    'counters_since','transport','publisher','path','report_id','phase','cause','missing','total'))

def safe_details(value):
    if isinstance(value, dict):
        return not (set(value) - NESTED_FIELDS) and all(safe_details(item) for item in value.values())
    if isinstance(value, list):
        return all(safe_details(item) for item in value)
    return value is None or type(value) in (str, int, float, bool)

CODE = re.compile(r'^[a-z][a-z0-9_.-]{0,95}$')
MAINTENANCE_STATE = Path('/var/lib/modulinkr-maintenance/operation.json')
AUTO_UID = object()
DETAIL_SECONDS = 15 * 60
DETAIL_FIELDS = {
    'gateway': {'radio_ready', 'mqtt_connected', 'received', 'dropped', 'acknowledged'},
    'web': {'status', 'duration_ms', 'write'},
    'wifi': {'available', 'connected', 'hotspot', 'reconnecting', 'display_sent'},
    'bacnet': {'enabled', 'interfaces', 'points', 'errors'},
}
TRACE = logging.getLogger('modulinkr.diagnostic')
TRACE.setLevel(logging.DEBUG)


def initialize(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS diagnostic_detail(service TEXT PRIMARY KEY, started_at INTEGER NOT NULL)')
    conn.execute('''CREATE TABLE IF NOT EXISTS operational_events(
        event_id TEXT PRIMARY KEY, occurred_at REAL NOT NULL,
        observed_at REAL NOT NULL, origin INTEGER NOT NULL,
        device_uid TEXT, code TEXT NOT NULL, level TEXT NOT NULL,
        source TEXT NOT NULL, data_json TEXT NOT NULL,
        published INTEGER NOT NULL DEFAULT 0,
        stored INTEGER NOT NULL DEFAULT 0,
        last_published REAL NOT NULL DEFAULT 0)''')
    conn.execute('CREATE INDEX IF NOT EXISTS operational_events_origin_time '
                 'ON operational_events(origin,occurred_at,event_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS operational_events_queue '
                 'ON operational_events(stored,last_published)')
    conn.execute('CREATE TABLE IF NOT EXISTS operational_checkpoints('
                 'key TEXT PRIMARY KEY, signature TEXT NOT NULL, source_at REAL NOT NULL)')


def append(conn, code, *, origin=255, source='gateway', data=None,
           level='info', occurred_at=None, observed_at=None, event_id=None, device_uid=AUTO_UID):
    if not CODE.fullmatch(code) or not CODE.fullmatch(source):
        raise ValueError('Identificador de evento inválido')
    if type(origin) is not int or not 1 <= origin <= 255:
        raise ValueError('Origen de evento inválido')
    if level not in ('info', 'warning', 'error', 'debug'):
        raise ValueError('Nivel de evento inválido')
    now = time.time() if observed_at is None else observed_at
    at = now if occurred_at is None else occurred_at
    if any(type(n) not in (int, float) or not math.isfinite(n) or n < 0 for n in (now, at)):
        raise ValueError('Fecha de evento inválida')
    details = {key: value for key, value in (data or {}).items() if key in FIELDS}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='node_catalog'").fetchone():
        node = conn.execute('SELECT node_name FROM node_catalog WHERE origin_id=?', (origin,)).fetchone()
        if node and node[0]:
            details.setdefault('node_name', node[0])
    if not all(safe_details(value) for value in details.values()):
        raise ValueError('Datos de evento no permitidos')
    blob = json.dumps(details, ensure_ascii=False, sort_keys=True, allow_nan=False)
    if len(blob.encode()) > 16384:
        raise ValueError('Evento demasiado grande')
    uid = None if device_uid is AUTO_UID else device_uid
    if device_uid is AUTO_UID and conn.execute("SELECT 1 FROM sqlite_master WHERE name='identity_bindings'").fetchone():
        row = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        uid = row[0] if row else None
    if uid is not None and (not isinstance(uid, str) or not re.fullmatch('[0-9a-f]{12}', uid)):
        raise ValueError('Identidad física de evento inválida')
    identifier = event_id or uuid.uuid4().hex
    if not isinstance(identifier, str) or not re.fullmatch('[0-9a-f]{32}', identifier):
        raise ValueError('Identidad de evento inválida')
    conn.execute('INSERT OR IGNORE INTO operational_events '
        '(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json) '
        'VALUES(?,?,?,?,?,?,?,?,?)', (identifier, at, now, origin, uid, code, level, source, blob))
    return identifier


def detail_expiry(conn, service):
    row = conn.execute('SELECT started_at FROM diagnostic_detail WHERE service=?', (service,)).fetchone()
    if row and type(row[0]) is int and 0 < row[0] <= time.time() < row[0] + DETAIL_SECONDS:
        return row[0] + DETAIL_SECONDS
    return None


def detail_enabled(conn, service):
    return detail_expiry(conn, service) is not None


def set_detail(conn, service, enabled):
    if service not in DETAIL_FIELDS or type(enabled) is not bool:
        raise ValueError('diagnostic_service_invalid')
    if detail_enabled(conn, service) == enabled:
        return False
    if enabled:
        conn.execute('INSERT OR REPLACE INTO diagnostic_detail VALUES(?,?)', (service, int(time.time())))
    else:
        conn.execute('DELETE FROM diagnostic_detail WHERE service=?', (service,))
    append(conn, 'diagnostic.changed', source='web', data=dict(kind=service, current=enabled))
    return True


def diagnostic_trace(database, service, **metrics):
    # Las trazas solo admiten contadores y estados del servicio. No se altera
    # el nivel de los registros habituales ni el de las bibliotecas externas.
    if (service not in DETAIL_FIELDS or metrics.keys() != DETAIL_FIELDS[service]
            or any(type(v) not in (int, bool) for v in metrics.values())):
        return
    try:
        if isinstance(database, sqlite3.Connection):
            enabled = detail_enabled(database, service)
        else:
            path = Path(database).absolute().as_uri() + '?mode=ro'
            with closing(sqlite3.connect(path, uri=True, timeout=0)) as conn:
                enabled = detail_enabled(conn, service)
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return
    if enabled:
        fields = ' '.join(f'{key}={int(value)}' for key, value in metrics.items())
        TRACE.debug('event=diagnostic.trace service=%s %s', service, fields)


def observe(conn, key, value, *, code, origin=255, source='supervision',
            source_at=None, observed_at=None, occurred_at=None, data=None, initial=False, level='info', event_id=None):
    if value is None:
        return None
    now = time.time() if observed_at is None else observed_at
    at = now if source_at is None else source_at
    signature = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    previous = conn.execute('SELECT signature,source_at FROM operational_checkpoints WHERE key=?', (key,)).fetchone()
    if previous and at < previous[1]:
        return None
    conn.execute('INSERT INTO operational_checkpoints VALUES(?,?,?) '
                 'ON CONFLICT(key) DO UPDATE SET signature=excluded.signature,source_at=excluded.source_at',
                 (key, signature, at))
    if previous and previous[0] == signature or not previous and not initial:
        return None
    details = dict(data or {}, current=value)
    if previous:
        details['previous'] = json.loads(previous[0])
    return append(conn, code, origin=origin, source=source, data=details,
                  occurred_at=at if occurred_at is None else occurred_at, observed_at=now, level=level, event_id=event_id)


def node_key(conn, origin, field):
    row = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    return f'node.{row[0] if row else origin}.{field}'


def historical_uid(conn, origin, at):
    try:
        row = conn.execute('SELECT uid,first_seen FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        if not row or row[1] > at:
            return None
        changed = conn.execute('SELECT 1 FROM identity_resolutions WHERE origin=? AND created>? LIMIT 1', (origin, at)).fetchone()
        return None if changed else row[0]
    except sqlite3.OperationalError as error:
        if str(error) not in ('no such table: identity_bindings', 'no such table: identity_resolutions'):
            raise
        return None


def connectivity_report(conn, origin, flags, at, *, publication=False):
    for field in ('nbiot', 'mqtt'):
        unknown = bool(flags & 8) or field == 'mqtt' and bool(flags & 4)
        value = True if publication else None if unknown else bool(flags & 1) and (field == 'nbiot' or bool(flags & 2))
        observe(conn, node_key(conn, origin, field), value, code=f'node.{field}.state',
                origin=origin, source='publication' if publication else 'node.heartbeat',
                source_at=at, observed_at=at, initial=True)


def health_report(conn, origin, report, at):
    key = node_key(conn, origin, 'health')
    previous = conn.execute('SELECT signature,source_at FROM operational_checkpoints WHERE key=?', (key,)).fetchone()
    old = json.loads(previous[0]) if previous else None
    observe(conn, key, report, code='node.health.reported', origin=origin, source='node.health',
            source_at=at, observed_at=at, initial=True)
    if old and old.get('counters_since') == report.get('counters_since') and report['boots'] > old.get('boots', report['boots']):
        count = report['boots'] - old['boots']
        requests = conn.execute("SELECT count(*) FROM node_maintenance WHERE origin=? AND action=1 AND state='confirmed' AND created>? AND created<=?", (origin, previous[1], at)).fetchone()[0]
        append(conn, 'node.boot.reported', origin=origin, source='node.health', observed_at=at,
               data=dict(current=report, previous=old, reason=report['reset_reason'], planned=requests == count if count == 1 else None),
               event_id=uuid.uuid5(uuid.NAMESPACE_OID, f'{key}:{report.get("counters_since")}:{report["boots"]}').hex)


def route_observed(conn, origin, source, publisher, path, captured_at, observed_at, received_at):
    key = node_key(conn, origin, 'route.' + source)
    previous = conn.execute('SELECT signature,source_at FROM operational_checkpoints WHERE key=?', (key,)).fetchone()
    value = dict(transport=source, publisher=publisher, path=path)
    result = observe(conn, key, value, code='node.route.observed', origin=origin, source='delivery',
                     source_at=captured_at, occurred_at=observed_at, observed_at=received_at, initial=True,
                     data=dict(transport=source, publisher=publisher, path=path, source_at=captured_at))
    if result is None and previous and captured_at > previous[1]:
        captures = [row[0] for row in conn.execute('SELECT DISTINCT ts FROM buffer WHERE origin_id=? AND ts>0 AND ts<=? ORDER BY ts DESC LIMIT 8', (origin, captured_at))]
        captures += [row[0] for row in conn.execute('SELECT captured_ts FROM nbiot_captures WHERE origin=? AND captured_ts<=? ORDER BY captured_ts DESC LIMIT 8', (origin, captured_at))]
        captures = sorted(set(captures), reverse=True)[:8]
        deltas = sorted(a-b for a, b in zip(captures, captures[1:]) if a > b)
        cadence = deltas[len(deltas)//2] if len(captures) >= 3 else 0
        if captured_at - previous[1] > max(45, 2*cadence+15):
            append(conn, 'node.route.resumed', origin=origin, source='delivery', observed_at=received_at,
                   occurred_at=observed_at, data=dict(transport=source, publisher=publisher, path=path, source_at=captured_at))


def configuration_hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode()).hexdigest()


def decoded(value, fallback):
    try:
        return json.loads(value, parse_constant=lambda _: None) if value else fallback
    except (TypeError, ValueError):
        return fallback


def runtime_started(conn, component, *, proc='/proc', now=None, session=None):
    now = time.time() if now is None else now
    session = session or os.environ.get('INVOCATION_ID') or uuid.uuid4().hex
    operation = None
    try:
        candidate = json.loads(MAINTENANCE_STATE.read_text())
        if isinstance(candidate, dict):
            operation = candidate
    except (OSError, ValueError):
        pass
    boot = None
    boot_at = None
    try:
        boot = str(uuid.UUID((Path(proc) / 'sys/kernel/random/boot_id').read_text().strip()))
        boot_at = next(int(line.split()[1]) for line in (Path(proc) / 'stat').read_text().splitlines() if line.startswith('btime '))
        if not 0 < boot_at <= now:
            raise ValueError('Fecha de arranque inválida')
        observe(conn, 'host.boot', boot, code='gateway.boot.observed', source='host',
                source_at=boot_at, observed_at=now, initial=True,
                data=dict(boot_id=boot, reason='unknown', planned=_planned(operation, 'gateway', boot, boot_at, session, now)),
                event_id=uuid.uuid5(uuid.NAMESPACE_OID, 'host.boot:' + boot).hex)
    except (OSError, ValueError, StopIteration, IndexError):
        pass
    requested = _planned(operation, component, boot, boot_at, session, now)
    return observe(conn, 'runtime.' + component, session, code=component + '.started', source='runtime',
                   source_at=now, observed_at=now, initial=True,
                   data=dict(session=session, planned=bool(requested), reason='request_recorded' if requested else 'no_request_recorded'),
                   event_id=uuid.uuid5(uuid.NAMESPACE_OID, component + ':' + session).hex)


def _planned(operation, component, boot, boot_at, session, now):
    if not operation:
        return False
    try:
        at, target, before = operation['requested_at'], operation['target'], operation['before']
        if target == 'gateway':
            return bool(boot and boot != before['boot'] and boot_at is not None and 0 <= boot_at-at <= 180)
        return bool(target == component and os.environ.get('INVOCATION_ID') == session
                    and before[component]['id'] != session and 0 <= now-at <= 180)
    except (KeyError, TypeError):
        return False


def initialize_history_indexes(conn):
    """Solo el arranque del búfer recorre el histórico para crear índices."""
    # El cursor del visor compara microsegundos y desempata por identificador.
    # Se preparan también las consultas vacías, antes del primer fallo o escritura.
    conn.execute('''CREATE INDEX IF NOT EXISTS operational_events_recent
        ON operational_events(round(occurred_at,6), event_id)''')
    conn.execute('''CREATE INDEX IF NOT EXISTS operational_events_device
        ON operational_events(device_uid,round(occurred_at,6),event_id)''')
    conn.execute(f'''CREATE INDEX IF NOT EXISTS operational_controls_recent
        ON operational_events(round(occurred_at,6), event_id) WHERE {CONTROL_FILTER}''')
    conn.execute(f'''CREATE INDEX IF NOT EXISTS operational_controls_device
        ON operational_events(device_uid,round(occurred_at,6),event_id) WHERE {CONTROL_FILTER}''')
    conn.execute(f'''CREATE INDEX IF NOT EXISTS firmware_attempts_history
        ON operational_events(occurred_at DESC, event_id DESC) WHERE {FIRMWARE_FAILURES}''')


CONFIGURATION_REJECTIONS = {
    'sha no coincide': 'incomplete', 'faltan fragmentos': 'incomplete', 'sin transferencia': 'incomplete',
    'config invalido': 'invalid', 'fallo de escritura': 'storage', 'demasiado grande': 'size',
    'rejected': 'failed', 'El nodo rechazó la lectura de configuración': 'failed',
}


def configuration_rejection(detail):
    if 'usb_config_backup_pending' in (detail or ''):
        return 'usb_config_backup_pending'
    return CONFIGURATION_REJECTIONS.get((detail or '').split(':')[0])


def install_operation_triggers(conn):
    initialize(conn)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, category in (('modbus_commands', 'write'), ('node_maintenance', 'node.maintenance'),
                            ('config_push', 'node.config'), ('config_read', 'node.config.read'),
                            ('fw_push', 'firmware.transfer'), ('fw_bcast', 'firmware.transfer'),
                            ('fw_bcast_install', 'firmware.install')):
        if table not in tables:
            continue
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        created = 'created' if 'created' in columns else 'created_ts'
        updated = 'updated' if 'updated' in columns else 'updated_ts'
        origin_column = 'target' if table == 'fw_bcast' else 'origin'
        origin = f'COALESCE(NEW.{origin_column},255)'
        if not {'id', origin_column, 'state', created}.issubset(columns):
            continue
        fields = ["'operation_id'", 'NEW.id', "'state'", 'NEW.state']
        for column, label in (('action', 'action_key'), ('device', 'device'), ('transport', 'transport'),
                               ('modbus_status', 'modbus_status'), ('exception', 'exception')):
            if column in columns:
                fields.extend((f"'{label}'", f'NEW.{column}'))
        if table == 'modbus_commands' and 'value_json' in columns:
            fields.extend(("'value'", 'json(CASE WHEN json_valid(NEW.value_json) THEN NEW.value_json ELSE NULL END)'))
        if table == 'modbus_commands' and 'action_json' in columns:
            definition = "CASE WHEN json_valid(NEW.action_json) THEN NEW.action_json ELSE '{}' END"
            fields.extend(("'name'", f"json_extract({definition},'$.name')", "'kind'", f"json_extract({definition},'$.ui.kind')", "'unit'", f"json_extract({definition},'$.unit')"))
            fields.extend(("'action_fingerprint'", f"CAST(json_extract({definition},'$.signature') AS TEXT)||':'||CAST(COALESCE(json_extract({definition},'$.read_signature'),0) AS TEXT)"))
        if table in ('config_push', 'config_read') and 'detail' in columns:
            # La auditoría conserva solo causas conocidas. Se actualiza el disparador de ediciones anteriores.
            cases = ' '.join(f"WHEN '{name}' THEN '{reason}'" for name, reason in CONFIGURATION_REJECTIONS.items())
            reason = f"""CASE WHEN NEW.state='failed' THEN CASE
                WHEN instr(NEW.detail,'usb_config_backup_pending')>0 THEN 'usb_config_backup_pending'
                ELSE CASE substr(NEW.detail,1,instr(NEW.detail||':',':')-1) {cases} END END END"""
            fields.extend(("'reason'", reason))
            previous = conn.execute("SELECT sql FROM sqlite_schema WHERE type='trigger' AND name=?",
                                    (f'log_{table}_update',)).fetchone()
            if previous and 'usb_config_backup_pending' not in previous[0]:
                conn.execute(f'DROP TRIGGER log_{table}_update')
        details = 'json_object(' + ','.join(fields) + ')'
        uid = f'(SELECT uid FROM identity_bindings WHERE origin={origin})' if 'identity_bindings' in tables else 'NULL'
        if table == 'modbus_commands' and 'device_uid' in columns:
            uid = 'NEW.device_uid'
        timestamp = "(julianday('now')-2440587.5)*86400.0"
        for operation in ('INSERT', 'UPDATE'):
            condition = '' if operation == 'INSERT' else 'WHEN NEW.state IS NOT OLD.state'
            code = category + ('.requested' if operation == 'INSERT' else '.state')
            at = f'NEW.{created}' if operation == 'INSERT' else (f'COALESCE(NULLIF(NEW.{updated},0),' + timestamp + ')' if updated in columns else timestamp)
            conn.execute(f'''CREATE TRIGGER IF NOT EXISTS log_{table}_{operation.lower()}
                AFTER {operation} ON {table} {condition}
                BEGIN
                    INSERT INTO operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                    VALUES(lower(hex(randomblob(16))),{at},{timestamp},{origin},{uid},'{code}',
                        CASE WHEN NEW.state IN ('failed','expired','rejected','error') THEN 'error'
                            WHEN NEW.state IN ('unconfirmed','uncertain') THEN 'warning' ELSE 'info' END,
                        'operation',{details});
                END''')
        checkpoint = 'backfill.' + table
        if not conn.execute('SELECT 1 FROM operational_checkpoints WHERE key=?', (checkpoint,)).fetchone():
            cursor = conn.execute(f'SELECT * FROM {table} ORDER BY id')
            names = [column[0] for column in cursor.description]
            now = time.time()
            for values in cursor:
                record = dict(zip(names, values))
                details = dict(operation_id=record['id'], state='requested', reason='imported_existing_record')
                for column, label in (('action', 'action_key'), ('device', 'device'), ('transport', 'transport'), ('modbus_status', 'modbus_status'), ('exception', 'exception')):
                    if column in record:
                        details[label] = record[column]
                if table == 'modbus_commands':
                    details['value'] = decoded(record.get('value_json'), None)
                    action = decoded(record.get('action_json'), {})
                    action = action if isinstance(action, dict) else {}
                    ui = action.get('ui') if isinstance(action.get('ui'), dict) else {}
                    details.update(name=action.get('name'), kind=ui.get('kind'), unit=action.get('unit'))
                    if type(action.get('signature')) is int:
                        details['action_fingerprint'] = f'{action["signature"]}:{action.get("read_signature") or 0}'
                entity = record[origin_column] or 255
                historical_device = (record['device_uid'] if table == 'modbus_commands' and 'device_uid' in record
                                     else historical_uid(conn, entity, record[created]))
                prefix = f'{table}:{record["id"]}'
                append(conn, category + '.requested', origin=entity, source='existing.operation', data=details,
                       occurred_at=record[created], observed_at=now,
                       event_id=uuid.uuid5(uuid.NAMESPACE_OID, prefix + ':requested').hex,
                       device_uid=historical_device)
                if record['state'] != 'queued':
                    details['state'] = record['state']
                    changed_at = record.get(updated)
                    known_time = type(changed_at) in (int, float) and changed_at >= record[created]
                    append(conn, category + ('.state' if known_time else '.observed'), origin=entity,
                           source='existing.operation', data=details,
                           occurred_at=changed_at if known_time else now, observed_at=now,
                           event_id=uuid.uuid5(uuid.NAMESPACE_OID, prefix + ':state').hex,
                           device_uid=historical_device)
            conn.execute('INSERT INTO operational_checkpoints VALUES(?,?,?)', (checkpoint, 'complete', now))
    _install_observation_triggers(conn, tables)
    _import_observations(conn, tables)


def _install_observation_triggers(conn, tables):
    timestamp = "(julianday('now')-2440587.5)*86400.0"
    if 'modbus_commands' in tables:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(modbus_commands)')}
        if {'verified_ts', 'verified_value_json', 'action_json'}.issubset(columns):
            uid = 'NEW.device_uid' if 'device_uid' in columns else '(SELECT uid FROM identity_bindings WHERE origin=NEW.origin)'
            conn.execute(f'''CREATE TRIGGER IF NOT EXISTS log_write_verified
                AFTER UPDATE OF verified_ts ON modbus_commands
                WHEN NEW.verified_ts IS NOT NULL AND OLD.verified_ts IS NULL BEGIN
                INSERT INTO operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                VALUES(lower(hex(randomblob(16))),NEW.verified_ts,{timestamp},NEW.origin,
                    {uid},'write.verified','info','measurement',
                    json_object('operation_id',NEW.id,'action_key',NEW.action,'device',NEW.device,
                        'state','verified','value',json(NEW.verified_value_json),
                        'action_fingerprint',CAST(json_extract(NEW.action_json,'$.signature') AS TEXT)||':'||CAST(COALESCE(json_extract(NEW.action_json,'$.read_signature'),0) AS TEXT),
                        'name',json_extract(NEW.action_json,'$.name'),
                        'kind',json_extract(NEW.action_json,'$.ui.kind'),'unit',json_extract(NEW.action_json,'$.unit')));
                END''')

    if 'fw_event' in tables:
        conn.execute(f'''CREATE TRIGGER IF NOT EXISTS log_firmware_report AFTER INSERT ON fw_event BEGIN
            INSERT INTO operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
            VALUES(lower(hex(randomblob(16))),NEW.ts,{timestamp},COALESCE(NEW.origin,255),
                (SELECT uid FROM identity_bindings WHERE origin=NEW.origin),'firmware.reported','info','firmware',
                json_object('operation_id',NEW.bcast_id,'state',NEW.kind,'current',
                    json_object('report_id',NEW.report_id,'phase',NEW.phase,'cause',NEW.cause,'missing',NEW.missing,'total',NEW.total)));
            END''')
    if 'node_catalog' in tables:
        for operation in ('INSERT', 'UPDATE'):
            condition = '' if operation == 'INSERT' else 'WHEN NEW.catalog_json IS NOT OLD.catalog_json'
            code = 'node.registered' if operation == 'INSERT' else 'node.catalog.changed'
            conn.execute(f'''CREATE TRIGGER IF NOT EXISTS log_catalog_{operation.lower()}
                AFTER {operation} ON node_catalog {condition} BEGIN
                INSERT INTO operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                VALUES(lower(hex(randomblob(16))),NEW.t_updated,{timestamp},NEW.origin_id,
                    (SELECT uid FROM identity_bindings WHERE origin=NEW.origin_id),'{code}','info','node.catalog',
                    json_object('node_name',NEW.node_name,'version',NEW.fw_version,'state','observed'));
                END''')
    if 'identity_bindings' in tables:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(identity_bindings)')}
        if {'boot', 'last_seen'}.issubset(columns):
            conn.execute(f'''CREATE TRIGGER IF NOT EXISTS log_node_session AFTER UPDATE OF boot ON identity_bindings
                WHEN NEW.origin<255 AND NEW.uid=OLD.uid AND NEW.boot>OLD.boot AND OLD.boot>0 BEGIN
                INSERT OR IGNORE INTO operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                VALUES('b007b007b007'||NEW.uid||printf('%08x',NEW.boot),NEW.last_seen,{timestamp},NEW.origin,NEW.uid,
                    'node.boot.observed','info','identity',json_object('boot_id',NEW.boot,'previous',OLD.boot,'reason','unknown'));
                END''')


def _import_observations(conn, tables):
    checkpoint = 'backfill.observations'
    if conn.execute('SELECT 1 FROM operational_checkpoints WHERE key=?', (checkpoint,)).fetchone():
        return
    now = time.time()
    if 'fw_event' in tables:
        for row in conn.execute('SELECT id,bcast_id,origin,ts,kind,report_id,phase,cause,missing,total FROM fw_event'):
            identifier, operation, origin, at, state, *report = row
            append(conn, 'firmware.reported', origin=origin or 255, source='existing.operation',
                occurred_at=at, observed_at=now, device_uid=historical_uid(conn, origin, at),
                event_id=uuid.uuid5(uuid.NAMESPACE_OID, f'fw_event:{identifier}').hex,
                data=dict(operation_id=operation, state=state, current=dict(zip(('report_id','phase','cause','missing','total'), report))))
    if 'modbus_commands' in tables:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(modbus_commands)')}
        if {'verified_ts', 'verified_value_json', 'action_json'}.issubset(columns):
            has_uid = 'device_uid' in columns
            uid_column = 'device_uid' if has_uid else 'NULL'
            for identifier, origin, action, device, at, value, definition, uid in conn.execute(
                    f'SELECT id,origin,action,device,verified_ts,verified_value_json,action_json,{uid_column} '
                    'FROM modbus_commands WHERE verified_ts IS NOT NULL'):
                definition = decoded(definition, {})
                definition = definition if isinstance(definition, dict) else {}
                append(conn, 'write.verified', origin=origin, source='existing.measurement',
                    occurred_at=at, observed_at=now, device_uid=uid if has_uid else historical_uid(conn, origin, at),
                    event_id=uuid.uuid5(uuid.NAMESPACE_OID, f'write.verified:{identifier}').hex,
                    data=dict(operation_id=identifier, action_key=action, device=device, state='verified',
                              value=decoded(value, None), name=definition.get('name'), unit=definition.get('unit'),
                              action_fingerprint=f'{definition["signature"]}:{definition.get("read_signature") or 0}' if type(definition.get('signature')) is int else None))
    conn.execute('INSERT INTO operational_checkpoints VALUES(?,?,?)', (checkpoint, 'complete', now))


def _event_batch(fresh, retries, deployment):
    keys = ('event_id', 'occurred_at', 'observed_at', 'origin', 'device_uid', 'code', 'level', 'source')

    def encoded(row):
        event = dict(zip(keys, row[:8]), data=json.loads(row[8]))
        raw = json.dumps(event, ensure_ascii=False, separators=(',', ':'))
        return event, len(raw.encode('utf-8')), (row[9], row[0])

    batch = []
    envelope = dict(schema_version='4.0', deployment_id=deployment, operational_events=batch)
    size = len(json.dumps(envelope, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    selected = []

    def include(rows, limit, capacity):
        nonlocal size
        for event, length, key in rows:
            length += int(bool(batch))
            if size + length > capacity:
                if not batch:
                    raise ValueError('operational_event_too_large')
                break
            batch.append(event)
            selected.append(key)
            size += length
            if len(batch) == limit:
                break

    # Se reserva el primer reintento y su coma. Los nuevos ocupan el resto
    # antes de completar el mensaje con los demás reintentos.
    pending = map(encoded, retries)
    first = next(pending, None)
    if first:
        include(map(encoded, fresh), 99, 65536 - first[1] - 1)
        include(chain((first,), pending), 100, 65536)
    else:
        include(map(encoded, fresh), 100, 65536)
    return envelope, selected


def publish(publisher):
    conn = publisher.buf.conn
    query = ('SELECT event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json,rowid '
             'FROM operational_events WHERE stored=0 AND ')
    try:
        with closing(conn.execute(query + 'last_published=0 ORDER BY rowid LIMIT 100')) as fresh, \
                closing(conn.execute(query + 'last_published>0 AND last_published<=? '
                                     'ORDER BY last_published,rowid LIMIT 32', (time.time() - 30,))) as retries:
            envelope, selected = _event_batch(fresh, retries, publisher.deployment)
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: operational_events':
            raise
        return
    if not selected:
        return
    body = json.dumps(envelope, ensure_ascii=False, separators=(',', ':'))
    def confirmed():
        with transaction(conn):
            # El rowid puede cambiar o reutilizarse mientras se espera el PUBACK.
            # Si ya no corresponde al evento, se busca por su identificador.
            conn.executemany("""UPDATE operational_events SET published=1,last_published=?
                WHERE rowid=COALESCE(
                    (SELECT rowid FROM operational_events WHERE rowid=? AND event_id=?),
                    (SELECT rowid FROM operational_events WHERE event_id=?))""",
                [(time.time(), rowid, identifier, identifier) for rowid, identifier in selected])
    publisher._publish(f'{publisher.topic_prefix}/255/metrics', body, qos=1, retain=False, confirmed=confirmed)


def _confirm_batches(local, confirmed):
    # Cada lote es independiente. Si se agota el plazo, la siguiente consulta
    # recupera solo los eventos que aún no tienen confirmación local.
    started = time.monotonic()
    attempts = 0
    for offset in range(0, len(confirmed), 64):
        batch = confirmed[offset:offset + 64]
        marks = ','.join('?' for _ in batch)
        delay = 0.02
        while True:
            try:
                with local:
                    local.execute(f'UPDATE operational_events SET stored=1 '
                                  f'WHERE event_id IN ({marks}) AND stored=0', batch)
                break
            except sqlite3.Error as error:
                if not is_busy(error):
                    raise
                attempts += 1
                remaining = 2 - (time.monotonic() - started)
                if remaining <= 0:
                    logging.getLogger('modulinkr.sqlite').warning(
                        'event=sqlite.deferred phase=event_confirmation attempts=%d pending=%d',
                        attempts, len(confirmed) - offset)
                    raise
                time.sleep(min(delay, remaining))
                delay = min(delay * 2, 0.2)
    if attempts:
        logging.getLogger('modulinkr.sqlite').info(
            'event=sqlite.resumed phase=event_confirmation attempts=%d duration_ms=%d',
            attempts, (time.monotonic() - started) * 1000)


def confirm_from_cloud(request, path):
    database = Path(path).absolute()
    uri = database.as_uri()
    with closing(sqlite3.connect(uri + '?mode=ro', uri=True, timeout=2)) as local:
        original = database.stat()
        if not local.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='operational_events'").fetchone():
            return 0
        identifiers = [row[0] for row in local.execute(
            'SELECT event_id FROM operational_events WHERE stored=0 ORDER BY rowid LIMIT 1000')]
    if not identifiers:
        return 0
    response = request('POST', 'events/confirmations', body={'ids': identifiers})
    if not isinstance(response, dict) or not isinstance(response.get('ids'), list):
        raise ValueError('event_confirmation_invalid')
    accepted = {value for value in response['ids'] if isinstance(value, str)}
    confirmed = [identifier for identifier in identifiers if identifier in accepted]
    if confirmed:
        with closing(gateway_connect(uri + '?mode=rw', uri=True, timeout=0.05)) as local:
            if not os.path.samestat(original, database.stat()):
                raise sqlite3.OperationalError('event_database_replaced')
            _confirm_batches(local, confirmed)
    return len(confirmed)
