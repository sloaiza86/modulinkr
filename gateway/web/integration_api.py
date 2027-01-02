"""Administración de clientes de integración mediante la sesión del Gateway."""
import json
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request

import cloud_runtime
import setup_state
from cloud_client import CloudError
from identity_api import COOKIE, ensure_origin, response
from keycloak_auth import AuthenticationError
from user_management_api import session_error
from user_permissions import integration_permissions, permits

Service = Literal['mqtt', 'database', 'mcp']
CLIENT = re.compile(r'[a-z][a-z0-9_]{0,62}')
POINT = re.compile(r'[0-9a-f]{32}')
STATUS = ('enabled', 'available', 'host', 'port')
DATABASE = ('host_key', 'username', 'database', 'schema', 'views')
POINT_FIELDS = ('key', 'direction', 'origin', 'device_uid', 'node_name', 'device', 'device_name', 'entry_id', 'name', 'unit')


def select(value, keys):
    return {key: value[key] for key in keys}


def mqtt_status(data, status):
    for point, source in zip(data['points'], status['points']):
        value = source.get('example_value')
        if point['direction'] == 'write' and (type(value) in (bool, float, int) or
                isinstance(value, list) and 1 <= len(value) <= 125 and all(type(bit) is bool for bit in value)):
            point['example_value'] = value
    for client, source in zip(data['clients'], status['clients']):
        if 'topics' not in source:
            continue
        client['topics'] = {}
        client['filters'] = {}
        for direction, fields, stream in (('read', ('data', 'node_filter', 'variable_filter'), 'data'),
                                          ('write', ('set', 'result'), 'result')):
            keys = client[direction + '_points']
            if keys:
                client['filters'][stream] = source['filters'][stream]
            for key in keys:
                routes = source['topics'][key]
                client['topics'][key] = {field: routes[field] for field in fields if field in routes}


def public(value, service, created):
    try:
        status = value['status'] if created else value
        extra = {'has_writes': status.get('has_writes') is True} if 'has_writes' in status else {}
        if service == 'mcp':
            data = select(status, ('installed', 'available', 'enabled', 'configured', 'issuer', 'resource'))
            # Un Servidor anterior omite el campo. Un valor nulo indica que no hay destino confirmado.
            if 'viewer_origin' in status:
                origin = status['viewer_origin']
                try:
                    data['viewer_origin'] = setup_state.viewer_origin(origin) if origin is not None else None
                except ValueError:
                    raise CloudError('integration_response_invalid') from None
            data.update(extra)
            data['points'] = [select(point, POINT_FIELDS) for point in status['points']
                              if point['direction'] in ('read', 'write')]
            fields = ('client_id', 'name', 'oauth_client_id', 'subject', 'read_points', 'write_points', 'allow_history', 'created_at')
            data['clients'] = [select(client, fields + (('last_used_at',) if 'last_used_at' in client else ()))
                               for client in status['clients']]
            return dict(client_id=value['client_id'], status=data) if created else data
        mqtt = service == 'mqtt'
        data = select(status, STATUS + (('installed', 'server_ca', 'connected') if mqtt else DATABASE))
        data.update(extra)
        if mqtt:
            data['points'] = [select(point, POINT_FIELDS) for point in status['points']]
        keys = ('client_id', 'name', 'created_at') + (('read_points', 'write_points') if mqtt else ('fingerprint',))
        data['clients'] = [select(client, keys) for client in status['clients']]
        if mqtt:
            mqtt_status(data, status)
        if created:
            return dict(select(value, ('client_id', 'password')), status=data)
        return data
    except (TypeError, KeyError):
        raise CloudError('integration_response_invalid') from None


def mcp_connection(body):
    """Separa las solicitudes del asistente de las altas manuales y automáticas."""
    mode = body.get('mode')
    fields = {'mode', 'read_points', 'write_points', 'allow_history'}
    if mode == 'direct':
        fields.add('request_id')
        if not isinstance(body.get('request_id'), str) or not re.fullmatch('[a-f0-9]{64}', body['request_id']):
            return False
    elif mode in ('manual', 'agent'):
        fields.add('name')
        if not isinstance(body.get('name'), str) or not 1 <= len(body['name'].strip()) <= 64:
            return False
        if mode == 'manual':
            fields.add('redirect_uri')
            if not isinstance(body.get('redirect_uri'), str) or not 1 <= len(body['redirect_uri']) <= 2048:
                return False
            if 'subject' in body:
                fields.add('subject')
                if not isinstance(body['subject'], str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}', body['subject']):
                    return False
    else:
        return False
    body.setdefault('write_points', [])
    body.setdefault('allow_history', False)
    return set(body) == fields and mcp_points(body)


