"""Valida eventos MQTT antes de escribir el histórico del despliegue."""
import copy
from pathlib import Path
import sys
import os
import shutil
import time
import tempfile
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from operational_events_ingest import parse_events, process


class EventIngestTests(unittest.TestCase):
    def setUp(self):
        self.payload = dict(operational_events=[dict(event_id='1' * 32, occurred_at=2000000000,
            observed_at=2000000002, origin=7, device_uid='000000000007', code='write.state',
            level='info', source='operation', data=dict(action_key='reset', state='done'))])

    def test_valid_record_preserves_identity_and_occurrence(self):
        row = parse_events(self.payload, now=2000000010)[0]
        self.assertEqual(row[0], '1' * 32)
        self.assertEqual(row[1].timestamp(), 2000000000)
        self.assertEqual(row[4], '000000000007')

    def test_sensitive_fields_are_rejected_even_if_a_publisher_includes_them(self):
        self.payload['operational_events'][0]['data']['password'] = 'test-secret'
        with self.assertRaises(ValueError):
            parse_events(self.payload, now=2000000010)

    def test_nested_configuration_is_rejected(self):
        self.payload['operational_events'][0]['data']['current'] = {'password':'test-secret'}
        with self.assertRaises(ValueError):
            parse_events(self.payload, now=2000000010)

    def test_nonfinite_future_identity_and_invalid_levels_are_rejected(self):
        for key, value in [('occurred_at', float('nan')), ('observed_at', 2000001000),
                           ('origin', True), ('origin', 0), ('device_uid', 'invalid'),
                           ('event_id', 'not-an-id'), ('level', 'success')]:
            candidate = copy.deepcopy(self.payload)
            candidate['operational_events'][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse_events(candidate, now=2000000010)


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'Se requiere PostgreSQL temporal PGlite.')
class EventPersistenceTests(unittest.TestCase):
    def setUp(self):
        from test_gateway_metrics import MetricsDatabase
        self.db = MetricsDatabase()
        self.addCleanup(self.db.close)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query('GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_events(text) TO modulinkr')
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        self.payload = dict(deployment_id='010203040506', operational_events=[dict(event_id='1'*32,
            occurred_at=time.time()-10, observed_at=time.time()-9, origin=7, device_uid='000000000007',
            code='write.state', level='info', source='operation', data=dict(action_key='reset', device=1, state='confirmed', action_fingerprint='123:456'))])

    def test_real_migration_chain_and_ingest_are_idempotent_and_isolated(self):
        process(self.db, self.payload)
        process(self.db, self.payload)
        process(self.db, dict(self.payload, deployment_id='102030405060'))
        for scope in ('ml_010203040506', 'ml_102030405060'):
            self.assertEqual(self.db.query('SELECT count(*) FROM '+scope+'.operational_events')['rows'][0][0], 1)

    def test_viewer_can_read_but_cannot_write_or_create_event_tables(self):
        process(self.db, self.payload)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query('SET SESSION AUTHORIZATION modulinkr_ro')
        self.assertEqual(self.db.query('SELECT count(*) FROM ml_010203040506.operational_events')['rows'][0][0], 1)
        with self.assertRaisesRegex(RuntimeError, 'permission denied'):
            self.db.query('DELETE FROM ml_010203040506.operational_events')
        with self.assertRaisesRegex(RuntimeError, 'permission denied'):
            self.db.query("SELECT public.ensure_modulinkr_events('010203040506')")

    def test_gateway_queue_is_confirmed_only_after_real_postgresql_persistence(self):
        service = Path(__file__).resolve().parents[3]/'gateway/pi-service'
        sys.path.insert(0, str(service))
        import operational_events as events
        import json
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory)/'buffer.db')
            with sqlite3.connect(path) as local:
                events.initialize(local)
                events.append(local, 'write.state', origin=7, device_uid='000000000007', data=dict(action_key='reset', device=1, state='confirmed'))
                local.commit()
                publisher = SimpleNamespace(buf=SimpleNamespace(conn=local), deployment='010203040506',
                    topic_prefix='modulinkr/v2/010203040506', _publish=Mock())
                events.publish(publisher)
                payload = json.loads(publisher._publish.call_args.args[1])
                publisher._publish.call_args.kwargs['confirmed']()
                self.assertEqual(local.execute('SELECT stored FROM operational_events').fetchone()[0], 0)
                process(self.db, payload)
                process(self.db, payload)
                sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
                from api import operation_routes
                from unittest.mock import patch
                def request(method, endpoint, body):
                    self.assertEqual((method,endpoint),('POST','events/confirmations'))
                    return operation_routes.confirm_events(operation_routes.EventConfirmation(**body))
                with patch.object(operation_routes,'connection',return_value=self.db):
                    self.assertEqual(events.confirm_from_cloud(request, path), 1)
                self.assertEqual(local.execute('SELECT stored FROM operational_events').fetchone()[0], 1)
                self.assertEqual(self.db.query('SELECT count(*) FROM operational_events')['rows'][0][0], 1)

    def test_web_query_preserves_physical_action_filters_and_server_receipt_time(self):
        import importlib.util
        web = Path(__file__).resolve().parents[3]/'gateway/pi-web'
        sys.path.insert(0, str(web))
        spec = importlib.util.spec_from_file_location('events_api_pg', web/'eventsapi.py')
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        process(self.db, self.payload)
        from unittest.mock import patch
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from api import operation_routes
        def request(method, endpoint, params):
            self.assertEqual((method,endpoint),('GET','events'))
            return operation_routes.event_history(**{key:params.get(key) for key in
                ('origin','uid','action','device','before','fingerprint')},limit=params['limit'])
        with patch.object(api.dataapi, 'cloud_request', side_effect=request), \
                patch.object(operation_routes,'connection',return_value=self.db):
            rows = api._cloud(dict(device_uid='000000000007', action='reset', device=1, fingerprint='123:456'), None, 50)
            self.assertEqual(len(rows), 1)
            self.assertIsInstance(rows[0]['received_at'], float)
            self.assertGreaterEqual(rows[0]['received_at'], rows[0]['occurred_at'])
            self.assertEqual(api._cloud(dict(device_uid='000000000007', action='other', device=1), None, 50), [])


if __name__ == '__main__':
    unittest.main()
