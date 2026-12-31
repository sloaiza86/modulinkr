import importlib.util
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'pi-service'))
from gateway_diagnostics import DiagnosticStore
spec = importlib.util.spec_from_file_location('tested_diagnostics_api',Path(__file__).resolve().parents[1]/'diagnosticsapi.py')
api=importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


class DiagnosticApiTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'diagnostic.sqlite'
        change=patch.object(api,'DB_PATH',self.path)
        change.start(); self.addCleanup(change.stop)
        app=FastAPI(); app.include_router(api.router)
        self.client=TestClient(app)

    def test_missing_collector_is_explicit(self):
        response = self.client.get('/api/logs/diagnostico')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'error': 'diagnostics_unavailable'})

    def test_unreadable_store_returns_a_distinct_code(self):
        self.path.write_bytes(b'not a database')
        response = self.client.get('/api/logs/diagnostico')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'error': 'diagnostics_read_failed'})
        self.assertEqual(self.path.read_bytes(), b'not a database')

    def test_search_reads_retained_records_without_modifying_database(self):
        store=DiagnosticStore(self.path)
        store.ingest({'__CURSOR':'one','__REALTIME_TIMESTAMP':str(int(time.time()*1000000)),'_BOOT_ID':'boot','_SYSTEMD_UNIT':'modulinkr-web.service','PRIORITY':'3','MESSAGE':'Consulta fallida'})
        before=self.path.read_bytes()
        result=self.client.get('/api/logs/diagnostico',params={'search':'FALLIDA'})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()['lines'][0]['priority'],3)
        self.assertEqual(self.client.get('/api/logs/diagnostico',params={'search':'absent'}).json()['lines'],[])
        self.assertEqual(self.path.read_bytes(),before)

    def test_search_cannot_inject_sql(self):
        DiagnosticStore(self.path)
        self.assertEqual(self.client.get('/api/logs/diagnostico',params={'search':"' OR 1=1 --"}).json()['lines'],[])
