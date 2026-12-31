"""Ejercita cuentas, permisos y recuperación con identidades sintéticas locales."""
from contextlib import contextmanager
import base64
from io import BytesIO
import json
from pathlib import Path
import re
import secrets
from aiosmtpd.controller import Controller
import tempfile
import threading
import time
from types import SimpleNamespace
import uuid

from PIL import Image
from server.api.user_history import latest_access
from server.api.user_management import UserManagement
from server.api.user_store import UserStore
from server.api.user_provider import KeycloakManagement, ManagementSettings
from server.api.errors import ApiError
from server.keycloak.management import configure
from server.keycloak.realm import OWNER_ATTRIBUTE
from server.keycloak.security_events import DEFAULT_RETENTION_SECONDS, EVENT_TYPES
from .email_validation import NativeMailChecks, verify_contact, verify_invitation, verify_password_resets
from .run_validation import prepare_realm, GatewayAdapter, require, totp, port


class MailSink:
    def __init__(self): self.messages=[]
    async def handle_DATA(self,server,session,envelope):
        self.messages.append((list(envelope.rcpt_tos), envelope.content))
        return '250 OK'


@contextmanager
def mailbox():
    handler=MailSink(); selected=port()
    server=Controller(handler,hostname='127.0.0.1',port=selected)
    server.start()
    try: yield SimpleNamespace(messages=handler.messages,port=selected)
    finally: server.stop()


