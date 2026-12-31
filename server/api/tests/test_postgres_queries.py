"""Equivalencia de las consultas existentes con la API sobre PostgreSQL temporal."""
from __future__ import annotations

import asyncio
import csv
import io
import json
from datetime import datetime, timezone
from decimal import Decimal
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import unittest
from urllib.parse import quote

from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

from test_security import CertificateFactory

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'server/consumer/tests'), str(ROOT / 'server/consumer'),
                str(ROOT / 'gateway/pi-web'), str(ROOT / 'gateway/pi-service')]
from test_physical_ingest import Database as PostgresProcess
import identity_ingest

from api.app import create_app
from api.configuration import Settings
from api.identities import IdentityRegistry
from api.context import principal_context, database_context
from api.data_routes import export_csv


# Referencia del SQL anterior capturada antes de retirar el acceso remoto del Gateway.
HISTORY_REFERENCE = {'catalog': [{'node_id': 1,
              'name': 'Sensor',
              'channels': [{'channel_id': 1,
                            'read_id': 'temp',
                            'name': 'Temperatura',
                            'unit': 'C',
                            'active_from': '1970-01-01T00:15:00+00:00',
                            'active_to': None,
                            'previous': False}],
              'previous': False},
             {'node_id': 255,
              'name': 'Gateway',
              'channels': [{'channel_id': -1,
                            'channel_ids': [-1],
                            'node_id': 255,
                            'read_id': 'duty_pct',
                            'name': 'Duty cycle del gateway, última hora',
                            'unit': '%',
                            'active_from': None,
                            'active_to': None,
                            'previous': False,
                            'interpolation': 'step'},
                           {'channel_id': -2,
                            'channel_ids': [-2],
                            'node_id': 255,
                            'read_id': 'online_lora',
                            'name': 'Nodos en línea por LoRa',
                            'unit': 'nodos',
                            'active_from': None,
                            'active_to': None,
                            'previous': False,
                            'interpolation': 'step'},
                           {'channel_id': -3,
                            'channel_ids': [-3],
                            'node_id': 255,
                            'read_id': 'online_nbiot',
                            'name': 'Nodos en línea por NB-IoT',
                            'unit': 'nodos',
                            'active_from': None,
                            'active_to': None,
                            'previous': False,
                            'interpolation': 'step'},
                           {'channel_id': -4,
                            'channel_ids': [-4],
                            'node_id': 255,
                            'read_id': 'online_total',
                            'name': 'Nodos en línea, total',
                            'unit': 'nodos',
                            'active_from': None,
                            'active_to': None,
                            'previous': False,
                            'interpolation': 'step'}],
              'previous': False}],
 'series': {'all': {'desde': '1970-01-01T00:10:00+00:00',
                    'hasta': '1970-01-01T01:10:00+00:00',
                    'series': [{'channel_id': 1,
                                'node_id': 1,
                                'read_id': 'temp',
                                'unit': 'C',
                                'channel_ids': [1],
                                'bucket_s': 4,
                                'points': [[1008, 21, 1, 0], [1012, None, 0, 0], [1020, 22, 0, 1]],
                                'source_points': {'lora': [[1008, 21, 1, 0],
                                                           [1012, None, 0, 0],
                                                           [1020, None, 0, 0]],
                                                  'nbiot': [[1008, None, 0, 0],
                                                            [1012, None, 0, 0],
                                                            [1020, 22, 0, 1]]}}]},
            'lora': {'desde': '1970-01-01T00:10:00+00:00',
                     'hasta': '1970-01-01T01:10:00+00:00',
                     'series': [{'channel_id': 1,
                                 'node_id': 1,
                                 'read_id': 'temp',
                                 'unit': 'C',
                                 'channel_ids': [1],
                                 'bucket_s': 4,
                                 'points': [[1008, 21, 1, 0]],
                                 'source_points': {'lora': [[1008, 21, 1, 0]],
                                                   'nbiot': [[1008, None, 0, 0]]}}]},
            'nbiot': {'desde': '1970-01-01T00:10:00+00:00',
                      'hasta': '1970-01-01T01:10:00+00:00',
                      'series': [{'channel_id': 1,
                                  'node_id': 1,
                                  'read_id': 'temp',
                                  'unit': 'C',
                                  'channel_ids': [1],
                                  'bucket_s': 4,
                                  'points': [[1020, 22, 0, 1]],
                                  'source_points': {'lora': [[1020, None, 0, 0]],
                                                    'nbiot': [[1020, 22, 0, 1]]}}]}},
 'csv': {'all': 'ts,node,device,measure,unit,value,via,node_id,read_id,active_from,active_to\r\n'
                '1970-01-01T00:16:50+00:00,Sensor,,Temperatura,C,21.0,lora,1,temp,1970-01-01T00:15:00+00:00,\r\n'
                '1970-01-01T00:17:00+00:00,Sensor,,Temperatura,C,22.0,nbiot,1,temp,1970-01-01T00:15:00+00:00,\r\n',
         'lora': 'ts,node,device,measure,unit,value,via,node_id,read_id,active_from,active_to\r\n'
                 '1970-01-01T00:16:50+00:00,Sensor,,Temperatura,C,21.0,lora,1,temp,1970-01-01T00:15:00+00:00,\r\n',
         'nbiot': 'ts,node,device,measure,unit,value,via,node_id,read_id,active_from,active_to\r\n'
                  '1970-01-01T00:17:00+00:00,Sensor,,Temperatura,C,22.0,nbiot,1,temp,1970-01-01T00:15:00+00:00,\r\n'}}


class PostgresCursor:
    def __init__(self, process): self.process, self.rows = process, []
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, statement, params=()):
        index = 0
        def placeholder(match):
            nonlocal index
            index += 1
            return '$' + str(index)
        statement = re.sub('%s', placeholder, statement)
        params = [value.isoformat() if isinstance(value, datetime) else value for value in params]
        result = self.process.query(statement, params)
        self.rows = result.get('rows', [])
        for row in self.rows:
            for index, field in enumerate(result.get('fields', [])):
                if row[index] is None: continue
                if field['dataTypeID'] in (20, 21, 23): row[index] = int(row[index])
                if field['dataTypeID'] == 1016: row[index] = [int(value) for value in row[index]]
                if field['dataTypeID'] == 1700: row[index] = Decimal(row[index])
                if field['dataTypeID'] == 1184: row[index] = datetime.fromisoformat(row[index].replace('Z', '+00:00'))
    def fetchone(self): return self.rows.pop(0) if self.rows else None
    def fetchall(self): rows, self.rows = self.rows, []; return rows
    def __iter__(self): return iter(self.fetchall())


class PostgresLease:
    def __init__(self, owner, deployment):
        self.owner, self.deployment = owner, deployment
        self.started = self.released = False
        self.options = {}
        owner.active += 1
    def set_session(self, **options): self.options = options
    def cursor(self, *args, **kwargs):
        if not self.started:
            self.owner.process.query('BEGIN')
            self.owner.process.query("SELECT set_config('search_path',$1,true)", ['ml_' + self.deployment + ',pg_catalog'])
            self.started = True
        return PostgresCursor(self.owner.process)
    def __enter__(self): return self
    def __exit__(self, kind, *args):
        if self.started: self.owner.process.query('COMMIT' if kind is None else 'ROLLBACK')
        self.started = False
        self.close()
        return False
    def close(self):
        if not self.released:
            if self.started: self.owner.process.query('ROLLBACK')
            self.released = True
            self.owner.active -= 1


