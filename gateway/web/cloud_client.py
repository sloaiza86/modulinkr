"""Cliente HTTPS persistente para las operaciones cerradas de la VM."""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import stat
import threading
import time
from urllib.parse import urlsplit

import httpx
import proxy_settings
import server_endpoint
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

READ_PATHS = frozenset(('locations', 'catalog/nodes', 'measurements/series', 'measurements/statistics', 'measurements/attempts', 'measurements/writes', 'measurements/writes/catalog', 'measurements/last-values',
                        'availability', 'resources', 'events', 'system/status',
                        'quarantine/summary', 'quarantine/records', 'openapi.json', 'identity', 'mqtt/endpoint',
                        'certificates', 'certificates/viewer', 'certificates/service-operations', 'certificates/public-trust-transition', 'updates/catalog', 'updates/server-management'))
WRITE_PATHS = frozenset(('quarantine/deletion-plans', 'quarantine/deletion-plans/confirm',
                         'events/confirmations', 'devices/enrollments', 'identity/renewals',
                         'mqtt/enrollments', 'devices/identity-renewals', 'devices/identity-checks', 'devices/address-assignments', 'mqtt/delegations',
                         'certificates/viewer/requests', 'certificates/mqtt/revocations', 'certificates/service-operations',
                         'certificates/public-trust-transition/ack', 'updates/server-management'))
SMTP_PATHS = frozenset((('GET', 'smtp'), ('POST', 'smtp'), ('POST', 'smtp/test')))
ALARM_PATHS = frozenset((('GET', 'alarms'), ('GET', 'alarms/options'), ('POST', 'alarms/rules'), ('POST', 'alarms/rules/remove'), ('POST', 'alarms/preview')))
MAX_JSON_BYTES = 16 * 1024 * 1024
IDENTITY_DIRECTORY = Path('/etc/modulinkr/api-client')
GATEWAY_RECOVERY_ENROLLMENT_PATH = 'devices/gateway-recovery-enrollments'
GATEWAY_RADIO_SESSIONS_PATH = 'devices/gateway-radio-sessions/reserve'
ACCOUNT_CLEANUP_PATH = 'identity/account-cleanup'
REPORT_ACCESS_PATH = 'identity/report-access'


class CloudError(Exception):
    def __init__(self, code, status=503):
        self.code, self.status = code, status
        super().__init__(code)


@dataclass(frozen=True)
class CloudSettings:
    url: str
    certificate: str
    key: str
    ca_file: str = ''
    trusted_origin: str = ''
    deployment_id: str = ''
    approved_host: str = ''

    def base_url(self):
        if any(ord(character) < 33 or ord(character) == 127 for character in self.url):
            raise CloudError('api_url_invalid', 400)
        try:
            value = urlsplit(self.url)
        except ValueError:
            raise CloudError('api_url_invalid', 400) from None
        if (value.scheme != 'https' or not value.hostname or value.username is not None or value.password is not None
                or value.query or value.fragment or value.path not in ('', '/', '/api/v1', '/api/v1/')
                or not re.fullmatch(r'[A-Za-z0-9_.:\[\]-]+', value.netloc)):
            raise CloudError('api_url_invalid', 400)
        try:
            if value.port is not None and not 1 <= value.port <= 65535:
                raise ValueError()
        except ValueError:
            raise CloudError('api_url_invalid', 400) from None
        return f'https://{value.netloc}/api/v1/'

    def require_trusted_origin(self):
        url = urlsplit(self.base_url())
        if not self.trusted_origin:
            raise CloudError('api_trusted_origin_missing')
        try:
            trusted = urlsplit(CloudSettings(self.trusted_origin, '', '').base_url())
        except CloudError:
            raise CloudError('api_trusted_origin_invalid') from None
        if (url.hostname, url.port or 443) != (self.approved_host or trusted.hostname, trusted.port or 443):
            raise CloudError('api_url_untrusted', 400)

    @classmethod
    def from_environment(cls, *, select=True):
        settings = cls(os.environ.get('MODULINKR_API_URL', ''),
                   os.environ.get('MODULINKR_API_CERT_FILE', str(IDENTITY_DIRECTORY / 'client.pem')),
                   os.environ.get('MODULINKR_API_KEY_FILE', str(IDENTITY_DIRECTORY / 'client.key')),
                   os.environ.get('MODULINKR_API_CA_FILE', ''),
                   os.environ.get('MODULINKR_API_TRUSTED_ORIGIN', ''),
                   os.environ.get('MODULINKR_API_DEPLOYMENT_ID', ''))
        return server_endpoint.selected(settings) if select else settings


