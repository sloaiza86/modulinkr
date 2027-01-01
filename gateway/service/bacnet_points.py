"""Configuración de publicación BACnet e identidad de los puntos Modbus del Gateway."""
from contextlib import closing
from hashlib import sha256
from ipaddress import IPv4Address
import json
import math
from pathlib import Path
import re
import sqlite3
from sqlite_contention import gateway_connect

import identity
from bacnet_network import INTERFACE_NAME
from modbus_command import FUNCTIONS, TYPES


MAX_INSTANCE = 4194302
RUNTIME_MAX_AGE = 45
DEFAULTS = dict(enabled=False, name='ModuLinkr Gateway', instance=None, udp_port=47808, interfaces=None,
                restrict_write_peers=True, write_peers=[])
PUBLIC = ('key', 'direction', 'device_uid', 'origin', 'node_name', 'device_name', 'name', 'unit',
          'object_type', 'object_instance', 'selected', 'state')
FIELDS = ('device', 'id', 'unit', 'function', 'address', 'count', 'type', 'byte_order', 'scale', 'offset')
SCHEMA = (
    'CREATE TABLE IF NOT EXISTS bacnet_config (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, settings TEXT NOT NULL, configured_at REAL NOT NULL)',
    '''CREATE TABLE IF NOT EXISTS bacnet_points (key TEXT PRIMARY KEY, object_instance INTEGER NOT NULL UNIQUE,
                                                 selected INTEGER NOT NULL, descriptor TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS bacnet_runtime (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
            state TEXT NOT NULL, addresses TEXT NOT NULL, reason TEXT, checked_at REAL NOT NULL)''',
)


class BacnetError(Exception):
    def __init__(self, code, status):
        super().__init__(code)
        self.code = code
        self.status = status


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _open(path, mode):
    return gateway_connect(Path(path).resolve().as_uri() + '?mode=' + mode, uri=True, timeout=2)


