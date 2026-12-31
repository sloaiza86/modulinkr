"""Comprueba preparación, reintentos y recuperación sin acceder al banco."""
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import warnings

from keycloak.artifacts import pinned_release
from keycloak.installation import CONFIG_DIR, STATE_DIR, System
from keycloak.realm import (
    ADMIN_ROLE, BROWSER_FLOW, DIRECT_FLOW, FACTOR_FLOW, FACTOR_ROLE, INITIAL_ACTIONS,
    MANAGED_ATTRIBUTE, OWNER_ATTRIBUTE, USER_ROLE,
    REALM, RECOVERY_CLIENT, RECOVERY_FILE, RECOVERY_ROLES, SETUP_FLOW, STATE_FILE,
    LocalIdentity, main, optional_profile, temporary_password,
)
from keycloak.recovery import recover


class TestSystem(System):
    def require_root(self):
        pass

    def run(self, arguments, **kwargs):
        return SimpleNamespace(returncode=0)


class IdentityAPI:
    def __init__(self):
        self.realm = None
        self.calls = []
        self.users = {}
        self.flows = {}
        self.executions = {}
        self.configs = {}
        self.roles = {}
        self.role_composites = {}
        self.clients = {'realm-management': {'id': 'manager', 'clientId': 'realm-management'}}
        self.scope_roles = []
        self.fail_after_user_creation = False
        self.fail_after_subflow_creation = False
        self.profile = {'attributes': [
            {'name': name, 'required': {'roles': ['user']}, 'validations': {'length': {'max': 255}},
             'permissions': {'view': ['user', 'admin'], 'edit': ['user', 'admin']}}
            for name in ('username', 'email', 'firstName', 'lastName')], 'unmanagedAttributePolicy': 'DISABLED'}
        self.actions = {alias: {'alias': alias, 'providerId': alias, 'enabled': True, 'priority': index}
                        for index, alias in enumerate(INITIAL_ACTIONS)}

    def __call__(self, base, path, method='GET', data=None, token=None, form=False, expected=(200,)):
        self.calls.append((path, method, deepcopy(data), token))
        if path.endswith('/protocol/openid-connect/token'):
            return {'access_token': data['client_id'], 'expires_in': 60}
        if path == '/admin/realms/master':
            if token == RECOVERY_CLIENT and expected == (403,):
                return {'error': 'HTTP 403 Forbidden'}
            raise AssertionError('Unscoped administrative access')
        if path == '/admin/realms' and method == 'POST':
            assert self.realm is None
            self.realm = dict(deepcopy(data), id='owned-realm')
            return None
        prefix = '/admin/realms/' + REALM
        assert path.startswith(prefix), path
        parsed = urlsplit(path[len(prefix):])
        parts = parsed.path.strip('/').split('/') if parsed.path else []
        query = parse_qs(parsed.query)
        if not parts:
            if method == 'PUT':
                self.realm.update(deepcopy(data))
                return None
            return deepcopy(self.realm)
        if parts == ['users', 'profile']:
            if method == 'PUT':
                self.profile = deepcopy(data)
            return deepcopy(self.profile)
        if parts[:2] == ['authentication', 'required-actions']:
            if len(parts) == 2:
                return deepcopy(list(self.actions.values()))
            self.actions[parts[2]] = deepcopy(data)
            return None
        if parts[:2] == ['authentication', 'flows']:
            if len(parts) == 2:
                if method == 'POST':
                    self.flows[data['alias']] = dict(deepcopy(data), id='flow-' + str(len(self.flows)))
                    return None
                return deepcopy([item for item in self.flows.values() if item['topLevel']])
            if len(parts) == 3:
                return deepcopy(next(item for item in self.flows.values() if item['id'] == parts[2]))
            flow = self.flows[parts[2]]
            if method == 'POST':
                child = dict(alias=data['alias'], id='flow-' + str(len(self.flows)), providerId=data['provider'], topLevel=False, builtIn=False)
                self.flows[child['alias']] = child
                key = 'execution-' + str(len(self.executions))
                self.executions[key] = dict(id=key, parentFlow=flow['id'], flowId=child['id'],
                                            authenticatorFlow=True, requirement='DISABLED', priority=data['priority'])
                if self.fail_after_subflow_creation:
                    self.fail_after_subflow_creation = False
                    raise OSError('response lost after subflow creation')
                return None
            if method == 'PUT':
                self.executions[data['id']]['requirement'] = data['requirement']
                self.executions[data['id']]['priority'] = data.get('priority', 0)
                return None
            def rows(parent, level=0):
                result = []
                for item in self.executions.values():
                    if item['parentFlow'] == parent:
                        result.append({'id': item['id'], 'level': level})
                        if item.get('authenticatorFlow'):
                            result.extend(rows(item['flowId'], level + 1))
                return result
            return rows(flow['id'])
        if parts[:2] == ['authentication', 'executions']:
            if len(parts) == 2:
                key = 'execution-' + str(len(self.executions))
                self.executions[key] = dict(deepcopy(data), id=key)
                return None
            execution = self.executions[parts[2]]
            if len(parts) == 4:
                key = 'config-' + str(len(self.configs))
                self.configs[key] = dict(deepcopy(data), id=key)
                execution['authenticatorConfig'] = key
                return None
            return deepcopy(execution)
        if parts[:2] == ['authentication', 'config']:
            return deepcopy(self.configs[parts[2]])
        if parts[0] == 'roles':
            if len(parts) == 1:
                if method == 'POST':
                    self.roles[data['name']] = dict(deepcopy(data), id='admin-role', composite=False)
                    return None
                return deepcopy(list(self.roles.values()))
            if len(parts) == 3 and parts[2] == 'composites':
                return deepcopy(self.role_composites[parts[1]])
            return deepcopy(self.roles[parts[1]])
        if parts[0] == 'clients':
            if len(parts) == 1:
                if method == 'POST':
                    self.clients[data['clientId']] = dict(deepcopy(data), id='recovery-client')
                    self.users['service-user'] = {'id': 'service-user', 'username': 'service-account-' + RECOVERY_CLIENT,
                                                  'enabled': True, 'roles': [], 'client_roles': []}
                    return None
                return deepcopy([item for item in self.clients.values() if item['clientId'] == query['clientId'][0]])
            if parts[1] == 'manager' and parts[2] == 'roles':
                return {'id': 'role-' + parts[3], 'name': parts[3]}
            if parts[2] == 'service-account-user':
                return deepcopy(self.users['service-user'])
            if parts[2] == 'scope-mappings':
                if method == 'POST':
                    self.scope_roles = deepcopy(data)
                    return None
                return {'clientMappings': {'realm-management': {'mappings': deepcopy(self.scope_roles)}}}
        if parts[0] == 'users':
            if len(parts) == 1:
                if method == 'POST':
                    assert not self.realm['enabled']
                    self.users['initial-user'] = dict(deepcopy(data), id='initial-user', roles=[], client_roles=[])
                    if self.fail_after_user_creation:
                        self.fail_after_user_creation = False
                        raise OSError('response lost after creation')
                    return None
                return deepcopy([item for item in self.users.values() if item['username'] == query['username'][0]])
            user = self.users[parts[1]]
            if len(parts) == 2:
                user.update(deepcopy(data))
                return None
            if parts[2] == 'role-mappings':
                if method == 'POST':
                    user['client_roles' if parts[3] == 'clients' else 'roles'] = deepcopy(data)
                    return None
                if len(parts) == 4:
                    return deepcopy(user['roles'])
                return {'realmMappings': deepcopy(user['roles']), 'clientMappings':
                        {'realm-management': {'mappings': deepcopy(user['client_roles'])}} if user['client_roles'] else {}}
            if parts[2] == 'reset-password':
                user['credentials'] = [item for item in user['credentials'] if item['type'] != 'password'] + [deepcopy(data)]
                user['requiredActions'] = list(set(user['requiredActions']) | {'UPDATE_PASSWORD'})
                return None
            if parts[2] == 'credentials':
                if method == 'DELETE':
                    user['credentials'] = [item for item in user['credentials'] if item.get('id') != parts[3]]
                    return None
                return deepcopy(user['credentials'])
            if parts[2] == 'logout':
                return None
        raise AssertionError((method, path))

    def mutations(self):
        return [(path, method) for path, method, _, _ in self.calls
                if method != 'GET' and not path.endswith('/protocol/openid-connect/token')]


class RealmTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.system = TestSystem(Path(self.temp.name))
        self.system.path(CONFIG_DIR).mkdir(parents=True)
        self.system.path(STATE_DIR).mkdir(parents=True)
        release = pinned_release()
        for path, data in [
            (STATE_DIR / 'install.json', {'version': release.version, 'archive_sha256': release.sha256,
                                         'state': 'runtime_installed', 'http_port': 9080, 'hostname': 'identity.example.test'}),
            (CONFIG_DIR / 'bootstrap.json', {'client_id': 'modulinkr-bootstrap', 'secret': 'a' * 64, 'state': 'created'}),
        ]:
            self.system.path(path).write_text(json.dumps(data))
            self.system.path(path).chmod(0o600)
        self.api = IdentityAPI()
        self.request = patch('keycloak.realm.request', side_effect=self.api).start()
        self.addCleanup(patch.stopall)
        self.inputs = patch('builtins.input', return_value='').start()
        self.password = patch('keycloak.realm.temporary_password', return_value='test-only-temporary-password').start()
        self.identity = LocalIdentity(self.system)

    def prepare(self):
        return self.identity.provision('operator_example')

    def test_web_setup_password_remains_permanent_and_requires_second_factor(self):
        state = self.identity.provision('operator_example', supplied_password='test-password-2026', permanent_password=True)
        self.assertEqual(state['required_actions'], ['CONFIGURE_TOTP', 'CONFIGURE_RECOVERY_AUTHN_CODES'])

    def test_preparation_separates_human_privileges_and_keeps_secrets_out_of_state(self):
        report = self.prepare()
        self.assertEqual(report['admin_username'], 'operator_example')
        self.assertTrue(report['bootstrap_retained'])
        user = self.api.users['initial-user']
        self.assertNotIn('email', user)
        self.assertFalse(user['emailVerified'])
        self.assertEqual({role['name'] for role in user['roles']}, {ADMIN_ROLE})
        self.assertFalse(user['client_roles'])
        self.assertTrue(user['credentials'][0]['temporary'])
        self.assertEqual(set(user['requiredActions']), set(INITIAL_ACTIONS))
        self.assertEqual(self.api.realm['directGrantFlow'], DIRECT_FLOW)
        self.assertEqual(self.api.realm['browserFlow'], BROWSER_FLOW)
        self.assertTrue(self.api.realm['bruteForceProtected'])
        for path in (STATE_FILE, RECOVERY_FILE):
            self.assertEqual(self.system.path(path).stat().st_mode & 0o777, 0o600)
            self.assertNotIn('test-only-temporary-password', self.system.path(path).read_text())
        self.assertNotIn('secret', json.loads(self.system.path(STATE_FILE).read_text()))
        self.assertTrue(self.system.path(CONFIG_DIR / 'bootstrap.json').exists())
        self.assertEqual({role['name'] for role in self.api.users['service-user']['client_roles']}, set(RECOVERY_ROLES))
        self.assertTrue(any(path == '/admin/realms/master' and token == RECOVERY_CLIENT
                            for path, _, _, token in self.api.calls))

    def test_repeat_checks_without_resetting_completed_enrollment(self):
        self.prepare()
        self.api.users['initial-user']['requiredActions'] = []
        self.api.users['initial-user']['credentials'] = [{'type': 'otp', 'id': 'otp-credential'}]
        before = deepcopy(self.api.users)
        self.api.calls.clear()
        self.password.reset_mock()
        self.prepare()
        self.assertEqual(self.api.users, before)
        self.assertFalse(self.api.mutations())
        self.password.assert_not_called()

    def test_repeat_verifies_only_the_expected_managed_administrator_roles(self):
        self.prepare()
        self.api.realm['attributes'][MANAGED_ATTRIBUTE] = 'true'
        for config in self.api.configs.values():
            if config['config'].get('condUserRole') == ADMIN_ROLE:
                config['config']['condUserRole'] = FACTOR_ROLE
        self.api.roles[ADMIN_ROLE]['composite'] = True
        children = [dict(name=role, composite=False, clientRole=False) for role in (USER_ROLE, FACTOR_ROLE)]
        self.api.role_composites[ADMIN_ROLE] = children
        self.api.calls.clear()
        self.prepare()
        self.assertFalse(self.api.mutations())
        children.append(dict(name='third-role', composite=False, clientRole=False))
        with self.assertRaisesRegex(ValueError, 'identity_administrator_roles_changed'):
            self.prepare()

    def test_realm_report_distinguishes_configured_https_from_browser_validation(self):
        self.prepare()
        self.identity.write(STATE_DIR / 'https.json', {'schema_version': 1, 'state': 'ready', 'host': 'identity.example.test'})
        report = self.prepare()
        self.assertEqual(report['https'], 'configured')
        self.assertEqual(report['browser_validation'], 'pending')

    def test_pending_or_different_https_hostname_is_not_reported_as_configured(self):
        self.prepare()
        for state, host in [('preparing', 'identity.example.test'), ('ready', 'different.example.test')]:
            self.identity.write(STATE_DIR / 'https.json', {'schema_version': 1, 'state': state, 'host': host})
            self.assertEqual(self.prepare()['https'], 'pending')

    def test_lost_creation_response_reuses_user_and_recovery_secret(self):
        self.api.fail_after_user_creation = True
        with self.assertRaises(OSError):
            self.prepare()
        secret = self.system.path(RECOVERY_FILE).read_bytes()
        self.assertFalse(self.api.realm['enabled'])
        original = deepcopy(self.api.users['initial-user']['credentials'])
        self.prepare()
        self.assertEqual(secret, self.system.path(RECOVERY_FILE).read_bytes())
        self.assertEqual(original, self.api.users['initial-user']['credentials'])
        self.password.assert_called_once()

    def test_subflow_creation_retry_uses_child_identifiers_without_listing_subflows(self):
        self.api.fail_after_subflow_creation = True
        with self.assertRaises(OSError):
            self.prepare()
        self.assertFalse(self.api.realm['enabled'])
        self.prepare()
        flows = self.identity.call('/authentication/flows')
        self.assertEqual({flow['alias'] for flow in flows}, {BROWSER_FLOW, DIRECT_FLOW})
        self.assertEqual(len(self.api.flows), 5)
        self.api.calls.clear()
        self.prepare()
        self.assertFalse(self.api.mutations())

    def test_existing_unowned_realm_is_never_adopted(self):
        self.api.realm = {'realm': REALM, 'id': 'foreign', 'attributes': {}}
        with self.assertRaisesRegex(ValueError, 'unmanaged_realm_exists'):
            self.prepare()
        self.assertFalse(self.api.mutations())
        self.assertFalse(self.system.path(STATE_FILE).exists())

    def test_ready_missing_realm_is_not_recreated(self):
        self.prepare()
        self.api.realm = None
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'realm_configuration_changed'):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_changed_owner_is_rejected_without_remote_mutations(self):
        self.prepare()
        self.api.realm['attributes'][OWNER_ATTRIBUTE] = 'another-installation'
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'unmanaged_realm_exists'):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_repeat_refuses_to_reassign_administrator(self):
        self.prepare()
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'administrator_mismatch'):
            self.identity.provision('someone-else')
        self.assertFalse(self.api.mutations())

    def test_changed_factor_flow_is_detected_without_repairing_it(self):
        self.prepare()
        for execution in self.api.executions.values():
            if execution.get('authenticator') == 'conditional-user-role':
                self.api.configs[execution['authenticatorConfig']]['config']['negate'] = 'true'
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'authenticator_configuration_changed'):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_no_credential_fallback_is_for_administrators_and_follows_configured_factors(self):
        self.prepare()
        setup = self.identity.executions(SETUP_FLOW)
        self.assertEqual(setup['auth-otp-form']['requirement'], 'REQUIRED')
        condition = setup['conditional-sub-flow-executed']
        self.assertEqual(self.api.configs[condition['authenticatorConfig']]['config'],
                         {'flow_to_check': FACTOR_FLOW, 'check_result': 'not-executed'})
        factors = self.identity.executions(FACTOR_FLOW)
        self.assertEqual(factors['auth-recovery-authn-code-form']['requirement'], 'ALTERNATIVE')

    def test_recovery_cannot_silently_acquire_realm_admin(self):
        self.prepare()
        self.api.users['service-user']['client_roles'].append({'name': 'realm-admin', 'id': 'excess'})
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'recovery_roles_changed'):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_required_action_cannot_be_disabled_silently(self):
        self.prepare()
        self.api.actions['CONFIGURE_TOTP']['enabled'] = False
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'required_action_unavailable'):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_failed_recovery_check_keeps_preparation_incomplete_and_realm_disabled(self):
        invoke = self.api.__call__
        def fail_master_check(*args, **kwargs):
            if args[1] == '/admin/realms/master':
                raise ValueError('identity_http_response_unexpected:200')
            return invoke(*args, **kwargs)
        self.request.side_effect = fail_master_check
        with self.assertRaisesRegex(ValueError, 'response_unexpected:200'):
            self.prepare()
        self.assertFalse(self.api.realm['enabled'])
        self.assertEqual(self.identity.state()['state'], 'preparing')

    def test_missing_recovery_secret_does_not_rotate_a_ready_client(self):
        self.prepare()
        self.system.path(RECOVERY_FILE).unlink()
        self.api.calls.clear()
        with self.assertRaises(FileNotFoundError):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_interrupted_preparation_does_not_replace_a_lost_recovery_secret(self):
        self.api.fail_after_user_creation = True
        with self.assertRaises(OSError):
            self.prepare()
        original = deepcopy(self.api.clients[RECOVERY_CLIENT])
        self.system.path(RECOVERY_FILE).unlink()
        with self.assertRaisesRegex(ValueError, 'recovery_secret_missing'):
            self.prepare()
        self.assertEqual(self.api.clients[RECOVERY_CLIENT], original)
        self.assertFalse(self.system.path(RECOVERY_FILE).exists())

    def test_interrupted_preparation_does_not_recreate_a_lost_realm(self):
        self.api.fail_after_user_creation = True
        with self.assertRaises(OSError):
            self.prepare()
        self.api.realm = None
        self.api.calls.clear()
        with self.assertRaisesRegex(ValueError, 'prepared_realm_missing'):
            self.prepare()
        self.assertFalse(self.api.mutations())

    def test_non_root_cannot_read_operational_credentials(self):
        with patch('os.geteuid', return_value=501), patch('keycloak.realm.Installer') as installer:
            with self.assertRaisesRegex(ValueError, 'root_required'):
                LocalIdentity()
            installer.assert_not_called()

    def test_optional_profile_keeps_validation_and_username_requirement(self):
        original = deepcopy(self.api.profile)
        changed = optional_profile(original)
        self.assertEqual(changed['attributes'][0], original['attributes'][0])
        self.assertNotIn('required', changed['attributes'][1])
        self.assertEqual(changed['attributes'][1]['validations'], original['attributes'][1]['validations'])
        self.assertEqual(self.api.profile, original)

    def test_password_recovery_keeps_all_second_factors_and_pending_actions(self):
        self.prepare()
        user = self.api.users['initial-user']
        factors = [{'type': 'otp', 'id': 'totp'}, {'type': 'recovery-authn-codes', 'id': 'codes'}]
        user['credentials'].extend(deepcopy(factors))
        user['requiredActions'] = ['VERIFY_EMAIL']
        self.api.calls.clear()
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='operator_example'), \
                patch('keycloak.recovery.temporary_password', return_value='test-only-new-password'):
            recover(LocalIdentity(self.system), 'reset-password')
        self.assertTrue(all(item in user['credentials'] for item in factors))
        self.assertEqual(set(user['requiredActions']), {'VERIFY_EMAIL', 'UPDATE_PASSWORD'})
        self.assertFalse(any(method == 'DELETE' for _, method in self.api.mutations()))
        self.assertTrue(all(token == RECOVERY_CLIENT for _, _, _, token in self.api.calls if token))

    def test_factor_recovery_requeues_setup_before_removing_only_second_factors(self):
        self.prepare()
        user = self.api.users['initial-user']
        user['credentials'].extend([{'type': 'otp', 'id': 'totp'}, {'type': 'recovery-authn-codes', 'id': 'codes'},
                                    {'type': 'webauthn', 'id': 'other-factor'}])
        original_password = deepcopy(user['credentials'][0])
        self.api.calls.clear()
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='operator_example'):
            recover(LocalIdentity(self.system), 'reset-mfa')
        self.assertIn(original_password, user['credentials'])
        self.assertIn({'type': 'webauthn', 'id': 'other-factor'}, user['credentials'])
        self.assertEqual({item['type'] for item in user['credentials']}, {'password', 'webauthn'})
        self.assertTrue(set(INITIAL_ACTIONS).issubset(user['requiredActions']))
        mutations = self.api.mutations()
        self.assertEqual(mutations[0], ('/admin/realms/modulinkr/users/initial-user', 'PUT'))
        self.assertEqual(mutations[1], ('/admin/realms/modulinkr/users/initial-user/logout', 'POST'))

    def test_identity_confirmation_failure_has_no_recovery_side_effects(self):
        self.prepare()
        self.api.calls.clear()
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='wrong'), \
                self.assertRaisesRegex(ValueError, 'confirmation_mismatch'):
            recover(LocalIdentity(self.system), 'reset-mfa')
        self.assertFalse(self.api.mutations())

    def test_private_state_permissions_are_required(self):
        self.prepare()
        self.system.path(RECOVERY_FILE).chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'file_permissions_invalid'):
            self.prepare()

    def test_cli_does_not_echo_unexpected_exception_text(self):
        with patch('keycloak.realm.LocalIdentity', side_effect=ValueError('sensitive test data')), \
                patch('sys.stderr', new_callable=io.StringIO) as output:
            self.assertEqual(main(['--admin-username', 'operator_example']), 1)
        self.assertNotIn('sensitive test data', output.getvalue())

    def test_temporary_password_requires_terminal_and_confirmation(self):
        self.password.stop()
        with patch('sys.stdin.isatty', return_value=False), patch('getpass.getpass') as read:
            with self.assertRaisesRegex(ValueError, 'interactive_terminal_required'):
                temporary_password()
            read.assert_not_called()
        with patch('sys.stdin.isatty', return_value=True), patch('getpass.getpass', side_effect=['first', 'second']):
            with self.assertRaisesRegex(ValueError, 'confirmation_mismatch'):
                temporary_password()

    def test_no_echo_fallback_is_rejected(self):
        self.password.stop()
        def unavailable(prompt):
            warnings.warn('no hidden input', __import__('getpass').GetPassWarning)
        with patch('sys.stdin.isatty', return_value=True), patch('getpass.getpass', side_effect=unavailable):
            with self.assertRaises(__import__('getpass').GetPassWarning):
                temporary_password()


if __name__ == '__main__':
    unittest.main()