def validate(base, api, certificate, browser=False, browser_port=None):
    realm, identity, admin_id, username, initial, client, client_secret, callback, recovery_id = prepare_realm(api,browser_port)
    issuer = base+'/realms/'+realm
    adapters = []
    checks = []
    provider = None
    def checked(name):
        checks.append(name); print(json.dumps({'check':name,'result':'passed'}),flush=True)
    class DiagnosticAdapter(GatewayAdapter):
        def consume(self,response):
            if response.status_code >= 400:
                try:
                    data=response.json()
                    code=data.get('error','')
                    if isinstance(code,str) and re.fullmatch('[a-z_]{1,80}',code):
                        print(json.dumps({'probe':'native_recovery_error','path':response.request.url.path,'error':code}),flush=True)
                except ValueError: pass
            return super().consume(response)
    def adapter():
        value = DiagnosticAdapter(issuer,client,client_secret,callback,ca_certificate=certificate)
        def diagnostic(response):
            if response.status_code >= 400:
                response.read()
                try:
                    error=response.json().get('error','')
                    code=error if isinstance(error,str) and re.fullmatch(r'[A-Za-z][A-Za-z _.:()-]{0,159}',error) else 'unclassified_'+type(error).__name__
                except ValueError: code='not_json'
                print(json.dumps({'probe':'native_response_error','status':response.status_code,'path':response.request.url.path,'query_keys':sorted(response.request.url.params.keys()),'code':code}),flush=True)
        value.http.event_hooks['response']=[diagnostic]
        adapters.append(value); return value
    def rejected(code, operation):
        try: operation()
        except ApiError as error: require(error.detail==code,'expected_'+code+'_received_'+str(error.detail))
        else: raise ValueError('prototype_check_failed:expected_'+code)
    password = secrets.token_urlsafe(24)
    codes = []
    encoded = None
    def complete(value, state, new_password=password, otp_secret=None):
        nonlocal encoded, codes
        for _ in range(12):
            print(json.dumps({'probe':'native_step','action':value.requested_action or ('email' if value.recovery else 'login'),'step':state['step'],'error_codes':[e['code'] for e in state.get('errors',[]) if re.fullmatch(r'[A-Za-z][A-Za-z_]{0,80}',e.get('code',''))]}),flush=True)
            if state['step'] in ('authenticated','recovery_complete'): return state
            if state['step']=='update_password': state=value.submit({'password-new':new_password,'password-confirm':new_password})
            elif state['step']=='configure_totp':
                encoded=state['totp_secret_encoded']; state=value.submit({'totp':totp(encoded),'userLabel':'Synthetic device '+secrets.token_hex(4)})
            elif state['step']=='configure_recovery_codes':
                codes=list(state['recovery_codes']); state=value.submit({'confirm':True})
            elif state['step']=='otp':
                state=value.submit({'otp':totp(otp_secret,offset=1)}) if otp_secret else value.submit({'try_another_way':True})
            elif state['step']=='select_factor':
                option=next(f for f in state['factors'] if 'recovery' in f['label'].lower()); state=value.submit({'factor':option['id']})
            elif state['step']=='recovery_code': state=value.submit({'recovery_code':codes.pop(0)})
            elif state['step']=='confirm_action': state=value.submit({'confirm':True})
            else: raise ValueError('prototype_check_failed:management_step_'+state['step'])
        raise ValueError('prototype_check_failed:management_action_limit')
    try:
        installation = secrets.token_hex(16)
        identity.call('','PUT',{'attributes':{OWNER_ATTRIBUTE:installation}},(204,))
        registered=identity.call('/clients?clientId='+client)[0]
        identity.call('/clients/'+registered['id'],'PUT',{'attributes':dict(registered['attributes'],**{OWNER_ATTRIBUTE:installation})},(204,))
        binding={client:{'deployment_id':'123456abcdef','origin':callback.removesuffix('/auth/callback')}}
        previous_event_settings = identity.call('/events/config')
        admin_secret=configure(identity,{'installation_id':installation},binding)
        event_settings = identity.call('/events/config')
        require(event_settings['eventsEnabled'] and set(event_settings['enabledEventTypes']) == set(EVENT_TYPES)
                and event_settings['eventsExpiration'] == DEFAULT_RETENTION_SECONDS, 'native_event_capture_scope')
        require(all(event_settings.get(key) == previous_event_settings.get(key) for key in
                    ('eventsListeners', 'adminEventsEnabled', 'adminEventsDetailsEnabled')), 'native_event_settings_preserved')
        identity.configure_flows(create=False)
        checked('management_preparer_roles_audience_and_factor_flow')
        first=adapter(); first.start(); complete(first,first.submit({'username':username,'password':initial}))
        principal=SimpleNamespace(deployment_id='123456abcdef',purpose='gateway_api')
        with tempfile.TemporaryDirectory(prefix='modulinkr-user-store-') as temporary, mailbox() as mail:
            provider=KeycloakManagement(ManagementSettings(issuer,base,'modulinkr-management',admin_secret,binding,str(Path(temporary)/'users.sqlite'),str(certificate)))
            management=UserManagement(provider,UserStore(provider.settings.store_path))
            token=first.tokens['access_token']
            snapshot=management.read(token,principal,True)
            require(snapshot['canManage'] and len(snapshot['permissions'])==11,'admin_permissions')
            require(snapshot['policy']['emailDelivery']=='unavailable','smtp_absent')
            checked('verified_human_token_and_administrator_directory')
            minimal=management.access(token,principal)
            require(minimal['permissions']==snapshot['permissions'] and minimal['canManage'],'minimal_access_preserves_authority')
            require(set(minimal)=={'revision','canManage','permissions','policy'},'minimal_access_has_no_account_details')
            rejected('user_identity_invalid',lambda: management.access(token,SimpleNamespace(deployment_id='fedcba654321',purpose='gateway_api')))
            checked('minimal_access_preserves_authority_without_account_details')
            rejected('user_identity_invalid',lambda: management.read(token,SimpleNamespace(deployment_id='fedcba654321',purpose='gateway_api')))
            checked('cross_deployment_token_rejected')
            def mutate(operation,data,subject=None):
                return management.mutate(token,principal,operation,dict(revision=management.store_revision() if hasattr(management,'store_revision') else management.read(token,principal)['revision'],data=data,requestId=str(uuid.uuid4())),subject)
            rejected('user_self_disable_forbidden',lambda:mutate('state',{'enabled':False},admin_id))
            rejected('user_last_administrator',lambda:mutate('edit',{'username':username,'name':'Synthetic administrator','email':'admin@example.invalid','mobile':'+34612345678','photo':'','profileId':'viewer','overrides':{},'factorRequirement':'inherit'},admin_id))
            checked('self_disable_and_last_administrator_rejected')
            temporary_password=secrets.token_urlsafe(24)
            draft=dict(username='synthetic-viewer',name='Synthetic user',email='viewer@example.invalid',mobile='+34612345678',photo='',profileId='viewer',overrides={'firmware.install':'allow'},factorRequirement='inherit',delivery='manual',password=temporary_password)
            snapshot=mutate('create',draft)
            viewer=next(u for u in snapshot['accounts'] if u['username']==draft['username'])
            require(viewer['passwordChangeRequired'],'temporary_password_pending')
            def viewer_events(action):
                state, rows = latest_access(provider, client, 100)
                require(state == 'available', 'native_event_projection_available')
                return {row['id'] for row in rows if row['action'] == action and row['actor_id'] == viewer['id']}

            second=adapter(); second.start(); viewer_password=secrets.token_urlsafe(24)
            require(not viewer_events('login_error') and not viewer_events('login'), 'native_event_new_account')
            invalid = second.submit({'username': draft['username'], 'password': secrets.token_urlsafe(24)})
            require(invalid['step'] == 'credentials' and invalid['errors'] and second.tokens is None,
                    'native_event_invalid_password_rejected')
            require(len(viewer_events('login_error')) == 1, 'native_event_login_error_recorded')
            complete(second,second.submit({'username':draft['username'],'password':temporary_password}),viewer_password)
            require(viewer_events('login'), 'native_event_login_after_error_recorded')
            checked('native_gateway_history_login_error_then_login')
            require(provider.call('/events/config')['eventsEnabled'], 'native_event_config_read')
            protected = provider.http.put('/admin/realms/' + realm + '/events/config', json=event_settings,
                                          headers={'Authorization': 'Bearer ' + provider.access_token()})
            require(protected.status_code == 403, 'native_event_config_write_forbidden')
            for subject in (admin_id, viewer['id']):
                events = provider.call('/events', params={'client': client, 'type': 'LOGIN', 'user': subject, 'max': 10})
                require(events and all(row['type'] == 'LOGIN' and row['userId'] == subject
                                       and row['clientId'] == client for row in events), 'native_event_read_scope')
            require(not provider.call('/events', params={'client': 'account-console', 'type': 'LOGIN',
                                                         'user': viewer['id'], 'max': 1}), 'native_event_other_client')
            checked('native_event_reader_scoped_login_history_and_config_write_forbidden')
            viewer_token=second.tokens['access_token']
            access=management.read(viewer_token,principal)
            require(set(access['permissions'])=={'readings.view','firmware.install'} and not access['canManage'],'viewer_effective_permissions')
            require(management.access(viewer_token,principal)['permissions']==access['permissions'],'minimal_viewer_permissions')
            rejected('user_administration_required',lambda: management.read(viewer_token,principal,True))
            rejected('user_request_invalid',lambda: management.mutate(viewer_token,principal,'account',dict(revision=access['revision'],data={'email':'v@example.invalid','mobile':'+34612345678','profileId':'administrator'})))
            checked('manual_enrollment_and_permission_exception_without_escalation')
            image=BytesIO(); Image.new('RGB',(8,8),'blue').save(image,format='PNG')
            photo='data:image/png;base64,'+base64.b64encode(image.getvalue()).decode()
            own=management.mutate(viewer_token,principal,'account',dict(revision=access['revision'],data={'name':'Updated contact','email':'new@example.invalid','mobile':'+34612345678','photo':photo}))
            require(own['accounts'][0]['name']=='Updated contact','own_contact_persisted')
            require(management.photo(viewer_token,principal,viewer['id'])['photo'].startswith('data:image/png;base64,'),'photo_persisted')
            rejected('user_administration_required',lambda:management.photo(viewer_token,principal,admin_id))
            checked('own_contacts_photo_persistence_and_photo_authorization')
            preferences=management.mutate(viewer_token,principal,'preferences',dict(revision=own['revision'],data={'theme':'dark','timezone':'Europe/Madrid'}))
            require(preferences['accounts'][0]['preferences']['theme']=='dark','preferences_persisted')
            rejected('user_revision_conflict',lambda: management.mutate(viewer_token,principal,'preferences',dict(revision=own['revision'],data={'theme':'light','timezone':'UTC'})))
            checked('preferences_and_stale_revision_rejected')
            previous_credentials = viewer_events('update_credential')
            native=adapter(); native.start(action='UPDATE_PASSWORD',reauthenticate=True)
            new_password=secrets.token_urlsafe(24)
            complete(native,native.submit({'username':draft['username'],'password':viewer_password}),new_password)
            require(native.claims['sub']==viewer['id'],'own_password_subject')
            require(viewer_events('update_credential') - previous_credentials, 'native_event_password_change_recorded')
            checked('native_gateway_history_update_credential_after_password_change')
            checked('native_own_password_change')
            mutate('sessions',{},viewer['id'])
            rejected('user_session_revoked',lambda: management.read(viewer_token,principal))
            rejected('user_session_revoked',lambda: management.access(viewer_token,principal))
            checked('central_session_revocation')
            identity.call('','PUT',{'smtpServer':{'host':'127.0.0.1','port':str(mail.port),'from':'test@example.invalid','auth':'false','ssl':'false','starttls':'false'}},(204,))
            native_mail=NativeMailChecks(mail,adapter,binding[client]['origin'])
            contact=adapter(); contact.start()
            state=contact.submit({'username':draft['username'],'password':new_password})
            require(state['step']=='authenticated','contact_owner_authenticated')
            address=verify_contact(native_mail,management,principal,identity,contact,viewer['id'],client)
            checked('email_verification_is_address_bound_single_use_and_preserves_credentials')
            verify_invitation(native_mail,mutate,identity,adapter,draft)
            checked('email_invitation_verifies_recipient_and_sets_initial_password')
            action_token,snapshot=native_mail.receive(address,lambda:mutate('password',{'delivery':'email'},viewer['id']))
            require(next(u for u in snapshot['accounts'] if u['id']==viewer['id'])['resetEmailStatus']=='sent','native_smtp_delivery')
            checked('native_smtp_email_gateway_link')
            recovered_password=native_mail.set_password(action_token,'password_reset')
            checked('native_smtp_gateway_recovery_and_one_time_token')
            admin_codes=list(codes)
            factor=adapter(); factor.start(action='CONFIGURE_TOTP',reauthenticate=True)
            complete(factor,factor.submit({'username':draft['username'],'password':recovered_password}),recovered_password)
            def security_receipt(value,action,previous):
                return management.mutate(value.tokens['access_token'],principal,'security',{'revision':management.read(value.tokens['access_token'],principal)['revision'],'data':{'action':action,'previousOtp':previous}})
            security_receipt(factor,'setup',[])
            old_otp=[c['id'] for c in provider.credentials(viewer['id']) if c['type']=='otp']
            codes_action=adapter(); codes_action.start(action='CONFIGURE_RECOVERY_AUTHN_CODES',reauthenticate=True)
            complete(codes_action,codes_action.submit({'username':draft['username'],'password':recovered_password}),recovered_password,otp_secret=encoded)
            security_receipt(codes_action,'codes',old_otp)
            replacement=adapter(); replacement.start(action='CONFIGURE_TOTP',reauthenticate=True)
            complete(replacement,replacement.submit({'username':draft['username'],'password':recovered_password}),recovered_password)
            security_receipt(replacement,'setup',old_otp)
            current_otp=[c['id'] for c in provider.credentials(viewer['id']) if c['type']=='otp']
            require(len(current_otp)==1 and current_otp!=old_otp,'factor_replaced_only_after_enrollment')
            removal=adapter(); removal.start(reauthenticate=True)
            complete(removal,removal.submit({'username':draft['username'],'password':recovered_password}),recovered_password)
            security_receipt(removal,'remove',current_otp)
            require(not any(c['type'] in ('otp','recovery-authn-codes') for c in provider.credentials(viewer['id'])),'optional_factor_removal')
            codes=admin_codes
            checked('native_own_factor_enrollment_codes_replacement_and_removal')
            actual=next(u for u in management.read(token,principal,True)['accounts'] if u['id']==viewer['id'])
            values={key:actual[key] for key in ('username','name','email','mobile','photo','profileId','overrides','factorRequirement')}
            values['factorRequirement']='required'
            mutate('edit',values,viewer['id'])
            enforced=adapter();enforced.start()
            next_step=enforced.submit({'username':draft['username'],'password':recovered_password})
            require(next_step['step']=='configure_totp','user_factor_enforced')
            complete(enforced,next_step,recovered_password)
            rejected('user_factor_required',lambda:security_receipt(enforced,'remove',[c['id'] for c in provider.credentials(viewer['id']) if c['type']=='otp']))
            checked('required_factor_enforced_and_removal_rejected')
            profile_snapshot=mutate('profile_create',dict(label='Firmware technicians',administrator=False,permissions=['readings.view','firmware.install'],twoFactorRequired=False))
            created_profile=next(p for p in profile_snapshot['profiles'] if p['label']=='Firmware technicians')
            mutate('profile_delete',{},created_profile['id'])
            checked('custom_profile_creation_and_unassigned_deletion')
            verify_password_resets(native_mail,mutate,management,principal,client,provider,actual,encoded,adapter)
            checked('admin_and_public_email_password_reset_preserve_enrolled_totp')
            mutate('password',{'delivery':'manual','password':secrets.token_urlsafe(24)},viewer['id'])
            checked('administrator_temporary_password_reset')
            if browser:
                from .browser_management import serve
                from identity_session import IdentitySettings
                serve(management,principal,first,IdentitySettings(issuer,client,client_secret,callback.removesuffix('/auth/callback'),ca_certificate=str(certificate)),certificate)
            return {'checks':checks,'bank_modified':False,'keycloak_version':'26.8.1','smtp_scope':'local_sink'}
    finally:
        if provider: provider.close()
        for item in adapters: item.close()
        if not browser:
            api.call('/admin/realms/'+realm,'DELETE',expected=(204,))
