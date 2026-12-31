"""Contrasta el estado del visor con el reparto real, sin abrir la radio."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]

from buffer import GatewayBuffer
from gateway_service import GatewayService
import netapi
import setup_state


class NetworkMigrationTest(TestCase):
    def setUp(self):
        area = Path(self.enterContext(TemporaryDirectory()))
        database = area / 'gateway.db'
        self.enterContext(patch.dict(os.environ, MODULINKR_IDENTITY_CONFIG=str(area / 'identity')))
        self.enterContext(patch.object(netapi, 'DB_PATH', str(database)))
        self.enterContext(patch.object(netapi.registry_radio, 'pending', return_value=None))
        self.buffer = GatewayBuffer(str(database))
        self.addCleanup(self.buffer.close)
        app = FastAPI()
        app.include_router(netapi.router)
        self.client = self.enterContext(TestClient(app))
        self.old = dict(network_id=1, freq_hz=868100000, sf=7, bw_khz=125, max_ttl=4, sec_key='')
        self.new = dict(self.old, network_id=2)
        now = int(time.time())
        self.mid = self.buffer.migration_create(now - 1, self.old, self.new, 15, 300, now + 3600)
        self.buffer.seed_migration_distribution(self.mid, [1, 2])
        self.service = GatewayService()
        self.service.buf = self.buffer
        self.service._apply_profile = Mock()
        self.service._clock_ok = Mock(return_value=True)
        self.service.send_beacon = Mock()
        self.service._tx = Mock()
        self.service.migration_load()

    def abort(self):
        return self.client.post('/api/net/migracion/cerrar', json={'abortar': True})

    def test_abort_while_reading_and_keep_unrelated_queues(self):
        service = self.service
        service.migration_distribution_tick(10)
        service.config_read_tick(11)
        self.assertIsNotNone(service.cfg_rx)
        with self.buffer.conn as db:
            other = db.execute("INSERT INTO config_read(origin, created_ts) VALUES(1, 1)").lastrowid
        with setup_state.runtime_write_access() as allowed:
            self.assertTrue(allowed)
            self.assertEqual(self.abort().status_code, 409)
        self.assertEqual(self.abort().json()['state'], 'abortada')
        service._fence_replaced_node_operations()
        self.assertIsNone(service.cfg_rx)
        service.migration_distribution_tick(14)
        self.assertIsNone(service.mig)
        service.config_read_tick(15)
        self.assertEqual(service.cfg_rx['read_id'], other)
        self.assertEqual(self.buffer.list_migration_distribution(self.mid)[1]['state'], 'pending')
        self.assertFalse(self.client.get('/api/net/migracion').json()['activa'])
        service._tx.assert_not_called()

    def test_abort_during_push_before_next_poll(self):
        service = self.service
        service.migration_distribution_tick(10)
        job = self.buffer.config_read_next()
        self.buffer.config_read_state(job['id'], 'done', config='{}')
        service.migration_distribution_tick(15)
        push = self.buffer.config_push_next()
        service.config_tick(16)
        self.assertEqual(service.cfg_tx['push_id'], push['id'])
        with self.buffer.conn as db:
            other = db.execute("INSERT INTO config_push(origin, config, created_ts) VALUES(1,'{}',1)").lastrowid
        self.assertEqual(self.abort().status_code, 200)
        service._fence_replaced_node_operations()
        self.assertIsNone(service.cfg_tx)
        service.config_tick(17)
        self.assertEqual(service.cfg_tx['push_id'], other)
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM config_read WHERE id=?', (job['id'],)).fetchone(), ('done',))
        service.migration_tick(16)
        self.assertIsNone(service.mig)
        service._tx.assert_not_called()
        service._apply_profile.assert_not_called()

    def test_abort_before_dispatch_survives_restart(self):
        self.service.migration_distribution_tick(10)
        self.assertIsNotNone(self.buffer.config_read_next())
        self.assertEqual(self.abort().status_code, 200)
        self.service._clock_ok.return_value = False
        self.service.migration_tick(11)
        self.assertIsNone(self.service.mig)
        self.service.migration_load()
        self.assertIsNone(self.buffer.config_read_next())
        self.assertIsNone(self.buffer.config_push_next())

    def test_abort_while_waiting_for_result_keeps_unrelated_push(self):
        self.service.migration_distribution_tick(10)
        read = self.buffer.config_read_next()
        self.buffer.config_read_state(read['id'], 'done', config='{}')
        self.service.migration_distribution_tick(15)
        pending = self.buffer.config_push_next()
        self.buffer.config_push_state(pending['id'], 'committing')
        with self.buffer.conn as db:
            other = db.execute("INSERT INTO config_push(origin, config, created_ts, state) VALUES(1,'{}',1,'sending')").lastrowid
        self.service.cfg_tx = dict(push_id=other, origin=1)
        self.assertEqual(self.abort().status_code, 200)
        self.service._fence_replaced_node_operations()
        self.assertEqual(self.service.cfg_tx['push_id'], other)
        self.assertEqual(self.buffer.conn.execute(
            'SELECT state FROM config_push WHERE id=?', (pending['id'],)).fetchone(), ('failed',))

    def test_abort_after_last_ack_does_not_switch(self):
        for origin in (1, 2):
            self.buffer.update_migration_distribution(self.mid, origin, 'done')
        self.service._migration_last_reload_s = int(time.time())
        self.assertEqual(self.abort().status_code, 200)
        self.service.migration_tick(10)
        self.service._apply_profile.assert_not_called()
        self.assertIsNone(self.buffer.migration_active())

    def test_restart_requires_acknowledgements_even_after_estimate(self):
        for origin in (1, 2):
            self.service.migration_load()
            self.service.migration_tick(10)
            self.service._apply_profile.assert_not_called()
            self.assertEqual(self.buffer.migration_active()['state'], 'programada')
            self.buffer.update_migration_distribution(self.mid, origin, 'done')
        self.service.migration_tick(11)
        self.service._apply_profile.assert_called_once_with(self.new)
        self.service._apply_profile.reset_mock()
        self.service.migration_load()
        self.service._apply_profile.assert_called_once_with(self.new)

    def test_restart_after_force_request_still_needs_one_ack(self):
        self.assertEqual(self.client.post('/api/net/migracion/saltar', json={}).status_code, 200)
        self.service.migration_load()
        self.service.migration_tick(12)
        self.service._apply_profile.assert_not_called()
        self.assertEqual(self.buffer.migration_active()['state'], 'programada')

    def test_first_rescue_before_any_sighting_on_old_profile(self):
        self.buffer.update_migration_distribution(self.mid, 1, 'done')
        self.assertEqual(self.client.post('/api/net/migracion/saltar', json={}).status_code, 200)
        self.service.migration_load()
        self.service.migration_tick(10)
        self.service.migration_note_rx(1)
        path = '/api/net/migracion'
        status = self.client.get(path).json()
        self.assertEqual(status['state'], 'saltada')
        self.assertEqual(status['rezagados'], [])
        self.assertEqual(self.client.post(path + '/rescatar', json={}).status_code, 200)
        self.service._migration_last_reload_s = 0
        self.service.migration_tick(15)
        self.service._apply_profile.assert_called_with(self.old)
        self.service.send_beacon.assert_called_once()
        self.service.migration_note_rx(2)
        self.assertEqual(self.client.get(path).json()['rezagados'], [2])
        self.client.post(path + '/rescatar', json={'cortar': True})
        self.service._migration_last_reload_s = 0
        self.service.migration_tick(21)
        self.service._apply_profile.assert_called_with(self.new)
        self.service.migration_note_rx(2)
        self.assertEqual(self.client.get(path).json()['rezagados'], [])
