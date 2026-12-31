"""Comprueba recuperación, pérdida de observación y capacidad con datos locales."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))
from buffer import GatewayBuffer
from supervision import Notifications
import systemapi


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'notifications.json'
        self.store = Notifications(self.path)

    def observe(self, value, now, severity='warning'):
        self.store.observe('mqtt', value, 'MQTT desconectado', 'Pendientes', severity,
                           '#/configuracion/mqtt', now, 'MQTT recuperado', delay=15)

    def test_available_update_is_informational_and_deduplicated_across_restarts(self):
        row = {'component': 'nodes', 'available': '0.0.144+aaaa', 'newer': True}
        self.store.available_updates([row])
        self.assertEqual(self.store.snapshot()['unread'], 0)
        first = self.store.snapshot(software_updates=True)
        self.assertEqual(first['active'], [])
        self.assertEqual(first['unread'], 1)
        self.assertEqual(first['events'][0]['href'], '#/configuracion/actualizaciones')
        self.assertEqual(first['events'][0]['severity'], 'info')
        self.assertEqual(first['events'][0]['title_message'], {'code': 'availableUpdate', 'values': {'component': 'nodes'}})
        self.assertEqual(first['events'][0]['detail_message']['values'], {'version': row['available']})
        self.store.read()
        self.assertEqual(self.store.snapshot(software_updates=True)['unread'], 1)
        self.store.read([first['events'][0]['id']], software_updates=True)

        restored = Notifications(self.path)
        restored.available_updates([{**row, 'available': '0.0.144+bbbb'}])
        restored.available_updates([{**row, 'available': '0.0.145', 'newer': False}])
        self.assertEqual(restored.snapshot(software_updates=True)['event_count'], 1)
        self.assertEqual(restored.snapshot(software_updates=True)['unread'], 0)
        restored.available_updates([{**row, 'available': '0.0.145'}])
        snapshot = restored.snapshot(software_updates=True)
        self.assertEqual(snapshot['unread'], 1)
        self.assertEqual(snapshot['event_count'], 2)
        self.assertIn('0.0.145', snapshot['events'][0]['detail'])

    def test_gateway_radio_emits_one_warning_and_one_verified_recovery(self):
        state = {'service_online': True, 'lora_link': False}
        with self.assertLogs('modulinkr.web.supervision', level='INFO') as logs:
            for now in (100, 103):
                self.store.network({'state': state}, now)
            self.assertEqual(self.store.snapshot()['unread'], 0)
            for now in (104, 105, 110):
                self.store.network({'state': state}, now)
            self.store.save(110)
            restored = Notifications(self.path)
            state['lora_link'] = None
            restored.network({'state': state}, 115)
            self.assertEqual(restored.snapshot()['unread'], 1)
            self.assertEqual(restored.snapshot()['active'][0]['key'], 'gateway.radio')
            state['lora_link'] = True
            for now in (120, 121):
                restored.network({'state': state}, now)
            self.assertEqual(restored.snapshot()['active'], [])
            self.assertEqual(restored.snapshot()['unread'], 2)
        self.assertEqual([record.getMessage() for record in logs.records],
                         ['event=gateway.radio_unavailable', 'event=gateway.radio_recovered'])

    def test_one_incident_survives_reading_and_restart(self):
        self.observe(True, 100)
        self.observe(True, 115)
        for now in range(116, 130):
            self.observe(True, now)
        self.assertEqual(self.store.snapshot()['unread'], 1)
        self.store.read()
        restored = Notifications(self.path)
        self.assertEqual(len(restored.snapshot()['active']), 1)
        self.assertEqual(restored.snapshot()['unread'], 0)
        restored.observe('mqtt', False, '', '', 'warning', '#/red', 160, 'MQTT recuperado')
        self.assertEqual(restored.snapshot()['active'], [])
        self.assertEqual(restored.snapshot()['events'][0]['duration_s'], 45)

    def test_clear_read_is_persistent_and_preserves_monitoring_and_recovery(self):
        now = time.time()
        self.observe(True, now - 20)
        self.observe(True, now - 5)
        for index in range(60):
            self.store.event(str(index), 'Mensaje', '', 'info', '#/red', now)
        self.store.available_updates([{'component': 'nodes', 'available': '0.1.0', 'newer': True}])
        self.store.read(software_updates=True)
        fresh = self.store.event('new', 'Nuevo', '', 'info', '#/red', now + 1)
        self.store.clear_read()
        restored = Notifications(self.path)
        view = restored.snapshot()
        self.assertEqual([item['id'] for item in view['events']], [fresh['id']])
        self.assertTrue(view['inbox_revision'])
        self.assertEqual(view['unread'], 1)
        self.assertEqual(len(view['active']), 1)
        self.assertEqual(restored.snapshot(software_updates=True)['event_count'], 2)
        self.assertEqual(len(restored.data['events']), 63)
        restored.clear_read()
        self.assertEqual(restored.snapshot()['inbox_revision'], view['inbox_revision'])
        restored.observe('mqtt', True, 'Fallo', '', 'warning', '#/red', now + 2)
        self.assertEqual(restored.snapshot()['event_count'], 1)
        restored.observe('mqtt', False, '', '', 'warning', '#/red', now + 3, 'MQTT recuperado')
        self.assertEqual(restored.snapshot()['unread'], 2)
        self.assertEqual(restored.snapshot()['active'], [])

    def test_clear_read_keeps_inbox_if_storage_fails(self):
        self.store.event('test', 'Aviso', '', 'info', '#/red', time.time())
        self.store.read()
        with patch('supervision.os.replace', side_effect=OSError), self.assertRaises(OSError):
            self.store.clear_read()
        self.assertTrue(self.store.snapshot()['storage_error'])
        self.assertEqual(self.store.snapshot()['event_count'], 1)
        self.assertEqual(Notifications(self.path).snapshot()['event_count'], 1)
        self.store.clear_read()
        self.assertEqual(Notifications(self.path).snapshot()['event_count'], 0)

    def test_disk_notification_preserves_message_and_recovery_does_not_repeat_the_fault(self):
        now = time.time()
        for timestamp, percent in ((now - 40, 94), (now - 5, 94), (now, 51)):
            self.store.disk('disk.cloud', dict(current=True, checked_at=timestamp, percent=percent, free=1024**3), '#/red', timestamp)
        self.store.save(now)
        resolved, opened = Notifications(self.path).snapshot()['events']
        self.assertIn('Servidor', opened['title'])
        self.assertEqual(opened['title_message']['code'], 'serverSpace')
        self.assertEqual(opened['detail_message']['values']['used'], 94)
        self.assertEqual(resolved['detail_message']['code'], 'resolvedDetail')
        self.assertNotIn('94', resolved['detail'])
        self.assertEqual(opened['episode'], resolved['episode'])

    def test_duplicate_identity_notification_survives_reading_until_resolution(self):
        import identity
        buf=GatewayBuffer(str(Path(self.tmp.name)/'state.db')); self.addCleanup(buf.close)
        identity.observe(buf.conn,1,'010101010101',1)
        identity.observe(buf.conn,1,'020202020202',1); buf.conn.commit()
        snapshot={'state':{'service_online':True,'lora_link':True,'nodes':[]}}
        self.store.update({}, {}, snapshot, buf.conn,100)
        self.assertEqual(self.store.snapshot()['active'][0]['severity'],'critical')
        self.store.read()
        restored=Notifications(self.path)
        restored.update({}, {}, snapshot, buf.conn,110)
        self.assertEqual(len(restored.snapshot()['active']),1)
        self.assertEqual(restored.snapshot()['unread'],0)
        with self.assertLogs('modulinkr.web.supervision', level='INFO') as events:
            buf.conn.execute('ALTER TABLE identity_incidents RENAME TO incidents_offline')
            for now in (111, 112):
                restored.update({}, {}, snapshot, buf.conn, now)
                self.assertEqual(len(restored.snapshot()['active']), 1)
            buf.conn.execute('ALTER TABLE incidents_offline RENAME TO identity_incidents')
            restored.update({}, {}, snapshot, buf.conn, 113)
        self.assertEqual(len(events.output), 2)
        self.assertIn('identity_incidents.read_failed', events.output[0])
        self.assertIn('identity_incidents.recovered', events.output[1])
        buf.conn.execute("UPDATE identity_incidents SET active=0 WHERE kind='node_conflict'");buf.conn.commit()
        restored.update({}, {}, snapshot, buf.conn,120)
        self.assertEqual(restored.snapshot()['active'],[])
        self.assertEqual(restored.snapshot()['events'][0]['kind'],'resolved')

    def test_unknown_does_not_recover_and_cancels_unconfirmed_failure(self):
        self.observe(True, 100)
        self.observe(None, 110)
        self.observe(True, 115)
        self.assertFalse(self.store.snapshot()['active'])
        self.observe(True, 130)
        self.observe(None, 140)
        self.assertEqual(len(self.store.snapshot()['active']), 1)

    def test_development_identity_notices_are_retired_without_hiding_real_conflicts(self):
        for key in ('identity.legacy_pending.0','identity.unverified.1','identity.node_conflict.2'):
            self.store.observe(key,True,'Incidencia','Detalle','critical','#/red',100)
        self.store.save(100)
        restored=Notifications(self.path)
        restored.update({}, {}, now=110)
        self.assertEqual([entry['key'] for entry in restored.snapshot()['active']],['identity.node_conflict.2'])
        self.assertEqual([entry['key'] for entry in restored.snapshot()['events']],['identity.node_conflict.2'])
        self.assertEqual(restored.snapshot()['unread'],1)
        self.assertEqual(len(Notifications(self.path).snapshot()['events']),1)

    def test_disk_hysteresis_and_stale_measurement(self):
        def disk(percent, at):
            self.store.disk('disk.gateway', dict(percent=percent,free=100,checked_at=at), '#/red', at)
        disk(81,100); disk(81,130)
        self.assertEqual(self.store.snapshot()['active'][0]['severity'], 'warning')
        disk(79,135)
        self.assertEqual(len(self.store.snapshot()['active']),1)
        disk(91,140)
        self.assertEqual(self.store.snapshot()['active'][0]['severity'], 'warning')
        disk(91,170)
        self.assertEqual(self.store.snapshot()['active'][0]['severity'], 'critical')
        disk(87,175)
        self.assertEqual(self.store.snapshot()['active'][0]['severity'], 'critical')
        self.store.disk('disk.gateway',dict(percent=20,free=100,checked_at=100),'#/red',250)
        self.assertEqual(len(self.store.snapshot()['active']),1)
        disk(74,260)
        self.assertFalse(self.store.snapshot()['active'])

    def test_mqtt_outage_does_not_generate_node_outage_cascade(self):
        snapshot=dict(state=dict(service_online=True,lora_link=True,mqtt_enabled=True,mqtt_connected=False,
                                nodes=[dict(origin=i,delivery_online=False,lora_route_online=False) for i in range(1,5)]))
        for now in (100,120,140): self.store.network(snapshot,now)
        self.assertEqual([e['key'] for e in self.store.snapshot()['active']], ['gateway.mqtt'])

    def test_old_lora_capture_does_not_resolve_cellular_fallback(self):
        node=dict(origin=2,lora_route_online=False,delivery_online=True,
                  observed_routes=[dict(source='nbiot',until=1000,captured_ts=99)])
        snapshot=dict(state=dict(service_online=True,lora_link=True,mqtt_enabled=True,mqtt_connected=True,nodes=[node]))
        self.store.network(snapshot,100)
        node['lora_route_online']=True
        node['observed_routes']=[dict(source='lora',until=1000,captured_ts=90)]
        self.store.network(snapshot,110)
        self.assertIn('node.2.route', self.store.data['active'])
        node['observed_routes'][0]['captured_ts']=111
        self.store.network(snapshot,112)
        self.assertNotIn('node.2.route', self.store.data['active'])

    def test_firmware_window_suppresses_node_notifications(self):
        snapshot=dict(state=dict(service_online=True,lora_link=True,mqtt_enabled=True,mqtt_connected=True,
                                nodes=[dict(origin=1,fw_session='sending',delivery_online=False)]))
        self.store.network(snapshot,100); self.store.network(snapshot,120)
        self.assertFalse(self.store.snapshot()['active'])

    def test_history_paging_and_disk_failure_keep_current_alerts(self):
        for i in range(70): self.store.event(str(i),'Aviso','Detalle','warning','#/red',100+i)
        self.assertEqual(len(self.store.snapshot()['events']),50)
        self.assertEqual(self.store.snapshot(50)['events'][0]['key'],'19')
        with patch('supervision.os.replace',side_effect=OSError()): self.store.save(180)
        self.assertTrue(self.store.snapshot()['storage_error'])
        self.assertEqual(self.store.snapshot()['unread'],70)

    def test_full_published_buffer_is_not_an_alert(self):
        local=dict(buffer=dict(total=1000,pending=0,capacity=1000,dropped=0))
        self.store.update(local,{},dict(state=dict(service_online=True,lora_link=True,mqtt_enabled=False,nodes=[])),now=100)
        self.assertFalse(self.store.snapshot()['active'])

    def test_delivery_change_with_lora_still_valid_is_information(self):
        node=dict(origin=2,lora_route_online=True,delivery_online=True,
                  observed_routes=[dict(source='lora',until=1000,captured_ts=90)])
        snapshot=dict(state=dict(service_online=True,lora_link=True,mqtt_enabled=True,mqtt_connected=True,nodes=[node]))
        self.store.network(snapshot,100)
        node['observed_routes']=[dict(source='nbiot',until=1000,captured_ts=105)]
        self.store.network(snapshot,110)
        self.assertEqual(self.store.snapshot()['events'][0]['severity'],'info')
        self.assertNotIn('node.2.route',self.store.data['active'])
        node['observed_routes']=[dict(source='lora',until=1000,captured_ts=115)]
        self.store.network(snapshot,120)
        self.assertEqual(self.store.snapshot()['events'][0]['severity'],'recovery')

    def test_no_new_file_write_for_unchanged_poll(self):
        self.observe(True,100);self.observe(True,115);self.store.save(115)
        with patch('supervision.os.replace') as replace:
            self.observe(True,116);self.store.save(116)
        replace.assert_not_called()

    def test_drop_counter_creates_a_critical_event_once(self):
        local=dict(buffer=dict(total=1000,pending=3,capacity=1000,dropped=0))
        snapshot=dict(state=dict(service_online=True,lora_link=True,mqtt_enabled=False,nodes=[]))
        self.store.update(local,{},snapshot,now=100)
        local['buffer']['dropped']=2
        self.store.update(local,{},snapshot,now=110)
        self.store.update(local,{},snapshot,now=120)
        self.assertEqual(len(self.store.snapshot()['events']),1)
        self.assertEqual(self.store.snapshot()['events'][0]['severity'],'critical')


class CapacityTests(unittest.TestCase):
    def test_application_lifecycle_without_legacy_event_api(self):
        import importlib
        import fastapi
        from fastapi.testclient import TestClient
        import web_service
        with patch.object(fastapi.FastAPI, 'add_event_handler', create=True,
                          side_effect=AttributeError('API ausente')):
            importlib.reload(web_service)
            with patch.object(systemapi.supervisor, 'start') as start, \
                    patch.object(systemapi.supervisor, 'close') as close, \
                    patch.object(web_service, 'IDENTITY', None), \
                    patch.object(web_service.gui_v2, 'index_path', return_value=None):
                with TestClient(web_service.app) as client:
                    start.assert_called_once()
                    close.assert_not_called()
                    response = client.get('/login', follow_redirects=False)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()['detail'], 'identity_gui_build_required')
                close.assert_called_once()

    def test_supervisor_closes_when_lifespan_exits_with_error(self):
        import asyncio
        import web_service
        async def run():
            async with web_service.lifespan(web_service.app):
                raise RuntimeError('fallo de prueba')
        with patch.object(systemapi.supervisor, 'start') as start, \
                patch.object(systemapi.supervisor, 'close') as close:
            with self.assertRaisesRegex(RuntimeError, 'fallo de prueba'):
                asyncio.run(run())
            start.assert_called_once()
            close.assert_called_once()

    def test_api_is_authenticated_and_reading_does_not_resolve(self):
        from fastapi.testclient import TestClient
        import web_service
        client=TestClient(web_service.app, base_url='https://gateway.example')
        self.addCleanup(client.close)
        from identity_fixture import manager
        current = manager()
        self.addCleanup(current.close)
        with patch.object(web_service,'IDENTITY',current):
            self.assertEqual(client.get('/api/sistema/estado').status_code,401)
            route = '/api/sistema/notificaciones/clear-read'
            headers = {'X-Modulinkr-Notifications': '1', 'origin': 'https://gateway.example'}
            self.assertEqual(client.post(route, json={'confirm': True}, headers=headers).status_code, 401)
            self.assertEqual(client.post('/api/sistema/notificaciones/leidas',json={},headers={'origin':'https://gateway.example'}).status_code,401)
        with tempfile.TemporaryDirectory() as directory:
            store=Notifications(Path(directory)/'notify.json')
            store.observe('mqtt',True,'Fallo','Detalle','warning','#/red',100)
            with patch.object(systemapi.supervisor,'store',store),patch.dict(web_service.app.dependency_overrides,{web_service.require_auth:lambda:None}):
                self.assertEqual(client.post('/api/sistema/notificaciones/leidas',json={}).status_code,403)
                response=client.post('/api/sistema/notificaciones/leidas',json={},headers={'X-Modulinkr-Notifications':'1'})
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.json()['unread'],0)
                self.assertEqual(len(response.json()['active']),1)
                self.assertEqual(client.post('/api/sistema/notificaciones/leidas',json=[],headers={'X-Modulinkr-Notifications':'1'}).status_code,400)
                self.assertEqual(client.post(route, json={'confirm': True}).status_code, 403)
                for payload in ({}, {'confirm': 1}, {'confirm': True, 'all': True}):
                    self.assertEqual(client.post(route, json=payload, headers=headers).status_code, 400)
                with patch.object(store, 'clear_read', side_effect=OSError):
                    self.assertEqual(client.post(route, json={'confirm': True}, headers=headers).status_code, 503)
                cleared = client.post(route, json={'confirm': True}, headers=headers)
                self.assertEqual(cleared.status_code, 200)
                self.assertEqual(cleared.json()['events'], [])
                self.assertEqual(len(cleared.json()['active']), 1)

    def test_cloud_queries_are_independent_of_mqtt(self):
        payload=dict(connected=True,current=True,size=100,monitor_status='current',
                     disk=dict(checked_at=120,percent=20),consumer=dict(checked_at=120,last_saved=119))
        with patch.object(systemapi.cloud_runtime,'settings',return_value=Mock(url='https://api.example.test')), \
                patch.object(systemapi.cloud_runtime,'identity_status',return_value={'state':'valid'}), \
                patch.object(systemapi.cloud_runtime,'connection_id',return_value='target'), \
                patch.object(systemapi.cloud_runtime,'request',return_value=payload) as request, \
                patch.object(systemapi,'confirm_from_cloud') as confirm:
            data=systemapi.cloud_status(150)
        self.assertTrue(data['connected'])
        self.assertEqual(data['size'],100)
        self.assertEqual(data['consumer']['last_saved'],119)
        self.assertEqual(request.call_args.args,('GET','system/status'))
        self.assertEqual(request.call_args.kwargs['timeout'],8)
        confirm.assert_called_once()

    def test_cloud_read_failure_does_not_claim_disconnection(self):
        with patch.object(systemapi.cloud_runtime,'settings',return_value=Mock(url='https://api.example.test')), \
                patch.object(systemapi.cloud_runtime,'identity_status',return_value={'state':'valid'}), \
                patch.object(systemapi.cloud_runtime,'connection_id',return_value='target'), \
                patch.object(systemapi.cloud_runtime,'request',return_value=dict(connected=True,current=False,error_code='system_status_incomplete')), \
                patch.object(systemapi,'confirm_from_cloud'):
            data=systemapi.cloud_status(150)
        self.assertTrue(data['connected'])
        self.assertFalse(data['current'])
        self.assertIsNone(data['size'])
        self.assertEqual(data['error'],'system_status_incomplete')

    def test_cloud_connection_failure_has_no_fake_zero_values(self):
        with patch.object(systemapi.cloud_runtime,'settings',return_value=Mock(url='https://api.example.test')), \
                patch.object(systemapi.cloud_runtime,'identity_status',return_value={'state':'valid'}), \
                patch.object(systemapi.cloud_runtime,'connection_id',return_value='target'), \
                patch.object(systemapi.cloud_runtime,'request',side_effect=systemapi.CloudError('api_unavailable')):
            data=systemapi.cloud_status(150)
        self.assertFalse(data['connected'])
        self.assertIsNone(data['disk'])
        self.assertIsNone(data['size'])

    def test_bacnet_uses_current_revision_without_affecting_other_services(self):
        import bacnet_points
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'buffer.db'
        buffer = GatewayBuffer(str(path))
        self.addCleanup(buffer.close)
        self.enterContext(patch.object(systemapi.netstatus, 'DB_PATH', str(path)))
        self.enterContext(patch.object(systemapi.netstatus, 'gateway_link_state', return_value={'service_online': True}))

        def observed(now):
            data = systemapi.local_status(now)
            self.assertTrue(data['current'])
            self.assertTrue(data['services']['communications'])
            self.assertEqual(data['buffer']['total'], 0)
            return data['services']['bacnet']

        self.assertEqual(observed(100), 'disabled')
        conn = buffer.conn
        for sql in bacnet_points.SCHEMA:
            conn.execute(sql)
        conn.execute('INSERT INTO bacnet_config VALUES(1,2,?,100)', (json.dumps({'enabled': True}),))
        conn.execute("INSERT INTO bacnet_runtime VALUES(1,1,'active','[]',NULL,100)")
        conn.commit()
        self.assertEqual(observed(100), 'unknown')
        conn.execute('UPDATE bacnet_runtime SET revision=2')
        conn.commit()
        self.assertEqual(observed(105), 'up')
        self.assertEqual(observed(146), 'unknown')
        conn.execute("UPDATE bacnet_runtime SET state='unavailable', reason='bacnet_no_lan'")
        conn.commit()
        self.assertEqual(observed(110), 'down')
        conn.execute("UPDATE bacnet_config SET settings='{}'")
        conn.commit()
        self.assertEqual(observed(111), 'disabled')
        conn.execute("UPDATE bacnet_config SET settings='invalid'")
        conn.commit()
        self.assertEqual(observed(112), 'unknown')

    def test_real_fifo_counts_only_unpublished_losses(self):
        with tempfile.TemporaryDirectory() as directory:
            buf=GatewayBuffer(str(Path(directory)/'buffer.db'),max_entries=2)
            self.addCleanup(buf.close)
            for seq in range(3):
                buf.accept(dict(origin_id=1,ts=100+seq,seq=seq,schema_version='3.0',
                                frame_type=1,hop_src=1,ttl=4,payload=b'',reads=[1]),0,0)
            self.assertEqual(buf.conn.execute('SELECT dropped FROM buffer_runtime').fetchone()[0],1)
            buf.conn.execute('UPDATE buffer SET published=1');buf.conn.commit()
            buf.accept(dict(origin_id=1,ts=200,seq=4,schema_version='3.0',frame_type=1,hop_src=1,ttl=4,payload=b'',reads=[1]),0,0)
            self.assertEqual(buf.conn.execute('SELECT dropped FROM buffer_runtime').fetchone()[0],1)
            with patch.object(systemapi.netstatus,'DB_PATH',str(Path(directory)/'buffer.db')):
                data=systemapi.local_status(1000)
            self.assertTrue(data['current'])
            self.assertEqual(data['buffer']['capacity'],2)
            self.assertEqual(data['buffer']['pending'],1)

    def test_stale_cloud_metrics_never_look_current(self):
        values=dict(current=True,connected=True,checked_at=100,disk=dict(checked_at=100),consumer=dict(checked_at=100))
        actual=systemapi.Supervision.live(values,200)
        self.assertFalse(actual['current'])
        self.assertIsNone(actual['connected'])
        self.assertFalse(actual['disk']['current'])
        self.assertFalse(actual['consumer_current'])

    def test_missing_local_database_does_not_report_an_empty_buffer(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(systemapi.netstatus,'DB_PATH',str(Path(directory)/'missing.db')):
            data=systemapi.local_status(1000)
        self.assertFalse(data['current'])
        self.assertIsNone(data['buffer'])
        self.assertIsNotNone(data['disk'])



class ResourceSnapshotTests(unittest.TestCase):
    def test_refresh_publishes_resources_atomically_even_if_persistence_fails(self):
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as directory, patch.dict(systemapi.os.environ, {'MODULINKR_NOTIFICATIONS':str(Path(directory)/'notifications.json')}):
            supervisor=systemapi.Supervision()
            supervisor.local={'current':True,'checked_at':100,'resources':{'cpu_pct':10,'measured_at':100}}
            supervisor.observations=Mock()
            supervisor.observations.sample.return_value={'cpu_pct':20,'measured_at':102}
            during=[]
            def record(*args):
                during.append(supervisor.snapshot()['local']['resources']['cpu_pct'])
                raise sqlite3.OperationalError('base de prueba bloqueada')
            supervisor.observations.record.side_effect=record
            supervisor.store.update=Mock()
            supervisor.events=Mock()
            supervisor.firmware_observed_at=time.monotonic()
            supervisor.stop=Mock()
            supervisor.stop.is_set.side_effect=[False,True]
            with patch.object(systemapi,'local_status',return_value={'current':True,'checked_at':102}), patch.object(systemapi.time,'time',return_value=102), patch.object(systemapi.netstatus,'snapshot',return_value=None), patch.object(systemapi.netstatus,'_conn',return_value=MagicMock()):
                with self.assertLogs(systemapi.LOG, 'WARNING') as logs:
                    supervisor.local_loop()
            self.assertEqual([row.getMessage() for row in logs.records], ['event=supervision.observations_failed'])
            supervisor.events.record.assert_called_once()
            supervisor.events.maintenance.assert_called_once()
            self.assertEqual(during,[10])
            self.assertEqual(supervisor.snapshot()['local']['resources']['cpu_pct'],20)

if __name__=='__main__': unittest.main()
