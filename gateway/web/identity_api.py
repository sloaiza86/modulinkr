"""API de acceso de la GUI; no publica tokens ni continuaciones del proveedor."""
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
import httpx
import setup_state
from starlette.background import BackgroundTask

from keycloak_auth import AuthenticationError
from cloud_client import CloudError

COOKIE = 'modulinkr_s'
HEADERS = {'Cache-Control': 'no-store', 'Pragma': 'no-cache', 'X-Content-Type-Options': 'nosniff'}


def ensure_origin(request, manager):
    origin = setup_state.request_origin(request, manager.settings.public_origin)
    if not origin or request.headers.getlist('origin') != [origin]:
        raise HTTPException(403, 'identity_origin_invalid')
    if request.headers.get('sec-fetch-site') not in (None, 'same-origin'):
        raise HTTPException(403, 'identity_origin_invalid')


def response(value, sid=None, clear=False, background=None):
    result = JSONResponse(value, headers=HEADERS, background=background)
    if sid:
        result.set_cookie(COOKIE, sid, httponly=True, secure=True, samesite='strict', path='/')
    elif clear:
        result.delete_cookie(COOKIE, httponly=True, secure=True, samesite='strict', path='/')
    return result


def router_for(get_manager, *, on_signed_in=None):
    router = APIRouter(prefix='/auth')

    def manager():
        current = get_manager()
        if current is None:
            raise HTTPException(503, 'identity_configuration_required')
        return current

    @router.get('/session')
    async def session(request: Request):
        current = manager()
        if not setup_state.request_origin(request, current.settings.public_origin):
            raise HTTPException(403, 'identity_origin_invalid')
        sid = request.cookies.get(COOKIE)
        try:
            item = current.find(sid, cleanup_expired=False)
            if item.authenticated_at is not None:
                item = await current.require_async(sid)
        except AuthenticationError:
            try:
                sid, item = current.create(request.client.host if request.client else None)
            except AuthenticationError:
                raise HTTPException(429, 'identity_session_capacity') from None
            except CloudError as error:
                raise HTTPException(error.status,error.code) from None
        except CloudError as error:
            raise HTTPException(error.status,error.code) from None
        return response(current.state(item), sid)

    async def operate(request, action):
        current = manager()
        ensure_origin(request, current)
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            raise HTTPException(415, 'identity_json_required')
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 16384:
                raise HTTPException(413, 'identity_request_too_large')
        try:
            body = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            raise HTTPException(400, 'identity_request_invalid') from None
        if not isinstance(body, dict) or set(body) - {'fields'}:
            raise HTTPException(400, 'identity_request_invalid')
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            if action in ('start', 'step'):
                change = getattr(request.app.state, 'viewer_address', None)
                pending = change.pending if change else None
                submit = current.submit
                if pending and pending['candidate'] == request.headers['origin']:
                    from functools import partial
                    submit = partial(submit, callback_origin=pending['candidate'])
                new_sid, state = await current.run_preauth(submit, sid, csrf, body.get('fields'), action == 'start')
                background = (BackgroundTask(on_signed_in, get_manager, current, new_sid)
                              if new_sid != sid and on_signed_in is not None else None)
                return response(state, new_sid, background=background)
            item = current.find(sid, authenticated=action == 'activity', cleanup_expired=False)
            current.verify_csrf(item, csrf)
            if action == 'activity':
                await current.run_identity(current.activity, sid, csrf)
                return response({'active': True})
            if action == 'reset':
                new_sid, state = await current.run_preauth(current.reset, sid, csrf)
                return response(state, new_sid)
            runner = current.run_preauth if item.authenticated_at is None else current.run_identity
            central = await runner(current.logout, sid, csrf)
            return response({'logged_out': True, 'provider_logout_confirmed': central}, clear=True)
        except AuthenticationError as error:
            code = str(error)
            status = 403 if code in ('identity_csrf_invalid', 'identity_access_denied') else 401
            raise HTTPException(status, code) from None
        except CloudError as error:
            raise HTTPException(error.status,error.code) from None
        except (httpx.HTTPError, ValueError, KeyError):
            raise HTTPException(503, 'identity_provider_unavailable') from None

    @router.post('/start')
    async def start(request: Request):
        return await operate(request, 'start')

    @router.post('/step')
    async def step(request: Request):
        return await operate(request, 'step')

    @router.post('/activity')
    async def activity(request: Request):
        return await operate(request, 'activity')

    @router.post('/reset')
    async def reset(request: Request):
        return await operate(request, 'reset')

    @router.post('/logout')
    async def logout(request: Request):
        return await operate(request, 'logout')

    return router
