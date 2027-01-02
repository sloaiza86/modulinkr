"""Identidad física nueva para un Gateway que conserva su despliegue."""

import base64
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import stat
import time
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import cloud_identity
from cloud_client import CloudClient, CloudError, CloudSettings
from identity_session import IdentitySettings
from keycloak_auth import AuthenticationError
from setup_ssh import FINGERPRINT, host_address
from setup_state import SetupError, https_origin


_UID = re.compile(r'[0-9a-f]{12}\Z')
_OPERATION = re.compile(r'[0-9a-f]{32}\Z')
_SCOPE = ('operation_id', 'deployment_id', 'previous_device_uid', 'device_uid')
_PURPOSES = ('gateway_api', 'gateway_mqtt')
_PROOF = b'modulinkr-gateway-replacement-v1\0'
_MODES = {'native': 'native', 'compose': 'compose', 'container': 'compose', 'cohosted': 'compose'}
_MAX_DOCUMENT = 256 * 1024
_INVALID = 'gateway_replacement_request_invalid'
_PROFILE = 'gateway_replacement_profile_invalid'


_REMOTE_PROFILE = r"""
from contextlib import closing
import json
import os
from pathlib import Path
import pwd
import re
import sqlite3
import stat
import sys

def read(name, account=None, allow_public=False):
    path = Path(name)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    owners = {0, pwd.getpwnam(account).pw_uid} if account else {0}
    with os.fdopen(descriptor, 'rb') as handle:
        info = os.fstat(handle.fileno())
        mask = 0o022 if allow_public else 0o077
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in owners or info.st_mode & mask
                or info.st_nlink != 1 or not 0 < info.st_size <= 65536):
            raise ValueError()
        value = handle.read(65537)
        if len(value) != info.st_size:
            raise ValueError()
        return value.decode()

def current_gateway(registry, deployment, backup_uid):
    original = registry.execute('''SELECT 1 FROM certificates
        WHERE deployment_id=? AND device_uid=? AND purpose='gateway_api' LIMIT 1''',
        (deployment, deployment)).fetchone()
    if original is None:
        return None
    current = deployment
    belongs = current == backup_uid
    for previous, candidate in registry.execute('''SELECT previous_device_uid, device_uid FROM gateway_replacements
            WHERE deployment_id=? AND state='activated' ORDER BY rowid''', (deployment,)):
        if (previous != current or not isinstance(candidate, str) or re.fullmatch('[0-9a-f]{12}', candidate) is None
                or candidate == '000000000000'):
            return None
        current = candidate
        belongs = belongs or current == backup_uid
    binding = registry.execute('''SELECT device_uid FROM mqtt_bindings
        WHERE deployment_id=? AND purpose='gateway_mqtt' AND publisher_id=255''', (deployment,)).fetchone()
    return current if belongs and binding == (current,) else None

def profile(request):
    current = json.loads(read('/var/lib/modulinkr-keycloak/install.json'))
    configuration = json.loads(read('/etc/modulinkr/user-management.json', 'modulinkr-api'))
    client = 'gateway-' + request['deployment_id']
    binding = configuration['gateway_clients'][client]
    if (current['hostname'] != request['server_host'] or binding['deployment_id'] != request['deployment_id']
            or binding['origin'] != request['gateway_origin']):
        raise ValueError()
    identity = json.loads(read('/etc/modulinkr-keycloak/gateways/' + client + '.json'))
    if (identity['client_id'] != client or identity['public_origin'] != binding['origin']
            or identity['issuer'] != configuration['issuer']):
        raise ValueError()
    if 'backup_device_uid' in request:
        directory = '/var/lib/modulinkr-api' if request['mode'] == 'native' else '/var/lib/modulinkr/api'
        path = Path(directory) / 'identities.sqlite'
        status = path.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(status.st_mode) or status.st_nlink != 1
                or stat.S_IMODE(status.st_mode) != 0o600):
            raise ValueError()
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as registry:
            registry.execute('BEGIN')
            owner = current_gateway(registry, request['deployment_id'], request['backup_device_uid'])
        if owner is None:
            return {'error': {'code': 'gateway_replacement_previous_unknown'}}
        return {'device_uid': owner}
    ca_path = ('/etc/modulinkr-bootstrap/tls-ca.pem' if request['mode'] == 'native'
               else '/etc/modulinkr/server-tls/service-ca.pem')
    return {'identity': identity, 'server_ca': read(ca_path, allow_public=True)}

if __name__ == '__main__':
    try:
        result = profile(json.load(sys.stdin))
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error):
        result = {'error': {'code': 'gateway_replacement_profile_invalid'}}
    print(json.dumps(result, separators=(',', ':')))
"""


