"""Pool local con ámbito y límites propios para cada transacción."""
from __future__ import annotations

import threading
from psycopg2 import sql
from psycopg2.pool import ThreadedConnectionPool

from .errors import ApiError
from .identities import valid_uid


class Database:
    def __init__(self, settings, pool=None):
        self.settings = settings
        self.pool = pool
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(settings.pool_size)

    def connection(self, deployment_id):
        if not valid_uid(deployment_id):
            raise ApiError(403, 'deployment_invalid')
        if not self.slots.acquire(timeout=self.settings.pool_timeout):
            raise ApiError(503, 'database_pool_busy')
        conn = None
        try:
            with self.lock:
                if self.pool is None:
                    self.pool = ThreadedConnectionPool(1, self.settings.pool_size,
                        host=self.settings.db_host, port=self.settings.db_port,
                        dbname=self.settings.db_name, user=self.settings.db_user,
                        password=self.settings.db_password, connect_timeout=5)
            conn = self.pool.getconn()
            conn.rollback()
            conn.set_session(readonly=True, isolation_level='READ COMMITTED')
            return ConnectionLease(self, conn, 'ml_' + deployment_id)
        except Exception:
            try:
                if conn is not None:
                    self.pool.putconn(conn, close=True)
            finally:
                self.slots.release()
            raise ApiError(503, 'database_unavailable') from None

    def close(self):
        with self.lock:
            if self.pool is not None:
                self.pool.closeall()


class ConnectionLease:
    def __init__(self, owner, connection, schema):
        self.owner, self.connection, self.schema = owner, connection, schema
        self.started = False
        self.released = False

    def set_session(self, **values):
        self.connection.set_session(**values)

    def _start(self):
        if self.released:
            raise RuntimeError('connection_already_released')
        if self.started:
            return
        with self.connection.cursor() as cur:
            cur.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(sql.Identifier(self.schema)))
            cur.execute("SET LOCAL statement_timeout='10s'")
            cur.execute("SET LOCAL lock_timeout='2s'")
        self.started = True

    def cursor(self, *args, **kwargs):
        self._start()
        return self.connection.cursor(*args, **kwargs)

    def get_dsn_parameters(self):
        return {**self.connection.get_dsn_parameters(), 'options': self.schema}

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            self.close()
        return False

    def close(self):
        if self.released:
            return
        self.released = True
        discard = False
        try:
            self.connection.rollback()
            self.connection.reset()
        except Exception:
            discard = True
        try:
            self.owner.pool.putconn(self.connection, close=discard)
        finally:
            self.owner.slots.release()
