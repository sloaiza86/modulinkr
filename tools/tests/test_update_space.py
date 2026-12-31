"""Comprobaciones de espacio con volúmenes y lecturas de ensayo."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'gateway/pi-service'))
import update_space


class SpaceTests(unittest.TestCase):
    def test_space_is_combined_only_on_the_same_volume(self):
        volumes = {'cache': (1, '/var', 100, 1), 'staging': (1, '/var', 100, 1), 'app': (2, '/opt', 60, 1)}
        with patch.object(update_space, 'volume_at', side_effect=volumes.get):
            update_space.require_space(('cache', 40), ('staging', 60), ('app', 60))
            with self.assertRaises(update_space.SpaceRequired) as caught:
                update_space.require_space(('cache', 80), ('staging', 60), ('app', 60))
            self.assertEqual(caught.exception.space, {'volume': '/var', 'missing_bytes': 40})

    def test_existing_package_and_buffer_are_not_counted_twice(self):
        package = {'size': 30, 'unpacked_size': 60, 'file_count': 3}
        with (patch.object(update_space, 'previous_bytes', return_value=45),
              patch.object(update_space, 'reading_reserve', return_value=20),
              patch.object(update_space, 'volume_at', return_value=(1, '/', 215 + 3 * 249, 1))):
            update_space.check_native(package, 'app', 'stage', 'buffer')
            with self.assertRaises(update_space.SpaceRequired) as caught:
                update_space.check_native(package, 'app', 'stage', 'buffer', download='cache')
            self.assertEqual(caught.exception.space['missing_bytes'], 30)

    def test_multiple_files_reserve_their_own_blocks(self):
        with patch.object(update_space, 'volume_at', return_value=(1, '/opt', 4096, 4096)):
            with self.assertRaises(update_space.SpaceRequired) as caught:
                update_space.require_space(('app', 2, 2))
            self.assertEqual(caught.exception.space['missing_bytes'], 4096)

    def test_reserve_uses_retention_and_does_not_change_stored_readings(self):
        with tempfile.TemporaryDirectory() as work:
            database = Path(work) / 'data.db'
            db = sqlite3.connect(database)
            self.addCleanup(db.close)
            db.executescript('CREATE TABLE buffer_counts(id INTEGER, total INTEGER, pending INTEGER);'
                             'CREATE TABLE buffer_runtime(id INTEGER, capacity INTEGER);'
                             'INSERT INTO buffer_counts VALUES(1,10,8);'
                             'INSERT INTO buffer_runtime VALUES(1,20);')
            initial = database.read_bytes()
            reserve = update_space.reading_reserve(database)
            self.assertGreater(reserve, 0)
            self.assertEqual(database.read_bytes(), initial)
            db.execute('UPDATE buffer_runtime SET capacity = 30')
            db.commit()
            self.assertGreater(update_space.reading_reserve(database), reserve)
            self.assertEqual(db.execute('SELECT pending FROM buffer_counts').fetchone()[0], 8)
            db.close()
