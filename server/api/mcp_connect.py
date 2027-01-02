"""Inicio de OAuth para asistentes. Solo el visor puede conceder acceso a puntos."""
import asyncio
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import logging
import os
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

import psycopg2
from starlette.responses import JSONResponse, RedirectResponse

from .errors import ApiError
from .mcp_identity import SCOPE, WRITE_SCOPE
from .mcp_registration import DIRECT_ID, check_callback

HEADERS = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}
TOKEN = re.compile(r'[0-9a-f]{64}')
CLIENT = re.compile(DIRECT_ID)
LIFETIME = 600


def callback(value):
    check_callback(value)
    if len(value) > 2048:
        raise ValueError()
    return value


def label(value):
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= 64:
        raise ValueError()
    return value.strip()


def authorization(endpoint, params):
    # No se delega al cliente la elección de emisor, recurso o método de autenticación.
    if (params.get('response_type') != 'code' or params.get('code_challenge_method') != 'S256'
            or not re.fullmatch('[a-zA-Z0-9_-]{43}', params.get('code_challenge', ''))
            or not re.fullmatch('[a-zA-Z0-9._-]{1,128}', params.get('client_id', ''))
            or params.get('resource') != endpoint.resource
            or params.get('response_mode', 'query') != 'query'):
        raise ValueError()
    callback(params.get('redirect_uri'))
    scopes = params.get('scope', SCOPE).split()
    if not scopes or set(scopes) - {SCOPE, WRITE_SCOPE, 'openid'}:
        raise ValueError()
    result = {k: params[k] for k in ('client_id', 'redirect_uri', 'response_type', 'code_challenge',
                                     'code_challenge_method', 'resource', 'state', 'nonce') if k in params}
    result['scope'] = ' '.join(dict.fromkeys([SCOPE, *scopes]))
    return result


def authorize_url(endpoint, params):
    return endpoint.issuer + '/protocol/openid-connect/auth?' + urlencode(params)


def request_parameters(endpoint, request):
    """Se admite un único destino aunque el cliente añada de nuevo el mismo recurso."""
    if len(request.scope['query_string']) > 8192:
        raise ValueError()
    params = {}
    for key, value in request.query_params.multi_items():
        if key in params and (key != 'resource' or value != params[key]):
            raise ValueError()
        params[key] = value
    return authorization(endpoint, params)


def pending(cursor, endpoint, request_id, *, consume=False, writes=False):
    """Recupera una solicitud del proceso MCP local, nunca de una URL del navegador."""
    if not TOKEN.fullmatch(request_id):
        raise ApiError(400, 'external_mcp_invalid_client')
    cursor.execute('SELECT enabled FROM modulinkr_mcp.service WHERE deployment=%s AND issuer=%s AND resource=%s',
                   (endpoint.deployment, endpoint.issuer, endpoint.resource))
    if cursor.fetchone() != (True,):
        raise ApiError(409, 'external_mcp_unconfigured')
    try:
        port = int(os.environ.get('MODULINKR_MCP_PORT', '8082'))
        with closing(HTTPConnection('127.0.0.1', port, timeout=2)) as client:
            client.request('POST', '/internal/mcp-request', body=json.dumps(dict(request_id=request_id, consume=consume)),
                           headers={'Host': urlsplit(endpoint.resource).netloc, 'Content-Type': 'application/json'})
            response = client.getresponse()
            if response.status == 404:
                raise ApiError(410, 'external_mcp_request_expired')
            if response.status != 200:
                raise ValueError()
            value = json.loads(response.read(16385))
        params = authorization(endpoint, value['params'])
        if not CLIENT.fullmatch(params['client_id']):
            raise ValueError()
        scopes = params['scope'].split()
        can_write = WRITE_SCOPE in scopes
        if writes and not can_write:
            raise ApiError(403, 'user_operation_forbidden')
        if not writes and can_write:
            scopes.remove(WRITE_SCOPE)
            params['scope'] = ' '.join(scopes)
        return dict(name=label(value['name']), oauth_client_id=params['client_id'],
                    redirect_uri=params['redirect_uri'], allow_writes=can_write,
                    authorization_url=authorize_url(endpoint, params))
    except (OSError, HTTPException, TypeError, ValueError, KeyError, RecursionError):
        raise ApiError(503, 'external_mcp_unavailable') from None


