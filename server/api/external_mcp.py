"""Administración privada de las autorizaciones MCP del despliegue."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException
import json
import logging
import os
import secrets
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
import psycopg2
from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .external_mqtt import PUBLIC
from .external_mqtt_routes import ResultInput, gateway, service_installed
from . import mcp_commands, mcp_directory
from .mcp_identity import Endpoint
from .smtp_settings import authorized
from .user_policy import integration_status

LOG = logging.getLogger('modulinkr.api')
router = APIRouter(prefix='/external-mcp')
Point = Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')]


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool


class ClientInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    name: str = Field(min_length=1, max_length=64)
    oauth_client_id: str = Field(pattern=r'^[a-zA-Z0-9._-]{1,128}$')
    subject: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')
    read_points: list[Point] = Field(max_length=256)
    write_points: list[Point] = Field(default_factory=list, max_length=256)
    allow_history: bool = False


def lock_account(cursor, deployment, issuer, subject):
    # La comprobación de la cuenta y el alta comparten el bloqueo con la baja.
    # No se retiene la cola de órdenes mientras se consulta Keycloak.
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext('modulinkr_mcp.accounts'), hashtext(%s))",
                   (json.dumps([deployment, issuer, subject]),))


def revoke_account_access(database, deployment, issuer, subject):
    """Retira las concesiones personales después de desactivar la cuenta en Keycloak."""
    try:
        with database.connection(deployment) as connection:
            connection.set_session(readonly=False)
            with connection.cursor() as cursor:
                cursor.execute("SELECT to_regclass('modulinkr_mcp.service')")
                if cursor.fetchone()[0] is None:
                    return
                lock_account(cursor, deployment, issuer, subject)
                mcp_commands.lock_queue(cursor)
                cursor.execute('SELECT resource FROM modulinkr_mcp.service '
                               'WHERE deployment=%s AND issuer=%s FOR UPDATE', (deployment, issuer))
                binding = cursor.fetchone()
                if not binding:
                    return
                cursor.execute('SELECT client_id,oauth_client_id FROM modulinkr_mcp.clients '
                               'WHERE deployment=%s AND subject=%s', (deployment, subject))
                grants = cursor.fetchall()
                if not grants:
                    return
                apps = mcp_directory.registered(Endpoint(deployment, issuer, binding[0]))
                if any(client not in apps for _, client in grants):
                    raise ApiError(503, 'external_mcp_directory_unavailable')
                personal = [key for key, client in grants if apps[client].subject is None]
                if personal:
                    cursor.execute('DELETE FROM modulinkr_mcp.clients WHERE deployment=%s AND subject=%s '
                                   'AND client_id=ANY(%s)', (deployment, subject, personal))
    except (psycopg2.Error, ValueError):
        raise ApiError(503, 'external_mcp_unavailable') from None


@contextmanager
def session(request, *, write=False, delivery=False, grant=None):
    actions = ['view']
    if grant is not None:
        actions.extend(('credentials', 'configure'))
        if grant.write_points:
            actions.append('writes')
    elif write:
        actions.append('toggle' if request.method == 'PUT' else 'credentials')
    deployment, actor = ((gateway(), None) if delivery else
                         authorized(request, *(f'integrations.mcp.{action}' for action in actions)))
    try:
        if grant is not None:
            endpoint = service_endpoint(request, deployment)
        with request.app.state.database.connection(deployment) as connection:
            if write:
                connection.set_session(readonly=False)
            with connection.cursor() as cursor:
                cursor.execute("SELECT to_regclass('modulinkr_mcp.service')")
                provisioned = cursor.fetchone()[0] is not None
                if grant is not None and provisioned:
                    lock_account(cursor, deployment, endpoint.issuer, grant.subject)
                    mcp_directory.check_identity(request.app.state.user_management.provider, endpoint, grant)
                if write and provisioned:
                    mcp_commands.lock_queue(cursor)
                if write and not delivery:
                    if not provisioned:
                        raise ApiError(503, 'external_mcp_unconfigured')
                    # Serializa el límite de altas y la revocación del mismo despliegue.
                    cursor.execute('SELECT issuer,resource FROM modulinkr_mcp.service WHERE deployment=%s FOR UPDATE',
                                   (deployment,))
                    binding = cursor.fetchone()
                    if not binding or (grant is not None and binding != (endpoint.issuer, endpoint.resource)):
                        raise ApiError(503, 'external_mcp_unconfigured')
                yield cursor, deployment, actor, provisioned
    except psycopg2.errors.UniqueViolation:
        raise ApiError(409, 'external_mcp_duplicate') from None
    except psycopg2.Error:
        raise ApiError(503, 'external_mcp_unavailable') from None


def service_health(connection, deployment):
    """Comprueba el proceso local sin consultar las concesiones del despliegue."""
    try:
        with connection() as conn, conn.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout='1s'")
            cursor.execute("SELECT to_regclass('modulinkr_mcp.service')")
            if cursor.fetchone()[0] is None:
                return 'disabled'
            cursor.execute('SELECT enabled,issuer,resource FROM modulinkr_mcp.service WHERE deployment=%s',
                           (deployment,))
            row = cursor.fetchone()
        if not row or not row[0]:
            return 'disabled'
        return process_health(Endpoint(deployment, row[1], row[2]))
    except (psycopg2.Error, ApiError, ValueError, TypeError):
        return 'unknown'


def process_health(endpoint):
    try:
        port = int(os.environ.get('MODULINKR_MCP_PORT', '8082'))
        if not 0 < port <= 65535:
            return 'unknown'
    except ValueError:
        return 'unknown'
    try:
        with closing(HTTPConnection('127.0.0.1', port, timeout=1)) as client:
            client.request('GET', '/.well-known/oauth-protected-resource/mcp',
                           headers={'Host': urlsplit(endpoint.resource).netloc})
            response = client.getresponse()
            body = response.read(8193)
            if response.status != 200 or len(body) > 8192:
                return 'down'
            metadata = json.loads(body)
            ready = (isinstance(metadata, dict) and metadata.get('resource') == endpoint.resource
                     and metadata.get('authorization_servers') == [endpoint.issuer])
            return 'up' if ready else 'down'
    except (OSError, ValueError, HTTPException, RecursionError):
        return 'down'


def service_endpoint(request, deployment):
    try:
        with request.app.state.database.connection(deployment) as connection, connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('modulinkr_mcp.service')")
            if cursor.fetchone()[0] is not None:
                cursor.execute('SELECT issuer,resource FROM modulinkr_mcp.service WHERE deployment=%s', (deployment,))
                row = cursor.fetchone()
                if row:
                    return Endpoint(deployment, row[0], row[1])
    except (psycopg2.Error, ValueError):
        raise ApiError(503, 'external_mcp_unavailable') from None
    raise ApiError(503, 'external_mcp_unconfigured')


@router.get('/directory')
def external_mcp_directory(request: Request):
    deployment, _ = authorized(request, 'integrations.mcp.credentials', 'integrations.mcp.configure')
    endpoint = service_endpoint(request, deployment)
    return mcp_directory.directory(request.app.state.user_management.provider, endpoint)


def snapshot(cursor, deployment):
    cursor.execute('SELECT enabled,resource,issuer FROM modulinkr_mcp.service WHERE deployment=%s', (deployment,))
    row = cursor.fetchone()
    if not row:
        raise ApiError(503, 'external_mcp_unconfigured')
    cursor.execute("""SELECT client_id,name,oauth_client_id,subject,read_points,write_points,allow_history,created_at
                      FROM modulinkr_mcp.clients WHERE deployment=%s ORDER BY created_at,client_id""", (deployment,))
    fields = ('client_id', 'name', 'oauth_client_id', 'subject', 'read_points', 'write_points', 'allow_history', 'created_at')
    clients = [dict(zip(fields, client)) for client in cursor.fetchall()]
    points = [{field: p[field] for field in PUBLIC} for p in mcp_commands.points(cursor).values()]
    available = process_health(Endpoint(deployment, row[2], row[1])) == 'up'
    return dict(configured=True, enabled=row[0], resource=row[1], issuer=row[2], clients=clients, points=points,
                installed=available or service_installed('mcp'), available=available)


@router.get('/status')
def external_mcp_status(request: Request):
    with session(request) as (cursor, deployment, _, provisioned):
        if not provisioned:
            return dict(configured=False, enabled=False, resource=None, issuer=None, clients=[], points=[],
                        installed=service_installed('mcp'), available=False)
        return integration_status(request, 'mcp', snapshot(cursor, deployment))


@router.put('/settings')
def configure_external_mcp(request: Request, body: SettingsInput):
    with session(request, write=True) as (cursor, deployment, actor, _):
        if body.enabled and not request.state.integration_admin:
            cursor.execute("""SELECT 1 FROM modulinkr_mcp.clients WHERE deployment=%s
                              AND cardinality(write_points)>0 LIMIT 1""", (deployment,))
            if cursor.fetchone():
                raise ApiError(403, 'user_operation_forbidden')
        cursor.execute('UPDATE modulinkr_mcp.service SET enabled=%s WHERE deployment=%s', (body.enabled, deployment))
        if not body.enabled:
            cursor.execute("""UPDATE modulinkr_mcp.commands SET state='rejected',updated_at=floor(extract(epoch FROM now()))
                WHERE state='pending' AND client_id IN
                (SELECT client_id FROM modulinkr_mcp.clients WHERE deployment=%s)""", (deployment,))
        result = integration_status(request, 'mcp', snapshot(cursor, deployment))
    LOG.info('event=external_mcp.configured deployment=%s actor=%s enabled=%s', deployment, actor, body.enabled)
    return result


@router.post('/clients')
def create_external_mcp_client(request: Request, body: ClientInput):
    name = body.name.strip()
    keys = body.read_points + body.write_points
    if not keys or (body.allow_history and not body.read_points):
        raise ApiError(422, 'external_mcp_invalid_client')
    if not name or not name.isprintable() or len(set(keys)) != len(keys):
        raise ApiError(400, 'external_mcp_invalid_client')
    with session(request, write=True, grant=body) as (cursor, deployment, actor, _):
        catalog = mcp_commands.points(cursor)
        if any(catalog.get(key, {}).get('direction') != direction
               for direction, group in (('read', body.read_points), ('write', body.write_points)) for key in group):
            raise ApiError(409, 'external_mcp_point_unavailable')
        cursor.execute('SELECT count(*) FROM modulinkr_mcp.clients WHERE deployment=%s', (deployment,))
        if cursor.fetchone()[0] >= 64:
            raise ApiError(409, 'external_mcp_limit')
        client = 'mcp_' + secrets.token_hex(12)
        cursor.execute("""INSERT INTO modulinkr_mcp.clients
                          (client_id,deployment,name,oauth_client_id,subject,read_points,write_points,allow_history,created_at)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,extract(epoch FROM now())::bigint)""",
                       (client, deployment, name, body.oauth_client_id, body.subject, body.read_points,
                        body.write_points, body.allow_history))
        result = integration_status(request, 'mcp', snapshot(cursor, deployment))
    LOG.info('event=external_mcp.created deployment=%s actor=%s client=%s', deployment, actor, client)
    return dict(client_id=client, status=result)


@router.delete('/clients/{client_id}')
def revoke_external_mcp_client(request: Request, client_id: str):
    with session(request, write=True) as (cursor, deployment, actor, _):
        cursor.execute('DELETE FROM modulinkr_mcp.clients WHERE deployment=%s AND client_id=%s', (deployment, client_id))
        if not cursor.rowcount:
            raise ApiError(404, 'external_mcp_not_found')
        result = integration_status(request, 'mcp', snapshot(cursor, deployment))
    LOG.info('event=external_mcp.revoked deployment=%s actor=%s client=%s', deployment, actor, client_id)
    return result


@router.post('/commands/claim')
def claim_external_mcp_command(request: Request):
    with session(request, write=True, delivery=True) as (cursor, deployment, _, provisioned):
        if not provisioned:
            return dict(enabled=False, command=None)
        return mcp_commands.claim(cursor, deployment)


@router.post('/commands/{command_id}/result')
def record_external_mcp_result(request: Request, command_id: Point, body: ResultInput):
    with session(request, write=True, delivery=True) as (cursor, deployment, _, provisioned):
        if not provisioned:
            raise ApiError(404, 'external_mcp_command_unknown')
        return mcp_commands.record(cursor, deployment, command_id, body.state,
                                   verification_conflict=body.verification_conflict)