class PostgresAdapter:
    def __init__(self, process): self.process, self.active = process, 0
    def connection(self, deployment): return PostgresLease(self, deployment)
    def close(self): pass


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PostgreSQL temporal no configurado')
class QueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.factory = CertificateFactory()

    def setUp(self):
        self.process = PostgresProcess()
        self.addCleanup(self.process.close)
        self.deployment, self.gateway = '010203040506', 'aabbccddeeff'
        self.stats = dict.fromkeys(('reg_bad', 'reg_ok', 'reg_synced', 'materialized', 'inserted', 'dup', 'quarantined', 'msg_bad'), 0)
        catalog = dict(schema_version='4.0', deployment_id=self.deployment, node_id=1, device_uid='112233445566',
                       catalog_tag='0011223344556677', name='Sensor', reads=[dict(id='temp', name='Temperatura', unit='C', scale=1)])
        identity_ingest.register(self.process, 1, catalog, self.stats)
        for seq, source in ((1, 255), (2, 1)):
            identity_ingest.telemetry(self.process, source, dict(schema_version='4.0', deployment_id=self.deployment,
                samples=[dict(origin=1, device_uid=catalog['device_uid'], catalog_tag=catalog['catalog_tag'], boot_id=1,
                              seq=seq, ts=1000 + seq * 10, v=[20 + seq])]), self.stats)
        self.process.commit()
        self.directory = tempfile.TemporaryDirectory(prefix='modulinkr-api-postgres-')
        self.addCleanup(self.directory.cleanup)
        self.settings = Settings(str(Path(self.directory.name) / 'registry.sqlite'), secrets.token_urlsafe(48))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.pem = self.factory.identity(self.gateway, 'gateway_api')
        self.registry.register(self.pem, self.gateway, self.deployment, 'gateway_api')
        self.database = PostgresAdapter(self.process)
        self.client = TestClient(create_app(self.settings, self.database, self.registry), raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.headers = {'x-modulinkr-proxy-key': self.settings.proxy_secret,
                        'x-modulinkr-client-verify': 'SUCCESS', 'x-modulinkr-client-cert': quote(self.pem),
                        'x-modulinkr-actor': 'a' * 64}
        self.process.query('UPDATE ml_010203040506.channels SET active_from=to_timestamp(900)')
        self.params = dict(channels='1', start='1970-01-01T00:10:00Z', end='1970-01-01T01:10:00Z')

    def tearDown(self): self.assertEqual(self.database.active, 0)

    def get(self, path, **params):
        result = self.client.get('/api/v1/' + path, params=params, headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        return result

    def test_catalog_and_series_match_sql_reference_for_each_source(self):
        catalog = self.get('catalog/nodes').json()
        self.assertEqual([{**node, 'channels':[channel for channel in node['channels'] if channel['channel_id'] >= -4]} for node in catalog if node['node_id'] != 0], HISTORY_REFERENCE['catalog'])
        self.assertEqual([c['channel_id'] for n in catalog for c in n['channels'] if c['channel_id'] < -4],
                         [-5,-6,-7,-8,-12,-9,-10,-11,-13,-14])
        for source in ('all', 'lora', 'nbiot'):
            old = HISTORY_REFERENCE['series'][source]
            current = self.get('measurements/series', **self.params, source=source).json()
            self.assertEqual(current, dict(start=old['desde'], end=old['hasta'], series=old['series']))

    def test_attempts_preserve_failed_samples_and_analysis_uses_valid_values(self):
        params = dict(start=self.params['start'],end=self.params['end'],channel=1)
        def page(**extra):
            return self.get('measurements/attempts', **params, **extra).json()
        first = page(limit=1)
        self.assertEqual([x['value'] for x in first['samples']],[22])
        second = page(limit=1,before=first['next_before'])
        self.assertEqual([x['value'] for x in second['samples']],[21])
        self.assertIsNone(second['next_before'])
        stats = page(analysis=True)
        self.assertAlmostEqual(stats['slope_per_hour'],360)
        self.assertIsNone(stats['outliers'])
        self.process.query("UPDATE ml_010203040506.samples SET read_statuses='[1]' WHERE seq=2")
        self.process.query("DELETE FROM ml_010203040506.sample_values WHERE sample_id IN "
                           "(SELECT sample_id FROM ml_010203040506.samples WHERE seq=2)")
        rows = page()['samples']
        self.assertEqual((len(rows),rows[0]['value'],rows[0]['quality']), (2,None,'error'))
        self.assertEqual(page(analysis=True)['valid_count'],1)
        for changes in (dict(before='invalid'),dict(before='0:1'),dict(end='1970-03-01T00:00:00Z')):
            self.assertEqual(self.client.get('/api/v1/measurements/attempts',
                             params=params | changes, headers=self.headers).status_code,400)

    def test_statistics_preserve_sample_extremes_and_exclude_invalid_values(self):
        def result():
            return self.get('measurements/statistics', **self.params).json()['series'][0]
        self.assertEqual(result(), dict(node_id=1, channel_id=1, read_id='temp', unit='C',
                                        minimum=21, maximum=22, average=21.5, valid_count=2,
                                        minimum_at=1010, maximum_at=1020))
        self.process.query("UPDATE ml_010203040506.samples SET read_statuses='[1]' WHERE seq=2")
        self.assertEqual((result()['maximum'], result()['valid_count']), (21, 1))
        self.process.query("UPDATE ml_010203040506.samples SET read_statuses=NULL")
        self.assertIsNone(result()['minimum'])
        self.assertEqual(result()['valid_count'], 0)
        for invalid in ({'channels': '-1'}, {'channels': '1,1'}, {'channels': '1,2,3,4,5'},
                        {'end': '1970-03-01T00:00:00Z'}):
            self.assertEqual(self.client.get('/api/v1/measurements/statistics',
                params={**self.params, **invalid}, headers=self.headers).status_code, 400)

    def test_activity_budget_is_per_series_including_previous_and_final_state(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO gateway_metrics VALUES (0,to_timestamp(599),50,2,0,2);
            INSERT INTO gateway_metrics
            SELECT i,to_timestamp(600+i*0.1),
                   CASE i WHEN 211 THEN 100 WHEN 235 THEN 0 ELSE 50 END,
                   CASE WHEN i IN (1,27915) THEN 0 ELSE 2 END,
                   least(i,248)%2, 2+least(i,248)%2
            FROM generate_series(1,27916) i;
            INSERT INTO gateway_metrics VALUES (27917,to_timestamp(4200),99,20,20,40);""")
        for maximum in (10, 250, 2000):
            params = dict(self.params, channels='-1,-2,-3,-4', max_points=maximum)
            full = self.get('measurements/series', **params).json()['series']
            compact = self.get('measurements/series', **params, include_sources=False).json()['series']
            self.assertEqual(len(full), 4)
            for item in full:
                points = item['points']
                self.assertEqual(item.pop('source_points'), {'gateway': points})
                self.assertLessEqual(len(points), maximum)
                self.assertEqual([points[0][0], points[-1][0]], [600, 4200])
                self.assertEqual(points[-1][1], points[-2][1])
                self.assertEqual([p[0] for p in points], sorted(p[0] for p in points))
            self.assertEqual(compact, full)
            self.assertIn([621.1, 100, 0, 0], full[0]['points'])
            self.assertIn([623.5, 0, 0, 0], full[0]['points'])
            self.assertEqual([p[:2] for p in full[1]['points']],
                             [[600, 2], [600.1, 0], [600.2, 2], [3391.5, 0], [3391.6, 2], [4200, 2]])
            if maximum >= 250:
                self.assertEqual([p[:2] for p in full[2]['points']],
                                 [[(6000+i)/10, i % 2] for i in range(249)] + [[4200, 0]])
            self.assertTrue(all(p[1] in (2, 3) for p in full[3]['points']))

    def test_activity_ties_empty_ranges_and_exact_fit(self):
        params = dict(self.params, channels='-1,-2', max_points=10)
        def points():
            return [item['points'] for item in self.get('measurements/series', **params).json()['series']]
        self.assertEqual(points(), [[], []])
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO gateway_metrics VALUES (2,to_timestamp(500),25,3,0,3),(1,to_timestamp(500),50,2,0,2);""")
        self.assertEqual(points()[1], [[600,3,0,0],[4200,3,0,0]])
        self.process.execute_script("""INSERT INTO gateway_metrics
            SELECT 9007199254740992+i,to_timestamp(600),i,4,0,4 FROM generate_series(8,1,-1) i;""")
        duty, count = points()
        self.assertEqual([p[1] for p in duty], [25,1,2,3,4,5,6,7,8,8])
        self.assertEqual([p[1] for p in count], [3]+[4]*9)
        from unittest.mock import patch
        with patch('api.data_routes.time') as clock:
            clock.time.return_value = 600
            self.assertEqual(points()[0], duty[:-1])
            clock.time.return_value = 601
            self.assertEqual(points()[0][-1], [601, 8, 0, 0])
            params.update(start='1970-01-01T00:10:02Z',end='1970-01-01T00:10:02.001Z')
            self.assertEqual(points(), [[], []])
            clock.time.return_value = 610
            self.assertEqual(points()[1], [[602,4,0,0],[602.001,4,0,0]])

    def test_dense_sensor_buckets_preserve_weights_sources_and_gap(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            WITH inserted AS (
                INSERT INTO samples(origin,ts,seq,source,device_uid,boot_id,catalog_tag)
                SELECT 1,to_timestamp(1200+i),100+i,CASE WHEN i%3=0 THEN 'nbiot' ELSE 'lora' END,
                       '112233445566',1,'0011223344556677'
                FROM generate_series(0,18) i WHERE i NOT BETWEEN 8 AND 10 RETURNING sample_id,seq)
            INSERT INTO sample_values SELECT sample_id,1,seq-100 FROM inserted;""")
        params = dict(channels='1',start='1970-01-01T00:20:00Z',end='1970-01-01T00:20:19Z',max_points=10)
        series = self.get('measurements/series', **params).json()['series'][0]
        self.assertLessEqual(len(series['points']), 10)
        self.assertEqual([p[0] for p in series['points'] if p[1] is None], [1208])
        sources = series.pop('source_points')
        self.assertEqual(self.get('measurements/series', include_sources=False, **params).json()['series'][0], series)
        for name, points in [('all',series['points']),*sources.items()]:
            observed = [i for i in range(19) if not 8 <= i <= 10
                        and (name == 'all' or (name == 'nbiot') == (i % 3 == 0))]
            self.assertEqual(sum(p[2]+p[3] for p in points), len(observed))
            self.assertAlmostEqual(sum((p[1] or 0)*(p[2]+p[3]) for p in points), sum(observed), places=4)

    def test_resource_budget_includes_discontinuities_and_keeps_real_extrema(self):
        self.process.execute_script("""INSERT INTO public.cloud_resources(sample_id,measured_at,cpu_pct,cpu_interval_s)
            SELECT md5(i::text)::uuid,to_timestamp(700+i+CASE WHEN i>=50 THEN 600 ELSE 0 END),
                   CASE i WHEN 12 THEN 100 WHEN 82 THEN 0 ELSE 40 END,1
            FROM generate_series(1,100) i;""")
        params = dict(self.params, channels='-9', max_points=10)
        points = self.get('measurements/series', **params).json()['series'][0]['points']
        self.assertLessEqual(len(points), 10)
        self.assertIn([712,100,0,0], points)
        self.assertIn([1382,0,0,0], points)
        self.assertEqual(sum(p[1] is None for p in points), 1)
        self.assertEqual((points[0][0],points[-1][0]), (701,1400))

    def test_activity_short_window_preserves_exact_transition_budget(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO gateway_metrics
            SELECT i,to_timestamp(600+i*0.00001),42,i%2,0,i%2
            FROM generate_series(1,9) i;
            INSERT INTO gateway_metrics
            SELECT i,to_timestamp(600+i*0.00001),42,1,0,1 FROM generate_series(10,50) i;""")
        params = dict(channels='-2', start='1970-01-01T00:10:00Z', end='1970-01-01T00:10:00.001Z',
                      max_points=10)
        points = self.get('measurements/series', **params).json()['series'][0]['points']
        self.assertEqual([p[1] for p in points], [1,0,1,0,1,0,1,0,1,1])
        self.assertEqual([p[0] for p in points], [(60000000+i)/100000 for i in range(1,10)]+[600.001])

    def test_fragmented_resource_history_never_connects_across_a_gap(self):
        self.process.execute_script("""INSERT INTO public.cloud_resources(sample_id,measured_at,cpu_pct,cpu_interval_s)
            SELECT md5(i::text)::uuid,to_timestamp(700+i*100),i,1 FROM generate_series(1,30) i;""")
        params = dict(self.params, channels='-9', max_points=10, include_sources=False)
        points = self.get('measurements/series', **params).json()['series'][0]['points']
        self.assertLessEqual(len(points), 10)
        self.assertEqual((points[0][1], points[-1][1]), (1, 30))
        self.assertTrue(all(a[1] is None or b[1] is None for a,b in zip(points,points[1:])))

    def test_compact_series_keeps_points_and_omits_transport_series(self):
        for source in ('all', 'lora', 'nbiot'):
            params = {**self.params, 'channels': '1,-1', 'source': source, 'max_points': 250, 'unify': True}
            full = self.get('measurements/series', **params).json()
            compact = self.get('measurements/series', **params, include_sources=False).json()
            self.assertTrue(all('source_points' in item for item in full['series']))
            for item in full['series']:
                del item['source_points']
            self.assertEqual(compact, full)

    def test_csv_matches_reference_and_releases_streaming_lease(self):
        for source in ('all', 'lora', 'nbiot'):
            current = self.get('measurements/export', **self.params, source=source)
            self.assertEqual(current.text, HISTORY_REFERENCE['csv'][source])
            self.assertIn('attachment;', current.headers['content-disposition'])
            self.assertEqual(self.database.active, 0)

    def test_catalog_identifies_the_device_without_returning_the_raw_configuration(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            UPDATE identity_catalogs SET catalog_json=catalog_json || '{"name":"Sensor",
              "raw_modbus":{"devices":[{"name":"Medidor","slave_id":6}]},
              "reads":[{"id":"temp","device":0,"slave_id":6,"name":"Sonda A"}]}'::jsonb;""")
        for unified in (True, False):
            nodes = self.get('catalog/nodes', unify=unified).json()
            channel = nodes[0]['channels'][0]
            self.assertEqual((channel['device'], channel['device_name']), (0, 'Medidor'))
            self.assertNotIn('raw_modbus', channel)
            self.assertNotIn('device', nodes[-1]['channels'][0])

    def test_csv_uses_sample_catalog_after_renaming_and_escapes_spreadsheet_labels(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            UPDATE identity_catalogs SET catalog_json=catalog_json || '{"name":"@original",
              "raw_modbus":{"devices":[{"name":"Medidor, A","slave_id":6}]},
              "reads":[{"id":"temp","device":0,"slave_id":6,"name":"Sonda A"}]}'::jsonb;
            INSERT INTO identity_catalogs SELECT device_uid,'ffeeddccbbaa9988',origin,channel_ids,
              catalog_json || '{"name":"Nuevo","raw_modbus":{"devices":[{"name":"Medidor B","slave_id":6}]}}'::jsonb
              FROM identity_catalogs;
            UPDATE samples SET catalog_tag='ffeeddccbbaa9988' WHERE seq=2;""")
        result = self.get('measurements/export', **self.params)
        rows = list(csv.DictReader(io.StringIO(result.text)))
        self.assertNotIn('channel_id', rows[0])
        self.assertEqual([(r['node'],r['device'],r['measure']) for r in rows],
                         [("'@original", 'Medidor, A', 'Sonda A'), ('Nuevo', 'Medidor B', 'Sonda A')])

    def create_event_table(self):
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_events(text) TO modulinkr')
        self.process.query('SET SESSION AUTHORIZATION modulinkr')
        self.process.query('SELECT public.ensure_modulinkr_events($1)', [self.deployment])

    def test_write_history_groups_states_and_preserves_requested_values(self):
        self.create_event_table()
        self.process.execute_script("""SET search_path=ml_010203040506;
            UPDATE identity_catalogs SET catalog_json=catalog_json ||
              '{"writes":[{"id":"adjust","device":0,"device_name":"Sensor ambiental","signature":12}]}'::jsonb;""")
        def event(i, at, code, state, value, uid='112233445566'):
            self.process.query("""INSERT INTO ml_010203040506.operational_events
                (event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data)
                VALUES($1,to_timestamp($2),to_timestamp($2),1,$3,$4,'info','operation',$5::jsonb)""",
                [f'{i:032x}', at, uid, code, json.dumps(dict(operation_id=2, device=0, action_key='adjust',
                 name='Corrección', state=state, value=value, kind='number', action_fingerprint='12:0'))])
        event(1, 1000, 'write.requested', 'queued', 0)
        event(2, 1010, 'write.state', 'sent', 0)
        event(3, 1020, 'write.state', 'confirmed', 0)
        event(4, 1030, 'write.verified', 'verified', 1)
        event(5, 1200, 'write.requested', 'queued', -2)
        event(6, 1210, 'write.state', 'rejected', -2, '0123456789ab')
        event(7, 4200, 'write.state', 'unconfirmed', -2)
        event(8, 4200, 'write.requested', 'queued', 7, '0123456789ab')
        params = dict(start=self.params['start'], end=self.params['end'], limit=1)
        first = self.get('measurements/writes', **params).json()
        self.assertEqual([(v['value'],v['state']) for v in first['writes']], [(-2,'unconfirmed')])
        second = self.get('measurements/writes', before=first['next_cursor'], **params).json()
        self.assertEqual([(v['value'],v['state'],v['node_name'],v['device_name']) for v in second['writes']],
                         [(0,'confirmed','Sensor','Sensor ambiental')])
        self.assertIsNone(second['next_cursor'])
        options = self.get('measurements/writes/catalog', start=params['start'], end=params['end']).json()
        self.assertIn('write:1/0/12:0/adjust', {entry['id'] for entry in options})
        selected = self.get('measurements/writes', **params, series=['write:1/0/12:0/adjust']).json()
        self.assertEqual(selected, first)
        other = self.get('measurements/writes', **params, series=['write:1/1/12:0/adjust','write:1/0/13:0/adjust']).json()
        self.assertEqual(other, dict(writes=[], next_cursor=None))
        self.assertEqual(self.get('measurements/writes',start='1970-01-01T04:00:00Z',
                                  end='1970-01-01T05:00:00Z').json()['writes'], [])
        self.assertEqual(self.client.get('/api/v1/measurements/writes',headers=self.headers,
            params={**params,'before':'invalid'}).status_code,400)

    def test_server_resources_history_and_download_use_server_samples(self):
        self.process.execute_script("""INSERT INTO public.cloud_resources
             (sample_id,measured_at,cpu_pct,cpu_interval_s,memory_used,memory_total,disk_used,disk_total)
             VALUES ('00000000-0000-0000-0000-000000000033',to_timestamp(1000),35,10,45,100,53,100);""")
        params = dict(self.params, channels='-9,-10,-11')
        series = self.get('measurements/series', **params).json()['series']
        self.assertEqual([s['source_points']['server'][0][1] for s in series], [35,45,53])
        self.assertTrue(all(s['node_id']==0 for s in series))
        rows=list(csv.DictReader(io.StringIO(self.get('measurements/export', **params).text)))
        self.assertEqual([r['read_id'] for r in rows],['cpu','memory','storage'])
        self.assertTrue(all(r['node']=='Servidor' and r['via']=='server' for r in rows))

    def test_export_uses_every_resource_observation_without_chart_gaps_or_decimation(self):
        self.process.execute_script("""INSERT INTO public.cloud_resources
             (sample_id, measured_at, cpu_pct, cpu_interval_s)
             SELECT md5(i::text)::uuid, to_timestamp(900 + i * 0.1), i%100, 1
             FROM generate_series(1,2200) i;""")
        params = dict(self.params, channels='-9')
        rows = list(csv.DictReader(io.StringIO(self.get('measurements/export', **params).text)))
        self.assertEqual(len(rows), 2200)
        self.assertEqual([float(item['value']) for item in rows], [i % 100 for i in range(1,2201)])

    def test_csv_disconnect_returns_database_connection_before_request_exits(self):
        context = principal_context.set(self.registry.authenticate(self.pem))
        database = database_context.set(self.database)
        try:
            response = export_csv(**self.params, source='all', unify=False)
            async def disconnected(message):
                if message['type'] == 'http.response.body': raise OSError('client_disconnected')
            async def receive(): return {'type': 'http.disconnect'}
            with self.assertRaises(ClientDisconnect):
                asyncio.run(response({'type': 'http', 'asgi': {'spec_version': '2.4'}}, receive, disconnected))
            self.assertEqual(self.database.active, 0)
        finally:
            database_context.reset(database)
            principal_context.reset(context)

    def test_last_values_and_empty_availability_preserve_meaning(self):
        self.assertEqual(self.get('measurements/last-values', node_id=1).json(), {'temp': [1020.0, 22.0]})
        availability = self.get('availability', start=self.params['start'], end=self.params['end'], points=10).json()
        self.assertIsNone(availability['percentage'])
        self.assertEqual(len(availability['bars']), 10)
        resources = self.get('resources', start=self.params['start'], end=self.params['end'], metric='cpu').json()
        self.assertEqual(resources['points'], [])

    def test_last_values_prefers_capture_order_when_old_samples_arrive_late(self):
        for capture_time, seq in ((1005, 3), (1020, 1)):
            identity_ingest.telemetry(self.process, 1, dict(schema_version='4.0', deployment_id=self.deployment,
                samples=[dict(origin=1, device_uid='112233445566', catalog_tag='0011223344556677',
                              boot_id=1, seq=seq, ts=capture_time, v=[99.0])]), self.stats)
        self.assertEqual(self.get('measurements/last-values', node_id=1).json(), {'temp': [1020.0, 22.0]})

    def test_unification_keeps_physical_and_modbus_definitions_separate(self):
        self.process.query("SET search_path='ml_010203040506'")
        uid = '112233445566'
        reading = dict(id='temp', name='Temperatura', unit='C', slave_id=1, function=3, address=4,
                       count=1, type='uint16', byte_order=0, scale=1, offset=0)
        self.process.query("UPDATE identity_catalogs SET catalog_json=jsonb_set(catalog_json,'{reads}',$1::jsonb)",
                           [json.dumps([reading])])

        def previous_channel(version, device_uid, definition):
            row = self.process.query(
                """INSERT INTO channels(node_id,read_id,name,unit,position,active_from,active_to)
                   VALUES(1,'temp','Temperatura','°C',0,to_timestamp(800),to_timestamp(900)) RETURNING channel_id""")
            channel_id = int(row['rows'][0][0])
            self.process.query(
                """INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
                   VALUES($1,$2,1,$3::bigint[],$4::jsonb)""",
                [device_uid, f'{version:016x}', [channel_id], json.dumps(dict(reads=[definition]))])
            return channel_id

        compatible = previous_channel(1, uid, dict(reading, unit='°C'))
        different = {previous_channel(2, '223344556677', reading)}
        changes = dict(slave_id=2, function=4, address=5, count=2, type='int16', byte_order=1, scale=2, offset=1)
        for version, (field, value) in enumerate(changes.items(), 3):
            different.add(previous_channel(version, uid, dict(reading, **{field: value})))

        channels = self.get('catalog/nodes', include_previous=True, unify=True).json()[0]['channels']
        self.assertEqual({channel['channel_id'] for channel in channels if channel['previous']}, different)
        self.assertEqual([channel['channel_ids'] for channel in channels if not channel['previous']], [[1, compatible]])
        current = self.get('catalog/nodes', unify=True).json()[0]['channels']
        self.assertEqual([channel['channel_ids'] for channel in current], [[1, compatible]])
        series = self.get('measurements/series', **{**self.params, 'channels': str(compatible)}, unify=True).json()['series']
        self.assertEqual([channel['channel_ids'] for channel in series], [[1, compatible]])
        changed = min(different)
        series = self.get('measurements/series', **{**self.params, 'channels': str(changed)}, unify=True).json()['series']
        self.assertEqual([channel['channel_ids'] for channel in series], [[changed]])

        self.process.query('''UPDATE sample_values SET channel_id=$1 WHERE channel_id=1 AND sample_id IN
            (SELECT sample_id FROM samples WHERE source='lora')''', [compatible])
        params = {**self.params, 'channels': f'{compatible},1,{changed}', 'unify': True}
        for source in ('all', 'lora', 'nbiot'):
            original = self.get('measurements/series', **params, source=source).json()['series']
            preview = self.get('measurements/series', **params, source=source, include_sources=False).json()['series']
            self.assertEqual([item['channel_id'] for item in preview], [1, changed])
            self.assertTrue(preview[0]['points'])
            self.assertEqual(preview[1]['points'], [])
            for item in original:
                del item['source_points']
            self.assertEqual(preview, original)

    def test_history_follows_renamed_and_renumbered_channel_without_merging_twins(self):
        uid = '112233445566'
        reading = dict(id='temp', name='Temperatura', unit='C', device=0, slave_id=1,
                       function=4, address=1, count=1, type='int16', byte_order=0, scale=0.1, offset=0)
        query = self.process.query
        query("SET search_path='ml_010203040506'")
        query("UPDATE identity_catalogs SET catalog_json=jsonb_set(catalog_json,'{reads}',$1::jsonb)",
              [json.dumps([reading])])

        def catalog(tag, origin, channels, reads):
            query("""INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
                     VALUES($1,$2,$3,$4::bigint[],$5::jsonb)""",
                  [uid, f'{tag:016x}', origin, channels, json.dumps(dict(reads=reads))])

        def previous(name):
            result = query("""INSERT INTO channels(node_id,read_id,name,unit,position,active_from,active_to)
                              VALUES(1,'temp',$1,'°C',0,to_timestamp(800),to_timestamp(900))
                              RETURNING channel_id""", [name])
            return int(result['rows'][0][0])

        old = previous('Temperatura')
        renamed = previous('Temperatura banco')
        different = previous('Temperatura')
        catalog(101, 1, [old], [reading])
        catalog(102, 1, [renamed], [dict(reading, name='Temperatura banco')])
        catalog(103, 7, [1], [reading])
        catalog(104, 1, [different], [dict(reading, device=1)])
        query("UPDATE sample_values SET channel_id=$1 WHERE channel_id=1 AND sample_id IN "
              "(SELECT sample_id FROM samples WHERE source='lora')", [renamed])
        params = dict(self.params, channels=f'{renamed},1,{old}')
        raw = self.get('measurements/series', **params).json()['series']
        self.assertEqual(len(raw), 3)
        curves = self.get('measurements/series', **params, unify=True).json()['series']
        self.assertEqual(len(curves), 1)
        self.assertEqual(curves[0]['channel_id'], 1)
        self.assertEqual(set(curves[0]['channel_ids']), {1, renamed, old})
        self.assertEqual([p[1] for p in curves[0]['points'] if p[1] is not None], [21.0, 22.0])
        entries = self.get('catalog/nodes', include_previous=True, unify=True).json()[0]['channels']
        self.assertEqual({c['channel_id'] for c in entries}, {1, different})
        csv = self.get('measurements/export', **params, unify=True).text
        self.assertIn('Temperatura banco', csv)
        self.assertIn('Temperatura,', csv)
        catalog(105, 1, [1, old], [reading, dict(reading, id='other')])
        twins = self.get('measurements/series', **params, unify=True).json()['series']
        self.assertEqual(len(twins), 3)

    def test_parallel_reading_does_not_split_all_versions_of_the_same_axis(self):
        query = self.process.query
        query("SET search_path='ml_010203040506'")
        axis = dict(id='ax', name='Eje X', unit='g', device=0, slave_id=80, function=3,
                    address=52, count=1, type='int16', byte_order=0, scale=0.000488, offset=0)
        query("UPDATE channels SET read_id='ax', name='Eje X', unit='g' WHERE channel_id=1")
        query("UPDATE identity_catalogs SET catalog_json=jsonb_set(catalog_json,'{reads}',$1::jsonb)",
              [json.dumps([axis])])

        def closed(reading, position=0):
            return int(query("""INSERT INTO channels(node_id,read_id,name,unit,position,active_from,active_to)
                VALUES(1,$1,$2,'g',$3,to_timestamp(800),to_timestamp(900)) RETURNING channel_id""",
                [reading['id'], reading['name'], position])['rows'][0][0])

        def register(tag, channels, reads):
            query("""INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
                VALUES('112233445566',$1,1,$2::bigint[],$3::jsonb)""",
                [f'{tag:016x}', channels, json.dumps(dict(reads=reads))])

        previous = closed(axis)
        register(201, [previous], [axis])
        extra = dict(axis, id='bench_x', name='Ensayo X')
        parallel = closed(extra, 1)
        register(202, [1, parallel], [axis, extra])
        changed = closed(axis)
        register(203, [changed], [dict(axis, scale=1)])
        query("UPDATE sample_values SET channel_id=$1 WHERE sample_id=1", [previous])

        def catalog():
            rows = self.get('catalog/nodes', include_previous=True, unify=True).json()[0]['channels']
            return {row['channel_id']: row for row in rows}

        entries = catalog()
        self.assertEqual(set(entries), {1, parallel, changed})
        self.assertEqual(entries[1]['channel_ids'], [1, previous])
        self.assertFalse(entries[parallel]['has_values'])
        self.assertFalse(entries[changed]['has_values'])
        query("INSERT INTO sample_values(sample_id,channel_id,value) VALUES(2,$1,99)", [parallel])
        self.assertTrue(catalog()[parallel]['has_values'])
        params = dict(self.params, channels=f'{previous},1,{parallel}', unify=True)
        series = self.get('measurements/series', **params).json()['series']
        self.assertEqual([s['channel_ids'] for s in series], [[1, previous], [parallel]])
        self.assertEqual([[p[1] for p in s['points'] if p[1] is not None] for s in series],
                         [[21, 22], [99]])
        exported = self.get('measurements/export', **dict(self.params, channels=str(previous)), unify=True).text
        self.assertEqual([float(r['value']) for r in csv.DictReader(io.StringIO(exported))], [21, 22])

    def test_authorized_replacement_keeps_identical_readings_in_one_series(self):
        previous, replacement, unrelated = '112233445566', '223344556677', '334455667788'
        reading = dict(id='temp', name='Temperatura', unit='C', device=0, slave_id=1, function=3,
                       address=4, count=1, type='uint16', byte_order=0, scale=1, offset=0)
        self.process.query("SET search_path='ml_010203040506'")
        self.process.query("UPDATE identity_catalogs SET catalog_json=jsonb_set(catalog_json,'{reads}',$1::jsonb)",
                           [json.dumps([reading])])
        self.process.query('UPDATE channels SET active_to=to_timestamp(1050) WHERE channel_id=1')

        def add_channel(uid, tag, definition, *, active=False):
            result = self.process.query(
                '''INSERT INTO channels(node_id,read_id,name,unit,position,active_from,active_to)
                   VALUES(1,'temp','Temperatura','C',0,to_timestamp(1050),CASE WHEN $1 THEN NULL
                   ELSE to_timestamp(1090) END) RETURNING channel_id''', [active])
            channel = int(result['rows'][0][0])
            self.process.query(
                '''INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
                   VALUES($1,$2,1,$3::bigint[],$4::jsonb)''',
                [uid, tag, [channel], json.dumps(dict(reads=[definition]))])
            return channel

        tag = '0011223344556688'
        current = add_channel(replacement, tag, reading, active=True)
        changed = add_channel(replacement, '0011223344556699', dict(reading, address=16))
        separate = add_channel(unrelated, '0011223344556600', reading)
        sample = self.process.query(
            '''INSERT INTO samples(origin,ts,seq,boot_id,source,device_uid,catalog_tag)
               VALUES(1,to_timestamp(1100),1,2,'lora',$1,$2) RETURNING sample_id''', [replacement, tag])
        self.process.query('INSERT INTO sample_values(sample_id,channel_id,value) VALUES($1,$2,31)',
                           [int(sample['rows'][0][0]), current])
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')

        def record(uid, expected, previous_uid=None):
            return self.client.post('/api/v1/node-configurations/1/revisions', headers=self.headers, json={
                'operation_id': f'{expected + 1:032x}', 'device_uid': uid, 'expected_revision': expected,
                'previous_device_uid': previous_uid, 'credentials_complete': True,
                'configuration': {'schema_version': '3.8',
                                  'node': {'id': 1, 'deployment_id': self.deployment, 'type': 'node'},
                                  'transport': {'lora': {}, 'mesh': {}}, 'modbus': {}},
            })

        first = record(previous, 0)
        self.assertEqual(first.status_code, 200, first.text)
        denied = record(replacement, 1)
        self.assertEqual(denied.status_code, 409, denied.text)
        self.assertEqual(denied.json()['error']['code'], 'node_configuration_device_mismatch')
        before = self.get('measurements/series', **dict(self.params, channels=str(current)), unify=True).json()
        self.assertEqual(before['series'][0]['channel_ids'], [current])
        self.assertNotIn('replacement_confirmations', before['series'][0])

        accepted = record(replacement, 1, previous)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        when = accepted.json()['created_at']
        catalog = self.get('catalog/nodes', include_previous=True, unify=True).json()[0]['channels']
        groups = {entry['channel_id']: entry for entry in catalog}
        self.assertEqual(groups[current]['channel_ids'], [current, 1])
        self.assertEqual(groups[current]['replacement_confirmations'], [when])
        self.assertEqual(groups[changed]['channel_ids'], [changed])
        self.assertEqual(groups[separate]['channel_ids'], [separate])

        params = dict(self.params, channels=f'1,{current},{changed},{separate}')
        series = self.get('measurements/series', **params, unify=True).json()['series']
        self.assertEqual([entry['channel_ids'] for entry in series], [[current, 1], [changed], [separate]])
        self.assertEqual(series[0]['replacement_confirmations'], [when])
        self.assertEqual([point[1] for point in series[0]['points'] if point[1] is not None],
                         [21.0, 22.0, 31.0])
        original = self.get('measurements/series', **params).json()['series']
        self.assertEqual([entry['channel_ids'] for entry in original], [[1], [current], [changed], [separate]])
        self.assertNotIn('replacement_confirmations', original[0])
        exported = self.get('measurements/export', **dict(self.params, channels=str(current)), unify=True).text
        self.assertIn('1970-01-01T00:18:20+00:00,1,Modbus 1,Temperatura,C,31.0,lora,1,temp,', exported)
        self.assertIn('1970-01-01T00:16:50+00:00,Sensor,Modbus 1,Temperatura,C,21.0,lora,1,temp,', exported)
        self.process.query("SET search_path='ml_010203040506'")
        samples = self.process.query('SELECT device_uid FROM samples ORDER BY ts')['rows']
        self.assertEqual(samples, [[previous], [previous], [replacement]])

        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query("""DELETE FROM modulinkr_configuration.node_config_revisions
                              WHERE deployment_id=$1 AND node_id=1 AND revision>1""", [self.deployment])
        self.process.query("""INSERT INTO ml_010203040506.identity_node_replacements
                              (origin, retired_uid, replacement_uid, cutoff_at)
                              VALUES(1,$1,$2,to_timestamp(1050))""", [previous, replacement])
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        restored = self.get('measurements/series', **params, unify=True).json()['series']
        self.assertEqual([entry['channel_ids'] for entry in restored], [[current, 1], [changed], [separate]])
        self.assertEqual(restored[0]['replacement_confirmations'], ['1970-01-01T00:17:30+00:00'])
        self.assertEqual(restored[0]['points'], series[0]['points'])

    def test_api_can_only_read_server_availability_after_upgrade(self):
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        migration = ROOT / 'server/db/migrations/019_server_availability.sql'
        self.process.query('DROP TABLE public.server_availability_observations')
        for _ in range(2):
            self.process.execute_script(migration.read_text())
        permissions = self.process.query(
            """SELECT has_table_privilege('modulinkr-api',$1,'SELECT'),
                      has_table_privilege('modulinkr-api',$1,'INSERT,UPDATE,DELETE')""",
            ['public.server_availability_observations'])
        self.assertEqual(permissions['rows'], [[True, False]])

    def test_api_reads_physical_replacements_in_existing_and_new_deployments(self):
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        self.process.query('REVOKE SELECT ON ml_010203040506.identity_node_replacements FROM "modulinkr-api"')
        migration = ROOT / 'server/db/migrations/017_replacement_history_readers.sql'
        self.process.execute_script(migration.read_text())
        self.process.query('SET SESSION AUTHORIZATION modulinkr')
        self.process.query("SELECT public.ensure_modulinkr_assignments('102030405060')")
        for scope in ('ml_010203040506', 'ml_102030405060'):
            permissions = self.process.query(
                """SELECT has_table_privilege('modulinkr-api',$1,'SELECT'),
                          has_table_privilege('modulinkr-api',$1,'INSERT,UPDATE,DELETE')""",
                [f'{scope}.identity_node_replacements'])
            self.assertEqual(permissions['rows'], [[True, False]])

    def test_history_time_index_reaches_existing_and_new_deployments(self):
        self.process.query('SET SESSION AUTHORIZATION postgres')
        index_query = """SELECT indexname FROM pg_indexes WHERE schemaname=$1 AND tablename='samples'
                         AND indexdef LIKE '%USING btree (ts)'"""
        schema = 'ml_' + self.deployment
        expected = [['samples_ts_idx']]
        self.assertEqual(self.process.query(index_query, [schema])['rows'], expected)
        self.process.execute_script(f'DROP INDEX {schema}.samples_ts_idx')
        migration = ROOT / 'server/db/migrations/014_history_time_index.sql'
        self.process.execute_script(migration.read_text())
        self.assertEqual(self.process.query(index_query, [schema])['rows'], expected)
        self.process.execute_script(migration.read_text())
        self.assertEqual(self.process.query(index_query, [schema])['rows'], expected)
        self.process.query('SET SESSION AUTHORIZATION modulinkr')

    def test_certificate_scope_does_not_follow_any_client_parameter(self):
        other = '102030405060'
        self.process.query('SELECT public.ensure_modulinkr_deployment($1)', [other])
        pem = self.factory.identity('778899aabbcc', 'gateway_api')
        self.registry.register(pem, '778899aabbcc', other, 'gateway_api')
        result = self.client.get('/api/v1/measurements/series', params={**self.params, 'deployment_id': self.deployment},
                                 headers={**self.headers, 'x-modulinkr-client-cert': quote(pem)})
        self.assertEqual(result.status_code, 404)
        self.assertEqual(self.get('measurements/series', **self.params).json()['series'][0]['points'][0][1], 21.0)

    def insert_quarantine(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO quarantine(origin,ts,seq,source,v,reason) VALUES
            (2,now(),1,'lora','[5]','unknown_node'),(3,now(),2,'nbiot','[7]','no_channels');""")

    def test_quarantine_review_keeps_later_arrivals_and_all_samples(self):
        self.insert_quarantine()
        before = self.get('quarantine/records').json()
        self.assertEqual(before['total'], 2)
        response = self.client.post('/api/v1/quarantine/deletion-plans', headers=self.headers, json={'scope': 'all'})
        self.assertEqual(response.status_code, 200, response.text)
        self.process.execute_script("SET search_path=ml_010203040506; INSERT INTO quarantine(origin,ts,seq,source,v,reason) VALUES(4,now(),3,'lora','[9]','unknown_node')")
        confirmation = self.client.post('/api/v1/quarantine/deletion-plans/confirm', headers=self.headers, json={'token': response.json()['token']})
        self.assertEqual(confirmation.status_code, 200, confirmation.text)
        self.assertEqual(confirmation.json(), {'deleted': 2, 'reviewed': 2, 'skipped': 0})
        self.assertEqual(self.get('quarantine/summary').json()['total'], 1)
        self.assertEqual(self.process.query('SELECT count(*) FROM ml_010203040506.samples')['rows'][0][0], 2)
        repeat = self.client.post('/api/v1/quarantine/deletion-plans/confirm', headers=self.headers, json={'token': response.json()['token']})
        self.assertEqual(repeat.status_code, 409)

    def test_installed_role_preserves_read_scope_and_limits_all_writes(self):
        self.insert_quarantine()
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        other = '102030405060'
        self.process.query('SELECT public.ensure_modulinkr_events($1)', [other])
        for uid in (self.deployment, other):
            permissions = self.process.query("""SELECT
                has_table_privilege('modulinkr-api',$1,'SELECT'),
                has_table_privilege('modulinkr-api',$2,'DELETE'),
                has_table_privilege('modulinkr-api',$1,'INSERT,UPDATE,DELETE')""", ['ml_' + uid + '.samples', 'ml_' + uid + '.quarantine'])['rows'][0]
            self.assertEqual(permissions, [True, True, False])
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertEqual(self.get('catalog/nodes').json()[0]['node_id'], 1)
        span = dict(start=self.params['start'], end=self.params['end'])
        self.assertEqual(self.get('measurements/writes/catalog', **span).json(), [])
        self.assertEqual(self.get('measurements/writes', **span).json(), dict(writes=[], next_cursor=None))
        self.assertEqual(len(self.get('measurements/series', channels='-9,-10,-11', **span).json()['series']), 3)
        self.assertIn('ts,node,device,measure', self.get('measurements/export', **self.params).text)
        with self.assertRaises(RuntimeError): self.process.query('DELETE FROM ml_010203040506.samples')
        with self.assertRaises(RuntimeError): self.process.query("SELECT public.ensure_modulinkr_deployment('66778899aabb')")
        self.process.query('DELETE FROM ml_010203040506.quarantine')
        self.assertEqual(self.get('quarantine/summary').json()['total'], 0)

    def test_event_confirmations_before_and_after_first_ingest(self):
        from operational_events_ingest import process
        from test_gateway_metrics import MetricsCursor

        path = '/api/v1/events/confirmations'
        absent = "SELECT to_regclass('ml_010203040506.operational_events')"
        identifier = '1' * 32
        body = {'ids': [identifier, '2' * 32, identifier]}
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        self.process.query('GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_events(text) TO modulinkr')
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertEqual(self.process.query(absent)['rows'], [[None]])
        invalid = self.client.post(path, headers=self.headers, json={'ids': ['invalid']})
        self.assertEqual(invalid.status_code, 400)
        pending = self.client.post(path, headers=self.headers, json=body)
        self.assertEqual(pending.status_code, 200)
        self.assertEqual(pending.json(), {'ids': []})
        self.assertEqual(self.get('events').json(), [])
        self.assertEqual(self.process.query(absent)['rows'], [[None]])

        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('SET SESSION AUTHORIZATION modulinkr')
        self.process.cursor = lambda: MetricsCursor(self.process)
        event = dict(event_id=identifier, occurred_at=1000, observed_at=1001, origin=1,
                     code='node.action', level='info', source='lora', data={})
        for _ in range(2):
            process(self.process, dict(deployment_id=self.deployment, operational_events=[event]))
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        for _ in range(2):
            confirmed = self.client.post(path, headers=self.headers, json=body)
            self.assertEqual(confirmed.json(), {'ids': [identifier]})
        self.assertEqual([row['event_id'] for row in self.get('events').json()], [identifier])
        self.assertFalse(self.process.query("""SELECT has_table_privilege(
            'ml_010203040506.operational_events','INSERT,UPDATE,DELETE')""")['rows'][0][0])

        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('REVOKE SELECT ON ml_010203040506.operational_events FROM "modulinkr-api"')
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertEqual(self.client.post(path, headers=self.headers, json=body).status_code, 503)
        self.assertEqual(self.client.get('/api/v1/events', headers=self.headers).status_code, 503)

    def test_event_confirmation_rejects_missing_permissions_and_incomplete_migration(self):
        path = '/api/v1/events/confirmations'
        body = {'ids': ['1' * 32]}
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((ROOT / 'server/api/database_role.sql').read_text())
        self.process.query('REVOKE USAGE ON SCHEMA ml_010203040506 FROM "modulinkr-api"')
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertEqual(self.client.post(path, headers=self.headers, json=body).status_code, 503)

        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('GRANT USAGE ON SCHEMA ml_010203040506 TO "modulinkr-api"')
        self.process.query('ALTER TABLE public.operational_events RENAME TO unavailable_events')
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertEqual(self.client.post(path, headers=self.headers, json=body).status_code, 503)

    def test_event_order_filters_cursor_and_exact_confirmation(self):
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_events(text) TO modulinkr')
        self.process.query('SET SESSION AUTHORIZATION modulinkr')
        self.process.query('SELECT public.ensure_modulinkr_events($1)', [self.deployment])
        for seq in (1, 2, 3):
            self.process.query('''INSERT INTO ml_010203040506.operational_events
                (event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data)
                VALUES($1,to_timestamp($2),to_timestamp($2),1,'112233445566','node.action','info','lora',$3::jsonb)''',
                [format(seq, '032x'), 1000 + seq, json.dumps({'action_key': 'pump', 'device': 4, 'action_fingerprint': '1:2'})])
        self.process.commit()
        params = dict(uid='112233445566', action='pump', device=4, fingerprint='1:2')
        first = self.get('events', **params, limit=2).json()
        self.assertEqual([row['event_id'] for row in first], [format(3, '032x'), format(2, '032x')])
        cursor = str(first[-1]['occurred_at']) + ',' + first[-1]['event_id']
        second = self.get('events', **params, before=cursor).json()
        self.assertEqual([row['event_id'] for row in second], [format(1, '032x')])
        self.assertEqual(self.get('events', uid='778899aabbcc').json(), [])
        response = self.client.post('/api/v1/events/confirmations', headers=self.headers,
                                    json={'ids': [format(1, '032x'), format(4, '032x')]})
        self.assertEqual(response.json(), {'ids': [format(1, '032x')]})

    def test_write_family_is_applied_before_central_event_limit(self):
        self.create_event_table()
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO operational_events(event_id,occurred_at,observed_at,origin,code,level,source,data) VALUES
            ('11111111111111111111111111111111',to_timestamp(1100),to_timestamp(1100),1,'write.state','info','test','{}'),
            ('22222222222222222222222222222222',to_timestamp(1200),to_timestamp(1200),1,'node.boot.observed','info','test','{}');""")
        rows=self.get('events',origin=1,family='writes',limit=1).json()
        self.assertEqual([row['event_id'] for row in rows],['11111111111111111111111111111111'])

    def test_monitoring_periods_distinguish_downtime_gaps_and_equipment(self):
        self.process.execute_script("""INSERT INTO public.server_availability_observations VALUES
            (to_timestamp(590),true),(to_timestamp(630),false),(to_timestamp(660),NULL),
            (to_timestamp(690),true);
            INSERT INTO ml_010203040506.node_availability_observations VALUES
            ('00000000-0000-0000-0000-000000000022',to_timestamp(600),to_timestamp(630),
             '[{"origin":1,"available":false}]'::jsonb,1,1,0);""")
        window = dict(start=self.params['start'], end='1970-01-01T00:12:30Z')
        report = self.get('availability', equipment='cloud', points=5, **window).json()
        self.assertEqual([bar['percentage'] for bar in report['bars']], [100, 0, None, 100, 100])
        self.assertEqual([bar['coverage'] for bar in report['bars']], [100, 100, 0, 100, 50])
        self.assertEqual(report['coverage'], 70)
        self.assertAlmostEqual(report['percentage'], 100*75/105)
        gateway = self.get('availability', points=5, **window).json()
        self.assertEqual(gateway['coverage'], 20)
        self.assertEqual(gateway['percentage'], 0)
        results = self.get('measurements/series', channels='-12,-13,-14', **window).json()['series']
        self.assertEqual([item['node_id'] for item in results], [255, 0, 0])
        for item, equipment, field in zip(results, ('gateway','cloud','cloud'), ('coverage','percentage','coverage')):
            bars = self.get('availability', equipment=equipment, **window).json()['bars']
            self.assertEqual(item['points'], [[b['startMs']/1000,b[field],0,0] for b in bars])
        rows = list(csv.DictReader(io.StringIO(self.get('measurements/export', channels='-12,-13,-14', **window).text)))
        self.assertEqual({(r['node'],r['via'],r['read_id']) for r in rows}, {
            ('Servidor','server','coverage'), ('Servidor','server','availability'), ('Gateway','gateway','coverage')})

    def test_missing_server_observations_are_not_reported_as_a_failure(self):
        params = dict(start=self.params['start'], end=self.params['end'])
        report = self.get('availability', equipment='cloud', **params).json()
        self.assertIsNone(report['percentage'])
        self.assertIsNone(report['coverage'])
        self.assertTrue(all(b['percentage'] is None and b['coverage'] is None for b in report['bars']))

    def test_gateway_history_channels_reuse_resources_and_availability(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO gateway_resources(sample_id,measured_at,cpu_pct,cpu_interval_s,memory_used,memory_total,disk_used,disk_total) VALUES
            ('00000000-0000-0000-0000-000000000011',to_timestamp(1000),20,10,50,100,25,100);""")
        result=self.get('measurements/series',channels='-5,-6,-7,-8',start=self.params['start'],end=self.params['end']).json()['series']
        for metric,channel in zip(('cpu','memory','storage'),result[:3]):
            direct=self.get('resources',metric=metric,start=self.params['start'],end=self.params['end']).json()['points']
            self.assertEqual(channel['source_points']['gateway'],[[p['timestamp']/1000,p['value'],0,0] for p in direct])
        direct=self.get('availability',start=self.params['start'],end=self.params['end']).json()['bars']
        self.assertEqual(result[3]['points'],[[b['startMs']/1000,b['percentage'],0,0] for b in direct])

    def test_resource_gaps_availability_and_monitor_freshness(self):
        self.process.execute_script('''SET search_path=ml_010203040506;
            INSERT INTO gateway_resources(sample_id,measured_at,cpu_pct,cpu_interval_s) VALUES
            ('00000000-0000-0000-0000-000000000001',to_timestamp(1000),20,10),
            ('00000000-0000-0000-0000-000000000002',to_timestamp(1010),30,10),
            ('00000000-0000-0000-0000-000000000003',to_timestamp(1300),40,10);
            INSERT INTO node_availability_observations VALUES
            ('00000000-0000-0000-0000-000000000001',to_timestamp(1000),to_timestamp(1030),'[1,2]',2,2,1);''')
        params = dict(start='1970-01-01T00:16:40Z', end='1970-01-01T00:17:40Z')
        availability = self.get('availability', **params, points=2).json()
        self.assertEqual(availability['percentage'], 25)
        resources = self.get('resources', start=self.params['start'], end=self.params['end'], metric='cpu').json()
        self.assertEqual([point['value'] for point in resources['points']], [20, 30, None, 40])
        self.assertEqual(self.get('system/status').json()['monitor_status'], 'stale')
        import time
        payload = {'disk': {'used': 20}, 'consumer': {'checked_at': time.time()}, 'resources': {'cpu_pct': 15}}
        self.process.query('INSERT INTO public.system_health VALUES(1,now(),$1::jsonb)', [json.dumps(payload)])
        current = self.get('system/status').json()
        self.assertEqual(current['monitor_status'], 'current')
        self.assertEqual(current['resources'], payload['resources'])
        self.process.query("UPDATE public.system_health SET measured_at=now()-interval '2 minutes'")
        stale = self.get('system/status').json()
        self.assertEqual(stale['monitor_status'], 'stale')
        self.assertIsNone(stale['resources'])

    def test_system_status_before_ingestion_distinguishes_absent_schema_from_missing_quarantine(self):
        deployment = '778899aabbcc'
        certificate = self.factory.identity(deployment, 'gateway_api')
        self.registry.register(certificate, deployment, deployment, 'gateway_api')
        headers = {**self.headers, 'x-modulinkr-client-cert': quote(certificate)}
        payload = {'disk': {'used': 20}, 'resources': {'cpu_pct': 15}}
        self.process.query('INSERT INTO public.system_health VALUES(1,now(),$1::jsonb)', [json.dumps(payload)])

        response = self.client.get('/api/v1/system/status', headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['x-modulinkr-deployment-id'], deployment)
        empty = response.json()
        self.assertTrue(empty['connected'])
        self.assertTrue(empty['current'], response.text)
        self.assertEqual(empty['quarantine'], 0)
        self.assertEqual(empty['monitor_status'], 'current')
        self.assertEqual(empty['resources'], payload['resources'])

        self.process.query('SELECT public.ensure_modulinkr_deployment($1)', [deployment])
        self.process.execute_script('''SET SESSION AUTHORIZATION postgres;
            DROP TABLE ml_778899aabbcc.quarantine;
            SET SESSION AUTHORIZATION modulinkr;''')
        response = self.client.get('/api/v1/system/status', headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        damaged = response.json()
        self.assertTrue(damaged['connected'])
        self.assertFalse(damaged['current'])
        self.assertIsNone(damaged['quarantine'])
        self.assertEqual(damaged['error_code'], 'system_status_incomplete')


if __name__ == '__main__': unittest.main()
