"""Propiedad de las transacciones y recuperación de observaciones locales."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from durable_queue import Inbox
import monitor_service
import server_health


class SQLiteRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'history.sqlite'
        self.up = dict.fromkeys(server_health.CORE, 'up')

    def test_inbox_rejects_foreign_transaction_before_read_write_or_ack(self):
        inbox = self.enterContext(closing(Inbox(self.path)))
        queue = inbox.queue('events', 3)
        queue.append('saved')
        rows = queue.batch(1)
        inbox.db.execute("INSERT INTO pending(stream,payload) VALUES('events',?)", (b'1',))
        for call in (lambda: queue.append('new'), lambda: queue.confirm(rows),
                     lambda: queue.batch(2), lambda: inbox.queue('other', 3)):
            with self.subTest(call=call.__code__.co_firstlineno):
                with self.assertRaises(sqlite3.ProgrammingError):
                    call()
                self.assertTrue(inbox.db.in_transaction)
                self.assertEqual(inbox.db.execute('SELECT count(*) FROM pending').fetchone()[0], 2)
        inbox.db.commit()
        self.assertEqual(list(queue.drain()), ['saved', 1])

    def test_same_connection_cannot_exceed_capacity_with_two_handles(self):
        inbox = self.enterContext(closing(Inbox(self.path)))
        first = inbox.queue('events', 1)
        second = inbox.queue('events', 1)
        self.assertTrue(first.append('first'))
        self.assertFalse(second.append('second'))
        self.assertEqual(list(second.drain()), ['first'])
        self.assertTrue(first.append('third'))
        self.assertEqual(list(second.drain()), ['third'])

    def test_writes_on_another_stream_do_not_rescan_the_backlog(self):
        inbox = self.enterContext(closing(Inbox(self.path)))
        first = inbox.queue('first', 10)
        other = inbox.queue('other', 10)
        queries = []
        inbox.db.set_trace_callback(queries.append)
        for i in range(4):
            self.assertTrue(first.append(i))
            self.assertTrue(other.append(i))
        self.assertFalse(any('count(*)' in query.lower() for query in queries))
        self.assertEqual(list(first.drain()), list(range(4)))
        self.assertEqual(list(other.drain()), list(range(4)))

    def test_failed_ack_commit_retries_only_the_delete(self):
        inbox = self.enterContext(closing(Inbox(self.path)))
        queue = inbox.queue('events', 2)
        queue.append('one')
        received = []
        inbox.db.set_authorizer(lambda op, name, *_: sqlite3.SQLITE_DENY
                                if op == sqlite3.SQLITE_TRANSACTION and name == 'COMMIT' else sqlite3.SQLITE_OK)
        with self.assertRaises(sqlite3.DatabaseError):
            received.extend(queue.drain())
        self.assertFalse(inbox.db.in_transaction)
        inbox.db.set_authorizer(None)
        self.assertEqual(len(queue.batch(2)), 1)
        self.assertTrue(queue.append('two'))
        received.extend(queue.drain())
        self.assertEqual(received, ['one', 'two'])
        self.assertEqual(queue.batch(2), [])

    def test_unreadable_inbox_keeps_current_observation_in_history(self):
        mailbox = Path(str(self.path) + '.pending.sqlite')
        mailbox.touch(mode=0o600)
        mailbox.write_bytes(b'broken' * 100)
        with self.assertLogs(monitor_service.LOG, level='ERROR'):
            monitor_service.ObservationQueue().record(self.path, self.up, 60)
        self.assertEqual(mailbox.read_bytes(), b'broken' * 100)
        self.assertEqual(server_health.pending(self.path), [(60, 1)])

    def test_failed_history_insert_is_reported_then_recovered_with_original_time(self):
        queue = monitor_service.ObservationQueue()
        queue.record(self.path, self.up, 30)
        peer = self.enterContext(closing(sqlite3.connect(self.path)))
        peer.execute("""CREATE TRIGGER reject_sample BEFORE INSERT ON observations
                        BEGIN SELECT RAISE(ABORT,'history_unavailable'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            queue.record(self.path, dict(self.up, database='down'), 60)
        self.assertEqual(server_health.pending(self.path), [(30, 1)])
        peer.execute('DROP TRIGGER reject_sample')
        resumed = monitor_service.ObservationQueue()
        resumed.record(self.path, self.up, 90)
        resumed.record(self.path, self.up, 120)
        self.assertEqual(server_health.pending(self.path), [(30, 1), (60, 0), (90, 1), (120, 1)])
        with closing(Inbox(self.path)) as inbox:
            self.assertEqual(inbox.queue('server_health', 10).batch(10), [])
