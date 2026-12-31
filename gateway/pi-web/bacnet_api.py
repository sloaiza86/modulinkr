"""Administra la publicación BACnet/IP desde una sesión del visor."""
import json
import time

from fastapi import APIRouter, HTTPException, Request

import netstatus
from bacnet_points import BacnetError, save, snapshot
from identity_api import COOKIE, ensure_origin, response
from keycloak_auth import AuthenticationError
from user_management_api import session_error


MAX_REQUEST_BYTES = 2 * 1024 * 1024


def _administrator(item):
    if not item.access or not item.access.get('canManage'):
        raise HTTPException(403, 'bacnet_administrator_required')


def _reject_constant(_):
    raise ValueError('invalid_json_number')


async def _body(request):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'bacnet_json_required')
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, 'bacnet_request_too_large')
        raw.extend(chunk)
    try:
        body = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise HTTPException(400, 'bacnet_request_invalid') from None
    if not isinstance(body, dict) or set(body) != {'revision', 'settings', 'selected'}:
        raise HTTPException(400, 'bacnet_request_invalid')
    return body


def _operate(manager, sid, item, value, csrf):
    with item.lock:
        if not manager.is_current(sid, item):
            raise AuthenticationError('identity_session_expired')
        _administrator(item)
        now = time.time()
        if value is None:
            return response(snapshot(netstatus.DB_PATH, now))
        manager.verify_csrf(item, csrf)
        return response(save(netstatus.DB_PATH, value, now))


def router_for(get_manager):
    router = APIRouter(prefix='/api/bacnet')

    @router.get('')
    @router.post('')
    async def bacnet_settings(request: Request):
        manager = get_manager()
        if manager is None:
            raise HTTPException(503, 'identity_configuration_required')
        if request.query_params:
            raise HTTPException(400, 'bacnet_request_invalid')
        writing = request.method == 'POST'
        if writing or request.headers.get('origin'):
            ensure_origin(request, manager)
        elif request.headers.get('sec-fetch-site') not in (None, 'same-origin'):
            raise HTTPException(403, 'identity_origin_invalid')
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            item = await manager.require_async(sid)
            _administrator(item)
            value = None
            if writing:
                manager.verify_csrf(item, csrf)
                value = await _body(request)
            return await manager.run_identity(_operate, manager, sid, item, value, csrf)
        except AuthenticationError as error:
            raise session_error(error) from None
        except BacnetError as error:
            raise HTTPException(error.status, error.code) from None

    return router
