"""Delega los ajustes de correo de alarmas a la VM desde una sesión administrativa."""
import json

from fastapi import APIRouter, HTTPException, Request

import cloud_runtime
from cloud_client import CloudError
from identity_api import COOKIE, ensure_origin, response
from keycloak_auth import AuthenticationError
from user_management_api import session_error


MAX_REQUEST_BYTES = 4096
VM_TIMEOUT = 25
SETTINGS = {'host': str, 'port': int, 'security': str, 'sender_address': str,
            'sender_name': str, 'username': str, 'password_configured': bool}
SAVE_FIELDS = (SETTINGS.keys() - {'password_configured'}) | {'revision', 'password'}
TEST_FIELDS = {'revision', 'recipient', 'request_id'}


async def _body(request, fields):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'smtp_json_required')
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, 'smtp_request_too_large')
        raw.extend(chunk)
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400, 'smtp_request_invalid') from None
    if not isinstance(value, dict) or value.keys() - fields or any(type(item) not in (str, int) for item in value.values()):
        raise HTTPException(400, 'smtp_request_invalid')
    return value


def _public(result, test=False):
    if isinstance(result, dict):
        if test and result.get('state') == 'accepted':
            return {'state': 'accepted'}
        if not test and type(result.get('revision')) is int and result.get('state') in ('unconfigured', 'configured'):
            settings = result.get('settings')
            if (isinstance(settings, dict) and settings.get('security') in ('starttls', 'tls')
                    and all(type(settings.get(key)) is kind for key, kind in SETTINGS.items())):
                return dict(revision=result['revision'], state=result['state'],
                            settings={key: settings[key] for key in SETTINGS})
    raise CloudError('smtp_response_invalid')


def _administrator(item):
    if not item.access or not item.access.get('canManage'):
        raise HTTPException(403, 'smtp_administrator_required')


def _proxy(manager, sid, item, method, path, value, csrf):
    with item.lock:
        if not manager.is_current(sid, item):
            raise AuthenticationError('identity_session_expired')
        _administrator(item)
        if method == 'POST':
            manager.verify_csrf(item, csrf)
        reply = cloud_runtime.request(method, path, body=value, bearer=item.adapter.tokens['access_token'], timeout=VM_TIMEOUT)
    return response(_public(reply, test=path == 'smtp/test'))


def router_for(get_manager):
    router = APIRouter(prefix='/api/smtp')

    async def forward(request, path, fields=None):
        manager = get_manager()
        if manager is None:
            raise HTTPException(503, 'identity_configuration_required')
        if fields is not None:
            ensure_origin(request, manager)
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            item = await manager.require_async(sid)
            _administrator(item)
            value = None
            if fields is not None:
                manager.verify_csrf(item, csrf)
                value = await _body(request, fields)
            return await manager.run_identity(_proxy, manager, sid, item, request.method, path, value, csrf)
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status, error.code) from None

    @router.get('')
    async def smtp_settings(request: Request):
        return await forward(request, 'smtp')

    @router.post('')
    async def smtp_save(request: Request):
        return await forward(request, 'smtp', SAVE_FIELDS)

    @router.post('/test')
    async def smtp_test(request: Request):
        return await forward(request, 'smtp/test', TEST_FIELDS)

    return router
