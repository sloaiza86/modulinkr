"""Prepara la administración de usuarios y su vínculo con el Gateway autenticado."""
import argparse
from contextlib import closing
import getpass
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
from urllib.parse import urlencode

from .realm import (ADMIN_ROLE, CONFIG_DIR, FACTOR_ROLE, MANAGED_ATTRIBUTE, OWNER_ATTRIBUTE,
                    SETUP_FLOW, USER_ROLE, LocalIdentity, identifier)
from .security_events import configure_event_capture, grant_event_reader

CLIENT = 'modulinkr-management'
CONFIGURATION = Path('/etc/modulinkr/user-management.json')


def read_configuration(identity, api_uid=None):
    if api_uid is None:
        api_uid = pwd.getpwnam('modulinkr-api').pw_uid
    descriptor = os.open(identity.system.path(CONFIGURATION), os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor) as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid not in (identity.system.owner,api_uid):
            raise ValueError('identity_management_configuration_permissions_invalid')
        value = json.load(handle)
    if identity.system.path(Path('/etc/modulinkr/viewer-address')).exists():
        from api.viewer_address import restore
        restore(value['issuer'], value['gateway_clients'])
    return value


def write_configuration(identity, value, account):
    destination = identity.system.path(CONFIGURATION)
    if destination.exists() or destination.is_symlink():
        read_configuration(identity,account.pw_uid)
    descriptor, temporary = tempfile.mkstemp(prefix='.identity-management-',dir=destination.parent)
    try:
        with os.fdopen(descriptor,'w') as handle:
            os.fchmod(handle.fileno(),0o600)
            os.fchown(handle.fileno(),account.pw_uid,account.pw_gid)
            json.dump(value,handle,indent=2);handle.write('\n')
            handle.flush();os.fsync(handle.fileno())
        os.replace(temporary,destination)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def gateway_definition(gateway, binding):
    result = dict(gateway)
    result['redirectUris'] = [binding['origin']+'/auth/callback',binding['origin']+'/auth/recovery/complete']
    mapper_names = {'modulinkr-management-audience','modulinkr-deployment'}
    result['protocolMappers'] = [m for m in gateway.get('protocolMappers',[]) if m['name'] not in mapper_names] + [
        {'name':'modulinkr-management-audience','protocol':'openid-connect','protocolMapper':'oidc-audience-mapper',
         'config':{'included.custom.audience':CLIENT,'access.token.claim':'true','id.token.claim':'false'}},
        {'name':'modulinkr-deployment','protocol':'openid-connect','protocolMapper':'oidc-hardcoded-claim-mapper',
         'config':{'claim.name':'modulinkr_deployment_id','claim.value':binding['deployment_id'],'jsonType.label':'String',
                   'access.token.claim':'true','id.token.claim':'false'}},
    ]
    return result


def configure(identity, state, gateway_clients):
    roles = {r['name'] for r in identity.call('/roles')}
    for role in (USER_ROLE, FACTOR_ROLE):
        if role not in roles:
            identity.call('/roles','POST',{'name':role},(201,))
    identity.call('/roles/'+ADMIN_ROLE+'/composites','POST',
                  [identity.call('/roles/'+name) for name in (USER_ROLE,FACTOR_ROLE)],(204,))
    execution = identity.executions(SETUP_FLOW)['conditional-user-role']
    config_id = identifier(execution['authenticatorConfig'])
    config = identity.call('/authentication/config/'+config_id)
    if config.get('config',{}).get('condUserRole') not in (ADMIN_ROLE,FACTOR_ROLE):
        raise ValueError('identity_authenticator_configuration_changed')
    config['config']['condUserRole'] = FACTOR_ROLE
    identity.call('/authentication/config/'+config_id,'PUT',config,(204,))
    profile = identity.call('/users/profile')
    if not any(a['name']=='phone_number' for a in profile['attributes']):
        profile['attributes'].append({'name':'phone_number','permissions':{'view':['admin','user'],'edit':['admin','user']},
                                      'validations':{'length':{'max':32}}})
        identity.call('/users/profile','PUT',profile)
    realm = identity.call()
    identity.call('', 'PUT', {'attributes':dict(realm.get('attributes',{}), **{MANAGED_ATTRIBUTE:'true'})},(204,))
    existing = identity.call('/clients?'+urlencode({'clientId':CLIENT}))
    definition = {'clientId':CLIENT,'protocol':'openid-connect','enabled':True,'publicClient':False,
                  'serviceAccountsEnabled':True,'standardFlowEnabled':False,'directAccessGrantsEnabled':False,
                  'implicitFlowEnabled':False,'fullScopeAllowed':False,'attributes':{OWNER_ATTRIBUTE:state['installation_id']}}
    if existing:
        client = identity.call('/clients/'+identifier(existing[0]['id']))
        if client.get('attributes',{}).get(OWNER_ATTRIBUTE) != state['installation_id']:
            raise ValueError('identity_unmanaged_management_client')
        identity.call('/clients/'+identifier(client['id']),'PUT',definition,(204,))
        secret = identity.call('/clients/'+identifier(client['id'])+'/client-secret')['value']
    else:
        secret = secrets.token_hex(32)
        identity.call('/clients','POST',dict(definition,secret=secret),(201,))
        client = identity.call('/clients?'+urlencode({'clientId':CLIENT}))[0]
    service = identity.call('/clients/'+identifier(client['id'])+'/service-account-user')
    realm_management = identity.client('realm-management')
    selected = [r for r in identity.call('/clients/'+realm_management['id']+'/roles')
                if r['name'] in ('manage-users','view-users','view-realm')]
    if len(selected)!=3:
        raise ValueError('identity_management_roles_missing')
    for route in ('/users/'+service['id']+'/role-mappings/clients/', '/clients/'+client['id']+'/scope-mappings/clients/'):
        identity.call(route+realm_management['id'],'POST',selected,(204,))
    grant_event_reader(identity, client, service, realm_management)
    configure_event_capture(identity, realm)
    for client_id, binding in gateway_clients.items():
        gateway = identity.client(client_id)
        gateway = identity.call('/clients/'+identifier(gateway['id']))
        if gateway.get('attributes',{}).get(OWNER_ATTRIBUTE)!=state['installation_id'] or gateway.get('serviceAccountsEnabled'):
            raise ValueError('identity_unmanaged_gateway_client')
        gateway = gateway_definition(gateway,binding)
        identity.call('/clients/'+gateway['id'],'PUT',gateway,(204,))
        identity.call('/clients/'+gateway['id']+'/scope-mappings/realm','POST',
                      [identity.call('/roles/'+name) for name in (ADMIN_ROLE,USER_ROLE,FACTOR_ROLE)],(204,))
    return secret


