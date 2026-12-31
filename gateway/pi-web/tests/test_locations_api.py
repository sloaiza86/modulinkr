"""Consulta de posiciones locales y adaptación HTTPS del histórico remoto."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'gateway/pi-web'), str(ROOT / 'gateway/pi-service')]
import dataapi
import identity
import locationapi
from buffer import GatewayBuffer


class LocalLocationApiTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path=str(Path(self.directory.name)/'state.sqlite')
        self.buffer=GatewayBuffer(self.path)
        self.addCleanup(self.buffer.close)
        identity.observe(self.buffer.conn,1,'010101010101',1)
        self.buffer.catalog_upsert(1,dict(device_uid='010101010101',catalog_tag='0011223344556677',node_name='Equipo',
            location=dict(source='fixed',initial=dict(latitude=40,longitude=-3)),reads=[]))
        self.buffer.conn.commit()
        context=patch.object(locationapi.netstatus,'DB_PATH',self.path)
        context.start();self.addCleanup(context.stop)
        app=FastAPI();app.include_router(locationapi.router);app.include_router(dataapi.router)
        self.client=TestClient(app);self.addCleanup(self.client.close)

    def test_local_location_is_available_without_cloud_access(self):
        with patch.object(dataapi.cloud_runtime,'request',side_effect=AssertionError('unexpected cloud access')):
            result=self.client.get('/api/locations')
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['nodes'][0]['latitude'],40)

    def test_remote_adapter_makes_one_request_with_no_sql_fallback(self):
        payload=dict(checked_at=1000,nodes=[])
        with patch.object(dataapi.cloud_runtime,'request',return_value=payload) as request:
            result=self.client.get('/api/datos/locations')
        self.assertEqual(result.json(),payload)
        request.assert_called_once_with('GET','locations')

    def test_missing_database_is_reported_without_creating_a_file(self):
        missing=str(Path(self.directory.name)/'missing.sqlite')
        with patch.object(locationapi.netstatus,'DB_PATH',missing):
            result=self.client.get('/api/locations')
        self.assertEqual(result.status_code,503)
        self.assertFalse(Path(missing).exists())

    def test_gateway_router_requires_the_existing_browser_session(self):
        import web_service
        from identity_fixture import authenticate, manager
        current = manager()
        self.addCleanup(current.close)
        with patch.object(web_service, 'IDENTITY', current):
            with TestClient(web_service.app, base_url='https://gateway.example') as client:
                self.assertEqual(client.get('/api/locations').status_code,401)
                client.cookies.set(web_service.COOKIE, authenticate(current))
                self.assertEqual(client.get('/api/locations').status_code,200)


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),'PostgreSQL temporal no configurado')
class CloudLocationRoundtripTests(unittest.TestCase):
    def test_gateway_reads_the_authenticated_deployment_location(self):
        from cloud_api_fixture import CloudApiFixture
        import identity_ingest
        fixture=CloudApiFixture()
        self.addCleanup(fixture.close)
        stats=dict.fromkeys(('reg_bad','reg_ok','reg_synced','materialized','inserted','dup','quarantined','msg_bad'),0)
        catalog=dict(schema_version='4.0',deployment_id=fixture.uid,node_id=2,device_uid='223344556677',
            catalog_tag='1122334455667788',name='Equipo fijo',reads=[dict(id='temp',name='Temperatura')],
            location=dict(source='fixed',initial=dict(latitude=40,longitude=-3)))
        identity_ingest.register(fixture.process,2,catalog,stats)
        result=fixture.gateway.get('/api/datos/locations')
        self.assertEqual(result.status_code,200,result.text)
        item=next(item for item in result.json()['nodes'] if item['node_id']==2)
        self.assertEqual((item['device_uid'],item['status'],item['latitude']),('223344556677','fixed',40))
