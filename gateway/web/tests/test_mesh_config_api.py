"""Selección automática de rutas y persistencia del permiso de radio."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
from threading import Barrier
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

WEB=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(WEB),str(WEB.parent/'service')]
from buffer import GatewayBuffer
import identity
import identityapi
import node_contract
from node_configuration_fixture import encode, example
from fastapi import FastAPI
from fastapi.testclient import TestClient
spec=importlib.util.spec_from_file_location('mesh_ota_api',WEB/'otaapi.py')
api=importlib.util.module_from_spec(spec);spec.loader.exec_module(api)

class MeshApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'buffer.db')
        self.buf=GatewayBuffer(self.path);self.addCleanup(self.buf.close)
        for origin in (1,3,255):identity.observe(self.buf.conn,origin,f'{origin:012x}',1)
        self.buf.conn.commit()
        app=FastAPI();app.include_router(api.mesh_router);app.include_router(api.router)
        self.client=TestClient(app)
        p=patch.object(api,'DB_PATH',self.path);p.start();self.addCleanup(p.stop)
        self.enterContext(patch.object(identityapi.netstatus, 'DB_PATH', self.path))

    def test_window_duration_and_node_number_reject_booleans(self):
        for endpoint, body in (("silencio", {"duracion_s": True}), ("leer", {"origin": True})):
            with self.subTest(endpoint=endpoint):
                response = self.client.post("/api/config/lora/" + endpoint, json=body)
                self.assertEqual(response.status_code, 400)
        for table in ("quiet_req", "node_probe", "config_read"):
            self.assertEqual(self.buf.conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0)

    def test_one_window_per_network_and_elapsed_time_stops_at_completion(self):
        gate = Barrier(6)

        def schedule(_):
            gate.wait()
            return self.client.post("/api/config/lora/silencio", json={"duracion_s": 12})

        with ThreadPoolExecutor(max_workers=gate.parties) as pool:
            responses = list(pool.map(schedule, range(gate.parties)))
        self.assertCountEqual([row.status_code for row in responses], [200] + [409] * (gate.parties - 1))
        identifiers = {row.json()["id"] for row in responses}
        self.assertEqual(len(identifiers), 1)
        identifier = identifiers.pop()
        with self.buf.conn as db:
            db.execute("UPDATE quiet_req SET state='done', created_ts=100, updated_ts=132 WHERE id=?", (identifier,))
        result = self.client.get("/api/config/lora/silencio/estado", params={"id": identifier})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["elapsed_s"], 32)
        next_request = self.client.post("/api/config/lora/silencio", json={"duracion_s": 2})
        self.assertEqual(next_request.status_code, 200)
        self.assertNotEqual(next_request.json()["id"], identifier)

    def test_entire_channel_must_fit_the_region_for_usb_and_mesh(self):
        config = example()
        radio = config['transport']['lora']
        for region, low, high in (('EU868', 863, 870), ('US915', 902, 928),
                                  ('CN470', 470, 510), ('AS923', 920, 925)):
            for width in (125, 250, 500):
                half = width * 500
                for center, step in ((low * 1_000_000 + half, -1), (high * 1_000_000 - half, 1)):
                    for usb in (False, True):
                        with self.subTest(region=region, width=width, center=center, usb=usb):
                            radio.update(region=region, frequency_hz=center, bw_khz=width)
                            node_contract.validate(config, usb=usb)
                            radio.update(frequency_hz=center + step)
                            with self.assertRaisesRegex(ValueError, 'node_configuration_invalid'):
                                node_contract.validate(config, usb=usb)

    def test_invalid_inputs_never_reserve_an_id_or_probe_the_node(self):
        def malformed():
            for field, value in (('region', 'XX000'), ('region', 'US915'), ('frequency_hz', 869937501),
                                 ('sf', 263), ('bw_khz', 65661), ('ack_enabled', 'false'),
                                 ('send_interval_ms', 2**32), ('max_retries', True)):
                config = example()
                config['transport']['lora'][field] = value
                yield field, config
            for field, value in (('inter_read_ms', 5001), ('inter_read_ms', ''), ('slave_id', 248),
                                 ('name', 'é' * 8 + 'a')):
                config = example()
                config['modbus']['devices'][0][field] = value
                yield field, config
            for field, value in (('address', 65536), ('address', False), ('address', 0.1), ('count', 0),
                                 ('count', 2), ('id', 'hum'), ('name', ''), ('unit', 'é' * 5)):
                config = example()
                config['modbus']['devices'][0]['reads'][0][field] = value
                yield field, config
            for ident in ('x', 'OUT', 'x-', 'ab\n'):
                config = example()
                config['modbus']['devices'][0]['writes'] = [
                    dict(id=ident, name='Salida', address=1, function='write_single_register', type='uint16')]
                yield 'write_id', config
            config = example()
            device = config['modbus']['devices'][0]
            del device['reads'][0]['address']
            yield 'missing_address', config
            for case, change in (
                    ('class', lambda value: value['node'].update({'class': 'Z'})),
                    ('debug', lambda value: value['modbus'].update(debug=True)),
                    ('addressing', lambda value: value['modbus']['devices'][0].update(addressing={})),
                    ('removed_interval', lambda value: value['modbus']['devices'][0].update(poll_interval_ms=500)),
                    ('invalid_location', lambda value: value['node'].update(location={'source':'modbus'}))):
                config = example()
                change(config)
                yield case, config
            for ui in (dict(step=0), dict(confirm='false'), dict(read_ids=['unknown']), dict(description='é'*161)):
                config = example()
                device = config['modbus']['devices'][0]
                device['writes'] = [dict(device['reads'][0], id='wt', function='write_single_register', ui=ui)]
                yield 'invalid_ui', config
            for kind in ('duplicate_device', 'duplicate_read', 'nine_reads', 'five_writes'):
                config = example()
                devices = config['modbus']['devices']
                device = devices[0]
                op = device['reads'][0]
                if kind == 'five_writes':
                    device['writes'] = [dict(op, id=f'w{i}', function='write_single_register') for i in range(5)]
                elif kind == 'nine_reads':
                    devices.append(dict(device, slave_id=2, reads=[dict(op, id=f'r{i}') for i in range(7)]))
                else:
                    devices.append(dict(device, slave_id=1 if kind == 'duplicate_device' else 2,
                                        reads=[] if kind == 'duplicate_device' else [op]))
                yield kind, config

        with patch.object(identity, 'check_assignment') as reservation, patch.object(api, '_mesh_route') as route, \
                patch.object(api, '_probe_node_availability') as probe:
            for case, config in malformed():
                with self.subTest(case=case):
                    text = encode(config)
                    with self.assertRaises(identityapi.HTTPException) as error:
                        identityapi.prepare(text, '000000000001')
                    self.assertEqual(error.exception.status_code, 400)
                    for path in ('mesh', 'lora'):
                        response = self.client.post(f'/api/config/{path}/enviar', json=dict(origin=1, config=text))
                        self.assertEqual(response.status_code, 400)
            route.assert_not_called()
            probe.assert_not_called()
            reservation.assert_not_called()
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM config_push').fetchone()[0], 0)

    def test_final_wire_size_includes_deployment_without_counting_indentation(self):
        deployment = '0000000000ff'
        for limit in (4096, 16384):
            for excess in (1, 0):
                config = example(deployment_id=deployment)
                device = config['modbus']['devices'][0]
                device.update(name='é'*8, inter_read_ms=5000)
                device['reads'][0]['address'] = 65535
                if limit == 4096:
                    del config['transport']['lora']['security']['key']
                expected = encode(config, limit + excess)
                del config['node']['deployment_id']
                raw = json.dumps(config, indent=2)
                if limit == 16384:
                    if excess:
                        with self.assertRaises(identityapi.HTTPException):
                            identityapi.prepare(raw, '000000000001')
                    else:
                        self.assertEqual(identityapi.prepare(raw, '000000000001'), expected)
                else:
                    with patch.object(api, '_mesh_route', return_value=('nbiot', [3,1], 3)) as route:
                        response = self.client.post('/api/config/mesh/enviar', json=dict(origin=1, config=raw))
                    if excess:
                        self.assertEqual(response.status_code, 400)
                        route.assert_not_called()
                    else:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(self.buf.conn.execute('SELECT config FROM config_push').fetchone()[0], expected)

    def test_supernode_custody_limit_is_independent_of_relay_permission(self):
        config = example()
        config['node']['type'] = 'super_node'
        config['transport']['mqtt'] = dict(host='broker.example', port=8883, tls=True, authentication='client_certificate')
        for enabled in (True, False):
            for limit in (0, 1, 128, 129, True, 1.5):
                config['transport']['nbiot'] = dict(apn='example', relay_enabled=enabled, relay_queue_max=limit)
                for usb in (True, False):
                    if type(limit) is int and limit in (1, 128):
                        node_contract.validate(config, usb=usb)
                    else:
                        with self.assertRaises(ValueError):
                            node_contract.validate(config, usb=usb)
        config['transport']['nbiot'] = dict(apn='example', relay_enabled=False, relay_queue_max=1,
                                            apn_user='á'*8, apn_pass='', debug=True)
        node_contract.validate(config, usb=True)
        for field, value in (('apn_user', 'á'*9), ('apn_pass', 'x'*17), ('debug', 1), ('mqtt_broker','host')):
            with self.subTest(field=field), patch.dict(config['transport']['nbiot'], {field: value}):
                with self.assertRaises(ValueError):
                    node_contract.validate(config, usb=True)

    def test_only_absent_or_empty_deployment_is_completed_by_the_gateway(self):
        for value in (None, '', '000000000000', 'AABBCCDDEEFF', '12'):
            config = example()
            config['node']['deployment_id'] = value
            if value == '':
                prepared = identityapi.prepare(encode(config), '000000000001')
                self.assertEqual(json.loads(prepared)['node']['deployment_id'], '0000000000ff')
            else:
                with self.assertRaises(identityapi.HTTPException):
                    identityapi.prepare(encode(config), '000000000001')
                with self.assertRaises(ValueError):
                    node_contract.validate(config, usb=False)

    def test_examples_are_valid_with_private_fields_present_only_on_usb(self):
        examples = WEB.parents[1] / 'nodo/configs'
        for path in examples.glob('*.json'):
            config = json.loads(path.read_text())
            if config.get('schema_version') != '3.8':
                continue
            with self.subTest(path=path.name):
                security = config['transport']['lora'].get('security', {})
                security.pop('key', None)
                node_contract.validate(config, usb=False)
                if security.get('enabled'):
                    with self.assertRaises(ValueError):
                        node_contract.validate(config, usb=True)
                    security['key'] = 'a5' * 16
                node_contract.validate(config, usb=True)

    def test_estimate_reloads_radio_after_a_failed_read(self):
        profiles = [{'sf': 7, 'bw_khz': 125}, OSError('private'), {'sf': 12, 'bw_khz': 125}]
        with patch('configapi.red_params', side_effect=profiles):
            self.assertAlmostEqual(api._toa_ms(224), 353.536)
            with self.assertLogs(api.LOG, level='WARNING') as events:
                self.assertIsNone(api._toa_ms(224))
            self.assertNotIn('private', str(events.output))
            self.assertAlmostEqual(api._toa_ms(224), 8036.352)

    def test_cellular_config_queues_without_lora_probe(self):
        with patch.object(api,'_mesh_route',return_value=('nbiot',[3,1],3)),patch.object(api,'_probe_node_availability',side_effect=AssertionError('No debe sondear LoRa')):
            response=self.client.post('/api/config/mesh/enviar',json=dict(origin=1,config=encode(example())))
        self.assertEqual(response.status_code,200,response.text)
        row=self.buf.conn.execute('SELECT transport,route_json,publisher FROM config_push').fetchone()
        self.assertEqual((row[0],json.loads(row[1]),row[2]),('nbiot',[3,1],3))
    def test_configuration_result_is_scoped_durable_and_safe_to_retry(self):
        from supervision import Notifications
        db = self.buf.conn
        body = dict(origin=1, config=encode(example()), request_id='a' * 32)
        with patch.object(api, '_mesh_route', return_value=('nbiot',[3,1],3)) as route:
            first = self.client.post('/api/config/mesh/enviar', json=body).json()
            job = first['id']
            self.assertEqual(self.client.post('/api/config/mesh/enviar', json=body).json()['id'], job)
            self.assertEqual(route.call_count, 1)
        path = '/api/config/lora/estado?id=' + str(job)
        self.assertEqual(self.client.get(path).json()['outcome'], 'pending')
        store = Notifications(Path(self.tmp.name) / 'notifications.json')
        for state, detail, outcome in [('done', 'saved', 'transferring'),
                ('failed', 'timeout', 'unconfirmed'), ('failed', 'fallo de escritura: usb_config_backup_pending', 'rejected'),
                ('done', None, 'applied')]:
            with db:
                db.execute('UPDATE config_push SET state=?,detail=?,updated_ts=? WHERE id=?', (state,detail,time.time(),job))
                db.execute('UPDATE node_remote_backup_work SET state=?,effective_hash=? WHERE push_id=?',
                           ('ack_pending' if outcome == 'applied' else 'waiting', b'a'*32 if outcome == 'applied' else None, job))
            result = self.client.get(path).json()
            self.assertEqual(result['outcome'], outcome)
            self.assertEqual(result['transport'], 'nbiot')
            self.assertEqual(self.client.get('/api/config/lora/ultima?origin=1').json()['envio']['id'], job)
            if outcome == 'rejected':
                self.assertEqual(result['code'], 'usb_config_backup_pending')
            store.operations(db, time.time())
            store.operations(db, time.time())
        self.assertFalse(store.snapshot()['events'])
        self.assertEqual(len(store.snapshot(viewer=('local:test',True))['events']), 3)
        self.assertEqual(db.execute('SELECT count(*) FROM config_push').fetchone()[0], 1)
        with db:
            db.execute('UPDATE identity_bindings SET first_seen=first_seen+1 WHERE origin=1')
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.post('/api/config/mesh/enviar', json=body).status_code, 409)

    def test_original_read_restored_by_id_after_page_close(self):
        body = dict(origin=1, request_id='b' * 32)
        with patch.object(api, '_configuration_route',return_value=('lora',None,None)) as probe:
            job = self.client.post('/api/config/mesh/leer', json=body).json()['id']
            with self.buf.conn as db:
                db.execute("UPDATE config_read SET state='done',updated_ts=?,config=? WHERE id=?",
                           (time.time(), encode(example()), job))
            self.assertEqual(self.client.post('/api/config/mesh/leer',json=body).json()['id'],job)
            self.assertEqual(probe.call_count, 1)
        last = self.client.get('/api/config/lora/ultima?origin=1').json()['lectura']
        self.assertEqual((last['id'], last['transport'], last['outcome']), (job, 'lora', 'received'))
        result = self.client.get('/api/config/lora/leer/estado?id=' + str(job)).json()
        self.assertNotIn('"key"',result['config'])
        self.assertNotIn('apn_pass',result['config'])
        self.assertEqual(result['updated_ts'], last['updated_ts'])

    def test_read_notice_survives_restart_and_requires_both_permissions(self):
        from supervision import Notifications
        path = Path(self.tmp.name) / 'notices.json'
        job = self.queue_lora_read()
        store = Notifications(path)
        store.operations(self.buf.conn, time.time())
        store.save(time.time())
        with self.buf.conn as db:
            db.execute("UPDATE config_read SET state='failed',detail='timeout',updated_ts=? WHERE id=?", (time.time(), job))
        for _ in range(2):
            store = Notifications(path)
            store.operations(self.buf.conn, time.time())
            store.save(time.time())
            self.assertFalse(store.snapshot(viewer=('local:test', False, ['nodes.configure']))['events'])
            viewer = ('local:test', False, ['nodes.configure', 'readings.view'])
            self.assertEqual([item['key'] for item in store.snapshot(viewer=viewer)['events']],
                             [f'configuration.1.read.{job}.lora.unconfirmed.no_response'])
            self.assertNotIn('request_id', store.snapshot(viewer=viewer))
        self.assertEqual(self.buf.conn.execute("SELECT COUNT(*) FROM config_read").fetchone()[0], 1)

    def test_read_progress_exposes_only_confirmed_counts(self):
        request = self.buf.conn.execute(
            "INSERT INTO config_read(origin,created_ts,state,transport) VALUES(1,?,'reading','nbiot')",
            (time.time(),)).lastrowid
        self.buf.conn.commit()
        path = '/api/config/lora/leer/estado?id=' + str(request)
        first = self.client.get(path).json()
        self.assertIsNone(first['received_fragments'])
        self.assertIsNone(first['total_fragments'])
        self.buf.config_read_progress(request, 1, 3)
        progress = self.client.get(path).json()
        self.assertEqual((progress['received_fragments'], progress['total_fragments']), (1, 3))
        self.assertEqual(progress['state'], 'reading')

    def queue_lora_read(self):
        with patch.object(api, '_configuration_route', return_value=('lora', None, None)):
            return self.client.post('/api/config/mesh/leer', json={'origin': 1}).json()['id']

    def test_cancel_wins_after_worker_selected_the_queued_read(self):
        from gateway_service import GatewayService
        read_id = self.queue_lora_read()
        service = GatewayService()
        service.buf = self.buf
        selected = self.buf.config_read_next()
        url = '/api/config/mesh/leer/cancelar'
        for _ in range(2):
            response = self.client.post(url, json={'id': read_id})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'id': read_id, 'state': 'cancelled'})
        with patch('mesh_config.preempt_cellular_backup') as preempt, patch.object(service, '_tx') as tx:
            service.config_read_start(selected['id'], selected['origin'])
            self.assertIsNone(service.cfg_rx)
            preempt.assert_not_called()
            tx.assert_not_called()
        self.assertIsNone(self.buf.config_read_next())
        status = self.client.get('/api/config/lora/leer/estado', params={'id': read_id}).json()
        self.assertEqual((status['state'], status['config']), ('cancelled', None))
        latest = self.client.get('/api/config/lora/ultima', params={'origin': 1}).json()['lectura']
        self.assertFalse(latest['viva'])
        self.assertNotEqual(self.queue_lora_read(), read_id)

    def test_started_read_rejects_cancellation_and_remains_queryable(self):
        from gateway_service import GatewayService
        read_id = self.queue_lora_read()
        service = GatewayService()
        service.buf = self.buf
        service.config_read_tick(time.monotonic())
        self.assertEqual(service.cfg_rx['read_id'], read_id)
        self.buf.config_read_progress(read_id, 1, 3)
        response = self.client.post('/api/config/mesh/leer/cancelar', json={'id': read_id})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['state'], 'reading')
        status = self.client.get('/api/config/lora/leer/estado', params={'id': read_id}).json()
        self.assertEqual((status['state'], status['received_fragments']), ('reading', 1))

    def test_cancel_rejects_wrong_id_transport_migration_and_other_states(self):
        url = '/api/config/mesh/leer/cancelar'
        for invalid in (None, True, 0, -1, 2**63, '1'):
            self.assertEqual(self.client.post(url, json={'id': invalid}).status_code, 400)
        self.assertEqual(self.client.post(url, json={'id': 42}).status_code, 404)
        for state, transport in [('pending', 'nbiot'), ('asking', 'lora'), ('receiving', 'lora'),
                                 ('done', 'lora'), ('failed', 'lora'), ('pending', 'lora')]:
            with self.buf.conn as db:
                read_id = db.execute("INSERT INTO config_read(origin,created_ts,state,transport) VALUES(1,1,?,?)",
                                     (state, transport)).lastrowid
                if state == 'pending' and transport == 'lora':
                    db.execute("INSERT INTO net_migration_reparto(migration_id,origin,read_id) VALUES(1,1,?)",
                               (read_id,))
            response = self.client.post(url, json={'id': read_id})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['state'], state)
            self.assertEqual(db.execute("SELECT state FROM config_read WHERE id=?", (read_id,)).fetchone()[0], state)

    def test_mesh_read_no_route_is_not_queued(self):
        with patch.object(api,'_mesh_route',return_value=(None,None,None)):
            response=self.client.post('/api/config/mesh/leer',json={'origin':1})
        self.assertEqual(response.status_code,409)
        self.assertEqual(response.json()['code'],'mesh_no_route')
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM config_read').fetchone()[0],0)

    def test_missing_catalog_has_an_explicit_message_for_read_and_write(self):
        identity.incident(self.buf.conn,'catalog_missing',1,'pendiente')
        self.buf.conn.commit()
        with patch.object(api,'_mesh_route',return_value=(None,None,None)):
            for action,body in [('leer',{'origin':1}),('enviar',{'origin':1,'config':encode(example())})]:
                response=self.client.post('/api/config/mesh/'+action,json=body)
                self.assertEqual(response.status_code,409)
                self.assertEqual(response.json()['code'],'catalog_pending')
                self.assertIn('catálogo actualizado',response.json()['error'])
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM config_push').fetchone()[0],0)

    def test_cellular_status_distinguishes_sending_from_target_response(self):
        with patch.object(api,'_mesh_route',return_value=('nbiot',[3,1],3)):
            job=self.client.post('/api/config/mesh/enviar',json=dict(origin=1,config=encode(example()))).json()
        url='/api/config/lora/estado?id='+str(job['id'])
        first=self.client.get(url).json()
        self.assertEqual(first['transport'],'nbiot')
        self.assertIsNone(first['last_response_ago_s'])
        self.buf.conn.execute('UPDATE config_push SET updated_ts=? WHERE id=?',(time.time()-3,job['id']))
        self.buf.conn.commit()
        self.assertAlmostEqual(self.client.get(url).json()['last_response_ago_s'],3,delta=1)
    def test_lora_is_preferred_and_cellular_used_when_radio_missing(self):
        with patch.object(api.netstatus,'gateway_link_state',return_value=dict(lora_link=True,mqtt_connected=True)),patch('node_commands.route',return_value=([255,1],255)):
            self.assertEqual(api._mesh_route(1)[0],'lora')
        with patch.object(api.netstatus,'gateway_link_state',return_value=dict(lora_link=False,mqtt_connected=True)),patch('node_commands.route',return_value=([3,1],3)):
            self.assertEqual(api._mesh_route(1),('nbiot',[3,1],3))
    def test_last_config_distinguishes_active_reads_and_never_returns_the_payload(self):
        self.assertEqual(self.client.get('/api/config/lora/ultima?origin=1').json(),
                         {'origin': 1, 'envio': None, 'lectura': None})
        with self.buf.conn as conn:
            conn.execute("INSERT INTO config_read (origin, created_ts, state, config) VALUES (1, 100, 'receiving', '{}')")
        with patch.object(api, '_mesh_route', return_value=('nbiot', [3, 1], 3)):
            for state in ('asking', 'reading', 'receiving', 'pending'):
                with self.subTest(state=state):
                    with self.buf.conn as conn:
                        conn.execute("UPDATE config_read SET state=? WHERE origin=1", (state,))
                    last = self.client.get('/api/config/lora/ultima?origin=1').json()['lectura']
                    self.assertTrue(last['viva'])
                    self.assertNotIn('config', last)
                    self.assertEqual(self.client.post('/api/config/mesh/leer', json={'origin': 1}).status_code, 409)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM config_read').fetchone()[0], 1)
        with self.buf.conn as conn:
            conn.execute("UPDATE config_read SET state='done' WHERE origin=1")
        self.assertFalse(self.client.get('/api/config/lora/ultima?origin=1').json()['lectura']['viva'])

    def test_last_config_unavailable_is_distinct_from_an_idle_node(self):
        with patch.object(api, 'DB_PATH', self.tmp.name):
            self.assertEqual(self.client.get('/api/config/lora/ultima?origin=1').status_code, 503)

    def test_a_pending_read_blocks_a_second_write_to_the_same_node(self):
        with patch.object(api,'_mesh_route',return_value=('nbiot',[3,1],3)):
            read=self.client.post('/api/config/mesh/leer',json={'origin':1})
            self.assertEqual(read.status_code,200)
            write=self.client.post('/api/config/mesh/enviar',json=dict(origin=1,config=encode(example())))
        self.assertEqual(write.status_code,409)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM config_push').fetchone()[0],0)

    def test_remote_config_respects_the_node_reassembly_capacity(self):
        with patch.object(api,'_mesh_route',side_effect=AssertionError('No debe elegir ruta')):
            response=self.client.post('/api/config/mesh/enviar',json=dict(origin=1,config=json.dumps({'node':{'id':1},'padding':'x'*4096})))
        self.assertEqual(response.status_code,400)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM config_push').fetchone()[0],0)

    def test_a_silent_lora_route_falls_back_to_cellular_before_enqueue(self):
        with patch.object(api,'_mesh_route',side_effect=[('lora',None,None),('nbiot',[3,1],3)]),patch.object(api,'_probe_node_availability',return_value=(False,'node_no_response')):
            response=self.client.post('/api/config/mesh/leer',json={'origin':1})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.buf.conn.execute('SELECT transport FROM config_read').fetchone()[0],'nbiot')

    def test_duty_permission_requires_boolean(self):
        for value in ('true',1,None,True):
            response=self.client.post('/api/config/lora/firmware/seleccion',json=dict(origins=[1],allow_duty_override=value))
            self.assertEqual(response.status_code,400)
    def test_radio_permission_defaults_to_disabled_and_survives_restart(self):
        self.buf.conn.execute("INSERT INTO fw_bcast(xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts) VALUES(1,'image','v',1,'00',1,1,'offering',?)",(time.time(),));self.buf.conn.commit()
        self.assertEqual(self.buf.bcast_active()['allow_duty_override'],0)
        self.buf.conn.execute('UPDATE fw_bcast SET allow_duty_override=1');self.buf.conn.commit()
        self.assertEqual(self.buf.bcast_active()['allow_duty_override'],1)
