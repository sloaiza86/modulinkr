"""Publica el registro protegido desde el Servidor mediante OpenSSH."""

import base64
from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
from selectors import DefaultSelector, EVENT_READ
import stat
import subprocess
import tempfile
import time
from unicodedata import category

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_ssh_private_key

from .equipment_recovery_checkpoint import MAX_CHECKPOINT_BYTES, MAX_COUNTER
from .identities import valid_uid


CONFIG_INVALID = 'equipment_registry_writer_config_invalid'
SCOPE_INVALID = 'equipment_registry_writer_scope_invalid'
UNAVAILABLE = 'equipment_registry_writer_unavailable'
REPLY_INVALID = 'equipment_registry_writer_reply_invalid'
RESERVE_COMMAND = 'modulinkr-equipment-registry reserve'
COMMIT_COMMAND = 'modulinkr-equipment-registry commit'
RADIO_SESSIONS_COMMAND = 'modulinkr-equipment-registry reserve-radio-sessions'
_SSH = '/usr/bin/ssh'
_REPLY_LIMIT = 8192
_TIMEOUT = 30
_MAX_RADIO_BOOT = 0xFFFFFFFF
_RADIO_BLOCK_SIZE = 256
_IDENTIFIER = re.compile(r'[0-9a-f]{32}')
_HOST = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*')
_USERNAME = re.compile(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,255}')
_HOST_KEY_TYPES = {b'ssh-ed25519', b'ecdsa-sha2-nistp256', b'ecdsa-sha2-nistp384', b'ecdsa-sha2-nistp521', b'ssh-rsa'}


class EquipmentRegistryWriterError(ValueError):
    pass


def _unique_fields(pairs):
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError()
    return document


def _private_directory(path):
    details = path.lstat()
    if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.geteuid() or details.st_mode & 0o077:
        raise EquipmentRegistryWriterError(CONFIG_INVALID)


def _private_file(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        details = os.fstat(stream.fileno())
        if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.geteuid() or details.st_mode & 0o077
                or details.st_nlink != 1 or not 1 <= details.st_size <= limit):
            raise EquipmentRegistryWriterError(CONFIG_INVALID)
        result = stream.read(limit + 1)
        if len(result) != details.st_size:
            raise EquipmentRegistryWriterError(CONFIG_INVALID)
        return result


def _normalized_host(value):
    if type(value) is not str or not 1 <= len(value) <= 253 or not value.isascii() or '%' in value:
        raise ValueError()
    host = value.lower()
    if host.startswith('[') and host.endswith(']') and ':' in host:
        host = host[1:-1]
    try:
        address = ip_address(host)
    except ValueError:
        if not _HOST.fullmatch(host):
            raise
        return host
    if address.is_unspecified or address.is_multicast:
        raise ValueError()
    return str(address)


def _normalized_folder(value):
    if (type(value) is not str or not 1 <= len(value) <= 1024 or not value.startswith('/') or '\\' in value
            or any(category(character) in {'Cc', 'Cf', 'Cs'} for character in value)):
        raise ValueError()
    if value == '/':
        return value
    path = value.removesuffix('/')
    if any(part in ('', '.', '..') for part in path[1:].split('/')):
        raise ValueError()
    return path


def _require_pin(raw, host, port):
    addresses = host if port == 22 else f'[{host}]:{port}'
    lines = raw.strip().splitlines()
    if len(lines) != 1:
        raise ValueError()
    fields = lines[0].split()
    if len(fields) != 3 or fields[0] != addresses.encode('ascii') or fields[1] not in _HOST_KEY_TYPES:
        raise ValueError()
    public = base64.b64decode(fields[2], validate=True)
    key_type = len(fields[1]).to_bytes(4, 'big') + fields[1]
    if not public.startswith(key_type) or len(public) <= len(key_type) or base64.b64encode(public) != fields[2]:
        raise ValueError()


def _scope(deployment_id, epoch, expected_generation, operation_id):
    identifiers = (epoch, operation_id)
    if (not valid_uid(deployment_id) or any(type(value) is not str or not _IDENTIFIER.fullmatch(value)
                                            or value == '0' * 32 for value in identifiers)
            or type(expected_generation) is not int or not 0 <= expected_generation < MAX_COUNTER):
        raise EquipmentRegistryWriterError(SCOPE_INVALID)
    return dict(deployment_id=deployment_id, epoch=epoch, expected_generation=expected_generation,
                operation_id=operation_id)


