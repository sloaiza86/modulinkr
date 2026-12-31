"""Consola RAW con preparación opcional a partir del catálogo vigente."""
import json
from contextlib import closing
import sqlite3
import sys
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
import identityapi
import maintenanceapi
import modbus_queue
import netstatus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pi-service'))
import identity
import modbus_raw
from sqlite_contention import gateway_connect

router = APIRouter(prefix='/api/modbus/raw')


def _devices(catalog):
    """Agrupa por índice físico y evita asignar la medida de un esclavo a otro."""
    fields = ('device', 'id', 'name', 'unit', 'address', 'count', 'function', 'type', 'byte_order', 'scale', 'offset', 'ui')
    devices = []
    for index, device in enumerate(catalog['raw_modbus']['devices']):
        slave = device['slave_id']
        result = dict(name=device['name'], slave_id=slave, reads=[], writes=[])
        for group in ('reads', 'writes'):
            if group == 'writes' and not catalog.get('write_capable'):
                continue
            for entry in catalog.get(group, []):
                if (entry.get('device') != index or entry.get('slave_id', slave if group == 'writes' else None) != slave
                        or type(entry.get('address')) is not int or type(entry.get('count')) is not int
                        or not entry.get('id') or not entry.get('function')):
                    continue
                item = {key: entry[key] for key in fields if key in entry}
                if 'ui' in item:
                    ui = item['ui']
                    item['ui'] = {key: ui[key] for key in ('kind', 'min', 'max', 'step', 'value', 'labels') if key in ui}
                    if ui.get('kind') == 'select':
                        item['ui']['options'] = [dict(label=choice['label'], value=choice['value']) for choice in ui['options']]
                result[group].append(item)
        devices.append(result)
    return devices


def node_snapshot():
    state = netstatus.network_state()
    nodes = []
    with netstatus._conn() as conn:
        catalogs = {row[0]: json.loads(row[1]) for row in conn.execute('SELECT origin_id,catalog_json FROM node_catalog')}
        for node in state.get('nodes', []):
            origin = node['origin']
            catalog = catalogs.get(origin, {})
            capability = catalog.get('raw_modbus') or {}
            unverified = identity.operations_blocked(conn, origin) or (
                capability and not modbus_raw.catalog_matches_binding(conn, origin, catalog))
            reason = ('identity_unavailable' if unverified else
                      'raw_unavailable' if not capability else
                      'service_unavailable' if not state.get('service_online') else
                      'delivery_unavailable' if not node.get('delivery_online') else None)
            nodes.append(dict(node_id=origin, name=node.get('name') or catalog.get('node_name') or '',
                              device_uid=catalog.get('device_uid') or '', signature=capability.get('signature', 0),
                              catalog_revision=modbus_raw.catalog_revision(catalog),
                              devices=_devices(catalog) if capability and reason != 'identity_unavailable' else [],
                              unavailable=reason))
    return dict(nodes=nodes)


@router.get('/nodes', operation_id='listRawModbusNodes')
def nodes():
    try:
        return node_snapshot()
    except (sqlite3.Error, ValueError, KeyError):
        raise HTTPException(503, 'raw_storage_unavailable') from None


@router.get('/requests/{identifier}', operation_id='getRawModbusRequest')
def operation(identifier: int):
    try:
        with netstatus._conn() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute('SELECT * FROM modbus_raw_requests WHERE id=?', (identifier,)).fetchone()
    except sqlite3.Error:
        raise HTTPException(503, 'raw_storage_unavailable') from None
    if not row:
        raise HTTPException(404, 'request_not_found')
    result = dict(row)
    result['node_id'] = result.pop('origin')
    for key in ('body', 'device_uid', 'signature', 'catalog_revision', 'publisher', 'path_json', 'fragment_index', 'expires'):
        result.pop(key)
    if result['state'] in modbus_raw.ACTIVE and row['expires'] + 30 < time.time():
        result.update(state='uncertain', error='result_unconfirmed')
    return result


@router.post('/nodes/{origin}/requests', operation_id='sendRawModbusRequest')
def send(origin: int, body: dict, request: Request):
    if request.headers.get('x-modulinkr-command') != '1':
        raise HTTPException(403, 'confirmation_required')
    if not 1 <= origin <= 254 or set(body) != {'device_uid', 'signature', 'slave_id', 'request_hex', 'confirm'}:
        raise HTTPException(400, 'invalid_request')
    if (type(body['signature']) is not int or not 1 <= body['signature'] <= 0xffffffff
            or type(body['slave_id']) is not int or not 1 <= body['slave_id'] <= 247
            or type(body['confirm']) is not bool):
        raise HTTPException(400, 'invalid_request')
    try:
        frame = modbus_raw.parse_hex(body['request_hex'])
        modifying = modbus_raw.validate_request(frame, body['slave_id'])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if modifying and not getattr(request.state, 'modbus_write', False):
        raise HTTPException(403, 'user_operation_forbidden')
    if modifying and not body['confirm']:
        raise HTTPException(409, 'confirmation_required')
    node = next((node for node in node_snapshot()['nodes'] if node['node_id'] == origin), None)
    if not node:
        raise HTTPException(404, 'node_not_found')
    if node['unavailable']:
        raise HTTPException(409, node['unavailable'])
    if node['device_uid'] != body['device_uid'] or node['signature'] != body['signature']:
        raise HTTPException(409, 'catalog_changed')
    revision = request.headers.get('x-modulinkr-catalog-revision')
    if revision is not None and revision != node['catalog_revision']:
        raise HTTPException(409, 'catalog_changed')
    maintenanceapi.check_operations(include_commands=False)
    now = time.time()
    try:
        with closing(gateway_connect(netstatus.DB_PATH, timeout=2)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            identityapi.require(conn, origin)
            current = conn.execute('SELECT catalog_json FROM node_catalog WHERE origin_id=?', (origin,)).fetchone()
            catalog = json.loads(current[0]) if current else {}
            if (not modbus_raw.catalog_matches_binding(conn, origin, catalog)
                    or catalog.get('device_uid') != body['device_uid']
                    or catalog.get('raw_modbus', {}).get('signature') != body['signature']
                    or revision is not None and revision != modbus_raw.catalog_revision(catalog)):
                raise HTTPException(409, 'catalog_changed')
            if (modbus_queue.has_pending_request(conn, origin, now)
                    or modbus_queue.has_pending_command(conn, origin, now)):
                raise HTTPException(409, 'node_busy')
            previous = conn.execute('SELECT MAX(id) FROM modbus_raw_requests').fetchone()[0] or 0
            identifier, expires = max(int(now), previous + 1), int(now) + 300
            if identifier > 0xffffffff:
                raise HTTPException(503, 'request_id_exhausted')
            encoded = modbus_raw.encode_request(identifier, expires, body['signature'], frame)
            conn.execute('''INSERT INTO modbus_raw_requests
                (id,origin,device_uid,node_name,slave_id,signature,body,request_hex,created,expires,updated,catalog_revision)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''', (identifier, origin, body['device_uid'], node['name'], body['slave_id'], body['signature'], encoded, frame.hex().upper(), now, expires, now, revision))
    except (sqlite3.Error, OverflowError):
        raise HTTPException(503, 'raw_storage_unavailable') from None
    return operation(identifier)
