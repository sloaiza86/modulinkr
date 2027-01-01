"""Conserva el destino de red asociado a una carga durante su vigencia."""

from dataclasses import dataclass, field
import json
from math import isfinite
import os
from pathlib import Path
import stat
from threading import Lock
import time

from backup_destinations import validate_destination
from backup_store import HANDLE, UPLOAD_LIFETIME, BackupStoreError, _digest


PROTECTED_SOURCE_DIRECTORY = Path('/etc/modulinkr/equipment-registry')
PROTECTED_SOURCE_FIELDS = {'kind', 'host', 'port', 'path', 'host_fingerprint'}


def _read_protected_file(path, owner, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_nlink != 1
                or info.st_mode & 0o037 or not 1 <= info.st_size <= limit):
            raise BackupStoreError('server_backup_trust_recovery_required')
        contents = stream.read(limit + 1)
        if len(contents) != info.st_size:
            raise BackupStoreError('server_backup_trust_recovery_required')
        return contents


def configured_registry_reader(destination, *, directory=PROTECTED_SOURCE_DIRECTORY, owner=0):
    if destination.get('kind') != 'sftp':
        return None
    try:
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != owner or info.st_mode & 0o027:
            raise BackupStoreError('server_backup_trust_recovery_required')
        properties = json.loads(_read_protected_file(directory / 'peer.json', owner, 8192))
    except FileNotFoundError:
        return None
    if type(properties) is not dict or properties.keys() != {'destination', 'username'}:
        raise BackupStoreError('server_backup_trust_recovery_required')
    selected = {name: destination[name] for name in PROTECTED_SOURCE_FIELDS}
    if properties['destination'] != selected:
        return None
    from backup_registry_ssh import create_sftp_registry_reader

    secret = _read_protected_file(directory / 'reader.key', owner, 16384).decode('ascii')
    return create_sftp_registry_reader(destination, username=properties['username'], private_key=secret)


@dataclass(frozen=True)
class _SourceGrant:
    expires_at: float
    destination: dict = field(repr=False)


def _key(owner, upload_id):
    if not isinstance(owner, str) or not owner or not isinstance(upload_id, str) or not HANDLE.fullmatch(upload_id):
        return None
    try:
        return _digest(owner), upload_id
    except UnicodeError:
        return None


class BackupRegistrySources:
    def __init__(self, *, clock=time.time, capacity=32, protected_loader=None):
        if type(capacity) is not int or capacity < 1:
            raise ValueError('backup_registry_source_capacity_invalid')
        self._clock = clock
        self._capacity = capacity
        self._protected_loader = protected_loader
        self._grants = {}
        self._lock = Lock()

    def _expire(self, now):
        for key, grant in tuple(self._grants.items()):
            if grant.expires_at <= now:
                del self._grants[key]

    def associate(self, owner, upload_id, destination, *, expires_at=None):
        key = _key(owner, upload_id)
        if key is None:
            raise BackupStoreError('backup_request_invalid')
        target = validate_destination(destination)
        del target['credential']
        if expires_at is not None and (type(expires_at) not in (int, float)
                                       or type(expires_at) is float and not isfinite(expires_at)):
            raise BackupStoreError('backup_request_invalid')
        with self._lock:
            now = self._clock()
            deadline = now + UPLOAD_LIFETIME
            if expires_at is not None:
                deadline = min(deadline, expires_at)
            self._expire(now)
            if deadline <= now:
                raise BackupStoreError('backup_session_expired')
            current = self._grants.get(key)
            if current is not None:
                if current.destination != target:
                    raise BackupStoreError('backup_destination_invalid')
                return
            if len(self._grants) == self._capacity:
                del self._grants[next(iter(self._grants))]
            self._grants[key] = _SourceGrant(deadline, target)

    def _lookup(self, owner, upload_id):
        key = _key(owner, upload_id)
        if key is None:
            return None
        with self._lock:
            self._expire(self._clock())
            return self._grants.get(key)

    def resolve(self, owner, upload_id):
        grant = self._lookup(owner, upload_id)
        return grant.destination.copy() if grant is not None else None

    def resolve_protected(self, owner, upload_id):
        """Consulta un cargador autorizado sin entregarle la contraseña de las copias."""
        if self._protected_loader is None:
            return None
        grant = self._lookup(owner, upload_id)
        if grant is None:
            return None
        capability = self._protected_loader(grant.destination.copy())
        if not callable(capability) or self._lookup(owner, upload_id) is not grant:
            return None

        def proof(challenge):
            if self._lookup(owner, upload_id) is not grant:
                raise BackupStoreError('backup_session_expired')
            result = capability(challenge)
            if self._lookup(owner, upload_id) is not grant:
                raise BackupStoreError('backup_session_expired')
            return result

        return proof
