"""Recuperación por correo sin enviar al navegador continuaciones de Keycloak."""
import hashlib
import json

from fastapi import APIRouter, HTTPException, Request

import cloud_runtime
from cloud_client import CloudError
from identity_api import ensure_origin, response
from keycloak_auth import AuthenticationError

COOKIE = 'modulinkr_recovery'


def router_for(get_manager):
    router = APIRouter(prefix='/auth/recovery')

    def manager():
        value = get_manager()
        if value is None:
            raise HTTPException(503,'identity_configuration_required')
        return value

    def result(data, sid=None):
        output = response(data)
        if sid:
            output.set_cookie(COOKIE,sid,secure=True,httponly=True,samesite='strict',path='/auth/recovery')
        return output

    def read_session(current, peer, sid):
        try:
            item = current.find(sid)
            if item.authenticated_at is not None:
                raise AuthenticationError('identity_recovery_session_invalid')
        except AuthenticationError:
            sid,item = current.create(peer)
        policy = cloud_runtime.request('GET','identity/recovery-policy/'+current.settings.client_id)
        return result(dict(policy,csrf_token=item.csrf),sid)

    async def forward(current, peer, handler, *args):
        try:
            return await current.run_public(peer, handler, current, *args)
        except AuthenticationError:
            raise HTTPException(429,'identity_session_capacity') from None
        except CloudError as error:
            raise HTTPException(error.status,error.code) from None

    @router.get('/session')
    async def session(request: Request):
        peer = request.client.host if request.client else None
        return await forward(manager(), peer, read_session, peer, request.cookies.get(COOKIE))

    def operate(current, sid, csrf, client, action, body):
        try:
            item = current.find(sid)
            with item.lock:
                current.verify_csrf(item,csrf)
                if item.authenticated_at is not None:
                    raise AuthenticationError('identity_recovery_session_invalid')
                if action=='request':
                    if not isinstance(body,dict) or set(body)!= {'email'}:
                        raise AuthenticationError('identity_form_fields_invalid')
                    value = {'email':body['email'],'clientId':current.settings.client_id,
                             'bucket':hashlib.sha256(client.host.encode()).hexdigest()}
                    return result(cloud_runtime.request('POST','identity/recovery',body=value))
                if not isinstance(body,dict) or set(body)-{'token','fields'}:
                    raise AuthenticationError('identity_form_fields_invalid')
                if 'token' in body:
                    if item.adapter: item.adapter.close()
                    item.adapter = current.adapter_factory(current.settings.issuer,current.settings.client_id,current.settings.client_secret,
                        current.settings.public_origin+'/auth/callback', **current.settings.transport_options())
                    item.adapter.start_recovery(body['token'])
                elif item.adapter:
                    item.attempts += 1
                    if item.attempts>30:
                        raise AuthenticationError('identity_transaction_attempt_limit')
                    item.adapter.submit(body.get('fields'))
                else:
                    raise AuthenticationError('identity_transaction_not_pending')
                return result(dict(item.adapter.public_state(),csrf_token=item.csrf))
        except AuthenticationError as error:
            raise HTTPException(400,str(error)) from None

    @router.post('/{action}')
    async def recovery(action: str, request: Request):
        if action not in ('request','step'):
            raise HTTPException(404,'identity_operation_unknown')
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>32768:
                raise HTTPException(413,'identity_request_too_large')
        try:
            value = json.loads(data)
        except (ValueError,UnicodeError):
            raise HTTPException(400,'identity_form_fields_invalid') from None
        current = manager()
        ensure_origin(request, current)
        peer = request.client.host if request.client else None
        return await forward(current, peer, operate, request.cookies.get(COOKIE),
                             request.headers.get('x-modulinkr-csrf'), request.client, action, value)
    return router
