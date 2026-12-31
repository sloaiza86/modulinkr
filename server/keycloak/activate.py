"""Activa y comprueba Keycloak nativo por loopback sin modificar el acceso del visor."""
from __future__ import annotations
import argparse
import base64
import json
import re
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .artifacts import pinned_release
from .installation import CONFIG_DIR, STATE_DIR, RUNTIME_DIR, UNIT_FILE, SERVICE_USER, Installer, System


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(base, path, method='GET', data=None, token=None, form=False, expected=(200,)):
    if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{4,5}',base) or not path.startswith('/') or '://' in path:
        raise ValueError('identity_local_request_invalid')
    headers={}
    payload=None
    if token:headers['Authorization']='Bearer '+token
    if data is not None:
        payload=(urlencode(data) if form else json.dumps(data)).encode()
        headers['Content-Type']='application/x-www-form-urlencoded' if form else 'application/json'
    call=Request(base+path,data=payload,headers=headers,method=method)
    opener=build_opener(ProxyHandler({}),NoRedirect())
    try:
        response=opener.open(call,timeout=20)
    except HTTPError as error:
        response=error
    with response:
        status=response.code
        body=response.read(1024*1024+1)
        if status not in expected or len(body)>1024*1024:
            raise ValueError('identity_http_response_unexpected:'+str(status))
        if status == 404:
            return None
        return json.loads(body) if body else None


def smoke_test(base, token, hostname):
    realm='modulinkr-validation-'+secrets.token_hex(6)
    client_id='validation-cli'
    password=secrets.token_urlsafe(32)
    created=False
    try:
        request(base,'/admin/realms','POST',{'realm':realm,'enabled':True,'registrationAllowed':False,
                'sslRequired':'external','verifyEmail':False},token,expected=(201,))
        created=True
        request(base,'/admin/realms/'+realm+'/clients','POST',{'clientId':client_id,'enabled':True,'publicClient':True,
                'directAccessGrantsEnabled':True,'standardFlowEnabled':False,'fullScopeAllowed':False},token,expected=(201,))
        request(base,'/admin/realms/'+realm+'/users','POST',{'username':'validation-user','enabled':True,
                'firstName':'Validation','lastName':'User','email':'validation@example.invalid','emailVerified':False,
                'requiredActions':['CONFIGURE_TOTP'],'credentials':[{'type':'password','value':password,'temporary':True}]},token,expected=(201,))
        users=request(base,'/admin/realms/'+realm+'/users?'+urlencode({'username':'validation-user','exact':'true'}),token=token)
        if len(users)!=1:raise ValueError('identity_validation_user_missing')
        user=users[0]
        if not {'UPDATE_PASSWORD','CONFIGURE_TOTP'}.issubset(user.get('requiredActions',[])):
            raise ValueError('identity_required_actions_missing')
        endpoint='/realms/'+realm+'/protocol/openid-connect/token'
        form={'grant_type':'password','client_id':client_id,'username':'validation-user','password':password}
        blocked=request(base,endpoint,'POST',form,form=True,expected=(400,))
        if blocked.get('error')!='invalid_grant':raise ValueError('identity_incomplete_account_not_blocked')
        path='/admin/realms/'+realm+'/users/'+user['id']
        # Se prepara exclusivamente la cuenta de prueba para comprobar emisión y desactivación.
        request(base,path+'/reset-password','PUT',{'type':'password','value':password,'temporary':False},token,expected=(204,))
        request(base,path,'PUT',{'requiredActions':[]},token,expected=(204,))
        response=request(base,endpoint,'POST',form,form=True)
        access=response['access_token']
        claims=json.loads(base64.urlsafe_b64decode(access.split('.')[1]+'='*(-len(access.split('.')[1])%4)))
        if claims['sub']!=user['id'] or claims['exp']<=time.time() or claims['iss']!='https://'+hostname+'/realms/'+realm:
            raise ValueError('identity_token_claims_unexpected')
        discovery=request(base,'/realms/'+realm+'/.well-known/openid-configuration')
        if discovery['issuer']!=claims['iss']:raise ValueError('identity_issuer_unexpected')
        refreshed=request(base,endpoint,'POST',{'grant_type':'refresh_token','client_id':client_id,'refresh_token':response['refresh_token']},form=True)
        if not refreshed.get('access_token'):raise ValueError('identity_token_refresh_failed')
        request(base,path,'PUT',{'enabled':False},token,expected=(204,))
        disabled=request(base,endpoint,'POST',form,form=True,expected=(400,))
        if disabled.get('error')!='invalid_grant':raise ValueError('identity_disabled_user_not_blocked')
        return {'temporary_password_action':True,'totp_setup_action':True,'incomplete_account_rejected':True,
                'token_issued':True,'token_refreshed':True,'disabled_user_rejected':True,'issuer_metadata':True,
                'test_realm_removed':True}
    finally:
        if created:
            request(base,'/admin/realms/'+realm,'DELETE',token=token,expected=(204,))
            request(base,'/admin/realms/'+realm,token=token,expected=(404,))


