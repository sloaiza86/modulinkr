"""Contrasta migración, aislamiento, duplicados y disponibilidad ponderada."""
import json
import os
from pathlib import Path
import shutil
import sys
import time
import unittest
import uuid
from unittest.mock import patch
from types import SimpleNamespace
from test_gateway_metrics import MetricsDatabase
import resource_observations
import monitor_service

ROOT = Path(__file__).resolve().parents[3]
with patch.object(sys, 'path', [str(ROOT / 'server'), str(ROOT / 'gateway/pi-web'), *sys.path]):
    from api.availability_history import node_availability
    from api.resource_history import resource_series
    from host_resources import HostResources


class HostTests(unittest.TestCase):
    def test_cpu_delta_memory_available_and_missing_proc(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'stat').write_text('cpu 10 0 10 80 0 0 0 0 50 0\ncpu0 10 0 5 40\ncpu1 0 0 5 40\n')
            (root/'loadavg').write_text('0.71 0.50 0.25 1/200 100\n')
            (root/'meminfo').write_text('MemTotal: 1000 kB\nMemAvailable: 400 kB\nMemFree: 100 kB\n')
            sampler=HostResources(root)
            first=sampler.sample(root,100)
            self.assertIsNone(first['cpu_pct'])
            self.assertEqual(first['cpu_cores'], 2)
            self.assertEqual(first['load_avg_1m'], 0.71)
            self.assertEqual(first['memory_used'],600*1024)
            (root/'stat').write_text('cpu 20 0 20 160 0 0 0 0 100 0\n')
            second=sampler.sample(root,130)
            self.assertEqual(second['cpu_pct'],20)
            self.assertEqual(second['cpu_interval_s'],30)
            (root/'stat').unlink()
            self.assertIsNone(sampler.sample(root,160)['cpu_pct'])


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),'Se requiere PostgreSQL temporal PGlite.')
class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.db=MetricsDatabase();self.addCleanup(self.db.close)
        self.now=time.time()-120
        self.sample=dict(sample_id=str(uuid.uuid4()),measured_at=self.now,cpu_pct=25,cpu_interval_s=30,memory_total=1000,memory_used=400,disk_total=2000,disk_used=900)
        self.row=dict(ts=self.now,valid_until=self.now+30,resources=self.sample,nodes=[dict(origin=1,device_uid='aabbccddee01',available=True),dict(origin=2,device_uid='aabbccddee02',available=False)])
        self.payload=dict(deployment_id='010203040506',gateway_observations=[self.row])
    def send(self):resource_observations.process_gateway(self.db,self.payload)
    def test_server_monitor_preserves_unknown_and_retries_without_duplicates(self):
        samples = [(self.now, 1), (self.now + 30, 0), (self.now + 60, None)]
        for _ in range(2):
            monitor_service.publish(SimpleNamespace(conn=lambda: self.db), {}, samples)
        rows = self.db.query('SELECT available FROM public.server_availability_observations ORDER BY observed_at')
        self.assertEqual(rows['rows'], [[True], [False], [None]])

    def test_duplicate_samples_and_other_deployments_are_separate(self):
        self.send();self.send()
        self.assertEqual(self.db.query('SELECT count(*) FROM gateway_resources')['rows'][0][0],1)
        self.payload['deployment_id']='102030405060';self.send()
        for scope in ('ml_010203040506','ml_102030405060'):
            self.assertEqual(self.db.query('SELECT count(*) FROM '+scope+'.node_availability_observations')['rows'][0][0],1)
    def test_upgrade_preserves_existing_metrics_and_recreates_tables(self):
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query("SELECT public.ensure_modulinkr_deployment('010203040506')")
        self.db.query("INSERT INTO ml_010203040506.gateway_metrics VALUES(99,now(),1,1,0,1)")
        for name in ('gateway_resources','node_availability_observations'):
            self.db.query('DROP TABLE ml_010203040506.'+name)
        for name in ('cloud_resources','gateway_resources','node_availability_observations'):
            self.db.query('DROP TABLE public.'+name)
        root=Path(__file__).resolve().parents[2]
        old=(root/'db/migrations/007_gateway_metrics.sql').read_text()
        self.db.execute_script(old[old.index('CREATE OR REPLACE FUNCTION'):old.index('\nDO $$ DECLARE deployment')])
        self.db.execute_script((root/'db/migrations/008_resource_observations.sql').read_text())
        self.assertEqual(self.db.query('SELECT count(*) FROM ml_010203040506.gateway_metrics')['rows'][0][0],1)
        self.assertIsNotNone(self.db.query("SELECT to_regclass('ml_010203040506.gateway_resources')")['rows'][0][0])

    def test_unknown_and_bad_values_are_not_normalized_to_zero(self):
        self.row['nodes'][1]['available']=None
        self.send()
        self.assertIsNone(json.loads(self.db.query('SELECT nodes::text FROM node_availability_observations')['rows'][0][0])[1]['available'])
        self.sample['cpu_pct']=float('nan')
        with self.assertRaises(ValueError):self.send()
        self.sample['cpu_pct']=25
        self.row['nodes'].append(self.row['nodes'][0])
        with self.assertRaises(ValueError):self.send()
    def test_availability_uses_node_time_and_exposes_gaps(self):
        self.send()
        with self.db.cursor() as cur:
            report=node_availability(cur,self.now,self.now+30,2)
        self.assertAlmostEqual(report['percentage'],50,places=3)
        self.assertTrue(all(row['state']=='interrupted' for row in report['bars']))
        with self.db.cursor() as cur:
            missing=node_availability(cur,self.now-30,self.now+30,2)
        self.assertAlmostEqual(missing['percentage'],25,places=3)
        self.assertAlmostEqual(missing['coverage'],50,places=3)
        self.assertAlmostEqual(missing['bars'][0]['coverage'],0,places=3)
        self.assertAlmostEqual(missing['bars'][1]['coverage'],100,places=3)
        self.assertEqual(missing['bars'][0]['state'],'unavailable')
    def test_short_sampling_jitter_does_not_invent_a_gap(self):
        self.row['valid_until']=self.now+35
        self.send()
        self.row=dict(self.row,ts=self.now+32,valid_until=self.now+67,resources=dict(self.sample,sample_id=str(uuid.uuid4()),measured_at=self.now+32))
        self.payload['gateway_observations']=[self.row];self.send()
        with self.db.cursor() as cur:
            self.assertAlmostEqual(node_availability(cur,self.now,self.now+60,2)['percentage'],50,places=3)

    def test_unknown_node_counts_as_down_and_zero_nodes_have_no_percentage(self):
        self.row['nodes'][1]['available']=None;self.send()
        with self.db.cursor() as cur:
            self.assertAlmostEqual(node_availability(cur,self.now,self.now+30,1)['percentage'],50,places=3)
        self.row=dict(self.row,ts=self.now+30,valid_until=self.now+60,
            resources=dict(self.sample,sample_id=str(uuid.uuid4()),measured_at=self.now+30),nodes=[])
        self.payload['gateway_observations']=[self.row];self.send()
        with self.db.cursor() as cur:
            self.assertIsNone(node_availability(cur,self.now+30,self.now+60,1)['percentage'])
    def test_population_changes_are_weighted_and_resource_extremes_are_original(self):
        self.send()
        later=dict(self.row, ts=self.now+30, valid_until=self.now+60,
            resources=dict(self.sample,sample_id=str(uuid.uuid4()),measured_at=self.now+30,cpu_pct=90),
            nodes=[dict(origin=1,device_uid='aabbccddee01',available=True)])
        self.payload['gateway_observations']=[later];self.send()
        with self.db.cursor() as cur:
            report=node_availability(cur,self.now,self.now+60,2)
            resources=resource_series(cur,'cpu',self.now,self.now+60)
        self.assertAlmostEqual(report['percentage'],200/3,places=3)
        self.assertEqual([point['value'] for point in resources['points']],[25,90])

    def test_missing_intervals_before_between_and_after_samples_count_as_down(self):
        self.row['nodes'][1]['available']=True
        self.send()
        later=dict(self.row, ts=self.now+60, valid_until=self.now+90,
            resources=dict(self.sample,sample_id=str(uuid.uuid4()),measured_at=self.now+60))
        self.payload['gateway_observations']=[later];self.send()
        with self.db.cursor() as cur:
            report=node_availability(cur,self.now-30,self.now+120,5)
        self.assertEqual([bar['percentage'] for bar in report['bars']],[0,100,0,100,0])
        self.assertAlmostEqual(report['percentage'],40,places=3)
        self.assertAlmostEqual(report['coveredSeconds'],60,places=3)
        self.assertAlmostEqual(sum(bar['expectedNodeSeconds'] for bar in report['bars']),300,places=3)

    def test_cloud_resources_remain_global_and_read_only_for_viewer(self):
        self.db.query('SET SESSION AUTHORIZATION postgres')
        with self.db.cursor() as cur:resource_observations.insert_resource(cur,'cloud_resources',self.sample)
        self.db.commit()
        self.db.query('SET SESSION AUTHORIZATION modulinkr_ro')
        self.assertEqual(self.db.query('SELECT count(*) FROM public.cloud_resources')['rows'][0][0],1)
        with self.assertRaisesRegex(RuntimeError,'permission denied'):
            self.db.query('DELETE FROM public.cloud_resources')


if __name__=='__main__':unittest.main()
