"""Cambio del Servidor en Planta Norte con dos orígenes y un solo despliegue."""
from contextlib import nullcontext
from dataclasses import replace
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'service')]
from cloud_client import CloudClient, CloudError, CloudSettings
import cloud_runtime
import dbapi
import identity_api
from identity_session import IdentitySettings, SessionManager
import mqttapi
from mqtt_identity_service import api_configuration
from mqtt_publisher import MqttPublisher
import server_address as address
import server_address_probe as probe
import server_endpoint as endpoint
import viewer_address
import web_service
from test_cloud_client import TestAuthority
from test_viewer_address import Account

UID = '112233445566'
DEPLOYMENT = '223344556677'
OLD = 'previous.example.test'
NEW = 'next.example.test'
VIEWER = 'https://viewer.example.test:8443'
ROUTE = '/api/server-address'


class ChangeTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.api = self.base / 'api-client'
        self.mqtt = self.base / 'mqtt-client'
        self.api.mkdir(mode=0o700)
        self.mqtt.mkdir(mode=0o700)
        self.file = self.base / 'identity.json'
        self.url = f'https://{OLD}:9444/api/v1'
        self.pin = f'https://{OLD}:9444'
        self.settings = IdentitySettings(f'https://{OLD}:9443/realms/modulinkr', 'gateway',
                                         secrets.token_urlsafe(), VIEWER)
        self.file.write_text(json.dumps(vars(self.settings)))
        self.file.chmod(0o600)
        self.enterContext(patch.dict(os.environ, {
            'MODULINKR_API_URL': self.url, 'MODULINKR_API_TRUSTED_ORIGIN': self.pin,
            'MODULINKR_API_CERT_FILE': str(self.api / 'client.pem'),
            'MODULINKR_API_KEY_FILE': str(self.api / 'client.key'),
            'MODULINKR_API_DEPLOYMENT_ID': DEPLOYMENT,
            'MODULINKR_IDENTITY_CONFIG': str(self.file), 'MODULINKR_INSTALLATION_PLATFORM': 'native'}))
        self.raw = CloudSettings.from_environment()
        self.enterContext(patch.object(cloud_runtime, '_settings', self.raw))
        self.enterContext(patch.object(cloud_runtime, 'IDENTITY_DIRECTORY', self.api))
        self.enterContext(patch.object(cloud_runtime, 'gateway_uid', return_value=UID))
        self.enterContext(patch.object(mqttapi, 'MQTT_DIRECTORY', self.mqtt))
        self.enterContext(patch.object(mqttapi.settingsapi, 'get_section', return_value={'host': OLD, 'port': 9883}))
        self.enterContext(patch.object(mqttapi, '_metadata', return_value={'broker': {'mtls_enabled': True}}))
        self.enterContext(patch.object(address, 'refresh'))
        self.enterContext(patch.dict(sys.modules, cellular_endpoint=SimpleNamespace(
            affected_nodes=lambda database, deployment, host, port: ([3, 5], False))))
        self.integrations = self.enterContext(patch.object(cloud_runtime, 'request', return_value={
            'clients': [{'name': 'Planta Norte', 'client_id': 'omit', 'password': secrets.token_urlsafe()}]}))
        self.verify = self.enterContext(patch.object(probe, 'verify_target'))
        self.request_server = address.request_server
        self.exchange = self.enterContext(patch.object(address, 'request_server', side_effect=self.remote))
        self.stage = None
        self.lost = set()
        self.admin = True
        self.manager = SessionManager(self.settings, Account, authorization_loader=lambda item:
            dict(canManage=self.admin, permissions=['gateway.configure'], policy=dict(idleMinutes=10, maximumHours=2)))
        self.addCleanup(self.manager.close)
        self.enterContext(patch.object(web_service, 'IDENTITY', self.manager))
        self.app = FastAPI()
        self.app.state.viewer_address = viewer_address.AddressChange(self.file)
        self.app.include_router(identity_api.router_for(lambda: self.manager))
        self.app.include_router(address.router_for(lambda: self.manager, web_service.require_auth, self.app.state.viewer_address))
        self.app.include_router(dbapi.router)
        self.app.include_router(mqttapi.router)
        self.browser = self.login()

    def login(self, user='operator'):
        client = self.enterContext(TestClient(self.app, base_url=VIEWER))
        csrf = client.get('/auth/session').json()['csrf_token']
        client.headers.update({'Origin': VIEWER, 'X-Modulinkr-Csrf': csrf})
        reply = client.post('/auth/start', json={'fields': {'user': user}})
        self.assertEqual(reply.status_code, 200, reply.text)
        client.headers['X-Modulinkr-Csrf'] = reply.json()['csrf_token']
        return client

    def remote(self, op, action, bearer=None):
        self.assertEqual(bool(bearer), action in ('prepare', 'apply'))
        self.assertEqual(endpoint.read()['operation']['request_id'], op['request_id'])
        if action != 'status':
            self.stage = {'prepare': 'prepared', 'apply': 'applied', 'confirm': 'confirmed', 'cancel': 'cancelled'}[action]
        if action in self.lost:
            self.lost.remove(action)
            raise CloudError('api_unavailable')
        return dict(request_id=op['request_id'], state=self.stage, host=op['host'], previous=op['previous'],
                    certificate_sha256='a' * 64, certificate_pem=None, expires_at=time.time() + 200, reason=None)

    def prepare(self, host=NEW):
        reply = self.browser.post(ROUTE + '/prepare', json={'host': host})
        self.assertEqual(reply.status_code, 200, reply.text)
        pending = reply.json()['pending']
        self.assertEqual(set(pending), {'request_id', 'host', 'nodes', 'clients', 'incomplete'})
        self.assertEqual(pending['nodes'], [3, 5])
        self.assertNotIn('omit', reply.text)
        self.assertEqual(self.browser.get(ROUTE).json(), reply.json())
        return {'request_id': pending['request_id']}

    def test_native_and_renewal_use_same_address_without_moving_viewer_or_changing_trust(self):
        self.assertEqual(self.browser.get(ROUTE).json(), dict(host=OLD, can_change=True, pending=None))
        request = self.prepare(NEW.upper())
        self.assertEqual(cloud_runtime.settings(), self.raw)
        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).json(),
                         dict(host=NEW, can_change=True, pending=None))
        self.assertEqual(self.verify.call_count, 3)
        expected = self.url.replace(OLD, NEW)
        for settings in (cloud_runtime.settings(), CloudSettings.from_environment(), api_configuration()):
            self.assertEqual(settings.url, expected)
            self.assertEqual(settings.deployment_id, DEPLOYMENT)
            self.assertEqual(settings.trusted_origin, self.pin)
            settings.require_trusted_origin()
            for url in (self.url, expected.replace('9444', '9445')):
                with self.assertRaises(CloudError):
                    replace(settings, url=url).require_trusted_origin()
        self.assertEqual(MqttPublisher._connection(None), (NEW, 9883))
        self.assertEqual(mqttapi._shadow_config()['host'], NEW)
        self.assertEqual(self.manager.settings, IdentitySettings.load(self.file))
        self.assertEqual(self.manager.settings.public_origin, VIEWER)
        self.assertEqual(self.manager.settings.issuer, self.settings.issuer.replace(OLD, NEW))
        self.assertEqual(self.manager.settings.client_secret, self.settings.client_secret)
        self.assertEqual(self.browser.get(ROUTE).status_code, 401)
        self.assertEqual(self.login().post(ROUTE + '/confirm', json=request).json()['host'], NEW)
        self.assertEqual(self.browser.post('/api/cloud/connection', json={'url': self.url}).status_code, 400)
        for path in ('guardar', 'probar'):
            reply = self.browser.post('/api/mqtt/' + path, json={'host': OLD, 'port': 9883})
            self.assertEqual(reply.json()['error']['code'], 'server_address_mismatch')
        self.assertEqual(self.browser.post('/api/mqtt/guardar', json={'host': NEW, 'port': 9993}).status_code, 200)
        self.assertEqual(MqttPublisher._connection(None), (NEW, 9993))
        raw = (self.api / endpoint.FILE).read_text()
        self.assertNotIn(self.settings.client_secret, raw)
        self.assertNotIn('bearer', raw)
        self.assertEqual((self.api / endpoint.FILE).stat().st_mode & 0o777, 0o600)

    def test_container_survives_restart_and_a_second_change(self):
        os.environ['MODULINKR_INSTALLATION_PLATFORM'] = 'container'
        for key in ('MODULINKR_API_URL', 'MODULINKR_API_TRUSTED_ORIGIN', 'MODULINKR_API_DEPLOYMENT_ID'):
            del os.environ[key]
        cloud_runtime._settings = CloudSettings.from_environment(select=False)
        (self.api / 'endpoint.json').write_text(json.dumps(dict(url=self.url, trusted_origin=self.pin,
                                                               deployment_id=DEPLOYMENT)))
        connection = self.mqtt / 'connection.json'
        connection.write_text(json.dumps({'host': OLD, 'port': 9883}))
        connection.chmod(0o600)
        for host in (NEW, 'third.example.test'):
            request = self.prepare(host)
            self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).json()['host'], host)
            self.browser = self.login()
            self.assertEqual(CloudSettings.from_environment().url, self.url.replace(OLD, host))
            self.assertEqual(api_configuration().url, self.url.replace(OLD, host))
            self.assertEqual(MqttPublisher._connection(None), (host, 9883))
            self.assertEqual(IdentitySettings.load(self.file).issuer, self.settings.issuer.replace(OLD, host))

    def test_wrong_account_invalid_origin_csrf_and_revocation(self):
        request = self.prepare()
        other = self.login('another')
        self.assertIsNone(other.get(ROUTE).json()['pending'])
        for action in ('confirm', 'cancel'):
            self.assertEqual(other.post(ROUTE + '/' + action, json=request).status_code, 403)
        for headers in ({'Origin': 'https://invalid.example.test'}, {'X-Modulinkr-Csrf': 'wrong'}):
            self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request, headers=headers).status_code, 403)
        self.admin = False
        self.assertFalse(self.browser.get(ROUTE).json()['can_change'])
        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).status_code, 403)
        self.assertEqual(self.stage, 'prepared')

    def test_cancel_is_repeatable_and_keeps_session(self):
        request = self.prepare()
        self.assertEqual(self.browser.post(ROUTE + '/prepare', json={'host': NEW}).status_code, 409)
        self.assertEqual(self.browser.post('/api/mqtt/guardar', json={'host': OLD, 'port': 9883}).status_code, 409)
        for _ in range(2):
            self.assertEqual(self.browser.post(ROUTE + '/cancel', json=request).json(),
                             dict(host=OLD, can_change=True, pending=None))
        self.assertEqual(cloud_runtime.settings(), self.raw)
        self.assertEqual(self.manager.settings, self.settings)

    def test_unavailable_inventory_and_long_name_do_not_hide_the_warning(self):
        self.integrations.side_effect = CloudError('api_unavailable')
        self.prepare('a' * 52 + '.example.test')
        pending = self.browser.get(ROUTE).json()['pending']
        self.assertTrue(pending['incomplete'])
        self.assertEqual(pending['clients'], [])

    def test_invalid_input_never_reaches_a_service(self):
        for value in (None, '', OLD, 'wrong:8883', 'https://' + NEW, 'a/b.test', '127.0.0.1',
                      'a@b.test', 'example..test', 'bad.localhost', 'example.123', '255.255.255.255', '224.1.1.1', '0.0.0.0', '169.254.1.1', 'a' * 64 + '.test'):
            reply = self.browser.post(ROUTE + '/prepare', json={'host': value})
            self.assertIn(reply.status_code, (400, 409), reply.text)
        self.exchange.assert_not_called()
        self.verify.assert_not_called()

    def test_lost_replies_do_not_repeat_mutations(self):
        self.lost.update(('prepare', 'apply', 'confirm'))
        reply = self.browser.post(ROUTE + '/confirm', json=self.prepare())
        self.assertEqual(reply.json()['host'], NEW)
        self.assertEqual([item.args[1] for item in self.exchange.call_args_list],
                         ['prepare', 'status', 'status', 'apply', 'status', 'confirm', 'status'])

    def test_interruption_after_apply_resumes_without_admin_token(self):
        request = self.prepare()
        def interrupted(op, action, bearer):
            if action == 'apply':
                self.stage = 'applied'
                raise OSError()
            return self.remote(op, action, bearer)
        self.exchange.side_effect = interrupted
        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).status_code, 503)
        self.assertEqual(endpoint.read()['operation']['phase'], 'applying')
        address.recover(endpoint.read(), self.manager)
        self.assertEqual(address.current_host(), NEW)
        self.assertEqual(endpoint.read()['last']['state'], 'confirmed')

    def test_status_uses_previous_address_if_new_service_is_unavailable_after_reversal(self):
        self.prepare()
        state = endpoint.read()
        op = state['operation']
        op.update(phase='confirming', verified=True)
        state['active'] = address.selection(op)
        endpoint.save(state)
        self.exchange.side_effect = self.request_server
        with (patch.object(cloud_runtime, 'lease', side_effect=nullcontext) as lease,
              patch.object(probe, 'exchange', side_effect=[CloudError('api_unavailable'),
                                                          dict(state='rolled_back', reason=None)]) as send,
              self.assertRaisesRegex(address.AddressError, 'server_address_rolled_back')):
            address.recover(endpoint.read(), self.manager)
        self.assertEqual([call.args[0].url for call in lease.call_args_list], [self.url.replace(OLD, NEW), self.url])
        for call in send.call_args_list:
            self.assertEqual(call.args[2], 'status')
            self.assertFalse(any(call.args[3:]))
        self.assertEqual(address.current_host(), OLD)
        self.assertEqual(endpoint.read()['last']['state'], 'rolled_back')

    def test_remote_cancel_is_not_success_on_confirm(self):
        request = self.prepare()
        self.stage = 'cancelled'
        for _ in range(2):
            reply = self.browser.post(ROUTE + '/confirm', json=request)
            self.assertEqual(reply.json()['code'], 'server_address_rolled_back')
        self.assertEqual(address.current_host(), OLD)

    def test_expired_or_changed_target_is_not_applied(self):
        request = self.prepare()
        state = endpoint.read()
        state['operation']['expires_at'] = time.time() - 1
        endpoint.save(state)
        reply = self.browser.post(ROUTE + '/confirm', json=request)
        self.assertEqual(reply.json()['code'], 'server_address_expired')
        self.assertEqual(self.stage, 'cancelled')
        request = self.prepare()
        with patch.object(cloud_runtime, 'connection_id', return_value='changed'):
            reply = self.browser.post(ROUTE + '/confirm', json=request)
        self.assertEqual(reply.json()['code'], 'server_address_mismatch')
        self.assertEqual(self.stage, 'cancelled')

    def test_failure_after_apply_rolls_back(self):
        self.verify.side_effect = [None, None, probe.AddressError('certificate_invalid')]
        response = self.browser.post(ROUTE + '/confirm', json=self.prepare())
        self.assertEqual(response.json()['code'], 'server_address_rolled_back')
        self.assertEqual(self.stage, 'cancelled')
        self.assertEqual(cloud_runtime.settings(), self.raw)
        self.assertEqual(self.manager.settings, self.settings)

    def test_old_server_keeps_previous_configuration(self):
        self.exchange.side_effect = CloudError('api_request_rejected', 404)
        response = self.browser.post(ROUTE + '/prepare', json={'host': NEW})
        self.assertEqual(response.json()['code'], 'server_address_unsupported')
        self.assertEqual(cloud_runtime.settings(), self.raw)
        self.assertIsNone(self.browser.get(ROUTE).json()['pending'])
        self.verify.assert_not_called()


    def test_change_from_and_to_ipv4_preserves_viewer_and_ports(self):
        for host in ('192.0.2.34', '192.0.2.35', NEW):
            request = self.prepare(host)
            self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).json()['host'], host)
            self.assertEqual(self.manager.settings.issuer, f'https://{host}:9443/realms/modulinkr')
            self.assertEqual(self.manager.settings.public_origin, VIEWER)
            self.assertEqual(cloud_runtime.settings().url, f'https://{host}:9444/api/v1')
            self.assertEqual(MqttPublisher._connection(None), (host, 9883))
            self.browser = self.login()

    def test_native_broker_file_takes_precedence_over_the_viewer_copy(self):
        file = self.mqtt / 'connection.json'
        file.write_text(json.dumps({'host': OLD, 'port': 8887}))
        file.chmod(0o644)
        request = self.prepare()
        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).json()['host'], NEW)
        self.assertEqual(MqttPublisher._connection(None), (NEW, 8887))
        self.assertEqual(mqttapi._shadow_config()['port'], 8887)

    def test_communications_imports_from_service_only_and_rereads_private_selection(self):
        (self.api / 'endpoint.json').write_text(json.dumps(dict(url=self.url, trusted_origin=self.pin,
                                                               deployment_id=DEPLOYMENT)))
        connection = self.mqtt / 'connection.json'
        connection.write_text(json.dumps({'host': OLD, 'port': 9883}))
        connection.chmod(0o600)
        script = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from mqtt_publisher import MqttPublisher