def viewer_origin(settings, deployment):
    if not isinstance(getattr(settings, 'gateway_clients', None), dict):
        return None
    origins = {binding['origin'] for binding in settings.gateway_clients.values()
               if binding['deployment_id'] == deployment}
    if len(origins) != 1:
        return None
    origin, = origins
    return checked_origin(origin)


def checked_origin(origin):
    if not isinstance(origin, str) or not re.fullmatch(
            r'https://(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]+)?', origin):
        return None
    return origin


def update_viewer(database, settings, *, confirm=None):
    """Publica solo el origen verificado. MCP no necesita las credenciales de administración."""
    if not isinstance(getattr(settings, 'gateway_clients', None), dict):
        return
    for deployment in {v['deployment_id'] for v in settings.gateway_clients.values()}:
        try:
            with database.connection(deployment) as connection:
                connection.set_session(readonly=False)
                with connection.cursor() as cursor:
                    cursor.execute("SELECT to_regclass('modulinkr_mcp.service')")
                    if cursor.fetchone()[0]:
                        origin = viewer_origin(settings, deployment)
                        if confirm == deployment and not origin:
                            raise ApiError(409, 'viewer_address_mismatch')
                        cursor.execute("""UPDATE modulinkr_mcp.service SET viewer_origin=%s
                                          WHERE deployment=%s AND issuer=%s""",
                                       (origin, deployment, settings.issuer))
                        if confirm == deployment and not cursor.rowcount:
                            cursor.execute('SELECT 1 FROM modulinkr_mcp.service WHERE deployment=%s', (deployment,))
                            if cursor.fetchone():
                                raise ApiError(409, 'viewer_address_mismatch')
        except (ApiError, psycopg2.Error) as error:
            # El visor arranca aunque MCP esté temporalmente fuera de servicio.
            if confirm == deployment:
                if isinstance(error, ApiError) and error.detail == 'viewer_address_mismatch':
                    raise
                raise ApiError(503, 'viewer_address_unavailable') from None
            logging.getLogger('modulinkr.api').warning('event=mcp.viewer_binding_unavailable')


