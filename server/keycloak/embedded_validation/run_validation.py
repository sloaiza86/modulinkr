"""Prueba la extensión y el adaptador con un Keycloak local y cuentas sintéticas."""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
from pathlib import Path
import secrets
import signal
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'gateway/pi-web'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'embedded'))
from keycloak_auth import GatewayAdapter, AuthenticationError
from identity_session import IdentitySettings, SessionManager
from build import build

SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE.parents[1]))
from keycloak.realm import (ADMIN_ROLE, BROWSER_FLOW, DIRECT_FLOW, FACTOR_FLOW, INITIAL_ACTIONS,
                            LocalIdentity, optional_profile)


def require(condition, code):
    if not condition:
        raise ValueError('prototype_check_failed:' + code)


def port():
    with socket.socket() as channel:
        channel.bind(('127.0.0.1', 0))
        return channel.getsockname()[1]


def totp(encoded, offset=0):
    encoded = ''.join(encoded.split())
    raw = base64.b32decode(encoded + '=' * (-len(encoded) % 8))
    digest = hmac.new(raw, struct.pack('>Q', int(time.time() // 30) + offset), hashlib.sha1).digest()
    index = digest[-1] & 15
    value = struct.unpack('>I', digest[index:index + 4])[0] & 0x7fffffff
    return str(value % 1000000).zfill(6)


class NativeAPI:
    def __init__(self, base, username, password, context):
        self.http = httpx.Client(base_url=base, trust_env=False, timeout=20, verify=context)
        response = self.http.post('/realms/master/protocol/openid-connect/token',
                                  data={'grant_type': 'password', 'client_id': 'admin-cli',
                                        'username': username, 'password': password})
        require(response.status_code == 200, 'bootstrap_login')
        self.http.headers['Authorization'] = 'Bearer ' + response.json()['access_token']

    def call(self, path, method='GET', data=None, expected=(200,)):
        response = self.http.request(method, path, json=data)
        require(response.status_code in expected, 'admin_status_' + str(response.status_code))
        return response.json() if response.content else None


def prepare_realm(api, gateway_port=None):
    realm = 'modulinkr-embedded-test-' + secrets.token_hex(6)
    prefix = '/admin/realms/' + realm
    api.call('/admin/realms', 'POST', {'realm': realm, 'enabled': True, 'sslRequired': 'external',
                                     'registrationAllowed': False, 'resetPasswordAllowed': False,
                                     'bruteForceProtected': True, 'failureFactor': 30}, (201,))
    identity = LocalIdentity.__new__(LocalIdentity)
    identity.call = lambda path='', method='GET', data=None, expected=(200,): api.call(prefix + path, method, data, expected)
    identity.call('/roles', 'POST', {'name': ADMIN_ROLE}, (201,))
    identity.configure_flows(create=True)
    identity.call('', 'PUT', {'browserFlow': BROWSER_FLOW, 'directGrantFlow': DIRECT_FLOW}, (204,))
    identity.call('/users/profile', 'PUT', optional_profile(identity.call('/users/profile')))
    for action in identity.call('/authentication/required-actions'):
        if action['alias'] in INITIAL_ACTIONS:
            identity.call('/authentication/required-actions/' + action['alias'], 'PUT', dict(action, enabled=True), (204,))
    username, password = 'prototype-admin', secrets.token_urlsafe(32)
    identity.call('/users', 'POST', {'username': username, 'enabled': True,
                                   'requiredActions': list(INITIAL_ACTIONS),
                                   'credentials': [{'type': 'password', 'value': password, 'temporary': True}]}, (201,))
    user = identity.call('/users?username=' + username + '&exact=true')[0]
    role = identity.call('/roles/' + ADMIN_ROLE)
    identity.call('/users/' + user['id'] + '/role-mappings/realm', 'POST', [role], (204,))
    callback = 'https://127.0.0.1:' + str(gateway_port or port()) + '/auth/callback'
    client, secret = 'prototype-gateway', secrets.token_urlsafe(32)
    identity.call('/clients', 'POST', {'clientId': client, 'enabled': True, 'publicClient': False,
                                      'secret': secret, 'standardFlowEnabled': True,
                                      'directAccessGrantsEnabled': False, 'fullScopeAllowed': False,
                                      'redirectUris': [callback], 'webOrigins': [],
                                      'attributes': {'pkce.code.challenge.method': 'S256',
                                                     'modulinkr.embedded_login': 'true',
                                                     'post.logout.redirect.uris': callback.replace('/callback', '/logout/callback')},
                                      'protocolMappers': [{'name': 'modulinkr-roles', 'protocol': 'openid-connect',
                                          'protocolMapper': 'oidc-usermodel-realm-role-mapper', 'config': {
                                              'claim.name': 'realm_access.roles', 'jsonType.label': 'String', 'multivalued': 'true',
                                              'id.token.claim': 'true', 'access.token.claim': 'true'}}]}, (201,))
    registered = identity.call('/clients?clientId=' + client)[0]
    identity.call('/clients/' + registered['id'] + '/scope-mappings/realm', 'POST', [role], (204,))
    recovery_execution = identity.executions(FACTOR_FLOW)['auth-recovery-authn-code-form']['id']
    return realm, identity, user['id'], username, password, client, secret, callback, recovery_execution


def validate(base, api, ca_certificate):
    realm, identity, user_id, username, initial, client, secret, callback, recovery_id = prepare_realm(api)
    issuer = base + '/realms/' + realm
    adapters = []
    checks = []

    def adapter():
        item = GatewayAdapter(issuer, client, secret, callback, ca_certificate=ca_certificate)
        adapters.append(item)
        return item

    def checked(name):
        checks.append(name)
        print(json.dumps({'check': name, 'result': 'passed'}), flush=True)

    try:
        try:
            with httpx.Client(trust_env=False, timeout=5) as untrusted:
                untrusted.get(base + '/realms/master')
            raise ValueError('prototype_check_failed:untrusted_tls_accepted')
        except httpx.ConnectError as error:
            require('CERTIFICATE_VERIFY_FAILED' in str(error), 'tls_failure_reason')
        checked('untrusted_tls_certificate_rejected')

        first = adapter()
        require(first.start()['step'] == 'credentials', 'initial_credentials')
        action = urlsplit(first.challenge['action'])
        print(json.dumps({'probe': 'initial_challenge', 'path': action.path,
                          'query_keys': sorted(parse_qs(action.query)),
                          'cookie_names': sorted(first.http.cookies.keys()),
                          'secure_cookie_count': sum(cookie.secure for cookie in first.http.cookies.jar)}), flush=True)
        require(list(first.http.cookies.jar) and all(cookie.secure for cookie in first.http.cookies.jar), 'secure_native_cookies')
        require(first.submit({'username': username, 'password': secrets.token_urlsafe(12)})['step'] == 'credentials'
                and first.challenge['errors'] and first.tokens is None, 'invalid_password')
        checked('native_invalid_password_rejected')
        state = first.submit({'username': username, 'password': initial})
        new_password = secrets.token_urlsafe(32)
        encoded, recovery_codes = None, None
        seen = set()
        for _ in range(8):
            step = state['step']
            if step == 'authenticated':
                break
            require(first.tokens is None, 'tokens_before_required_actions')
            seen.add(step)
            if step == 'update_password':
                failed = first.submit({'password-new': new_password, 'password-confirm': new_password + 'x'})
                require(failed['step'] == step and first.challenge['errors'], 'password_confirmation')
                checked('native_password_confirmation_rejected')
                state = first.submit({'password-new': new_password, 'password-confirm': new_password})
            elif step == 'configure_totp':
                encoded = state['totp_secret_encoded']
                failed = first.submit({'totp': 'not-a-code', 'userLabel': 'Prototype device'})
                require(failed['step'] == step and first.challenge['errors'], 'invalid_setup_totp')
                checked('native_invalid_totp_enrollment_rejected')
                state = first.submit({'totp': totp(encoded), 'userLabel': 'Prototype device'})
            elif step == 'configure_recovery_codes':
                recovery_codes = state['recovery_codes']
                require(len(recovery_codes) >= 2, 'recovery_code_inventory')
                try:
                    first.submit({'confirm': False})
                    raise ValueError('prototype_check_failed:recovery_confirmation_missing')
                except AuthenticationError:
                    pass
                state = first.submit({'confirm': True})
            else:
                raise ValueError('prototype_check_failed:unexpected_initial_step_' + step)
        require(state['step'] == 'authenticated' and encoded and recovery_codes, 'initial_completion')
        require(seen == {'update_password', 'configure_totp', 'configure_recovery_codes'}, 'all_required_actions')
        require(set(first.public_state()) == {'step', 'subject'}, 'browser_token_exposure')
        checked('temporary_password_and_native_factor_enrollment')
        checked('authorization_code_pkce_and_verified_id_token')
        require(identity.call('/users/' + user_id)['requiredActions'] == [], 'required_actions_consumed')
        types = {item['type'] for item in identity.call('/users/' + user_id + '/credentials')}
        require(types == {'password', 'otp', 'recovery-authn-codes'}, 'native_credential_types')
        checked('native_account_has_all_three_credential_types')

        second = adapter()
        second.start()
        state = second.submit({'username': username, 'password': new_password})
        require(state['step'] == 'otp' and second.tokens is None, 'second_factor_enforced')
        invalid = second.submit({'otp': 'invalid'})
        require(invalid['step'] == 'otp' and second.challenge['errors'] and second.tokens is None, 'invalid_otp')
        # Se admite la ventana nativa contigua para no reutilizar el código del alta.
        state = second.submit({'otp': totp(encoded, offset=1)})
        require(state['step'] == 'authenticated', 'valid_second_factor')
        checked('fresh_login_requires_valid_totp')

        def recovery_login(code):
            item = adapter()
            item.start()
            require(item.submit({'username': username, 'password': new_password})['step'] == 'otp', 'recovery_login_password')
            require(item.submit({'try_another_way': True})['step'] == 'select_factor', 'native_factor_selection')
            require(item.submit({'factor': recovery_id})['step'] == 'recovery_code', 'native_recovery_form')
            return item, item.submit({'recovery_code': code})

        recovered, state = recovery_login(recovery_codes[0])
        require(state['step'] == 'authenticated', 'recovery_code_login')
        retry, state = recovery_login(recovery_codes[0])
        require(state['step'] == 'recovery_code' and retry.challenge['errors'] and retry.tokens is None, 'recovery_code_reuse')
        require(retry.submit({'recovery_code': recovery_codes[1]})['step'] == 'authenticated', 'remaining_recovery_code')
        checked('native_recovery_codes_work_once_only')

        direct = api.http.post(issuer + '/protocol/openid-connect/token',
                              data={'grant_type': 'password', 'client_id': client, 'client_secret': secret,
                                    'username': username, 'password': new_password})
        require(direct.status_code == 400 and 'access_token' not in direct.json(), 'direct_grant_denied')
        checked('direct_grant_remains_disabled')
        try:
            second.finish(callback + '?code=not-a-code&state=' + second.state)
            raise ValueError('prototype_check_failed:callback_replay_accepted')
        except AuthenticationError:
            checked('callback_replay_rejected')

        second.refresh()
        require(ADMIN_ROLE in second.claims.get('realm_access', {}).get('roles', []), 'refreshed_role_claim')
        checked('native_refresh_preserves_verified_subject_and_roles')
        refresh_token = second.tokens['refresh_token']
        require(second.logout(), 'native_rp_logout_callback')
        denied = api.http.post(issuer + '/protocol/openid-connect/token', data={
            'grant_type': 'refresh_token', 'client_id': client, 'client_secret': secret, 'refresh_token': refresh_token})
        require(denied.status_code == 400, 'logged_out_refresh_denied')
        first.refresh()
        checked('logout_revokes_associated_session_and_preserves_another_session')

        manager = SessionManager(IdentitySettings(issuer, client, secret, callback.removesuffix('/auth/callback'),
                                                  ca_certificate=str(ca_certificate)))
        try:
            sid, pending = manager.create()
            original = sid
            sid, state = manager.submit(sid, pending.csrf, {'username': username, 'password': new_password}, True)
            require(state['step'] == 'otp', 'session_manager_requires_second_factor')
            sid, state = manager.submit(sid, pending.csrf, {'try_another_way': True})
            sid, state = manager.submit(sid, pending.csrf, {'factor': recovery_id})
            sid, state = manager.submit(sid, pending.csrf, {'recovery_code': recovery_codes[2]})
            require(state['step'] == 'authenticated' and sid != original, 'session_manager_rotates_cookie')
            require(manager.require(sid).adapter.claims['sub'] == user_id, 'session_manager_verified_subject')
            require(manager.logout(sid, state['csrf_token']), 'session_manager_provider_logout')
            checked('gateway_session_manager_completes_native_mfa_and_logout')
        finally:
            manager.close()
        identity.call('/users/' + user_id + '/role-mappings/realm', 'DELETE', [identity.call('/roles/' + ADMIN_ROLE)], (204,))
        first.refresh()
        try:
            SessionManager.authorize(first)
            raise ValueError('prototype_check_failed:removed_role_still_authorized')
        except AuthenticationError:
            checked('native_role_removal_denies_gui_authorization_after_refresh')
        identity.call('/users/' + user_id + '/role-mappings/realm', 'POST', [identity.call('/roles/' + ADMIN_ROLE)], (204,))
        identity.call('/users/' + user_id, 'PUT', {'enabled': False}, (204,))
        try:
            first.refresh()
            raise ValueError('prototype_check_failed:disabled_account_refresh_accepted')
        except AuthenticationError:
            checked('native_disabled_account_cannot_refresh')

        ordinary = adapter()
        ordinary.http.headers.pop('X-Modulinkr-Embedded-Login')
        try:
            ordinary.start()
            raise ValueError('prototype_check_failed:request_gate_ignored')
        except AuthenticationError as error:
            require(str(error) == 'identity_json_challenge_required', 'request_gate_native_html')
        checked('requests_without_embedded_header_keep_native_html')

        registered = identity.call('/clients?clientId=' + client)[0]
        definition = identity.call('/clients/' + registered['id'])
        attributes = dict(definition['attributes'])
        # La API de cliente actualiza entradas presentes; omitir una clave no la elimina.
        attributes['modulinkr.embedded_login'] = 'false'
        identity.call('/clients/' + registered['id'], 'PUT', {'attributes': attributes}, (204,))
        require(identity.call('/clients/' + registered['id'])['attributes'].get('modulinkr.embedded_login') == 'false',
                'client_gate_fixture_update')
        ordinary_client = adapter()
        try:
            ordinary_client.start()
            raise ValueError('prototype_check_failed:client_gate_ignored')
        except AuthenticationError as error:
            require(str(error) == 'identity_json_challenge_required', 'client_gate_native_html')
        checked('clients_without_embedded_opt_in_keep_native_html')
        return {'keycloak_version': '26.8.1', 'checks': checks, 'native_flows_preserved': True,
                'bank_modified': False, 'browser_gui_tested_in_this_run': False,
                'production_security_validation': 'pending'}
    finally:
        for item in adapters:
            item.close()
        api.call('/admin/realms/' + realm, 'DELETE', expected=(204,))


def run(java_home, keycloak_home, build_output, management=False, browser=False, browser_port=None, mail_relay=False):
    previous_umask = os.umask(0o077)
    try:
        jar = build(java_home, keycloak_home, build_output)
        with tempfile.TemporaryDirectory(prefix='modulinkr-embedded-') as temporary:
            root = Path(temporary)
            for name in ('bin', 'providers', 'themes', 'data', 'tmp'):
                (root / name).mkdir()
            shutil.copy2(keycloak_home / 'bin/kc.sh', root / 'bin/kc.sh')
            shutil.copytree(keycloak_home / 'conf', root / 'conf')
            # Quarkus descubre providers respecto a su árbol de ejecución, no a un lib enlazado.
            shutil.copytree(keycloak_home / 'lib', root / 'lib')
            shutil.copy2(jar, root / 'providers' / jar.name)
            service_port = port()
            base = 'https://127.0.0.1:' + str(service_port)
            certificate, key = root / 'server.crt', root / 'server.key'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
                            '-keyout', str(key), '-out', str(certificate)], capture_output=True, check=True)
            context = ssl.create_default_context(cafile=str(certificate))
            username, password = 'bootstrap-' + secrets.token_hex(6), secrets.token_urlsafe(32)
            environment = {key: value for key, value in os.environ.items() if not key.startswith('KC_')}
            environment.update(JAVA_HOME=str(java_home), JAVA_OPTS_KC_HEAP='-Xms64m -Xmx384m',
                               JAVA_OPTS_APPEND='-Djava.io.tmpdir=' + str(root / 'tmp'),
                               KC_BOOTSTRAP_ADMIN_USERNAME=username, KC_BOOTSTRAP_ADMIN_PASSWORD=password)
            subprocess.run([str(root / 'bin/kc.sh'), 'build', '--db=dev-file', '--health-enabled=true',
                            '--spi-login--provider=modulinkr-embedded', '--spi-email-template--provider=modulinkr-embedded'], env=environment, capture_output=True, check=True, timeout=120)
            print(json.dumps({'action': 'embedded_optimized_build_completed'}), flush=True)
            command = [str(root / 'bin/kc.sh'), 'start', '--optimized', '--http-host=127.0.0.1', '--http-enabled=false',
                       '--https-port=' + str(service_port), '--https-certificate-file=' + str(certificate),
                       '--https-certificate-key-file=' + str(key), '--hostname=' + base, '--cache=local',
                       '--http-management-host=127.0.0.1', '--http-management-port=' + str(port()),
                       '--spi-login--provider=modulinkr-embedded', '--spi-email-template--provider=modulinkr-embedded', '--log-level=warn']
            with root.joinpath('server.log').open('w+') as log:
                process = subprocess.Popen(command, env=environment, stdout=log, stderr=subprocess.STDOUT,
                                           start_new_session=True)
                api = None
                try:
                    deadline, report_at = time.monotonic() + 180, 0
                    with httpx.Client(trust_env=False, timeout=2, verify=context) as client:
                        while time.monotonic() < deadline:
                            if process.poll() is not None:
                                raise ValueError('prototype_native_server_start_failed')
                            try:
                                if client.get(base + '/realms/master').status_code == 200:
                                    break
                            except httpx.HTTPError:
                                pass
                            if time.monotonic() >= report_at:
                                print(json.dumps({'action': 'prototype_waiting_for_native_keycloak'}), flush=True)
                                report_at = time.monotonic() + 15
                            time.sleep(0.5)
                        else:
                            raise ValueError('prototype_native_server_readiness_timeout')
                    api = NativeAPI(base, username, password, context)
                    if mail_relay:
                        from server.keycloak.embedded_validation.mail_relay_validation import validate as validate_mail
                        return validate_mail(base, api, certificate)
                    if management:
                        from server.keycloak.embedded_validation.management_validation import validate as validate_management
                        return validate_management(base,api,certificate,browser,browser_port)
                    return validate(base, api, certificate)
                except Exception:
                    # Se limita el diagnóstico a clases de error; no se vuelcan respuestas ni sesiones.
                    log.flush()
                    log.seek(0)
                    if api is None and process.poll() is not None:
                        errors = [line.strip().replace(password, '[redacted]').replace(username, '[redacted]')
                                  for line in log if 'ERROR' in line or 'Exception' in line or 'Caused by:' in line]
                        for line in errors[-12:]:
                            print(json.dumps({'native_startup_error': line}), flush=True)
                    else:
                        for line in log:
                            matches = re.findall(r'(?:java|org|com)\.[A-Za-z0-9.$]*(?:Exception|Error)', line)
                            locations = re.findall(r'EmbeddedFormsProvider\.java:[0-9]+', line)
                            if matches or locations:
                                print(json.dumps({'native_error_classes': matches, 'prototype_locations': locations}), flush=True)
                    raise
                finally:
                    if api:
                        api.http.close()
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        process.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=5)
    finally:
        os.umask(previous_umask)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', action='store_true')
    parser.add_argument('--browser-port', type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--management', action='store_true')
    mode.add_argument('--mail-relay', action='store_true')
    parser.add_argument('--java-home', type=Path, required=True)
    parser.add_argument('--keycloak-home', type=Path, required=True)
    parser.add_argument('--build-output', type=Path, required=True)
    args = parser.parse_args()
    if args.browser_port is not None and (not args.browser or not args.management or not 1024<=args.browser_port<=65535):
        parser.error('prototype_browser_port_invalid')
    try:
        print(json.dumps(run(args.java_home, args.keycloak_home, args.build_output, args.management, args.browser,
                             args.browser_port, mail_relay=args.mail_relay), sort_keys=True), flush=True)
    except Exception as error:
        message = str(error) if type(error) in (AuthenticationError, ValueError) and str(error).startswith(('prototype_','identity_')) else 'prototype_validation_failed'
        print(json.dumps({'error': message, 'type': type(error).__name__}), file=sys.stderr, flush=True)
        raise SystemExit(1)
