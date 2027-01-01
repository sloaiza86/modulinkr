"""Delegación de cuentas a la VM sin credenciales administrativas en el Gateway."""
import asyncio
import base64
import json
import logging
import re
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

import cloud_runtime
import setup_state
from cloud_client import ACCOUNT_CLEANUP_PATH, CloudError
from identity_api import COOKIE, HEADERS, ensure_origin, response
from keycloak_auth import AuthenticationError


LOCK_STATES = frozenset(('unprotected', 'clear', 'temporary', 'permanent', 'unavailable'))
USER_IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,128}')
LOG = logging.getLogger('modulinkr.identity')


def clean_accounts(manager, current_manager):
    from lirki_cleanup import purge_account

    issuer = manager.settings.issuer
    with cloud_runtime.lease() as client:
        result = client.request('GET', ACCOUNT_CLEANUP_PATH, timeout=10)
        if not isinstance(result, dict) or not issuer or result.get('issuer') != issuer:
            raise CloudError('identity_cleanup_issuer_invalid')
        jobs = result.get('pending')
        if not isinstance(jobs, list) or len(jobs) > 100:
            raise CloudError('identity_cleanup_invalid')
        seen = set()
        for item in jobs:
            if (not isinstance(item, dict) or set(item) != {'id', 'subject'}
                    or not isinstance(item['subject'], str) or not USER_IDENTIFIER.fullmatch(item['subject'])
                    or not isinstance(item['id'], str) or item['id'] in seen):
                raise CloudError('identity_cleanup_invalid')
            try:
                if str(uuid.UUID(item['id'])) != item['id']:
                    raise ValueError()
            except ValueError:
                raise CloudError('identity_cleanup_invalid') from None
            seen.add(item['id'])
        failed = False
        for item in jobs:
            if current_manager() is not manager:
                raise CloudError('identity_cleanup_interrupted')
            try:
                manager.revoke_subject(item['subject'])
                purge_account(issuer, item['subject'])
            except Exception as error:
                # Una cuenta ocupada no impide limpiar las demás. El Servidor
                # conserva la orden hasta recibir la confirmación de este Gateway.
                LOG.warning('event=identity.cleanup_pending type=%s', type(error).__name__)
                failed = True
                continue
            if current_manager() is not manager:
                raise CloudError('identity_cleanup_interrupted')
            ack = client.request('POST', ACCOUNT_CLEANUP_PATH, body={'id': item['id']}, timeout=10)
            if not isinstance(ack, dict) or ack.get('accepted') is not True:
                raise CloudError('identity_cleanup_unconfirmed')
        return failed


