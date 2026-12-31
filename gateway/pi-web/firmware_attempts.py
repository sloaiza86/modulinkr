"""Registro de intentos USB y bloqueos anteriores a la creación de campañas."""

from contextlib import contextmanager
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
import uuid
from typing import Literal

from fastapi import APIRouter, Body, Header, HTTPException, Query

import netstatus
from event_observer import events
from sqlite_contention import gateway_connect

router = APIRouter(prefix='/api/firmware/attempts', tags=['firmware_attempts'])

USB_REASONS = {
    'preparation': frozenset((
        'usb_disconnected', 'firmware_unavailable', 'firmware_version_changed', 'downgrade_blocked',
        'image_unavailable', 'image_invalid', 'device_changed', 'unknown_failure',
    )),
    'installation': frozenset((
        'usb_disconnected', 'bootloader_unavailable', 'chip_mismatch', 'flash_write_failed', 'unknown_failure',
    )),
    'boot': frozenset(('usb_disconnected', 'device_changed', 'boot_confirmation_failed', 'unknown_failure')),
}
CAMPAIGN_REASONS = frozenset((
    'downgrade_blocked',
    'campaign_image_unavailable', 'campaign_image_storage_invalid', 'campaign_image_integrity_failed',
    'campaign_image_version_changed', 'campaign_image_metadata_conflict', 'campaign_image_size_invalid',
    'campaign_image_already_installed', 'campaign_gateway_identity_unverified',
    'campaign_device_identity_unverified', 'campaign_device_identity_blocked',
    'campaign_timezone_changed', 'campaign_storage_unavailable',
))
IDENTIFIER = re.compile('[a-f0-9]{32}')
UID = re.compile('[a-f0-9]{12}')
VERSION = re.compile('[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,95}')
FAULTS = events.FIRMWARE_FAILURES + " AND json_type(data_json,'$.reason')='text'"
CHANNELS = {'usb': 'firmware.usb.failed', 'campaign': 'firmware.campaign.blocked'}


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name('firmware-attempts.es.json').read_text())