for line in sys.stdin:
    try:
        broker = MqttPublisher._connection(None)
        from mqtt_identity_service import api_configuration
        settings = api_configuration()
        settings.require_trusted_origin()
        print(json.dumps([broker, settings.url, settings.deployment_id]), flush=True)
    except ValueError:
        print('invalid', flush=True)
"""
        for platform in ('native', 'container'):
            with self.subTest(platform=platform):
                env = dict(MODULINKR_API_CERT_FILE=str(self.api / 'client.pem'),
                           MODULINKR_MQTT_CONNECTION_FILE=str(connection))
                if platform == 'container':
                    env['MODULINKR_INSTALLATION_PLATFORM'] = platform
                with subprocess.Popen([sys.executable, '-IB', '-c', script, str(WEB.parent / 'service')],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      text=True, env=env) as process:
                    def query():
                        process.stdin.write('read\n')
                        process.stdin.flush()
                        return process.stdout.readline().strip()
                    try:
                        previous = address.current_host()
                        self.assertEqual(json.loads(query()), [[previous, 9883], self.url.replace(OLD, previous), DEPLOYMENT])
                        host = NEW if platform == 'native' else '192.0.2.35'
                        request = self.prepare(host)
                        self.assertEqual(json.loads(query())[0][0], previous)
                        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).json()['host'], host)
                        self.assertEqual(json.loads(query()), [[host, 9883], self.url.replace(OLD, host), DEPLOYMENT])
                        path = self.api / endpoint.FILE
                        self.assertEqual(path.stat().st_uid, os.getuid())
                        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                        path.chmod(0o644)
                        self.assertEqual(query(), 'invalid')
                        path.chmod(0o600)
                        self.browser = self.login()
                    finally:
                        process.stdin.close()
                        process.wait(timeout=10)

    def test_interrupted_confirmation_is_finalized_before_retiring_old_sessions(self):
        request = self.prepare()
        def interrupted(op, action, bearer=None):
            result = self.remote(op, action, bearer)
            if action == 'confirm':
                raise OSError()
            return result
        self.exchange.side_effect = interrupted
        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).status_code, 503)
        self.assertEqual(endpoint.read()['operation']['phase'], 'confirming')
        self.assertEqual(self.manager.settings, self.settings)
        self.assertTrue(self.manager.sessions)
        address.recover(endpoint.read(), self.manager)
        self.assertEqual(endpoint.read()['last']['state'], 'confirmed')
        self.assertNotIn('operation', endpoint.read())
        self.assertFalse(self.manager.sessions)

    def test_failed_cancel_retains_request_for_recovery(self):
        request = self.prepare()
        self.exchange.side_effect = CloudError('api_unavailable')
        result = self.browser.post(ROUTE + '/cancel', json=request)
        self.assertEqual(result.json()['code'], 'server_address_recovery_required')
        self.assertEqual(endpoint.read()['operation']['request_id'], request['request_id'])
        self.exchange.side_effect = self.remote
        address.recover(endpoint.read(), self.manager)
        self.assertEqual(endpoint.read()['last']['state'], 'cancelled')
        self.assertEqual(address.current_host(), OLD)

    def test_failed_local_commit_restores_previous_selection(self):
        request = self.prepare()
        save = endpoint.save
        def fail_once(state):
            if state.get('active'):
                raise OSError()
            save(state)
        with patch.object(endpoint, 'save', side_effect=fail_once):
            result = self.browser.post(ROUTE + '/confirm', json=request)
        self.assertEqual(result.json()['code'], 'server_address_rolled_back')
        self.assertEqual(self.stage, 'cancelled')
        self.assertEqual(address.current_host(), OLD)
        self.assertEqual(self.manager.settings, self.settings)

    def test_disk_unavailable_during_reversal_still_cancels_remote_change(self):
        request = self.prepare()
        save = endpoint.save
        def fail_after_apply(state):
            if self.stage in ('applied', 'cancelled'):
                raise OSError()
            save(state)
        with patch.object(endpoint, 'save', side_effect=fail_after_apply):
            reply = self.browser.post(ROUTE + '/confirm', json=request)
        self.assertEqual(reply.json()['code'], 'server_address_recovery_required')
        self.assertEqual(self.stage, 'cancelled')
        address.recover(endpoint.read(), self.manager)
        self.assertEqual(endpoint.read()['last']['state'], 'cancelled')
        self.assertEqual(address.current_host(), OLD)
        self.assertEqual(self.manager.settings, self.settings)

    def test_waits_for_pending_remote_reversal_without_resubmitting(self):
        self.prepare()
        state = endpoint.read()
        state['operation']['phase'] = 'cancelling'
        endpoint.save(state)
        self.stage = 'cancelling'
        self.exchange.reset_mock()
        with patch.object(address.time, 'sleep'), self.assertRaisesRegex(address.AddressError, 'server_address_pending'):
            address.recover(state, self.manager)
        self.assertEqual([call.args[1] for call in self.exchange.call_args_list], ['status'] * 7)
        self.stage = 'rolled_back'
        with self.assertRaisesRegex(address.AddressError, 'server_address_rolled_back'):
            address.recover(endpoint.read(), self.manager)
        self.assertEqual(endpoint.read()['last']['state'], 'rolled_back')

    def test_restart_keeps_retired_viewer_origin_without_reviving_old_pending_change(self):
        history = viewer_address.AddressChange(self.file)
        retired = 'https://retired.example.test:8443'
        item = dict(issuer=self.settings.issuer, client_id=self.settings.client_id, previous=retired, candidate=VIEWER)
        history.path.write_text(json.dumps(item))
        request = self.prepare()
        self.assertEqual(self.browser.post(ROUTE + '/confirm', json=request).status_code, 200)
        current = IdentitySettings.load(self.file)
        web_service.load_viewer_history(history, current)
        self.assertEqual(history.retired, retired)
        self.assertIsNone(history.pending)
        history.path.write_text(json.dumps(dict(item, previous=VIEWER, candidate=retired, subject='operator')))
        web_service.load_viewer_history(history, current)
        self.assertIsNone(history.pending)
        self.assertIsNone(history.retired)

    def test_inventory_accepts_only_names_and_keeps_external_ports(self):
        self.integrations.side_effect = [
            dict(clients=[dict(name='Planta Norte', client_id='omit')]),
            dict(clients=[], available=True, port=9885),
            dict(clients=[], available=True, resource=f'https://{OLD}:9445/mcp')]
        self.prepare()
        operation = endpoint.read()['operation']
        self.assertEqual(operation['clients'], ['Planta Norte'])
        self.assertEqual(operation['external_port'], 9885)
        self.assertEqual(operation['mcp_port'], 9445)
        self.assertFalse(operation['incomplete'])
        self.assertNotIn('omit', json.dumps(operation))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.authority = TestAuthority(self.base)
        client, key = self.authority.issue('gateway-api-' + UID)
        self.cert, self.key = self.authority.issue('localhost', server=True)
        self.pem = Path(self.cert).read_text()
        self.der = ssl.PEM_cert_to_DER_cert(self.pem)
        self.op = dict(request_id=secrets.token_hex(16), previous=OLD, host='localhost',
                       deployment_id=DEPLOYMENT, port=8883)
        self.result = dict(request_id=self.op['request_id'], host='localhost', previous=OLD,
                           state='prepared', reason=None, expires_at=time.time() + 180,
                           certificate_sha256=hashlib.sha256(self.der).hexdigest(), certificate_pem=self.pem)
        self.config = CloudSettings('https://localhost', client, key, str(self.authority.root),
                                    'https://localhost', DEPLOYMENT)
        self.enterContext(patch.object(cloud_runtime, 'gateway_uid', return_value=UID))
        self.enterContext(patch.object(probe.proxy_settings, 'load', return_value=SimpleNamespace(
            applies_to=lambda _: False, httpx_proxy=lambda _: None)))

    def start_server(self):
        calls = []
        response = self.result
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['content-length'])))
                calls.append((self.path, body, self.connection.getpeercert(binary_form=True),
                              self.headers.get('authorization')))
                self.send_response(200)
                self.send_header('content-type', 'application/json')
                self.send_header('x-modulinkr-gateway-uid', UID)
                self.send_header('x-modulinkr-deployment-id', DEPLOYMENT)
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_3
        tls.load_cert_chain(self.cert, self.key)
        tls.load_verify_locations(cafile=str(self.authority.root))
        tls.verify_mode = ssl.CERT_REQUIRED
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return calls, server.server_port

    def test_server_proof_and_leaf_pinning_before_mutual_tls(self):
        calls, port = self.start_server()
        url = f'https://localhost:{port}'
        config = replace(self.config, url=url, trusted_origin=url)
        self.op['port'] = port
        directory = self.base / 'gateway'
        directory.mkdir()
        (directory / 'broker-ca.pem').write_bytes(self.authority.root.read_bytes())
        identity = IdentitySettings(url + '/realms/modulinkr', 'gateway', secrets.token_urlsafe(),
                                    VIEWER, ca_certificate=str(self.authority.root))
        with patch.object(mqttapi, 'MQTT_DIRECTORY', self.base):
            probe.verify_target(config, identity, self.op, self.result)
        self.assertEqual(len(calls), 1)
        path, body, certificate, authorization = calls[0]
        self.assertEqual(path, '/api/v1/server-address')
        self.assertEqual(body, {'action': 'status', 'request_id': self.op['request_id']})
        self.assertIsNone(authorization)
        self.assertTrue(certificate)
        other, _ = self.authority.issue('different', server=True)
        other_leaf = Path(other).read_text()
        with self.assertRaises(probe.AddressError):
            probe.check_tls('localhost', port, config.ca_file, ssl.PEM_cert_to_DER_cert(other_leaf))
        client = CloudClient(config, pinned_leaf=other_leaf)
        self.addCleanup(client.close)
        with self.assertRaises(CloudError):
            probe.exchange(client, self.op, 'status')
        self.assertEqual(len(calls), 1)

    def test_compose_uses_private_identity_and_keeps_public_sni(self):
        identity = IdentitySettings(f'https://{OLD}/realms/modulinkr', 'gateway', secrets.token_urlsafe(),
                                    VIEWER, ca_certificate=self.config.ca_file, cohosted=True)
        self.op.update(host=NEW, external_port=9885, mcp_port=443)
        self.result['host'] = NEW
        config = replace(self.config, url=f'https://{OLD}:9444', trusted_origin=f'https://{OLD}:9444')
        with patch.object(probe, 'check_tls') as tls, patch.object(probe, 'CloudClient') as client:
            client.return_value.identity = {'device_uid': UID}
            client.return_value.request.return_value = self.result
            probe.verify_target(config, identity, self.op, self.result)
            self.assertEqual([(c.args[0], c.args[1], c.kwargs.get('private', False)) for c in tls.call_args_list],
                             [(NEW, 9444, False), (NEW, 443, True), (NEW, 8883, False), (NEW, 9885, False)])
            self.assertEqual(client.call_args.kwargs['pinned_leaf'], self.pem)
        with patch.object(probe.socket, 'create_connection', side_effect=OSError()) as connect:
            with self.assertRaises(probe.AddressError):
                probe.check_tls(NEW, 443, self.config.ca_file, self.der, private=True)
            self.assertEqual(connect.call_args.args[0], (probe.PRIVATE_HOST, 443))

    def test_rejects_mismatched_deployment_before_accepting_status(self):
        for uid, deployment in ((UID, UID), (DEPLOYMENT, DEPLOYMENT)):
            def handle(request):
                return httpx.Response(200, json=self.result, headers={'x-modulinkr-gateway-uid': uid,
                                                                      'x-modulinkr-deployment-id': deployment})
            client = CloudClient(self.config, transport=httpx.MockTransport(handle))
            self.addCleanup(client.close)
            with self.assertRaisesRegex(CloudError, 'api_deployment_mismatch'):
                probe.exchange(client, self.op, 'status')

    def test_only_prepare_and_apply_accept_admin_token(self):
        observed = []
        def handle(request):
            observed.append((json.loads(request.content)['action'], 'authorization' in request.headers))
            return httpx.Response(200, json=self.result, headers={'x-modulinkr-gateway-uid': UID,
                                                                  'x-modulinkr-deployment-id': DEPLOYMENT})
        client = CloudClient(self.config, transport=httpx.MockTransport(handle))
        self.addCleanup(client.close)
        token = secrets.token_urlsafe()
        for action in ('prepare', 'apply', 'status', 'confirm', 'cancel'):
            admin = action in ('prepare', 'apply')
            probe.exchange(client, self.op, action, token if admin else None)
            self.assertEqual(observed[-1], (action, admin))
            with self.assertRaises(CloudError):
                probe.exchange(client, self.op, action, None if admin else token)
        with self.assertRaises(CloudError):
            client.request('POST', 'server-address', body=dict(action='cancel', request_id=self.op['request_id'], host=NEW))
        self.assertEqual(len(observed), 5)

    def test_invalid_proof_never_presents_credentials(self):
        with patch.object(probe, 'CloudClient') as client:
            for result in (dict(self.result, certificate_sha256='0' * 64),
                           dict(self.result, certificate_pem=self.pem * 2),
                           dict(self.result, certificate_pem=None)):
                with self.assertRaises(probe.AddressError):
                    probe.verify_target(self.config, None, self.op, result)
            client.assert_not_called()
        for bad in (dict(self.result, request_id='0' * 32), dict(self.result, host=OLD),
                    dict(self.result, state='unknown'), dict(self.result, extra=True)):
            with self.assertRaises(probe.AddressError):
                probe.validate(bad, self.op)
