"""Comprueba el contrato administrativo y que un reintento conserva la orden."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_user_management_api import Manager

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]

import bacnet_api
import bacnet_points
import commandapi
import networkapi
from buffer import GatewayBuffer


ORIGIN = 'https://gateway.test'
HEADERS = {'origin': ORIGIN, 'x-modulinkr-csrf': 'synthetic-csrf'}
ENDPOINT = '/api/bacnet'
BODY = {'revision': 0, 'settings': {}, 'selected': []}
PEER = ('192.0.2.30', 49152)
UID = '0123456789ab'
TAG = '0123456789abcdef'
POINT = 'a' * 64


class BacnetApiTests(unittest.TestCase):
    def setUp(self):
        self.manager = Manager()
        self.manager.item.access = {'canManage': True}
        app = FastAPI()
        app.include_router(bacnet_api.router_for(lambda: self.manager))
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.client.cookies.set('modulinkr_s', 'synthetic-session')
        self.read = self.enterContext(patch.object(bacnet_api, 'snapshot', return_value={'revision': 0}))
        self.save = self.enterContext(patch.object(bacnet_api, 'save', return_value={'revision': 1}))

    def test_bacnet_toggle_never_changes_points_peers_or_reactivates_writes(self):
        view = 'integrations.bacnet.view'
        access = dict(canManage=False,permissions=[view,'integrations.bacnet.toggle'])
        params = dict(enabled=False, name='Vega', write_peers=[], restrict_write_peers=False)
        points = dict(r=dict(direction='read'),w=dict(direction='write'))
        check = bacnet_api._authorize_changes
        check(access,params,dict(params,enabled=True),points,{'r'},{'r'})
        check(access,dict(params,enabled=True),params,points,{'w'},{'w'})
        for change,old,new in [(dict(enabled=True),{'w'},{'w'}),(dict(enabled=True,name='Other'),set(),set()),
                               (dict(enabled=True),set(),{'r'}),(dict(enabled=True),set(),{'w'})]:
            with self.assertRaises(HTTPException):
                check(access,params,params|change,points,old,new)
        access['permissions'] = [view,'integrations.bacnet.configure']
        check(access,params,params,points,set(),{'r'})
        for change,selected in [(dict(enabled=True),set()),(dict(write_peers=['192.0.2.1']),set()),({}, {'w'})]:
            with self.assertRaises(HTTPException):
                check(access,params,params|change,points,set(),selected)

    def test_only_current_admin_same_origin_can_read_or_change(self):
        self.manager.item.access = {'canManage': False}
        self.assertEqual(self.client.get(ENDPOINT).status_code, 403)
        self.assertEqual(self.client.post(ENDPOINT, headers=HEADERS, json=BODY).status_code, 403)
        self.manager.item.access = {'canManage': True}
        self.assertEqual(self.client.get(ENDPOINT, headers={'sec-fetch-site': 'cross-site'}).status_code, 403)
        self.assertEqual(self.client.get(ENDPOINT + '?configuration=override').status_code, 400)
        self.manager.remove('synthetic-session')
        self.assertEqual(self.client.get(ENDPOINT).status_code, 401)
        self.read.assert_not_called()
        self.save.assert_not_called()

    def test_rejects_wrong_csrf_unknown_fields_and_uncached_save(self):
        self.assertEqual(self.client.post(ENDPOINT, json=BODY).status_code, 403)
        self.assertEqual(self.client.post(ENDPOINT, json=BODY, headers=HEADERS | {'x-modulinkr-csrf': 'wrong'}).status_code, 403)
        self.assertEqual(self.client.post(ENDPOINT, json=BODY | {'interface': 'eth0'}, headers=HEADERS).status_code, 400)
        self.save.assert_not_called()
        result = self.client.post(ENDPOINT, json=BODY, headers=HEADERS)
        self.assertEqual(result.json(), {'revision': 1})
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.get(ENDPOINT).headers['cache-control'], 'no-store')


class BacnetContainerNetworkTests(unittest.TestCase):
    def test_network_api_returns_fresh_inventory_and_keeps_host_configuration_read_only(self):
        start = time.time()
        interface = dict(name='eth0', kind='ethernet', connected=True, addresses=[{'address': '192.0.2.5', 'prefix': 24}])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'buffer.sqlite'
            path.touch()
            self.assertTrue(bacnet_points.record_host_network(path, [interface], start))
            app = FastAPI()
            app.include_router(networkapi.router)
            with (TestClient(app) as client, patch.object(bacnet_api.netstatus, 'DB_PATH', path),
                  patch.dict('os.environ', MODULINKR_INSTALLATION_PLATFORM='container')):
                result = client.get('/api/conexiones/red')
                self.assertEqual(result.json(), {'management': 'host', 'interfaces': [interface], 'pending': None})
                self.assertEqual(client.post('/api/conexiones/red/perfil', json={}).status_code, 409)
                self.assertIsNone(bacnet_points.host_network_snapshot(path, start + 46))
                self.assertTrue(bacnet_points.record_host_network(path, None, start))
                self.assertEqual(client.get('/api/conexiones/red').json()['interfaces'], [])


class BacnetQueueTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.db = str(Path(directory) / 'buffer.sqlite')
        self.buffer = GatewayBuffer(self.db)
        self.addCleanup(self.buffer.close)
        self.now = int(time.time())
        action = dict(id='setting', name='Ajuste de prueba', device=0, signature=123,
                      function='write_single_register', type='uint16', count=1, scale=1, offset=0)
        self.point = dict(device_uid=UID, catalog_tag=TAG, direction='write', origin=1, action=action)
        self.settings = dict(write_peers=[PEER[0]])
        self.selected = self.enterContext(patch.object(bacnet_points, 'validate_selected', return_value=(self.settings, self.point)))
        self.enterContext(patch.object(commandapi, 'node_control', return_value={
            'unavailable': None, 'catalog_identity': {'device_uid': UID, 'tag': TAG}}))
        self.gateway = self.enterContext(patch.object(commandapi, '_bacnet_gateway_state', return_value=True))
        self.enterContext(patch.object(commandapi.maintenanceapi, 'pending', return_value=False))
        self.enterContext(patch.object(commandapi.maintenanceapi, 'check_operations'))

    def send(self, value=50, peer=PEER, invoke=11, after=0, listener=None):
        return commandapi.bacnet_write(self.db, POINT, value, peer, invoke, self.now + after, listener=listener)

    def rows(self):
        return self.buffer.conn.execute('SELECT id,state,value_json FROM modbus_commands ORDER BY id').fetchall()

    def test_retries_are_atomic_even_when_the_first_result_arrived(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.send(), range(2)))
        self.assertEqual(results[0], results[1])
        ident = results[0]['id']
        self.buffer.conn.execute("UPDATE modbus_commands SET state='confirmed'")
        self.buffer.conn.commit()
        self.assertEqual(self.send(after=3)['id'], ident)
        self.assertEqual(self.rows(), [(ident, 'confirmed', '50')])
        self.assertGreater(self.send(after=31)['id'], ident)
        self.assertEqual(len(self.rows()), 2)

    def test_disallowed_peer_range_and_post_selection_change_do_not_enqueue(self):
        for kwargs, code in [({'peer': ('192.0.2.31', 49152)}, 'bacnet_write_denied'),
                             ({'value': 70000}, 'bacnet_value_invalid')]:
            with self.subTest(code=code), self.assertRaises(bacnet_points.BacnetError) as error:
                self.send(**kwargs)
            self.assertEqual(error.exception.code, code)
        self.selected.side_effect = [(self.settings, self.point), (self.settings, dict(self.point, catalog_tag='changed'))]
        with self.assertRaises(bacnet_points.BacnetError) as error:
            self.send()
        self.assertEqual(error.exception.code, 'bacnet_point_unavailable')
        self.assertEqual(self.rows(), [])

    def test_listener_removed_or_moved_while_queueing_is_denied(self):
        self.settings.update(interfaces=['eth0'], udp_port=47808)
        for listener in (('wlan0', 47808), ('eth0', 47809)):
            with self.subTest(listener=listener), self.assertRaises(bacnet_points.BacnetError) as error:
                self.send(listener=listener)
            self.assertEqual(error.exception.code, 'bacnet_write_denied')
        changed = dict(self.settings, interfaces=['wlan0'])
        self.selected.side_effect = [(self.settings, self.point), (changed, self.point)]
        with self.assertRaises(bacnet_points.BacnetError) as error:
            self.send(listener=('eth0', 47808))
        self.assertEqual(error.exception.code, 'bacnet_write_denied')
        self.assertEqual(self.rows(), [])

    def test_radio_maintenance_and_pending_command_do_not_enqueue(self):
        self.gateway.return_value = False
        with self.assertRaises(bacnet_points.BacnetError) as error:
            self.send()
        self.assertEqual(error.exception.code, 'bacnet_node_busy')
        self.gateway.return_value = True
        self.send()
        with self.assertRaises(bacnet_points.BacnetError) as error:
            self.send(invoke=12)
        self.assertEqual(error.exception.code, 'bacnet_node_busy')
        self.assertEqual(len(self.rows()), 1)
