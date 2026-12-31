"""Consulta autenticada del histórico central y su cola duradera local."""
import json
from contextlib import closing
import math
from pathlib import Path
import re
import sqlite3
import uuid

from fastapi import APIRouter, HTTPException, Query, Request
import dataapi
import netstatus
from event_observer import events, record_action
from sqlite_contention import gateway_connect

router = APIRouter(prefix='/api/logs')
FIELDS = ('event_id', 'occurred_at', 'observed_at', 'origin', 'device_uid', 'code', 'level', 'source', 'data', 'received_at')
USB_CONFIG_STATES = {
    'node.config.usb.requested': ('requested',),
    'node.config.usb.saved': ('saved',),
    'node.config.usb.confirmed': ('confirmed',),
    'node.config.usb.reverted': ('reverted',),
    'node.config.usb.failed': ('failed', 'unconfirmed'),
}
LEGACY_USB_CODES = {
    'node.config.usb.requested', 'node.config.usb.applied', 'node.config.usb.failed',
    'firmware.usb.requested', 'firmware.usb.confirmed', 'firmware.usb.failed',
}


def _cursor(value):
    if value is None:
        return None
    try:
        stamp, identifier = value.split(',')
        stamp = float(stamp)
        if not math.isfinite(stamp) or stamp < 0 or not re.fullmatch('[0-9a-f]{32}', identifier):
            raise ValueError
        return stamp, identifier
    except (ValueError, TypeError):
        raise HTTPException(400, 'Página de historial no válida.') from None


