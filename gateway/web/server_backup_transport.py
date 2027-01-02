"""Transfiere las copias del Servidor por la sesión SSH verificada del instalador."""

import base64
from contextlib import contextmanager, suppress
from hashlib import sha256
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import stat
import tarfile

from backup_server_installation import bundle_material
from setup_ssh import host_address
from setup_state import SetupError


SERVER_MEMBER = 'server/snapshot.tar.gz'
CHUNK_SIZE = 1024**2
MAX_TRANSFER = 32 * 1024**3
FINGERPRINT = re.compile(r'[0-9a-f]{64}\Z')
OPERATION_ID = re.compile(r'[0-9a-f]{32}\Z')
DEPLOYMENT_ID = re.compile(r'[0-9a-f]{12}\Z')
REGISTRY_ACTIONS = ('equipment-registry-challenge', 'verify-equipment-registry', 'activate-equipment-registry')
REGISTRY_PROOF_LIMIT = 1024**2 - 4096
LOG = logging.getLogger(__name__)


def installation_member(signed_bundle: bytes, name: str) -> bytes:
    """Lee un módulo acotado del paquete previamente verificado."""
    try:
        with tarfile.open(fileobj=io.BytesIO(signed_bundle), mode='r:gz') as bundle:
            member = bundle.getmember(name)
            if not member.isfile() or not 0 < member.size <= 512 * 1024:
                raise ValueError()
            with bundle.extractfile(member) as source:
                material = source.read()
            if len(material) != member.size:
                raise ValueError()
    except (OSError, KeyError, TypeError, ValueError, tarfile.TarError):
        raise SetupError('backup_server_runner_unavailable') from None
    return material


def provision_runner(run, signed_bundle: bytes) -> None:
    """Instala solo el módulo contenido en el paquete previamente verificado."""
    material = installation_member(signed_bundle, 'deploy/server/backup_restore.py')
    encoded = base64.b64encode(material).decode('ascii')
    fingerprint = sha256(material).hexdigest()
    program = f'''import base64, hashlib, os, pathlib, stat, tempfile
content = base64.b64decode({encoded!r}, validate=True)
if hashlib.sha256(content).hexdigest() != {fingerprint!r}:
    raise SystemExit('backup_transfer_interrupted')
directory = pathlib.Path('/opt/modulinkr/server-backup')
for path in (directory.parent.parent, directory.parent, directory):
    try:
        path.mkdir(mode=0o755)
    except FileExistsError:
        pass
    else:
        path.chmod(0o755)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise SystemExit('backup_server_runner_unavailable')
destination = directory / 'backup_restore.py'
with tempfile.NamedTemporaryFile(dir=directory, delete=False) as output:
    stage = pathlib.Path(output.name)
    try:
        output.write(content)
        output.flush()
        os.fchmod(output.fileno(), 0o644)
        os.fsync(output.fileno())
        try:
            os.link(stage, destination, follow_symlinks=False)
        except FileExistsError:
            try:
                descriptor = os.open(destination, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(descriptor, 'rb') as installed:
                    info = os.fstat(installed.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                            or info.st_mode & 0o022 or info.st_size != len(content) or installed.read() != content):
                        raise SystemExit('backup_server_runner_unavailable')
            except OSError:
                raise SystemExit('backup_server_runner_unavailable') from None
    finally:
        stage.unlink(missing_ok=True)
    parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(parent)
    finally: os.close(parent)
'''
    run('run', program.encode('ascii'), timeout=50)

