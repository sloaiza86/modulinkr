"""Comprueba el almacenamiento protegido, el contrato y las rutas del proxy."""

import base64
from pathlib import Path
import socket
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

import configapi
from keycloak_auth import GatewayAdapter
import modbus_ai_provider
import proxy_api
import proxy_settings
from user_permissions import required_permissions


ENDPOINT = '/api/conexiones/proxy'
MANUAL = {'mode': 'manual', 'host': 'proxy.example.test', 'port': 3128}
PUBLIC_ADDRESS = '93.184.216.34'


class ProxyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'proxy.json'
        settings_file = patch.object(proxy_settings, 'SETTINGS', self.path)
        settings_file.start()
        self.addCleanup(settings_file.stop)

    def test_direct_default_and_private_dns_or_operator_bypass(self):
        self.assertFalse(proxy_settings.load().applies_to('https://provider.example.test'))
        config = proxy_settings.ProxySettings(**MANUAL, bypass=('.example.internal', '172.16.0.0/12', 'vm.example.test', '2001:4860::/32'))
        self.assertFalse(config.applies_to('http://127.0.0.1'))
        self.assertFalse(config.applies_to('https://vm.example.test'))
        self.assertFalse(config.applies_to('https://realm.example.internal'))
        self.assertFalse(config.applies_to('https://realm.local'))
        self.assertFalse(config.applies_to('https://[2001:4860::12]'))
        with patch.object(socket, 'getaddrinfo', return_value=[(0, 0, 0, '', ('192.168.10.2', 443))]):
            self.assertFalse(config.applies_to('https://vm.lan.test'))
        self.assertTrue(config.applies_to('https://provider.example.test', (PUBLIC_ADDRESS,)))
        self.assertFalse(config.applies_to('mqtts://provider.example.test', (PUBLIC_ADDRESS,)))

    def test_storage_rejects_unprotected_settings_without_reading_contents(self):
        self.path.write_text('{"mode":"direct"}')
        self.path.chmod(0o644)
        with self.assertRaisesRegex(OSError, 'proxy_settings_untrusted'):
            proxy_settings.load()

    def test_api_rejects_invalid_settings_without_echoing_credentials(self):
        client = self.client()
        for invalid in ({'port': '3128'}, {'revision': True}, {'mode': 'automatic'}, {'host': 'https://proxy.local'},
                        {'bypass': [123]}, {'bypass': ['invalid CIDR/99']}, {'unexpected': True}):
            with self.subTest(invalid=invalid):
                response = client.post(ENDPOINT + '/test', json={
                    **MANUAL, 'username': 'fixture', 'password': 'synthetic-password', **invalid,
                })
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {'detail': 'proxy_invalid'})
        self.assertFalse(self.path.exists())

    def client(self, identity=None):
        instance = FastAPI()
        instance.include_router(proxy_api.router_for(lambda: identity))
        return TestClient(instance)

    def test_check_draft_save_protect_secret_and_prevent_stale_write(self):
        cloud = SimpleNamespace(url='https://vm.local')
        identity = SimpleNamespace(settings=SimpleNamespace(issuer='https://keycloak.local/realms/modulinkr'))
        client = self.client(identity)
        body = {**MANUAL, 'revision': 0, 'username': 'operator', 'password': 'synthetic-password'}
        with patch('proxy_api.check_proxy', return_value=True), patch('proxy_api.cloud_runtime.settings', return_value=cloud), \
                patch('proxy_api.check_server', return_value=True), patch('proxy_api.check_identity', return_value=True), \
                patch('proxy_api.ai_settings.load_runtime_config', return_value=({'base_url': ''}, '')):
            checked = client.post(ENDPOINT + '/test', json=body)
            self.assertEqual(checked.status_code, 200, checked.text)
            self.assertEqual([row['route'] for row in checked.json()['results']], ['proxy', 'direct', 'direct'])
            self.assertFalse(self.path.exists())
            saved = client.post(ENDPOINT, json=body)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()['revision'], 1)
            self.assertTrue(saved.json()['password_configured'])
            self.assertNotIn('synthetic-password', client.get(ENDPOINT).text)
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(proxy_settings.load().credentials(), ('operator', 'synthetic-password'))
            self.assertEqual(client.post(ENDPOINT, json=body).status_code, 409)
            body.pop('password')
            body.update(revision=1, bypass=['.example.internal'])
            self.assertTrue(client.post(ENDPOINT, json=body).json()['password_configured'])
            body.update(revision=2, host='new.example.test')
            self.assertEqual(client.post(ENDPOINT, json=body).json()['detail'], 'proxy_password_required')
            self.assertEqual(proxy_settings.load().host, MANUAL['host'])
            body.update(revision=2, username='')
            self.assertFalse(client.post(ENDPOINT, json=body).json()['password_configured'])

    def test_refuses_to_change_route_if_identity_would_be_unreachable(self):
        cloud = SimpleNamespace(url='')
        identity = SimpleNamespace(settings=SimpleNamespace(issuer=f'https://{PUBLIC_ADDRESS}/realms/modulinkr'))
        with patch('proxy_api.check_proxy', return_value=True), patch('proxy_api.cloud_runtime.settings', return_value=cloud), \
                patch('proxy_api.check_identity', return_value=False):
            response = self.client(identity).post(ENDPOINT, json=MANUAL)
        self.assertEqual(response.json()['detail'], 'proxy_identity_unreachable')
        self.assertFalse(self.path.exists())
        proxy_settings.save(proxy_settings.ProxySettings(**MANUAL, revision=1))
        with patch('proxy_api.cloud_runtime.settings', return_value=cloud), patch('proxy_api.check_identity', return_value=False):
            response = self.client(identity).post(ENDPOINT, json={'mode': 'direct', 'revision': 1})
        self.assertEqual(response.json()['detail'], 'proxy_identity_unreachable')
        self.assertEqual(proxy_settings.load().mode, 'manual')

    def test_require_gateway_configuration_permission(self):
        for method, path in (('GET', ENDPOINT), ('POST', ENDPOINT), ('POST', ENDPOINT + '/test')):
            self.assertEqual(required_permissions(method, path), ('gateway.configure',))

    def test_rak_download_keeps_https_and_recalculates_proxy_after_redirect(self):
        proxy_settings.save(proxy_settings.ProxySettings(**MANUAL, revision=1, bypass=('download.example.test',)))
        upstream = f'https://{PUBLIC_ADDRESS}/image'
        redirected = 'https://download.example.test/image'
        captured = []

        def handle(request):
            if str(request.url) == upstream:
                return httpx.Response(302, headers={'Location': redirected})
            self.assertEqual(str(request.url), redirected)
            return httpx.Response(200, content=b'fixture')

        def client(**options):
            captured.append(options)
            return real_client(transport=httpx.MockTransport(handle))

        real_client = httpx.Client
        with patch('configapi.httpx.Client', side_effect=client):
            self.assertEqual(configapi._fetch_rak_image(upstream, 7), b'fixture')
        self.assertIsNotNone(captured[0]['proxy'])
        self.assertIsNone(captured[1]['proxy'])
        self.assertTrue(all(not entry['trust_env'] for entry in captured))

    def test_keycloak_reopens_client_after_save_without_losing_cookies(self):
        adapter = GatewayAdapter('https://127.0.0.1/realms/test', 'client', 'synthetic-secret',
                                 'https://gateway.local/auth/callback')
        self.addCleanup(adapter.close)
        client = adapter.http
        client.cookies.set('session', 'fixture')
        proxy_settings.save(proxy_settings.ProxySettings(**MANUAL, revision=1))
        self.assertIsNot(adapter.http, client)
        self.assertTrue(client.is_closed)
        self.assertEqual(adapter.http.cookies['session'], 'fixture')

    def test_provider_connect_uses_validated_address_and_original_tls_hostname(self):
        with socket.socket() as proxy:
            proxy.bind(('127.0.0.1', 0))
            proxy.listen()
            proxy.settimeout(3)
            received = []

            def receive_connect():
                connection, _ = proxy.accept()
                with connection, connection.makefile('rb') as stream:
                    connection.settimeout(3)
                    for line in stream:
                        if line == b'\r\n':
                            break
                        received.append(line.decode().rstrip())
                    connection.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')

            thread = threading.Thread(target=receive_connect)
            thread.start()
            candidate = proxy_settings.ProxySettings(mode='manual', host='127.0.0.1', port=proxy.getsockname()[1],
                                                     username='fixture', password='synthetic-password')
            try:
                with patch('modbus_ai_provider.ssl.create_default_context') as tls:
                    context = tls.return_value
                    context.wrap_socket.side_effect = lambda raw, **_: raw
                    with patch('modbus_ai_provider._addresses', return_value=[PUBLIC_ADDRESS]):
                        self.assertTrue(modbus_ai_provider.probe_connection('https://provider.example.test', candidate))
                    self.assertEqual(context.wrap_socket.call_args.kwargs['server_hostname'], 'provider.example.test')
            finally:
                thread.join(4)
            self.assertFalse(thread.is_alive())
            self.assertRegex(received[0], rf'^CONNECT {PUBLIC_ADDRESS}:443 HTTP/1\.[01]$')
            token = base64.b64encode(b'fixture:synthetic-password').decode()
            self.assertIn('Proxy-Authorization: Basic ' + token, received)
