"""Eventos, supervisión y borrados revisados del despliegue autenticado."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import stat
import math
import re
import time
from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .availability_history import node_availability
from .context import connection, principal, registry_context
from .data_routes import QUARANTINE_REASONS, _parse_range, _quarantine_can_delete
from .history_labels import device_label, write_labels
from .errors import ApiError
from .external_mcp import service_health as mcp_service_health

LOG = logging.getLogger('modulinkr.api.operations')
router = APIRouter()
EVENT_FIELDS = ('event_id', 'occurred_at', 'observed_at', 'origin', 'device_uid', 'code', 'level', 'source', 'data', 'received_at')
MAX_DELETION_ROWS = 200000


class DeletionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    scope: Literal['selected', 'filtered', 'all']
    ids: list[str] | None = Field(None, min_length=1, max_length=50)
    origin: int | None = Field(None, ge=0, le=254)
    reason: str | None = Field(None, max_length=32)


class DeletionConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    token: str = Field(min_length=1, max_length=128)


class EventConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    ids: list[str] = Field(min_length=1, max_length=1000)


def actor_identity(request):
    principal().require('quarantine.delete')
    actor = request.headers.get('x-modulinkr-actor', '')
    if not re.fullmatch('[0-9a-f]{64}', actor):
        raise ApiError(403, 'operator_identity_required')
    return principal().fingerprint + ':' + actor


def deletion_filter(body):
    supplied = body.model_fields_set
    if body.scope == 'selected' and supplied == {'scope', 'ids'} and body.ids:
        if any(not re.fullmatch('[0-9]{1,19}', value) or not 0 < int(value) <= 9223372036854775807 for value in body.ids):
            raise ApiError(400, 'quarantine_ids_invalid')
        return 'q.quarantine_id = ANY(%s)', (sorted({int(value) for value in body.ids}),)
    if body.scope == 'filtered' and supplied == {'scope', 'origin', 'reason'}:
        if body.origin is None or body.reason is None or (body.reason and body.reason not in QUARANTINE_REASONS) or not (body.origin or body.reason):
            raise ApiError(400, 'quarantine_filter_invalid')
        return "(%s=0 OR q.origin=%s) AND (%s='' OR q.reason=%s)", (body.origin, body.origin, body.reason, body.reason)
    if body.scope == 'all' and supplied == {'scope'}:
        return 'TRUE', ()
    raise ApiError(400, 'quarantine_scope_invalid')


@router.post('/quarantine/deletion-plans')
def prepare_deletion(body: DeletionRequest, request: Request):
    actor = actor_identity(request)
    where, params = deletion_filter(body)
    conn = connection()
    try:
        conn.set_session(readonly=True, isolation_level='REPEATABLE READ')
        with conn, conn.cursor() as cur:
            if not _quarantine_can_delete(cur):
                raise ApiError(403, 'quarantine_deletion_disabled')
            cur.execute('SELECT q.quarantine_id, q.origin FROM quarantine q WHERE ' + where
                        + ' ORDER BY q.quarantine_id LIMIT %s', (*params, MAX_DELETION_ROWS + 1))
            rows = cur.fetchall()
            if not rows:
                raise ApiError(409, 'quarantine_scope_empty')
            if len(rows) > MAX_DELETION_ROWS:
                raise ApiError(409, 'quarantine_scope_too_large')
        token = registry_context.get().prepare_deletion(actor, principal().deployment_id, body.scope, [row[0] for row in rows])
        return {'token': token, 'scope': body.scope, 'count': len(rows),
                'nodes': sorted({row[1] for row in rows}), 'expires_in': 300}
    finally:
        conn.close()


@router.post('/quarantine/deletion-plans/confirm')
def confirm_deletion(body: DeletionConfirmation, request: Request):
    actor = actor_identity(request)
    plan = registry_context.get().consume_deletion(body.token, actor, principal().deployment_id)
    conn = connection()
    try:
        conn.set_session(readonly=False)
        with conn, conn.cursor() as cur:
            cur.execute('DELETE FROM quarantine WHERE quarantine_id=ANY(%s) RETURNING quarantine_id', (plan['ids'],))
            deleted = len(cur.fetchall())
        LOG.info('event=quarantine.deleted gateway=%s scope=%s reviewed=%d deleted=%d',
                 principal().device_uid, plan['scope'], len(plan['ids']), deleted)
        return {'deleted': deleted, 'reviewed': len(plan['ids']), 'skipped': len(plan['ids']) - deleted}
    finally:
        conn.close()


@router.get('/events')
def event_history(origin: int | None = Query(None, ge=1, le=255), uid: str | None = None,
                  action: str | None = Query(None, max_length=96), device: int | None = Query(None, ge=0, le=255),
                  before: str | None = Query(None, max_length=80), limit: int = Query(50, ge=1, le=101),
                  fingerprint: str | None = None, family: str | None = None):
    conditions, params = [], []
    if family is not None:
        if family != 'writes':
            raise ApiError(400, 'event_family_invalid')
        conditions.append("code LIKE %s")
        params.append("write.%")
    if uid is not None and not re.fullmatch('[0-9a-f]{12}', uid):
        raise ApiError(400, 'device_uid_invalid')
    if fingerprint is not None and not re.fullmatch('[0-9]{1,10}:[0-9]{1,10}', fingerprint):
        raise ApiError(400, 'action_fingerprint_invalid')
    for key, value in (('device_uid', uid), ('origin', origin if uid is None else None),
                       ("data->>'action_key'", action), ("data->>'device'", device),
                       ("data->>'action_fingerprint'", fingerprint)):
        if value is not None:
            conditions.append(key + '=%s')
            params.append(str(value) if key == "data->>'device'" else value)
    if before is not None:
        try:
            stamp, identifier = before.split(',')
            stamp = float(stamp)
            if not math.isfinite(stamp) or stamp < 0 or not re.fullmatch('[0-9a-f]{32}', identifier):
                raise ValueError()
            at = datetime.fromtimestamp(stamp, timezone.utc)
        except (ValueError, OverflowError):
            raise ApiError(400, 'event_cursor_invalid') from None
        conditions.append('(occurred_at,event_id)<(%s,%s)')
        params.extend((at, identifier))
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    with connection() as conn, conn.cursor() as cur:
        if not _has_event_table(cur):
            return []
        cur.execute('SELECT event_id,extract(epoch FROM occurred_at),extract(epoch FROM observed_at),origin,device_uid,code,level,source,data,extract(epoch FROM received_at) FROM operational_events'
                    + where + ' ORDER BY occurred_at DESC,event_id DESC LIMIT %s', (*params, limit))
        return [dict(zip(EVENT_FIELDS, (row[0], float(row[1]), float(row[2]), *row[3:9], float(row[9])))) for row in cur.fetchall()]


def _write_key(origin, device, fingerprint, action):
    return f"write:{origin}/{device if device is not None else ''}/{fingerprint or ''}/{action or ''}"


def _has_event_table(cur):
    # La primera ingesta crea la tabla del despliegue. La plantilla existe desde la migración 009.
    cur.execute("""SELECT to_regclass(quote_ident(current_schema()) || '.operational_events'),
                          to_regclass('public.operational_events'), current_schema()""")
    table, template, schema = cur.fetchone()
    if template is None:
        raise ApiError(503, 'database_unavailable')
    if schema == 'pg_catalog':
        # PostgreSQL omite del ámbito tanto los esquemas ausentes como los que no permiten el acceso.
        cur.execute('SELECT to_regnamespace(%s)', ('ml_' + principal().deployment_id,))
        if cur.fetchone()[0] is not None:
            raise ApiError(503, 'database_unavailable')
    return table is not None


@router.get('/measurements/writes/catalog')
def write_catalog(start: str, end: str):
    """Incluye las órdenes configuradas y las ya retiradas que se pidieron durante el periodo."""
    t0, t1 = _parse_range(start, end)
    with connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT c.origin,c.catalog_json FROM identity_catalogs c
                       JOIN node_location_configs a ON a.device_uid=c.device_uid AND a.origin=c.origin
                           AND a.catalog_tag=c.tag ORDER BY c.origin""")
        options = {}
        for origin, catalog in cur:
            for action in catalog.get('writes') or []:
                signature = action.get('signature')
                fingerprint = f"{signature}:{action.get('read_signature') or 0}" if signature is not None else ''
                identifier = _write_key(origin, action.get('device'), fingerprint, action['id'])
                options[identifier] = dict(id=identifier, origin=origin, node_name=catalog.get('name'),
                    device=action.get('device'), device_name=device_label(catalog, action),
                    name=action.get('name') or action['id'], unit=action.get('unit'))
        if _has_event_table(cur):
            cur.execute("""SELECT DISTINCT ON (origin,data->>'device',data->>'action_fingerprint',data->>'action_key')
                                  origin,device_uid,data
                           FROM operational_events
                           WHERE code='write.requested' AND occurred_at >= %s AND occurred_at < %s
                           ORDER BY origin,data->>'device',data->>'action_fingerprint',data->>'action_key',
                                    occurred_at DESC,event_id DESC""", (t0,t1))
            previous = []
            for origin, uid, data in cur:
                key, fingerprint = data.get('action_key'), data.get('action_fingerprint')
                identifier = _write_key(origin, data.get('device'), fingerprint, key)
                if identifier not in options:
                    previous.append(dict(id=identifier, origin=origin, device_uid=uid, node_name=data.get('node_name'),
                        device=data.get('device'), device_name=None, action_key=key, action_fingerprint=fingerprint,
                        name=data.get('name') or key, unit=data.get('unit')))
            write_labels(cur, previous)
            for record in previous:
                del record['action_fingerprint'], record['action_key'], record['device_uid']
                options[record['id']] = record
        return list(options.values())