def file_signature(settings):
    result = []
    for name in (settings.certificate, settings.key, settings.ca_file):
        if not name:
            result.append(None)
            continue
        try:
            path = Path(name)
            value = path.stat()
            result.append((str(path), value.st_ino, value.st_size, value.st_mtime_ns, value.st_mode, path.is_symlink()))
        except OSError:
            result.append((name, 'missing'))
    return tuple(result)


@lru_cache(maxsize=8)
def _certificate_metadata(certificate, key, signature, purpose):
    try:
        path = Path(key)
        if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode) or path.stat().st_mode & 0o077:
            raise ValueError()
        if Path(certificate).stat().st_size > 32768 or path.stat().st_size > 16384:
            raise ValueError()
        cert = x509.load_pem_x509_certificate(Path(certificate).read_bytes())
        names = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        match = re.fullmatch(re.escape(purpose.replace('_', '-')) + '-([0-9a-f]{12})', names[0].value) if len(names) == 1 else None
        if match is None or match[1] == '000000000000' or len(cert.subject) != 1:
            raise ValueError()
        if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError()
        if set(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) != {ExtendedKeyUsageOID.CLIENT_AUTH}:
            raise ValueError()
        private = serialization.load_pem_private_key(path.read_bytes(), password=None)
        encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        if private.public_key().public_bytes(encoding, form) != cert.public_key().public_bytes(encoding, form):
            raise ValueError()
        return dict(device_uid=match[1], fingerprint=cert.fingerprint(hashes.SHA256()).hex(),
                    expires_at=cert.not_valid_after_utc.isoformat(), not_before=cert.not_valid_before_utc.timestamp(),
                    not_after=cert.not_valid_after_utc.timestamp())
    except (OSError, ValueError, TypeError, IndexError, x509.ExtensionNotFound):
        raise CloudError('api_client_identity_invalid') from None


def certificate_identity(settings, *, require_current=True, purpose='gateway_api'):
    signature = file_signature(settings)
    if not settings.certificate or not settings.key or any(value and value[-1] == 'missing' for value in signature[:2]):
        raise CloudError('api_client_identity_missing')
    result = _certificate_metadata(settings.certificate, settings.key, signature[:2], purpose)
    if require_current and time.time() < result['not_before']:
        raise CloudError('api_client_certificate_not_yet_valid')
    if require_current and time.time() >= result['not_after']:
        raise CloudError('api_client_certificate_expired')
    return result.copy()


def tls_peer_fingerprint(response):
    stream = response.extensions.get('network_stream')
    ssl_object = stream.get_extra_info('ssl_object') if stream is not None else None
    peer = ssl_object.getpeercert(True) if ssl_object is not None else None
    if not peer:
        raise CloudError('certificate_service_peer_unavailable')
    return hashlib.sha256(peer).hexdigest()


