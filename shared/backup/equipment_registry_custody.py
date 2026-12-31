"""Conserva y acredita la última generación del registro en el destino de copias."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from server.api.equipment_recovery_checkpoint import (
    ATTESTATION_DOMAIN,
    MAX_ATTESTATION_SECONDS,
    MAX_COUNTER,
    EquipmentRecoveryCheckpointError,
    validate_equipment_recovery_checkpoint,
)


STATE_INVALID = 'equipment_registry_custody_state_invalid'
SCOPE_INVALID = 'equipment_registry_custody_scope_invalid'
CONFLICT = 'equipment_registry_custody_conflict'
PENDING = 'equipment_registry_custody_pending'
UNAVAILABLE = 'equipment_registry_custody_unavailable'
RADIO_FLOOR_UNKNOWN = 'equipment_registry_custody_radio_floor_unknown'
RADIO_FLOOR_EXHAUSTED = 'equipment_registry_custody_radio_floor_exhausted'
_HEX = re.compile(r'[0-9a-f]+')
_DATABASE = 'equipment-registry.sqlite'
_MAX_RADIO_BOOT = 0xFFFFFFFF
_RADIO_SESSION_BLOCK_SIZE = 256


class EquipmentRegistryCustodyError(ValueError):
    pass


@dataclass(frozen=True)
class RegistryReservation:
    generation: int
    committed: bool


def _valid_hex(value, length):
    return type(value) is str and len(value) == length and _HEX.fullmatch(value) and value != '0' * length


def _require_mutation_scope(deployment, epoch, expected_generation, operation):
    if (not _valid_hex(deployment, 12) or not _valid_hex(epoch, 32) or not _valid_hex(operation, 32)
            or type(expected_generation) is not int or not 0 <= expected_generation < MAX_COUNTER):
        raise EquipmentRegistryCustodyError(SCOPE_INVALID)


def _private_directory(directory):
    details = directory.lstat()
    if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.geteuid() or details.st_mode & 0o077:
        raise EquipmentRegistryCustodyError(STATE_INVALID)


class EquipmentRegistryCustody:
    def __init__(self, state_directory, signing_key, *, clock=time.time):
        if not isinstance(signing_key, Ed25519PrivateKey):
            raise EquipmentRegistryCustodyError(STATE_INVALID)
        self.path = Path(state_directory).absolute() / _DATABASE
        self.signing_key = signing_key
        self.clock = clock
        self.public_key = signing_key.public_key().public_bytes_raw()
        with self._transaction():
            pass

    @classmethod
    def initialize(cls, state_directory, signing_key, *, clock=time.time):
        """Aprovisiona una custodia nueva en un directorio ajeno a la rotación de copias."""
        if not isinstance(signing_key, Ed25519PrivateKey):
            raise EquipmentRegistryCustodyError(STATE_INVALID)
        directory = Path(state_directory).absolute()
        try:
            directory.mkdir(mode=0o700, exist_ok=True)
            _private_directory(directory)
            path = directory / _DATABASE
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(descriptor)
        except OSError:
            raise EquipmentRegistryCustodyError(STATE_INVALID) from None

        with _database(path) as connection:
            connection.execute('''CREATE TABLE custody_signer(
                id INTEGER PRIMARY KEY CHECK(id=1), public_key BLOB NOT NULL CHECK(length(public_key)=32))''')
            connection.execute('INSERT INTO custody_signer VALUES(1,?)', (signing_key.public_key().public_bytes_raw(),))
            connection.execute('''CREATE TABLE registry_heads(
                deployment_id TEXT PRIMARY KEY NOT NULL, epoch TEXT NOT NULL, generation INTEGER NOT NULL,
                operation_id TEXT NOT NULL, checkpoint BLOB, checkpoint_sha256 BLOB,
                CHECK((checkpoint IS NULL AND checkpoint_sha256 IS NULL) OR
                      (checkpoint IS NOT NULL AND checkpoint_sha256 IS NOT NULL AND length(checkpoint_sha256)=32)))''')
            connection.execute('''CREATE TABLE registry_operations(
                deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL, PRIMARY KEY(deployment_id,operation_id))''')
        try:
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError:
            raise EquipmentRegistryCustodyError(UNAVAILABLE) from None
        return cls(directory, signing_key, clock=clock)

    @contextmanager
    def _transaction(self):
        with _database(self.path) as connection:
            signer = connection.execute('SELECT public_key FROM custody_signer WHERE id=1').fetchone()
            if signer is None or signer[0] != self.public_key:
                raise EquipmentRegistryCustodyError(STATE_INVALID)
            yield connection

    def reserve(self, *, deployment_id, epoch, expected_generation, operation_id):
        _require_mutation_scope(deployment_id, epoch, expected_generation, operation_id)
        generation = expected_generation + 1
        with self._transaction() as connection:
            head = _head(connection, deployment_id)
            if head is None:
                if expected_generation != 0:
                    raise EquipmentRegistryCustodyError(CONFLICT)
            else:
                if head['epoch'] != epoch:
                    raise EquipmentRegistryCustodyError(CONFLICT)
                if (head['operation_id'], head['generation']) == (operation_id, generation):
                    return RegistryReservation(generation, committed=head['checkpoint'] is not None)
                if head['generation'] != expected_generation or head['checkpoint'] is None:
                    raise EquipmentRegistryCustodyError(CONFLICT)
            try:
                connection.execute('INSERT INTO registry_operations VALUES(?,?)', (deployment_id, operation_id))
            except sqlite3.IntegrityError:
                raise EquipmentRegistryCustodyError(CONFLICT) from None
            connection.execute('''INSERT INTO registry_heads VALUES(?,?,?,?,NULL,NULL)
                ON CONFLICT(deployment_id) DO UPDATE SET generation=excluded.generation,
                    operation_id=excluded.operation_id, checkpoint=NULL, checkpoint_sha256=NULL''',
                               (deployment_id, epoch, generation, operation_id))
        return RegistryReservation(generation, committed=False)

    def commit(self, checkpoint, *, deployment_id, epoch, expected_generation, operation_id):
        _require_mutation_scope(deployment_id, epoch, expected_generation, operation_id)
        generation = expected_generation + 1
        try:
            validate_equipment_recovery_checkpoint(checkpoint, deployment_id=deployment_id, epoch=epoch,
                                                  generation=generation)
        except EquipmentRecoveryCheckpointError:
            raise EquipmentRegistryCustodyError(SCOPE_INVALID) from None
        digest = sha256(checkpoint).digest()
        with self._transaction() as connection:
            head = _head(connection, deployment_id)
            if head is None or (head['epoch'], head['generation'], head['operation_id']) != (
                    epoch, generation, operation_id):
                raise EquipmentRegistryCustodyError(CONFLICT)
            if head['checkpoint'] is None:
                connection.execute('UPDATE registry_heads SET checkpoint=?,checkpoint_sha256=? WHERE deployment_id=?',
                                   (checkpoint, digest, deployment_id))
            elif (head['checkpoint'], head['checkpoint_sha256']) != (checkpoint, digest):
                raise EquipmentRegistryCustodyError(CONFLICT)
        return generation

    def reserve_radio_sessions(self, *, deployment_id, device_uid, installation_id, request_id, mode,
                               minimum_boot, known_local_floor=0):
        """Persiste la reserva de la identidad física antes de devolver el bloque."""
        if (not _valid_hex(deployment_id, 12) or not _valid_hex(device_uid, 12)
                or not _valid_hex(installation_id, 32) or not _valid_hex(request_id, 32)
                or type(mode) is not str or mode not in ('normal', 'restore')
                or type(minimum_boot) is not int or not 1 <= minimum_boot <= _MAX_RADIO_BOOT
                or type(known_local_floor) is not int or not 0 <= known_local_floor <= _MAX_RADIO_BOOT
                or mode == 'restore' and known_local_floor != 0):
            raise EquipmentRegistryCustodyError(SCOPE_INVALID)

        scope = deployment_id, device_uid
        operation = installation_id, mode, minimum_boot
        with self._transaction() as connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS radio_session_reservations(
                deployment_id TEXT NOT NULL, device_uid TEXT NOT NULL, request_id TEXT NOT NULL,
                installation_id TEXT NOT NULL, mode TEXT NOT NULL, minimum_boot INTEGER NOT NULL,
                first_boot INTEGER NOT NULL, last_boot INTEGER NOT NULL,
                PRIMARY KEY(deployment_id,device_uid,request_id), UNIQUE(deployment_id,device_uid,last_boot),
                CHECK(first_boot > minimum_boot AND last_boot >= first_boot))''')
            existing = connection.execute('''SELECT installation_id,mode,minimum_boot,first_boot,last_boot
                FROM radio_session_reservations WHERE deployment_id=? AND device_uid=? AND request_id=?''',
                                          (*scope, request_id)).fetchone()
            if existing is not None:
                if tuple(existing)[:3] != operation:
                    raise EquipmentRegistryCustodyError(CONFLICT)
                first, last = existing['first_boot'], existing['last_boot']
            else:
                previous = connection.execute('''SELECT last_boot FROM radio_session_reservations
                    WHERE deployment_id=? AND device_uid=? ORDER BY last_boot DESC LIMIT 1''', scope).fetchone()
                if previous is None and mode == 'restore':
                    raise EquipmentRegistryCustodyError(RADIO_FLOOR_UNKNOWN)
                floor = max(minimum_boot, known_local_floor, previous['last_boot'] if previous else 0)
                if floor == _MAX_RADIO_BOOT:
                    raise EquipmentRegistryCustodyError(RADIO_FLOOR_EXHAUSTED)
                first, last = floor + 1, min(floor + _RADIO_SESSION_BLOCK_SIZE, _MAX_RADIO_BOOT)
                connection.execute('INSERT INTO radio_session_reservations VALUES(?,?,?,?,?,?,?,?)',
                                   (*scope, request_id, *operation, first, last))

        return dict(deployment_id=deployment_id, device_uid=device_uid, installation_id=installation_id,
                    request_id=request_id, first_boot=first, last_boot=last, floor_known=True)

    def attest(self, *, deployment_id, operation_id, snapshot_id, challenge, expires_at):
        if (not _valid_hex(deployment_id, 12) or not _valid_hex(operation_id, 32) or not _valid_hex(snapshot_id, 64)
                or type(challenge) is not bytes or len(challenge) != 32 or not any(challenge)
                or type(expires_at) is not int or not 1 <= expires_at <= MAX_COUNTER):
            raise EquipmentRegistryCustodyError(SCOPE_INVALID)
        with self._transaction() as connection:
            head = _head(connection, deployment_id)
            if head is None:
                raise EquipmentRegistryCustodyError(UNAVAILABLE)
            checkpoint, digest = head['checkpoint'], head['checkpoint_sha256']
            if checkpoint is None:
                raise EquipmentRegistryCustodyError(PENDING)
            if not checkpoint or sha256(checkpoint).digest() != digest:
                raise EquipmentRegistryCustodyError(STATE_INVALID)
            issued_at = int(self.clock())
            if not 1 <= issued_at < expires_at or expires_at - issued_at > MAX_ATTESTATION_SECONDS:
                raise EquipmentRegistryCustodyError(SCOPE_INVALID)
            attestation = json.dumps(dict(version=1, deployment_id=deployment_id, operation_id=operation_id,
                                          snapshot_id=snapshot_id, challenge=challenge.hex(), epoch=head['epoch'],
                                          generation=head['generation'], checkpoint_sha256=digest.hex(),
                                          issued_at=issued_at, expires_at=expires_at, pending=False),
                                     sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
            signature = self.signing_key.sign(ATTESTATION_DOMAIN + attestation)
        return {name: base64.b64encode(value).decode('ascii') for name, value in
                (('checkpoint', checkpoint), ('attestation', attestation), ('signature', signature))}


def _head(connection, deployment_id):
    return connection.execute('SELECT * FROM registry_heads WHERE deployment_id=?', (deployment_id,)).fetchone()


@contextmanager
def _database(path):
    try:
        _private_directory(path.parent)
        details = path.lstat()
        if (not stat.S_ISREG(details.st_mode) or details.st_nlink != 1 or details.st_uid != os.geteuid()
                or details.st_mode & 0o077):
            raise EquipmentRegistryCustodyError(STATE_INVALID)
        connection = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA synchronous=EXTRA')
            with connection:
                connection.execute('BEGIN IMMEDIATE')
                yield connection
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        raise EquipmentRegistryCustodyError(UNAVAILABLE) from None
