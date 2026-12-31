"""Comprueba las trazas temporales por servicio sin modificar el nivel de los demás registros."""
import ast
import asyncio
from contextlib import closing
import logging
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'pi-web'), str(ROOT / 'pi-service')]
from buffer import GatewayBuffer
from cloud_client import CloudError
import diagnosticsapi
from gateway_diagnostics import DiagnosticStore, entry
from gateway_service import GatewayService
import operational_events as events
from test_user_management_api import Manager
import web_service

PATH = '/api/logs/diagnostico/services'
HEADERS = {'origin': 'https://gateway.test', 'x-modulinkr-csrf':'synthetic-csrf'}
REMOTE = ('api', 'consumer', 'monitor', 'alarms')
LOCAL = ('gateway', 'web', 'wifi', 'bacnet')


class DiagnosticServiceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / 'data.db'
        self.buffer = self.enterContext(closing(GatewayBuffer(str(self.path))))
        self.enterContext(patch.object(web_service.netstatus, 'DB_PATH', str(self.path)))
        self.enterContext(patch.object(diagnosticsapi, 'DB_PATH', directory / 'diagnostic.db'))
        self.manager = Manager()
        self.manager.item.adapter.claims = dict(sub='synthetic-operator')
        self.manager.item.access = dict(canManage=True)
        self.enterContext(patch.object(web_service, 'IDENTITY', self.manager))
        self.enterContext(patch.object(web_service.setup_state, 'request_origin', return_value=HEADERS['origin']))
        self.now = 1800000000
        self.clock = self.enterContext(patch.object(time, 'time', return_value=self.now))
        app = FastAPI()
        app.include_router(diagnosticsapi.router, dependencies=[Depends(web_service.require_auth)])
        self.client = self.enterContext(TestClient(app, base_url=HEADERS['origin']))
        self.client.cookies.set('modulinkr_s', 'synthetic-session')
        self.cloud = self.enterContext(patch('cloud_runtime.request', return_value=dict(services=[
            dict(service=name, enabled=False, expires_at=None) for name in REMOTE])))

    def toggle(self, name, enabled=True):
        result = self.client.post(PATH, headers=HEADERS, json=dict(service=name, enabled=enabled))
        self.assertEqual(result.status_code, 200, result.text)
        return {row['service']:row['expires_at'] for row in result.json()['services']}

    def test_only_admin_with_csrf_controls_private_traces(self):
        data = dict(service='web', enabled=True)
        self.assertEqual(self.client.post(PATH, headers={'origin':HEADERS['origin']}, json=data).status_code, 401)
        self.assertEqual(self.client.post(PATH, headers=HEADERS, json=dict(data, enabled='false')).status_code, 422)
        self.assertEqual(self.client.post(PATH, headers=HEADERS, json=dict(data, service='root')).status_code, 422)
        self.manager.item.access = dict(canManage=False, permissions=['readings.view','gateway.configure'])
        self.assertEqual(self.client.get(PATH).status_code, 403)
        self.assertEqual(self.client.post(PATH, headers=HEADERS, json=data).status_code, 403)
        self.cloud.assert_not_called()

    def test_live_admin_stream_closes_on_privilege_change(self):
        manager = self.manager
        args = (manager, 'synthetic-session', 'GET', '/api/debug/gateway')
        self.assertTrue(asyncio.run(web_service._stream_access_ok(*args, require_admin=True)))
        manager.item.access = dict(canManage=False, permissions=['readings.view', 'diagnostics.view'])
        self.assertTrue(asyncio.run(web_service._stream_access_ok(*args)))
        self.assertFalse(asyncio.run(web_service._stream_access_ok(*args, require_admin=True)))

    def test_independent_expiry_across_restart_stop_and_preserved_audit(self):
        self.assertEqual(self.toggle('gateway')['gateway'], self.now+900)
        self.clock.return_value += 50
        self.assertEqual(self.toggle('gateway')['gateway'], self.now+900)
        self.assertEqual(self.toggle('web')['web'], self.now+950)
        with closing(GatewayBuffer(str(self.path))) as reopened:
            self.assertTrue(events.detail_enabled(reopened.conn, 'gateway'))
            self.clock.return_value = self.now+900
            self.assertFalse(events.detail_enabled(reopened.conn, 'gateway'))
            self.assertTrue(events.detail_enabled(reopened.conn, 'web'))
            self.assertIsNone(self.toggle('web', False)['web'])
            self.assertFalse(events.detail_enabled(reopened.conn, 'web'))
            rows = reopened.conn.execute("SELECT data_json FROM operational_events WHERE code='diagnostic.changed'").fetchall()
            self.assertEqual(len(rows), 3)
            self.assertNotIn('synthetic-human-token', str(rows))

    def test_failed_audit_rolls_back_detail_then_logs_only_committed_changes(self):
        data = dict(service='gateway', enabled=True)
        with self.assertLogs('modulinkr.web.diagnostics', level='INFO') as logs:
            with patch.object(events, 'append', side_effect=sqlite3.OperationalError('private-fixture')):
                self.assertEqual(self.client.post(PATH, headers=HEADERS, json=data).status_code, 503)
            self.assertFalse(events.detail_enabled(self.buffer.conn, 'gateway'))
            self.assertEqual(self.toggle('gateway')['gateway'], self.now+900)
            self.clock.return_value += 50
            self.assertEqual(self.toggle('gateway')['gateway'], self.now+900)
            self.assertIsNone(self.toggle('gateway', False)['gateway'])
        self.assertEqual([row.levelname for row in logs.records], ['WARNING', 'INFO', 'INFO'])
        self.assertIn('event=diagnostic.change_failed', logs.output[0])
        self.assertIn('enabled=True', logs.output[1])
        self.assertIn('enabled=False', logs.output[2])
        for line in logs.output:
            self.assertIn('actor=synthetic-operator service=gateway', line)
            for value in ('private-fixture', 'synthetic-human-token', 'synthetic-session'):
                self.assertNotIn(value, line)

    def test_invalid_start_time_is_isolated_and_recoverable(self):
        self.toggle('wifi')
        self.toggle('gateway')
        for value in ('invalid', self.now+0.5):
            with self.buffer.conn:
                self.buffer.conn.execute("UPDATE diagnostic_detail SET started_at=? WHERE service='gateway'", (value,))
            self.clock.return_value = self.now+1
            result = self.client.get(PATH)
            self.assertEqual(result.status_code, 200)
            deadlines = {row['service']:row['expires_at'] for row in result.json()['services']}
            self.assertEqual(set(deadlines), set(LOCAL+REMOTE))
            self.assertIsNone(deadlines['gateway'])
            self.assertEqual(deadlines['wifi'], self.now+900)
            self.assertEqual(self.toggle('gateway')['gateway'], self.now+901)

    def test_gateway_wifi_web_and_bacnet_emit_only_safe_counters(self):
        for name in LOCAL:
            self.toggle(name)
        gateway = GatewayService()
        gateway.buf = self.buffer
        gateway.n_rx = 52
        # Se ejecuta la clase sin abrir interfaces ni cargar la biblioteca UDP.
        source = (ROOT / 'pi-service/bacnet_service.py').read_text()
        service = next(item for item in ast.parse(source).body if isinstance(item, ast.ClassDef) and item.name == 'BacnetService')
        scope = dict(time=time, math=__import__('math'), asyncio=asyncio, LOG=Mock(), STATUS_SECONDS=10,
                     active_lans=Mock(), LanApplication=Mock(), operational_events=events)
        exec(compile(ast.Module(body=[service], type_ignores=[]), 'bacnet_service.py', 'exec'), scope)
        bacnet = scope['BacnetService'](self.path, lambda *_: (1, dict(enabled=False), []), Mock(), Mock())
        before = logging.getLogger().level
        with self.assertLogs('modulinkr.diagnostic', level='DEBUG') as records:
            with patch('gateway_metrics.record'):
                gateway._heartbeat(True)
            gateway._record_wifi_display('hotspot', 'sent')
            asyncio.run(bacnet.update())
            diagnosticsapi.trace_request(204, 42, False)
            events.diagnostic_trace(self.buffer.conn, 'gateway', received='private-fixture', password='private-fixture')
        self.assertEqual(len(records.records), 4)
        self.assertEqual(logging.getLogger().level, before)
        for service_name in LOCAL:
            self.assertIn('service='+service_name, str(records.output))
        self.assertNotIn('private-fixture', str(records.output))
        self.clock.return_value = self.now + 900
        with self.assertNoLogs('modulinkr.diagnostic', level='DEBUG'):
            gateway._record_wifi_display('connected', 'sent')
            diagnosticsapi.trace_request(200, 1, True)

    def test_server_outage_does_not_block_local_diagnostics(self):
        self.cloud.side_effect = CloudError('api_unavailable')
        self.assertEqual(self.toggle('wifi')['wifi'], self.now+900)
        result = self.client.get(PATH).json()
        self.assertFalse(result['server_available'])
        self.assertEqual({row['service'] for row in result['services']}, set(LOCAL))
        self.assertEqual(self.client.post(PATH, headers=HEADERS, json=dict(service='monitor', enabled=True)).status_code, 503)

    def test_remote_controls_use_current_bearer_and_do_not_return_untrusted_fields(self):
        self.cloud.return_value['services'][0].update(enabled=True, expires_at=self.now+900)
        self.assertEqual(self.toggle('api')['api'], self.now+900)
        self.assertEqual(self.cloud.call_args.args, ('POST', 'diagnostics/services'))
        self.assertEqual(self.cloud.call_args.kwargs['bearer'], 'synthetic-human-token')
        self.cloud.return_value['services'][0]['extra'] = 'private-fixture'
        self.assertNotIn('private-fixture', self.client.get(PATH).text)

    def test_journal_preserves_trace_severity_and_only_admin_can_read_trace(self):
        store = DiagnosticStore(diagnosticsapi.DB_PATH)
        record = {'__CURSOR':'one', '__REALTIME_TIMESTAMP':str(self.now*1000000), '_BOOT_ID':'boot',
                  '_SYSTEMD_UNIT':'modulinkr-bacnet.service', 'PRIORITY':'6',
                  'MESSAGE':'DEBUG modulinkr.diagnostic event=diagnostic.trace service=bacnet interfaces=2'}
        self.assertEqual(entry(record)[4], 7)
        store.ingest(record)
        self.assertEqual(len(self.client.get('/api/logs/diagnostico').json()['lines']), 1)
        self.manager.item.access = dict(canManage=False, permissions=['readings.view', 'diagnostics.view'])
        self.assertEqual(self.client.get('/api/logs/diagnostico').json()['lines'], [])

    def test_reader_can_search_operations_without_searching_actor_references(self):
        store = DiagnosticStore(diagnosticsapi.DB_PATH)
        path = '/api/logs/diagnostico'
        operations = ['event=lirki.action action=restart result=uncertain type=OSError',
                      'event=lirki.equipment action=node_create operation=usb']
        messages = [message + ' actor=synthetic-ref' for message in operations]
        messages.append('event=quarantine.deletion_confirmed actor=synthetic-subject reviewed=2 deleted=2')
        for index, message in enumerate(messages):
            store.ingest({'__CURSOR':str(index), '__REALTIME_TIMESTAMP':str(self.now*1000000),
                          '_SYSTEMD_UNIT':'modulinkr-web.service', 'MESSAGE':message})

        def search(term):
            response = self.client.get(path, params={'search': term})
            self.assertEqual(response.status_code, 200)
            return [row['message'] for row in response.json()['lines']]

        self.assertCountEqual(search('synthetic'), messages)
        self.manager.item.access = dict(canManage=False, permissions=['readings.view', 'diagnostics.view'])
        self.assertCountEqual(search(''), operations)
        self.assertEqual(search('restart'), operations[:1])
        self.assertEqual(search('synthetic'), [])
        self.assertEqual(search('quarantine.deletion_confirmed'), [])

    def test_diagnostic_audit_is_only_visible_to_administrators(self):
        store = DiagnosticStore(diagnosticsapi.DB_PATH)
        with self.assertLogs('modulinkr.web.diagnostics', level='INFO') as logs:
            with patch.object(events, 'append', side_effect=sqlite3.OperationalError()):
                result = self.client.post(PATH, headers=HEADERS, json=dict(service='web', enabled=True))
                self.assertEqual(result.status_code, 503)
            self.toggle('web')
            self.toggle('web', False)
        for index, message in enumerate([*logs.output, 'event=web.ready']):
            store.ingest({'__CURSOR':str(index), '__REALTIME_TIMESTAMP':str(self.now*1000000),
                          '_SYSTEMD_UNIT':'modulinkr-web.service', 'MESSAGE':message})
        path = '/api/logs/diagnostico'
        self.assertEqual(len(self.client.get(path).json()['lines']), 4)
        self.manager.item.access = dict(canManage=False, permissions=['readings.view', 'diagnostics.view'])
        self.assertEqual([row['message'] for row in self.client.get(path).json()['lines']], ['event=web.ready'])
        self.assertEqual(self.client.get(path, params={'search':'synthetic-operator'}).json()['lines'], [])