class CloudClient:
    def __init__(self, settings, transport=None, *, proxy_configuration=None, pinned_leaf=None):
        self.settings = settings
        base = settings.base_url()
        self.identity = certificate_identity(settings)
        key = Path(settings.key)
        try:
            if not settings.certificate or not settings.key or key.is_symlink() or key.stat().st_mode & 0o077:
                raise ValueError()
            if pinned_leaf is None:
                context = ssl.create_default_context(cafile=settings.ca_file or None)
            else:
                # El primer contacto autenticado solo admite la hoja acreditada por el Servidor.
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.load_verify_locations(cadata=pinned_leaf)
                context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(settings.certificate, settings.key)
        except (OSError, ValueError, ssl.SSLError):
            raise CloudError('api_client_identity_invalid') from None
        try:
            proxy = (proxy_configuration or proxy_settings.load()).httpx_proxy(base) if transport is None else None
        except (OSError, ValueError):
            raise CloudError('proxy_settings_unavailable') from None
        self.session = httpx.Client(base_url=base, verify=context, transport=transport, proxy=proxy,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4, keepalive_expiry=60),
            timeout=httpx.Timeout(20, connect=5, pool=5), trust_env=False, follow_redirects=False,
            headers={'Accept': 'application/json'})

    def _check_identity(self, response):
        uid = self.identity['device_uid']
        deployment = self.settings.deployment_id or uid
        if (response.headers.get('x-modulinkr-gateway-uid') != uid or
                response.headers.get('x-modulinkr-deployment-id') != deployment):
            raise CloudError('api_deployment_mismatch')

    @staticmethod
    def _error(response, body):
        try:
            code = json.loads(body).get('error', {}).get('code', '')
        except (ValueError, AttributeError):
            code = ''
        if not isinstance(code, str) or not re.fullmatch('[a-z][a-z0-9_]{0,95}', code):
            code = 'api_request_rejected'
        return CloudError(code, response.status_code)

    def request(self, method, path, params=None, body=None, actor=None, timeout=None, bearer=None, *, observe_peer=False):
        identity_path = bool((method == 'GET' and re.fullmatch(r'identity/(access|history|me|security|users(?:/[A-Za-z0-9_-]{1,128}/(?:photo|login-lock))?)',path)) or (method == 'POST' and re.fullmatch(r'identity/(?:viewer-address|operations/[a-z_]{1,32})',path)))
        recovery_path = bool((method == 'GET' and re.fullmatch(r'identity/recovery-policy/[a-z][a-z0-9_-]{0,63}',path)) or (method == 'POST' and path == 'identity/recovery'))
        gateway_recovery_enrollment = method == 'POST' and path == GATEWAY_RECOVERY_ENROLLMENT_PATH
        gateway_recovery_invitation = method == 'POST' and path == GATEWAY_RECOVERY_ENROLLMENT_PATH + '/invitation'
        gateway_recovery_observations = method == 'POST' and path == GATEWAY_RECOVERY_ENROLLMENT_PATH + '/observations'
        gateway_recovery_transition = method == 'POST' and re.fullmatch(
            GATEWAY_RECOVERY_ENROLLMENT_PATH + r'/[1-9][0-9]{0,2}/transition', path)
        gateway_recovery_path = (gateway_recovery_enrollment or gateway_recovery_invitation
                                 or gateway_recovery_observations or gateway_recovery_transition
                                 or method == 'POST' and path == 'devices/equipment-registry-radio')
        gateway_radio_sessions = method == 'POST' and path == GATEWAY_RADIO_SESSIONS_PATH
        account_cleanup = path == ACCOUNT_CLEANUP_PATH and method in ('GET', 'POST')
        if account_cleanup and (params is not None or actor is not None or bearer is not None
                or (body is not None if method == 'GET' else
                    not isinstance(body, dict) or set(body) != {'id'} or not isinstance(body['id'], str))):
            raise CloudError('api_operation_invalid', 400)
        report_access = path == REPORT_ACCESS_PATH
        if report_access and (method != 'POST' or params is not None or actor is not None or bearer is not None
                or not isinstance(body, dict) or set(body) != {'actor'} or not isinstance(body['actor'], str)
                or not re.fullmatch('[a-f0-9]{64}:[a-f0-9]{64}', body['actor'])):
            raise CloudError('api_operation_invalid', 400)
        address_operation = method == 'POST' and path == 'server-address'
        address_admin = False
        if address_operation:
            action = body.get('action') if isinstance(body, dict) else None
            fields = {'action', 'request_id'}
            if action == 'prepare':
                fields.update(('previous', 'host'))
            address_admin = action in ('prepare', 'apply')
            if (action not in ('prepare', 'apply', 'status', 'confirm', 'cancel')
                    or params is not None or actor is not None or set(body) != fields
                    or not isinstance(body['request_id'], str) or not re.fullmatch('[a-f0-9]{32}', body['request_id'])
                    or not address_admin and bearer is not None):
                raise CloudError('api_operation_invalid', 400)
            self.settings.require_trusted_origin()
        schedules = path == 'updates/schedules'
        schedule_admin = False
        if schedules:
            if actor is not None:
                raise CloudError('api_operation_invalid', 400)
            if method == 'GET':
                if (body is not None or bearer is not None or not isinstance(params, dict)
                        or set(params) != {'operation_id'} or not isinstance(params['operation_id'], str)
                        or not re.fullmatch('[a-f0-9]{32}', params['operation_id'])):
                    raise CloudError('api_operation_invalid', 400)
            elif (method != 'POST' or params is not None or not isinstance(body, dict)
                    or body.get('action') not in ('reserve', 'cancel', 'execute')
                    or (body['action'] == 'execute' and bearer is not None)):
                raise CloudError('api_operation_invalid', 400)
            else:
                schedule_admin = body['action'] in ('reserve', 'cancel')
        certificate_admin_path = method == 'POST' and path in ('certificates/mqtt/revocations', 'certificates/service-operations')
        smtp_path = (method, path) in SMTP_PATHS
        diagnostics = method in ('GET', 'POST') and path == 'diagnostics/services'
        integrations = ((method == 'GET' and path in ('external-mqtt/status', 'external-database/status', 'external-mcp/status',
                                                 'external-mcp/directory'))
                        or (method == 'POST' and path in ('external-mqtt/clients', 'external-mqtt/preview',
                                                          'external-database/clients', 'external-mcp/clients',
                                                          'external-mcp/preview', 'external-mcp/connect'))
                        or (method == 'PUT' and path in ('external-mqtt/settings', 'external-mcp/settings'))
                        or (method == 'DELETE' and re.fullmatch(r'external-mcp/clients/mcp_[0-9a-f]{24}', path))
                        or (method == 'DELETE' and re.fullmatch(r'external-(?:database|mqtt)/clients/[a-z][a-z0-9_]{0,62}', path)))
        command = method == 'POST' and re.fullmatch(r'external-(?:mqtt|mcp)/commands/(?:claim|[0-9a-f]{32}/result)', path)
        if (integrations or command or diagnostics) and (params is not None or actor is not None or command and bearer is not None
                or (not isinstance(body, dict) if method in ('PUT', 'POST') else body is not None)):
            raise CloudError('api_operation_invalid', 400)
        alarm_path = (method, path) in ALARM_PATHS or (method == 'GET' and re.fullmatch(r'alarms/episodes/[0-9a-f]{32}', path))
        node_config_list = re.fullmatch(r'node-configurations/[1-9][0-9]{0,2}/revisions', path)
        node_config_revision = re.fullmatch(r'node-configurations/[1-9][0-9]{0,2}/revisions/[1-9][0-9]{0,18}(/restore)?', path)
        activation = re.fullmatch(r'node-configurations/([1-9][0-9]{0,2})/activation', path)
        activation_recovery = path == 'node-configurations/activations'
        if activation_recovery and (method != 'GET' or params is not None or actor is not None
                                    or body is not None or bearer is not None):
            raise CloudError('api_operation_invalid', 400)
        if activation and (int(activation[1]) > 254 or method not in ('GET', 'PUT')
                           or params is not None or actor is not None
                           or (not isinstance(body, dict) if method == 'PUT' else body is not None)):
            raise CloudError('api_operation_invalid', 400)
        node_config_admin = activation or node_config_revision and method == ('POST' if node_config_revision[1] else 'GET')
        node_config_path = activation_recovery or (node_config_list and method in ('GET', 'POST')) or node_config_admin
        replacement_authority = method == 'GET' and path == 'node-replacement-tickets/authority'
        replacement_admin = (method == 'GET' and re.fullmatch(
            r'node-replacement-tickets/operations/[0-9a-f]{32}/applied', path)) or (
            method == 'POST' and re.fullmatch(
                r'node-replacement-tickets/(?:nodes/[1-9][0-9]{0,2}|operations/[0-9a-f]{32}/'
                r'(?:commit|resume|mqtt-identity|mqtt-ack|mqtt-cutover-ack|mqtt-prepare-cutover|mqtt-commit|'
                r'mqtt-resume/(?:prepare|commit)))', path))
        replacement_runtime = method == 'POST' and re.fullmatch(
            r'node-replacement-tickets/operations/[0-9a-f]{32}/(?:welcome|relay-admission)', path)
        replacement_path = replacement_authority or replacement_admin or replacement_runtime
        if not (identity_path or address_operation or account_cleanup or report_access or recovery_path or gateway_recovery_path or gateway_radio_sessions
                or integrations or command or smtp_path or alarm_path or node_config_path or replacement_path or schedules or diagnostics
                or (method == 'GET' and path in READ_PATHS) or (method == 'POST' and path in WRITE_PATHS)):
            raise CloudError('api_operation_invalid', 400)
        if replacement_path and (params is not None or (not isinstance(body, dict) if method == 'POST' else body is not None)):
            raise CloudError('api_operation_invalid', 400)
        if ((gateway_recovery_path or gateway_radio_sessions) and (params is not None or not isinstance(body, dict))
                or gateway_radio_sessions and (bearer is not None or actor is not None)):
            raise CloudError('api_operation_invalid', 400)
        if replacement_runtime and actor is None:
            raise CloudError('operator_identity_invalid', 400)
        if path == 'identity/history' and (params is not None or body is not None):
            raise CloudError('api_operation_invalid', 400)
        if alarm_path and (params is not None or (method == 'GET' and body is not None)
                           or (method == 'POST' and not isinstance(body, dict))):
            raise CloudError('api_operation_invalid', 400)
        headers = {}
        server_admin_path = method == 'POST' and path == 'updates/server-management'
        if (identity_path or address_admin or certificate_admin_path or integrations or smtp_path or alarm_path or server_admin_path
                or node_config_admin or replacement_admin or gateway_recovery_invitation or schedule_admin or diagnostics
                or gateway_recovery_transition and bearer is not None):
            if not isinstance(bearer,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,16384}',bearer):
                raise CloudError('user_identity_required',401)
            if self.settings.approved_host:
                selection = server_endpoint.read(Path(self.settings.certificate).parent)
                if selection.get('operation', {}).get('phase') == 'confirming':
                    raise CloudError('server_address_pending', 503)
            headers['Authorization'] = 'Bearer ' + bearer
        if (bearer is not None or account_cleanup or report_access or command or recovery_path or gateway_recovery_path or gateway_radio_sessions
                or node_config_path or replacement_path or schedules
                or path in ('updates/catalog', 'certificates/public-trust-transition',
                            'certificates/public-trust-transition/ack')):
            self.settings.require_trusted_origin()
        if actor is not None:
            if not re.fullmatch('[0-9a-f]{64}', actor):
                raise CloudError('operator_identity_invalid', 400)
            headers['X-Modulinkr-Actor'] = actor
        try:
            options = {'timeout': timeout} if timeout is not None else {}
            with self.session.stream(method, path, params=params, json=body, headers=headers, **options) as response:
                peer = tls_peer_fingerprint(response) if observe_peer and response.status_code == 200 else None
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_JSON_BYTES:
                        raise CloudError('api_response_too_large')
                if response.status_code != 200:
                    raise self._error(response, data[:8192])
                if response.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
                    raise CloudError('api_response_invalid')
                self._check_identity(response)
                value = json.loads(data)
                return (value, peer) if observe_peer else value
        except CloudError:
            raise
        except (ValueError, httpx.HTTPError):
            raise CloudError('api_unavailable') from None

    @contextmanager
    def update_package(self, component, digest):
        if component not in {'gateway', 'nodes', 'radio'} or not re.fullmatch('[a-f0-9]{64}', digest):
            raise CloudError('api_operation_invalid', 400)
        self.settings.require_trusted_origin()
        try:
            with self.session.stream('GET', f'updates/packages/{component}/{digest}',
                                     timeout=httpx.Timeout(135, connect=5, pool=5)) as response:
                if response.status_code != 200:
                    raise CloudError('update_package_unavailable', response.status_code)
                self._check_identity(response)
                if response.headers.get('content-type') != 'application/octet-stream':
                    raise CloudError('api_response_invalid')
                yield response.iter_bytes()
        except httpx.HTTPError:
            raise CloudError('update_package_unavailable') from None

    def export(self, params):
        """El contexto debe cerrarse también si se cancela la descarga del navegador."""
        from contextlib import contextmanager

        @contextmanager
        def response_context():
            try:
                with self.session.stream('GET', 'measurements/export', params=params) as response:
                    if response.status_code != 200:
                        data = bytearray()
                        for chunk in response.iter_bytes(chunk_size=8192):
                            data.extend(chunk)
                            if len(data) >= 8192:
                                break
                        raise self._error(response, data[:8192])
                    if response.headers.get('content-type', '').split(';')[0].strip() != 'text/csv':
                        raise CloudError('api_response_invalid')
                    self._check_identity(response)
                    yield response
            except CloudError:
                raise
            except httpx.HTTPError:
                raise CloudError('api_unavailable') from None
        return response_context()

    def close(self):
        self.session.close()


class SharedCloudClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.current = None

    @contextmanager
    def lease(self, settings=None, expected_uid=None):
        settings = settings or CloudSettings.from_environment()
        signature = (file_signature(settings), proxy_settings.file_revision())
        with self.lock:
            previous = self.current
            if previous is None or settings != previous['settings'] or signature != previous['signature']:
                client = CloudClient(settings)
                self.current = dict(client=client, settings=settings, signature=signature, active=0, retired=False)
                if previous is not None:
                    previous['retired'] = True
                    if previous['active'] == 0: previous['client'].close()
            entry = self.current
            # La validez se comprueba sin volver a analizar PEM en cada consulta.
            identity = entry['client'].identity
            now = time.time()
            if now < identity['not_before']:
                raise CloudError('api_client_certificate_not_yet_valid')
            if now >= identity['not_after']:
                raise CloudError('api_client_certificate_expired')
            if expected_uid is not None and identity['device_uid'] != expected_uid:
                raise CloudError('api_gateway_identity_mismatch')
            entry['active'] += 1
        try:
            yield entry['client']
        finally:
            with self.lock:
                entry['active'] -= 1
                if entry['retired'] and entry['active'] == 0: entry['client'].close()

    def close(self):
        with self.lock:
            if self.current is not None:
                self.current['retired'] = True
                if self.current['active'] == 0: self.current['client'].close()
                self.current = None
