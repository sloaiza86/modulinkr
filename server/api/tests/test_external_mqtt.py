"""Autorización externa, publicación por captura y correlación con la cola del Gateway."""
from contextlib import nullcontext
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

from fastapi.testclient import TestClient

from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.external_mqtt import catalog_points, check_command, decode_command, measurement, public_point
from api.external_mqtt_service import access_files, health_ok
from api.external_mqtt_store import ExternalStore
from api import external_mqtt_worker as worker
from api.external_mqtt_worker import Bridge
from api.identities import IdentityRegistry
from test_security import CertificateFactory, LocalIssuer, NoDatabase

BASE = '/api/v1/external-mqtt'
DEPLOYMENT = '010203040506'
OTHER = '111213141516'
UID = '212223242526'
TAG = 'aabbccddeeff1234'


def points(tag=TAG, **kwargs):
    read = dict(id='temp', name='Temperatura', unit='°C', device=0, scale=0.1)
    write = dict(id='setpt', device=0, signature=101, name='Consigna', unit='°C', device_name='Sensor',
                 function='write_single_register', type='int16', count=1, scale=0.1, offset=0,
                 ui={'min': -10, 'max': 10, 'step': 0.1}) | kwargs
    return catalog_points([(7, UID, 'Entrada', tag, [91], dict(reads=[read], writes=[write]))])


class ExternalTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ExternalStore(self.directory / 'external.sqlite')
        self.points = points()
        self.read, self.write = self.points
        self.store.configure(DEPLOYMENT, True)
        self.client, password = self.store.add(DEPLOYMENT, 'Test', [self.read], [self.write], self.points,
                                               expected_client_id='test')
        self.assertNotIn(password.encode(), self.store.path.read_bytes())
        self.now = int(time.time())
        self.request = dict(request_id='heat_1', expires_at=self.now + 25, value=-1.2)

    def accept(self, **changes):
        return self.store.accept(self.client, self.write, self.request | changes, self.points[self.write], self.now)

    def test_names_are_reserved_across_deployments_and_after_revocation(self):
        for name in ('modulinkr', 'modulinkr_local_worker', 'mosquitto', 'ext_' + '1' * 24):
            self.assertNotEqual(self.store.preview(name), name)
        self.assertEqual(self.store.preview('SCADA'), 'scada')
        for deployment, expected in ((DEPLOYMENT, 'scada'), (OTHER, 'scada_2')):
            client, _ = self.store.add(deployment, 'Scadá', [self.read], [], self.points, expected_client_id=expected)
            self.assertEqual(client, expected)
            self.store.revoke(deployment, client)
        self.assertEqual(self.store.preview('SCADA'), 'scada_3')
        self.assertEqual(self.store.preview('   Sala # 1 / 2 '), 'sala_1_2')
        self.assertEqual(self.store.preview('123'), 'cliente_123')

    def test_stable_paths_for_duplicate_names_devices_and_reserved_characters(self):
        names = ['Invernadero', 'Depósito Norte', 'Sala de Máquinas', '', 'Invernádero', 'Invernadero 5']
        reads = [dict(id=entry, device=0, name='Temperatura') for entry in ('temp1', 'temp2', 'a +/#')]
        writes = [dict(self.points[self.write]['definition'], device=n, id='bomba') for n in (0, 1)]
        rows = [(i, f'{i:012x}', name, TAG, [1, 2, 3], dict(reads=reads, writes=writes))
                for i, name in enumerate(names, 1)]
        catalog = catalog_points(rows)
        r = [key for key, point in catalog.items() if point['direction'] == 'read']
        w = [key for key, point in catalog.items() if point['direction'] == 'write']
        self.store.add(DEPLOYMENT, 'SCADA', r, w[:2], catalog, expected_client_id='scada')
        client = self.store.status(DEPLOYMENT)['clients'][-1]
        routes = client['topics']
        self.assertEqual(client['filters'], dict(data='scada/data/#', result='scada/result/#'))
        self.assertEqual(routes[r[0]], dict(data='scada/data/invernadero/temp1',
                                           node_filter='scada/data/invernadero/#', variable_filter='scada/data/+/temp1'))
        self.assertEqual(routes[r[1]]['data'], 'scada/data/invernadero/temp2')
        self.assertEqual(routes[r[2]]['data'], 'scada/data/invernadero/a%20%2B%2F%23')
        self.assertEqual([routes[k]['data'].split('/')[2] for k in r[::3]],
                         ['invernadero', 'deposito-norte', 'sala-de-maquinas', 'nodo4', 'invernadero-5', 'invernadero-5-6'])
        for i in (0, 1):
            self.assertEqual(routes[w[i]], dict(set=f'scada/set/invernadero/bomba-d{i+1}',
                                                result=f'scada/result/invernadero/bomba-d{i+1}'))
        self.assertNotIn(w[2], routes)
        rows[0] = (1, rows[0][1], 'Nuevo nombre', *rows[0][3:])
        self.assertEqual(catalog_points(rows).keys(), catalog.keys())
        self.assertEqual(ExternalStore(self.store.path).status(DEPLOYMENT)['clients'][-1], client)

    def test_catalog_examples_are_valid_and_match_the_operation(self):
        for overrides, value in (({}, 0), (dict(scale=2, ui=dict(min=1, max=5)), 2),
                                 (dict(ui=dict(kind='action', value=7)), 7),
                                 (dict(ui=dict(kind='select', options=[dict(label='Uno', value=1)])), 1),
                                 (dict(function='write_single_coil', ui={}), True),
                                 (dict(function='write_multiple_coils', count=2, ui={}), [False, False])):
            point = list(points(**overrides).values())[-1]
            example = public_point(point)['example_value']
            self.assertEqual(example, value)
            self.assertIsNone(check_command(point, dict(self.request, value=example), self.now))

    def test_replacement_does_not_inherit_grants(self):
        replacement = catalog_points([(7, 'ffffffffffff', 'Entrada', TAG, [91],
                                       dict(reads=[self.points[self.read]['definition']],
                                            writes=[self.points[self.write]['definition']]))])
        self.assertFalse(set(self.points) & set(replacement))
        self.assertEqual(self.accept(), 'pending')
        self.assertIsNone(self.store.claim(DEPLOYMENT, replacement, self.now))
        self.assertEqual(self.store.results()[0]['state'], 'rejected')
        self.assertIsNone(measurement(self.points[self.read], (1, 'ffffffffffff', 7, TAG, 1, 1, self.now,
                                                             self.now, [0], [91], [1]), self.now))

    def hold_writer(self):
        connect = sqlite3.connect
        writer = connect(self.store.path)
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')
        self.enterContext(patch.object(sqlite3, 'connect', side_effect=lambda path, timeout: connect(path, timeout=0)))
        return writer

    def test_busy_heartbeat_keeps_worker_alive_and_only_reports_success_after_commit(self):
        writer = self.hold_writer()
        health = Mock()
        settings = Mock(registry_path=self.directory / 'registry.sqlite')
        self.enterContext(patch.object(worker, 'ExternalStore', return_value=self.store))
        self.enterContext(patch.object(worker, 'Database'))
        self.enterContext(patch.object(worker, 'policy_files'))
        self.enterContext(patch.object(worker, 'POLICY', self.directory))
        self.enterContext(patch.object(worker, 'SOCKET', self.directory / 'absent'))
        steps = []

        def advance(_):
            steps.append(health.write_text.call_count)
            if len(steps) == 1:
                writer.rollback()
            else:
                raise KeyboardInterrupt

        with patch.object(worker.time, 'sleep', side_effect=advance), self.assertRaises(KeyboardInterrupt):
            worker.run(settings, health)
        self.assertEqual(steps, [0, 1])

    def bridge(self):
        bridge = Bridge.__new__(Bridge)
        bridge.client = Mock()
        bridge._open_inbox(self.store.path)
        self.addCleanup(bridge.close)
        return bridge

    def send_request(self, bridge):
        message = Mock(topic=f'{self.client}/set/entrada/setpt',
                       payload=json.dumps(self.request).encode(), qos=1, mid=7, retain=False)
        bridge.on_message(bridge.client, None, message)

    def test_busy_acknowledgement_does_not_repeat_a_published_result(self):
        clients = self.store.policy()[2]
        bridge = self.bridge()
        bridge.publish = Mock()
        self.assertEqual(self.accept(), 'pending')
        command = self.store.claim(DEPLOYMENT, self.points, self.now)
        self.store.result(DEPLOYMENT, command['command_id'], 'queued', self.now)
        writer = self.hold_writer()
        with self.assertRaises(sqlite3.OperationalError):
            bridge.results(self.store, clients)
        bridge.publish.assert_called_once()
        writer.rollback()
        bridge.results(self.store, clients)
        bridge.publish.assert_called_once()
        self.assertEqual(self.store.results(), [])

    def test_busy_command_is_kept_until_accepted_once(self):
        clients = self.store.policy()[2]
        bridge = self.bridge()
        self.send_request(bridge)
        writer = self.hold_writer()
        with self.assertRaises(sqlite3.OperationalError) as raised:
            bridge.requests(self.store, clients, {DEPLOYMENT: self.points})
        self.assertTrue(worker._busy(raised.exception))
        bridge.client.ack.assert_not_called()
        self.assertEqual(len(bridge.pending), 1)
        writer.rollback()
        for _ in range(2):
            bridge.requests(self.store, clients, {DEPLOYMENT: self.points})
        bridge.client.ack.assert_called_once_with(7, 1)
        self.assertEqual(writer.execute('SELECT request_id FROM commands').fetchall(), [('heat_1',)])

    def test_reconnect_after_commit_reconciles_without_acknowledging_an_old_packet(self):
        clients = self.store.policy()[2]
        bridge = self.bridge()
        self.send_request(bridge)
        bridge.client.ack.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            bridge.requests(self.store, clients, {DEPLOYMENT: self.points})
        bridge.close()
        resumed = self.bridge()
        self.assertEqual(len(resumed.pending), 1)
        resumed.requests(self.store, clients, {DEPLOYMENT: self.points})
        resumed.client.ack.assert_not_called()
        self.send_request(resumed)
        resumed.requests(self.store, clients, {DEPLOYMENT: self.points})
        resumed.client.ack.assert_called_once_with(7, 1)
        with self.store.connection() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM commands WHERE state='pending'").fetchone()[0], 1)
        self.assertFalse(resumed.pending)

    def test_delegated_toggle_cannot_reactivate_existing_writers(self):
        self.store.configure(DEPLOYMENT, False, allow_writes=False)
        with self.assertRaises(ApiError) as error:
            self.store.configure(DEPLOYMENT, True, allow_writes=False)
        self.assertEqual(error.exception.status_code,403)
        self.assertFalse(self.store.status(DEPLOYMENT)['enabled'])
        self.store.revoke(DEPLOYMENT,self.client)
        self.store.configure(DEPLOYMENT, True, allow_writes=False)
        self.assertTrue(self.store.status(DEPLOYMENT)['enabled'])

    def test_reactivation_does_not_authorize_requests_from_before_shutdown(self):
        bridge = self.bridge()
        with patch.object(worker.time, 'time', return_value=self.now+1):
            self.send_request(bridge)
        bridge.close()
        with patch.object(worker.time, 'time', return_value=self.now+2):
            self.store.configure(DEPLOYMENT, False)
            self.store.configure(DEPLOYMENT, True)
        resumed = self.bridge()
        resumed.requests(self.store, self.store.policy()[2], {DEPLOYMENT: self.points})
        self.assertFalse(resumed.pending)
        self.assertFalse(self.store.pending(DEPLOYMENT))

    def test_strict_envelope_and_operation(self):
        for body in (b'{"request_id":"a","value":2,"expires_at":2,"value":3}',
                     b'{"value":NaN,"request_id":"a","expires_at":3}', b'\xff', b'[]', b' ' * 2049,
                     b'{"request_id":"a","value":4,"expires_at":2,"raw":"command"}'):
            with self.assertRaises(ValueError):
                decode_command(body)
        self.assertEqual(decode_command(json.dumps(self.request).encode()), self.request)
        for value in (10.01, 11, True, None, [1], float('inf'), '1.2'):
            self.assertEqual(check_command(self.points[self.write], self.request | dict(value=value), self.now), 'rejected')
        self.assertEqual(self.accept(expires_at=self.now), 'expired')
        self.assertEqual(self.accept(request_id='long', expires_at=self.now + 301), 'rejected')
        self.assertFalse(self.store.pending(DEPLOYMENT))

    def test_acl_per_point_and_change_of_catalog(self):
        for override in (dict(ui=dict(advanced=True)), dict(ui=dict(confirm=True)), dict(signature=0),
                         dict(ui=None), dict(enabled=False),
                         dict(function='raw'), dict(device=-1)):
            self.assertEqual(len(points(**override)), 1)
        for reads, writes in (([], []), ([self.write], []), ([], [self.read]), ([], ['unknown'])):
            with self.assertRaises(ApiError):
                self.store.add(DEPLOYMENT, 'Test', reads, writes, self.points)
        self.assertIsNone(self.store.accept(self.client, self.read, self.request, None, self.now))
        self.assertEqual(self.accept(), 'pending')
        self.assertIsNone(self.store.claim(DEPLOYMENT, points(tag='b' * 16), self.now))
        self.assertEqual(self.store.results()[0]['state'], 'rejected')

    def test_unique_claim_and_persistent_results(self):
        self.assertEqual(self.accept(), 'pending')
        self.assertEqual(self.accept(value=0), 'conflict')
        self.assertEqual(self.accept(), 'pending')
        self.assertIsNone(self.store.claim(OTHER, self.points, self.now))
        claimed = self.store.claim(DEPLOYMENT, self.points, self.now)
        self.assertEqual((claimed['signature'], claimed['action_id'], claimed['value']), (101, 'setpt', -1.2))
        command = claimed['command_id']
        self.assertEqual(self.accept(), 'claimed')
        self.store = ExternalStore(self.store.path)
        self.assertIsNone(self.store.claim(DEPLOYMENT, self.points, self.now))
        with self.assertRaises(ApiError):
            self.store.result(OTHER, command, 'queued', self.now)
        for state in ('queued', 'confirmed', 'verified'):
            for _ in range(2):
                self.assertEqual(self.store.result(DEPLOYMENT, command, state, self.now), state)
        self.assertEqual(self.store.result(DEPLOYMENT, command, 'confirmed', self.now), 'verified')
        with self.assertRaises(ApiError):
            self.store.result(DEPLOYMENT, command, 'rejected', self.now)
        results = self.store.results()
        self.assertEqual([r['state'] for r in results], ['queued', 'confirmed', 'verified'])
        for row in results:
            self.store.sent(row)
        self.assertEqual(self.store.results(), [])

    def test_expiry_before_and_after_claim(self):
        self.assertEqual(self.accept(), 'pending')
        self.assertIsNone(self.store.claim(DEPLOYMENT, self.points, self.now + 25))
        self.assertEqual(self.store.results()[0]['state'], 'expired')
        self.assertEqual(self.accept(request_id='heat_2'), 'pending')
        self.store.claim(DEPLOYMENT, self.points, self.now)
        self.assertIsNone(self.store.claim(DEPLOYMENT, self.points, self.now + 55))
        self.assertEqual(self.store.results()[-1]['state'], 'uncertain')

    def test_conflict_revokes_verification_once_even_with_outstanding_results(self):
        self.assertEqual(self.accept(), 'pending')
        command = self.store.claim(DEPLOYMENT, self.points, self.now)['command_id']
        for state in ('queued', 'confirmed', 'verified'):
            self.assertEqual(self.store.result(DEPLOYMENT, command, state, self.now), state)
        for _ in range(2):
            self.assertEqual(self.store.result(DEPLOYMENT, command, 'confirmed', self.now,
                                               verification_conflict=True), 'confirmed')
        self.assertEqual([r['state'] for r in self.store.results()], ['queued', 'verified', 'confirmed'])
        self.assertEqual(self.accept(), 'confirmed')
        self.assertIsNone(self.store.claim(DEPLOYMENT, self.points, self.now))

    def test_disable_and_revoke_cancel_pending(self):
        self.accept()
        self.store.configure(DEPLOYMENT, False)
        self.assertIsNone(self.accept())
        self.store.configure(DEPLOYMENT, True)
        self.assertIsNone(self.store.claim(DEPLOYMENT, self.points, self.now))
        self.assertEqual(self.accept(request_id='heat_2'), 'pending')
        with self.assertRaises(ApiError):
            self.store.revoke(OTHER, self.client)
        self.store.revoke(DEPLOYMENT, self.client)
        self.assertFalse(self.store.pending(DEPLOYMENT))
        self.assertFalse(self.store.status(DEPLOYMENT)['clients'])
        self.assertIsNone(self.accept())
        self.assertFalse(self.store.policy()[2])

    def test_measurement_quality_age_and_monotonicity(self):
        def sample(number, ts, seq, status=0, value=21.5, tag=TAG):
            return (number, UID, 7, tag, 80, seq, ts, time.time(), [status], [91], [value])
        row = sample(10, self.now, 65535)
        self.assertIsNone(measurement(self.points[self.read], row, self.now + 120))
        self.assertIsNone(measurement(self.points[self.read], row, self.now - 1))
        self.assertIsNone(measurement(self.points[self.read], sample(11, self.now, 1, tag='e' * 16), self.now))
        revision, enabled, clients = self.store.policy()
        bridge = Mock()
        rows = [row, row, sample(11, self.now - 12, 12), sample(12, self.now, 0, 3), sample(13, self.now, 1, None)]
        for _ in range(2):
            with patch('api.external_mqtt_worker.samples', return_value=rows):
                Bridge.measurements(bridge, self.store, None, revision, enabled, clients, {DEPLOYMENT: self.points})
        published = [call.args[3] for call in bridge.publish.call_args_list]
        self.assertEqual([(v['value'], v['quality']) for v in published], [(21.5, 'good'), (None, 'error'), (None, 'unknown')])
        self.assertEqual(published[0]['unit'], '°C')
        self.store.revoke(DEPLOYMENT, self.client)
        self.assertEqual(self.store.reserve(revision, DEPLOYMENT, 14, published), [])

    def test_health_and_literal_acls(self):
        path = self.directory / 'health.json'
        self.assertFalse(health_ok(path, self.now))
        for enabled, connected, ok in ((True, False, False), (True, True, True), (False, False, True)):
            path.write_text(json.dumps(dict(enabled=enabled, connected=connected, checked_at=self.now)))
            self.assertEqual(health_ok(path, self.now), ok)
            self.assertFalse(health_ok(path, self.now + 15))
        client = self.store.policy()[2]
        saved = client[self.client]['paths'][self.read]
        for invalid in ('entrada/#', 'entrada/+', 'otra/nivel/id', 'entrada/temp\ntopic read #'):
            client[self.client]['paths'][self.read] = invalid
            with self.assertRaises(ValueError):
                access_files(client, 'synthetic')
        client[self.client]['paths'][self.read] = saved
        client[self.client]['read_points'] = ['#']
        with self.assertRaises(ValueError):
            access_files(client, 'synthetic')


class ExternalRoutesTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        factory = CertificateFactory()
        settings = Settings(str(directory / 'registry.sqlite'), 'fixture-proxy-' * 4)
        registry = IdentityRegistry(settings.registry_path)
        self.management = Mock()
        self.management.store.connection.side_effect = lambda: nullcontext(None)
        self.management.actor.return_value = {'profile': {'administrator': True}, 'user': {'id': 'admin'}}
        app = create_app(settings, NoDatabase(), registry, LocalIssuer(factory),
                         mqtt_endpoint=dict(host='broker.example.test', port=8883, server_ca=factory.root()),
                         user_management=self.management)
        self.client = self.enterContext(TestClient(app))
        self.store = app.state.external_mqtt
        self.points = points()
        self.enterContext(patch('api.external_mqtt_routes.catalog', return_value=self.points))
        self.headers = {}
        for uid in (DEPLOYMENT, OTHER):
            pem = factory.identity(uid, 'gateway_api')
            registry.register(pem, uid, DEPLOYMENT, 'gateway_api')
            self.headers[uid] = {'x-modulinkr-proxy-key': settings.proxy_secret,
                                'x-modulinkr-client-verify': 'SUCCESS', 'x-modulinkr-client-cert': quote(pem)}
        self.gateway = self.headers[DEPLOYMENT]
        self.admin = self.gateway | {'authorization': 'Bearer test'}

    def test_mtls_role_and_authoritative_gateway(self):
        self.assertEqual(self.client.get(BASE + '/status').status_code, 401)
        self.assertEqual(self.client.get(BASE + '/status', headers=self.gateway).status_code, 401)
        self.management.actor.side_effect = ApiError(403, 'permission_denied')
        self.assertEqual(self.client.get(BASE + '/status', headers=self.admin).status_code, 403)
        self.assertEqual(self.client.post(BASE + '/commands/claim', headers=self.headers[OTHER]).status_code, 403)
        self.assertEqual(self.client.post(BASE + '/commands/claim', headers=self.gateway).json(), {'command': None, 'enabled': False})

    def test_direct_delegated_toggle_hides_clients_and_rechecks_writes(self):
        read, write = self.points
        self.store.heartbeat(0,False)
        self.store.add(DEPLOYMENT, 'Vega', [read], [write], self.points, expected_client_id='vega')
        grants = {'integrations.mqtt.view','integrations.mqtt.toggle'}
        def actor(*args,permissions):
            if not set(permissions) <= grants:
                raise ApiError(403,'user_operation_forbidden')
            return dict(profile=dict(administrator=False),permissions=grants,user=dict(id='operator'))
        self.management.actor.side_effect = actor
        status = self.client.get(BASE+'/status',headers=self.admin).json()
        self.assertTrue(status['has_writes'])
        self.assertEqual(status['clients'], [])
        self.assertEqual(status['points'], [])
        enable = self.client.put(BASE+'/settings',headers=self.admin,json=dict(enabled=True))
        self.assertEqual(enable.status_code,403)
        self.assertEqual(self.client.post(BASE + '/preview', headers=self.admin, json=dict(name='x')).status_code, 403)
        grants.add('integrations.mqtt.credentials')
        client = self.client.get(BASE + '/status', headers=self.admin).json()['clients'][0]
        self.assertEqual(client['topics'], {})
        self.assertEqual(client['filters'], {})
        grants.add('integrations.mqtt.configure')
        client = self.client.get(BASE + '/status', headers=self.admin).json()['clients'][0]
        self.assertEqual(set(client['topics']), {read})
        self.assertEqual(client['filters'], {'data': 'vega/data/#'})
        self.assertEqual(client['write_points'], [])
        grant = dict(name='Reader',read_points=[read],write_points=[write])
        self.assertEqual(self.client.post(BASE+'/clients',headers=self.admin,json=grant).status_code,403)
        reply = self.client.post(BASE+'/clients',headers=self.admin,json=grant | dict(write_points=[]))
        self.assertEqual(reply.status_code,200)
        self.assertTrue(all(p['direction']=='read' for p in reply.json()['status']['points']))

    def test_administration_events_identify_only_the_authorized_actor(self):
        read, write = self.points
        self.store.heartbeat(0, False)
        with self.assertLogs('modulinkr.api', level='INFO') as captured:
            response = self.client.put(BASE + '/settings', headers=self.admin, json=dict(enabled=True))
            self.assertEqual(response.status_code, 200)
            self.management.actor.return_value = {'profile': {'administrator': True}, 'user': {'id': 'second'}}
            response = self.client.post(BASE + '/clients', headers=self.admin,
                                        json=dict(name='Building', read_points=[read], write_points=[write]))
            self.assertEqual(response.status_code, 200)
            path = BASE + '/clients/' + response.json()['client_id']
            self.management.actor.side_effect = ApiError(403, 'permission_denied')
            self.assertEqual(self.client.delete(path, headers=self.admin).status_code, 403)
            self.management.actor.side_effect = None
            self.assertEqual(self.client.delete(path, headers=self.admin).status_code, 200)
        events = [entry.getMessage() for entry in captured.records
                  if entry.getMessage().startswith('event=external_mqtt.')]
        self.assertEqual(len(events), 3)
        for event, operation, actor in zip(events, ('configured', 'created', 'revoked'), ('admin', 'second', 'second')):
            self.assertTrue(event.startswith(f'event=external_mqtt.{operation} deployment={DEPLOYMENT} actor={actor} '))
            self.assertNotIn(response.json()['password'], event)
            self.assertNotIn('Building', event)
            self.assertNotIn(self.admin['authorization'], event)

    def test_installed_is_independent_of_heartbeat_and_grants(self):
        for installed in (False, True):
            with patch('api.external_mqtt_routes.service_installed', return_value=installed):
                status = self.client.get(BASE + '/status', headers=self.admin).json()
                self.assertEqual(status['installed'], installed)
                self.assertFalse(status['enabled'] or status['available'] or status['connected'])
                self.assertEqual(status['clients'], [])
        self.store.heartbeat(0, False)
        status = self.client.get(BASE + '/status', headers=self.admin).json()
        self.assertTrue(status['installed'] and status['available'])
        self.assertFalse(status['enabled'] or status['connected'])

    def test_server_first_upgrade_assigns_one_topic_format_per_api_client(self):
        read, write = self.points
        self.store.configure(DEPLOYMENT, True)
        grant = dict(name='SCADA', read_points=[read], write_points=[write])
        old = self.client.post(BASE + '/clients', headers=self.admin, json=grant).json()
        previous = old['client_id']
        self.assertRegex(previous, r'^ext_[0-9a-f]{24}$')
        prefix = f'modulinkr/v1/{previous}'
        original = {read: dict(data=f'{prefix}/measurements/{read}'),
                    write: dict(set=f'{prefix}/commands/{write}', result=f'{prefix}/results/{write}')}
        self.assertEqual(old['status']['clients'][0]['topics'], original)
        preview = self.client.post(BASE + '/preview', headers=self.admin, json={'name': 'SCADA'}).json()
        new = self.client.post(BASE + '/clients', headers=self.admin,
                               json=dict(grant, expected_client_id=preview['client_id'])).json()
        self.assertEqual(new['client_id'], 'scada')
        self.assertNotEqual(old['password'], new['password'])
        reopened = self.client.get(BASE + '/status', headers=self.admin).json()
        clients = {row['client_id']: row for row in reopened['clients']}
        self.assertEqual(clients[previous]['topics'], original)
        self.assertEqual(clients['scada']['topics'][read]['data'], 'scada/data/entrada/temp')
        self.assertEqual(clients['scada']['topics'][write],
                         dict(set='scada/set/entrada/setpt', result='scada/result/entrada/setpt'))
        _, acl = access_files(self.store.policy()[2], 'synthetic')
        for client, topics in ((previous, original), ('scada', clients['scada']['topics'])):
            rules = acl.split(f'user {client}\n')[1].split('user ')[0].splitlines()
            self.assertEqual(rules, ['topic read ' + topics[read]['data'], 'topic write ' + topics[write]['set'],
                                     'topic read ' + topics[write]['result']])

    def test_preview_conflict_and_reopening_after_rename(self):
        read, write = self.points
        name = dict(name='SCADA')
        result = self.client.post(BASE + '/preview', headers=self.admin, json=name)
        self.assertEqual(result.json(), {'client_id': 'scada'})
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertEqual(self.store.status(DEPLOYMENT)['clients'], [])
        body = dict(name, read_points=[read], write_points=[write], expected_client_id='scada')
        created = self.client.post(BASE + '/clients', headers=self.admin, json=body).json()
        routes = created['status']['clients'][0]['topics']
        self.assertEqual(routes[write]['set'], 'scada/set/entrada/setpt')
        self.assertEqual(self.client.post(BASE + '/clients', headers=self.admin, json=body).status_code, 409)
        self.assertEqual(self.client.post(BASE + '/preview', headers=self.admin, json=name).json(), {'client_id': 'scada_2'})
        for point in self.points.values():
            point['node_name'] = 'Invernadero'
        reopened = self.client.get(BASE + '/status', headers=self.admin)
        self.assertNotIn(created['password'], reopened.text)
        self.assertNotIn('reference', reopened.text)
        self.assertEqual(reopened.json()['points'][0]['node_name'], 'Invernadero')
        self.assertEqual(reopened.json()['clients'][0]['topics'], routes)

    def test_full_lifecycle(self):
        read, write = self.points
        initial = self.client.get(BASE + '/status', headers=self.admin).json()
        self.assertEqual((initial['enabled'], initial['available'], initial['port']), (False, False, 8885))
        self.assertNotIn('definition', initial['points'][0])
        self.store.heartbeat(0, False)
        response = self.client.put(BASE + '/settings', headers=self.admin, json=dict(enabled=True))
        self.assertTrue(response.json()['enabled'])
        response = self.client.post(BASE + '/clients', headers=self.admin,
                                    json=dict(name='Building', read_points=[read], write_points=[write]))
        self.assertEqual(response.headers['cache-control'], 'no-store')
        credentials = response.json()
        self.assertNotIn(credentials['password'], self.client.get(BASE + '/status', headers=self.admin).text)
        self.assertNotIn('digest', response.text)
        client_id = credentials['client_id']
        now = int(time.time())
        self.store.accept(client_id, write, dict(request_id='command1', expires_at=now + 90, value=0),
                          self.points[write], now)
        claim = self.client.post(BASE + '/commands/claim', headers=self.gateway, json={}).json()
        self.assertTrue(claim['enabled'])
        command = claim['command']
        self.assertEqual(command['action_id'], 'setpt')
        result = BASE + '/commands/' + command['command_id'] + '/result'
        self.assertEqual(self.client.post(result, headers=self.gateway, json={'state': 'raw'}).status_code, 422)
        for state in ('queued', 'confirmed', 'verified'):
            self.assertEqual(self.client.post(result, headers=self.gateway, json=dict(state=state)).json(), dict(state=state))
        correction = dict(state='confirmed', verification_conflict=True)
        self.assertEqual(self.client.post(result, headers=self.gateway, json=correction).json(), dict(state='confirmed'))
        self.assertEqual(self.client.delete(BASE + '/clients/' + client_id, headers=self.admin).json()['clients'], [])
