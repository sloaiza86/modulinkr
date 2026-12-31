"""Entrega de escrituras de catálogo con acuse independiente de la sesión web."""
import asyncio
from contextlib import closing
import json
import logging
from pathlib import Path
import re
import sqlite3
import time

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

import cloud_runtime
from cloud_client import CloudError
import commandapi
import identityapi
import maintenanceapi
import netstatus
from sqlite_contention import gateway_connect

LOG = logging.getLogger('modulinkr.integrations')
ROUTE = 'external-mqtt/commands/'
MCP_ROUTE = 'external-mcp/commands/'
CLIENT_PREFIX = {ROUTE: 'ext_', MCP_ROUTE: 'mcp_'}
SCHEMA = """CREATE TABLE IF NOT EXISTS integration_commands(
    deployment TEXT NOT NULL, command_id TEXT NOT NULL, client_id TEXT NOT NULL, point_key TEXT NOT NULL,
    request_id INTEGER, expires INTEGER NOT NULL, initial TEXT NOT NULL, reported TEXT,
    PRIMARY KEY(deployment,command_id))"""


def database():
    connection = gateway_connect(Path(netstatus.DB_PATH).absolute().as_uri() + '?mode=rw', uri=True, timeout=2)
    connection.row_factory = sqlite3.Row
    return closing(connection)


def enqueue(conn, item, control):
    origin, uid = item['origin'], item['device_uid']
    identityapi.require(conn, origin)
    row = conn.execute('SELECT catalog_json FROM node_catalog WHERE origin_id=?', (origin,)).fetchone()
    catalog = json.loads(row[0]) if row else {}
    if (control['unavailable'] or not catalog.get('write_capable')
            or not commandapi.catalog_matches_binding(conn, origin, uid)
            or (uid, item['catalog_tag']) != (catalog.get('device_uid'), catalog.get('catalog_tag'))
            or type(item['device']) is not int or type(item['signature']) is not int):
        return None, 'rejected'
    actions = [a for a in catalog['writes']
               if (a['device'], a['id'], a['signature']) == (item['device'], item['action_id'], item['signature'])]
    if len(actions) != 1:
        return None, 'rejected'
    action = actions[0]
    ui = action.get('ui') or {}
    if ui.get('advanced') or ui.get('confirm'):
        return None, 'rejected'
    commandapi.validate_value(action, item['value'])
    maintenanceapi.check_operations(include_commands=False)
    now = time.time()
    if not now < item['expires_at'] <= int(now) + 300:
        return None, 'expired'
    # La huella del catálogo también se verifica al transmitir, incluso si se conserva el ID de acción.
    pinned = dict(action, integration_catalog_tag=item['catalog_tag'])
    request_id = commandapi.queue_action(conn, origin, uid, pinned, item['value'], now,
                                         lambda _: ValueError('node_busy'), deadline=item['expires_at'])
    return request_id, 'queued'


def accept(deployment, item, route=ROUTE):
    if (not re.fullmatch('[0-9a-f]{32}', item['command_id'])
            or not re.fullmatch(CLIENT_PREFIX[route] + '[0-9a-f]{24}', item['client_id'])
            or not re.fullmatch('[0-9a-f]{32}', item['point_key']) or type(item['origin']) is not int
            or not 1 <= item['origin'] <= 254 or type(item['expires_at']) is not int):
        raise ValueError('invalid_claim')
    key = deployment, item['command_id']
    try:
        control = commandapi.node_control(item['origin']) if not maintenanceapi.pending() else None
    except HTTPException:
        control = None
    with database() as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(SCHEMA)
        if conn.execute('SELECT 1 FROM integration_commands WHERE deployment=? AND command_id=?', key).fetchone():
            return
        request_id, state = None, 'rejected'
        if control is not None:
            try:
                request_id, state = enqueue(conn, item, control)
            except (HTTPException, KeyError, TypeError, ArithmeticError, ValueError):
                pass
        # La correlación y la escritura se confirman en la misma transacción.
        conn.execute('INSERT INTO integration_commands VALUES(?,?,?,?,?,?,?,NULL)',
                     (*key, item['client_id'], item['point_key'], request_id, item['expires_at'], state))
    LOG.info('event=integration.command id=%s client=%s origin=%s request=%s state=%s',
             item['command_id'], item['client_id'], item['origin'], request_id, state)