@router.get('/measurements/writes')
def write_history(start: str, end: str, before: str | None = Query(None, max_length=80),
                  limit: int = Query(50, ge=1, le=500), series: list[str] | None = Query(None, max_length=128)):
    """Selecciona por fecha de solicitud y conserva el último resultado de cada orden."""
    t0, t1 = _parse_range(start, end)
    stamp, identifier = t1, ''
    if before is not None:
        try:
            value, identifier = before.split(',')
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None or not t0 <= stamp < t1 or not re.fullmatch('[0-9a-f]{32}', identifier):
                raise ValueError
        except ValueError:
            raise ApiError(400, 'event_cursor_invalid') from None
    with connection() as conn, conn.cursor() as cur:
        if not _has_event_table(cur):
            return dict(writes=[], next_cursor=None)
        # Una nueva solicitud delimita el uso del mismo número de orden tras sustituir el Gateway.
        # El resultado puede llegar después del periodo. La lectura de retorno nunca sustituye al valor pedido.
        cur.execute("""WITH batch AS (
            SELECT event_id, occurred_at, origin, device_uid, data
            FROM operational_events
            WHERE code='write.requested' AND occurred_at >= %s AND (occurred_at,event_id) < (%s,%s)
              AND (%s::text[] IS NULL OR
                   concat('write:',origin,'/',data->>'device','/',data->>'action_fingerprint','/',data->>'action_key')
                       = ANY(%s::text[]))
            ORDER BY occurred_at DESC, event_id DESC LIMIT %s
        ), timeline AS (
            SELECT e.event_id, e.occurred_at, e.observed_at, e.code, e.data,
                   e.origin, e.device_uid, e.data->>'operation_id' AS operation,
                   count(*) FILTER (WHERE e.code='write.requested') OVER (
                       PARTITION BY e.origin,e.device_uid,e.data->>'operation_id'
                       ORDER BY e.occurred_at, e.code<>'write.requested', e.observed_at, e.event_id
                   ) AS generation
            FROM operational_events e
            WHERE e.occurred_at >= (SELECT min(occurred_at) FROM batch)
              AND e.code IN ('write.requested','write.state','write.observed')
              AND e.data->>'operation_id' IN (SELECT data->>'operation_id' FROM batch)
        ), outcomes AS (
            SELECT event_id, code, first_value(data->>'state') OVER (
                PARTITION BY origin,device_uid,operation,generation
                ORDER BY occurred_at DESC, code<>'write.requested' DESC, observed_at DESC, event_id DESC
            ) AS state
            FROM timeline
        )
        SELECT b.event_id, b.occurred_at, b.origin, b.device_uid, b.data, o.state
        FROM batch b LEFT JOIN outcomes o ON o.event_id=b.event_id AND o.code='write.requested'
        ORDER BY b.occurred_at DESC, b.event_id DESC""", (t0, stamp, identifier, series, series, limit + 1))
        rows = cur.fetchall()
        records = [dict(event_id=event_id, requested_at=at.isoformat(), origin=origin, device_uid=uid,
                        node_name=data.get('node_name'), device=data.get('device'), device_name=None,
                        action_key=data.get('action_key'), action_fingerprint=data.get('action_fingerprint'),
                        name=data.get('name'), kind=data.get('kind'), unit=data.get('unit'),
                        value=data.get('value'), state=state or data.get('state') or 'requested')
                   for event_id, at, origin, uid, data, state in rows[:limit]]
        write_labels(cur, records)
        for record in records:
            record['series_id'] = _write_key(record['origin'], record['device'], record['action_fingerprint'], record['action_key'])
            del record['action_fingerprint'], record['device_uid']
        cursor = f"{records[-1]['requested_at']},{records[-1]['event_id']}" if len(rows) > limit else None
        return dict(writes=records, next_cursor=cursor)


@router.post('/events/confirmations')
def confirm_events(body: EventConfirmation):
    if any(not re.fullmatch('[0-9a-f]{32}', identifier) for identifier in body.ids):
        raise ApiError(400, 'event_ids_invalid')
    with connection() as conn, conn.cursor() as cur:
        if not _has_event_table(cur):
            return {'ids': []}
        cur.execute('SELECT event_id FROM operational_events WHERE event_id=ANY(%s)', (sorted(set(body.ids)),))
        return {'ids': [row[0] for row in cur.fetchall()]}


def _local_health(now):
    # La copia local no contiene lecturas, credenciales ni datos de otros despliegues.
    compose = os.getenv('MODULINKR_SERVER_PLATFORM') == 'compose'
    root = Path('/var/lib/modulinkr/monitor' if compose else '/run/modulinkr-monitor')
    try:
        descriptor = os.open(root / 'summary.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or not 0 < info.st_size <= 8192
                    or info.st_uid != root.stat().st_uid):
                return {}
            payload = json.loads(stream.read(8193))
        observation = payload['server_availability']
        states = payload['services']
        if (not isinstance(states, dict) or not isinstance(observation, dict)
                or not 0 <= now - observation['measured_at'] <= 90
                or any(not re.fullmatch('[a-z_]{1,32}', key) or state not in ('up', 'down', 'disabled', 'unknown')
                       for key, state in states.items())
                or any(value is not None and (type(value) not in (int, float) or not math.isfinite(value))
                       for value in observation.values())):
            return {}
        return {'services': states, 'server_availability': observation, 'monitor_status': 'current'}
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return {}


