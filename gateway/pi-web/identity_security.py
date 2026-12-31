"""Reautenticación y acciones personales nativas dentro de la sesión del visor."""
import json
import time

from fastapi import APIRouter, HTTPException, Request

import cloud_runtime
from cloud_client import CloudError
from identity_api import COOKIE, ensure_origin, response
from keycloak_auth import AuthenticationError

ACTIONS = {'password':'UPDATE_PASSWORD', 'setup':'CONFIGURE_TOTP', 'codes':'CONFIGURE_RECOVERY_AUTHN_CODES', 'remove':None}


def router_for(get_manager):
    router = APIRouter(prefix='/auth/security')

    def execute(manager, sid, item, csrf, value):
        with item.lock:
            if not manager.is_current(sid, item):
                raise AuthenticationError('identity_session_expired')
            manager.verify_csrf(item, csrf)
            if not isinstance(value,dict) or set(value)-{'action','fields','cancel'}:
                raise AuthenticationError('identity_form_fields_invalid')
            if value.get('cancel'):
                if item.security:
                    item.security['adapter'].close()
                    item.security = None
                return response({'step':'security_complete'})
            if 'action' in value:
                if value['action'] not in ACTIONS:
                    raise AuthenticationError('identity_form_fields_invalid')
                if item.security:
                    item.security['adapter'].close()
                context = cloud_runtime.request('GET','identity/security',bearer=item.adapter.tokens['access_token'])
                fresh = manager.adapter_factory(manager.settings.issuer,manager.settings.client_id,manager.settings.client_secret,
                    manager.settings.public_origin+'/auth/callback',ca_certificate=manager.settings.ca_certificate)
                item.security = dict(adapter=fresh, action=value['action'], context=context, started=time.monotonic(), attempts=0)
                fresh.start(action=ACTIONS[value['action']], reauthenticate=True)
            transaction = item.security
            if not transaction or time.monotonic()-transaction['started']>600 or transaction['attempts']>=30:
                raise AuthenticationError('identity_transaction_expired')
            adapter = transaction['adapter']
            if 'fields' in value:
                fields = value['fields']
                if adapter.challenge and adapter.challenge['step']=='credentials':
                    if not isinstance(fields,dict) or set(fields)-{'password'}:
                        raise AuthenticationError('identity_form_fields_invalid')
                    fields = dict(fields,username=transaction['context']['username'])
                transaction['attempts'] += 1
                adapter.submit(fields)
            if adapter.tokens:
                if adapter.claims['sub'] != item.adapter.claims['sub']:
                    raise AuthenticationError('identity_subject_changed')
                result = cloud_runtime.request('POST','identity/operations/security',bearer=adapter.tokens['access_token'],
                    body={'revision':transaction['context']['revision'],'data':{'action':transaction['action'],'previousOtp':transaction['context']['otp']}})
                try:
                    adapter.logout()
                finally:
                    adapter.close()
                    item.security = None
                return response(dict(result,step='security_complete'))
            return response(dict(adapter.public_state(),csrf_token=item.csrf))

    @router.post('/step')
    async def security_step(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>16384:
                raise HTTPException(413,'identity_request_too_large')
        try:
            value = json.loads(raw)
        except (ValueError,UnicodeError):
            raise HTTPException(400,'identity_form_fields_invalid') from None
        manager = get_manager()
        if manager is None:
            raise HTTPException(503,'identity_configuration_required')
        ensure_origin(request, manager)
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            item = await manager.require_async(sid)
            return await manager.run_identity(execute, manager, sid, item, csrf, value)
        except CloudError as error:
            raise HTTPException(error.status,error.code) from None
        except AuthenticationError as error:
            raise HTTPException(403,str(error)) from None
    return router