def prepare():
    identity = LocalIdentity()
    identity.bootstrap()
    state = identity.state()
    if identity.owned_realm(state) is None:
        raise ValueError('identity_owned_realm_required')
    registry = Path('/var/lib/modulinkr-api/identities.sqlite')
    with closing(sqlite3.connect('file:'+str(registry)+'?mode=ro',uri=True)) as conn, conn:
        deployments = conn.execute("SELECT DISTINCT deployment_id FROM certificates WHERE purpose='gateway_api' AND revoked_at IS NULL AND expires_at>strftime('%s','now')").fetchall()
    if len(deployments)!=1 or not re.fullmatch('[0-9a-f]{12}',deployments[0][0]):
        raise ValueError('identity_single_active_gateway_required')
    clients = {}
    for filename in sorted(identity.system.path(CONFIG_DIR/'gateways').glob('*.json')):
        value = identity.read(filename)
        clients[value['client_id']] = {'deployment_id':deployments[0][0], 'origin':value['public_origin']}
    if not clients:
        raise ValueError('identity_gateway_client_required')
    if identity.system.path(Path('/etc/modulinkr/viewer-address')).exists():
        from api.viewer_address import restore
        restore('https://' + identity.metadata['hostname'] + '/realms/modulinkr', clients)
    secret = configure(identity,state,clients)
    value = dict(issuer='https://'+identity.metadata['hostname']+'/realms/modulinkr', local_url=identity.base,
                 client_id=CLIENT,client_secret=secret,gateway_clients=clients)
    account = pwd.getpwnam('modulinkr-api')
    write_configuration(identity,value,account)
    return {'configuration':str(CONFIGURATION),'gateway_clients':sorted(clients),'state':'prepared'}


def smtp():
    if not sys.stdin.isatty():
        raise ValueError('identity_interactive_terminal_required')
    identity = LocalIdentity(); identity.bootstrap()
    realm = identity.owned_realm(identity.state())
    if realm is None:
        raise ValueError('identity_owned_realm_required')
    if realm.get('attributes',{}).get(MANAGED_ATTRIBUTE) != 'true':
        raise ValueError('identity_management_configuration_required')
    host = input('SMTP host: ').strip()
    port = input('SMTP port: ').strip()
    sender = input('Sender email: ').strip()
    mode = input('SMTP encryption (starttls/tls): ').strip()
    username = input('SMTP username (empty for no authentication): ').strip()
    if not host or not port.isdecimal() or not 1<=int(port)<=65535 or mode not in ('starttls','tls') or '@' not in sender:
        raise ValueError('identity_smtp_configuration_invalid')
    config = {'host':host,'port':port,'from':sender,'auth':'true' if username else 'false',
              'starttls':'true' if mode=='starttls' else 'false','ssl':'true' if mode=='tls' else 'false'}
    if username:
        config.update(user=username,password=getpass.getpass('SMTP password: '))
    identity.call('','PUT',{'smtpServer':config},(204,))
    return {'state':'smtp_configured','host':host,'port':int(port)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--smtp',action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(smtp() if args.smtp else prepare(),sort_keys=True))
    except (OSError,ValueError,KeyError,sqlite3.Error):
        raise SystemExit('identity_management_preparation_failed') from None