_REMOTE_PROGRAM = r"""
import json
import os
from pathlib import Path
import re
import stat
import subprocess

request = json.loads(REQUEST)
action = request['action']
mode = request['mode']
payload = request['payload']
profile = PROFILE
environment = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8'}
state = Path('/var/lib/modulinkr-bootstrap')
native_mark = state / 'installation.json'
compose_mark = state / 'compose-installation.json'

def installed(path):
    if not path.exists() and not path.is_symlink():
        return False
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise ValueError()
    return True

def run(args, data=None, cwd=None, timeout=15):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=environment, cwd=cwd, timeout=timeout, check=False)

try:
    if os.geteuid() or mode not in ('native', 'compose'):
        raise ValueError()
    native, compose = installed(native_mark), installed(compose_mark)
    if (native, compose) != (mode == 'native', mode == 'compose'):
        result = {'error': {'code': 'gateway_replacement_server_mode_mismatch'}}
    else:
        if mode == 'compose':
            docker = ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']
            listing = run(docker + ['ps', '--filter', 'label=com.docker.compose.project=modulinkr-server',
                                    '--filter', 'label=com.docker.compose.service=api', '--quiet', '--no-trunc'])
            containers = listing.stdout.decode('ascii').splitlines()
            if listing.returncode or len(containers) != 1 or not re.fullmatch('[a-f0-9]{64}', containers[0]):
                raise ValueError()
            prefix = docker + ['exec', '-i', '--workdir', '/opt/modulinkr', '--user',
                               '0' if action == 'profile' else 'modulinkr-api', containers[0]]
            python = '/usr/bin/python3' if action == 'profile' else '/opt/modulinkr/.venv/bin/python'
        else:
            prefix = [] if action == 'profile' else ['/usr/sbin/runuser', '-u', 'modulinkr-api', '--']
            python = '/usr/bin/python3' if action == 'profile' else '/opt/modulinkr/api/.venv/bin/python'
        if action == 'profile':
            arguments = ['-I', '-c', profile]
        elif action in ('prepare-gateway-replacement', 'activate-gateway-replacement', 'reserve-gateway-radio-sessions',
                        'inspect-gateway-radio-recovery'):
            arguments = ['-m', 'api.admin', action]
        else:
            raise ValueError()
        command = run(prefix + [python] + arguments, json.dumps(payload).encode(),
                      cwd='/opt/modulinkr' if mode == 'native' else None, timeout=90)
        if len(command.stdout) > 262144:
            raise ValueError()
        result = json.loads(command.stdout)
        if not isinstance(result, dict) or command.returncode and 'error' not in result:
            raise ValueError()
except (OSError, TypeError, ValueError, subprocess.SubprocessError):
    result = {'error': {'code': 'gateway_replacement_server_unavailable'}}
print(json.dumps(result, separators=(',', ':')))
"""


def _remote(command, mode, action, data):
    request = json.dumps({'action': action, 'mode': mode, 'payload': data}, separators=(',', ':'))
    program = (f'REQUEST = {request!r}\nPROFILE = {_REMOTE_PROFILE!r}\n' + _REMOTE_PROGRAM).encode()
    raw = command('run', program, timeout=115)
    if len(raw) > _MAX_DOCUMENT:
        raise SetupError('gateway_replacement_response_invalid')
    try:
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        error = result.get('error')
        if error:
            code = error.get('code') if isinstance(error, dict) else None
            if isinstance(code, str) and re.fullmatch(r'gateway_(?:replacement|radio_sessions|recovery)_[a-z_]{1,64}', code):
                raise SetupError(code)
            raise ValueError()
    except SetupError:
        raise
    except (TypeError, ValueError):
        raise SetupError('gateway_replacement_response_invalid') from None
    return result


def _json(path, value):
    cloud_identity.write_atomic(path, json.dumps(value, sort_keys=True, separators=(',', ':')).encode(), 0o600)


def _read(path, maximum=_MAX_DOCUMENT, *, confidential=True):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & (0o077 if confidential else 0o022) or not 0 < info.st_size <= maximum):
            raise SetupError('gateway_replacement_storage_unavailable')
        data = source.read(maximum + 1)
        if len(data) != info.st_size:
            raise SetupError('gateway_replacement_storage_unavailable')
        return data


def _directory(path):
    directory = cloud_identity.private_directory(path)
    if directory.lstat().st_uid != os.geteuid():
        raise SetupError('gateway_replacement_storage_unavailable')
    return directory


def _seal_stage(stage, paths):
    # Las solicitudes y las claves deben sobrevivir a un reinicio después del corte remoto.
    for path in (*paths.values(), stage, stage.parent):
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


@contextmanager
def _lock(stage):
    path = stage / 'operation.lock'
    descriptor = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, 'r+b') as lock:
        info = os.fstat(lock.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & 0o077):
            raise SetupError('gateway_replacement_storage_unavailable')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SetupError('gateway_replacement_busy') from None
        yield


def _scope(previous_uid, deployment_id, new_uid, operation_id):
    ids = (deployment_id, previous_uid, new_uid)
    if (not all(isinstance(value, str) and value != '000000000000' and _UID.fullmatch(value) for value in ids)
            or not isinstance(operation_id, str) or not _OPERATION.fullmatch(operation_id)):
        raise SetupError(_INVALID)
    return dict(zip(_SCOPE, (operation_id, *ids), strict=True))


def _validated_pin(remote, fingerprint):
    pin = getattr(remote, 'fingerprint', None)
    if (not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint)
            or not isinstance(pin, str) or not FINGERPRINT.fullmatch(pin)
            or not hmac.compare_digest(pin, fingerprint)):
        raise SetupError('setup_host_unverified')


def _staged_requests(stage, uid):
    paths = {role: _directory(stage / key) for role, key in zip(_PURPOSES, ('api', 'mqtt'), strict=True)}
    request = {}
    for (role, directory), prefix in zip(paths.items(), ('api', 'mqtt'), strict=True):
        key = directory / 'client.key'
        if key.exists() or key.is_symlink():
            _read(key, 16384)
        cloud_identity.create_request(directory, uid, role)
        request[prefix + '_csr'] = _read(directory / 'request.csr', 16384, confidential=False).decode('ascii')
    return paths, request


def _check_scope(receipt, context):
    if not isinstance(receipt, dict) or any(receipt.get(key) != value for key, value in context.items()):
        raise SetupError('gateway_replacement_response_invalid')


def _prepared(receipt, scope, request, paths):
    _check_scope(receipt, scope)
    try:
        if receipt['state'] != 'prepared' or type(receipt['expires_at']) is not int:
            raise ValueError()
        if not isinstance(receipt['challenge'], str) or not 1 <= len(receipt['challenge']) <= 8192:
            raise ValueError()
        challenge = base64.b64decode(receipt['challenge'], validate=True)
        message = json.loads(challenge)
        expected = {**scope, 'expires_at': receipt['expires_at'],
                    'api_csr_hash': hashlib.sha256(request['api_csr'].encode()).hexdigest(),
                    'mqtt_csr_hash': hashlib.sha256(request['mqtt_csr'].encode()).hexdigest()}
        if (not isinstance(message, dict) or set(message) != {*expected, 'nonce'}
                or any(message.get(key) != value for key, value in expected.items())
                or not isinstance(message['nonce'], str) or not re.fullmatch(r'[0-9a-f]{64}', message['nonce'])):
            raise ValueError()
        signatures = {}
        for (role, directory), prefix in zip(paths.items(), ('api', 'mqtt'), strict=True):
            certificate = directory / 'client.pem'
            authority = directory / 'issuer-root.pem'
            for name, target in ((prefix + '_certificate', certificate), (prefix + '_issuer_root', authority)):
                value = receipt[name]
                if not isinstance(value, str) or not value.isascii() or not 1 <= len(value) <= 32768:
                    raise ValueError()
                cloud_identity.write_atomic(target, value.encode(), 0o600)
            cloud_identity.validate_client_certificate(certificate, directory / 'client.key', authority,
                                                       scope['device_uid'], role)
            key = serialization.load_pem_private_key(_read(directory / 'client.key', 16384), password=None)
            if not isinstance(key, ec.EllipticCurvePrivateKey):
                raise ValueError()
            signature = key.sign(_PROOF + role.encode() + b'\0' + challenge, ec.ECDSA(hashes.SHA256()))
            signatures[prefix + '_signature'] = base64.b64encode(signature).decode()
        return signatures
    except (KeyError, OSError, TypeError, ValueError, CloudError):
        raise SetupError('gateway_replacement_credentials_invalid') from None


def _service_root(host):
    return 'https://' + (f'[{host}]' if ':' in host else host)


def current_gateway_for_backup(remote, mode, backup_uid, deployment, *, origin, server_host):
    _validated_pin(remote, remote.fingerprint)
    if mode not in ('native', 'compose') or any(not isinstance(value, str) or not _UID.fullmatch(value)
                                                or value == '000000000000' for value in (backup_uid, deployment)):
        raise SetupError(_INVALID)
    request = {'mode': mode, 'deployment_id': deployment, 'backup_device_uid': backup_uid,
               'gateway_origin': https_origin(origin).removesuffix(':443'), 'server_host': host_address(server_host)}
    with remote.connect() as command:
        result = _remote(command, mode, 'profile', request)
    uid = result.get('device_uid')
    if set(result) != {'device_uid'} or not isinstance(uid, str) or not _UID.fullmatch(uid) or uid == '000000000000':
        raise SetupError(_PROFILE)
    return uid


def reserve_restored_gateway_sessions(remote, mode, deployment, device_uid, request):
    _validated_pin(remote, remote.fingerprint)
    if mode not in ('native', 'compose') or any(not isinstance(value, str) or not _UID.fullmatch(value)
                                                or value == '000000000000' for value in (deployment, device_uid)):
        raise SetupError(_INVALID)
    if not isinstance(request, dict) or request.keys() != {'installation_id', 'request_id', 'minimum_boot'}:
        raise SetupError('gateway_radio_sessions_request_invalid')
    payload = {**request, 'mode': 'restore', 'deployment_id': deployment, 'device_uid': device_uid}
    with remote.connect() as command:
        return _remote(command, mode, 'reserve-gateway-radio-sessions', payload)


def verify_restored_radio_recovery(remote, mode, context, *, deployment, device_uid, current_key):
    _validated_pin(remote, remote.fingerprint)
    invitation = context.invitation
    if mode not in ('native', 'compose') or (invitation.deployment, invitation.gateway) != (deployment, device_uid):
        raise SetupError('gateway_recovery_identity_changed')
    request = {'deployment_id': deployment, 'device_uid': device_uid, 'operation_id': invitation.operation}
    with remote.connect() as command:
        result = _remote(command, mode, 'inspect-gateway-radio-recovery', request)
    digest = result.get('committed_radio_key_sha256')
    if (set(result) != {'previous_device_uid', 'generation', 'authority_public_key', 'committed_radio_key_sha256'}
            or result['previous_device_uid'] != invitation.previous_gateway or type(result['generation']) is not int
            or result['generation'] != invitation.generation or result['authority_public_key'] != context.authority.hex()
            or (digest is not None and (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)))):
        raise SetupError('gateway_recovery_identity_changed')
    radio_key = context.radio_key if context.radio_key is not None else current_key
    if digest is not None and not hmac.compare_digest(hashlib.sha256(radio_key).hexdigest(), digest):
        raise SetupError('gateway_recovery_profile_invalid')


def _profile(command, mode, stage, scope, origin, server_host, api_directory):
    result = _remote(command, mode, 'profile', {'mode': mode, 'deployment_id': scope['deployment_id'],
                                                'gateway_origin': origin, 'server_host': server_host})
    try:
        if set(result) != {'identity', 'server_ca'} or not isinstance(result['identity'], dict):
            raise ValueError()
        ca = result['server_ca']
        if not isinstance(ca, str) or not ca.isascii() or not 1 <= len(ca) <= 32768:
            raise ValueError()
        x509.load_pem_x509_certificates(ca.encode())
        ca_file = api_directory / 'server-ca.pem'
        cloud_identity.write_atomic(ca_file, ca.encode(), 0o600)
        profile = IdentitySettings(**result['identity'], ca_certificate=str(ca_file))
        service_base = _service_root(server_host)
        if (profile.client_id != 'gateway-' + scope['deployment_id'] or profile.public_origin != origin
                or profile.issuer != service_base + '/realms/modulinkr'):
            raise ValueError()
        trust = ssl.create_default_context(cafile=str(ca_file))
        with httpx.Client(verify=trust, trust_env=False, follow_redirects=False, timeout=8) as client:
            response = client.get(profile.issuer + '/.well-known/openid-configuration')
            document = response.json()
            if (not response.is_success or not isinstance(document, dict) or document.get('issuer') != profile.issuer):
                raise ValueError()
        identity_path = stage / 'identity.json'
        _json(identity_path, profile.__dict__)
        api = service_base + ':8444/api/v1'
        _json(api_directory / 'endpoint.json', {'url': api, 'trusted_origin': api,
                                                'deployment_id': scope['deployment_id']})
        return identity_path, CloudSettings(api, str(api_directory / 'client.pem'), str(api_directory / 'client.key'),
                                            str(ca_file), api, scope['deployment_id'])
    except (KeyError, OSError, TypeError, ValueError, httpx.HTTPError, AuthenticationError):
        raise SetupError(_PROFILE) from None


def _mqtt_connect(host, port, directory):
    context = ssl.create_default_context(cafile=str(directory / 'broker-ca.pem'))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(directory / 'client.pem'), str(directory / 'client.key'))
    client = ('ml-replacement-' + secrets.token_hex(6)).encode()
    request = b'\x00\x04MQTT\x04\x02\x00\x0a' + len(client).to_bytes(2, 'big') + client
    with socket.create_connection((host, port), timeout=7) as connection:
        with context.wrap_socket(connection, server_hostname=host) as tls:
            tls.sendall(b'\x10' + bytes([len(request)]) + request)
            with tls.makefile('rb') as stream:
                if stream.read(4) != b'\x20\x02\x00\x00':
                    raise ValueError()
            tls.sendall(b'\xe0\x00')


def _verify(stage, scope, configuration, mqtt):
    try:
        api = CloudClient(configuration)
        try:
            identity = api.request('GET', 'identity', timeout=12)
            status = api.request('GET', 'system/status', timeout=12)
            broker = api.request('GET', 'mqtt/endpoint', timeout=12)
            activations = api.request('GET', 'node-configurations/activations', timeout=12)
        finally:
            api.close()
        if (not all(isinstance(value, dict) for value in (identity, status, broker, activations))
                or set(activations) != {'deployment_id', 'changes'} or not isinstance(activations['changes'], list)
                or activations['deployment_id'] != scope['deployment_id']
                or identity['deployment_id'] != scope['deployment_id'] or identity['device_uid'] != scope['device_uid']
                or identity.get('purpose') != 'gateway_api' or status.get('connected') is not True
                or status.get('current') is not True or broker['deployment_id'] != scope['deployment_id']
                or broker.get('mtls_enabled') is not True):
            raise ValueError()
        host, port, authority = host_address(broker['host']), broker['port'], broker['server_ca']
        if (host != urlsplit(configuration.base_url()).hostname
                or type(port) is not int or not 1 <= port <= 65535 or not isinstance(authority, str)
                or not authority.isascii() or not 1 <= len(authority) <= 32768):
            raise ValueError()
        x509.load_pem_x509_certificates(authority.encode())
        cloud_identity.write_atomic(mqtt / 'broker-ca.pem', authority.encode(), 0o600)
        _mqtt_connect(host, port, mqtt)
        public = cloud_identity.validate_client_certificate(mqtt / 'client.pem', mqtt / 'client.key',
                                                            mqtt / 'issuer-root.pem', scope['device_uid'], 'gateway_mqtt')
        _json(mqtt / 'metadata.json', {**public, 'state': 'installed', 'purpose': 'gateway_mqtt', 'broker': broker})
        connection = stage / 'mqtt-connection.json'
        _json(connection, {'host': host, 'port': port})
        return connection, activations['changes']
    except (KeyError, OSError, TypeError, ValueError, CloudError):
        raise SetupError('gateway_replacement_verification_failed') from None


def replace_gateway(remote, mode, previous_uid, deployment_id, new_uid, *, stage, expected_ssh_fingerprint,
                    gateway_origin, server_host, operation_id):
    scope = _scope(previous_uid, deployment_id, new_uid, operation_id)
    _validated_pin(remote, expected_ssh_fingerprint)
    if not isinstance(mode, str) or mode not in _MODES:
        raise SetupError(_INVALID)
    mode = _MODES[mode]
    server_host = host_address(server_host)
    origin = https_origin(gateway_origin).removesuffix(':443')
    stage = _directory(stage)
    inputs = {**scope, 'mode': mode, 'server_host': server_host, 'gateway_origin': origin,
              'ssh_fingerprint': expected_ssh_fingerprint}
    with _lock(stage):
        intent = stage / 'intent.json'
        if intent.exists() or intent.is_symlink():
            if json.loads(_read(intent)) != inputs:
                raise SetupError('gateway_replacement_operation_conflict')
        else:
            _json(intent, inputs)
        paths, request = _staged_requests(stage, new_uid)
        api_directory, mqtt_directory = (paths[role] for role in _PURPOSES)
        prepared_path = stage / 'prepared.json'
        _seal_stage(stage, paths)
        with remote.connect() as command:
            identity_path, configuration = _profile(command, mode, stage, scope, origin, server_host, api_directory)
            receipt = _remote(command, mode, 'prepare-gateway-replacement', {**scope, **request})
            _check_scope(receipt, scope)
            already_activated = receipt.get('state') in {'completed', 'broker_pending'}
            if already_activated:
                if not prepared_path.is_file():
                    raise SetupError('gateway_replacement_stage_missing')
                prepared = json.loads(_read(prepared_path))
            else:
                prepared = receipt
            signatures = _prepared(prepared, scope, request, paths)
            if not already_activated:
                if time.time() >= prepared['expires_at']:
                    raise SetupError('gateway_replacement_expired')
                _json(prepared_path, prepared)
                _seal_stage(stage, paths)
                receipt = _remote(command, mode, 'activate-gateway-replacement', {**scope, **signatures})
                _check_scope(receipt, scope)
            state = receipt.get('state')
            if state not in {'completed', 'broker_pending'}:
                raise SetupError('gateway_replacement_response_invalid')
        result = {**scope, 'state': state}
        if state == 'completed':
            connection, changes = _verify(stage, scope, configuration, mqtt_directory)
            result.update(api_directory=api_directory, mqtt_directory=mqtt_directory,
                          identity_path=identity_path, connection_path=connection, node_activations=changes)
        return result
