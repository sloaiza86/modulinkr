"""Comprueba la lectura progresiva del histórico y el cierre de la instantánea."""
import csv
from datetime import datetime, timezone
import io
import unittest
from unittest.mock import MagicMock, patch

from api import data_routes


class CsvExportTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.conn.__enter__.return_value = self.conn
        self.open = self.enterContext(patch.object(data_routes, '_conn', return_value=self.conn))
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.ts = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.enterContext(patch.object(data_routes, 'CSV_MAX_ROWS', 2))

    def export(self):
        return data_routes.export_csv('-2', '2026-01-01', '2026-01-02').iterator

    def test_equal_times_across_fetches_keep_every_original_observation(self):
        self.cur.__iter__.return_value = [(self.ts, value) for value in (1, 4, 4, 0, 3)]
        rows = list(csv.DictReader(io.StringIO(''.join(self.export()))))
        self.assertEqual([row['value'] for row in rows], ['1.0', '4.0', '4.0', '0.0', '3.0'])
        self.assertTrue(all(row['ts'] == self.ts.isoformat() for row in rows))
        self.open.assert_called_once_with()
        self.conn.set_session.assert_called_once_with(readonly=True, isolation_level='REPEATABLE READ')
        self.conn.cursor.assert_called_with(name='csv_activity')
        self.assertEqual(self.cur.itersize, 2)
        self.cur.fetchall.assert_not_called()
        self.conn.__exit__.assert_called_once()

    def test_close_before_first_body_releases_snapshot(self):
        self.export().close()
        self.conn.__exit__.assert_called_once()

    def test_database_failure_after_first_block_cannot_finish_the_file(self):
        def failing_rows():
            for value in range(1500):
                yield self.ts, value % 10
            raise RuntimeError('read_failed')

        self.cur.__iter__.return_value = failing_rows()
        stream = self.export()
        self.assertTrue(next(stream).startswith('ts,node,'))
        with self.assertRaisesRegex(RuntimeError, 'read_failed'):
            list(stream)
        self.conn.__exit__.assert_called_once()
