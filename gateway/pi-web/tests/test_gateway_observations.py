"""Comprueba cadencia, incertidumbre y conservación de la cola hasta PUBACK."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT.parent/'pi-service')]
from gateway_observations import GatewayObservations, initialize as initialize_observations
from gateway_metrics import initialize as initialize_metrics, publish_observations


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'buffer.db'
        sqlite3.connect(self.path).close()
        self.collector=GatewayObservations()
        self.snapshot=dict(state=dict(service_online=True,lora_link=True,mqtt_connected=False,nodes=[dict(origin=7,device_uid='000000000007',delivery_online=True)]))
    def test_period_and_unknown_observer_preserve_actual_state(self):
        self.collector.record(self.path,self.snapshot,2000000000)
        self.assertIsNone(self.collector.record(self.path,self.snapshot,2000000005))
        self.snapshot['state']['service_online']=False
        self.collector.record(self.path,self.snapshot,2000000030)
        with sqlite3.connect(self.path) as conn:
            rows=conn.execute('SELECT nodes FROM gateway_observations ORDER BY id').fetchall()
        self.assertEqual(len(rows),2)
        self.assertTrue(json.loads(rows[0][0])[0]['available'])
        self.assertIsNone(json.loads(rows[1][0])[0]['available'])
    def test_display_reacts_to_coverage_without_adding_telemetry_samples(self):
        state = self.snapshot['state']
        self.snapshot['catalogs'] = [{'origin': 7}, {'origin': 0}, {'origin': 255}]
        state['identity'] = {'bindings': [{'origin': 7}]}
        with sqlite3.connect(self.path) as conn:
            def read(seconds):
                self.collector.record(self.path, self.snapshot, 2000000000 + seconds)
                return conn.execute('SELECT online,total FROM gateway_display_status').fetchone()
            self.assertEqual(read(0), (1, 1))
            state['identity']['bindings'].append({'origin': 8})
            self.assertEqual(read(2), (None, None))
            state['nodes'].append({'origin': 8, 'delivery_online': False})
            self.assertEqual(read(4), (1, 2))
            state.update(lora_link=False, mqtt_connected=True)
            self.assertEqual(read(6), (1, 2))
            state.update(observation_lost=True)
            self.assertEqual(read(8), (None, None))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_observations').fetchone()[0], 1)

    def test_direct_signal_keeps_its_own_time_across_relayed_frames(self):
        from buffer import GatewayBuffer
        from unittest.mock import patch
        storage = GatewayBuffer(str(self.path))
        self.addCleanup(storage.conn.close)
        with patch('buffer.time.time',return_value=1999999970):
            storage.status_update(7, 'DATA', rssi=-93.5, snr=0.0)
        with patch('buffer.time.time',return_value=1999999999):
            storage.status_update(7, 'DATA')
        row = storage.conn.execute("SELECT last_seen, signal_at, rssi, snr FROM node_status WHERE origin=7").fetchone()
        self.assertEqual(tuple(row), (1999999999,1999999970,-93.5,0))
        self.snapshot['state']['nodes'][0].update(zip(('last_seen','signal_at','rssi','snr'),row))
        self.collector.record(self.path,self.snapshot,2000000000)
        entry = json.loads(storage.conn.execute('SELECT nodes FROM gateway_observations').fetchone()[0])[0]
        self.assertEqual((entry['signal_at'],entry['last_seen'],entry['snr']),(1999999970,1999999999,0))

    def test_observation_batch_respects_broker_limit_and_acknowledges_only_selected_records(self):
        self.snapshot['state']['nodes'] = [dict(origin=i,device_uid=f'{i:012x}',delivery_online=True,
            last_activity_at=1999999998,signal_at=1999999997,rssi=-123.456,snr=0) for i in range(1,255)]
        for i in range(3):
            self.collector.record(self.path,self.snapshot,2000000000 + 30*i)
        with sqlite3.connect(self.path) as conn:
            publisher=types.SimpleNamespace(buf=types.SimpleNamespace(conn=conn), deployment='010203040506',
                topic_prefix='modulinkr/v2/010203040506', _publish=Mock())
            for i in range(3):
                publish_observations(publisher)
                payload = publisher._publish.call_args.args[1]
                self.assertLessEqual(len(payload.encode()),65536)
                self.assertEqual(len(json.loads(payload)['gateway_observations'][0]['nodes']),254)
                self.assertEqual(conn.execute('SELECT SUM(published) FROM gateway_observations').fetchone()[0],i)
                publisher._publish.call_args.kwargs['confirmed']()
            self.assertEqual(conn.execute('SELECT SUM(published) FROM gateway_observations').fetchone()[0],3)

    def test_publication_does_not_confirm_before_puback(self):
        self.collector.record(self.path,self.snapshot,2000000000)
        conn=sqlite3.connect(self.path);self.addCleanup(conn.close)
        publisher=types.SimpleNamespace(buf=types.SimpleNamespace(conn=conn),deployment='010203040506',topic_prefix='modulinkr/v2/010203040506',_publish=Mock())
        publish_observations(publisher)
        self.assertEqual(conn.execute('SELECT published FROM gateway_observations').fetchone()[0],0)
        payload=json.loads(publisher._publish.call_args.args[1])
        self.assertEqual(len(payload['gateway_observations']),1)
        publisher._publish.call_args.kwargs['confirmed']()
        self.assertEqual(conn.execute('SELECT published FROM gateway_observations').fetchone()[0],1)

    def test_pending_queries_use_indexes_on_an_existing_database(self):
        with sqlite3.connect(self.path) as conn:
            for table, initialize, columns, values, select_columns in (
                ('gateway_metrics', initialize_metrics,
                 'ts,duty_pct,online_lora,online_nbiot,online_total,connections,published',
                 (1, 0, 0, 0, 0, '[]'), 'id,ts,duty_pct,online_lora,online_nbiot,online_total'),
                ('gateway_observations', initialize_observations,
                 'ts,valid_until,resources,nodes,sample_id,published',
                 (1, 2, '{}', '[]'), 'id,ts,valid_until,resources,nodes'),
            ):
                with self.subTest(table=table):
                    initialize(conn)
                    conn.execute(f'DROP INDEX {table}_pending')
                    if table == 'gateway_metrics':
                        rows = [(*values, published) for published in (1, 0, 1, 0)]
                    else:
                        rows = [(*values, str(i), published) for i, published in enumerate((1, 0, 1, 0))]
                    parameters = ','.join('?' for _ in rows[0])
                    conn.executemany(f'INSERT INTO {table} ({columns}) VALUES ({parameters})', rows)
                    initialize(conn)
                    query = f'SELECT {select_columns} FROM {table} WHERE published=0 ORDER BY id LIMIT 100'
                    plan = conn.execute('EXPLAIN QUERY PLAN ' + query).fetchall()
                    self.assertIn(f'USING INDEX {table}_pending', plan[0][3])
                    self.assertEqual([row[0] for row in conn.execute(query)], [2, 4])
                    self.assertEqual(conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 4)
    def test_missing_buffer_is_not_created(self):
        missing=Path(self.tmp.name)/'missing.db'
        self.assertIsNone(self.collector.record(missing,self.snapshot,2000000000))
        self.assertFalse(missing.exists())

    def test_resources_do_not_depend_on_buffer_and_reuse_the_current_sample(self):
        self.collector.resources.sample = Mock(return_value=dict(sample_id='sample', measured_at=2000000000, cpu_pct=20))
        resources = self.collector.sample(self.path.parent, 2000000000)
        self.assertEqual(self.collector.sample(self.path.parent, 2000000002), resources)
        self.assertIsNone(self.collector.record(self.path.parent/'absent.db', self.snapshot, 2000000002))
        self.assertEqual(self.collector.latest_resources['cpu_pct'],20)
        self.collector.resources.sample.assert_called_once()

    def test_record_after_a_failed_attempt_uses_matching_resource_and_observation_times(self):
        self.collector.sample(self.path.parent,2000000000)
        self.collector.record(self.path,self.snapshot,2000000002)
        with sqlite3.connect(self.path) as conn:
            at,resources=conn.execute('SELECT ts,resources FROM gateway_observations').fetchone()
        self.assertEqual(at,json.loads(resources)['measured_at'])

    def test_first_cpu_delta_does_not_wait_for_the_thirty_second_cache(self):
        self.collector.resources.sample = Mock(side_effect=[
            dict(sample_id='baseline', measured_at=2000000000, cpu_pct=None),
            dict(sample_id='measured', measured_at=2000000002, cpu_pct=12),
        ])
        self.assertIsNone(self.collector.sample(self.path.parent, 2000000000)['cpu_pct'])
        self.assertEqual(self.collector.sample(self.path.parent, 2000000002)['cpu_pct'], 12)
        self.assertEqual(self.collector.sample(self.path.parent, 2000000004)['cpu_pct'], 12)
        self.assertEqual(self.collector.resources.sample.call_count, 2)


if __name__=='__main__':unittest.main()