def _table_exists(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='operational_events'").fetchone() is not None


def _event(conn, identifier):
    row = conn.execute('SELECT code,origin,device_uid,data_json FROM operational_events WHERE event_id=?',
                       (identifier,)).fetchone()
    return (row[0], row[1], row[2], json.loads(row[3])) if row else None


def _persist(conn, identifier, code, origin, uid, data):
    previous = _event(conn, identifier)
    if previous:
        stored = {key: value for key, value in previous[3].items() if key != 'node_name'}
        if previous[:3] != (code, origin, uid) or stored != data:
            raise HTTPException(409, 'firmware_attempt_conflict')
        return identifier
    identity_known = False
    if origin < 255 and uid and conn.execute("SELECT 1 FROM sqlite_master WHERE name='identity_bindings'").fetchone():
        identity_known = conn.execute('SELECT 1 FROM identity_bindings WHERE origin=? AND uid=? AND conflict=0',
                                      (origin, uid)).fetchone() is not None
    if not identity_known:
        data = {**data, 'node_name': None}
    return events.append(conn, code, origin=origin, device_uid=uid, source='web.operation',
                         level='error' if 'reason' in data else 'info', data=data, event_id=identifier)


def record_campaign_block(conn, request_id, reason, version=None):
    if not isinstance(request_id, str) or not IDENTIFIER.fullmatch(request_id) or reason not in CAMPAIGN_REASONS:
        raise ValueError('firmware_campaign_attempt_invalid')
    code = 'firmware.campaign.blocked'
    identifier = uuid.uuid5(uuid.UUID(hex=request_id), f'{code}.{reason}').hex
    events.initialize(conn)
    if _event(conn, identifier):
        return identifier
    data = dict(operation_id=request_id, kind='campaign', state='blocked', reason=reason,
                current={'phase': 'preparation'})
    if isinstance(version, str) and VERSION.fullmatch(version):
        data['version'] = version
    return _persist(conn, identifier, code, 255, None, data)


@contextmanager
def _database(mode):
    path = Path(netstatus.DB_PATH).resolve()
    conn = gateway_connect(path.as_uri() + '?mode=' + mode, uri=True, timeout=3)
    try:
        yield conn
    finally:
        conn.close()


@router.post('/usb', operation_id='record_firmware_usb_attempt')
def usb_attempt(body: dict = Body(...), x_modulinkr_events: str | None = Header(None)):
    if x_modulinkr_events != '1':
        raise HTTPException(403, 'firmware_attempt_source_required')
    operation = body.get('operation_id')
    state, origin, uid, version = (body.get(key) for key in ('state', 'origin', 'device_uid', 'version'))
    if (set(body) - {'operation_id', 'state', 'origin', 'device_uid', 'version', 'phase', 'reason'}
            or not isinstance(operation, str) or not IDENTIFIER.fullmatch(operation)
            or state not in ('requested', 'failed', 'confirmed')
            or type(origin) is not int or not 1 <= origin <= 255
            or (uid is None and origin != 255)
            or (uid is not None and (not isinstance(uid, str) or not UID.fullmatch(uid) or uid == '0' * 12))
            or (version is not None and (not isinstance(version, str) or not VERSION.fullmatch(version)))):
        raise HTTPException(400, 'firmware_attempt_invalid')
    data = dict(operation_id=operation, state=state, kind='node')
    if version is not None:
        data['version'] = version
    if state == 'failed':
        phase, reason = body.get('phase'), body.get('reason')
        if not isinstance(phase, str) or not isinstance(reason, str) or reason not in USB_REASONS.get(phase, ()):
            raise HTTPException(400, 'firmware_attempt_invalid')
        data.update(reason=reason, current={'phase': phase})
    elif 'reason' in body or 'phase' in body or state == 'confirmed' and version is None:
        raise HTTPException(400, 'firmware_attempt_invalid')
    operation_uuid = uuid.UUID(hex=operation)
    request_id = uuid.uuid5(operation_uuid, 'firmware.usb.requested').hex
    identifier = request_id if state == 'requested' else uuid.uuid5(operation_uuid, 'firmware.usb.result').hex
    try:
        with _database('rw') as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            events.initialize(conn)
            if state != 'requested':
                previous = _event(conn, request_id)
                if (not previous or previous[:3] != ('firmware.usb.requested', origin, uid)
                        or previous[3].get('version', version) != version):
                    raise HTTPException(409, 'firmware_attempt_request_missing')
            _persist(conn, identifier, 'firmware.usb.' + state, origin, uid, data)
    except sqlite3.Error as error:
        raise HTTPException(503, 'firmware_attempt_storage_unavailable') from error
    return dict(event_id=identifier, state='recorded')


def failures(conn, *, channel=None, attempt=None, since=None, limit=None):
    if not _table_exists(conn):
        return []
    where, values = [FAULTS], []
    for field, expression, value in (
        ('code', '= ?', CHANNELS.get(channel)), ('event_id', '= ?', attempt), ('occurred_at', '>= ?', since),
    ):
        if value is not None:
            where.append(f'{field} {expression}')
            values.append(value)
    sql = ('SELECT event_id,occurred_at,origin,device_uid,code,data_json FROM operational_events WHERE '
           + ' AND '.join(where) + ' ORDER BY occurred_at DESC,event_id DESC')
    if limit is not None:
        sql += ' LIMIT ?'
        values.append(limit)
    result = []
    for identifier, at, origin, uid, code, raw in conn.execute(sql, values):
        data = json.loads(raw)
        result.append(dict(attempt_id=identifier, at=at, origin=origin, device_uid=uid,
                           channel='usb' if code == CHANNELS['usb'] else 'campaign',
                           phase=data.get('current', {}).get('phase', 'unknown'), reason=data['reason'],
                           version=data.get('version'), node_name=data.get('node_name')))
    return result


def _usb_history(conn, limit):
    if not _table_exists(conn):
        return []
    rows = conn.execute("""SELECT event_id,occurred_at,origin,data_json FROM operational_events
                           WHERE code IN ('firmware.usb.requested','firmware.usb.confirmed','firmware.usb.failed')
                             AND json_extract(data_json,'$.kind')='node'
                             AND length(json_extract(data_json,'$.operation_id'))=32
                             AND code='firmware.usb.' || json_extract(data_json,'$.state')
                           ORDER BY round(occurred_at,6) DESC,event_id DESC LIMIT ?""", (2 * limit,))
    result = []
    for identifier, at, origin, raw in rows:
        data = json.loads(raw)
        if not IDENTIFIER.fullmatch(str(data['operation_id'])):
            continue
        if data['state'] == 'requested':
            terminal = uuid.uuid5(uuid.UUID(hex=data['operation_id']), 'firmware.usb.result').hex
            if _event(conn, terminal):
                continue
        result.append(dict(attempt_id=identifier, at=at, origin=origin, channel='usb', state=data['state'],
                           version=data.get('version'), node_name=data.get('node_name'), reason=data.get('reason')))
        if len(result) == limit:
            break
    return result


@router.get('', operation_id='list_firmware_attempts')
def list_attempts(channel: Literal['usb', 'campaign'], attempt: str | None = None,
                  limit: int = Query(20, ge=1, le=50), include_results: bool = False):
    if attempt is not None and not IDENTIFIER.fullmatch(attempt):
        raise HTTPException(400, 'firmware_attempt_invalid')
    try:
        with _database('ro') as conn:
            if include_results and channel == 'usb' and not attempt:
                return {'attempts': _usb_history(conn, limit)}
            recent = failures(conn, channel=channel, limit=limit)
            selected = failures(conn, channel=channel, attempt=attempt, limit=1) if attempt else []
            return {'attempts': selected + [row for row in recent if row['attempt_id'] != attempt]}
    except sqlite3.Error as error:
        raise HTTPException(503, 'firmware_attempt_storage_unavailable') from error