@router.get('/system/status')
def system_status():
    now = time.time()
    result = dict(checked_at=now, connected=True, current=True, size=None, disk=None,
                  consumer=None, quarantine=None, resources=None, node_availability=None)
    try:
        conn = connection()
        with conn, conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='3s'")
            cur.execute('SELECT pg_database_size(current_database())')
            result['size'] = cur.fetchone()[0]
            schema = 'ml_' + principal().deployment_id
            cur.execute('SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname=%s)', (schema,))
            if cur.fetchone()[0]:
                cur.execute('SELECT COUNT(*) FROM quarantine')
                result['quarantine'] = cur.fetchone()[0]
                cur.execute("SELECT to_regclass('node_availability_observations')")
                if cur.fetchone()[0] is not None:
                    result['node_availability'] = node_availability(cur, now - 86400, now, 1)
                cur.execute("SELECT to_regclass('identity_incidents')")
                if cur.fetchone()[0] is not None:
                    cur.execute('SELECT kind,origin,detail FROM identity_incidents')
                    result['identity_incidents'] = [dict(kind=row[0], origin=row[1], detail=row[2])
                                                    for row in cur.fetchall()]
            else:
                result['quarantine'] = 0
            cur.execute("SELECT to_regclass('public.system_health')")
            if cur.fetchone()[0] is None:
                result['monitor_status'] = 'not_installed'
            else:
                cur.execute('SELECT EXTRACT(EPOCH FROM measured_at),payload FROM public.system_health WHERE id=1')
                row = cur.fetchone()
                if row and 0 <= now - float(row[0]) <= 90:
                    payload = row[1]
                    result['disk'], result['resources'] = payload.get('disk'), payload.get('resources')
                    result['services'] = payload.get('services', {})
                    result['server_availability'] = payload.get('server_availability')
                    consumer = payload.get('consumer')
                    if consumer and 0 <= now - consumer.get('checked_at', 0) <= 90:
                        result['consumer'] = consumer
                    result['monitor_status'] = 'current'
                else:
                    result['monitor_status'] = 'stale'
    except Exception:
        result.update(current=False, error_code='system_status_incomplete')
        LOG.warning('event=api.supervision_partial')
    if result.get('monitor_status') != 'current':
        result.update(_local_health(now))
    if result.get('monitor_status') == 'current':
        # El monitor cubre los servicios comunes. La concesión de MCP pertenece a este despliegue.
        state = mcp_service_health(connection, principal().deployment_id) if result['current'] else 'unknown'
        result['services'] = dict(result['services'], external_mcp=state)
    result['measured_at'] = now
    return result
