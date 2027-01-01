"""Contrato del visor a través del cliente HTTPS y de la API con datos reales temporales."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import gzip
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cloud_runtime
import dataapi
from cloud_client import CloudError


class HistoryEncodingTests(unittest.TestCase):
    def test_preview_requests_compact_series_upstream(self):
        app = FastAPI()
        app.include_router(dataapi.router)
        params = {'channels': '1,2', 'desde': '2026-11-24T00:00:00Z', 'hasta': '2026-11-25T00:00:00Z',
                  'max_puntos': 250, 'include_sources': 'false', 'unificar': 'true'}
        upstream = {'start': params['desde'], 'end': params['hasta'], 'series': [{'channel_id': 1, 'points': []}]}
        with TestClient(app) as client, patch.object(dataapi.cloud_runtime, 'request', return_value=upstream) as cloud:
            response = client.get('/api/datos/series', params=params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['series'], upstream['series'])
        self.assertEqual(cloud.call_args.kwargs['params'],
                         dict(channels='1,2', start=params['desde'], end=params['hasta'], max_points=250,
                              include_sources=False, source='all', unify=True))

    def test_series_compression_preserves_points_sources_and_interval(self):
        app = FastAPI()
        app.include_router(dataapi.router)
        params = {'channels': '1', 'desde': '2026-11-24T00:00:00Z', 'hasta': '2026-11-25T00:00:00Z'}
        points = [[1795478400 + minute * 60, 21.125, 1, 0] for minute in range(300)]
        upstream = {'start': params['desde'], 'end': params['hasta'], 'series': [
            {'channel_id': 1, 'points': points, 'source_points': {'lora': points, 'nbiot': []}}
        ]}
        with TestClient(app) as client, patch.object(dataapi.cloud_runtime, 'request', return_value=upstream):
            uncompressed = client.get('/api/datos/series', params=params, headers={'Accept-Encoding': 'br, gzip;q=0'})
            self.assertEqual(uncompressed.status_code, 200)
            self.assertNotIn('content-encoding', uncompressed.headers)
            self.assertEqual(uncompressed.headers['vary'], 'Accept-Encoding')
            with client.stream('GET', '/api/datos/series', params=params, headers={'Accept-Encoding': 'gzip'}) as reply:
                wire_body = b''.join(reply.iter_raw())
                self.assertEqual(reply.status_code, 200)
                self.assertEqual(reply.headers['content-type'], 'application/json')
                self.assertEqual(reply.headers['content-encoding'], 'gzip')
                self.assertEqual(reply.headers['vary'], 'Accept-Encoding')
            self.assertLess(len(wire_body), len(uncompressed.content))
            self.assertEqual(gzip.decompress(wire_body), uncompressed.content)
            self.assertEqual(uncompressed.json(), {'desde': upstream['start'], 'hasta': upstream['end'], 'series': upstream['series']})


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),'PostgreSQL temporal no configurado')
class CloudIntegrationTests(unittest.TestCase):
    def setUp(self):
        from cloud_api_fixture import CloudApiFixture
        self.fixture = CloudApiFixture()
        self.addCleanup(self.fixture.close)
        self.params = dict(channels='1',desde='1970-01-01T00:10:00Z',hasta='1970-01-01T01:10:00Z')

    def test_each_chart_request_uses_one_api_call_and_preserves_all_sources_and_dates(self):
        fixture=self.fixture
        nodes=fixture.json('/api/datos/nodos',incluir_anteriores=True,unificar=True)
        self.assertEqual(nodes[0]['node_id'],1)
        for source in ('all','lora','nbiot'):
            expected=fixture.api.get('/api/v1/measurements/series',headers=fixture.auth,
                params=dict(channels='1',start=self.params['desde'],end=self.params['hasta'],source=source)).json()
            before=len(fixture.calls)
            actual=fixture.json('/api/datos/series',**self.params,via=source)
            self.assertEqual(actual,dict(desde=expected['start'],hasta=expected['end'],series=expected['series']))
            self.assertEqual(len(fixture.calls)-before,1)

    def test_csv_bytes_and_disposition_match_the_api_without_transforming_samples(self):
        fixture=self.fixture
        for source in ('all','lora','nbiot'):
            expected=fixture.api.get('/api/v1/measurements/export',headers=fixture.auth,
                params=dict(channels='1',start=self.params['desde'],end=self.params['hasta'],source=source))
            actual=fixture.gateway.get('/api/datos/csv',params={**self.params,'via':source})
            self.assertEqual(actual.status_code,200,actual.text)
            self.assertEqual(actual.content,expected.content)
            self.assertEqual(actual.headers['content-disposition'],expected.headers['content-disposition'])
            self.assertEqual(fixture.database.active,0)

    def test_last_good_value_and_negative_result_are_cached_and_a_new_endpoint_invalidates_them(self):
        fixture=self.fixture
        self.assertEqual(dataapi.last_good_cloud(1),{'temp':[1020.0,22.0]})
        count=len(fixture.calls)
        self.assertEqual(dataapi.last_good_cloud(1),{'temp':[1020.0,22.0]})
        self.assertEqual(len(fixture.calls),count)
        cloud_runtime.set_url('https://other.example.test/api/v1')
        dataapi.last_good_cloud(1)
        self.assertEqual(len(fixture.calls),count+1)
        dataapi.clear_cache()
        with patch.object(cloud_runtime,'request',side_effect=CloudError('api_unavailable')) as request:
            self.assertEqual(dataapi.last_good_cloud(1),{})
            self.assertEqual(dataapi.last_good_cloud(1),{})
            self.assertEqual(request.call_count,1)
            self.assertEqual(request.call_args.kwargs['timeout'],5)

    def test_cloud_certificate_rejection_is_not_a_browser_session_expiration(self):
        self.fixture.registry.revoke(self.fixture.fingerprint)
        response=self.fixture.gateway.get('/api/datos/nodos')
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.json()['detail']['code'],'client_certificate_not_authorized')

    def test_valid_identity_cannot_read_another_registered_deployment(self):
        fixture=self.fixture
        fixture.process.query("SELECT public.ensure_modulinkr_deployment('aabbccddeeff')")
        with fixture.registry.connection() as conn:
            conn.execute('UPDATE certificates SET deployment_id=? WHERE fingerprint=?',('aabbccddeeff',fixture.fingerprint))
        response=fixture.gateway.get('/api/datos/nodos')
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.json()['detail']['code'],'api_deployment_mismatch')

    def test_configuration_and_probe_never_return_keys_or_change_the_saved_endpoint(self):
        fixture=self.fixture
        before=cloud_runtime.settings()
        state=fixture.json('/api/cloud/connection')
        self.assertEqual(state['config'],{'url':before.url})
        self.assertEqual(state['identity']['device_uid'],fixture.uid)
        self.assertNotIn('PRIVATE KEY',json.dumps(state))
        self.assertNotIn('password',json.dumps(state))
        response=fixture.gateway.post('/api/cloud/connection/test',json={'url':before.trusted_origin})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(cloud_runtime.settings(),before)
        calls = len(fixture.calls)
        rejected = fixture.gateway.post('/api/cloud/connection/test',json={'url':'https://probe.example.test/api/v1'})
        self.assertEqual(rejected.status_code,400,rejected.text)
        self.assertEqual(rejected.json(),{'error':{'code':'api_url_untrusted'}})
        self.assertEqual(len(fixture.calls),calls)
        for body in ({'url':'http://wrong.test'},{'url':before.url,'password':'rejected'}):
            self.assertEqual(fixture.gateway.post('/api/cloud/connection/test',json=body).status_code,400)

    def test_quarantine_review_keeps_exact_ids_and_new_arrivals_and_requires_an_operator(self):
        fixture=self.fixture;fixture.quarantine()
        self.assertEqual(fixture.json('/api/datos/cuarentena')['total'],2)
        response=fixture.gateway.post('/api/datos/cuarentena/borrado/preparar',json={'scope':'all'},headers={'x-modulinkr-quarantine':'1'})
        self.assertEqual(response.status_code,200,response.text)
        token=response.json()['token']
        fixture.process.query("INSERT INTO ml_010203040506.quarantine(origin,ts,seq,source,v,reason) VALUES(4,to_timestamp(1000),3,'lora','[9]','unknown_node')")
        confirmed=fixture.gateway.post('/api/datos/cuarentena/borrado/confirmar',json={'token':token},headers={'x-modulinkr-quarantine':'1'})
        self.assertEqual(confirmed.json(),{'deleted':2,'reviewed':2,'skipped':0})
        self.assertEqual(fixture.json('/api/datos/cuarentena/resumen')['total'],1)
        self.assertEqual(fixture.process.query('SELECT count(*) FROM ml_010203040506.samples')['rows'][0][0],2)
        self.assertEqual(fixture.gateway.post('/api/datos/cuarentena/borrado/confirmar',json={'token':token},headers={'x-modulinkr-quarantine':'1'}).status_code,409)

    def test_confirmation_after_a_connection_change_is_rejected_before_sending_the_token(self):
        fixture=self.fixture;fixture.quarantine()
        response=fixture.gateway.post('/api/datos/cuarentena/borrado/preparar',json={'scope':'all'},headers={'x-modulinkr-quarantine':'1'})
        self.assertEqual(response.status_code,200,response.text)
        before=len(fixture.calls)
        cloud_runtime.set_url('https://other.example.test/api/v1')
        result=fixture.gateway.post('/api/datos/cuarentena/borrado/confirmar',json={'token':response.json()['token']},headers={'x-modulinkr-quarantine':'1'})
        self.assertEqual(result.status_code,409,result.text)
        self.assertEqual(len(fixture.calls),before)

    def test_missing_session_header_and_an_invalid_mac_do_not_reach_the_api(self):
        fixture=self.fixture
        before=len(fixture.calls)
        self.assertEqual(fixture.gateway.post('/api/datos/cuarentena/borrado/preparar',json={'scope':'all'}).status_code,403)
        for token in ('not-a-token','a.b.é'):
            self.assertEqual(fixture.gateway.post('/api/datos/cuarentena/borrado/confirmar',json={'token':token},headers={'x-modulinkr-quarantine':'1'}).status_code,409)
        self.assertEqual(len(fixture.calls),before)


class CsvCancellationTests(unittest.TestCase):
    def test_compressed_upstream_csv_is_decoded_without_changing_its_rows(self):
        content=b'ts,value\n1,2\n'
        upstream=httpx.Response(200,stream=httpx.ByteStream(gzip.compress(content)),headers={'content-encoding':'gzip'})
        async def collect():return b''.join([chunk async for chunk in dataapi.CloudCsvResponse({})._chunks(upstream)])
        self.assertEqual(asyncio.run(collect()),content)
        self.assertTrue(upstream.is_closed)

    def test_gateway_disconnect_closes_both_the_upstream_stream_and_its_client_lease(self):
        closed=[]
        class Client:
            @contextmanager
            def export(self,params):
                try: yield httpx.Response(200,content=b'ts,value\n1,2\n',headers={'content-type':'text/csv'})
                finally: closed.append('export')
        @contextmanager
        def lease():
            try: yield Client()
            finally: closed.append('client')
        async def receive(): return {'type':'http.disconnect'}
        async def send(message):
            if message['type']=='http.response.body': raise OSError('client_disconnected')
        with patch.object(cloud_runtime,'lease',side_effect=lease):
            with self.assertRaises(ClientDisconnect):
                asyncio.run(dataapi.CloudCsvResponse({})({'type':'http','asgi':{'spec_version':'2.4'}},receive,send))
        self.assertEqual(closed,['export','client'])


if __name__=='__main__':unittest.main()
