"""Prepara el ámbito y el administrador inicial sin publicar el acceso de usuarios."""
from __future__ import annotations

import argparse
from copy import deepcopy
import getpass
import json
import re
import secrets
import sys
import time
from urllib.parse import quote, urlencode
import warnings

from .activate import request
from .artifacts import pinned_release
from .installation import CONFIG_DIR, STATE_DIR, Installer, System


REALM = 'modulinkr'
ADMIN_ROLE = 'modulinkr-admin'
USER_ROLE = 'modulinkr-user'
FACTOR_ROLE = 'modulinkr-2fa-required'
MANAGED_ATTRIBUTE = 'modulinkr.user_management'
RECOVERY_CLIENT = 'modulinkr-recovery'
RECOVERY_ROLES = ('manage-users', 'view-users')
STATE_FILE = STATE_DIR / 'realm.json'
RECOVERY_FILE = CONFIG_DIR / 'recovery.json'
OWNER_ATTRIBUTE = 'modulinkr.identity.installation_id'
BROWSER_FLOW = 'modulinkr-browser'
FORMS_FLOW = 'modulinkr-forms'
FACTOR_FLOW = 'modulinkr-second-factor'
SETUP_FLOW = 'modulinkr-admin-factor-setup'
DIRECT_FLOW = 'modulinkr-direct-denied'
INITIAL_ACTIONS = ('UPDATE_PASSWORD', 'CONFIGURE_TOTP', 'CONFIGURE_RECOVERY_AUTHN_CODES')


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        raise ValueError('identity_identifier_invalid')
    return quote(value, safe='')


def administrator_name(value):
    if not re.fullmatch(r'[a-z][a-z0-9._-]{0,63}', value) or value.startswith('service-account-'):
        raise ValueError('identity_administrator_username_invalid')
    return value


def temporary_password():
    if not sys.stdin.isatty():
        raise ValueError('identity_interactive_terminal_required')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        password = getpass.getpass('Temporary administrator password: ')
        confirmation = getpass.getpass('Confirm temporary password: ')
    if not password or password != confirmation:
        raise ValueError('identity_password_empty_or_confirmation_mismatch')
    return password


def optional_profile(profile):
    result = deepcopy(profile)
    attributes = {item['name']: item for item in result['attributes']}
    if not {'username', 'email', 'firstName', 'lastName'}.issubset(attributes):
        raise ValueError('identity_user_profile_unsupported')
    for name in ('email', 'firstName', 'lastName'):
        attributes[name].pop('required', None)
    return result


def flow_definitions(factor_role=ADMIN_ROLE):
    # La alternativa configurada se evalúa antes de exigir el alta de TOTP al administrador.
    return {
        BROWSER_FLOW: [('auth-cookie', 'ALTERNATIVE', None),
                       (FORMS_FLOW, 'ALTERNATIVE', None)],
        FORMS_FLOW: [('auth-username-password-form', 'REQUIRED', None),
                     (FACTOR_FLOW, 'CONDITIONAL', None), (SETUP_FLOW, 'CONDITIONAL', None)],
        FACTOR_FLOW: [('conditional-user-configured', 'REQUIRED', None),
                      ('auth-otp-form', 'ALTERNATIVE', None),
                      ('auth-recovery-authn-code-form', 'ALTERNATIVE', None)],
        SETUP_FLOW: [('conditional-user-role', 'REQUIRED', {'condUserRole': factor_role, 'negate': 'false'}),
                     ('conditional-sub-flow-executed', 'REQUIRED',
                      {'flow_to_check': FACTOR_FLOW, 'check_result': 'not-executed'}),
                     ('auth-otp-form', 'REQUIRED', None)],
        DIRECT_FLOW: [('deny-access-authenticator', 'REQUIRED', None)],
    }


