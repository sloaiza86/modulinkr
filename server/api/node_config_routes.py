"""Registro y recuperación de configuraciones con alcance de despliegue."""
from __future__ import annotations

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response
import psycopg2
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .context import connection, current_gateway, principal, registry_context
from .errors import ApiError
from .identities import authoritative_gateway, valid_uid
from .node_config_store import NodeConfigSnapshot
from .user_routes import bearer, service

router = APIRouter(prefix='/node-configurations')
LOG = logging.getLogger('modulinkr.api')
MAX_REQUEST_BYTES = 32_768
MAX_REVISION = 2**63 - 1
NodeId = Annotated[int, Path(ge=1, le=254)]
Revision = Annotated[int, Path(ge=1, le=MAX_REVISION)]


class ActivationInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    operation_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    active: bool


class SnapshotBackupReference(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    revision: int = Field(ge=1, lt=MAX_REVISION)
    device_uid: str = Field(min_length=12, max_length=12)
    operation_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')


class SnapshotInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    operation_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    device_uid: str = Field(min_length=12, max_length=12)
    expected_revision: int = Field(ge=0, lt=MAX_REVISION)
    credentials_complete: bool
    configuration: dict
    previous_device_uid: str | None = Field(default=None, min_length=12, max_length=12)
    expected_backup: SnapshotBackupReference | None = None


def gateway_principal():
    value = principal()
    if value.purpose != 'gateway_api':
        raise ApiError(403, 'node_configuration_gateway_required')
    value.require('data.read')
    return value


def administrator(request, gateway):
    token = bearer(request)
    management = service(request)
    with management.store.connection() as conn:
        return management.actor(token, gateway, conn, admin=True)


@router.get('/activations')
def node_activations(response: Response):
    gateway = current_gateway()
    response.headers['Cache-Control'] = 'no-store'
    try:
        with connection() as conn, conn.cursor() as cursor:
            # El identificador de operación enlaza la reactivación con la baja
            # inmediatamente anterior cuando ambas comparten el mismo segundo.
            cursor.execute("""SELECT DISTINCT ON (device_uid) node_id,device_uid,operation_id,active,changed_at,
                    CASE WHEN active AND lag(node_id) OVER tied=node_id AND NOT lag(active) OVER tied
                         THEN lag(operation_id) OVER tied END
                FROM modulinkr_configuration.node_activation_changes WHERE deployment_id=%s
                WINDOW tied AS (PARTITION BY device_uid,changed_at ORDER BY change_id)
                ORDER BY device_uid,changed_at DESC,change_id DESC""", (gateway.deployment_id,))
            changes = []
            for node, uid, operation, active, changed_at, previous in cursor.fetchall():
                change = dict(node_id=node, device_uid=uid, operation_id=operation, active=active, changed_at=changed_at)
                if previous is not None:
                    change['previous_operation_id'] = previous
                changes.append(change)
    except psycopg2.Error:
        raise ApiError(503, 'node_activation_unavailable') from None
    return dict(deployment_id=gateway.deployment_id, changes=changes)


@router.get('/{node_id}/activation')
def node_activation(node_id: NodeId, request: Request, response: Response):
    gateway = current_gateway()
    administrator(request, gateway)
    response.headers['Cache-Control'] = 'no-store'
    try:
        with connection() as conn, conn.cursor() as cursor:
            cursor.execute("""WITH latest AS (
                SELECT DISTINCT ON (device_uid) device_uid,active
                FROM modulinkr_configuration.node_activation_changes
                WHERE deployment_id=%s AND node_id=%s
                ORDER BY device_uid,changed_at DESC,change_id DESC)
                SELECT (SELECT device_uid FROM nodes WHERE node_id=%s),
                       ARRAY(SELECT device_uid FROM latest WHERE NOT active ORDER BY device_uid)""",
                (gateway.deployment_id, node_id, node_id))
            uid, inactive = cursor.fetchone()
    except psycopg2.Error:
        raise ApiError(503, 'node_activation_unavailable') from None
    return dict(node_id=node_id, device_uid=uid, inactive=inactive)


@router.put('/{node_id}/activation')
def set_node_activation(node_id: NodeId, body: ActivationInput, request: Request, response: Response):
    gateway = current_gateway()
    actor = administrator(request, gateway)
    response.headers['Cache-Control'] = 'no-store'
    if not valid_uid(body.device_uid):
        raise ApiError(422, 'node_activation_invalid')
    try:
        with connection() as conn:
            conn.set_session(readonly=False)
            with conn.cursor() as cursor:
                cursor.execute('SELECT modulinkr_configuration.set_node_active(%s,%s,%s,%s,%s)',
                               (gateway.deployment_id, node_id, body.device_uid, body.operation_id, body.active))
                changed_at = cursor.fetchone()[0]
                if changed_at is None:
                    raise ApiError(409, 'node_activation_conflict')
    except psycopg2.Error:
        raise ApiError(503, 'node_activation_unavailable') from None
    LOG.info('event=node.activation_recorded deployment=%s node=%s uid=%s active=%s operation=%s actor=%s',
             gateway.deployment_id, node_id, body.device_uid, body.active, body.operation_id, actor['user']['id'])
    return dict(node_id=node_id, changed_at=changed_at, **body.model_dump())


def write_snapshot(store, deployment_id, node_id, snapshot):
    conn = connection()
    try:
        conn.set_session(readonly=False)
        with conn, conn.cursor() as cursor:
            return store.record(cursor, deployment_id, node_id, snapshot)
    finally:
        conn.close()


@router.post('/{node_id}/revisions')
async def record_node_configuration(node_id: NodeId, request: Request):
    gateway = gateway_principal()
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise ApiError(413, 'node_configuration_too_large')
        raw.extend(chunk)
    try:
        payload = SnapshotInput.model_validate(json.loads(raw))
    except (ValidationError, ValueError, UnicodeError, RecursionError):
        raise ApiError(422, 'node_configuration_invalid') from None
    if (not valid_uid(payload.device_uid)
            or (payload.previous_device_uid is not None and not valid_uid(payload.previous_device_uid))):
        raise ApiError(422, 'node_configuration_invalid')
    reference = payload.expected_backup
    if 'expected_backup' in payload.model_fields_set and (
            reference is None or not valid_uid(reference.device_uid)
            or reference.revision != payload.expected_revision
            or reference.device_uid != (payload.previous_device_uid or payload.device_uid)):
        raise ApiError(422, 'node_configuration_invalid')
    snapshot = NodeConfigSnapshot(**payload.model_dump())
    return await run_in_threadpool(write_snapshot, request.app.state.node_config_store,
                                   gateway.deployment_id, node_id, snapshot)


def recovery_enrollment(cursor, gateway, node_id):
    """Solo se acredita el equipo que conserva el número de nodo en este despliegue."""
    with registry_context.get().connection() as registry:
        if not authoritative_gateway(registry, gateway):
            return None
        cursor.execute('SELECT device_uid FROM nodes WHERE node_id=%s', (node_id,))
        node = cursor.fetchone()
        if not node or not valid_uid(node[0]):
            return None
        row = registry.execute('''
            SELECT e.device_uid FROM gateway_recovery_enrollments e
            LEFT JOIN node_replacement_bindings b
              ON b.deployment_id=e.deployment_id AND b.node_id=e.node_id
            WHERE e.deployment_id=? AND e.node_id=? AND e.device_uid=? AND e.first_generation IS NOT NULL
              AND (b.device_uid IS NULL OR b.device_uid=e.device_uid)''',
            (gateway.deployment_id, node_id, node[0])).fetchone()
        return dict(device_uid=row[0], state='enrolled') if row else None


@router.get('/{node_id}/revisions')
def list_node_configurations(node_id: NodeId, request: Request,
                             limit: Annotated[int, Query(ge=1, le=100)] = 50,
                             before: Annotated[int | None, Query(ge=1, le=MAX_REVISION)] = None):
    gateway = gateway_principal()
    with connection() as conn, conn.cursor() as cursor:
        revisions = request.app.state.node_config_store.list(cursor, gateway.deployment_id, node_id, limit, before)
        return dict(revisions=revisions, recovery_enrollment=recovery_enrollment(cursor, gateway, node_id))


@router.get('/{node_id}/revisions/{revision}')
def read_node_configuration(node_id: NodeId, revision: Revision, request: Request, response: Response):
    gateway = gateway_principal()
    administrator(request, gateway)
    response.headers['Cache-Control'] = 'no-store'
    with connection() as conn, conn.cursor() as cursor:
        return request.app.state.node_config_store.read(cursor, gateway.deployment_id, node_id, revision)


@router.post('/{node_id}/revisions/{revision}/restore')
def restore_node_configuration(node_id: NodeId, revision: Revision, request: Request, response: Response):
    gateway = gateway_principal()
    administrator(request, gateway)
    response.headers['Cache-Control'] = 'no-store'
    with connection() as conn, conn.cursor() as cursor:
        return request.app.state.node_config_store.read(
            cursor, gateway.deployment_id, node_id, revision, restore=True)
