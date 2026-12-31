"""Coordina la publicación del registro antes de que cambie el equipamiento activo."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import stat

from .equipment_recovery_checkpoint import (
    MAX_COUNTER,
    EquipmentRecoveryCheckpointError,
    validate_equipment_recovery_checkpoint,
)


STATE_INVALID = 'equipment_registry_publication_state_invalid'
SCOPE_INVALID = 'equipment_registry_publication_scope_invalid'
CONFLICT = 'equipment_registry_publication_conflict'
BUSY = 'equipment_registry_publication_busy'
UNAVAILABLE = 'equipment_registry_publication_unavailable'
_HEX = re.compile(r'[0-9a-f]+')


class EquipmentRegistryPublicationError(ValueError):
    pass


@dataclass(frozen=True)
class PublicationReservation:
    """Indica si ya se capturó el registro y si el custodio lo confirmó."""

    generation: int
    committed: bool
    checkpoint_saved: bool = False


def _valid_hex(value, size):
    return type(value) is str and len(value) == size and _HEX.fullmatch(value) and value != '0' * size


def _private_file(details):
    return (stat.S_ISREG(details.st_mode) and details.st_nlink == 1 and details.st_uid == os.geteuid()
            and not details.st_mode & 0o077)


def _initialize(connection, scope):
    connection.execute('PRAGMA synchronous=EXTRA')
    tables = {name for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not tables:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('''CREATE TABLE publication_state(
                id INTEGER PRIMARY KEY CHECK(id=1), deployment_id TEXT NOT NULL, epoch TEXT NOT NULL,
                initial_generation INTEGER NOT NULL, generation INTEGER NOT NULL,
                operation_id TEXT, checkpoint BLOB, CHECK(operation_id IS NOT NULL OR checkpoint IS NULL))''')
            connection.execute('''CREATE TABLE publication_receipts(
                operation_id TEXT PRIMARY KEY NOT NULL, generation INTEGER NOT NULL UNIQUE)''')
            connection.execute('INSERT INTO publication_state VALUES(1,?,?,?,?,NULL,NULL)', (*scope, scope[-1]))
    elif tables != {'publication_state', 'publication_receipts'}:
        raise EquipmentRegistryPublicationError(STATE_INVALID)
    recorded = connection.execute('SELECT deployment_id,epoch,initial_generation FROM publication_state WHERE id=1')
    if recorded.fetchone() != scope:
        raise EquipmentRegistryPublicationError(STATE_INVALID)


class EquipmentRegistryPublication:
    def __init__(self, state_path, writer, *, deployment_id, epoch, initial_generation=0):
        if (not _valid_hex(deployment_id, 12) or not _valid_hex(epoch, 32)
                or type(initial_generation) is not int or not 0 <= initial_generation < MAX_COUNTER):
            raise EquipmentRegistryPublicationError(SCOPE_INVALID)
        self.path = Path(state_path).absolute()
        self.scope = (deployment_id, epoch, initial_generation)
        self.writer = writer

    @contextmanager
    def using(self):
        """Excluye otras operaciones locales durante la mutación y su publicación."""
        lock_path = self.path.with_name(self.path.name + '.lock')
        descriptor = None
        connection = None
        try:
            parent = self.path.parent.lstat()
            if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
                raise EquipmentRegistryPublicationError(STATE_INVALID)
            descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            if not _private_file(os.fstat(descriptor)):
                raise EquipmentRegistryPublicationError(STATE_INVALID)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise EquipmentRegistryPublicationError(BUSY) from None

            try:
                database = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                if not _private_file(self.path.lstat()):
                    raise EquipmentRegistryPublicationError(STATE_INVALID) from None
            else:
                os.close(database)
            connection = sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, timeout=5)
            _initialize(connection, self.scope)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except sqlite3.Error:
            raise EquipmentRegistryPublicationError(STATE_INVALID) from None
        except OSError:
            raise EquipmentRegistryPublicationError(UNAVAILABLE) from None
        else:
            yield _PublicationSession(connection, self.writer, self.scope[:2])
        finally:
            try:
                if connection is not None:
                    connection.close()
            finally:
                if descriptor is not None:
                    os.close(descriptor)

    def begin(self, operation_id):
        with self.using() as session:
            return session.begin(operation_id)

    def finish(self, operation_id, checkpoint_factory):
        with self.using() as session:
            return session.finish(operation_id, checkpoint_factory)

    def pending(self):
        with self.using() as session:
            return session.pending()

    def confirmed_generation(self):
        with self.using() as session:
            return session.confirmed_generation()


class _PublicationSession:
    def __init__(self, connection, writer, scope):
        self.connection = connection
        self.writer = writer
        self.deployment, self.epoch = scope

    def _idle_connection(self):
        if self.connection.in_transaction:
            raise EquipmentRegistryPublicationError(BUSY)
        return self.connection

    def _state(self):
        state = self._idle_connection().execute('SELECT generation,operation_id,checkpoint FROM publication_state WHERE id=1')
        row = state.fetchone()
        if row is None:
            raise EquipmentRegistryPublicationError(STATE_INVALID)
        generation, operation_id, checkpoint = row
        if (type(generation) is not int or not 0 <= generation <= MAX_COUNTER
                or operation_id is not None and (not _valid_hex(operation_id, 32) or generation == MAX_COUNTER)):
            raise EquipmentRegistryPublicationError(STATE_INVALID)
        return generation, operation_id, checkpoint

    def _receipt(self, operation_id):
        if not _valid_hex(operation_id, 32):
            raise EquipmentRegistryPublicationError(SCOPE_INVALID)
        recorded = self._idle_connection().execute('SELECT generation FROM publication_receipts WHERE operation_id=?',
                                           (operation_id,)).fetchone()
        return None if recorded is None else recorded[0]

    def _scope(self, operation_id, base):
        return dict(deployment_id=self.deployment, epoch=self.epoch, expected_generation=base,
                    operation_id=operation_id)

    def _reserve(self, operation_id, base):
        try:
            confirmation = self.writer.reserve(**self._scope(operation_id, base))
        except (OSError, ValueError):
            raise EquipmentRegistryPublicationError(UNAVAILABLE) from None
        if (type(confirmation) is not dict or confirmation.keys() != {'generation', 'committed'}
                or type(confirmation['generation']) is not int or confirmation['generation'] != base + 1
                or type(confirmation['committed']) is not bool):
            raise EquipmentRegistryPublicationError(UNAVAILABLE)
        if confirmation['committed']:
            self._confirm(operation_id, base + 1)
        return confirmation['committed']

    def _confirm(self, operation_id, generation):
        with self._idle_connection():
            self.connection.execute('INSERT INTO publication_receipts VALUES(?,?)', (operation_id, generation))
            self.connection.execute('UPDATE publication_state SET generation=?,operation_id=NULL,checkpoint=NULL WHERE id=1',
                                    (generation,))

    def begin(self, operation_id):
        receipt = self._receipt(operation_id)
        if receipt is not None:
            return PublicationReservation(receipt, committed=True, checkpoint_saved=True)
        base, pending, checkpoint = self._state()
        if pending is None and base < MAX_COUNTER:
            with self._idle_connection():
                self.connection.execute('UPDATE publication_state SET operation_id=? WHERE id=1', (operation_id,))
        elif pending != operation_id:
            raise EquipmentRegistryPublicationError(CONFLICT)
        committed = self._reserve(operation_id, base)
        return PublicationReservation(base + 1, committed, checkpoint_saved=checkpoint is not None or committed)

    def finish(self, operation_id, checkpoint_factory):
        receipt = self._receipt(operation_id)
        if receipt is not None:
            return receipt
        base, pending, checkpoint = self._state()
        if pending != operation_id:
            raise EquipmentRegistryPublicationError(CONFLICT)
        if self._reserve(operation_id, base):
            return base + 1
        fresh = checkpoint is None
        if fresh:
            checkpoint = checkpoint_factory(base + 1)
        try:
            validate_equipment_recovery_checkpoint(checkpoint, deployment_id=self.deployment, epoch=self.epoch,
                                                  generation=base + 1)
        except EquipmentRecoveryCheckpointError:
            raise EquipmentRegistryPublicationError(SCOPE_INVALID if fresh else STATE_INVALID) from None
        if fresh:
            with self._idle_connection():
                self.connection.execute('UPDATE publication_state SET checkpoint=? WHERE id=1', (checkpoint,))
        try:
            generation = self.writer.commit(checkpoint, **self._scope(operation_id, base))
        except (OSError, ValueError):
            raise EquipmentRegistryPublicationError(UNAVAILABLE) from None
        if type(generation) is not int or generation != base + 1:
            raise EquipmentRegistryPublicationError(UNAVAILABLE)
        self._confirm(operation_id, generation)
        return generation

    def pending(self):
        return self._state()[1]

    def confirmed_generation(self):
        return self._state()[0]
