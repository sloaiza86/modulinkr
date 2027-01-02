"""Administración, entrega y conciliación de las integraciones con almacenes efímeros."""
import asyncio
import json
import os
import shutil
from pathlib import Path
import secrets
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_user_management_api import Manager
from test_smtp_api import HEADERS, ORIGIN

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import integration_api
import integration_commands as worker
from buffer import GatewayBuffer
from cloud_client import CloudClient, CloudError
import identity
import node_commands
from modbus_command import fingerprint
from server.api.external_mqtt import catalog_points, decode_command
from server.api.external_mqtt_store import ExternalStore


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.manager = Manager()
        self.manager.item.access = {'canManage': True}
        app = FastAPI()
        self.wake = app.state.integration_wake = asyncio.Event()
        app.include_router(integration_api.router_for(lambda: self.manager))
        self.browser = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.browser.cookies.set('modulinkr_s', 'synthetic-session')
        self.request = self.enterContext(patch.object(integration_api.cloud_runtime, 'request'))
        self.url = '/api/integrations/mqtt'
        self.status = dict(installed=True, available=True, enabled=False, connected=False, host='server.test', port=8885,
                           server_ca=None, clients=[], points=[])

    def test_delegated_toggle_hides_clients_and_blocks_existing_writers(self):
        self.manager.item.access = dict(canManage=False,permissions=['integrations.mqtt.view','integrations.mqtt.toggle'])
        client = dict(name='Vega', client_id='test',read_points=[],write_points=['x'],created_at=1)
        self.request.return_value = dict(self.status,clients=[client])
        status = self.browser.get(self.url).json()
        self.assertEqual(status['clients'], [])
        self.assertTrue(status['has_writes'])
        self.assertEqual(self.browser.post(self.url+'/settings',headers=HEADERS,json={'enabled':True}).status_code,403)
        self.assertEqual(self.browser.post(self.url+'/clients',headers=HEADERS,json={}).status_code,403)
        self.assertTrue(all(call.args[0]=='GET' for call in self.request.call_args_list))
        self.request.return_value = self.status
        self.assertEqual(self.browser.post(self.url+'/settings',headers=HEADERS,json={'enabled':True}).status_code,200)
        self.assertEqual(self.request.call_args.args[0],'PUT')
        self.manager.item.access['permissions'].extend(['integrations.mqtt.credentials','integrations.mqtt.configure'])
        body = dict(name='Vega',read_points=[],write_points=['a'*32])
        self.assertEqual(self.browser.post(self.url+'/clients',headers=HEADERS,json=body).status_code,403)
        self.assertEqual(self.request.call_args.args[0],'PUT')

    def test_mqtt_preview_is_protected_and_does_not_issue_credentials(self):
        url = self.url + '/preview'
        self.request.return_value = dict(client_id='scada_2', password='hidden')
        body = dict(name='SCADA')
        self.assertEqual(self.browser.post(url, headers=HEADERS, json=body).json(), dict(client_id='scada_2'))
        self.assertEqual(self.request.call_args.args, ('POST', 'external-mqtt/preview'))
        self.assertFalse(self.wake.is_set())
        self.assertEqual(self.browser.post(url, headers=HEADERS, json=dict(body, extra=1)).status_code, 400)
        self.assertEqual(self.browser.post(url, json=body).status_code, 403)
        self.manager.item.access = dict(canManage=False, permissions=['integrations.mqtt.view'])
        self.assertEqual(self.browser.post(url, headers=HEADERS, json=body).status_code, 403)

    def test_restrict_topics_and_examples_to_visible_grants(self):
        read, write = '1' * 32, '2' * 32
        point = dict(key=read, direction='read', origin=1, device_uid='123456789012', node_name='Vega',
                     device=0, device_name='Sensor', entry_id='temp', name='Temperatura', unit='°C')
        topics = {read: dict(data='scada/data/vega/temp', password='hidden'),
                  write: dict(set='scada/set/vega/bomba', result='scada/result/vega/bomba')}
        client = dict(name='SCADA', client_id='scada', read_points=[read], write_points=[write], created_at=1,
                      filters=dict(data='scada/data/#', result='scada/result/#'), topics=topics, reference='hidden')
        status = dict(self.status, clients=[client], points=[point, dict(point, key=write, direction='write',
                                                                        example_value=True, definition='hidden')])
        self.request.return_value = dict(status=status, client_id='scada', password='once')
        grant = dict(name='SCADA', read_points=[read], write_points=[write], expected_client_id='scada')
        created = self.browser.post(self.url + '/clients', headers=HEADERS, json=grant)
        self.assertNotIn('hidden', created.text)
        self.assertTrue(created.json()['status']['points'][1]['example_value'])
        self.assertEqual(created.json()['status']['clients'][0]['topics'][write], topics[write])
        self.manager.item.access = dict(canManage=False, permissions=['integrations.mqtt.' + action
                                        for action in ('view', 'configure', 'credentials')])
        self.request.return_value = status
        visible = self.browser.get(self.url).json()
        self.assertTrue(visible['has_writes'])
        self.assertEqual(visible['clients'][0]['topics'], {read: dict(data='scada/data/vega/temp')})
        self.assertEqual(visible['clients'][0]['filters'], dict(data='scada/data/#'))

    def test_only_human_administrators_on_matching_origin(self):
        self.manager.item.access = {'canManage': False}
        self.assertEqual(self.browser.get(self.url).status_code, 403)
        self.manager.item.access = {'canManage': True}
        for headers in ({}, dict(HEADERS, origin='https://other.test'), dict(HEADERS, **{'x-modulinkr-csrf': 'bad'})):
            self.assertEqual(self.browser.post(self.url + '/settings', headers=headers, json={'enabled': True}).status_code, 403)
        for endpoint, body in [('mqtt/clients', {'name': 'abc', 'read_points': [], 'write_points': ['#']}),
                               ('database/clients', {'name': 'abc', 'public_key': 'invalid'}),
                               ('mqtt/settings', {'enabled': 1})]:
            self.assertEqual(self.browser.post('/api/integrations/' + endpoint, headers=HEADERS, json=body).status_code, 400)
        self.request.assert_not_called()

    def test_cloud_permissions_separate_administration_and_delivery(self):
        for method, path, body in [('GET', 'external-mqtt/status', None), ('POST', 'external-database/clients', {}),
                                   ('POST', 'external-mqtt/preview', {}),
                                   ('DELETE', 'external-mqtt/clients/ext_a', None), ('PUT', 'external-mqtt/settings', {})]:
            with self.assertRaises(CloudError) as caught:
                CloudClient.request(None, method, path, body=body)
            self.assertEqual(caught.exception.status, 401)
        for path in ('external-mqtt/commands/claim', 'external-mqtt/commands/bad/result', 'external-database/commands/claim'):
            with self.assertRaises(CloudError) as caught:
                CloudClient.request(None, 'POST', path, body={}, bearer=secrets.token_hex())
            self.assertEqual(caught.exception.status, 400)

    def test_mcp_directory_filters_private_fields_and_requires_admin(self):
        path = '/api/integrations/mcp/directory'
        self.manager.item.access = dict(canManage=False)
        self.assertEqual(self.browser.get(path).status_code, 403)
        self.request.assert_not_called()
        self.manager.item.access = dict(canManage=True)
        app = dict(name='Local', oauth_client_id='assistant', subject=None, allow_writes=False)
        user = dict(subject='operator', name='Ada', username='ada')
        self.request.return_value = dict(applications=[app | dict(handover_file='private', client_secret=secrets.token_urlsafe())],
                                         accounts=[user | dict(email='unused@example.test')], metadata='hidden')
        result = self.browser.get(path)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), dict(applications=[app], accounts=[user]))
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertEqual(self.request.call_args.args, ('GET', 'external-mcp/directory'))
        self.assertFalse(self.wake.is_set())
        with self.assertRaises(CloudError) as caught:
            CloudClient.request(None, 'GET', 'external-mcp/directory')
        self.assertEqual(caught.exception.status, 401)

    def test_mcp_connection_separates_requests_grants_and_single_delivery(self):
        prefix = '/api/integrations/mcp/'
        pending = dict(request_id=secrets.token_hex(32))
        app = dict(name='Sensor', redirect_uri='https://assistant.example.test/callback', allow_writes=False)
        self.request.return_value = app | dict(client_secret='hidden')
        self.assertEqual(self.browser.post(prefix + 'preview', json=pending, headers=HEADERS).json(), app)
        self.assertFalse(self.wake.is_set())
        self.assertEqual(self.request.call_args.args, ('POST', 'external-mcp/preview'))
        self.request.reset_mock()
        grant = dict(mode='direct', read_points=[secrets.token_hex(16)], **pending)
        for invalid in [dict(subject='other'), dict(name='other'), dict(allow_history='no'),
                        dict(request_id='invalid'), dict(oauth_client_id='other'), dict(read_points=[])]:
            self.assertEqual(self.browser.post(prefix + 'connect', json=grant | invalid, headers=HEADERS).status_code, 400)
        self.assertEqual(self.browser.post(prefix + 'connect', json=grant).status_code, 403)
        self.manager.item.access = dict(canManage=False, permissions=['integrations.mcp.view'])
        self.assertEqual(self.browser.post(prefix + 'preview', json=pending, headers=HEADERS).status_code, 403)
        self.assertEqual(self.browser.post(prefix + 'connect', json=grant, headers=HEADERS).status_code, 403)
        self.manager.item.access['permissions'].extend(('integrations.mcp.credentials', 'integrations.mcp.configure'))
        self.assertEqual(self.browser.post(prefix + 'connect', json=grant | dict(write_points=[secrets.token_hex(16)]),
                                           headers=HEADERS).status_code, 403)
        self.request.assert_not_called()
        issuer = 'https://auth.example.test/realms/modulinkr'
        status = dict(enabled=True, configured=True, installed=True, available=True, issuer=issuer,
                      resource='https://auth.example.test/mcp', clients=[], points=[])
        result = dict(status=status, client_id='mcp_' + secrets.token_hex(12), oauth_client_id='assistant')
        url = issuer + '/protocol/openid-connect/auth?client_id=assistant'
        self.request.return_value = dict(result, authorization_url=url, client_secret='hidden')
        self.manager.item.access = dict(canManage=True)
        self.assertEqual(self.browser.post(prefix + 'connect', json=grant, headers=HEADERS).json(),
                         result | dict(authorization_url=url))
        self.assertEqual(self.request.call_args.args, ('POST', 'external-mcp/connect'))
        self.assertTrue(self.wake.is_set())
        manual = dict(mode='manual', name=app['name'], redirect_uri=app['redirect_uri'], read_points=grant['read_points'])
        self.assertEqual(self.browser.post(prefix + 'connect', json=manual, headers=HEADERS).json(), result)
        agent = dict(mode='agent', name='Turno', read_points=grant['read_points'])
        reply = self.browser.post(prefix + 'connect', json=agent, headers=HEADERS)
        self.assertEqual(reply.json(), result | dict(client_secret='hidden'))
        self.assertEqual(reply.headers['cache-control'], 'no-store')
        for suffix, body in [('preview', pending), ('connect', agent)]:
            with self.assertRaises(CloudError) as caught:
                CloudClient.request(None, 'POST', 'external-mcp/' + suffix, body=body)
            self.assertEqual(caught.exception.status, 401)

    def test_mcp_viewer_origin_is_optional_and_validated(self):
        path = '/api/integrations/mcp'
        self.request.return_value = dict(enabled=True, configured=True, installed=True, available=True,
                                         issuer='https://auth.example.test/realms/modulinkr',
                                         resource='https://server.example.test/mcp', clients=[], points=[])
        self.assertNotIn('viewer_origin', self.browser.get(path).json())
        for origin in (None, 'https://planta.example.test', 'https://192.168.1.15:8443'):
            self.request.return_value['viewer_origin'] = origin
            result = self.browser.get(path).json()
            self.assertEqual(result['viewer_origin'], origin)
            self.assertEqual(result['resource'], 'https://server.example.test/mcp')
        for invalid in ('http://planta.example.test', 'https://user@planta.example.test',
                        'https://planta.example.test/login', 'https://planta.example.test?data', 42):
            self.request.return_value['viewer_origin'] = invalid
            self.assertEqual(self.browser.get(path).json()['detail'], 'integration_response_invalid')

    def test_mcp_admin_scopes_granted_points_and_never_issues_passwords(self):
        path = '/api/integrations/mcp'
        key, client = secrets.token_hex(16), 'mcp_' + secrets.token_hex(12)
        grant = dict(name='Lab', oauth_client_id='reader', subject='operator', read_points=[key], write_points=[], allow_history=False)
        status = dict(enabled=False, configured=True, installed=True, available=True, issuer='https://auth.example.test/realms/modulinkr',
                      resource='https://server.example.test/mcp', clients=[], points=[])
        self.manager.item.access = {'canManage': False}
        self.assertEqual(self.browser.get(path).status_code, 403)
        self.manager.item.access = {'canManage': True}
        self.assertEqual(self.browser.post(path + '/clients', json=grant).status_code, 403)
        for changes in (dict(write_points=[key]), dict(read_points=[]), dict(read_points=[key, key]),
                        dict(subject='*'), dict(allow_history=1), dict(oauth_client_id='')):
            reply = self.browser.post(path + '/clients', json=grant | changes, headers=HEADERS)
            self.assertEqual(reply.status_code, 400)
        self.request.assert_not_called()
        self.request.return_value = status | dict(private_field=True)
        self.assertEqual(self.browser.get(path).json(), status)
        self.browser.post(path + '/settings', json={'enabled': True}, headers=HEADERS)
        self.assertEqual(self.request.call_args.args, ('PUT', 'external-mcp/settings'))
        self.request.return_value = dict(status=status, client_id=client, password=secrets.token_urlsafe())
        reply = self.browser.post(path + '/clients', json=grant, headers=HEADERS)
        self.assertEqual(reply.json(), dict(client_id=client, status=status))
        self.assertEqual(self.request.call_args.kwargs['body'], grant)
        self.assertEqual(self.request.call_args.args, ('POST', 'external-mcp/clients'))
        self.request.return_value = status
        self.browser.post(f'{path}/clients/{client}/revoke', headers=HEADERS, json={})
        self.assertEqual(self.request.call_args.args, ('DELETE', 'external-mcp/clients/' + client))
        self.assertTrue(self.wake.is_set())
        self.wake.clear()
        write = secrets.token_hex(16)
        grant.update(write_points=[write], read_points=[])
        status.update(clients=[dict(grant, client_id=client, created_at=1)])
        self.request.return_value = dict(status=status, client_id=client)
        reply = self.browser.post(path + '/clients', json=grant, headers=HEADERS)
        self.assertEqual(reply.json()['status']['clients'][0]['write_points'], [write])
        self.assertTrue(self.wake.is_set())
        self.assertEqual(self.browser.post(path + '/clients', json=grant | dict(allow_history=True),
                                           headers=HEADERS).status_code, 400)
        for method, suffix, body in [('GET', 'status', None), ('POST', 'clients', grant),
                                     ('DELETE', 'clients/' + client, None), ('PUT', 'settings', {})]:
            with self.assertRaises(CloudError) as caught:
                CloudClient.request(None, method, 'external-mcp/' + suffix, body=body)
            self.assertEqual(caught.exception.status, 401)
        with self.assertRaises(CloudError) as caught:
            CloudClient.request(None, 'POST', 'external-mcp/commands/claim', body={}, bearer=secrets.token_urlsafe())
        self.assertEqual(caught.exception.status, 400)

    def test_disclose_generated_password_only_on_creation(self):
        value = secrets.token_urlsafe()
        self.request.return_value = dict(self.status, password=value)
        self.assertEqual(self.browser.get(self.url).json(), self.status)
        self.request.return_value = dict(status=dict(self.status, password=value), password=value, client_id='ext_1')
        body = dict(name='test', read_points=['a'*32], write_points=[])
        reply = self.browser.post(self.url + '/clients', json=body, headers=HEADERS)
        self.assertEqual(reply.headers['cache-control'], 'no-store')
        self.assertEqual(reply.json(), dict(password=value, client_id='ext_1', status=self.status))
        self.assertTrue(self.wake.is_set())
        self.request.return_value = self.status
        self.browser.post(self.url + '/clients/ext_1/revoke', headers=HEADERS, json={})
        self.assertEqual(self.request.call_args.args, ('DELETE', 'external-mqtt/clients/ext_1'))


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ExternalStore(root/'integration.sqlite')
        self.buf = GatewayBuffer(str(root/'buffer.db'))
        self.addCleanup(self.buf.close)
        self.uid, self.tag, self.deployment = '000000000001', '0011223344556677', '0000000000ff'
        for node in (1, 255):
            identity.observe(self.buf.conn, node, f'{node:012x}', 1)
        self.buf.conn.commit()
        self.now = int(time.time())
        self.action = dict(id='setpoint', device=0, device_name='Sensor', name='Offset', signature=123,
                           function='write_single_register', type='uint16', count=1, scale=1, offset=0, read_channels=[0])
        self.catalog = dict(device_uid=self.uid, catalog_tag=self.tag, write_capable=True, boot_id=1,
                            writes=[self.action], reads=[dict(id='value')])
        self.buf.catalog_upsert(1, self.catalog)
        self.points = catalog_points([(1, self.uid, 'Lab', self.tag, [1], self.catalog)])
        self.key = next(k for k, point in self.points.items() if point['direction'] == 'write')
        self.store.configure(self.deployment, True)
        user, _ = self.store.add(self.deployment, 'test', [], [self.key], self.points)
        payload = decode_command(json.dumps(dict(value=42, request_id='request', expires_at=self.now+60)).encode())
        self.assertEqual(self.store.accept(user, self.key, payload, self.points[self.key], self.now), 'pending')
        self.command = self.store.claim(self.deployment, self.points, self.now)
        self.enterContext(patch.object(worker.netstatus, 'DB_PATH', str(root/'buffer.db')))
        self.enterContext(patch.object(worker.netstatus, 'network_state', return_value={
            'nodes': [{'origin': 1, 'delivery_online': True}], 'service_online': True}))
        self.enterContext(patch.object(worker.maintenanceapi, 'pending', return_value=False))
        self.enterContext(patch.object(worker.maintenanceapi, 'check_operations'))
        self.enterContext(patch.object(worker.cloud_runtime, 'request', self.reply))

    def reply(self, method, path, *, body, **kwargs):
        self.assertEqual(path, worker.ROUTE + self.command['command_id'] + '/result')
        return dict(state=self.store.result(self.deployment, self.command['command_id'], body['state'], int(time.time())))

    def test_catalog_command_to_radio_ack_and_matching_measurement(self):
        for _ in range(2):
            worker.accept(self.deployment, self.command)
        worker.report(self.deployment, None)
        self.simulate_confirmation(self.command['expires_at'], lambda: worker.report(self.deployment, None))
        self.assertEqual([r['state'] for r in self.store.results()], ['queued', 'confirmed', 'verified'])

    def test_mcp_cannot_overlap_an_active_mqtt_command_on_the_same_node(self):
        worker.accept(self.deployment, self.command)
        item = dict(self.command, client_id='mcp_' + secrets.token_hex(12), command_id=secrets.token_hex(16))
        worker.accept(self.deployment, item, worker.MCP_ROUTE)
        count = self.buf.conn.execute('SELECT count(*) FROM modbus_commands').fetchone()[0]
        self.assertEqual(count, 1)
        state = self.buf.conn.execute('SELECT initial FROM integration_commands WHERE command_id=?',
                                      (item['command_id'],)).fetchone()[0]
        self.assertEqual(state, 'rejected')

    def test_mcp_delivery_uses_the_same_queue_and_its_own_result_route(self):
        item = dict(self.command, client_id='mcp_' + secrets.token_hex(12))
        with self.assertRaises(ValueError):
            worker.accept(self.deployment, item)
        with self.assertRaises(ValueError):
            worker.accept(self.deployment, self.command, worker.MCP_ROUTE)
        with patch.object(worker.cloud_runtime, 'request') as request:
            request.side_effect = lambda method, path, body, **kwargs: dict(state=body['state'])
            for _ in range(2):
                worker.accept(self.deployment, item, worker.MCP_ROUTE)
            self.assertFalse(worker.report(self.deployment, None))
            request.assert_not_called()
            self.assertTrue(worker.report(self.deployment, None, worker.MCP_ROUTE))
            self.simulate_confirmation(item['expires_at'], lambda: worker.report(self.deployment, None, worker.MCP_ROUTE))
            self.assertEqual([call.kwargs['body']['state'] for call in request.call_args_list],
                             ['queued', 'confirmed', 'verified'])
            self.assertTrue(all(call.args[1] == worker.MCP_ROUTE + item['command_id'] + '/result'
                                for call in request.call_args_list))

    @unittest.skipUnless(os.environ.get('MODULINKR_TEST_MOSQUITTO') and shutil.which('openssl'),
                         'Mosquitto and OpenSSL required')
    def test_tls_publication_to_gateway_and_verified_result(self):
        # Se reutiliza el broker de pruebas del Servidor. Solo escucha en la interfaz local.
        server = Path(__file__).resolve().parents[3] / 'server'
        with patch.object(sys, 'path', [str(server), str(server/'api/tests'), *sys.path]):
            from test_external_mqtt_broker import ExternalBrokerTests
            from api import external_mqtt_routes as routes

        broker = ExternalBrokerTests()
        self.addCleanup(broker.doCleanups)
        broker.setUp()
        store = ExternalStore(broker.directory/'paired.sqlite')
        store.configure(self.deployment, True)
        broker.id, broker.password = store.add(self.deployment, 'SCADA', [], [self.key], self.points,
                                               expected_client_id='scada')
        broker.clients = store.policy()[2]
        broker.start()
        app = FastAPI()
        app.include_router(routes.router, prefix='/api/v1')
        app.state.external_mqtt = store
        app.state.database = None
        self.enterContext(patch.object(routes, 'gateway', return_value=self.deployment))
        self.enterContext(patch.object(routes, 'catalog', return_value=self.points))
        server_api = self.enterContext(TestClient(app))

        def request(method, path, *, body, **kwargs):
            response = server_api.request(method, '/api/v1/' + path, json=body)
            response.raise_for_status()
            return response.json()

        settings = SimpleNamespace(url='https://server.example', deployment_id=self.deployment)
        self.enterContext(patch.object(worker.cloud_runtime, 'settings', return_value=settings))
        self.enterContext(patch.object(worker.cloud_runtime, 'request', request))
        client, messages = broker.external(broker.password)
        expires = int(time.time()) + 60
        topic = 'scada/set/lab/setpoint'
        body = json.dumps(dict(value=42, request_id='twice', expires_at=expires))
        for _ in range(2):
            client.publish(topic, body, qos=1).wait_for_publish(2)
        for _ in range(100):
            if len(broker.bridge.pending) == 2:
                break
            time.sleep(0.02)
        self.assertEqual(len(broker.bridge.pending), 2)
        broker.bridge.requests(store, broker.clients, {self.deployment: self.points})
        worker.cycle(lambda: True)
        worker.cycle(lambda: True)
        self.simulate_confirmation(expires, lambda: worker.cycle(lambda: True))
        broker.bridge.results(store, broker.clients)
        for state in ('queued', 'confirmed', 'verified'):
            message = messages.get(timeout=3)
            result = json.loads(message.payload)
            self.assertEqual(message.topic, 'scada/result/lab/setpoint')
            self.assertEqual((result['request_id'], result['state']), ('twice', state))

    def simulate_confirmation(self, expected_expiry, report):
        rows = self.buf.conn.execute('SELECT id,body,expires FROM modbus_commands').fetchall()
        self.assertEqual(len(rows), 1)
        number, body, expires = rows[0]
        self.assertEqual(expires, expected_expiry)
        self.buf.learn_lora_return_route(dict(identity_verified=True, origin_id=1, hop_src=1, hop_dst=255,
            dest_id=255, device_uid=self.uid, boot_id=1, tx_uid=self.uid, tx_boot=1, tx_counter=1, path=[1, 255]), self.now)
        sent = []
        service = SimpleNamespace(buf=self.buf, ser=object(), mqtt=None, radio_tx_available_at=0, net_id=1, max_ttl=15,
            sec_key=None, _next_gw_seq=lambda: 1, _gw_sec_ts=lambda: 1000, migration_radio_profile='nuevo',
            _tx=lambda frame, expected_destination_uid: sent.append((frame, expected_destination_uid)))
        node_commands.tick(service, self.now + 1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1], self.uid)
        node_commands.receive(service, 1, dict(id=number, status=1, fingerprint=fingerprint(body),
                              modbus_status=0, exception=0), 'lora', target_uid=self.uid)
        report()
        measured = int(time.time()) + 2
        self.buf.conn.execute('INSERT INTO buffer(origin_id,device_uid,catalog_tag,ts,seq,t_recv,reads_json) VALUES(1,?,?,?,1,?,?)',
                              (self.uid, self.tag, measured, measured+1, json.dumps([42])))
        self.buf.conn.commit()
        with patch.object(time, 'time', return_value=measured+2):
            report()

    def test_change_after_queue_invalidates_an_unchanged_action(self):
        worker.accept(self.deployment, self.command)
        self.assertTrue(identity.observe(self.buf.conn, 1, self.uid, 2))
        self.assertTrue(self.buf.catalog_upsert(1, dict(self.catalog, boot_id=2, catalog_tag='a'*16)))
        node_commands.tick(SimpleNamespace(buf=self.buf), self.now + 1)
        self.assertEqual(self.buf.conn.execute('SELECT state,attempts FROM modbus_commands').fetchone(), ('rejected', 0))

    def test_catalog_mismatch_or_expiry_cannot_send(self):
        for index, overrides in enumerate([{'signature': 2}, {'catalog_tag': '0'*16}, {'device_uid': 'f'*12},
                                           {'expires_at': self.now}, {'device': True}, {'value': 999999}]):
            worker.accept(self.deployment, dict(self.command, command_id=f'{index:032x}', **overrides))
        self.assertFalse(self.buf.conn.execute('SELECT id FROM modbus_commands').fetchall())
        self.assertEqual(self.buf.conn.execute("SELECT COUNT(*) FROM integration_commands WHERE initial='expired'").fetchone()[0], 1)