def mcp_points(body):
    if (type(body['allow_history']) is not bool or body['allow_history'] and not body['read_points']
            or not all(isinstance(group, list) and len(group) <= 256
                       for group in (body['read_points'], body['write_points']))):
        return False
    keys = body['read_points'] + body['write_points']
    return bool(keys and all(isinstance(key, str) and POINT.fullmatch(key) for key in keys)
                and len(keys) == len(set(keys)))


async def payload(request, service, operation):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'integration_json_required')
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 32768:
            raise HTTPException(413, 'integration_request_too_large')
        raw.extend(chunk)
    try:
        body = json.loads(raw)
        if isinstance(body, dict):
            if operation == 'settings' and set(body) == {'enabled'} and type(body['enabled']) is bool:
                return body
            if operation == 'revoke' and not body:
                return None
            if service == 'mcp':
                if (operation == 'preview' and set(body) == {'request_id'} and
                        isinstance(body['request_id'], str) and re.fullmatch('[a-f0-9]{64}', body['request_id'])):
                    return body
                if operation == 'connect' and mcp_connection(body):
                    return body
            if (operation == 'preview' and service == 'mqtt' and set(body) == {'name'}
                    and isinstance(body['name'], str) and 1 <= len(body['name'].strip()) <= 64):
                return body
            if operation == 'clients' and isinstance(body.get('name'), str) and 1 <= len(body['name'].strip()) <= 64:
                if service == 'mcp':
                    body.setdefault('write_points', [])
                    fields = {'name', 'oauth_client_id', 'subject', 'read_points', 'write_points', 'allow_history'}
                    if (set(body) == fields and isinstance(body['oauth_client_id'], str)
                            and re.fullmatch(r'[A-Za-z0-9._-]{1,128}', body['oauth_client_id'])
                            and isinstance(body['subject'], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', body['subject'])
                            and mcp_points(body)):
                        return body
                if service == 'database' and set(body) == {'name', 'public_key'}:
                    key = body['public_key']
                    if isinstance(key, str) and key.startswith(('ssh-', 'ecdsa-sha2-')) and len(key.splitlines()) == 1:
                        return body
                if service == 'mqtt' and set(body) - {'expected_client_id'} == {'name', 'read_points', 'write_points'}:
                    if 'expected_client_id' in body and not (isinstance(body['expected_client_id'], str)
                                                            and CLIENT.fullmatch(body['expected_client_id'])):
                        raise HTTPException(400, 'integration_request_invalid')
                    if all(isinstance(group, list) and len(group) <= 256
                           and all(type(key) is str and POINT.fullmatch(key) for key in group)
                           for group in (body['read_points'], body['write_points'])):
                        return body
    except (ValueError, RecursionError):
        pass
    raise HTTPException(400, 'integration_request_invalid')


def check_access(item, service, operation, body=None):
    if not permits(item.access, *integration_permissions(service, operation)):
        raise HTTPException(403, 'integration_administrator_required')
    if body and body.get('write_points') and not item.access.get('canManage'):
        raise HTTPException(403, 'user_operation_forbidden')


def mcp_directory(value):
    try:
        apps = [select(app, ('oauth_client_id', 'name', 'subject', 'allow_writes')) for app in value['applications']]
        accounts = [select(user, ('subject', 'name', 'username')) for user in value['accounts']]
        directory = dict(applications=apps, accounts=accounts)
        if 'current_subject' in value:
            directory['current_subject'] = value['current_subject']
        return directory
    except (TypeError, KeyError):
        raise CloudError('integration_response_invalid') from None


def forward(manager, sid, item, service, method, suffix, body, csrf):
    with item.lock:
        if not manager.is_current(sid, item):
            raise AuthenticationError('identity_session_expired')
        check_access(item, service, 'revoke' if method == 'DELETE' else suffix, body)
        if method != 'GET':
            manager.verify_csrf(item, csrf)
        delegated = not item.access.get('canManage')
        if delegated and suffix == 'settings' and body.get('enabled'):
            status = cloud_runtime.request('GET', f'external-{service}/status',
                                           bearer=item.adapter.tokens['access_token'], timeout=25)
            if status.get('has_writes') or any(row.get('write_points') for row in status.get('clients', ())):
                raise HTTPException(403, 'user_operation_forbidden')
        value = cloud_runtime.request(method, f'external-{service}/{suffix}', body=body,
                                      bearer=item.adapter.tokens['access_token'], timeout=25)
        if service == 'mqtt' and suffix == 'preview':
            client_id = value.get('client_id') if isinstance(value, dict) else None
            if not isinstance(client_id, str) or not CLIENT.fullmatch(client_id):
                raise CloudError('integration_response_invalid')
            return response({'client_id': client_id})
        if service == 'mcp' and suffix == 'directory':
            return response(mcp_directory(value))
        if service == 'mcp' and suffix == 'preview':
            try:
                return response(select(value, ('name', 'redirect_uri', 'allow_writes')))
            except (TypeError, KeyError):
                raise CloudError('integration_response_invalid') from None
        result = public(value, service, method == 'POST')
        if service == 'mcp' and suffix == 'connect':
            try:
                result['oauth_client_id'] = value['oauth_client_id']
                if body['mode'] == 'agent':
                    result['client_secret'] = value['client_secret']
                elif body['mode'] == 'direct':
                    url = value['authorization_url']
                    if not url.startswith(result['status']['issuer'] + '/protocol/openid-connect/auth?'):
                        raise ValueError()
                    result['authorization_url'] = url
            except (AttributeError, TypeError, KeyError, ValueError):
                raise CloudError('integration_response_invalid') from None
        if delegated:
            status = result.get('status', result)
            prefix = f'integrations.{service}.'
            if service != 'database':
                status['has_writes'] = bool(status.get('has_writes') or any(
                    row.get('write_points') for row in status['clients']))
                status['points'] = [p for p in status['points'] if p['direction'] == 'read'
                                    and permits(item.access, prefix + 'configure')]
            if not permits(item.access, prefix + 'credentials'):
                status['clients'] = []
            elif service == 'mqtt':
                visible = {point['key'] for point in status['points']}
                for client in status['clients']:
                    client['read_points'] = [k for k in client['read_points'] if k in visible]
                    client['write_points'] = []
                    if 'topics' in client:
                        client['topics'] = {k: client['topics'][k] for k in client['read_points']}
                        client['filters'] = {'data': client['filters']['data']} if client['read_points'] else {}
        return response(result)


def router_for(get_manager):
    router = APIRouter(prefix='/api/integrations')

    async def proxy(request, service, operation, client_id=None):
        manager = get_manager()
        if manager is None:
            raise HTTPException(503, 'identity_configuration_required')
        method = {'status': 'GET', 'directory': 'GET', 'clients': 'POST', 'preview': 'POST',
                  'connect': 'POST', 'revoke': 'DELETE', 'settings': 'PUT'}[operation]
        if not setup_state.request_origin(request, manager.settings.public_origin):
            raise HTTPException(403, 'identity_origin_invalid')
        if method != 'GET':
            ensure_origin(request, manager)
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            item = await manager.require_async(sid)
            check_access(item, service, operation)
            value = None
            if method != 'GET':
                manager.verify_csrf(item, csrf)
                value = await payload(request, service, operation)
            suffix = f'clients/{client_id}' if client_id else operation
            result = await manager.run_identity(forward, manager, sid, item, service, method, suffix, value, csrf)
            wake = getattr(request.app.state, 'integration_wake', None)
            if wake is not None and service in ('mqtt', 'mcp') and operation in ('settings', 'clients', 'connect', 'revoke'):
                wake.set()
            return result
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status, error.code) from None

    @router.get('/{service}')
    async def integration_status(service: Service, request: Request):
        return await proxy(request, service, 'status')

    @router.get('/mcp/directory')
    async def mcp_integration_directory(request: Request):
        return await proxy(request, 'mcp', 'directory')

    @router.post('/mcp/settings')
    async def configure_mcp_integration(request: Request):
        return await proxy(request, 'mcp', 'settings')

    @router.post('/mcp/preview')
    async def preview_mcp_connection(request: Request):
        """Identifica quién solicita acceso sin autorizar la conexión."""
        return await proxy(request, 'mcp', 'preview')

    @router.post('/mcp/connect')
    async def connect_mcp_application(request: Request):
        """Autoriza únicamente los puntos elegidos para la aplicación."""
        return await proxy(request, 'mcp', 'connect')

    @router.post('/mqtt/settings')
    async def configure_mqtt_integration(request: Request):
        return await proxy(request, 'mqtt', 'settings')

    @router.post('/mqtt/preview')
    async def preview_mqtt_client(request: Request):
        """Consulta el usuario y el ID de cliente de MQTT externo antes de crear el acceso."""
        return await proxy(request, 'mqtt', 'preview')

    @router.post('/{service}/clients')
    async def create_integration_client(service: Service, request: Request):
        return await proxy(request, service, 'clients')

    @router.post('/{service}/clients/{client_id}/revoke')
    async def revoke_integration_client(service: Service, client_id: str, request: Request):
        if not CLIENT.fullmatch(client_id) or service == 'mcp' and not re.fullmatch(r'mcp_[0-9a-f]{24}', client_id):
            raise HTTPException(400, 'integration_client_invalid')
        return await proxy(request, service, 'revoke', client_id)

    return router