# Se envía únicamente este programa fijo. Los datos del archivo circulan por
# stdin de SSH y el motor del Servidor comprueba su firma antes de restaurar.
REMOTE = r'''
from hashlib import sha256
from pathlib import Path
import base64, fcntl, json, os, re, shutil, stat, subprocess, sys, tarfile, tempfile

os.umask(0o077)
storage = Path('/var/lib/modulinkr-backup/transport')
cli = Path('/opt/modulinkr/server-backup/backup_restore.py')

def private(path, *, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise SystemExit('backup_storage_unavailable')

def regular(path, mode, flags, permissions=0o077):
    descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(descriptor)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
            or info.st_mode & permissions):
        os.close(descriptor)
        raise SystemExit('backup_storage_unavailable')
    return os.fdopen(descriptor, mode)

private(storage.parent, create=True)
private(storage, create=True)
if not re.fullmatch('[a-f0-9]{32}', payload['transfer']):
    raise SystemExit('backup_request_invalid')
directory = storage / payload['transfer']
archive = directory / 'snapshot.tar.gz'
stage = directory / 'snapshot'
action = payload['action']
equipment_actions = ('equipment-status', 'confirm-equipment', 'equipment-registry-challenge', 'verify-equipment-registry')
if action in ('start', 'capture'):
    directory.mkdir(mode=0o700)
elif action == 'cleanup' and not os.path.lexists(directory):
    print('{}')
    raise SystemExit()
if action != 'runtime' and action not in equipment_actions:
    private(directory)
    transfer_lock = regular(directory / 'lock', 'rb', os.O_RDONLY | os.O_CREAT)
    try:
        fcntl.flock(transfer_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('backup_transfer_busy')

def runner_available():
    try:
        for parent in (cli.parent.parent.parent, cli.parent.parent, cli.parent):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise SystemExit('backup_server_runner_unavailable')
        info = cli.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022):
        raise SystemExit('backup_server_runner_unavailable')
    return True

def invoke(command, *options, stdin=None):
    if not runner_available():
        raise SystemExit('backup_server_runner_unavailable')
    arguments = [] if command == 'resume' or command in equipment_actions else [str(stage)]
    inherited = () if command in equipment_actions else (transfer_lock.fileno(),)
    result = subprocess.run([sys.executable, '-I', str(cli), command, *arguments, *options],
                            capture_output=True, timeout=3600, check=False, input=stdin,
                            pass_fds=inherited)
    if result.returncode:
        reason = result.stderr.decode(errors='ignore').strip().rsplit('\n', 1)[-1]
        raise SystemExit(reason if re.fullmatch('[a-z][a-z0-9_]{0,95}', reason) else 'backup_server_failed')
    return json.loads(result.stdout)

def unpack():
    if os.path.lexists(stage):
        private(stage)
        return
    pending = directory / 'extracting'
    pending.mkdir(mode=0o700)
    with regular(archive, 'rb', os.O_RDONLY) as compressed, tarfile.open(fileobj=compressed, mode='r:gz') as package:
        names = set()
        total = 0
        limit = min(32 * 1024**3, max(0, shutil.disk_usage(directory).free - 1024**3))
        for member in package:
            key = member.name
            if (not member.isfile() or key in names or len(names) >= 4050 or len(key) > 240
                    or member.size < 0
                    or not all(re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]*', part) for part in key.split('/'))):
                raise SystemExit('backup_archive_invalid')
            total += member.size
            if total > limit:
                raise SystemExit('backup_upload_too_large')
            path = pending / key
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with package.extractfile(member) as source, path.open('xb') as output:
                shutil.copyfileobj(source, output, 1024**2)
            names.add(key)
    pending.rename(stage)

def digest():
    with regular(archive, 'rb', os.O_RDONLY) as data:
        return sha256_file(data)

def sha256_file(data):
    content = sha256()
    for block in iter(lambda: data.read(1024**2), b''):
        content.update(block)
    return content.hexdigest()

def control_marker(name):
    path = storage.parent / name
    if not os.path.lexists(path):
        return None
    with regular(path, 'rb', os.O_RDONLY) as source:
        identifier = json.loads(source.read(16384))['snapshot_id']
    if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{64}', identifier):
        raise SystemExit('backup_server_destination_mismatch')
    return identifier

def registry_proof():
    proof = payload.get('proof')
    if type(proof) is not bytes or not 0 < len(proof) <= 1024**2 - 4096:
        raise SystemExit('backup_request_invalid')
    return proof

if action == 'start':
    with archive.open('xb'):
        pass
    result = {}
elif action == 'runtime':
    root = Path('/var/lib/modulinkr-bootstrap')
    if os.path.lexists(root):
        private(root)
    def marker(name):
        if not os.path.lexists(root / name):
            return False
        with regular(root / name, 'rb', os.O_RDONLY):
            return True
    native, compose = marker('installation.json'), marker('compose-installation.json')
    if native and compose:
        raise SystemExit('backup_server_mode_conflict')
    result = {'mode': 'native' if native else 'compose' if compose else None,
              'runner_available': runner_available(),
              'prepared_snapshot': control_marker('prepared.json'),
              'baseline_ready': control_marker('bootstrap-ready.json'),
              'equipment_snapshot': control_marker('equipment-recovery.json')}
elif action == 'equipment-status':
    fields = ('operation_id', 'snapshot_id', 'mode') if 'operation_id' in payload else ()
    options = [item for name in fields for item in ('--' + name.replace('_', '-'), payload[name])]
    result = invoke(action, *options)
elif action == 'confirm-equipment':
    fields = ('snapshot_id', 'deployment_id', 'device_uid', 'api_fingerprint', 'mqtt_fingerprint', 'mode')
    if 'operation_id' in payload:
        fields += ('operation_id',)
    options = [item for name in fields for item in ('--' + name.replace('_', '-'), payload[name])]
    result = invoke(action, *options)
elif action in ('equipment-registry-challenge', 'verify-equipment-registry'):
    fields = ('deployment_id', 'operation_id', 'snapshot_id', 'mode')
    options = [item for name in fields for item in ('--' + name.replace('_', '-'), payload[name])]
    result = invoke(action, *options, stdin=registry_proof() if action == 'verify-equipment-registry' else None)
elif action == 'activate-equipment-registry':
    private(stage)
    fields = ('fingerprint', 'host', 'deployment_id', 'operation_id', 'snapshot_id', 'mode')
    options = [item for name in fields for item in ('--' + name.replace('_', '-'), payload[name])]
    result = invoke(action, *options, stdin=registry_proof())
elif action == 'baseline-ready':
    if control_marker('prepared.json') != payload['snapshot_id']:
        raise SystemExit('backup_server_destination_mismatch')
    with tempfile.NamedTemporaryFile(dir=storage.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json.dumps({'snapshot_id': payload['snapshot_id']}).encode())
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(storage.parent / 'bootstrap-ready.json')
            descriptor = os.open(storage.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try: os.fsync(descriptor)
            finally: os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)
    result = {}
elif action == 'capture':
    stage.mkdir(mode=0o700)
    include_authority = payload.get('include_recovery_authority', False)
    if type(include_authority) is not bool:
        raise SystemExit('backup_request_invalid')
    flags = ['--include-recovery-authority'] if include_authority else []
    result = invoke('capture', '--mode', payload['mode'], *flags)
    if not include_authority and any(stage.rglob('node-replacement.key')):
        raise SystemExit('backup_server_failed')
    with tarfile.open(archive, 'x:gz', compresslevel=3) as package:
        for path in sorted(stage.rglob('*')):
            if path.is_file() and not path.is_symlink():
                package.add(path, arcname=path.relative_to(stage).as_posix(), recursive=False)
    result.update(size=archive.stat().st_size, sha256=digest())
elif action in ('read', 'write'):
    with regular(archive, 'rb' if action == 'read' else 'ab',
                 os.O_RDONLY if action == 'read' else os.O_WRONLY | os.O_APPEND) as stream:
        offset = payload['offset']
        if type(offset) is not int or not 0 <= offset <= 32 * 1024**3:
            raise SystemExit('backup_transfer_interrupted')
        if action == 'write':
            if os.fstat(stream.fileno()).st_size != offset:
                raise SystemExit('backup_transfer_interrupted')
            data = base64.b64decode(payload['block'], validate=True)
            if not 0 < len(data) <= 1024**2 or offset + len(data) > 32 * 1024**3:
                raise SystemExit('backup_transfer_invalid')
            stream.write(data)
            stream.flush()
            result = {'offset': os.fstat(stream.fileno()).st_size}
        else:
            stream.seek(offset)
            result = {'block': base64.b64encode(stream.read(1024**2)).decode('ascii')}
elif action in ('inspect', 'prepare-target', 'restore', 'resume'):
    options = []
    if action != 'resume':
        if digest() != payload['sha256']:
            raise SystemExit('backup_transfer_interrupted')
        unpack()
        options = ['--fingerprint', payload['fingerprint'], '--host', payload['host']]
        if action != 'inspect':
            options += ['--mode', payload['mode']]
    if action == 'prepare-target':
        options += ['--suspend-equipment']
    if action in ('restore', 'resume') and 'operation_id' in payload:
        operation = payload['operation_id']
        if not isinstance(operation, str) or not re.fullmatch('[a-f0-9]{32}', operation):
            raise SystemExit('backup_request_invalid')
        options += ['--operation-id', operation]
    result = invoke(action, *options)
elif action == 'cleanup':
    shutil.rmtree(directory)
    result = {}
else:
    raise SystemExit('backup_request_invalid')
print(json.dumps(result), flush=True)
'''


