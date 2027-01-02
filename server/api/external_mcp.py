"""Administración privada de las autorizaciones MCP del despliegue."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException
import json
import logging
import os
import re
import secrets
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Body, Request, Response
import psycopg2
from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .external_mqtt import PUBLIC
from .external_mqtt_routes import ResultInput, gateway, service_installed
from . import mcp_commands, mcp_directory, mcp_registration
from .mcp_identity import Endpoint
from .smtp_settings import authorized
from .user_policy import integration_status

LOG = logging.getLogger('modulinkr.api')
router = APIRouter(prefix='/external-mcp')
Point = Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')]


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool


class GrantInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    read_points: list[Point] = Field(max_length=256)
    write_points: list[Point] = Field(default_factory=list, max_length=256)
    allow_history: bool = False


Name = Annotated[str, Field(min_length=1, max_length=64)]
Subject = Annotated[str, Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')]
RequestId = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]


class ClientInput(GrantInput):
    name: Name
    oauth_client_id: str = Field(pattern=r'^[a-zA-Z0-9._-]{1,128}$')
    subject: Subject


class PreviewInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: RequestId


class DirectInput(GrantInput):
    mode: Literal['direct']
    request_id: RequestId


class ManualInput(GrantInput):
    mode: Literal['manual']
    name: Name
    redirect_uri: str
    subject: Subject | None = None


class AgentInput(GrantInput):
    mode: Literal['agent']
    name: Name


ConnectInput = Annotated[DirectInput | ManualInput | AgentInput, Body(discriminator='mode')]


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
def database_cursor(request, deployment, write):
    try:
        with request.app.state.database.connection(deployment) as connection:
            if write:
                connection.set_session(readonly=False)
            with connection.cursor() as cursor:
                yield cursor
    except psycopg2.errors.UniqueViolation:
        raise ApiError(409, 'external_mcp_duplicate') from None
    except psycopg2.Error:
        raise ApiError(503, 'external_mcp_unavailable') from None


def authorize_grant(request, writes=False):
    permissions = ['integrations.mcp.view', 'integrations.mcp.credentials', 'integrations.mcp.configure']
    if writes:
        permissions.append('integrations.mcp.writes')
    return authorized(request, *permissions)


def lock_service(cursor, deployment, endpoint):
    # Serializa el límite de altas y la revocación del mismo despliegue.
    cursor.execute('SELECT issuer,resource FROM modulinkr_mcp.service WHERE deployment=%s FOR UPDATE',
                   (deployment,))
    binding = cursor.fetchone()
    if not binding or (endpoint is not None and binding != (endpoint.issuer, endpoint.resource)):
        raise ApiError(503, 'external_mcp_unconfigured')


@contextmanager
def session(request, *, write=False, delivery=False, grant=None):
    endpoint = None
    if grant is not None:
        deployment, actor = authorize_grant(request, grant.write_points)
        endpoint = service_endpoint(request, deployment)
    elif delivery:
        deployment, actor = gateway(), None
    else:
        actions = ['view']
        if write:
            actions.append('toggle' if request.method == 'PUT' else 'credentials')
        deployment, actor = authorized(request, *(f'integrations.mcp.{action}' for action in actions))
    with database_cursor(request, deployment, write) as cursor:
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
            lock_service(cursor, deployment, endpoint)
        yield cursor, deployment, actor, provisioned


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
    deployment, actor = authorized(request, 'integrations.mcp.credentials', 'integrations.mcp.configure')
    endpoint = service_endpoint(request, deployment)
    return dict(mcp_directory.directory(request.app.state.user_management.provider, endpoint), current_subject=actor)


def snapshot(cursor, deployment):
    cursor.execute('SELECT enabled,resource,issuer,viewer_origin FROM modulinkr_mcp.service WHERE deployment=%s', (deployment,))
    row = cursor.fetchone()
    if not row:
        raise ApiError(503, 'external_mcp_unconfigured')
    cursor.execute("""SELECT client_id,name,oauth_client_id,subject,read_points,write_points,allow_history,
                             created_at,last_used_at
                      FROM modulinkr_mcp.clients LEFT JOIN modulinkr_mcp.activity USING (client_id)
                      WHERE deployment=%s ORDER BY created_at,client_id""", (deployment,))
    fields = ('client_id', 'name', 'oauth_client_id', 'subject', 'read_points', 'write_points', 'allow_history',
              'created_at', 'last_used_at')
    clients = [dict(zip(fields, client)) for client in cursor.fetchall()]
    points = [{field: p[field] for field in PUBLIC} for p in mcp_commands.points(cursor).values()]
    available = process_health(Endpoint(deployment, row[2], row[1])) == 'up'
    return dict(configured=True, enabled=row[0], resource=row[1], issuer=row[2], viewer_origin=row[3],
                clients=clients, points=points,
                installed=available or service_installed('mcp'), available=available)


@router.get('/status')
def external_mcp_status(request: Request):
    with session(request) as (cursor, deployment, _, provisioned):
        if not provisioned:
            return dict(configured=False, enabled=False, resource=None, issuer=None, viewer_origin=None,
                        clients=[], points=[],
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
        from .mcp_connect import viewer_origin
        settings = request.app.state.user_management.provider.settings
        cursor.execute('UPDATE modulinkr_mcp.service SET enabled=%s,viewer_origin=%s WHERE deployment=%s',
                       (body.enabled, viewer_origin(settings, deployment), deployment))
        if not body.enabled:
            cursor.execute("""UPDATE modulinkr_mcp.commands SET state='rejected',updated_at=floor(extract(epoch FROM now()))
                WHERE state='pending' AND client_id IN
                (SELECT client_id FROM modulinkr_mcp.clients WHERE deployment=%s)""", (deployment,))
        result = integration_status(request, 'mcp', snapshot(cursor, deployment))
    LOG.info('event=external_mcp.configured deployment=%s actor=%s enabled=%s', deployment, actor, body.enabled)
    return result


def validate_grant(name, body):
    name = name.strip()
    keys = body.read_points + body.write_points
    if not keys or (body.allow_history and not body.read_points):
        raise ApiError(422, 'external_mcp_invalid_client')
    if not name or not name.isprintable() or len(set(keys)) != len(keys):
        raise ApiError(400, 'external_mcp_invalid_client')
    return name


def check_capacity(cursor, deployment, body):
    catalog = mcp_commands.points(cursor)
    if any(catalog.get(key, {}).get('direction') != direction
           for direction, group in (('read', body.read_points), ('write', body.write_points)) for key in group):
        raise ApiError(409, 'external_mcp_point_unavailable')
    cursor.execute('SELECT count(*) FROM modulinkr_mcp.clients WHERE deployment=%s', (deployment,))
    if cursor.fetchone()[0] >= 64:
        raise ApiError(409, 'external_mcp_limit')


def insert_grant(cursor, deployment, name, oauth_client_id, subject, body):
    client = 'mcp_' + secrets.token_hex(12)
    cursor.execute("""INSERT INTO modulinkr_mcp.clients
                      (client_id,deployment,name,oauth_client_id,subject,read_points,write_points,allow_history,created_at)
                      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,extract(epoch FROM now())::bigint)""",
                   (client, deployment, name, oauth_client_id, subject, body.read_points,
                    body.write_points, body.allow_history))
    return client


@router.post('/clients')
def create_external_mcp_client(request: Request, body: ClientInput):
    name = validate_grant(body.name, body)
    with session(request, write=True, grant=body) as (cursor, deployment, actor, _):
        check_capacity(cursor, deployment, body)
        client = insert_grant(cursor, deployment, name, body.oauth_client_id, body.subject, body)
        result = integration_status(request, 'mcp', snapshot(cursor, deployment))
    LOG.info('event=external_mcp.created deployment=%s actor=%s client=%s', deployment, actor, client)
    return dict(client_id=client, status=result)


def check_callback(value):
    try:
        mcp_registration.check_callback(value)
    except ValueError:
        raise ApiError(422, 'external_mcp_callback_invalid') from None


def pending_application(cursor, endpoint, request_id, *, writes=None):
    from .mcp_connect import pending

    options = dict(consume=False) if writes is None else dict(consume=True, writes=writes)
    app = pending(cursor, endpoint, request_id, **options)
    check_callback(app.get('redirect_uri'))
    try:
        client, name = app['oauth_client_id'], app['name']
        url = app['authorization_url']
        base, _, query = url.partition('?')
        params = parse_qs(query, keep_blank_values=True, max_num_fields=64)
        if (not re.fullmatch(mcp_registration.DIRECT_ID, client)
                or not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.strip()) <= 64
                or type(app['allow_writes']) is not bool
                or base != endpoint.issuer + '/protocol/openid-connect/auth'
                or not url.isprintable() or '#' in url or '\\' in url
                or params.get('client_id') != [client] or params.get('redirect_uri') != [app['redirect_uri']]
                or {'client_secret', 'password', 'access_token', 'refresh_token', 'code_verifier'} & params.keys()):
            raise ValueError()
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ApiError(503, 'external_mcp_registration_failed') from None
    return app


@router.post('/preview')
def preview_external_mcp(request: Request, response: Response, body: PreviewInput):
    deployment, _ = authorize_grant(request)
    endpoint = service_endpoint(request, deployment)
    with database_cursor(request, deployment, False) as cursor:
        app = pending_application(cursor, endpoint, body.request_id)
    response.headers['Cache-Control'] = 'no-store'
    return {key: app[key] for key in ('name', 'redirect_uri', 'allow_writes')}


def register_application(endpoint, provider, mode, name, callback, client, writes):
    try:
        result = mcp_registration.register(endpoint, mode=mode, name=name, redirect_uri=callback,
                                           allow_writes=writes, oauth_client_id=client)
    except (OSError, ValueError, TypeError, RecursionError):
        raise ApiError(503, 'external_mcp_registration_failed') from None
    # El alta solo se da por válida cuando el índice protegido refleja el mismo vínculo.
    app = mcp_directory.registered(endpoint).get(result['oauth_client_id'])
    if (not isinstance(app, mcp_directory.Registration) or (writes and not app.allow_writes)
            or app.redirect_uri != callback or app.subject != result.get('subject') or app.name != name):
        raise ApiError(503, 'external_mcp_registration_failed')
    if mode == 'agent':
        mcp_directory.check_agent(provider, app)
    return result


@router.post('/connect')
def connect_external_mcp(request: Request, response: Response, body: ConnectInput):
    deployment, actor = authorize_grant(request, body.write_points)
    endpoint = service_endpoint(request, deployment)
    provider = request.app.state.user_management.provider
    if provider.settings.issuer != endpoint.issuer:
        raise ApiError(409, 'external_mcp_identity_invalid')
    subject = (body.subject or actor) if body.mode == 'manual' else actor
    writes = bool(body.write_points)
    previous = client = callback = None
    extra = {}
    with database_cursor(request, deployment, True) as cursor:
        if body.mode != 'agent':
            lock_account(cursor, deployment, endpoint.issuer, subject)
            mcp_directory.check_person(provider, endpoint, subject, mcp_directory.registered(endpoint).values())
        else:
            mcp_directory.registered(endpoint)
        # El alta no toca órdenes. No se retiene su cola mientras trabaja el registro local.
        lock_service(cursor, deployment, endpoint)
        if body.mode == 'direct':
            app = pending_application(cursor, endpoint, body.request_id)
            client, name, callback = app['oauth_client_id'], app['name'], app['redirect_uri']
            if writes and not app['allow_writes']:
                raise ApiError(403, 'user_operation_forbidden')
            cursor.execute("""SELECT client_id,cardinality(write_points)>0 FROM modulinkr_mcp.clients
                              WHERE deployment=%s AND oauth_client_id=%s AND subject=%s""",
                           (deployment, client, subject))
            previous = cursor.fetchone()
            # Una nueva solicitud nunca amplía el permiso existente de la misma cuenta.
            writes = writes and (not previous or previous[1])
            consumed = pending_application(cursor, endpoint, body.request_id, writes=writes)
            if any(consumed[key] != app[key] for key in ('oauth_client_id', 'name', 'redirect_uri')):
                raise ApiError(409, 'external_mcp_request_expired')
            extra['authorization_url'] = consumed['authorization_url']
            registered = mcp_directory.registered(endpoint).get(client)
            if (previous and not registered) or (registered and writes and not registered.allow_writes):
                raise ApiError(409, 'external_mcp_identity_invalid')
        else:
            name = body.name
            if body.mode == 'manual':
                callback = body.redirect_uri
                check_callback(callback)
        name = validate_grant(name, body)
        if not previous:
            check_capacity(cursor, deployment, body)
        result = register_application(endpoint, provider, body.mode, name, callback, client, writes)
        client = result['oauth_client_id']
        if body.mode == 'agent':
            subject = result['subject']
            extra['client_secret'] = result['client_secret']
        grant = previous[0] if previous else insert_grant(cursor, deployment, name, client, subject, body)
        status = integration_status(request, 'mcp', snapshot(cursor, deployment))
    response.headers['Cache-Control'] = 'no-store'
    LOG.info('event=external_mcp.connected deployment=%s actor=%s client=%s', deployment, actor, grant)
    return dict(client_id=grant, status=status, oauth_client_id=client, **extra)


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
