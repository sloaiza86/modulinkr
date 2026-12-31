"""Colas de entrada independientes de la base de datos de trabajo."""

import json
import logging
import os
import sqlite3
import threading
import time

LOG = logging.getLogger('modulinkr.inbox')


class Inbox:
    """Una conexión por servicio. El productor y el consumidor comparten el bloqueo."""

    def __init__(self, database):
        path = str(database)
        if path != ':memory:':
            path += '.pending.sqlite'
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                if os.fstat(fd).st_mode & 0o077:
                    raise PermissionError('inbox_permissions')
            finally:
                os.close(fd)
        self.lock = threading.Lock()
        self._changes = 0
        self._untracked = 0
        self._streams = {}
        self.db = sqlite3.connect(path, timeout=1, check_same_thread=False)
        try:
            # SQLite puede rechazar el cambio de diario sin respetar el tiempo de espera.
            started = time.monotonic()
            while True:
                try:
                    self.db.execute('PRAGMA journal_mode=WAL')
                    break
                except sqlite3.OperationalError as error:
                    if (getattr(error, 'sqlite_errorcode', 0) & 0xff) != sqlite3.SQLITE_BUSY or time.monotonic() - started >= 1:
                        raise
                    time.sleep(0.02)
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.execute('''CREATE TABLE IF NOT EXISTS pending(
                id INTEGER PRIMARY KEY, stream TEXT NOT NULL, payload BLOB NOT NULL)''')
            self.db.execute('CREATE INDEX IF NOT EXISTS stream_order ON pending(stream)')
        except Exception:
            self.db.close()
            raise

    def stream_version(self, name):
        # Una escritura ajena a las colas invalida todas las lecturas anteriores.
        if self._changes != self.db.total_changes:
            self._changes = self._untracked = self.db.total_changes
            self._streams.clear()
        return self._streams.get(name, self._untracked)

    def stream_changed(self, name):
        # Las demás colas conservan su recuento al alternar escrituras.
        self._streams[name] = self._changes = self.db.total_changes
        return self._changes

    def require_idle(self):
        if self.db.in_transaction:
            raise sqlite3.ProgrammingError('inbox_transaction_active')

    def queue(self, name, maxlen, **options):
        return PendingQueue(self, name, maxlen, **options)

    def close(self):
        with self.lock:
            self.db.close()


class PendingQueue:
    """Una sola entrega en curso por cola. Se retira tras confirmar el destino."""

    def __init__(self, inbox, name, maxlen, *, logger=LOG, byte_limit=16 * 1024 * 1024):
        self.inbox = inbox
        self.name = name
        self.maxlen = maxlen
        self.byte_limit = byte_limit
        self.log = logger
        self._delivered = None
        self._blocked_at = None
        with inbox.lock:
            inbox.require_idle()
            self._version = None
            self._refresh()
        self.high = False
        if self.count:
            self.log.info('event=inbox.restored queue=%s pending=%d', name, self.count)
            self._pressure()

    def _refresh(self):
        db = self.inbox.db
        # data_version solo cambia si escribe otra conexión.
        version = db.execute('PRAGMA data_version').fetchone()[0], self.inbox.stream_version(self.name)
        if version != self._version:
            self.count, self.size = db.execute(
                'SELECT count(*), coalesce(sum(length(payload)),0) FROM pending WHERE stream=?',
                (self.name,)).fetchone()
            self._version = version

    def __len__(self):
        return self.count

    def _pressure(self):
        if not self.high and (self.count * 5 >= self.maxlen * 4 or self.size * 5 >= self.byte_limit * 4):
            self.high = True
            self.log.warning('event=inbox.high queue=%s pending=%d capacity=%d bytes=%d limit=%d',
                             self.name, self.count, self.maxlen, self.size, self.byte_limit)
        elif self.high and self.count * 2 <= self.maxlen and self.size * 2 <= self.byte_limit:
            self.high = False
            self.log.info('event=inbox.recovered queue=%s pending=%d', self.name, self.count)

    def append(self, item):
        data = json.dumps(item, separators=(',', ':'), allow_nan=False).encode()
        with self.inbox.lock:
            self.inbox.require_idle()
            with self.inbox.db as db:
                db.execute('BEGIN IMMEDIATE')
                self._refresh()
                if self.count >= self.maxlen or self.size + len(data) > self.byte_limit:
                    self.log.error('event=inbox.full queue=%s pending=%d capacity=%d bytes=%d incoming=%d',
                                   self.name, self.count, self.maxlen, self.size, len(data))
                    return False
                db.execute('INSERT INTO pending(stream,payload) VALUES(?,?)', (self.name, data))
            self._version = self._version[0], self.inbox.stream_changed(self.name)
            self.count += 1
            self.size += len(data)
            self._pressure()
            return True

    def batch(self, limit):
        with self.inbox.lock:
            self.inbox.require_idle()
            self._refresh()
            if not self.count:
                return []
            return self.inbox.db.execute(
                'SELECT id,payload FROM pending WHERE stream=? ORDER BY id LIMIT ?',
                (self.name, limit)).fetchall()

    def confirm(self, rows):
        if not rows:
            return
        with self.inbox.lock:
            self.inbox.require_idle()
            with self.inbox.db as db:
                db.execute('BEGIN IMMEDIATE')
                self._refresh()
                removed = db.executemany('DELETE FROM pending WHERE stream=? AND id=? AND payload=?',
                                         ((self.name, row[0], row[1]) for row in rows))
                if removed.rowcount != len(rows):
                    raise RuntimeError('inbox_ack_mismatch')
            self._version = self._version[0], self.inbox.stream_changed(self.name)
            self.count -= len(rows)
            self.size -= sum(len(row[1]) for row in rows)
            self._pressure()

    def drain(self, limit=64):
        # Tras la entrega se reintenta solo el borrado. Una interrupción antes de
        # completar la entrega conserva la entrada para el siguiente intento.
        if self._delivered is not None and not self._acknowledge():
            return
        for row in self.batch(limit):
            yield json.loads(row[1])
            self._delivered = row
            if not self._acknowledge():
                return

    def _acknowledge(self):
        try:
            self.confirm([self._delivered])
        except sqlite3.OperationalError as error:
            if getattr(error, 'sqlite_errorcode', 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            if self._blocked_at is None:
                self._blocked_at = time.monotonic()
                self.log.warning('event=sqlite.busy phase=inbox_confirm queue=%s retry=true', self.name)
            return False
        self._delivered = None
        if self._blocked_at is not None:
            self.log.info('event=sqlite.resumed phase=inbox_confirm queue=%s duration_ms=%d',
                          self.name, (time.monotonic() - self._blocked_at) * 1000)
            self._blocked_at = None
        return True