def attach(app, database, endpoint):
    """Los registros se conservan solo hasta que el usuario autoriza o caduca la solicitud."""
    applications, requests = {}, {}
    host = urlsplit(endpoint.resource).netloc
    issuer = urlsplit(endpoint.issuer)
    discovery = '/.well-known/oauth-authorization-server' + issuer.path

    def viewer():
        with database.connection(endpoint.deployment) as connection, connection.cursor() as cursor:
            cursor.execute("""SELECT viewer_origin FROM modulinkr_mcp.service
                              WHERE deployment=%s AND issuer=%s AND resource=%s AND enabled""",
                           (endpoint.deployment, endpoint.issuer, endpoint.resource))
            row = cursor.fetchone()
        return checked_origin(row[0]) if row else None

    def expire(items):
        now = time.monotonic()
        for key in [key for key, (end, _) in items.items() if end <= now]:
            del items[key]

    def error(code, status=400):
        return JSONResponse({'error': code}, status_code=status, headers=HEADERS)

    async def body(request):
        if request.headers.get('content-type', '').partition(';')[0].strip().lower() != 'application/json':
            raise ValueError()
        content = bytearray()
        async for part in request.stream():
            if len(content) + len(part) > 8192:
                raise ValueError()
            content.extend(part)
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError()
        return data

    async def dispatch(request):
        path = request.url.path
        if request.headers.getlist('host') != [host]:
            return error('invalid_request')
        if path == discovery:
            return JSONResponse(dict(issuer=endpoint.issuer, authorization_endpoint=endpoint.resource + '/authorize',
                                     registration_endpoint=endpoint.resource + '/register',
                                     token_endpoint=endpoint.issuer + '/protocol/openid-connect/token',
                                     jwks_uri=endpoint.issuer + '/protocol/openid-connect/certs',
                                     response_types_supported=['code'], code_challenge_methods_supported=['S256'],
                                     token_endpoint_auth_methods_supported=['none', 'client_secret_basic', 'client_secret_post'],
                                     grant_types_supported=['authorization_code', 'refresh_token', 'client_credentials'],
                                     scopes_supported=[SCOPE, WRITE_SCOPE],
                                     authorization_response_iss_parameter_supported=True), headers=HEADERS)
        try:
            if path == '/internal/mcp-request':
                # Ruta local sin ubicación de proxy. El identificador se entrega en el fragmento del visor.
                if not request.client or request.client.host != '127.0.0.1':
                    return error('invalid_request', 404)
                data = await body(request)
                expire(requests)
                ticket = data.get('request_id')
                if not isinstance(ticket, str) or ticket not in requests:
                    return error('invalid_request', 404)
                # Una solicitud iniciada en la dirección anterior no autoriza el nuevo visor.
                if requests[ticket][1]['origin'] != await asyncio.to_thread(viewer):
                    del requests[ticket]
                    return error('invalid_request', 404)
                value = requests.pop(ticket) if data.get('consume') is True else requests[ticket]
                if data.get('consume') is True:
                    applications.pop(value[1]['params']['client_id'], None)
                return JSONResponse(value[1], headers=HEADERS)
            origin = await asyncio.to_thread(viewer)
            if not origin:
                return error('temporarily_unavailable', 503)
            if path == '/mcp/register':
                data = await body(request)
                uris = data.get('redirect_uris')
                grants = data.get('grant_types', ['authorization_code', 'refresh_token'])
                if (not isinstance(uris, list) or not 1 <= len(uris) <= 8 or
                        not isinstance(grants, list) or 'authorization_code' not in grants or
                        set(grants) - {'authorization_code', 'refresh_token'} or
                        data.get('token_endpoint_auth_method', 'none') != 'none' or
                        data.get('response_types', ['code']) != ['code']):
                    return error('invalid_client_metadata')
                redirects = [callback(uri) for uri in uris]
                name = label(data.get('client_name') or urlsplit(redirects[0]).hostname)
                expire(applications)
                if len(applications) >= 256:
                    return error('temporarily_unavailable', 429)
                client = 'ml_assistant_' + secrets.token_hex(16)
                applications[client] = time.monotonic() + LIFETIME, (name, redirects)
                return JSONResponse(dict(client_id=client, client_name=name, redirect_uris=redirects,
                                         response_types=['code'], grant_types=grants,
                                         token_endpoint_auth_method='none'), status_code=201, headers=HEADERS)
            params = request_parameters(endpoint, request)
            expire(applications)
            client = params['client_id']
            if client not in applications:
                # Keycloak comprueba el identificador, la cuenta, PKCE y el retorno de los clientes anteriores.
                return RedirectResponse(authorize_url(endpoint, params), 303, headers=HEADERS)
            _, (name, redirects) = applications[client]
            if params['redirect_uri'] not in redirects:
                return error('invalid_request')
            expire(requests)
            if len(requests) >= 256:
                return error('temporarily_unavailable', 429)
            for key, (_, value) in tuple(requests.items()):
                if value['params']['client_id'] == client:
                    del requests[key]
            ticket = secrets.token_hex(32)
            requests[ticket] = time.monotonic() + LIFETIME, dict(name=name, params=params, origin=origin)
            return RedirectResponse(origin + '/#mcp-request=' + ticket, 303, headers=HEADERS)
        except (ValueError, KeyError, TypeError, RecursionError):
            return error('invalid_client_metadata' if path == '/mcp/register' else 'invalid_request')
        except (ApiError, psycopg2.Error):
            return error('temporarily_unavailable', 503)

    for path in (discovery, '/mcp/authorize', '/mcp/register', '/internal/mcp-request'):
        app.add_route(path, dispatch, methods=['GET' if path in (discovery, '/mcp/authorize') else 'POST'])
