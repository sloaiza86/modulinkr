"""Cliente administrativo local y validación de la delegación humana."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import threading
import time
from urllib.parse import quote, urlsplit

import httpx
import jwt

from .errors import ApiError
from .user_policy import AUDIENCE


@dataclass(frozen=True)
class ManagementSettings:
    issuer: str
    local_url: str
    client_id: str
    client_secret: str = field(repr=False)
    gateway_clients: dict = field(default_factory=dict)
    store_path: str = '/var/lib/modulinkr-api/users.sqlite'
    ca_certificate: str = ''
    initial_admin_id: str | None = None

    def __post_init__(self):
        issuer, local = urlsplit(self.issuer), urlsplit(self.local_url)
        if (issuer.scheme != 'https' or not issuer.hostname or issuer.username or issuer.password or issuer.query
                or issuer.fragment or not re.fullmatch(r'/realms/[A-Za-z0-9._-]+', issuer.path)
                or local.scheme not in ('http','https') or local.hostname not in ('127.0.0.1','localhost','::1')
                or local.path not in ('','/') or local.username or local.password or local.query or local.fragment
                or not self.client_id or not self.client_secret or not isinstance(self.gateway_clients, dict)
                or not self.gateway_clients):
            raise ValueError('user_management_configuration_invalid')
        for client, value in self.gateway_clients.items():
            if (not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', client) or not isinstance(value, dict)
                    or not re.fullmatch(r'[0-9a-f]{12}', value.get('deployment_id',''))):
                raise ValueError('user_management_gateway_invalid')
            origin = urlsplit(value.get('origin',''))
            if (origin.scheme != 'https' or not origin.hostname or origin.path or origin.query or origin.fragment
                    or origin.username or origin.password):
                raise ValueError('user_management_gateway_invalid')

    @classmethod
    def load(cls, filename):
        path = Path(filename)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid not in (0,os.getuid()):
            raise ValueError('user_management_configuration_permissions_invalid')
        from .viewer_address import restore
        settings = cls(**json.loads(path.read_text()))
        restore(settings.issuer, settings.gateway_clients)
        return settings


class KeycloakManagement:
    def __init__(self, settings, transport=None, *, identity_mail=None):
        self.settings = settings
        self.identity_mail = identity_mail
        self.realm = urlsplit(settings.issuer).path.rsplit('/',1)[1]
        context = ssl.create_default_context(cafile=settings.ca_certificate or None)
        self.http = httpx.Client(base_url=settings.local_url.rstrip('/'), timeout=httpx.Timeout(15, connect=5),
                                 verify=context, trust_env=False, follow_redirects=False, transport=transport)
        self.lock = threading.RLock()
        self.token = None
        self.token_until = 0
        self.keys = []
        self.keys_until = 0

    def close(self):
        self.token = None
        self.http.close()

    def access_token(self):
        with self.lock:
            if self.token and time.monotonic() < self.token_until:
                return self.token
            try:
                response = self.http.post('/realms/' + self.realm + '/protocol/openid-connect/token',
                    data={'grant_type':'client_credentials'}, auth=(self.settings.client_id,self.settings.client_secret))
                if response.status_code != 200:
                    raise ApiError(503,'user_management_credential_rejected')
                data = response.json()
                if not isinstance(data.get('access_token'),str) or type(data.get('expires_in')) is not int:
                    raise ValueError()
                self.token, self.token_until = data['access_token'], time.monotonic() + max(1,data['expires_in']-15)
                return self.token
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise ApiError(503,'user_provider_unavailable') from None

    def call(self, path='', method='GET', data=None, params=None, expected=(200,), headers=None):
        try:
            response = self.http.request(method, '/admin/realms/' + self.realm + path, json=data, params=params,
                                         headers={'Authorization':'Bearer ' + self.access_token(), **(headers or {})})
            if response.status_code == 401:
                self.token = None
            if response.status_code not in expected:
                if response.status_code == 404:
                    raise ApiError(404,'user_record_missing')
                if response.status_code == 409:
                    raise ApiError(409,'user_record_duplicate')
                if response.status_code == 400:
                    raise ApiError(400,'user_password_policy_rejected' if path.endswith('/reset-password') else 'user_validation_failed')
                raise ApiError(503,'user_provider_unavailable')
            if path == '/users' and method == 'POST' and response.status_code == 201:
                location = urlsplit(response.headers.get('location', '')).path
                # Si el proveedor no identifica la cuenta se consulta el directorio por la solicitud.
                identifier = re.fullmatch(r'(?:/admin/realms/' + re.escape(self.realm) +
                                          r')?/users/([A-Za-z0-9_-]{1,128})/?', location)
                return {'id': identifier[1]} if identifier else None
            if len(response.content) > 16 * 1024 * 1024:
                raise ApiError(503,'user_provider_response_invalid')
            return response.json() if response.content else None
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise ApiError(503,'user_provider_unavailable') from None

    def jwks(self, force=False):
        with self.lock:
            if force or time.monotonic() >= self.keys_until:
                try:
                    response = self.http.get('/realms/' + self.realm + '/protocol/openid-connect/certs')
                    if response.status_code != 200 or len(response.content) > 131072:
                        raise ValueError()
                    self.keys = response.json()['keys']
                    if not isinstance(self.keys,list):
                        raise ValueError()
                    self.keys_until = time.monotonic()+60
                except (ValueError, KeyError, TypeError, httpx.HTTPError):
                    raise ApiError(503,'user_provider_unavailable') from None
            return self.keys

    def verify(self, bearer, principal):
        if not isinstance(bearer,str) or not 1 <= len(bearer) <= 16384:
            raise ApiError(401,'user_identity_required')
        try:
            header = jwt.get_unverified_header(bearer)
            if header.get('alg') != 'RS256' or not isinstance(header.get('kid'),str):
                raise ValueError()
            keys = [key for key in self.jwks() if key.get('kid') == header['kid'] and key.get('kty') == 'RSA']
            if not keys:
                keys = [key for key in self.jwks(force=True) if key.get('kid') == header['kid'] and key.get('kty') == 'RSA']
            if len(keys) != 1:
                raise ValueError()
            claims = jwt.decode(bearer,jwt.PyJWK.from_dict(keys[0]).key,algorithms=['RS256'],
                issuer=self.settings.issuer,audience=AUDIENCE,
                options={'require':['iss','aud','exp','iat','sub','azp','sid','auth_time','modulinkr_deployment_id']})
            client = self.settings.gateway_clients.get(claims['azp'])
            if (not client or claims['modulinkr_deployment_id'] != principal.deployment_id
                    or client['deployment_id'] != principal.deployment_id or principal.purpose != 'gateway_api'
                    or not isinstance(claims['sub'],str) or not isinstance(claims['sid'],str)
                    or type(claims['auth_time']) not in (int,float) or claims['auth_time'] > time.time()+5):
                raise ValueError()
            return claims
        except (jwt.PyJWTError,ValueError,KeyError,TypeError):
            raise ApiError(401,'user_identity_invalid') from None

    @staticmethod
    def user_path(subject):
        if not isinstance(subject,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',subject):
            raise ApiError(400,'user_identifier_invalid')
        return '/users/' + quote(subject,safe='')

    def users(self):
        output = []
        first = 0
        while True:
            page = self.call('/users',params={'first':first,'max':100,'briefRepresentation':'false'})
            if not isinstance(page,list):
                raise ApiError(503,'user_provider_response_invalid')
            output.extend(user for user in page if not user.get('serviceAccountClientId'))
            if len(page) < 100:
                return output
            first += 100
            if first > 10000:
                raise ApiError(503,'user_directory_limit')

    def roles(self, subject):
        return {role['name'] for role in self.call(self.user_path(subject)+'/role-mappings/realm/composite')}

    def set_role(self, subject, name, enabled):
        direct = self.call(self.user_path(subject)+'/role-mappings/realm')
        existing = next((role for role in direct if role['name']==name),None)
        if enabled and existing is None:
            role = self.call('/roles/'+quote(name,safe=''))
            self.call(self.user_path(subject)+'/role-mappings/realm','POST',[role],expected=(204,))
        elif not enabled and existing is not None:
            self.call(self.user_path(subject)+'/role-mappings/realm','DELETE',[existing],expected=(204,))

    def credentials(self, subject):
        return self.call(self.user_path(subject)+'/credentials')

    def sessions(self, subject):
        return self.call(self.user_path(subject)+'/sessions')

    def logout(self, subject):
        self.call(self.user_path(subject)+'/logout','POST',expected=(204,))

    def brute_force_protected(self):
        realm = self.call()
        if not isinstance(realm, dict) or type(realm.get('bruteForceProtected')) is not bool:
            raise ApiError(503, 'user_provider_response_invalid')
        return realm['bruteForceProtected']

    def login_failure(self, subject):
        path = '/attack-detection/brute-force' + self.user_path(subject)
        status = self.call(path)
        if not isinstance(status, dict) or type(status.get('disabled')) is not bool:
            raise ApiError(503, 'user_provider_response_invalid')
        if not status['disabled']:
            return None
        until = status.get('failedLoginNotBefore')
        if type(until) is not int or not 0 < until <= 2**63 - 1:
            raise ApiError(503, 'user_provider_response_invalid')
        return until

    def clear_login_failure(self, subject):
        path = '/attack-detection/brute-force' + self.user_path(subject)
        self.call(path, 'DELETE', expected=(204,))

    def email_available(self, client_id):
        if self.identity_mail is not None:
            return self.identity_mail.available(self.settings.gateway_clients[client_id]['deployment_id'])
        smtp = self.call().get('smtpServer',{})
        return bool(smtp.get('host') and smtp.get('from'))

    def email(self, subject, client_id, actions, recipient):
        binding = self.settings.gateway_clients[client_id]
        path = self.user_path(subject) + '/execute-actions-email'
        params = {'client_id': client_id, 'redirect_uri': binding['origin'] + '/auth/recovery/complete', 'lifespan': 900}
        if self.identity_mail is None:
            self.call(path, 'PUT', actions, params=params, expected=(204,))
            return
        with self.identity_mail.reserve(binding['deployment_id'], recipient) as nonce:
            self.call(path, 'PUT', actions, params=params, expected=(204,),
                      headers={'X-Modulinkr-Identity-Mail': nonce})