async def run_account_cleanup(current_manager, wake):
    retry = 5
    while True:
        wake.clear()
        manager = current_manager()
        delay = 60 if manager else 5
        if manager:
            try:
                pending = await asyncio.to_thread(clean_accounts, manager, current_manager)
            except Exception as error:
                if retry == 5:
                    LOG.warning('event=identity.cleanup_unavailable type=%s', type(error).__name__)
                pending = True
            if pending:
                delay, retry = retry, min(300, retry * 2)
            else:
                retry = 5
        try:
            await asyncio.wait_for(wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass


def current_access(item):
    return cloud_runtime.request('GET', 'identity/access', bearer=item.adapter.tokens['access_token'])


def current_account(item):
    account = cloud_runtime.request('GET', 'identity/me', bearer=item.adapter.tokens['access_token'])
    if account.get('actorId') != item.adapter.claims['sub']:
        raise CloudError('identity_session_revoked', 401)
    return account


def session_error(error):
    code = str(error)
    return HTTPException(403 if code == 'identity_csrf_invalid' else 401, code)


def router_for(get_manager):
    router = APIRouter(prefix='/api/identity')

    async def session(request, write=False, *, account=False):
        manager = get_manager()
        if manager is None:
            raise HTTPException(503,'identity_configuration_required')
        sid = request.cookies.get(COOKIE)
        try:
            if account:
                item, profile = await manager.require_async(sid, account_loader=current_account)
                return manager, sid, item, profile
            item = await manager.require_async(sid)
            if write:
                ensure_origin(request, manager)
                manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
            return manager, sid, item
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status,error.code) from None

    def proxy(manager, sid, item, path, method='GET', body=None, csrf=None):
        with item.lock:
            if not manager.is_current(sid, item):
                raise AuthenticationError('identity_session_expired')
            if method != 'GET':
                manager.verify_csrf(item, csrf)
            personal = {'account', 'preferences', 'security', 'verify_email'}
            if (path == 'identity/users' or method == 'POST' and path.rsplit('/',1)[-1] not in personal):
                if not (item.access or {}).get('canManage'):
                    raise HTTPException(403, 'user_administration_required')
            result = cloud_runtime.request(method, path, body=body, bearer=item.adapter.tokens['access_token'])
            clear = bool(result.get('requiresLogin'))
            if clear:
                manager.remove(sid)
        return response(result, clear=clear)

    async def forward(manager, handler, *args):
        try:
            return await manager.run_identity(handler, manager, *args)
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status,error.code) from None

    @router.get('/me')
    async def account(request: Request):
        manager, sid, item, profile = await session(request, account=True)
        if profile is not None:
            return response(profile)
        # Si otra consulta inició la comprobación, solo pidió permisos.
        return await forward(manager, proxy, sid, item, 'identity/me')

    @router.get('/users')
    async def users(request: Request):
        manager, sid, item = await session(request)
        return await forward(manager, proxy, sid, item, 'identity/users')

    def read_photo(manager, sid, item, subject):
        with item.lock:
            if not manager.is_current(sid, item):
                raise AuthenticationError('identity_session_expired')
            result = cloud_runtime.request('GET','identity/users/'+subject+'/photo',bearer=item.adapter.tokens['access_token'])
        image = result['photo']
        if not image:
            raise HTTPException(404,'user_photo_missing')
        if not image.startswith('data:image/png;base64,'):
            raise ValueError()
        return Response(base64.b64decode(image.split(',',1)[1],validate=True),media_type='image/png',headers=HEADERS)

    @router.get('/users/{subject}/photo')
    async def photo(subject: str, request: Request):
        if not USER_IDENTIFIER.fullmatch(subject):
            raise HTTPException(400,'user_identifier_invalid')
        manager, sid, item = await session(request)
        try:
            return await forward(manager, read_photo, sid, item, subject)
        except (ValueError,KeyError):
            raise HTTPException(503,'user_photo_invalid') from None

    def admin_read(manager, sid, item, path):
        with item.lock:
            if not manager.is_current(sid, item):
                raise AuthenticationError('identity_session_expired')
            if not item.access or item.access.get('canManage') is not True:
                raise HTTPException(403, 'user_administration_required')
            return cloud_runtime.request('GET', path, bearer=item.adapter.tokens['access_token'], timeout=12)

    def check_read_origin(request, manager):
        origin = setup_state.request_origin(request, manager.settings.public_origin)
        if (not origin or request.headers.get('sec-fetch-site') not in (None, 'same-origin')
                or request.headers.getlist('origin') not in ([], [origin])):
            raise HTTPException(403, 'identity_origin_invalid')

    @router.get('/history')
    async def identity_history(request: Request):
        try:
            manager, sid, item = await session(request)
            check_read_origin(request, manager)
            result = await forward(manager, admin_read, sid, item, 'identity/history')
        except HTTPException as error:
            raise HTTPException(error.status_code, error.detail, headers=(error.headers or {}) | HEADERS) from None
        return response(result)

    def read_login_lock(manager, sid, item, subject):
        result = admin_read(manager, sid, item, 'identity/users/' + subject + '/login-lock')
        if not isinstance(result, dict) or not {'state', 'until', 'can_unlock'} <= result.keys():
            raise CloudError('user_login_lock_invalid')
        state, until, can_unlock = result['state'], result['until'], result['can_unlock']
        if (not isinstance(state, str) or state not in LOCK_STATES or type(can_unlock) is not bool
                or (can_unlock and state not in ('temporary', 'permanent'))
                or (until is not None and (type(until) not in (int, float) or not 0 <= until < 2**53))):
            raise CloudError('user_login_lock_invalid')
        return response(dict(state=state, until=until, can_unlock=can_unlock))

    @router.get('/users/{subject}/login-lock')
    async def login_lock(subject: str, request: Request):
        if not USER_IDENTIFIER.fullmatch(subject):
            raise HTTPException(400, 'user_identifier_invalid')
        manager, sid, item = await session(request)
        check_read_origin(request, manager)
        return await forward(manager, read_login_lock, sid, item, subject)

    @router.post('/operations/{operation}')
    async def operation(operation: str, request: Request):
        manager, sid, item = await session(request, write=True)
        if not re.fullmatch(r'[a-z_]{1,32}',operation):
            raise HTTPException(404,'user_operation_unknown')
        if request.headers.get('content-type','').split(';')[0] != 'application/json':
            raise HTTPException(415,'identity_json_required')
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>3_100_000:
                raise HTTPException(413,'user_request_too_large')
        try:
            value = json.loads(data)
        except (ValueError,UnicodeError):
            raise HTTPException(400,'user_request_invalid') from None
        csrf = request.headers.get('x-modulinkr-csrf')
        result = await forward(manager, proxy, sid, item, 'identity/operations/'+operation, 'POST', value, csrf)
        if operation == 'delete':
            request.app.state.account_cleanup_wake.set()
        return result
    return router
