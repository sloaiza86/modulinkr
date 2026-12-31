"""Liberación de conexiones y conservación del límite tras errores y cancelaciones."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import secrets
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.configuration import Settings
from api.database import Database
from api.errors import ApiError


class Connection:
    def __init__(self):
        self.sessions, self.commands = [], []
        self.reset_fails = self.rollback_fails = False
        self.rollbacks = self.commits = self.resets = 0
    def set_session(self, **values): self.sessions.append(values)
    def rollback(self):
        self.rollbacks += 1
        if self.rollback_fails: raise OSError('connection_lost')
    def commit(self): self.commits += 1
    def reset(self):
        self.resets += 1
        if self.reset_fails: raise OSError('connection_lost')
    @contextmanager
    def cursor(self):
        connection = self
        class Cursor:
            def execute(self, query): connection.commands.append(query)
        yield Cursor()


class Pool:
    def __init__(self): self.conn, self.returns = Connection(), []
    def getconn(self): return self.conn
    def putconn(self, conn, **options): self.returns.append(options)
    def closeall(self): pass


class PoolTests(unittest.TestCase):
    def setUp(self):
        self.pool = Pool()
        settings = Settings('/not-used', secrets.token_urlsafe(48), pool_size=1, pool_timeout=0.01)
        self.database = Database(settings, self.pool)

    def test_exhaustion_recovers_after_releasing_a_stream(self):
        lease = self.database.connection('112233445566')
        with self.assertRaises(ApiError) as error: self.database.connection('aabbccddeeff')
        self.assertEqual(error.exception.detail, 'database_pool_busy')
        lease.close()
        lease.close()
        self.database.connection('aabbccddeeff').close()
        self.assertEqual(len(self.pool.returns), 2)

    def test_scope_and_time_limits_are_set_before_queries_and_reset_after_return(self):
        for uid in ('112233445566', 'aabbccddeeff'):
            with self.database.connection(uid) as lease:
                with lease.cursor(): pass
                with lease.cursor(): pass
            self.assertEqual(lease.schema, 'ml_' + uid)
        self.assertEqual(len(self.pool.conn.commands), 6)
        self.assertEqual(self.pool.conn.resets, 2)
        self.assertEqual(self.pool.conn.commits, 2)
        self.assertTrue(all(options['readonly'] for options in self.pool.conn.sessions))

    def test_transaction_error_and_reset_error_do_not_reuse_broken_connection(self):
        with self.assertRaises(ValueError):
            with self.database.connection('112233445566'):
                self.pool.conn.reset_fails = True
                raise ValueError('request_cancelled')
        self.assertEqual(self.pool.returns[-1], {'close': True})
        self.pool.conn.reset_fails = False
        self.database.connection('112233445566').close()

    def test_failure_before_lease_returns_capacity(self):
        self.pool.conn.rollback_fails = True
        with self.assertRaises(ApiError): self.database.connection('112233445566')
        self.assertEqual(self.pool.returns[-1], {'close': True})
        self.pool.conn.rollback_fails = False
        self.database.connection('112233445566').close()


if __name__ == '__main__': unittest.main()
