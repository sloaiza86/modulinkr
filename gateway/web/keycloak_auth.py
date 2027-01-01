"""Acceso integrado mediante pasos nativos y Authorization Code con PKCE."""
from __future__ import annotations

import base64
import hashlib
import logging
import re
import secrets
import ssl
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
import jwt
import proxy_settings
from cohosted_identity import PrivateTransport


# Las URL de continuación y cierre contienen datos de autenticación.
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)

STEPS = {'credentials', 'update_password', 'configure_totp', 'configure_recovery_codes',
         'otp', 'recovery_code', 'select_factor', 'error', 'expired', 'confirm_action', 'recovery_complete'}
RECOVERY_PURPOSES = frozenset(('verify_email', 'invitation', 'password_reset'))
DEFAULT_RECOVERY_PURPOSE = 'password_reset'


class AuthenticationError(ValueError):
    pass


class IdentityNotYetValid(AuthenticationError):
    pass


class GatewayAdapter:
    def __init__(self, issuer, client_id, client_secret, callback, transport=None, ca_certificate=None, *, cohosted=False):
        parsed = urlsplit(issuer)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment or not re.fullmatch(r'[A-Za-z0-9.:[\]-]+', parsed.netloc)
                or not re.fullmatch(r'/realms/[A-Za-z0-9._-]+', parsed.path)):
            raise AuthenticationError('identity_https_issuer_required')
        target = urlsplit(callback)
        if (target.scheme != 'https' or not target.hostname or target.username or target.password
                or target.query or target.fragment or not re.fullmatch(r'[A-Za-z0-9.:[\]-]+', target.netloc) or target.path != '/auth/callback'):
            raise AuthenticationError('identity_https_callback_required')
        self.issuer = issuer.rstrip('/')
        self.origin = parsed.scheme + '://' + parsed.netloc
        self.client_id, self.client_secret, self.callback = client_id, client_secret, callback
        self._ca_certificate = Path(ca_certificate) if ca_certificate else None
        self._ca_revision = self._trust_revision()
        self._tls_context = self._trust_context()
        self._transport = transport
        self._cohosted = cohosted
        self._proxy_revision = proxy_settings.file_revision() if transport is None else None
        self._http = self._open_http()
        self.challenge = None
        self.tokens = None
        self.claims = None
        self.finished = False
        self.recovery = False
        self.recovery_purpose = None
        self.requested_action = None
        self.otp_label = 'ModuLinkr ' + secrets.token_hex(4)
        self.state = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(32)
        self.verifier = secrets.token_urlsafe(64)

    def close(self):
        self._http.cookies.clear()
        self._http.close()
        self.tokens = self.claims = self.challenge = None
        self.client_secret = self.verifier = self.nonce = self.state = None
        self.recovery_purpose = None

    def _trust_revision(self):
        if self._ca_certificate is not None:
            info = self._ca_certificate.stat()
            return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
        return None

    def _trust_context(self):
        return ssl.create_default_context(cafile=str(self._ca_certificate)) if self._ca_certificate is not None else True

    def _open_http(self, cookies=None, verify=None):
        context = self._tls_context if verify is None else verify
        transport = self._transport
        if self._cohosted and transport is None:
            transport = PrivateTransport(self.issuer, context)
        try:
            proxy = proxy_settings.load().httpx_proxy(self.issuer) if transport is None else None
        except (OSError, ValueError):
            raise AuthenticationError('proxy_settings_unavailable') from None
        return httpx.Client(timeout=20, trust_env=False, follow_redirects=False, transport=transport,
                            proxy=proxy, verify=context, cookies=cookies,
                            headers={'X-Modulinkr-Embedded-Login': '1', 'Accept': 'application/json'})

    @property
    def http(self):
        if self._transport is None:
            revision = proxy_settings.file_revision()
            trust_revision = self._trust_revision()
            if revision != self._proxy_revision or trust_revision != self._ca_revision:
                tls_context = self._trust_context() if trust_revision != self._ca_revision else self._tls_context
                new_client = self._open_http(self._http.cookies, verify=tls_context)
                self._http.close()
                self._http = new_client
                self._proxy_revision = revision
                self._ca_revision = trust_revision
                self._tls_context = tls_context
        return self._http

    def start(self, action=None, reauthenticate=False):
        if self.challenge is not None or self.finished:
            raise AuthenticationError('identity_transaction_already_started')
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b'=').decode()
        parameters = {'client_id': self.client_id, 'redirect_uri': self.callback, 'response_type': 'code',
                      'scope': 'openid profile', 'state': self.state, 'nonce': self.nonce,
                      'code_challenge_method': 'S256', 'code_challenge': challenge}
        if action is not None:
            if action not in ('UPDATE_PASSWORD','CONFIGURE_TOTP','CONFIGURE_RECOVERY_AUTHN_CODES'):
                raise AuthenticationError('identity_action_invalid')
            parameters['kc_action'] = action
            self.requested_action = action
        if reauthenticate:
            parameters.update(prompt='login',max_age='0')
        return self.consume(self.http.get(self.issuer + '/protocol/openid-connect/auth', params=parameters))

    def start_recovery(self, token):
        if self.challenge is not None or self.finished or not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,16384}',token):
            raise AuthenticationError('identity_recovery_token_invalid')
        self.recovery = True
        return self.consume(self.http.get(self.issuer+'/login-actions/action-token',params={'key':token}))

    def submit(self, fields):
        if self.finished or not self.challenge:
            raise AuthenticationError('identity_transaction_not_pending')
        step = self.challenge['step']
        allowed = {
            'confirm_action': {'confirm'},
            'credentials': {'username', 'password'}, 'update_password': {'password-new', 'password-confirm'},
            'configure_totp': {'totp', 'userLabel'}, 'configure_recovery_codes': {'confirm'},
            'otp': {'otp', 'try_another_way'}, 'select_factor': {'factor'}, 'recovery_code': {'recovery_code'},
        }.get(step)
        if not isinstance(fields, dict) or allowed is None or set(fields) - allowed:
            raise AuthenticationError('identity_form_fields_invalid')
        if any((not isinstance(value, bool) if key in ('confirm', 'try_another_way') else not isinstance(value, str))
               or len(str(value)) > 4096 for key, value in fields.items()):
            raise AuthenticationError('identity_form_fields_invalid')
        if step == 'update_password':
            password = fields.get('password-new', '')
            if (not 12 <= len(password) <= 256 or any(ord(char) < 32 for char in password)
                    or password != fields.get('password-confirm')):
                raise AuthenticationError('identity_form_fields_invalid')
        if step == 'confirm_action':
            if fields.get('confirm') is not True or not self.recovery:
                raise AuthenticationError('identity_recovery_confirmation_required')
            return self.consume(self.http.get(self.provider_url(self.challenge['action'])))
        data = dict(fields)
        if step == 'configure_totp':
            data['totpSecret'] = self.challenge['totp_secret']
            data.setdefault('userLabel', self.otp_label)
        elif step == 'configure_recovery_codes':
            if fields.get('confirm') is not True:
                raise AuthenticationError('identity_recovery_confirmation_required')
            data = {'generatedRecoveryAuthnCodes': ','.join(self.challenge['recovery_codes']),
                    'generatedAt': str(self.challenge['generated_at']), 'userLabel': 'ModuLinkr recovery codes'}
        elif step == 'recovery_code':
            data = {'recoveryCodeInput': fields.get('recovery_code', '')}
        elif step == 'otp' and fields.get('try_another_way') is True:
            data = {'tryAnotherWay': 'on'}
        elif step == 'select_factor':
            selected = fields.get('factor')
            if selected not in {item['id'] for item in self.challenge.get('factors', [])}:
                raise AuthenticationError('identity_factor_not_offered')
            data = {'authenticationExecution': selected}
        return self.consume(self.http.post(self.provider_url(self.challenge['action']), data=data))

    def provider_url(self, value):
        parsed = urlsplit(value)
        expected = urlsplit(self.issuer)
        if (parsed.scheme, parsed.netloc) != (expected.scheme, expected.netloc) or parsed.fragment or parsed.username:
            raise AuthenticationError('identity_provider_origin_invalid')
        if parsed.path not in {expected.path + '/login-actions/' + action
                               for action in ('authenticate', 'required-action', 'restart', 'action-token')}:
            raise AuthenticationError('identity_provider_path_invalid')
        return value

    def consume(self, response):
        for _ in range(8):
            if response.status_code in (302, 303, 307):
                location = urljoin(str(response.url), response.headers.get('location', ''))
                parsed, expected = urlsplit(location), urlsplit(self.callback)
                if self.recovery and (parsed.scheme, parsed.netloc, parsed.path) == (expected.scheme, expected.netloc, '/auth/recovery/complete') and not parsed.query and not parsed.fragment:
                    self.finished = True; self.challenge = {'step':'recovery_complete'}
                    return self.public_state()
                if (parsed.scheme, parsed.netloc, parsed.path) == (expected.scheme, expected.netloc, expected.path):
                    if self.recovery:
                        raise AuthenticationError('identity_recovery_redirect_invalid')
                    self.finish(location)
                    return self.public_state()
                response = self.http.get(self.provider_url(location))
                continue
            if response.headers.get('content-type', '').split(';')[0] != 'application/json' or len(response.content) > 131072:
                raise AuthenticationError('identity_json_challenge_required')
            data = response.json()
            if self.recovery and response.status_code in (400,410) and isinstance(data.get('error'),str):
                self.challenge = {'step':'expired'}
                return self.public_state()
            if data.get('schema_version') != 1 or data.get('step') not in STEPS:
                names = sorted(key for key in data if re.fullmatch(r'[a-zA-Z0-9_]{1,32}', key))
                diagnostic = 'keys_' + '_'.join(names)[:60]
                template = data.get('unsupported_template')
                if isinstance(template, str) and re.fullmatch(r'[a-zA-Z0-9_.-]{1,64}', template):
                    diagnostic = template
                raise AuthenticationError('identity_step_unsupported:status_' + str(response.status_code) + ':' + diagnostic)
            if data['step'] in ('confirm_action','recovery_complete') and not self.recovery:
                raise AuthenticationError('identity_recovery_state_invalid')
            if data['step'] not in ('error', 'expired', 'recovery_complete'):
                self.provider_url(data.get('action', ''))
            if data['step'] == 'confirm_action':
                purpose = data.get('purpose', self.recovery_purpose or DEFAULT_RECOVERY_PURPOSE)
                if (not isinstance(purpose, str) or purpose not in RECOVERY_PURPOSES
                        or self.recovery_purpose not in (None, purpose)):
                    raise AuthenticationError('identity_recovery_purpose_invalid')
                self.recovery_purpose = purpose
            self.challenge = data
            return self.public_state()
        raise AuthenticationError('identity_redirect_limit_exceeded')

    def finish(self, location):
        parameters = parse_qs(urlsplit(location).query)
        if (self.finished or set(parameters) - {'code', 'state', 'session_state', 'iss', 'kc_action_status', 'kc_action'}
                or len(parameters.get('state', [])) != 1
                or not secrets.compare_digest(parameters['state'][0], self.state)
                or len(parameters.get('code', [])) != 1
                or parameters.get('iss', [self.issuer]) != [self.issuer]):
            raise AuthenticationError('identity_callback_invalid:keys_' + '_'.join(sorted(key for key in parameters if re.fullmatch('[a-z_]{1,32}',key))))
        if ((self.requested_action is not None and (parameters.get('kc_action_status') != ['success'] or parameters.get('kc_action') != [self.requested_action]))
                or (self.requested_action is None and ('kc_action_status' in parameters or 'kc_action' in parameters))):
            raise AuthenticationError('identity_action_not_completed')
        self.finished = True
        response = self.http.post(self.issuer + '/protocol/openid-connect/token',
                                  data={'grant_type': 'authorization_code', 'code': parameters['code'][0],
                                        'redirect_uri': self.callback, 'code_verifier': self.verifier},
                                  auth=(self.client_id, self.client_secret))
        if response.status_code != 200:
            raise AuthenticationError('identity_code_exchange_failed')
        self.accept_tokens(response.json(), initial=True)
        self.challenge = None
        self.verifier = None

    def accept_tokens(self, tokens, initial=False):
        if not isinstance(tokens, dict):
            raise AuthenticationError('identity_id_token_invalid')
        try:
            response = self.http.get(self.issuer + '/protocol/openid-connect/certs')
            response.raise_for_status()
            keys = response.json()['keys']
            header = jwt.get_unverified_header(tokens['id_token'])
            matching = [key for key in keys if key.get('kid') == header.get('kid') and key.get('kty') == 'RSA']
            if len(matching) != 1 or header.get('alg') != 'RS256':
                raise AuthenticationError('identity_signing_key_invalid')
            claims = jwt.decode(tokens['id_token'], jwt.PyJWK.from_dict(matching[0]).key,
                                algorithms=['RS256'], issuer=self.issuer, audience=self.client_id,
                                options={'require': ['iss', 'aud', 'exp', 'iat', 'sub'] + (['nonce'] if initial else [])})
            if claims.get('azp', self.client_id) != self.client_id:
                raise AuthenticationError('identity_authorized_party_invalid')
            if (initial or 'nonce' in claims) and not secrets.compare_digest(claims.get('nonce', ''), self.nonce):
                raise AuthenticationError('identity_nonce_invalid')
            if self.claims and claims['sub'] != self.claims['sub']:
                raise AuthenticationError('identity_subject_changed')
            if not isinstance(tokens.get('refresh_token'), str) or not isinstance(tokens.get('access_token'), str):
                raise AuthenticationError('identity_tokens_missing')
        except jwt.ImmatureSignatureError:
            raise IdentityNotYetValid('identity_id_token_invalid') from None
        except (jwt.PyJWTError, KeyError, TypeError):
            raise AuthenticationError('identity_id_token_invalid') from None
        self.tokens, self.claims = tokens, claims

    def refresh(self):
        if not self.tokens:
            raise AuthenticationError('identity_session_required')
        response = self.http.post(self.issuer + '/protocol/openid-connect/token',
                                  data={'grant_type': 'refresh_token', 'refresh_token': self.tokens['refresh_token']},
                                  auth=(self.client_id, self.client_secret))
        if response.status_code == 429 or response.status_code >= 500:
            response.raise_for_status()
        if response.status_code != 200:
            raise AuthenticationError('identity_refresh_failed')
        self.accept_tokens(response.json())

    def logout(self):
        if not self.tokens:
            return True
        callback = self.callback.removesuffix('/callback') + '/logout/callback'
        state = secrets.token_urlsafe(32)
        response = self.http.get(self.issuer + '/protocol/openid-connect/logout', params={
            'id_token_hint': self.tokens['id_token'], 'client_id': self.client_id,
            'post_logout_redirect_uri': callback, 'state': state})
        target = urlsplit(urljoin(str(response.url), response.headers.get('location', '')))
        expected = urlsplit(callback)
        parameters = parse_qs(target.query)
        return (response.status_code in (302, 303) and not target.fragment
                and (target.scheme, target.netloc, target.path) == (expected.scheme, expected.netloc, expected.path)
                and parameters == {'state': [state]})

    def public_state(self):
        if self.tokens:
            return {'step': 'authenticated', 'subject': self.claims['sub']}
        if not self.challenge:
            return {'step': 'not_started'}
        allowed = {'step', 'errors', 'can_select_factor', 'factors'}
        if self.challenge['step'] == 'configure_totp':
            allowed |= {'totp_secret_encoded', 'totp_qr'}
        if self.challenge['step'] == 'configure_recovery_codes':
            allowed |= {'recovery_codes'}
        result = {key: value for key, value in self.challenge.items() if key in allowed}
        if self.recovery and (self.recovery_purpose or self.challenge['step'] not in ('error', 'expired')):
            result['purpose'] = self.recovery_purpose or DEFAULT_RECOVERY_PURPOSE
        return result
