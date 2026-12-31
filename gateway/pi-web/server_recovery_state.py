"""Acceso local a la recuperación del Servidor sin depender de Keycloak."""

from contextlib import closing, contextmanager
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time


COOKIE = '__Secure-modulinkr-server-recovery'
SESSION_LIFETIME = 15 * 60
RETRY_WINDOW = 15 * 60
ATTEMPT_LIMIT = 6
_CREDENTIAL = re.compile(r'[A-Za-z0-9_-]{43}\Z')
_TICKET = re.compile(r'1\.([0-9]{1,12})\.([0-9]{1,12})\.[A-Za-z0-9_-]{43}\.([0-9a-f]{64})\Z')
_COOKIE_DOMAIN = b'modulinkr/server-recovery/session/v1\x00'
_CONTINUATION_DOMAIN = b'modulinkr/server-recovery/continuation/v1\x00'
_STORAGE = 'server_recovery_storage_unavailable'
_NO_CREDENTIAL = 'server_recovery_credential_required'
_NO_SESSION = 'server_recovery_session_required'


class RecoveryError(ValueError):
    def __init__(self, code, *, retry_after=None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


def _digest(value):
    return sha256(value.encode('ascii')).digest()


def _mac(key, value):
    return hmac.new(key, _COOKIE_DOMAIN + value.encode('ascii'), sha256).hexdigest()


def _ticket(key, now):
    body = f'1.{now}.{now + SESSION_LIFETIME}.{secrets.token_urlsafe(32)}'
    return body + '.' + _mac(key, body)


class ServerRecoveryState:
    def __init__(self, directory, *, clock=None):
        self.directory = Path(directory)
        self.path = self.directory / 'access.db'
        self.clock = clock or time.time

    def _connect(self, *, create=False):
        if create:
            parent = self.directory.parent.lstat()
            if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
                    or parent.st_mode & 0o022):
                raise RecoveryError(_STORAGE)
            self.directory.mkdir(mode=0o700, exist_ok=True)
        try:
            directory = self.directory.lstat()
        except FileNotFoundError:
            raise RecoveryError(_NO_CREDENTIAL) from None
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
                or directory.st_mode & 0o077):
            raise RecoveryError(_STORAGE)
        if create:
            try:
                descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(descriptor)
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            raise RecoveryError(_NO_CREDENTIAL) from None
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise RecoveryError(_STORAGE)
        connection = sqlite3.connect(self.path, timeout=3)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _transaction(self, *, create=False, readonly=False):
        try:
            with closing(self._connect(create=create)) as connection, connection:
                if not readonly:
                    connection.execute('BEGIN IMMEDIATE')
                if create:
                    connection.execute("""
                        CREATE TABLE IF NOT EXISTS server_recovery (
                            id INTEGER PRIMARY KEY CHECK (id = 1),
                            credential_hash BLOB NOT NULL CHECK (length(credential_hash) = 32),
                            signing_key BLOB NOT NULL CHECK (length(signing_key) = 32),
                            session_hash BLOB CHECK (session_hash IS NULL OR length(session_hash) = 32),
                            first_failure INTEGER,
                            attempts INTEGER NOT NULL,
                            observed_at INTEGER NOT NULL
                        )
                    """)
                yield connection
        except (OSError, sqlite3.Error):
            raise RecoveryError(_STORAGE) from None

    @staticmethod
    def _row(connection):
        try:
            return connection.execute('SELECT * FROM server_recovery WHERE id = 1').fetchone()
        except sqlite3.OperationalError as error:
            if str(error) != 'no such table: server_recovery':
                raise
            return None

    def configured(self):
        try:
            with self._transaction(readonly=True) as connection:
                return self._row(connection) is not None
        except RecoveryError as error:
            if error.code != _NO_CREDENTIAL:
                raise
            return False

    def issue(self, *, rotate=False):
        """Emite una credencial nueva y devuelve el único ejemplar de texto."""
        with self._transaction(create=True) as connection:
            previous = self._row(connection)
            if previous is not None and not rotate:
                raise RecoveryError('server_recovery_credential_exists')
            credential = secrets.token_urlsafe(32)
            connection.execute("""
                INSERT INTO server_recovery (id, credential_hash, signing_key, attempts, observed_at)
                VALUES (1, ?, ?, 0, ?)
                ON CONFLICT (id) DO UPDATE SET
                    credential_hash = excluded.credential_hash, signing_key = excluded.signing_key,
                    attempts = 0, first_failure = NULL, session_hash = NULL,
                    observed_at = excluded.observed_at
            """, (_digest(credential), secrets.token_bytes(32), int(self.clock())))
        return credential

    def unlock(self, credential):
        valid_format = isinstance(credential, str) and _CREDENTIAL.fullmatch(credential)
        digest = _digest(credential if valid_format else '')
        with self._transaction() as connection:
            row = self._row(connection)
            if row is None:
                raise RecoveryError(_NO_CREDENTIAL)
            now = int(self.clock())
            if now < row['observed_at']:
                raise RecoveryError('server_recovery_rate_limited',
                                    retry_after=min(RETRY_WINDOW, row['observed_at'] - now))
            start = row['first_failure']
            active = start is not None and now < start + RETRY_WINDOW
            if active and row['attempts'] >= ATTEMPT_LIMIT:
                raise RecoveryError('server_recovery_rate_limited', retry_after=start + RETRY_WINDOW - now)
            matches = hmac.compare_digest(digest, row['credential_hash'])
            if matches and valid_format:
                ticket = _ticket(row['signing_key'], now)
                connection.execute("""
                    UPDATE server_recovery SET session_hash = ?, first_failure = NULL,
                        attempts = 0, observed_at = ? WHERE id = 1
                """, (_digest(ticket), now))
                return ticket
            connection.execute("""
                UPDATE server_recovery SET attempts = ?, first_failure = ?, observed_at = ? WHERE id = 1
            """, ((row['attempts'] + 1) if active else 1, start if active else now, now))
        raise RecoveryError('server_recovery_credential_invalid')

    @staticmethod
    def _ticket_window(row, token):
        match = _TICKET.fullmatch(token) if isinstance(token, str) else None
        if row is None or not match or row['session_hash'] is None:
            raise RecoveryError(_NO_SESSION)
        issued, expires = int(match[1]), int(match[2])
        if (expires - issued != SESSION_LIFETIME
                or not hmac.compare_digest(_mac(row['signing_key'], token.rsplit('.', 1)[0]), match[3])
                or not hmac.compare_digest(_digest(token), row['session_hash'])):
            raise RecoveryError(_NO_SESSION)
        return issued, expires

    def _session_state(self, token, *, revoke=False, continuation=False):
        try:
            with self._transaction() as connection:
                row = self._row(connection)
                issued, expires = self._ticket_window(row, token)
                now = int(self.clock())
                if now < max(issued, row['observed_at']):
                    raise RecoveryError(_NO_SESSION)
                if revoke or now >= expires:
                    connection.execute('UPDATE server_recovery SET session_hash = NULL, observed_at = ? WHERE id = 1',
                                       (now,))
                elif now != row['observed_at']:
                    connection.execute('UPDATE server_recovery SET observed_at = ? WHERE id = 1', (now,))
                if continuation and now < expires:
                    return hmac.new(row['signing_key'], _CONTINUATION_DOMAIN, sha256).hexdigest()
        except RecoveryError as error:
            if error.code != _NO_CREDENTIAL:
                raise
            raise RecoveryError(_NO_SESSION) from None
        if now >= expires:
            raise RecoveryError(_NO_SESSION)
        return expires

    def session(self, token):
        return self._session_state(token)

    def continuation_owner(self, token):
        return self._session_state(token, continuation=True)

    def revoke(self, token):
        self._session_state(token, revoke=True)