class LocalIdentity:
    def __init__(self, system=None):
        self.system = system or System()
        self.system.require_root()
        self.installer = Installer(self.system)
        release = pinned_release()
        metadata = self.read(STATE_DIR / 'install.json')
        if (metadata.get('version') != release.version or metadata.get('archive_sha256') != release.sha256
                or metadata.get('state') != 'runtime_installed'):
            raise ValueError('identity_verified_runtime_required')
        port = metadata.get('http_port')
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError('identity_port_invalid')
        self.base = 'http://127.0.0.1:' + str(port)
        self.metadata = metadata
        self._require_active_service()
        self.realm_path = '/admin/realms/' + REALM
        self.token = None
        self.token_deadline = 0
        self.authentication = None

    def _require_active_service(self):
        if self.system.run(['systemctl', 'is-active', '--quiet', 'modulinkr-keycloak.service'], check=False).returncode:
            raise ValueError('identity_active_service_required')

    def read(self, path):
        return json.loads(self.installer.read_file(path, private=True))

    def write(self, path, value):
        self.installer.write_file(path, json.dumps(value, indent=2) + '\n', replace=True)

    def connect(self, realm, client, secret):
        self.authentication = (realm, client, secret)
        self.token_deadline = 0

    def call(self, path='', method='GET', data=None, expected=(200,)):
        if time.monotonic() >= self.token_deadline:
            realm, client, secret = self.authentication
            response = request(self.base, '/realms/' + realm + '/protocol/openid-connect/token', 'POST',
                               {'grant_type': 'client_credentials', 'client_id': client, 'client_secret': secret}, form=True)
            self.token = response['access_token']
            self.token_deadline = time.monotonic() + max(0, int(response['expires_in']) - 5)
        return request(self.base, self.realm_path + path, method, data, self.token, expected=expected)

    def bootstrap(self):
        bootstrap = self.read(CONFIG_DIR / 'bootstrap.json')
        if (bootstrap.get('state') != 'created' or bootstrap.get('client_id') != 'modulinkr-bootstrap'
                or not re.fullmatch(r'[0-9a-f]{64}', bootstrap.get('secret', ''))):
            raise ValueError('identity_bootstrap_state_invalid')
        self.connect('master', bootstrap['client_id'], bootstrap['secret'])

    def state(self):
        state = self.read(STATE_FILE)
        if (state.get('schema_version') != 1 or state.get('realm') != REALM
                or state.get('state') not in ('preparing', 'ready')
                or not re.fullmatch(r'[0-9a-f]{32}', state.get('installation_id', ''))):
            raise ValueError('identity_realm_state_invalid')
        administrator_name(state['admin_username'])
        return state

    def owned_realm(self, state):
        realm = self.call(expected=(200, 404))
        if realm is not None and (realm.get('realm') != REALM
                or realm.get('attributes', {}).get(OWNER_ATTRIBUTE) != state['installation_id']
                or (state.get('realm_id') and realm.get('id') != state['realm_id'])):
            raise ValueError('identity_unmanaged_realm_exists')
        return realm

    def find_user(self, username):
        users = self.call('/users?' + urlencode({'username': username, 'exact': 'true'}))
        if len(users) > 1:
            raise ValueError('identity_administrator_ambiguous')
        return users[0] if users else None

    def client(self, name):
        clients = self.call('/clients?' + urlencode({'clientId': name}))
        matches = [item for item in clients if item.get('clientId') == name]
        if len(matches) != 1:
            raise ValueError('identity_client_missing_or_ambiguous')
        return matches[0]

    def executions(self, alias):
        result = {}
        rows = self.call('/authentication/flows/' + alias + '/executions')
        for row in rows:
            if row['level'] != 0:
                continue
            detail = self.call('/authentication/executions/' + identifier(row['id']))
            key = detail.get('flowId') if detail.get('authenticatorFlow') else detail.get('authenticator')
            if key in result:
                raise ValueError('identity_authentication_execution_duplicated')
            result[key] = detail
        return result

    def configure_flows(self, create):
        managed = self.call().get('attributes', {}).get(MANAGED_ATTRIBUTE) == 'true'
        definitions = flow_definitions(FACTOR_ROLE if managed else ADMIN_ROLE)
        flows = {item['alias']: item for item in self.call('/authentication/flows')}
        for alias in (BROWSER_FLOW, DIRECT_FLOW):
            if alias not in flows and create:
                self.call('/authentication/flows', 'POST',
                          {'alias': alias, 'providerId': 'basic-flow', 'topLevel': True, 'builtIn': False}, (201,))
        flows = {item['alias']: item for item in self.call('/authentication/flows')}
        for alias, executions in definitions.items():
            flow = flows.get(alias, {})
            if (flow.get('providerId') != 'basic-flow' or flow.get('builtIn') is not False
                    or flow.get('topLevel') != (alias in (BROWSER_FLOW, DIRECT_FLOW))):
                raise ValueError('identity_authentication_flow_changed')
            existing = self.executions(alias)
            children = {}
            expected_providers = {provider for provider, _, _ in executions}
            for key, detail in existing.items():
                if detail.get('authenticatorFlow'):
                    child = self.call('/authentication/flows/' + identifier(detail['flowId']))
                    children[child['alias']] = child
                    provider = child['alias']
                else:
                    provider = key
                if provider not in expected_providers:
                    raise ValueError('identity_authentication_execution_unmanaged')
            for index, (provider, requirement, config) in enumerate(executions, 1):
                nested = provider in definitions
                if nested:
                    child = children.get(provider)
                    if child is None and create:
                        self.call('/authentication/flows/' + alias + '/executions/flow', 'POST',
                                  {'alias': provider, 'type': 'basic-flow', 'provider': 'basic-flow',
                                   'priority': index * 10}, (201,))
                        existing = self.executions(alias)
                        for detail in existing.values():
                            if detail.get('authenticatorFlow'):
                                found = self.call('/authentication/flows/' + identifier(detail['flowId']))
                                if found['alias'] == provider:
                                    child = found
                    if child is None:
                        raise ValueError('identity_authentication_subflow_missing')
                    flows[provider] = child
                key = flows[provider]['id'] if nested else provider
                desired = {'parentFlow': flow['id'], 'authenticatorFlow': nested, 'requirement': requirement,
                           'priority': index * 10, 'flowId' if nested else 'authenticator': key}
                detail = existing.get(key)
                if detail is None and create:
                    self.call('/authentication/executions', 'POST', desired, (201,))
                    detail = self.executions(alias).get(key)
                if nested and detail and detail.get('requirement') == 'DISABLED' and create:
                    self.call('/authentication/flows/' + alias + '/executions', 'PUT',
                              {'id': detail['id'], 'requirement': requirement, 'priority': index * 10}, (204,))
                    detail = self.call('/authentication/executions/' + identifier(detail['id']))
                if detail is None or any(detail.get(name) != value for name, value in desired.items()):
                    raise ValueError('identity_authentication_execution_changed')
                config_id = detail.get('authenticatorConfig')
                if config is not None and not config_id and create:
                    self.call('/authentication/executions/' + identifier(detail['id']) + '/config', 'POST',
                              {'alias': alias + '-' + str(index), 'config': config}, (201,))
                    config_id = self.call('/authentication/executions/' + identifier(detail['id']))['authenticatorConfig']
                actual = self.call('/authentication/config/' + identifier(config_id))['config'] if config_id else None
                if actual != config:
                    raise ValueError('identity_authenticator_configuration_changed')

    def prepare_profile(self):
        profile = self.call('/users/profile')
        desired = optional_profile(profile)
        if desired != profile:
            self.call('/users/profile', 'PUT', desired)
        actions = {item['alias']: item for item in self.call('/authentication/required-actions')}
        for priority, alias in enumerate(INITIAL_ACTIONS, 10):
            if alias not in actions:
                raise ValueError('identity_required_action_unavailable')
            desired = dict(actions[alias], enabled=True, defaultAction=False, priority=priority)
            self.call('/authentication/required-actions/' + alias, 'PUT', desired, (204,))

    def prepare_recovery(self, state):
        clients = self.call('/clients?' + urlencode({'clientId': RECOVERY_CLIENT}))
        if self.system.path(RECOVERY_FILE).exists():
            recovery = self.recovery_secret(state)
        else:
            if clients:
                raise ValueError('identity_recovery_secret_missing')
            recovery = {'realm': REALM, 'client_id': RECOVERY_CLIENT,
                        'installation_id': state['installation_id'], 'secret': secrets.token_hex(32)}
            self.write(RECOVERY_FILE, recovery)
        if not clients:
            self.call('/clients', 'POST', {
                'clientId': RECOVERY_CLIENT, 'protocol': 'openid-connect', 'enabled': True,
                'publicClient': False, 'clientAuthenticatorType': 'client-secret', 'secret': recovery['secret'],
                'serviceAccountsEnabled': True, 'standardFlowEnabled': False, 'implicitFlowEnabled': False,
                'directAccessGrantsEnabled': False, 'fullScopeAllowed': False,
                'defaultClientScopes': ['roles'], 'optionalClientScopes': [],
            }, (201,))
        client = self.client(RECOVERY_CLIENT)
        self.check_recovery_client(client)
        client_path = '/clients/' + identifier(client['id'])
        manager = self.client('realm-management')
        manager_id = identifier(manager['id'])
        roles = [self.call('/clients/' + manager_id + '/roles/' + role) for role in RECOVERY_ROLES]
        account = self.call(client_path + '/service-account-user')
        mappings = '/users/' + identifier(account['id']) + '/role-mappings/clients/' + manager_id
        self.call(mappings, 'POST', roles, (204,))
        self.call(client_path + '/scope-mappings/clients/' + manager_id, 'POST', roles, (204,))

    def check_recovery_client(self, client):
        desired = {'protocol': 'openid-connect', 'enabled': True, 'publicClient': False,
                   'clientAuthenticatorType': 'client-secret', 'serviceAccountsEnabled': True,
                   'standardFlowEnabled': False, 'implicitFlowEnabled': False,
                   'directAccessGrantsEnabled': False, 'fullScopeAllowed': False}
        if any(client.get(key) != value for key, value in desired.items()):
            raise ValueError('identity_recovery_client_changed')

    def check_recovery_access(self, state):
        recovery = self.recovery_secret(state)
        client = self.client(RECOVERY_CLIENT)
        self.check_recovery_client(client)
        client_path = '/clients/' + identifier(client['id'])
        account = self.call(client_path + '/service-account-user')
        mappings = self.call('/users/' + identifier(account['id']) + '/role-mappings')
        client_mappings = mappings.get('clientMappings', {})
        if (set(client_mappings) != {'realm-management'}
                or {item['name'] for item in client_mappings['realm-management']['mappings']} != set(RECOVERY_ROLES)):
            raise ValueError('identity_recovery_roles_changed')
        scopes = self.call(client_path + '/scope-mappings')
        if (scopes.get('realmMappings') or set(scopes.get('clientMappings', {})) != {'realm-management'}
                or {item['name'] for item in scopes['clientMappings']['realm-management']['mappings']} != set(RECOVERY_ROLES)):
            raise ValueError('identity_recovery_scope_changed')
        recovery_api = type(self)(self.system)
        recovery_api.connect(REALM, RECOVERY_CLIENT, recovery['secret'])
        found = recovery_api.find_user(state['admin_username'])
        if not found or found['id'] != state['admin_user_id']:
            raise ValueError('identity_recovery_access_unavailable')
        request(self.base, '/admin/realms/master', token=recovery_api.token, expected=(403,))

    def recovery_secret(self, state):
        recovery = self.read(RECOVERY_FILE)
        if (recovery.get('realm') != REALM or recovery.get('client_id') != RECOVERY_CLIENT
                or recovery.get('installation_id') != state['installation_id']
                or not re.fullmatch(r'[0-9a-f]{64}', recovery.get('secret', ''))):
            raise ValueError('identity_recovery_state_invalid')
        return recovery

    def check_administrator(self, state, *, managed=False):
        user = self.find_user(state['admin_username'])
        if (not user or not user.get('enabled') or user.get('serviceAccountClientId')
                or user.get('id') != state.get('admin_user_id')):
            raise ValueError('identity_initial_administrator_changed')
        path = '/users/' + identifier(user['id'])
        mappings = self.call(path + '/role-mappings')
        role = self.call('/roles/' + ADMIN_ROLE)
        if (ADMIN_ROLE not in {role['name'] for role in mappings.get('realmMappings', [])}
                or any(item.get('mappings') for item in mappings.get('clientMappings', {}).values())
                or role.get('composite') is not managed):
            raise ValueError('identity_administrator_roles_changed')
        if managed:
            children = self.call('/roles/' + ADMIN_ROLE + '/composites')
            if ({item['name'] for item in children} != {USER_ROLE, FACTOR_ROLE}
                    or any(item.get('clientRole') is not False or item.get('composite') is not False
                           for item in children)):
                raise ValueError('identity_administrator_roles_changed')
        return user

    def verify(self, state):
        realm = self.owned_realm(state)
        desired = {'enabled': True, 'registrationAllowed': False, 'resetPasswordAllowed': False,
                   'verifyEmail': False, 'loginWithEmailAllowed': False, 'sslRequired': 'external',
                   'browserFlow': BROWSER_FLOW, 'directGrantFlow': DIRECT_FLOW}
        managed = bool(realm and realm.get('attributes', {}).get(MANAGED_ATTRIBUTE) == 'true')
        if not realm or any(realm.get(key) != value for key, value in desired.items()) or (realm.get('smtpServer') and not managed):
            raise ValueError('identity_realm_configuration_changed')
        self.configure_flows(create=False)
        profile = self.call('/users/profile')
        if optional_profile(profile) != profile:
            raise ValueError('identity_user_profile_changed')
        user = self.check_administrator(state, managed=managed)
        actions = {item['alias']: item for item in self.call('/authentication/required-actions')}
        if any(not actions.get(alias, {}).get('enabled') for alias in INITIAL_ACTIONS):
            raise ValueError('identity_required_action_unavailable')
        self.check_recovery_access(state)
        https_state = self.read(STATE_DIR / 'https.json') if self.system.path(STATE_DIR / 'https.json').exists() else {}
        https_configured = (https_state.get('schema_version') == 1 and https_state.get('state') == 'ready'
                            and https_state.get('host') == self.metadata['hostname'])
        return {'action': 'identity_realm_prepared', 'realm': REALM, 'admin_username': state['admin_username'],
                'required_actions': user.get('requiredActions', []), 'bootstrap_retained': True,
                'browser_validation': 'pending', 'modulinkr_authorization': 'pending',
                'https': 'configured' if https_configured else 'pending'}

    def provision(self, username=None, *, supplied_password=None, permanent_password=False):
        with self.installer.lock():
            self.bootstrap()
            if self.system.path(STATE_FILE).exists():
                state = self.state()
                if username and username != state['admin_username']:
                    raise ValueError('identity_initial_administrator_mismatch')
            else:
                if self.call(expected=(200, 404)) is not None:
                    raise ValueError('identity_unmanaged_realm_exists')
                username = administrator_name(username or input('Administrator username: ').strip())
                state = {'schema_version': 1, 'realm': REALM, 'admin_username': username,
                         'installation_id': secrets.token_hex(16), 'state': 'preparing'}
                self.write(STATE_FILE, state)
            if state['state'] == 'ready':
                return self.verify(state)
            realm = self.owned_realm(state)
            if realm is None:
                if state.get('realm_id'):
                    raise ValueError('identity_prepared_realm_missing')
                # La creación se envía al recurso padre; nunca se sustituye un ámbito existente.
                request(self.base, '/admin/realms', 'POST', {
                    'realm': REALM, 'enabled': False, 'registrationAllowed': False,
                    'resetPasswordAllowed': False, 'verifyEmail': False, 'loginWithEmailAllowed': False,
                    'sslRequired': 'external', 'internationalizationEnabled': True,
                    'supportedLocales': ['es'], 'defaultLocale': 'es',
                    'bruteForceProtected': True,
                    'attributes': {OWNER_ATTRIBUTE: state['installation_id']},
                }, self.token, expected=(201,))
                realm = self.owned_realm(state)
            elif realm.get('enabled'):
                self.call('', 'PUT', {'enabled': False}, (204,))
            state['realm_id'] = realm['id']
            self.write(STATE_FILE, state)
            self.prepare_profile()
            self.configure_flows(create=True)
            roles = self.call('/roles')
            if not any(role['name'] == ADMIN_ROLE for role in roles):
                self.call('/roles', 'POST', {'name': ADMIN_ROLE}, (201,))
            self.prepare_recovery(state)
            user = self.find_user(state['admin_username'])
            if user is None:
                if state.get('admin_user_id'):
                    raise ValueError('identity_initial_administrator_missing')
                if supplied_password is None:
                    email = input('Administrator email (optional, no SMTP): ').strip()
                    password = temporary_password()
                else:
                    if (not isinstance(supplied_password, str) or not 12 <= len(supplied_password) <= 256
                            or any(ord(character) < 32 for character in supplied_password)):
                        raise ValueError('identity_initial_administrator_password_invalid')
                    email, password = '', supplied_password
                permanent = permanent_password and supplied_password is not None
                actions = INITIAL_ACTIONS[1:] if permanent else INITIAL_ACTIONS
                payload = {'username': state['admin_username'], 'enabled': True, 'emailVerified': False,
                           'requiredActions': list(actions),
                           'credentials': [{'type': 'password', 'value': password, 'temporary': not permanent}]}
                if email:
                    payload['email'] = email
                self.call('/users', 'POST', payload, (201,))
                user = self.find_user(state['admin_username'])
            if not user or (state.get('admin_user_id') and state['admin_user_id'] != user['id']):
                raise ValueError('identity_initial_administrator_changed')
            state['admin_user_id'] = user['id']
            self.write(STATE_FILE, state)
            role = self.call('/roles/' + ADMIN_ROLE)
            self.call('/users/' + identifier(user['id']) + '/role-mappings/realm', 'POST', [role], (204,))
            self.check_administrator(state)
            self.configure_flows(create=False)
            self.call('', 'PUT', {'enabled': True, 'browserFlow': BROWSER_FLOW, 'directGrantFlow': DIRECT_FLOW}, (204,))
            try:
                report = self.verify(state)
            except Exception:
                self.call('', 'PUT', {'enabled': False}, (204,))
                raise
            state['state'] = 'ready'
            self.write(STATE_FILE, state)
            return report


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--admin-username')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(LocalIdentity().provision(args.admin_username), sort_keys=True), flush=True)
        return 0
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and re.fullmatch(r'identity_[a-z0-9_:]+', str(error)) else 'identity_realm_preparation_failed'
        print(json.dumps({'error': {'code': code, 'type': type(error).__name__}}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