def _config(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bacnet_config'").fetchone():
        return 0, {**DEFAULTS, 'write_peers': []}
    row = conn.execute('SELECT revision,settings FROM bacnet_config WHERE id=1').fetchone()
    return (row[0], {**DEFAULTS, **json.loads(row[1])}) if row else (0, {**DEFAULTS, 'write_peers': []})


def write_peer_allowed(settings, address):
    return settings.get('restrict_write_peers', True) is False or address in settings['write_peers']


def _validated(settings):
    error = BacnetError('bacnet_request_invalid', 422)
    if type(settings) is dict:
        settings = {'restrict_write_peers': True, 'interfaces': None, **settings}
    if type(settings) is not dict or set(settings) != set(DEFAULTS):
        raise error
    enabled, instance, port = settings['enabled'], settings['instance'], settings['udp_port']
    name, peers = settings['name'], settings['write_peers']
    restrict = settings['restrict_write_peers']
    interfaces = settings['interfaces']
    if (type(enabled) is not bool or type(restrict) is not bool or not isinstance(name, str) or not 1 <= len(name.strip()) <= 64
            or not name.isprintable() or instance is None and enabled
            or instance is not None and (type(instance) is not int or not 0 <= instance <= MAX_INSTANCE)
            or type(port) is not int or not 1024 <= port <= 65535
            or not isinstance(peers, list) or len(peers) > 16 or not all(isinstance(value, str) for value in peers)):
        raise error
    try:
        peers = [str(IPv4Address(value)) for value in peers]
    except ValueError:
        raise error from None
    if len(set(peers)) != len(peers):
        raise error
    if interfaces is not None and (type(interfaces) is not list or not 1 <= len(interfaces) <= 16
            or not all(isinstance(name, str) and INTERFACE_NAME.fullmatch(name) and name not in ('lo', '.', '..')
                       for name in interfaces)
            or len(set(interfaces)) != len(interfaces)):
        raise error
    return dict(enabled=enabled, name=name.strip(), instance=instance, udp_port=port,
                interfaces=sorted(interfaces) if interfaces is not None else None,
                restrict_write_peers=restrict, write_peers=sorted(peers))


def _read_identity(entry):
    return [entry.get(key) for key in (*FIELDS, 'slave_id')]


def _write_identity(entry, linked):
    ui = entry.get('ui') or {}
    constraints = {key: ui[key] for key in ('kind', 'value', 'min', 'max', 'step') if key in ui}
    if 'options' in ui:
        constraints['options'] = sorted((_json(option['value']) for option in ui['options']))
    return [[entry.get(key) for key in (*FIELDS, 'signature', 'read_signature')], constraints,
            [_read_identity(reading) for reading in linked]]


def _object_type(entry, direction):
    if direction == 'write':
        if entry['function'] in ('write_single_coil', 'write_multiple_coils'):
            return 'bitstring-value' if entry['count'] > 1 else 'binary-value'
        ordinary = 'analog-value'
    else:
        if entry['function'] in (1, 2) and entry['scale'] == 1 and entry['offset'] == 0:
            return 'binary-input'
        ordinary = 'analog-input'
    if entry['type'] in ('int32', 'uint32') or (entry['scale'], entry['offset']) != (1, 0):
        return 'large-analog-value'
    return ordinary


def _latest(conn, origin, uid, tag, now):
    # Se compara la última captura de cada medio, no todos los envíos del nodo.
    rows = conn.execute('''WITH radio AS (
        SELECT ts,t_recv,reads_json FROM buffer
        WHERE origin_id=? AND device_uid=? AND catalog_tag=? AND ts>0 AND ts<=?
        ORDER BY ts DESC,t_recv DESC LIMIT 1
    )
    SELECT ts,reads_json FROM (
        SELECT * FROM radio
        UNION ALL SELECT captured_ts,recv_ts,reads_json FROM nbiot_last WHERE origin=? AND
          CASE WHEN json_valid(reads_json) THEN json_extract(reads_json,'$.device_uid')=?
             AND json_extract(reads_json,'$.catalog_tag')=? ELSE 0 END AND captured_ts>0 AND captured_ts<=?)
        ORDER BY ts DESC,t_recv DESC LIMIT 1''', (origin, uid, tag, now, origin, uid, tag, now)).fetchone()
    if not rows:
        return None, None, True
    at, raw = rows
    stale = False
    if now - at > 45:
        captures = conn.execute('''WITH radio AS (
            SELECT DISTINCT ts FROM buffer WHERE origin_id=? AND device_uid=? AND catalog_tag=? AND ts>0 AND ts<=?
            ORDER BY ts DESC LIMIT 8
        )
        SELECT ts FROM (
            SELECT ts FROM radio
            UNION SELECT captured_ts FROM nbiot_captures WHERE origin=? AND captured_ts>0 AND captured_ts<=?)
            ORDER BY ts DESC LIMIT 8''', (origin, uid, tag, now, origin, now)).fetchall()
        delta = sorted(a[0]-b[0] for a, b in zip(captures, captures[1:]))
        grace = max(45, 2 * delta[len(delta)//2] + 15) if len(delta) >= 2 else 45
        stale = now - at > grace
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return at, None, True
    if not isinstance(data, dict) or data.get('device_uid', uid) != uid or data.get('catalog_tag', tag) != tag:
        return at, None, True
    return at, data, stale


def _observed(point_type, indexes, data):
    if not indexes or not data:
        return None
    values, statuses = data.get('v'), data.get('st')
    if not isinstance(values, list) or (statuses is not None and
            (not isinstance(statuses, list) or len(statuses) != len(values))):
        return None
    result = []
    for i in indexes:
        if i >= len(values) or type(values[i]) not in (int, float) or not math.isfinite(values[i]):
            return None
        if statuses is not None and (type(statuses[i]) is not int or statuses[i] & 15):
            return None
        value = values[i]
        if point_type in ('binary-value', 'binary-input', 'bitstring-value'):
            if value not in (0, 1):
                return None
            value = bool(value)
        result.append(value)
    return result if point_type == 'bitstring-value' else result[0]


def _points(catalog, origin, available, observed_at, data, stale):
    uid = catalog['device_uid']
    reads = catalog.get('reads', [])
    writes = catalog.get('writes', [])
    names = {w.get('device'): w.get('device_name') for w in writes if w.get('device_name')}
    raw = catalog.get('raw_modbus') or {}
    names.update({index: item['name'] for index, item in enumerate(raw.get('devices', [])) if item.get('name')})
    for direction, definitions in (('read', reads), ('write', writes)):
        for position, entry in enumerate(definitions):
            if direction == 'read':
                if entry.get('function') not in (1, 2, 3, 4) or entry.get('type') not in TYPES:
                    continue
                signature = _read_identity(entry)
                indexes = [position]
            else:
                if entry.get('function') not in FUNCTIONS.values() or not catalog.get('write_capable'):
                    continue
                indexes = entry.get('read_channels', [])
                if not all(type(i) is int and 0 <= i < len(reads) for i in indexes):
                    continue
                signature = _write_identity(entry, [reads[i] for i in indexes])
            device, eid = entry['device'], entry['id']
            signature = sha256(_json(signature).encode()).hexdigest()
            key = f'{direction}:{uid}:{device}:{eid}:{signature}'
            object_type = _object_type(entry, direction)
            value = _observed(object_type, indexes, data) if available else None
            yield dict(key=key, direction=direction, device_uid=uid, origin=origin, node_name=catalog.get('node_name') or '',
                       device_name=names.get(device) or '', name=entry.get('name') or eid, unit=entry.get('unit') or None,
                       object_type=object_type, object_instance=None, selected=False,
                       state='available' if available else 'unavailable', entry_id=eid, device=device,
                       signature=signature, catalog_tag=catalog['catalog_tag'], action=entry if direction == 'write' else None,
                       value=value, fault=stale or value is None, observed_at=observed_at)


def _inventory(conn, revision, now, *, only_selected=False, key=None, observe=False):
    saved = {}
    if revision:
        query = 'SELECT key,object_instance,selected,descriptor FROM bacnet_points'
        if key is not None:
            rows = conn.execute(query + ' WHERE key=? AND selected=1', (key,))
        else:
            rows = conn.execute(query + (' WHERE selected=1' if only_selected else ''))
        saved = {k: (instance, bool(selected), json.loads(text)) for k, instance, selected, text in rows}
    selected_uids = {metadata['device_uid'] for _, selected, metadata in saved.values() if selected}
    if only_selected and not selected_uids:
        return []
    current = {}
    logical = set()
    catalogs = conn.execute('''SELECT c.origin_id,c.catalog_json,b.uid,b.boot FROM node_catalog c
                              LEFT JOIN identity_bindings b ON b.origin=c.origin_id WHERE c.origin_id BETWEEN 1 AND 254''')
    for origin, raw, assigned, boot in catalogs:
        if only_selected and assigned not in selected_uids:
            continue
        catalog = json.loads(raw)
        uid, tag = catalog.get('device_uid'), catalog.get('catalog_tag')
        if not identity.valid_uid(uid) or not isinstance(tag, str) or not identity.TAG.fullmatch(tag):
            continue
        available = uid == assigned and boot and catalog.get('boot_id') == boot and not identity.operations_blocked(conn, origin)
        at, data, stale = _latest(conn, origin, uid, tag, now) if observe and available else (None, None, True)
        for point in _points(catalog, origin, available, at, data, stale):
            k = point['key']
            logical.add((uid, point['direction'], point['device'], point['entry_id']))
            if not only_selected or k in saved:
                current[k] = point
    for k, (instance, selected, metadata) in saved.items():
        if k not in current:
            if not selected:
                continue
            logical_key = (metadata['device_uid'], metadata['direction'], metadata['device'], metadata['entry_id'])
            current[k] = dict(metadata, state='changed' if logical_key in logical else 'unavailable',
                              value=None, fault=True, observed_at=None, action=None, catalog_tag=None)
        point = current[k]
        point.update(object_instance=instance, selected=selected, object_name=f'ModuLinkr-{point["direction"]}-{instance}')
    return sorted(current.values(), key=lambda p: (p['origin'], p['device'], p['direction'], p['name'], p['key']))


def _runtime(conn, revision, settings, now):
    result = dict(state='disabled' if not settings['enabled'] else 'starting', addresses=[], reason=None)
    if settings['enabled']:
        row = conn.execute('SELECT state,addresses,reason,checked_at FROM bacnet_runtime WHERE id=1 AND revision=?',
                           (revision,)).fetchone()
        checked_at = row[3] if row else conn.execute('SELECT configured_at FROM bacnet_config WHERE id=1').fetchone()[0]
        if not 0 <= now - checked_at <= RUNTIME_MAX_AGE:
            result.update(state='unavailable', reason='bacnet_runtime_stale')
        elif row:
            result.update(state=row[0], addresses=json.loads(row[1]), reason=row[2])
    return result


def service_state(conn, now):
    """Consulta la revisión vigente sin cargar el catálogo ni los valores de los puntos."""
    try:
        revision, settings = _config(conn)
        if type(settings['enabled']) is not bool:
            return 'unknown'
        runtime = _runtime(conn, revision, settings, now)
        if runtime['reason'] == 'bacnet_runtime_stale':
            return 'unknown'
        return {'disabled': 'disabled', 'active': 'up', 'unavailable': 'down'}.get(runtime['state'], 'unknown')
    except (sqlite3.Error, TypeError, ValueError, KeyError):
        return 'unknown'


def snapshot(db_path, now):
    try:
        with closing(_open(db_path, 'ro')) as conn, conn:
            conn.execute('BEGIN')
            revision, settings = _config(conn)
            points = [{field: point[field] for field in PUBLIC} for point in _inventory(conn, revision, now)]
            return dict(revision=revision, settings=settings, points=points, runtime=_runtime(conn, revision, settings, now))
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        raise BacnetError('bacnet_storage_unavailable', 503) from error


def published(db_path, now):
    try:
        with closing(_open(db_path, 'ro')) as conn, conn:
            conn.execute('BEGIN')
            revision, settings = _config(conn)
            points = _inventory(conn, revision, now, only_selected=True, observe=True) if settings['enabled'] else []
            return revision, settings, points
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        raise BacnetError('bacnet_storage_unavailable', 503) from error


def validate_selected(conn, point_key):
    revision, settings = _config(conn)
    if settings['enabled']:
        points = _inventory(conn, revision, 0, only_selected=True, key=point_key)
        if len(points) == 1 and points[0]['state'] == 'available' and points[0]['direction'] == 'write':
            return settings, points[0]
    raise BacnetError('bacnet_point_unavailable', 409)


def save(db_path, body, now, *, authorize=None):
    if type(body) is not dict or set(body) != {'revision', 'settings', 'selected'} or type(body['revision']) is not int:
        raise BacnetError('bacnet_request_invalid', 422)
    settings, selected = _validated(body['settings']), body['selected']
    if not isinstance(selected, list) or not all(isinstance(k, str) for k in selected) or len(selected) != len(set(selected)):
        raise BacnetError('bacnet_request_invalid', 422)
    selected = set(selected)
    try:
        with closing(_open(db_path, 'rw')) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            revision, previous = _config(conn)
            if revision != body['revision']:
                raise BacnetError('bacnet_revision_conflict', 409)
            if 'interfaces' not in body['settings']:
                settings['interfaces'] = previous['interfaces']
            inventory = {p['key']: p for p in _inventory(conn, revision, now)}
            if any(k not in inventory or inventory[k]['state'] != 'available' for k in selected):
                raise BacnetError('bacnet_point_unavailable', 409)
            if (settings['enabled'] and settings['restrict_write_peers'] and not settings['write_peers']
                    and any(inventory[k]['direction'] == 'write' for k in selected)):
                raise BacnetError('bacnet_write_peers_required', 422)
            existing = {k for k, p in inventory.items() if p['selected']}
            if authorize is not None:
                authorize(previous, settings, inventory, existing, selected)
            if selected != existing or settings != previous:
                for statement in SCHEMA:
                    conn.execute(statement)
                conn.execute('INSERT OR REPLACE INTO bacnet_config VALUES(1,?,?,?)', (revision+1, _json(settings), now))
                conn.executemany('UPDATE bacnet_points SET selected=0 WHERE key=?', [(k,) for k in existing - selected])
                next_id = conn.execute('SELECT coalesce(max(object_instance),0)+1 FROM bacnet_points').fetchone()[0]
                for k in sorted(selected):
                    point = inventory[k]
                    metadata = {field: point[field] for field in (*PUBLIC, 'entry_id', 'device', 'signature')}
                    if point['object_instance'] is not None:
                        conn.execute('UPDATE bacnet_points SET selected=1,descriptor=? WHERE key=?', (_json(metadata), k))
                    else:
                        if next_id > MAX_INSTANCE:
                            raise BacnetError('bacnet_object_instances_exhausted', 409)
                        conn.execute('INSERT INTO bacnet_points VALUES(?,?,1,?)', (k, next_id, _json(metadata)))
                        next_id += 1
                if conn.execute("""SELECT 1 FROM bacnet_points WHERE selected=1 AND
                                ?='ModuLinkr-'||json_extract(descriptor,'$.direction')||'-'||object_instance LIMIT 1""",
                                (settings['name'],)).fetchone():
                    raise BacnetError('bacnet_request_invalid', 422)
        return snapshot(db_path, now)
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        raise BacnetError('bacnet_storage_unavailable', 503) from error


def record_runtime(db_path, revision, state, addresses, reason, now):
    if not Path(db_path).is_file():
        return False
    if state not in ('disabled', 'starting', 'active', 'unavailable'):
        raise BacnetError('bacnet_request_invalid', 422)
    if reason is not None and (not isinstance(reason, str) or not re.fullmatch('[a-z][a-z0-9_]{0,63}', reason)):
        raise BacnetError('bacnet_request_invalid', 422)
    if not isinstance(addresses, list):
        raise BacnetError('bacnet_request_invalid', 422)
    try:
        clean = []
        for item in addresses:
            interface = item['interface']
            if not isinstance(interface, str) or not re.fullmatch('[a-zA-Z0-9_.:@-]{1,64}', interface):
                raise ValueError()
            clean.append(dict(interface=interface, address=str(IPv4Address(item['address']))))
    except (KeyError, TypeError, ValueError):
        raise BacnetError('bacnet_request_invalid', 422) from None
    try:
        with closing(_open(db_path, 'rw')) as conn, conn:
            if not _config(conn)[0]:
                return False
            conn.execute('BEGIN IMMEDIATE')
            current, settings = _config(conn)
            if current != revision or not settings['enabled']:
                return False
            conn.execute('INSERT OR REPLACE INTO bacnet_runtime VALUES(1,?,?,?,?,?)',
                         (current, state, _json(clean), reason, now))
            return True
    except sqlite3.Error as error:
        raise BacnetError('bacnet_storage_unavailable', 503) from error


def record_host_network(db_path, interfaces, now):
    if not Path(db_path).is_file():
        return False
    try:
        with closing(_open(db_path, 'rw')) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS bacnet_host_network (
                id INTEGER PRIMARY KEY CHECK(id=1), interfaces TEXT, checked_at REAL NOT NULL)""")
            conn.execute('INSERT OR REPLACE INTO bacnet_host_network VALUES(1,?,?)',
                         (_json(interfaces) if interfaces is not None else None, now))
            return True
    except sqlite3.Error as error:
        raise BacnetError('bacnet_storage_unavailable', 503) from error


def _host_network_snapshot(conn, now):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bacnet_host_network'").fetchone():
        return None
    row = conn.execute('SELECT interfaces,checked_at FROM bacnet_host_network WHERE id=1').fetchone()
    if row and row[0] is not None and 0 <= now - row[1] <= RUNTIME_MAX_AGE:
        return json.loads(row[0])
    return None


def host_network_snapshot(db_path, now):
    try:
        with closing(_open(db_path, 'ro')) as conn:
            return _host_network_snapshot(conn, now)
    except (sqlite3.Error, ValueError):
        return None


def host_runtime_ready(db_path, now):
    try:
        with closing(_open(db_path, 'ro')) as conn, conn:
            conn.execute('BEGIN')
            if _host_network_snapshot(conn, now) is None:
                return False
            revision, settings = _config(conn)
            if not settings['enabled']:
                return True
            runtime = _runtime(conn, revision, settings, now)
            return runtime['state'] == 'active' and runtime['reason'] is None
    except (sqlite3.Error, ValueError):
        return False
