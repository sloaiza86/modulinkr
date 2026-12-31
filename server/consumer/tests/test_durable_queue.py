"""Recuperación tras una salida abrupta y límites de las colas locales."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from durable_queue import Inbox


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'base.sqlite'

    def test_locked_acknowledgement_is_retried_without_repeating_delivery(self):
        inbox = self.enterContext(closing(Inbox(self.path)))
        queue = inbox.queue('radio', 2)
        other = self.enterContext(closing(Inbox(self.path))).queue('radio', 2)
        inbox.db.execute('PRAGMA busy_timeout=1')
        self.assertTrue(queue.append('first'))
        self.assertTrue(other.append('second'))
        with self.assertLogs('modulinkr.inbox', 'ERROR'):
            self.assertFalse(queue.append('overflow'))
        writer = self.enterContext(closing(sqlite3.connect(str(self.path) + '.pending.sqlite')))
        delivered = []
        with self.assertLogs('modulinkr.inbox', 'WARNING'):
            for value in queue.drain():
                delivered.append(value)
                writer.execute('BEGIN IMMEDIATE')
        self.assertEqual(delivered, ['first'])
        self.assertEqual(len(other.batch(2)), 2)
        self.assertEqual(list(queue.drain()), [])
        writer.rollback()
        delivered.extend(queue.drain())
        self.assertEqual(delivered, ['first', 'second'])
        self.assertEqual(other.batch(2), [])

    def test_late_acknowledgement_cannot_remove_a_different_payload(self):
        queue = self.enterContext(closing(Inbox(self.path))).queue('radio', 2)
        queue.append('old')
        previous = queue.batch(1)
        queue.confirm(previous)
        queue.append('new')
        with self.assertRaisesRegex(RuntimeError, 'inbox_ack_mismatch'):
            queue.confirm(previous)
        self.assertEqual(list(queue.drain()), ['new'])

    def test_interrupted_consumer_recovers_only_unconfirmed_rows_in_order(self):
        child = """
import os, sys
from durable_queue import Inbox
box = Inbox(sys.argv[1])
queue = box.queue('radio', 4)
for value in range(3):
    assert queue.append(value)
entries = queue.drain()
assert next(entries) == 0
assert next(entries) == 1
os._exit(37)
"""
        result = subprocess.run([sys.executable, '-B', '-c', child, str(self.path)], cwd=SOURCE, timeout=10)
        self.assertEqual(result.returncode, 37)
        with closing(Inbox(self.path)) as inbox:
            self.assertEqual(inbox.db.execute('PRAGMA synchronous').fetchone()[0], 2)
            self.assertEqual(inbox.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            queue = inbox.queue('radio', 4)
            self.assertEqual(list(queue.drain()), [1, 2])
            self.assertFalse(queue)
        with closing(Inbox(self.path)) as inbox:
            self.assertFalse(inbox.queue('radio', 4))

    def test_warns_before_count_limit_and_rejects_without_evicting(self):
        with closing(Inbox(self.path)) as inbox:
            queue = inbox.queue('radio', 5)
            with self.assertLogs('modulinkr.inbox', 'INFO') as logs:
                for value in range(5):
                    self.assertTrue(queue.append(value))
                self.assertFalse(queue.append(5))
                self.assertEqual(list(queue.drain()), list(range(5)))
            self.assertEqual([row.getMessage().split()[0] for row in logs.records],
                             ['event=inbox.high', 'event=inbox.full', 'event=inbox.recovered'])

    def test_bytes_limit_survives_restart_and_leaves_other_queues_available(self):
        with closing(Inbox(self.path)) as inbox:
            queue = inbox.queue('a', 8, byte_limit=10)
            self.assertTrue(queue.append('12345'))
        with closing(Inbox(self.path)) as inbox:
            queue = inbox.queue('a', 8, byte_limit=10)
            with self.assertLogs('modulinkr.inbox', 'WARNING'):
                self.assertTrue(queue.append(1))
                self.assertFalse(queue.append('too large'))
            other = inbox.queue('b', 8)
            self.assertTrue(other.append(42))
            self.assertEqual(list(queue.drain()), ['12345', 1])
            self.assertEqual(list(other.drain()), [42])