def _request(run, action, transfer, timeout=45, **data):
    inputs = dict(action=action, transfer=transfer, **data)
    program = ('payload = ' + repr(inputs) + '\n' + REMOTE).encode('utf-8')
    try:
        raw = run('run', program, timeout=timeout)
        if action in REGISTRY_ACTIONS:
            if not isinstance(raw, (str, bytes, bytearray)) or len(raw) > 1024:
                raise ValueError()
            response = json.loads(raw, object_pairs_hook=_unique_object)
        else:
            response = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        if isinstance(error, SetupError):
            raise
        raise SetupError('backup_transfer_invalid') from error
    if not isinstance(response, dict):
        raise SetupError('backup_transfer_invalid')
    return response


def _unique_object(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError()
    return fields


@contextmanager
def _open_archive(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or not 0 < info.st_size <= MAX_TRANSFER):
            raise SetupError('backup_request_invalid')
        yield source, info.st_size


def detect_backup_mode(remote):
    """Se consulta el mismo entorno que se vuelve a verificar al crear la copia."""
    with remote.connect() as run:
        facts = _request(run, 'runtime', secrets.token_hex(16))
        mode = facts.get('mode')
        if mode not in ('native', 'compose'):
            raise SetupError('backup_server_installation_required' if 'mode' in facts and mode is None
                             else 'backup_transfer_invalid')
        if mode == 'compose':
            run('docker', timeout=30)
        return mode


def capture_server(remote, mode: str, stage: Path, *, include_recovery_authority=False) -> tuple[dict[str, Path], dict]:
    if mode not in ('native', 'compose') or type(include_recovery_authority) is not bool:
        raise SetupError('backup_request_invalid')
    transfer = secrets.token_hex(16)
    path = stage / SERVER_MEMBER
    path.parent.mkdir(mode=0o700)
    with remote.connect() as run:
        try:
            facts = _request(run, 'runtime', transfer)
            if facts['mode'] is None:
                raise SetupError('backup_server_installation_required')
            if facts['mode'] != mode:
                raise SetupError('backup_server_mode_conflict')
            if not facts['runner_available']:
                provision_runner(run, bundle_material())
            result = _request(run, 'capture', transfer, timeout=3600, mode=mode,
                              include_recovery_authority=include_recovery_authority)
            size = result.get('size')
            if type(size) is not int or not 0 < size <= MAX_TRANSFER:
                raise SetupError('backup_upload_too_large')
            digest = sha256()
            offset = 0
            with path.open('xb') as output:
                os.fchmod(output.fileno(), 0o600)
                while offset < size:
                    part = _request(run, 'read', transfer, offset=offset).get('block')
                    try:
                        block = base64.b64decode(part, validate=True)
                    except (ValueError, TypeError) as error:
                        raise SetupError('backup_transfer_invalid') from error
                    if len(block) != min(CHUNK_SIZE, size - offset):
                        raise SetupError('backup_transfer_interrupted')
                    output.write(block)
                    digest.update(block)
                    offset += len(block)
            if digest.hexdigest() != result.get('sha256'):
                raise SetupError('backup_transfer_interrupted')
            return {SERVER_MEMBER: path}, result
        finally:
            with suppress(SetupError):
                _request(run, 'cleanup', transfer)


def _restoration_verified(checks) -> bool:
    return isinstance(checks, dict) and all(checks.get(name) is True for name in ('postgresql', 'keycloak', 'api', 'mqtt'))


def require_equipment_recovery(remote, mode, snapshot_id, *, operation_id=None, allow_unconfirmed=False):
    options = {} if operation_id is None else dict(operation_id=operation_id, snapshot_id=snapshot_id, mode=mode)
    with remote.connect() as run:
        try:
            result = _request(run, 'equipment-status', secrets.token_hex(16), timeout=30, **options)
        except SetupError as error:
            if allow_unconfirmed and str(error) == 'server_backup_trust_recovery_required':
                return None
            raise
    if (result.get('equipment_state') not in ('suspended', 'gateway_reenrolled')
            or result.get('mode') != mode or result.get('snapshot_id') != snapshot_id
            or operation_id is not None and (result.get('restored_operation_id') != operation_id
                                             or result.get('data_restored') is not True
                                             or not _restoration_verified(result.get('checks')))):
        raise SetupError('server_backup_trust_recovery_required')
    return result


def confirm_equipment(remote, mode, snapshot_id, deployment_id, device_uid, api_fingerprint, mqtt_fingerprint,
                      *, operation_id=None):
    values = dict(mode=mode, snapshot_id=snapshot_id, deployment_id=deployment_id, device_uid=device_uid,
                  api_fingerprint=api_fingerprint, mqtt_fingerprint=mqtt_fingerprint)
    with remote.connect() as run:
        options = {} if operation_id is None else {'operation_id': operation_id}
        result = _request(run, 'confirm-equipment', secrets.token_hex(16), timeout=120, **values, **options)
    if result.get('equipment_state') != 'gateway_reenrolled' or any(result.get(name) != value for name, value in values.items()):
        raise SetupError('server_backup_trust_recovery_required')


def _registry_identifier(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _registry_counter(value):
    return type(value) is int and 1 <= value <= 2**63 - 1


def _registry_scope(mode, snapshot_id, deployment_id, operation_id):
    if (mode not in ('native', 'compose') or not _registry_identifier(FINGERPRINT, snapshot_id)
            or not _registry_identifier(DEPLOYMENT_ID, deployment_id) or deployment_id == '0' * 12
            or not _registry_identifier(OPERATION_ID, operation_id)):
        raise SetupError('backup_request_invalid')
    return dict(mode=mode, snapshot_id=snapshot_id, deployment_id=deployment_id, operation_id=operation_id)


def _registry_reply(result, scope, fields):
    return (result.keys() == scope.keys() | fields and all(result[name] == value for name, value in scope.items())
            and _registry_counter(result['expires_at']))


def _registry_proof(proof):
    if (not isinstance(proof, dict) or proof.keys() != {'checkpoint', 'attestation', 'signature'}
            or any(not isinstance(value, str) or not value for value in proof.values())
            or sum(map(len, proof.values())) > REGISTRY_PROOF_LIMIT):
        raise SetupError('backup_request_invalid')
    try:
        decoded = {name: base64.b64decode(value, validate=True) for name, value in proof.items()}
    except ValueError:
        raise SetupError('backup_request_invalid') from None
    wire = json.dumps(proof, separators=(',', ':'), sort_keys=True).encode('ascii')
    if (len(wire) > REGISTRY_PROOF_LIMIT or not decoded['checkpoint'] or len(decoded['signature']) != 64
            or not 1 <= len(decoded['attestation']) <= 1024
            or any(base64.b64encode(value).decode('ascii') != proof[name] for name, value in decoded.items())):
        raise SetupError('backup_request_invalid')
    return wire, sha256(decoded['checkpoint']).hexdigest()


def request_equipment_registry_challenge(remote, mode, snapshot_id, deployment_id, *, operation_id):
    scope = _registry_scope(mode, snapshot_id, deployment_id, operation_id)
    with remote.connect() as run:
        result = _request(run, 'equipment-registry-challenge', secrets.token_hex(16), timeout=30, **scope)
    if (not _registry_reply(result, scope, {'challenge', 'expires_at'})
            or not _registry_identifier(FINGERPRINT, result['challenge']) or result['challenge'] == '0' * 64):
        raise SetupError('server_backup_trust_recovery_required')
    return result


def verify_equipment_registry(remote, mode, snapshot_id, deployment_id, *, operation_id, proof):
    scope = _registry_scope(mode, snapshot_id, deployment_id, operation_id)
    wire, expected = _registry_proof(proof)
    with remote.connect() as run:
        result = _request(run, 'verify-equipment-registry', secrets.token_hex(16), timeout=120, proof=wire, **scope)
    if (not _registry_reply(result, scope, {'epoch', 'generation', 'checkpoint_sha256', 'expires_at', 'registry_state'})
            or result['registry_state'] != 'verified' or not _registry_counter(result['generation'])
            or not _registry_identifier(OPERATION_ID, result['epoch']) or result['epoch'] == '0' * 32
            or result['checkpoint_sha256'] != expected):
        raise SetupError('server_backup_trust_recovery_required')
    return result


def activate_equipment_registry(remote, mode, path, fingerprint, host, *, snapshot_id, deployment_id,
                                operation_id, proof):
    scope = _registry_scope(mode, snapshot_id, deployment_id, operation_id)
    if not _registry_identifier(FINGERPRINT, fingerprint) or not callable(proof):
        raise SetupError('backup_request_invalid')
    host = host_address(host)
    transfer = secrets.token_hex(16)
    with _open_archive(path) as (source, size), remote.connect() as run:
        try:
            _, summary = _upload_and_inspect_archive(run, transfer, source, size, mode, fingerprint, host)
            if summary['snapshot_id'] != snapshot_id:
                raise SetupError('backup_server_destination_mismatch')
            # El reto se solicita con la copia inspeccionada para no consumir su plazo durante la subida.
            wire, expected = _registry_proof(proof())
            result = _request(run, 'activate-equipment-registry', transfer, timeout=120, host=host,
                              fingerprint=fingerprint, proof=wire, **scope)
            fields = {'state', 'deployment_id', 'operation_id', 'snapshot_id', 'gateway_uid', 'anchor_operation',
                      'epoch', 'generation', 'checkpoint_sha256', 'node_count', 'previous_gateway_uid',
                      'radio_generation', 'radio_profile_sha256', 'gateway_uid_is_new'}
            if (result.keys() != fields or result['state'] != 'activated'
                    or any(result[name] != scope[name] for name in ('deployment_id', 'operation_id', 'snapshot_id'))
                    or not _registry_identifier(DEPLOYMENT_ID, result['gateway_uid']) or result['gateway_uid'] == '0' * 12
                    or not _registry_identifier(OPERATION_ID, result['anchor_operation'])
                    or not _registry_identifier(OPERATION_ID, result['epoch']) or result['epoch'] == '0' * 32
                    or not _registry_counter(result['generation']) or result['checkpoint_sha256'] != expected
                    or type(result['node_count']) is not int or not 0 <= result['node_count'] <= 254
                    or not _registry_identifier(DEPLOYMENT_ID, result['previous_gateway_uid'])
                    or result['previous_gateway_uid'] == '0' * 12
                    or type(result['radio_generation']) is not int or not 0 <= result['radio_generation'] <= 0xFFFFFFFF
                    or result['radio_generation'] == 0 and result['previous_gateway_uid'] != result['gateway_uid']
                    or type(result['gateway_uid_is_new']) is not bool
                    or result['radio_profile_sha256'] is not None and (not _registry_identifier(
                        FINGERPRINT, result['radio_profile_sha256']) or result['radio_profile_sha256'] == '0' * 64)):
                raise SetupError('server_backup_trust_recovery_required')
            return result
        finally:
            with suppress(SetupError):
                _request(run, 'cleanup', transfer)


def activate_recovered_backup_access(remote, host):
    from scheduled_server_backup import activate_replacement

    try:
        activate_replacement(remote, host)
    except (ValueError, OSError):
        LOG.warning('Scheduled backup access remains inactive after server restoration')


def _upload_and_inspect_archive(run, transfer, source, size, mode, fingerprint, host, *, installed=False):
    _request(run, 'start', transfer)
    digest = sha256()
    offset = 0
    while offset < size:
        block = source.read(min(CHUNK_SIZE, size - offset))
        if not block:
            raise SetupError('backup_transfer_interrupted')
        result = _request(run, 'write', transfer, offset=offset, block=base64.b64encode(block).decode('ascii'))
        offset += len(block)
        if result.get('offset') != offset:
            raise SetupError('backup_transfer_interrupted')
        digest.update(block)
    if source.read(1):
        raise SetupError('backup_transfer_interrupted')
    options = dict(mode=mode, host=host, fingerprint=fingerprint, sha256=digest.hexdigest())
    summary = _request(run, 'inspect', transfer, timeout=480, **options)
    # El nombre firmado se conserva. Solo el Servidor instalado puede acreditar un cambio de dirección.
    original = summary.get('host')
    if 'target_host' in summary:
        if not installed or summary['target_host'] != host or original == host:
            raise SetupError('backup_server_destination_mismatch')
        try:
            host_address(original)
        except SetupError:
            raise SetupError('backup_server_destination_mismatch') from None
    elif original != host:
        raise SetupError('backup_server_destination_mismatch')
    if (summary.get('mode') != mode or summary.get('source_fingerprint') != fingerprint
            or not _registry_identifier(FINGERPRINT, summary.get('snapshot_id'))):
        raise SetupError('backup_server_destination_mismatch')
    return options, summary


def restore_server(remote, mode: str, path: Path, fingerprint: str, host: str, *, prepare_install=None, bundle=None,
                   operation_id: str | None = None, on_inspected=None) -> dict:
    if (mode not in ('native', 'compose') or not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint)
            or operation_id is not None and (not isinstance(operation_id, str) or not OPERATION_ID.fullmatch(operation_id))):
        raise SetupError('backup_request_invalid')
    host = host_address(host)
    transfer = secrets.token_hex(16)
    with _open_archive(path) as (source, size), remote.connect() as run:
        try:
            facts = _request(run, 'runtime', transfer)
            runtime = facts.get('mode')
            if runtime is None:
                if prepare_install is None or bundle is None:
                    raise SetupError('backup_server_installation_required')
            elif runtime != mode:
                raise SetupError('backup_server_mode_conflict')
            if not facts['runner_available']:
                provision_runner(run, (bundle or bundle_material)())
            prepared = facts.get('prepared_snapshot')
            equipment_snapshot = facts.get('equipment_snapshot')
            installed = runtime is not None and prepared is None and equipment_snapshot is None
            options, source_summary = _upload_and_inspect_archive(
                run, transfer, source, size, mode, fingerprint, host, installed=installed)
            snapshot = source_summary['snapshot_id']
            if prepared is not None and prepared != snapshot:
                raise SetupError('backup_server_destination_mismatch')
            if equipment_snapshot is not None and equipment_snapshot != snapshot:
                raise SetupError('backup_server_destination_mismatch')
            if prepared == snapshot and equipment_snapshot != snapshot:
                raise SetupError('server_backup_trust_recovery_required')
            suspended = runtime is None or equipment_snapshot == snapshot
            install = None
            if runtime is None or (prepared == snapshot and facts.get('baseline_ready') != snapshot):
                if prepare_install is None:
                    raise SetupError('backup_server_installation_required')
                install = prepare_install({**source_summary, 'target_fingerprint': remote.fingerprint})
            if on_inspected is not None:
                on_inspected(snapshot, suspended=suspended)
            if install is not None:
                prepared_result = _request(run, 'prepare-target', transfer, timeout=480, **options)
                if (prepared_result.get('snapshot_id') != snapshot
                        or prepared_result.get('equipment_state') != 'suspended'):
                    raise SetupError('server_backup_trust_recovery_required')
                discard = install(run)
                _request(run, 'baseline-ready', transfer, snapshot_id=snapshot)
                if callable(discard):
                    discard()
            restore_options = {**options, 'operation_id': operation_id} if operation_id else options
            try:
                result = _request(run, 'restore', transfer, timeout=3600, **restore_options)
            except SetupError as error:
                if str(error) not in ('server_backup_transaction_pending', 'server_backup_rollback_required'):
                    raise
                resume_options = {'operation_id': operation_id} if operation_id else {}
                recovered = _request(run, 'resume', transfer, timeout=600, **resume_options)
                checks = recovered.get('checks')
                if (recovered.get('state') == 'recovered' and recovered.get('restored_snapshot') == snapshot
                        and (operation_id is None or recovered.get('restored_operation_id') == operation_id)
                        and _restoration_verified(checks)):
                    result = {**source_summary, 'checks': checks}
                    if 'equipment_state' in recovered:
                        result['equipment_state'] = recovered['equipment_state']
                else:
                    result = _request(run, 'restore', transfer, timeout=3600, **restore_options)
            if operation_id and (result.get('snapshot_id') != snapshot or not _restoration_verified(result.get('checks'))):
                raise SetupError('backup_server_destination_mismatch')
            if suspended and result.get('equipment_state') != 'suspended':
                raise SetupError('server_backup_trust_recovery_required')
            if prepare_install is not None and not suspended:
                activate_recovered_backup_access(remote, host)
            return result
        finally:
            with suppress(SetupError):
                _request(run, 'cleanup', transfer)
