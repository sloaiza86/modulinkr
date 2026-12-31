"""Pruebas de conexión con credenciales simuladas, sin servicios externos."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import MagicMock, patch
import paho.mqtt.client as mqtt

PI_WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PI_WEB), str(PI_WEB.parent / 'pi-service')]
from buffer import GatewayBuffer
from cloud_client import CloudSettings
from mqtt_publisher import MqttPublisher


class Router:
    def __init__(self, **kwargs):
        pass

    def get(self, *args, **kwargs):
        return lambda function: function

    post = get


class Response:
    def __init__(self, status_code, content):
        self.status_code = status_code
        self.content = content


class Request:
    def __init__(self, body):
        self.payload = body

    async def stream(self):
        yield json.dumps(self.payload).encode()

    async def body(self):
        return json.dumps(self.payload).encode()

    async def json(self):
        return self.payload


def load_api(name, dependencies):
    path = Path(__file__).resolve().parents[1] / (name + '.py')
    spec = importlib.util.spec_from_file_location('credential_test_' + name, path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {
        'fastapi': types.SimpleNamespace(APIRouter=Router, Request=Request),
        'fastapi.responses': types.SimpleNamespace(JSONResponse=Response),
        **dependencies,
    }):
        spec.loader.exec_module(module)
    return module


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.saved = secrets.token_urlsafe(24)
        self.api = load_api('mqttapi', {
            'netstatus': MagicMock(), 'settingsapi': MagicMock(),
            'cloud_runtime': types.SimpleNamespace(gateway_uid=lambda: '112233445566'),
        })
        self.client = MagicMock()
        self.client.loop_start.side_effect = lambda: self.connect_result(0)
        self.patches = [
            patch.object(self.api, '_metadata', return_value={'broker': {'mtls_enabled': True}}),
            patch.object(self.api, 'public_identity', return_value={'device_uid':'112233445566','fingerprint':'a'*64,'state':'installed'}),
            patch.object(self.api, 'certificate_identity', return_value={'device_uid':'112233445566','fingerprint':'a'*64}),
            patch.object(self.api, 'tls_probe'),
            patch.object(self.api.ssl, 'create_default_context', return_value=MagicMock()),
            patch('paho.mqtt.client.Client', return_value=self.client),
        ]
        self.mocks = [item.start() for item in self.patches]
        for item in self.patches: self.addCleanup(item.stop)

    def connect_result(self, code, session_present=False):
        reason = mqtt.ReasonCode(mqtt.PacketTypes.CONNACK, identifier=code)
        self.client.on_connect(self.client, None, mqtt.ConnectFlags(session_present), reason, None)

    def probe(self, **overrides):
        body = dict(host='broker.example.test', port=8883)
        body.update(overrides)
        return asyncio.run(self.api.probar(Request(body)))

    def test_probe_uses_distinct_identity_without_password_or_configuration_writes(self):
        result = self.probe()
        self.assertTrue(result['ok'])
        self.client.username_pw_set.assert_not_called()
        self.mocks[3].assert_called_once()
        purposes = [call.kwargs['purpose'] for call in self.mocks[2].call_args_list]
        self.assertEqual(purposes, ['gateway_mqtt','gateway_probe_mqtt'])
        self.client.tls_set_context.assert_called_once()
        self.api.settingsapi.set_section.assert_not_called()
        self.assertEqual(self.mocks[5].call_args.kwargs['client_id'], 'ml-probe-112233445566')
        self.assertEqual(self.mocks[5].call_args.args, (mqtt.CallbackAPIVersion.VERSION2,))

    def test_password_insecure_mode_and_excessive_bodies_are_rejected(self):
        for field, value in [('password',self.saved),('user','shared'),('tls',False),('host','a'*2048)]:
            result = self.probe(**{field:value})
            self.assertEqual(result.status_code,400)
            self.assertNotIn(self.saved,json.dumps(result.content))
        self.mocks[5].assert_not_called()

    def test_missing_identity_does_not_fall_back_to_password(self):
        self.mocks[2].side_effect = self.api.CloudError('api_identity_pending')
        result = self.probe()
        self.assertEqual(result.status_code,503)
        self.mocks[5].assert_not_called()
        self.api.settingsapi.set_section.assert_not_called()

    def test_probe_waits_for_broker_activation(self):
        self.mocks[0].return_value = {'broker':{'mtls_enabled':False}}
        self.assertEqual(self.probe().status_code,409)
        self.mocks[3].assert_not_called()

    def test_broker_rejection_returns_a_localized_code_without_connection_details(self):
        self.client.loop_start.side_effect = lambda: self.connect_result(135)
        result = self.probe()
        self.assertEqual(result.status_code,502)
        self.assertEqual(result.content,{'error':{'code':'mqtt_connection_failed'}})
        self.client.disconnect.assert_called_once()

    def test_status_returns_only_public_connection_and_certificate_fields(self):
        self.api.settingsapi.get_section.return_value = {'host':'broker.example.test','port':8883,'password':self.saved,'key':'private-path'}
        self.api.netstatus.gateway_link_state.return_value = {'mqtt_connected': True}
        result = self.api.estado()
        self.assertEqual(set(result['config']),{'host','port','authentication','tls'})
        self.assertNotIn(self.saved,json.dumps(result))
        self.assertNotIn('private-path',json.dumps(result))

    def test_recent_connection_probe_cannot_hide_expiration(self):
        host, port, fingerprint = 'broker.example.test', 8883, 'a' * 64
        self.api.settingsapi.get_section.return_value = {'host': host, 'port': port}
        self.api.netstatus.gateway_link_state.return_value = {'mqtt_connected': True}
        self.api._verified[(host, port, fingerprint)] = time.monotonic()
        self.assertEqual(self.api.estado()['identity']['state'], 'connected')
        self.mocks[1].return_value.update(state='expired')
        status = self.api.estado()
        self.assertTrue(status['connected'])
        self.assertEqual(status['identity']['state'], 'expired')

    def test_container_save_reconnects_the_running_mqtt_publisher(self):
        initial = {'host': 'old.example.test', 'port': 8883}
        updated = {'host': 'new.example.test', 'port': 8884}
        self.api.settingsapi.get_section.return_value = initial
        self.client.loop_start.side_effect = None
        with tempfile.TemporaryDirectory() as scratch:
            directory = Path(scratch)
            endpoint = directory / 'connection.json'
            environment = {
                'MODULINKR_INSTALLATION_PLATFORM': 'container',
                'MODULINKR_MQTT_CONNECTION_FILE': str(endpoint),
                'MODULINKR_MQTT_TLS': '1', 'MODULINKR_MQTT_TLS_INSECURE': '0',
                'MODULINKR_MQTT_AUTHENTICATION': 'client_certificate',
                'MODULINKR_MQTT_CAFILE': str(directory / 'broker-ca.pem'),
            }
            buffer = GatewayBuffer(':memory:')
            self.addCleanup(buffer.close)
            buffer.conn.execute("INSERT INTO identity_bindings (origin, uid, boot, first_seen, last_seen) VALUES (255, '112233445566', 1, 0, 0)")
            buffer.conn.commit()
            with patch.object(self.api, 'MQTT_DIRECTORY', directory), \
                 patch.dict(os.environ, environment), \
                 patch.object(self.api.subprocess, 'run') as native_helper, \
                 patch('cloud_client.certificate_identity', return_value={'device_uid': '112233445566', 'fingerprint': 'a'*64}):
                self.assertEqual(asyncio.run(self.api.guardar(Request(initial))), {'ok': True})
                publisher = MqttPublisher(buffer)
                publisher.start()
                self.assertEqual(self.mocks[5].call_args.kwargs['callback_api_version'], mqtt.CallbackAPIVersion.VERSION2)
                self.client.connect_async.assert_called_once_with(initial['host'], initial['port'], keepalive=60)
                self.connect_result(0)
                self.assertTrue(publisher.connected)
                first = self.client.subscribe.call_args_list[:]
                self.assertTrue(first)
                self.client.on_disconnect(self.client, None, mqtt.DisconnectFlags(False),
                                          mqtt.ReasonCode(mqtt.PacketTypes.DISCONNECT, identifier=128), None)
                self.assertFalse(publisher.connected)
                self.connect_result(135)
                self.assertFalse(publisher.connected)
                self.connect_result(0)
                self.assertTrue(publisher.connected)
                self.assertEqual(self.client.subscribe.call_args_list, first + first)

                self.assertEqual(asyncio.run(self.api.guardar(Request(updated))), {'ok': True})
                self.assertEqual(stat.S_IMODE(endpoint.stat().st_mode), 0o600)
                self.assertEqual(json.loads(endpoint.read_bytes()), updated)
                self.assertEqual(publisher.host, initial['host'])
                publisher.drain()
                self.client.disconnect.assert_called_once()
                self.client.connect_async.assert_called_with(updated['host'], updated['port'], keepalive=60)
                self.assertEqual((publisher.host, publisher.port), (updated['host'], updated['port']))
                self.assertEqual(self.api.estado()['config'], {**updated, 'authentication': 'client_certificate', 'tls': True})
                native_helper.assert_not_called()
                self.api.settingsapi.set_section.assert_not_called()
                self.client.username_pw_set.assert_not_called()

    def test_container_write_failure_preserves_mqtt_endpoint_and_shadow(self):
        initial = {'host': 'old.example.test', 'port': 8883}
        updated = {'host': 'new.example.test', 'port': 8884}
        with tempfile.TemporaryDirectory() as scratch, \
             patch.object(self.api, 'MQTT_DIRECTORY', Path(scratch)), \
             patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container'}):
            endpoint = Path(scratch) / 'connection.json'
            self.api.save_state(endpoint, initial)
            before = endpoint.read_bytes()
            with patch('cloud_identity.os.replace', side_effect=OSError('replace failed')):
                result = asyncio.run(self.api.guardar(Request(updated)))
            self.assertEqual(result.status_code, 502)
            self.assertEqual(result.content, {'error': {'code': 'mqtt_configuration_save_failed'}})
            self.assertEqual(endpoint.read_bytes(), before)
            self.assertEqual(list(Path(scratch).iterdir()), [endpoint])
            self.assertEqual(self.api.estado()['config']['host'], initial['host'])
            self.api.settingsapi.set_section.assert_not_called()

    def test_native_save_uses_protected_helper_and_updates_shadow(self):
        configuration = {'host': 'broker.example.test', 'port': 8883}
        with patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'native'}), \
             patch.object(self.api.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as helper:
            self.assertEqual(asyncio.run(self.api.guardar(Request(configuration))), {'ok': True})
        self.assertEqual(helper.call_args.args[0], ['sudo', '-n', str(self.api.SET_MQTT_SH)])
        self.assertEqual(json.loads(helper.call_args.kwargs['input']), configuration)
        self.api.settingsapi.set_section.assert_called_once_with('mqtt', configuration)

    def test_api_probe_requires_the_provisioned_origin_and_never_saves(self):
        configuration = CloudSettings('https://saved.example.test/api/v1', '', '',
                                      trusted_origin='https://probe.example.test')
        cloud = types.SimpleNamespace(normalize_url=lambda value:value,settings=lambda:configuration,
            request=MagicMock(return_value={'connected':True,'current':True}))
        api = load_api('dbapi', {'dataapi': MagicMock(), 'cloud_runtime':cloud})
        with patch.object(api, '_persist') as save:
            result = asyncio.run(api.test_connection(Request({'url':'https://probe.example.test/api/v1'})))
            self.assertTrue(result['ok'])
            self.assertTrue(cloud.request.call_args.kwargs['isolated'])
            self.assertEqual(cloud.request.call_args.kwargs['configuration'].url,'https://probe.example.test/api/v1')
            self.assertEqual(configuration.url,'https://saved.example.test/api/v1')
            untrusted = asyncio.run(api.test_connection(Request({'url':configuration.url})))
            self.assertEqual(untrusted.content, {'error': {'code': 'api_url_untrusted'}})
            rejected = asyncio.run(api.test_connection(Request({'url':configuration.url,'password':self.saved})))
            self.assertEqual(rejected.status_code,400)
            self.assertNotIn(self.saved,json.dumps(rejected.content))
            self.assertEqual(cloud.request.call_count,1)
            save.assert_not_called()


if __name__ == '__main__':
    unittest.main()
