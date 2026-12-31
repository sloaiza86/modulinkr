"""GUI de prueba ligada a Keycloak local, sin conexión al banco ni a correo externo."""
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

import uvicorn
from fastapi import Request
from fastapi.responses import RedirectResponse


def serve(management, principal, adapter, settings, certificate):
    tests = Path(__file__).resolve().parents[3]/'gateway/pi-web/tests'
    sys.path.insert(0,str(tests))
    import gui_v2_browser_fixture as fixture
    import cloud_runtime
    from identity_session import SessionManager
    from identity_api import COOKIE
    from api.errors import ApiError as OtherApiError
    from server.api.errors import ApiError
    from cloud_client import CloudError
    from user_management_api import current_access

    def request(method,path,params=None,body=None,actor=None,configuration=None,timeout=None,isolated=False,bearer=None):
        try:
            if method=='GET' and path=='identity/access': return management.access(bearer,principal)
            if path=='identity/me': return management.read(bearer,principal)
            if path=='identity/users': return management.read(bearer,principal,True)
            if path=='identity/security': return management.security_context(bearer,principal)
            if path.startswith('identity/users/') and path.endswith('/photo'): return management.photo(bearer,principal,path.split('/')[2])
            if path.startswith('identity/operations/'):
                value=dict(body);subject=value.pop('subject',None)
                return management.mutate(bearer,principal,path.split('/')[-1],value,subject)
            if path.startswith('identity/recovery-policy/'): return management.recovery_policy(principal,path.split('/')[-1])
            if path=='identity/recovery': management.recover(principal,body);return {'accepted':True}
            raise CloudError('fixture_unavailable',503)
        except (ApiError,OtherApiError) as error: raise CloudError(error.detail,error.status_code) from None
    cloud_runtime.request=request
    manager=SessionManager(settings,authorization_loader=current_access)
    fixture.web_service.IDENTITY=manager
    sid,item=manager.create()
    item.adapter=adapter;item.authenticated_at=item.activity=item.checked_at=time.monotonic()
    fixture.request_log=Path(fixture.control_directory.name)/'requests.log'
    fixture.scenario=Path(fixture.control_directory.name)/'scenario'
    @fixture.app.get('/fixture/users')
    def enter(request: Request):
        response=RedirectResponse('/?screen=settings&section=users',status_code=303)
        response.set_cookie(COOKIE,sid,httponly=True,secure=True,samesite='strict',path='/')
        return response
    print(json.dumps({'browser_fixture':settings.public_origin+'/fixture/users','synthetic_identity':True,'bank_modified':False}),flush=True)
    uvicorn.run(fixture.app,host='127.0.0.1',port=urlsplit(settings.public_origin).port,
                ssl_certfile=str(certificate),ssl_keyfile=str(Path(certificate).with_name('server.key')),
                lifespan='off',access_log=False,log_level='warning')
