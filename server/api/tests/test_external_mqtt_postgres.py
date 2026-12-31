"""Lectura de datos confirmados con PostgreSQL efímero y los roles reales del Servidor."""
from collections import Counter
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest

import psycopg2
from psycopg2.pool import ThreadedConnectionPool

from api.configuration import Settings
from api.database import Database
from api.external_mqtt import catalog, measurement, samples
from consumer import identity_ingest

SERVER = Path(__file__).resolve().parents[2]
DEPLOYMENT = '010203040506'
UID = '212223242526'
TAG = 'aabbccddeeff1234'


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_POSTGRES_BIN'), 'PostgreSQL test binaries required')
class PostgresFixture(unittest.TestCase):
    def setUp(self):
        binaries = Path(os.environ['MODULINKR_TEST_POSTGRES_BIN'])
        socket = Path(self.enterContext(TemporaryDirectory(dir='/tmp')))
        data = socket / 'data'
        subprocess.run([binaries / 'initdb', '-U', 'postgres', '-D', data, '--no-locale', '-E', 'UTF8',
                        '--auth-local=trust', '--auth-host=reject'], capture_output=True, check=True)
        args = [binaries / 'pg_ctl', '-D', data, '-w']
        subprocess.run([*args, '-l', socket / 'server.log', '-o', f"-k {socket} -h ''", 'start'],
                       capture_output=True, check=True)
        self.addCleanup(subprocess.run, [*args, '-m', 'fast', 'stop'], capture_output=True, check=True)
        db = dict(host=str(socket), dbname='postgres', connect_timeout=3)
        root = psycopg2.connect(**db, user='postgres')
        self.db, self.root = db, root
        self.addCleanup(root.close)
        root.autocommit = True
        with root.cursor() as cur:
            cur.execute('CREATE ROLE modulinkr LOGIN')
            cur.execute('CREATE ROLE modulinkr_ro LOGIN')
            for path in sorted((SERVER / 'db/migrations').glob('*.sql')):
                cur.execute(path.read_text())
            cur.execute((SERVER / 'api/database_role.sql').read_text())
        self.ingest = psycopg2.connect(**db, user='modulinkr')
        self.addCleanup(self.ingest.close)
        self.writer = SimpleNamespace(conn=lambda: self.ingest)
        self.reader = Database(Settings(str(socket / 'registry'), 'synthetic-' * 4),
                               pool=ThreadedConnectionPool(1, 2, **db, user='modulinkr-api'))
        # La aplicación cierra el pool si se ejecuta su ciclo de vida completo.
        self.addCleanup(self.close_reader)

    def close_reader(self):
        if not self.reader.pool.closed:
            self.reader.close()


class ExternalPostgresTests(PostgresFixture):
    def test_committed_only_engineering_units_quality_and_multipath(self):
        stats = Counter()
        reading = dict(id='temp', name='Temperatura', unit='°C', device=0, scale=0.1)
        entry = dict(deployment_id=DEPLOYMENT, node_id=7, device_uid=UID, catalog_tag=TAG, boot_id=1,
                     name='Sensor', reads=[reading], writes=[], schema_version='4.0')
        identity_ingest.register(self.writer, 7, entry, stats)
        self.assertEqual(stats['reg_ok'], 1)
        point, = catalog(self.reader, DEPLOYMENT).values()
        now = int(time.time())
        sample = dict(origin=7, device_uid=UID, catalog_tag=TAG, boot_id=1, seq=1, ts=now - 3, v=[21.5])
        identity_ingest.scoped(self.writer, DEPLOYMENT, include_locations=True)
        with self.ingest.cursor() as cur:
            self.assertTrue(identity_ingest.store(cur, sample, 'lora', stats))
        self.assertEqual(samples(self.reader, DEPLOYMENT, 0), [])
        self.ingest.rollback()
        self.assertEqual(samples(self.reader, DEPLOYMENT, 0), [])
        for publisher in (255, 7):
            identity_ingest.telemetry(self.writer, publisher, dict(deployment_id=DEPLOYMENT, samples=[
                sample, dict(sample, seq=2, ts=now - 2, v=[None], st=[7]),
                dict(sample, seq=3, ts=now - 200)]), stats)
        rows = samples(self.reader, DEPLOYMENT, 0)
        self.assertEqual(len(rows), 2)
        self.assertEqual(stats['dup'], 3)
        self.assertEqual(measurement(point, rows[0], now)['value'], 21.5)
        self.assertEqual(measurement(point, rows[1], now)['quality'], 'error')
        self.assertEqual(samples(self.reader, DEPLOYMENT, rows[-1][0]), [])
        self.assertEqual(catalog(self.reader, '110203040506'), {})
        with self.ingest.cursor() as cur:
            cur.execute("INSERT INTO identity_incidents VALUES ('node_conflict',7,'test')")
        self.ingest.commit()
        self.assertEqual(catalog(self.reader, DEPLOYMENT), {})
