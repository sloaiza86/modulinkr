"""Confirmaciones remotas y contención entre escritores del Gateway."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock

import operational_events as events


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / 'gateway.db'
        self.populate()

    def populate(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            events.initialize(db)
            db.executemany("""INSERT INTO operational_events
                (event_id, occurred_at, observed_at, origin, code, level, source, data_json)
                VALUES (?, 1, 1, 1, 'sample', 'info', 'test', '{}')""",
                [(str(n),) for n in range(1001)])

    def saved(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {r[0] for r in db.execute('SELECT event_id FROM operational_events WHERE stored=1')}

    def test_only_local_confirmation_retries_under_contention(self):
        releases = []

        def confirm(method, route, *, body):
            self.assertEqual(len(body['ids']), 1000)
            writer = self.enterContext(closing(sqlite3.connect(self.path, timeout=0, check_same_thread=False)))
            writer.execute('BEGIN IMMEDIATE')
            timer = threading.Timer(0.23, writer.rollback)
            timer.start()
            releases.append(timer)
            return {'ids': body['ids'] + ['0', '1000', None]}

        request = Mock(side_effect=confirm)
        with self.assertLogs('modulinkr.sqlite', level='INFO') as logs:
            self.assertEqual(events.confirm_from_cloud(request, self.path), 1000)
        releases[0].join()
        request.assert_called_once()
        self.assertTrue(any('sqlite.resumed phase=event_confirmation' in line for line in logs.output))
        self.assertEqual(self.saved(), {str(n) for n in range(1000)})

    def test_invalid_update_is_not_retried_and_preserves_prior_batches(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TRIGGER reject_update BEFORE UPDATE ON operational_events
                       WHEN OLD.event_id='65' BEGIN SELECT RAISE(ABORT,'invalid'); END""")
        request = Mock(return_value={'ids': [str(n) for n in range(100)]})
        with self.assertRaises(sqlite3.IntegrityError):
            events.confirm_from_cloud(request, self.path)
        self.assertEqual(self.saved(), {str(n) for n in range(64)})
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DROP TRIGGER reject_update')
        self.assertEqual(events.confirm_from_cloud(request, self.path), 36)
        self.assertEqual(self.saved(), {str(n) for n in range(100)})

    def test_delayed_response_does_not_confirm_a_replacement_database(self):
        def replace(method, route, *, body):
            self.path.rename(self.path.with_suffix('.old'))
            self.populate()
            return body

        with self.assertRaisesRegex(sqlite3.OperationalError, 'event_database_replaced'):
            events.confirm_from_cloud(replace, self.path)
        self.assertFalse(self.saved())