def outcome(row, now, checks):
    if row['initial'] != 'queued':
        return row['initial']
    state = row['state']
    if state == 'confirmed':
        if row['verification_conflict']:
            return 'confirmed'
        if row['verified_ts'] is not None:
            return 'verified'
        if row['reported'] == 'confirmed' and json.loads(row['action_json']).get('read_channels'):
            if row['origin'] not in checks:
                checks[row['origin']] = commandapi.node_control(row['origin'])
            control = checks[row['origin']]
            if any(op['id'] == row['request_id'] and op['verification'] == 'verified' for op in control['operations']):
                return 'verified'
        return 'confirmed'
    if state in ('rejected', 'error'):
        return state
    if state == 'queued' and not row['attempts'] and now >= row['expires']:
        return 'expired'
    if state in commandapi.ACTIVE and now < row['expires'] + 30:
        return 'queued'
    return 'uncertain'


# Cada sondeo tiene un único responsable por ruta. Si se recibe el acuse y
# falla SQLite, la siguiente vuelta solo debe completar el registro local.
_pending_receipts = {}


def _record_receipt(route):
    database_id, deployment, command_id, state = _pending_receipts[route]
    if database_id == _database_id():
        with database() as conn, conn:
            conn.execute('UPDATE integration_commands SET reported=? WHERE deployment=? AND command_id=?',
                         (state, deployment, command_id))
    del _pending_receipts[route]


def _database_id():
    info = Path(netstatus.DB_PATH).stat()
    return info.st_dev, info.st_ino


def report(deployment, configuration, route=ROUTE):
    if route in _pending_receipts:
        _record_receipt(route)
    database_id = _database_id()
    now = time.time()
    with database() as conn, conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='integration_commands'").fetchone():
            return False
        if conn.execute('SELECT 1 FROM integration_commands WHERE expires<? LIMIT 1', (now - 86400,)).fetchone():
            conn.execute('DELETE FROM integration_commands WHERE expires<?', (now - 86400,))
        rows = conn.execute("""SELECT x.*,m.origin,m.state,m.attempts,m.verified_ts,m.verification_conflict,m.action_json
            FROM integration_commands x LEFT JOIN modbus_commands m ON m.id=x.request_id
            WHERE x.deployment=? AND x.client_id GLOB ? AND (x.reported IS NULL OR x.reported='queued'
                OR (m.verification_conflict=1 AND x.reported IN ('verified','confirmed','uncertain'))
                OR (x.reported IN ('uncertain','confirmed') AND x.expires>?))
            ORDER BY x.reported IS NOT NULL, x.expires DESC""", (deployment, CLIENT_PREFIX[route] + '*', now - 900)).fetchall()
    checks = {}
    for row in rows:
        try:
            state = outcome(row, now, checks)
            correction = state == 'confirmed' and row['verification_conflict']
            if state == row['reported'] and not correction:
                continue
            body = {'state': state}
            if correction:
                body['verification_conflict'] = True
            result = cloud_runtime.request('POST', route + row['command_id'] + '/result', body=body,
                                           configuration=configuration, timeout=5)
            state = result['state']
            if correction and state == 'confirmed':
                state = 'sample_conflict'
                LOG.warning('event=integration.verification_revoked id=%s client=%s request=%s reason=sample_conflict',
                            row['command_id'], row['client_id'], row['request_id'])
        except HTTPException:
            continue
        except CloudError as error:
            if error.status not in (404, 409):
                raise
            state = 'closed'
        _pending_receipts[route] = database_id, deployment, row['command_id'], state
        _record_receipt(route)
    return bool(rows)


def cycle(available, route=ROUTE):
    configuration = cloud_runtime.settings()
    if not configuration.url:
        return 30
    deployment = configuration.deployment_id or cloud_runtime.gateway_uid()
    active = report(deployment, configuration, route)
    if not available():
        return 5
    result = cloud_runtime.request('POST', route + 'claim', body={}, configuration=configuration, timeout=5)
    if result['command'] and configuration == cloud_runtime.settings():
        if not available():
            return 5
        accept(deployment, result['command'], route)
        report(deployment, configuration, route)
        return 1
    return 3 if active or result.get('enabled') else 30


async def run_worker(ready, available, wake):
    # Cada integración conserva su temporización aunque falle el transporte de la otra.
    await asyncio.gather(*(_poll(ready, available, wake, route) for route in CLIENT_PREFIX))


async def _poll(ready, available, wake, route):
    while True:
        try:
            wake.clear()
            delay = await run_in_threadpool(cycle, available, route) if ready() else 30
        except CloudError:
            delay = 15
        except Exception as error:
            LOG.warning('event=integration.sync_failed reason=%s', type(error).__name__)
            delay = 15
        try:
            await asyncio.wait_for(wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass
