"""Identidad SSH reservada a las copias automáticas del Servidor."""

import base64
from contextlib import contextmanager, suppress
import fcntl
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
from threading import Timer
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backup_server_installation import bundle_material
from backup_store import HANDLE, _atomic_json, _lock_upload, _private_directory, _read_json, sync_directory
from server_backup_transport import CHUNK_SIZE, FINGERPRINT, MAX_TRANSFER, SERVER_MEMBER, installation_member
from setup_ssh import FINGERPRINT as SSH_FINGERPRINT, host_address, matching_key, scan_host
from setup_state import DEFAULT_IDENTITY, SetupError


USERNAME = 'modulinkr-backup'
MODES = {'native': 'native', 'compose': 'compose', 'container': 'compose', 'cohosted': 'compose'}
PROTOCOL_VERSION = 1
COMMAND = 'modulinkr-backup-v1'
MAX_REPLY = 2 * CHUNK_SIZE
SERVER_VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+\Z')

_REPLACE_ACCESS = r"""
import base64
from contextlib import closing, contextmanager
from grp import getgrnam
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
from pwd import getpwnam
import sqlite3
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

def registry_file(mode):
    if mode == 'native':
        path = Path('/var/lib/modulinkr-api/identities.sqlite')
    else:
        volume = subprocess.run(['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock', 'volume', 'inspect',
                                 '--format', '{{.Mountpoint}}', 'modulinkr-server_state'],
                                check=True, capture_output=True, text=True, timeout=10).stdout.strip()
        path = Path(volume) / 'api/identities.sqlite'
    if path.resolve(strict=True) != path:
        raise ValueError()
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError()
    return path

def load_access(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink != 1:
        raise SystemExit('setup_backup_access_failed')
    spec = importlib.util.spec_from_file_location('server_backup_capture', path)
    access = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(access)
    return access

@contextmanager
def staged_access(tool, data):
    supplied = data['helper']
    content = base64.b64decode(supplied['content'], validate=True)
    digest = sha256(content).hexdigest()
    if not 0 < len(content) <= 512 * 1024 or digest != supplied['sha256']:
        raise SystemExit('backup_transfer_interrupted')
    with tempfile.TemporaryDirectory(prefix='.backup-access-', dir=tool.parent) as directory:
        source = Path(directory) / tool.name
        source.write_bytes(content)
        source.chmod(0o600)
        access = load_access(source)
        key = access.public_key(data['public_key'])
        receipt = {field: data[field] for field in ('mode', 'deployment_id', 'device_uid', 'operation_id')}
        receipt.update(key_sha256=sha256(key.encode('ascii')).hexdigest(), helper_sha256=digest)
        yield access, key, (json.dumps(receipt, sort_keys=True) + '\n').encode('ascii')

def check_initial_access(access, tool, pending, receipt):
    access.check_file(tool.with_name('backup_restore.py'))
    managed = (tool, access.AUTHORIZED_KEYS, access.SSH_CONFIG, access.SUDO_RULE, access.LOGIN_HOME,
               access.SYSTEMD / access.RECOVERY_UNIT, access.SYSTEMD / access.RECOVERY_TIMER)
    if os.path.lexists(pending):
        access.check_file(pending)
        status = pending.stat()
        if stat.S_IMODE(status.st_mode) != 0o600 or status.st_size != len(receipt) or pending.read_bytes() != receipt:
            raise SystemExit('setup_backup_access_failed')
        return
    if any(os.path.lexists(path) for path in managed):
        raise SystemExit('setup_backup_access_failed')
    for lookup in (getpwnam, getgrnam):
        try:
            lookup(access.USERNAME)
        except KeyError:
            continue
        raise SystemExit('setup_backup_access_failed')

def install_access(tool, pending, data):
    with staged_access(tool, data) as (access, key, receipt):
        check_initial_access(access, tool, pending, receipt)
        access.install_file(pending, receipt, 0o600, [])
        result = access.install(key, data['mode'])
        pending.unlink()
        descriptor = os.open(tool.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        return result

def check_existing_access(access):
    keys = access.AUTHORIZED_KEYS
    access.check_directory(access.LOGIN_HOME, mode=0o755)
    for directory in keys.parents:
        access.check_directory(directory)
    for path in (keys, access.SSH_CONFIG, access.SUDO_RULE, access.SYSTEMD / access.RECOVERY_UNIT,
                 access.SYSTEMD / access.RECOVERY_TIMER, access.TOOL.with_name('backup_restore.py')):
        access.check_file(path)
    if not hasattr(access, 'rotate_credential'):
        return None
    access.check_ssh_configuration()
    return access.authorized_key()

tool = Path('/opt/modulinkr/server-backup/server_backup_capture.py')
pending = tool.with_name('automatic-access-pending.json')
data = json.loads(REQUEST)
if os.geteuid() != 0:
    raise SystemExit('setup_backup_access_failed')
for directory in tool.parents:
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise SystemExit('setup_backup_access_failed')
if data == {'action': 'inspect'}:
    required = os.path.lexists(pending) or not os.path.lexists(tool)
    result = {'installation_required': required}
    if not required:
        access = load_access(tool)
        if check_existing_access(access) is None:
            result['upgrade_required'] = True
    print(json.dumps(result))
    raise SystemExit(0)
if data['mode'] not in ('native', 'compose'):
    raise SystemExit('setup_backup_access_failed')
if data.get('action') == 'check_initial':
    if os.path.lexists(pending) or not os.path.lexists(tool):
        with staged_access(tool, data) as (access, _, receipt):
            check_initial_access(access, tool, pending, receipt)
            access.run('/usr/sbin/visudo', '-c', '-q')
            access.run('/usr/sbin/sshd', '-t')
    else:
        access = load_access(tool)
        if check_existing_access(access) is None:
            with staged_access(tool, data) as (candidate, _, _):
                candidate.authorized_key()
                candidate.checked_upgrade_configuration()
    print(json.dumps({'installation_checked': True}))
    raise SystemExit(0)
deployment = data['deployment_id']
uid = data['device_uid']
with closing(sqlite3.connect(registry_file(data['mode']).as_uri() + '?mode=rw', uri=True, timeout=5)) as registry:
    # La misma exclusión que usa el cambio de Gateway impide autorizar un titular superado.
    registry.execute('BEGIN IMMEDIATE')
    current_gateway = registry.execute('''SELECT operation_id, device_uid FROM gateway_replacements
        WHERE deployment_id=? AND state='activated' ORDER BY rowid DESC LIMIT 1''', (deployment,)).fetchone()
    binding = registry.execute('''SELECT device_uid FROM mqtt_bindings
        WHERE deployment_id=? AND purpose='gateway_mqtt' AND publisher_id=255''', (deployment,)).fetchone()
    if current_gateway != (data['operation_id'], uid) or binding != (uid,):
        raise SystemExit('setup_backup_access_failed')
    if os.path.lexists(pending) or not os.path.lexists(tool):
        if 'helper' not in data:
            raise SystemExit('setup_artifact_unavailable')
        print(json.dumps(install_access(tool, pending, data)))
        raise SystemExit(0)
    access = load_access(tool)
    key = access.public_key(data['public_key'])
    old_key = check_existing_access(access)
    if old_key is None:
        if 'helper' not in data:
            raise SystemExit('setup_artifact_unavailable')
        with staged_access(tool, data) as (candidate, _, _):
            old_key = candidate.authorized_key()
            candidate.upgrade_ssh_access()
        access = load_access(tool)
    access.rotate_credential(access.engine(), old_key, key)
print(json.dumps({'version': 1, 'username': access.USERNAME, 'mode': data['mode']}))
"""


class ServerCaptureExhausted(SetupError):
    pass


class ServerCaptureGone(SetupError):
    pass


def _directory():
    identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    return _private_directory(identity.parent / 'scheduled-server-backup')


def _local_key(pem):
    key = serialization.load_ssh_private_key(pem.encode('ascii'), None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SetupError('backup_schedule_source_unavailable')
    return key


def _pending(directory, address, fingerprint, replacement=None):
    scope = f'{address}\0{fingerprint}'
    if replacement is not None:
        scope += '\0' + json.dumps(replacement, sort_keys=True, separators=(',', ':'))
    name = sha256(scope.encode()).hexdigest()
    return directory / (name + '.json')


def prepare(remote, public_host, mode, *, replacement=None):
    algorithm, host_key = matching_key(scan_host(remote.host), remote.fingerprint)
    directory = _directory()
    pending = _pending(directory, remote.host, remote.fingerprint, replacement)
    peer = dict(address=remote.host, fingerprint=remote.fingerprint, public_host=host_address(public_host),
                mode=MODES[mode], algorithm=algorithm, host_key=host_key)
    if replacement is not None:
        peer['replacement'] = replacement
    with _lock_upload(directory, fcntl.LOCK_EX):
        active = directory / 'active.json'
        previous = _read_json(active) if active.exists() else {}
        same_host = (previous.get('address'), previous.get('host_key')) == (remote.host, host_key)
        if same_host and (replacement is None or all(previous.get(field) == value for field, value in peer.items())):
            key = _local_key(previous['private_key'])
        elif pending.exists():
            saved = _read_json(pending)
            if replacement is not None and any(saved.get(field) != value for field, value in peer.items()):
                raise SetupError('setup_backup_access_failed')
            key = _local_key(saved['private_key'])
        else:
            key = Ed25519PrivateKey.generate()
        peer['private_key'] = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                                serialization.NoEncryption()).decode('ascii')
        _atomic_json(pending, peer)
    public_key = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return public_key.decode('ascii'), peer


@contextmanager
def _connect(peer):
    try:
        import paramiko
    except ImportError:
        raise SetupError('backup_schedule_source_unavailable') from None

    host = host_address(peer['address'])
    try:
        key = paramiko.PKey.from_type_string(peer['algorithm'], base64.b64decode(peer['host_key'], validate=True))
        private_key = paramiko.Ed25519Key.from_private_key(io.StringIO(peer['private_key']))
        with paramiko.SSHClient() as client:
            client.get_host_keys().add(host, key.get_name(), key)
            client.connect(host, username=USERNAME, pkey=private_key, allow_agent=False, look_for_keys=False,
                           timeout=12, banner_timeout=12, auth_timeout=12, channel_timeout=20)
            transport = client.get_transport()
            transport.set_keepalive(15)

            def request(action, **fields):
                with transport.open_session(timeout=20) as channel:
                    def expire():
                        with suppress(OSError, EOFError, paramiko.SSHException):
                            channel.close()

                    # El límite también cubre la aceptación del comando y los envíos parciales.
                    timeout = Timer(45, expire)
                    timeout.daemon = True
                    timeout.start()
                    try:
                        channel.settimeout(30)
                        channel.exec_command(COMMAND)
                        channel.sendall(json.dumps(dict(action=action, **fields)).encode('ascii') + b'\n')
                        channel.shutdown_write()
                        with channel.makefile('rb') as stdout:
                            raw = stdout.read(MAX_REPLY + 1)
                        if len(raw) > MAX_REPLY:
                            raise SetupError('backup_transfer_invalid')
                        status = channel.recv_exit_status()
                        if status != 0:
                            error = 'backup_server_unreachable' if status < 0 else 'backup_server_failed'
                            raise SetupError(error)
                        result = json.loads(raw)
                        if not isinstance(result, dict):
                            raise SetupError('backup_transfer_invalid')
                        return result
                    finally:
                        timeout.cancel()

            yield request
    except paramiko.BadHostKeyException:
        raise SetupError('backup_server_host_changed') from None
    except paramiko.AuthenticationException:
        raise SetupError('backup_server_access_denied') from None
    except (OSError, EOFError, paramiko.SSHException):
        raise SetupError('backup_server_unreachable') from None
    except ValueError as error:
        if isinstance(error, SetupError):
            raise
        raise SetupError('backup_schedule_source_unavailable') from None


def verify_installation(peer, reply):
    if reply != {'version': PROTOCOL_VERSION, 'username': USERNAME, 'mode': peer['mode']}:
        raise SetupError('setup_backup_access_failed')


def activate(peer):
    try:
        with _connect(peer) as request:
            ready = request('probe')
        if ready.get('version') != PROTOCOL_VERSION or ready.get('mode') != peer['mode']:
            raise SetupError('backup_schedule_source_unavailable')
        directory = _directory()
        with _lock_upload(directory, fcntl.LOCK_EX):
            _atomic_json(directory / 'active.json', peer)
            _pending(directory, peer['address'], peer['fingerprint'], peer.get('replacement')).unlink(missing_ok=True)
            sync_directory(directory)
    except (OSError, SetupError):
        raise SetupError('setup_backup_access_failed') from None


def _replacement_request(remote, data, *, timeout):
    request = json.dumps(data, separators=(',', ':'))
    program = (f'REQUEST = {request!r}\n' + _REPLACE_ACCESS).encode('utf-8')
    try:
        with remote.connect() as command:
            result = json.loads(command('run', program, timeout=timeout))
        if not isinstance(result, dict):
            raise ValueError()
    except SetupError as error:
        if str(error) != 'setup_request_failed':
            raise
        raise SetupError('setup_backup_access_failed') from None
    except (OSError, TypeError, ValueError):
        raise SetupError('setup_backup_access_failed') from None
    return result


def _helper_payload(material):
    return {'sha256': sha256(material).hexdigest(), 'content': base64.b64encode(material).decode('ascii')}


def prepare_replacement_material(remote, public_host, mode, *, deployment_id, device_uid, operation_id):
    result = _replacement_request(remote, {'action': 'inspect'}, timeout=30)
    if result in ({'installation_required': True}, {'installation_required': False, 'upgrade_required': True}):
        material = installation_member(bundle_material(), 'deploy/server/server_backup_capture.py')
        replacement = dict(deployment_id=deployment_id, device_uid=device_uid, operation_id=operation_id)
        public_key, peer = prepare(remote, public_host, mode, replacement=replacement)
        request = {'action': 'check_initial', 'mode': peer['mode'], 'public_key': public_key,
                   'helper': _helper_payload(material), **replacement}
        if _replacement_request(remote, request, timeout=90) != {'installation_checked': True}:
            raise SetupError('setup_backup_access_failed')
        return material
    if result != {'installation_required': False}:
        raise SetupError('setup_backup_access_failed')
    return None


def replace_access(remote, public_host, mode, *, deployment_id, device_uid, operation_id, material=None):
    replacement = dict(deployment_id=deployment_id, device_uid=device_uid, operation_id=operation_id)
    public_key, peer = prepare(remote, public_host, mode, replacement=replacement)
    request = {'mode': peer['mode'], 'public_key': public_key, **replacement}
    if material is not None:
        request['helper'] = _helper_payload(material)
    result = _replacement_request(remote, request, timeout=180 if material is not None else 30)
    verify_installation(peer, result)
    activate(peer)


def activate_replacement(remote, public_host):
    directory = _directory()
    pending = _pending(directory, remote.host, remote.fingerprint)
    active = directory / 'active.json'
    receipt = directory / 'restored-server.json'
    with _lock_upload(directory, fcntl.LOCK_EX):
        if active.exists():
            previous = _read_json(active)
            if (previous.get('public_host') == public_host
                    and (previous.get('address'), previous.get('fingerprint')) != (remote.host, remote.fingerprint)):
                active.unlink()
                sync_directory(directory)
        if pending.exists() and _read_json(pending)['public_host'] == public_host:
            _atomic_json(receipt, dict(host=public_host, pending=pending.stem))
    resume_replacement(public_host)


def resume_replacement(public_host):
    directory = _directory()
    receipt = directory / 'restored-server.json'
    if not receipt.exists():
        return
    entry = _read_json(receipt)
    if entry['host'] != public_host or not FINGERPRINT.fullmatch(entry['pending']):
        return
    pending = directory / (entry['pending'] + '.json')
    if pending.exists():
        activate(_read_json(pending))
    with _lock_upload(directory, fcntl.LOCK_EX):
        if receipt.exists() and _read_json(receipt) == entry:
            receipt.unlink()
            sync_directory(directory)


def _active_peer(public_host, *, ssh_fingerprint=None):
    active = _directory() / 'active.json'
    if not public_host or not active.is_file():
        return None
    peer = _read_json(active)
    fingerprint = peer.get('fingerprint')
    if (peer.get('public_host') == public_host and isinstance(fingerprint, str) and SSH_FINGERPRINT.fullmatch(fingerprint)
            and (ssh_fingerprint is None or ssh_fingerprint == fingerprint)):
        return peer
    return None


def connection_defaults(public_host):
    # La interfaz solo recibe los datos editables. El material de acceso permanece en el Gateway.
    peer = _active_peer(public_host)
    if peer and peer.get('mode') in ('native', 'compose') and isinstance(peer.get('address'), str) and peer['address']:
        return dict(host=public_host, address=peer['address'], mode=peer['mode'], source_available=True)
    return dict(host=public_host, address=public_host, mode=None, source_available=False)


def probe_source(public_host):
    """La cuenta restringida solo consulta el entorno del Servidor autorizado."""
    peer = _active_peer(public_host)
    if not peer or peer.get('mode') not in ('native', 'compose'):
        raise SetupError('backup_schedule_source_unavailable')
    with _connect(peer) as request:
        result = request('probe')
    if type(result.get('version')) is not int or result['version'] != PROTOCOL_VERSION:
        raise SetupError('backup_transfer_invalid')
    if result.get('mode') != peer['mode']:
        raise SetupError('backup_server_mode_conflict')
    return {'host': public_host, 'mode': peer['mode']}


def source_origin(public_host):
    peer = _active_peer(public_host)
    return peer['fingerprint'] if peer else None


def available(public_host):
    return source_origin(public_host) is not None


def _require_original_capture(result, expected_digest):
    state = result.get('state')
    if state in ('missing', 'failed') or (state == 'complete' and result.get('sha256') == expected_digest):
        raise ServerCaptureGone('backup_server_failed')
    if state != 'ready' or result.get('sha256') != expected_digest:
        raise SetupError('backup_transfer_invalid')


def check_original_capture(operation_id, digest, public_host, ssh_fingerprint):
    if not isinstance(ssh_fingerprint, str) or not SSH_FINGERPRINT.fullmatch(ssh_fingerprint):
        raise SetupError('backup_schedule_source_unavailable')
    peer = _active_peer(public_host, ssh_fingerprint=ssh_fingerprint)
    if peer is None or not HANDLE.fullmatch(operation_id) or not FINGERPRINT.fullmatch(digest):
        raise SetupError('backup_schedule_source_unavailable')
    with _connect(peer) as request:
        _require_original_capture(request('status', operation_id=operation_id), digest)


def capture(stage, operation_id, public_host, limit=MAX_TRANSFER, *, original=None, include_recovery_authority=False):
    if type(include_recovery_authority) is not bool:
        raise SetupError('backup_request_invalid')
    ssh_fingerprint, expected_digest = original if original is not None else (None, None)
    if original is not None and (not isinstance(ssh_fingerprint, str) or not SSH_FINGERPRINT.fullmatch(ssh_fingerprint)
                                 or not isinstance(expected_digest, str) or not FINGERPRINT.fullmatch(expected_digest)):
        raise SetupError('backup_schedule_source_unavailable')
    peer = _active_peer(public_host, ssh_fingerprint=ssh_fingerprint)
    if peer is None or not HANDLE.fullmatch(operation_id):
        raise SetupError('backup_schedule_source_unavailable')
    path = stage / SERVER_MEMBER
    path.parent.mkdir(mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb', buffering=0) as output, _connect(peer) as request:
        if original is not None:
            result = request('status', operation_id=operation_id)
            _require_original_capture(result, expected_digest)
        else:
            result = request('start', operation_id=operation_id, include_recovery_authority=include_recovery_authority)
            deadline = time.monotonic() + 3600
            while result.get('state') == 'running' and time.monotonic() < deadline:
                time.sleep(3)
                result = request('status', operation_id=operation_id)
        if result.get('state') != 'ready':
            if result.get('state') == 'complete' or (result.get('state') == 'failed' and result.get('exhausted') is True):
                raise ServerCaptureExhausted('backup_server_failed')
            raise SetupError('backup_server_failed')
        policy = result.get('include_recovery_authority')
        if type(policy) is not bool and not (original is not None and include_recovery_authority
                                             and 'include_recovery_authority' not in result):
            raise SetupError('backup_transfer_invalid')
        if policy is True and not include_recovery_authority:
            raise SetupError('backup_transfer_invalid')
        size = result.get('size')
        if type(size) is not int or not 0 < size <= min(MAX_TRANSFER, limit):
            raise SetupError('backup_upload_too_large')
        fingerprints = (result.get('source_fingerprint'), result.get('sha256'))
        if (result.get('host') != peer['public_host'] or not all(isinstance(item, str) and FINGERPRINT.fullmatch(item) for item in fingerprints)
                or not isinstance(result.get('server_version'), str) or not SERVER_VERSION.fullmatch(result['server_version'])):
            raise SetupError('backup_transfer_invalid')

        digest = sha256()
        offset = 0
        while offset < size:
            part = request('read', operation_id=operation_id, offset=offset).get('block')
            try:
                block = base64.b64decode(part, validate=True)
            except (TypeError, ValueError):
                raise SetupError('backup_transfer_invalid') from None
            if len(block) != min(CHUNK_SIZE, size - offset):
                raise SetupError('backup_transfer_interrupted')
            try:
                if output.write(block) != len(block):
                    raise OSError()
            except OSError:
                raise SetupError('backup_storage_unavailable') from None
            digest.update(block)
            offset += len(block)
        if digest.hexdigest() != result['sha256']:
            raise SetupError('backup_transfer_interrupted')
    return {SERVER_MEMBER: path}, {**result, 'ssh_fingerprint': peer['fingerprint']}


def acknowledge(operation_id, digest, public_host, *, ssh_fingerprint):
    if (not HANDLE.fullmatch(operation_id) or not FINGERPRINT.fullmatch(digest)
            or not isinstance(ssh_fingerprint, str) or not SSH_FINGERPRINT.fullmatch(ssh_fingerprint)):
        raise SetupError('backup_transfer_invalid')
    with suppress(ValueError, OSError):
        peer = _active_peer(public_host, ssh_fingerprint=ssh_fingerprint)
        if peer is None:
            return
        with _connect(peer) as request:
            try:
                return request('ack', operation_id=operation_id, sha256=digest).get('state') == 'complete'
            except SetupError as error:
                if str(error) != 'backup_server_failed':
                    raise
                # El Servidor puede haber retirado un temporal caducado durante el corte.
                return request('status', operation_id=operation_id).get('state') == 'missing'
    return False
