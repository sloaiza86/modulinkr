"""Administra la reserva persistente de sesiones de transmisión del Gateway."""

from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
from secrets import token_hex
import sqlite3
from sqlite_contention import gateway_connect
import stat
from typing import NamedTuple


MAX_BOOT = 0xFFFFFFFF
PREFETCH_AT = 4
_UID = re.compile(r'[0-9a-f]{12}')
_IDENTIFIER = re.compile(r'[0-9a-f]{32}')


class RadioSessionUnavailable(ValueError):
    pass


class RadioSession(NamedTuple):
    boot: int
    installation_id: str | None


def _identifier(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) and any(char != '0' for char in value)


def _device(value):
    if not _identifier(value, _UID):
        raise ValueError('gateway_radio_session_request_invalid')
    return value


class RadioSessionLedger:
    def __init__(self, database):
        self.path = Path(database).parent / '.modulinkr-radio-sessions.sqlite'

    def _marker(self, uid):
        return self.path.parent / f'.modulinkr-radio-reservation-{uid}'

    def _requires_reservation(self, uid):
        return os.path.lexists(self._marker(uid))

    def _require_reservation(self, uid):
        # La guarda conserva el bloqueo si desaparece solo el SQLite lateral.
        descriptor = os.open(self._marker(uid), os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        descriptor = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    @contextmanager
    def _connect(self, *, write=False):
        try:
            if write:
                descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                try:
                    info = os.fstat(descriptor)
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise RadioSessionUnavailable('gateway_radio_session_storage_unavailable')
                    if stat.S_IMODE(info.st_mode) != 0o600:
                        os.fchmod(descriptor, 0o600)
                finally:
                    os.close(descriptor)
            uri = self.path.absolute().as_uri() + ('?mode=rw' if write else '?mode=ro')
            with closing(gateway_connect(uri, uri=True, timeout=5)) as connection, connection:
                connection.row_factory = sqlite3.Row
                if write:
                    connection.execute('PRAGMA synchronous=FULL')
                    connection.execute('BEGIN IMMEDIATE')
                    self._create(connection)
                else:
                    connection.execute('BEGIN')
                yield connection
        except (OSError, sqlite3.Error) as error:
            raise RadioSessionUnavailable('gateway_radio_session_storage_unavailable') from error

    @staticmethod
    def _create(connection):
        connection.execute('CREATE TABLE IF NOT EXISTS sessions(uid TEXT PRIMARY KEY, boot INTEGER NOT NULL)')
        connection.execute('''CREATE TABLE IF NOT EXISTS radio_installations (
            uid TEXT PRIMARY KEY, installation_id TEXT UNIQUE NOT NULL, deployment_id TEXT,
            restoration_id TEXT, restore_request_id TEXT, pending_request_id TEXT, pending_minimum INTEGER)''')
        connection.execute('''CREATE TABLE IF NOT EXISTS radio_reservations (
            request_id TEXT PRIMARY KEY, uid TEXT NOT NULL, installation_id TEXT NOT NULL, deployment_id TEXT NOT NULL,
            minimum_boot INTEGER NOT NULL, first_boot INTEGER NOT NULL, last_boot INTEGER NOT NULL)''')
        connection.execute('''CREATE INDEX IF NOT EXISTS radio_reserved_boots
            ON radio_reservations(uid, installation_id, first_boot, last_boot)''')

    @staticmethod
    def _scope(connection, uid):
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='radio_installations'").fetchone():
            return None
        return connection.execute('SELECT * FROM radio_installations WHERE uid=?', (uid,)).fetchone()

    @staticmethod
    def _boot(connection, uid):
        row = connection.execute('SELECT boot FROM sessions WHERE uid=?', (uid,)).fetchone()
        if row is None:
            return 0
        if type(row[0]) is not int or not 1 <= row[0] <= MAX_BOOT:
            raise RadioSessionUnavailable('gateway_radio_session_storage_unavailable')
        return row[0]

    @staticmethod
    def _reserved(connection, scope, boot):
        return connection.execute('''SELECT 1 FROM radio_reservations WHERE uid=? AND installation_id=?
            AND first_boot<=? AND last_boot>=?''', (scope['uid'], scope['installation_id'], boot, boot)).fetchone() is not None

    @staticmethod
    def _requires(scope):
        return scope is not None and (scope['deployment_id'] is not None or scope['restoration_id'] is not None)

    @staticmethod
    def _request(installation_id, request_id, minimum_boot):
        return dict(installation_id=installation_id, request_id=request_id, minimum_boot=minimum_boot)

    @staticmethod
    def _highest_grant(connection, uid):
        return connection.execute('SELECT COALESCE(max(last_boot), 0) FROM radio_reservations WHERE uid=?', (uid,)).fetchone()[0]

    def prepare_request(self, device_uid, *, restore=False, restoration_id=None):
        uid = _device(device_uid)
        if type(restore) is not bool or restoration_id is not None and (not restore or not _identifier(restoration_id, _IDENTIFIER)):
            raise ValueError('gateway_radio_session_request_invalid')
        restore_key = (restoration_id or '') if restore else None
        with self._connect(write=True) as connection:
            used = self._boot(connection, uid)
            if not restore and used == 0 and not self._requires_reservation(uid):
                return None
            scope = self._scope(connection, uid)
            if scope is None or restore and scope['restoration_id'] != restore_key:
                if restore:
                    self._require_reservation(uid)
                connection.execute('''INSERT INTO radio_installations(uid,installation_id,restoration_id) VALUES(?,?,?)
                    ON CONFLICT(uid) DO UPDATE SET installation_id=excluded.installation_id,
                    restoration_id=excluded.restoration_id, deployment_id=NULL, restore_request_id=NULL,
                    pending_request_id=NULL, pending_minimum=NULL''', (uid, token_hex(16), restore_key))
                scope = self._scope(connection, uid)

            installation = scope['installation_id']
            if restore and scope['restore_request_id'] is not None:
                previous = scope['restore_request_id']
                accepted = connection.execute('SELECT minimum_boot FROM radio_reservations WHERE request_id=? AND installation_id=?',
                                              (previous, installation)).fetchone()
                if accepted is not None:
                    return self._request(installation, previous, accepted[0])
            if scope['pending_request_id'] is not None:
                return self._request(installation, scope['pending_request_id'], scope['pending_minimum'])

            highest = self._highest_grant(connection, uid)
            remaining = connection.execute('''SELECT COALESCE(sum(last_boot - max(first_boot, ?) + 1), 0)
                FROM radio_reservations WHERE uid=? AND installation_id=? AND last_boot>?''',
                (used + 1, uid, installation, used)).fetchone()[0]
            if not restore and remaining > PREFETCH_AT:
                return None
            minimum = max(1, used, highest)
            if minimum >= MAX_BOOT:
                raise RadioSessionUnavailable('gateway_radio_sessions_exhausted')
            identifier = token_hex(16)
            connection.execute('''UPDATE radio_installations SET pending_request_id=?, pending_minimum=?,
                restore_request_id=CASE WHEN ? THEN ? ELSE restore_request_id END WHERE uid=?''',
                (identifier, minimum, restore, identifier, uid))
            return self._request(installation, identifier, minimum)

    def accept_reservation(self, payload):
        if not isinstance(payload, dict) or payload.keys() != {
                'deployment_id', 'device_uid', 'installation_id', 'request_id', 'first_boot', 'last_boot'}:
            raise ValueError('gateway_radio_session_reservation_invalid')
        uid, deployment = payload['device_uid'], payload['deployment_id']
        installation, request = payload['installation_id'], payload['request_id']
        first, last = payload['first_boot'], payload['last_boot']
        if (not _identifier(uid, _UID) or not _identifier(deployment, _UID)
                or not _identifier(installation, _IDENTIFIER) or not _identifier(request, _IDENTIFIER)
                or type(first) is not int or type(last) is not int or not 1 <= first <= last <= MAX_BOOT):
            raise ValueError('gateway_radio_session_reservation_invalid')
        with self._connect(write=True) as connection:
            scope = self._scope(connection, uid)
            if (scope is None or scope['installation_id'] != installation
                    or scope['deployment_id'] not in (None, deployment)):
                raise ValueError('gateway_radio_session_scope_changed')
            accepted = connection.execute('SELECT * FROM radio_reservations WHERE request_id=?', (request,)).fetchone()
            if accepted is not None:
                if (accepted['uid'], accepted['deployment_id'], accepted['installation_id'],
                        accepted['first_boot'], accepted['last_boot']) == (uid, deployment, installation, first, last):
                    return
                raise ValueError('gateway_radio_session_reservation_invalid')
            if (scope['pending_request_id'] != request or first <= scope['pending_minimum']
                    or first <= self._highest_grant(connection, uid)):
                raise ValueError('gateway_radio_session_reservation_invalid')
            raced = self._boot(connection, uid) >= first
            if not raced:
                self._require_reservation(uid)
                connection.execute('INSERT INTO radio_reservations VALUES(?,?,?,?,?,?,?)',
                    (request, uid, installation, deployment, scope['pending_minimum'], first, last))
                connection.execute('UPDATE radio_installations SET deployment_id=? WHERE uid=?', (deployment, uid))
            connection.execute('UPDATE radio_installations SET pending_request_id=NULL,pending_minimum=NULL WHERE uid=?', (uid,))
        if raced:
            raise RadioSessionUnavailable('gateway_radio_session_boot_advanced')

    def has_reservation(self, device_uid):
        uid = _device(device_uid)
        if not self.path.exists():
            return False
        with self._connect() as connection:
            scope = self._scope(connection, uid)
            return scope is not None and connection.execute('''SELECT 1 FROM radio_reservations
                WHERE uid=? AND installation_id=? LIMIT 1''', (uid, scope['installation_id'])).fetchone() is not None

    def session_in_reservation(self, device_uid, boot):
        uid = _device(device_uid)
        if type(boot) is not int or not 1 <= boot <= MAX_BOOT or not self.path.exists():
            return False
        with self._connect() as connection:
            scope = self._scope(connection, uid)
            return scope is not None and self._reserved(connection, scope, boot)

    def claim(self, device_uid, *, previous=None):
        uid = _device(device_uid)
        with self._connect(write=True) as connection:
            used = self._boot(connection, uid)
            if previous is not None and previous.boot != used:
                raise RadioSessionUnavailable('gateway_radio_session_superseded')
            scope = self._scope(connection, uid)
            if self._requires(scope) or self._requires_reservation(uid) or previous is not None and previous.installation_id:
                row = None if scope is None else connection.execute('''SELECT max(first_boot, ?) FROM radio_reservations
                    WHERE uid=? AND installation_id=? AND last_boot>? ORDER BY first_boot LIMIT 1''',
                    (used + 1, uid, scope['installation_id'], used)).fetchone()
                if row is None:
                    raise RadioSessionUnavailable('gateway_radio_sessions_unavailable')
                claim = RadioSession(row[0], scope['installation_id'])
            else:
                if used >= MAX_BOOT:
                    raise RadioSessionUnavailable('gateway_radio_sessions_exhausted')
                claim = RadioSession(used + 1, None)
            connection.execute('INSERT INTO sessions VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET boot=excluded.boot',
                               (uid, claim.boot))
        return claim

    def is_current(self, device_uid, claim):
        uid = _device(device_uid)
        with self._connect() as connection:
            if claim.boot != self._boot(connection, uid):
                raise RadioSessionUnavailable('gateway_radio_session_superseded')
            scope = self._scope(connection, uid)
            if claim.installation_id is None:
                return not (self._requires(scope) or self._requires_reservation(uid))
            return (scope is not None and scope['installation_id'] == claim.installation_id
                    and self._reserved(connection, scope, claim.boot))