def _local(filters, cursor, limit):
    if not Path(netstatus.DB_PATH).is_file():
        return []
    with closing(gateway_connect(f'file:{netstatus.DB_PATH}?mode=ro', uri=True, timeout=2)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='operational_events'").fetchone():
            return []
        conditions, params = [], []
        if filters.keys() & {'family', 'action', 'fingerprint', 'device'}:
            conditions.append(events.CONTROL_FILTER)
        for key, value in filters.items():
            if key == 'family':
                conditions.append(events.WRITE_FILTER)
                continue
            conditions.append(("json_extract(data_json,'$.action_key')" if key == 'action' else "json_extract(data_json,'$.action_fingerprint')" if key == 'fingerprint' else "json_extract(data_json,'$.device')" if key == 'device' else key) + '=?')
            params.append(value)
        if cursor:
            conditions.append('round(occurred_at,6)<=? AND (round(occurred_at,6),event_id)<(?,?)')
            params.extend((cursor[0], *cursor))
        where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
        rows = conn.execute('SELECT event_id,round(occurred_at,6),observed_at,origin,device_uid,code,level,source,data_json FROM operational_events' + where + ' ORDER BY round(occurred_at,6) DESC,event_id DESC LIMIT ?', (*params, limit)).fetchall()
    return [dict(zip(FIELDS, (*row[:8], json.loads(row[8]), None))) for row in rows]


def _cloud(filters, cursor, limit):
    params = {('uid' if key == 'device_uid' else key): value for key, value in filters.items()}
    params['limit'] = limit
    if cursor:
        params['before'] = repr(cursor[0]) + ',' + cursor[1]
    return dataapi.cloud_request('GET', 'events', params=params)


@router.get('')
def history(origin: int | None = Query(None, ge=1, le=255), uid: str | None = None,
            action: str | None = Query(None, max_length=96), device: int | None = Query(None, ge=0, le=255),
            before: str | None = None, limit: int = Query(50, ge=1, le=100), fingerprint: str | None = None, family: str | None = None):
    cursor = _cursor(before)
    filters = {}
    if family is not None:
        if family != 'writes':
            raise HTTPException(400, 'event_family_invalid')
        filters['family'] = family
    if uid is not None and not re.fullmatch('[0-9a-f]{12}', uid):
        raise HTTPException(400, 'Identidad física no válida.')
    if origin is not None and uid is None:
        try:
            with netstatus._conn() as conn:
                row = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
                uid = row[0] if row else None
        except sqlite3.Error:
            raise HTTPException(503, 'No se pudo comprobar la identidad del nodo para consultar su historial.') from None
    if uid:
        filters['device_uid'] = uid
    elif origin is not None:
        filters['origin'] = origin
    if action is not None:
        filters['action'] = action
    if device is not None:
        filters['device'] = device
    if fingerprint is not None:
        if not re.fullmatch('[0-9]{1,10}:[0-9]{1,10}', fingerprint):
            raise HTTPException(400, 'Definición de la acción no válida.')
        filters['fingerprint'] = fingerprint
    local = _local(filters, cursor, limit + 1)
    available = True
    try:
        cloud = _cloud(filters, cursor, limit + 1)
    except Exception:
        cloud, available = [], False
    merged = {event['event_id']: event for event in [*local, *cloud]}
    rows = sorted(merged.values(), key=lambda event: (event['occurred_at'], event['event_id']), reverse=True)
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = f'{rows[-1]["occurred_at"]!r},{rows[-1]["event_id"]}' if more else None
    return dict(events=rows, cloud_available=available, has_more=more, next_cursor=next_cursor)


def _tracked_config(code, details):
    if code not in USB_CONFIG_STATES:
        return False
    if code not in LEGACY_USB_CODES or 'reason_code' in details:
        return True
    operation = details.get('operation_id')
    return operation is not None and not (
        isinstance(operation, str) and re.fullmatch(
            '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', operation))


def _check_config_event(identifier, code, origin, uid, details):
    with closing(gateway_connect(f'file:{netstatus.DB_PATH}?mode=ro', uri=True, timeout=2)) as conn:
        row = conn.execute('SELECT code,origin,device_uid,data_json FROM operational_events WHERE event_id=?',
                           (identifier,)).fetchone()
    if row and row[:3] == (code, origin, uid):
        stored = json.loads(row[3])
        if all(stored.get(key) == details.get(key) for key in ('operation_id', 'config_hash', 'state', 'reason')):
            return
    raise HTTPException(409, 'El evento no corresponde a la operación de configuración registrada.')


def _record_config_stage(code, origin, uid, data):
    operation, digest, state = data.get('operation_id'), data.get('config_hash'), data.get('state')
    if (not uid or uid == '0'*12 or origin == 255 or not isinstance(operation, str)
            or not re.fullmatch('[0-9a-f]{32}', operation) or not isinstance(digest, str)
            or not re.fullmatch('[0-9a-f]{64}', digest) or state not in USB_CONFIG_STATES[code]
            or data.get('kind', 'node') != 'node'
            or set(data) - {'operation_id', 'config_hash', 'state', 'kind', 'reason_code'}):
        raise ValueError
    details = dict(operation_id=operation, config_hash=digest, state=state, kind='node')
    if 'reason_code' in data:
        reason = data['reason_code']
        if not isinstance(reason, str) or not re.fullmatch('[a-z][a-z0-9_]{0,47}', reason) or state == 'requested':
            raise ValueError
        details['reason'] = reason
    namespace = uuid.UUID(hex=operation)
    request_code = 'node.config.usb.requested'
    identifier = uuid.uuid5(namespace, request_code).hex
    if code != request_code:
        _check_config_event(identifier, request_code, origin, uid,
                            dict(operation_id=operation, config_hash=digest, state='requested'))
        identifier = uuid.uuid5(namespace, f'{code}:{state}:{origin}:{uid}:{digest}').hex
    record_action(netstatus.DB_PATH, code, origin=origin, data=details, event_id=identifier, device_uid=uid)
    # La inserción es idempotente incluso si dos visores presentan la misma operación a la vez.
    _check_config_event(identifier, code, origin, uid, details)
    if state in ('failed', 'reverted', 'confirmed'):
        from identityapi import identity
        with closing(gateway_connect(netstatus.DB_PATH, timeout=2)) as conn, conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='identity_address_assignments'").fetchone():
                conn.execute('BEGIN IMMEDIATE')
                identity.record_address_receipt(conn, operation, uid, origin, digest, state)
    return identifier


@router.post('/usb')
async def usb_event(request: Request):
    if request.headers.get('x-modulinkr-events') != '1':
        raise HTTPException(403, 'El evento debe proceder de una operación del visor.')
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError
        if not isinstance(body.get('request_id'), str):
            raise ValueError
        identifier = uuid.UUID(body['request_id']).hex
        code = body['code']
        origin = body['origin']
        uid = body.get('device_uid')
        if uid is not None and (not isinstance(uid, str) or not re.fullmatch('[0-9a-f]{12}', uid)):
            raise ValueError
        if type(origin) is not int or not 1 <= origin <= 255:
            raise ValueError
        details = body.get('data', {})
        if not isinstance(details, dict):
            raise ValueError
        if _tracked_config(code, details):
            return dict(event_id=_record_config_stage(code, origin, uid, details), state='recorded')
        if code not in LEGACY_USB_CODES or set(details) - {'state', 'version', 'config_hash', 'operation_id', 'kind'}:
            raise ValueError
        if uid is None and (origin != 255 or details.get('kind') not in ('node', 'radio')):
            raise ValueError
        if any(not isinstance(value, (str, int, float, bool)) or isinstance(value, str) and len(value) > 128 for value in details.values()):
            raise ValueError
        event_id = record_action(netstatus.DB_PATH, code, origin=origin, data=details, event_id=identifier, device_uid=uid)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, 'Evento USB no válido.') from None
    return dict(event_id=event_id, state='recorded')