def activate(system=None, smoke=False):
    system=system or System()
    system.require_root()
    installer=Installer(system)
    release=pinned_release()
    metadata=json.loads(installer.read_file(STATE_DIR/'install.json',private=True))
    if metadata.get('version')!=release.version or metadata.get('archive_sha256')!=release.sha256 or metadata.get('state')!='runtime_installed':
        raise ValueError('identity_verified_runtime_required')
    unit=installer.read_file(UNIT_FILE)
    match=re.search(r'^Environment=JAVA_HOME=(/usr/lib/jvm/[A-Za-z0-9+_.-]+)$',unit,re.M)
    if not match:raise ValueError('identity_java_home_not_detected')
    database=installer.read_file(CONFIG_DIR/'runtime.env',private=True)
    password=re.fullmatch(r'KC_DB_PASSWORD=([0-9a-f]{64})\n',database)
    if not password:raise ValueError('identity_database_secret_invalid')
    bootstrap_file=CONFIG_DIR/'bootstrap.json'
    active=system.run(['systemctl','is-active','--quiet','modulinkr-keycloak.service'],check=False).returncode==0
    if system.path(bootstrap_file).exists():
        bootstrap=json.loads(installer.read_file(bootstrap_file,private=True))
        if bootstrap.get('client_id')!='modulinkr-bootstrap' or not re.fullmatch('[0-9a-f]{64}',bootstrap.get('secret','')):
            raise ValueError('identity_bootstrap_state_invalid')
    else:
        if active:raise ValueError('identity_active_bootstrap_state_missing')
        bootstrap={'client_id':'modulinkr-bootstrap','secret':secrets.token_hex(32),'state':'preparing'}
        installer.write_file(bootstrap_file,json.dumps(bootstrap,indent=2)+'\n')
    if bootstrap['state']=='preparing':
        if active:raise ValueError('identity_bootstrap_requires_stopped_service')
        print(json.dumps({'action':'identity_bootstrap_started'}),flush=True)
        system.run(['runuser','-u',SERVICE_USER,'--',str(RUNTIME_DIR/'current/bin/kc.sh'),
                    '--config-file='+str(CONFIG_DIR/'keycloak.conf'),'bootstrap-admin','service','--optimized',
                    '--client-id',bootstrap['client_id'],'--client-secret:env=KC_BOOTSTRAP_ADMIN_CLIENT_SECRET'],
                   environment={'JAVA_HOME':match[1],'JAVA_OPTS_KC_HEAP':'-Xms64m -Xmx256m',
                                'KC_DB_PASSWORD':password[1],'KC_BOOTSTRAP_ADMIN_CLIENT_SECRET':bootstrap['secret']})
        bootstrap['state']='created'
        installer.write_file(bootstrap_file,json.dumps(bootstrap,indent=2)+'\n',replace=True)
        print(json.dumps({'action':'identity_bootstrap_created','temporary_service_account':True}),flush=True)
    if not active:system.run(['systemctl','start','modulinkr-keycloak.service'])
    base='http://127.0.0.1:'+str(metadata['http_port'])
    health='http://127.0.0.1:'+str(metadata['management_port'])
    deadline=time.monotonic()+300
    last_report=0
    while True:
        try:
            result=request(health,'/health/ready')
            if result.get('status')=='UP':break
        except (OSError,ValueError):pass
        if time.monotonic()>=deadline:raise ValueError('identity_service_readiness_timeout')
        if time.monotonic()-last_report>=15:
            print(json.dumps({'action':'identity_waiting_for_readiness'}),flush=True);last_report=time.monotonic()
        time.sleep(1)
    response=request(base,'/realms/master/protocol/openid-connect/token','POST',
                     {'grant_type':'client_credentials','client_id':bootstrap['client_id'],'client_secret':bootstrap['secret']},form=True)
    token=response['access_token']
    realms=request(base,'/admin/realms',token=token)
    if not any(realm.get('realm')=='master' for realm in realms):raise ValueError('identity_admin_access_unavailable')
    report={'action':'identity_native_ready','version':release.version,'listeners':'loopback',
            'temporary_bootstrap_account':True,'modulinkr_authentication_integration':'pending'}
    if smoke:report['checks']=smoke_test(base,token,metadata['hostname'])
    system.run(['systemctl','enable','modulinkr-keycloak.service'])
    return report


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--smoke-test',action='store_true')
    args=parser.parse_args(argv)
    try:
        print(json.dumps(activate(smoke=args.smoke_test),sort_keys=True),flush=True)
        return 0
    except Exception as error:
        code=str(error) if isinstance(error,ValueError) else 'identity_activation_failed'
        print(json.dumps({'error':{'code':code,'type':type(error).__name__}}),file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