def _path_argument(path):
    value = str(path)
    if any(character in value for character in ('\x00', '\n', '\r')) or '${' in value:
        raise ValueError()
    return value.replace('%', '%%')


def _ssh_args(host, port, username, identity, known_hosts):
    pinned = _path_argument(known_hosts).replace('\\', '\\\\').replace('"', '\\"')
    return [_SSH, '-F', '/dev/null', '-T', '-p', str(port), '-l', username, '-i', _path_argument(identity),
            '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'IdentityAgent=none',
            '-o', 'PreferredAuthentications=publickey', '-o', 'PasswordAuthentication=no',
            '-o', 'KbdInteractiveAuthentication=no', '-o', 'StrictHostKeyChecking=yes',
            '-o', f'UserKnownHostsFile="{pinned}"', '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'UpdateHostKeys=no',
            '-o', 'CheckHostIP=no', '-o', 'ControlMaster=no', '-o', 'ClearAllForwardings=yes',
            '-o', 'ForwardAgent=no', '-o', 'ForwardX11=no', '-o', 'PermitLocalCommand=no',
            '-o', 'ConnectTimeout=10', '-o', 'ConnectionAttempts=1', '--', host]


def _exchange(arguments, document):
    payload = json.dumps(document, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii') + b'\n'
    deadline = time.monotonic() + _TIMEOUT
    response = bytearray()
    try:
        with tempfile.TemporaryFile() as request:
            request.write(payload)
            request.seek(0)
            with subprocess.Popen(arguments, stdin=request, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
                try:
                    with DefaultSelector() as selector:
                        selector.register(child.stdout, EVENT_READ)
                        while True:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0 or not selector.select(remaining):
                                raise TimeoutError()
                            block = os.read(child.stdout.fileno(), _REPLY_LIMIT + 1 - len(response))
                            if not block:
                                break
                            response.extend(block)
                            if len(response) > _REPLY_LIMIT:
                                raise EquipmentRegistryWriterError(REPLY_INVALID)
                    if child.wait(timeout=max(0, deadline - time.monotonic())) != 0:
                        raise EquipmentRegistryWriterError(UNAVAILABLE)
                finally:
                    if child.poll() is None:
                        child.kill()
    except (OSError, subprocess.SubprocessError):
        raise EquipmentRegistryWriterError(UNAVAILABLE) from None
    return bytes(response)


def _scoped_reply(raw, scope, fields):
    try:
        reply = json.loads(raw.decode('ascii'), object_pairs_hook=_unique_fields)
        if (type(reply) is not dict or reply.keys() != scope.keys() | fields
                or any(type(reply[name]) is not type(expected) or reply[name] != expected for name, expected in scope.items())):
            raise ValueError()
    except (ValueError, RecursionError):
        raise EquipmentRegistryWriterError(REPLY_INVALID) from None
    return reply


def _receipt(raw, scope, field):
    reply = _scoped_reply(raw, scope, {'generation', field})
    if type(reply['generation']) is not int or reply['generation'] != scope['expected_generation'] + 1:
        raise EquipmentRegistryWriterError(REPLY_INVALID)
    return reply


class EquipmentRegistryWriter:
    def __init__(self, deployment_id, folder, ssh_args):
        self._deployment_id = deployment_id
        self._folder = folder
        self._ssh_args = tuple(ssh_args)

    def _request_scope(self, deployment_id, epoch, expected_generation, operation_id):
        if deployment_id != self._deployment_id:
            raise EquipmentRegistryWriterError(SCOPE_INVALID)
        return {**_scope(deployment_id, epoch, expected_generation, operation_id), 'destination_path': self._folder}

    def reserve(self, *, deployment_id, epoch, expected_generation, operation_id):
        scope = self._request_scope(deployment_id, epoch, expected_generation, operation_id)
        raw = _exchange([*self._ssh_args, RESERVE_COMMAND], scope)
        reply = _receipt(raw, scope, 'committed')
        if type(reply['committed']) is not bool:
            raise EquipmentRegistryWriterError(REPLY_INVALID)
        return {'generation': reply['generation'], 'committed': reply['committed']}

    def commit(self, checkpoint, *, deployment_id, epoch, expected_generation, operation_id):
        scope = self._request_scope(deployment_id, epoch, expected_generation, operation_id)
        if type(checkpoint) is not bytes or not 1 <= len(checkpoint) <= MAX_CHECKPOINT_BYTES:
            raise EquipmentRegistryWriterError(SCOPE_INVALID)
        document = {**scope, 'checkpoint': base64.b64encode(checkpoint).decode('ascii')}
        raw = _exchange([*self._ssh_args, COMMIT_COMMAND], document)
        reply = _receipt(raw, scope, 'checkpoint_sha256')
        if reply['checkpoint_sha256'] != sha256(checkpoint).hexdigest():
            raise EquipmentRegistryWriterError(REPLY_INVALID)
        return reply['generation']

    def reserve_radio_sessions(self, *, deployment_id, device_uid, installation_id, request_id, mode, minimum_boot,
                               known_local_floor=0):
        if (deployment_id != self._deployment_id or not valid_uid(device_uid)
                or any(type(value) is not str or not _IDENTIFIER.fullmatch(value) or value == '0' * 32
                       for value in (installation_id, request_id))
                or mode not in ('normal', 'restore') or type(minimum_boot) is not int
                or not 1 <= minimum_boot <= _MAX_RADIO_BOOT or type(known_local_floor) is not int
                or not 0 <= known_local_floor <= _MAX_RADIO_BOOT or mode == 'restore' and known_local_floor != 0):
            raise EquipmentRegistryWriterError(SCOPE_INVALID)
        scope = dict(destination_path=self._folder, deployment_id=deployment_id, device_uid=device_uid,
                     installation_id=installation_id, request_id=request_id, mode=mode, minimum_boot=minimum_boot)
        raw = _exchange([*self._ssh_args, RADIO_SESSIONS_COMMAND], {**scope, 'known_local_floor': known_local_floor})
        reply = _scoped_reply(raw, scope, {'first_boot', 'last_boot', 'floor_known'})
        first, last = reply['first_boot'], reply['last_boot']
        if (reply['floor_known'] is not True or type(first) is not int or type(last) is not int
                or not minimum_boot < first <= last <= _MAX_RADIO_BOOT
                or last != min(first + _RADIO_BLOCK_SIZE - 1, _MAX_RADIO_BOOT)):
            raise EquipmentRegistryWriterError(REPLY_INVALID)
        return {name: reply[name] for name in ('deployment_id', 'device_uid', 'installation_id', 'request_id',
                                              'first_boot', 'last_boot', 'floor_known')}


def load_equipment_registry_writer(config_root, deployment_id):
    """Carga el escritor de un despliegue si existe su configuración privada."""
    if config_root is None:
        return None
    if not valid_uid(deployment_id):
        raise EquipmentRegistryWriterError(SCOPE_INVALID)
    root = Path(config_root).absolute()
    directory = root / deployment_id
    try:
        _private_directory(root)
        _private_directory(directory)
    except FileNotFoundError:
        return None
    except OSError:
        raise EquipmentRegistryWriterError(CONFIG_INVALID) from None
    try:
        config = json.loads(_private_file(directory / 'writer.json', 8192), object_pairs_hook=_unique_fields)
        if type(config) is not dict or config.keys() != {'host', 'port', 'path', 'username'}:
            raise ValueError()
        host, folder = _normalized_host(config['host']), _normalized_folder(config['path'])
        port, username = config['port'], config['username']
        if (type(port) is not int or not 1 <= port <= 65535 or type(username) is not str
                or not _USERNAME.fullmatch(username)):
            raise ValueError()
        identity, known_hosts = directory / 'identity', directory / 'known_hosts'
        if not isinstance(load_ssh_private_key(_private_file(identity, 8192), password=None), Ed25519PrivateKey):
            raise ValueError()
        _require_pin(_private_file(known_hosts, 16384), host, port)
        arguments = _ssh_args(host, port, username, identity, known_hosts)
    except (OSError, TypeError, ValueError, RecursionError, UnsupportedAlgorithm):
        raise EquipmentRegistryWriterError(CONFIG_INVALID) from None
    return EquipmentRegistryWriter(deployment_id, folder, arguments)
