"""Acceso HTTPS por interfaces autorizadas y proxy privado en instalaciones conjuntas."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import httpx

import cohosted_identity as proxy
from identity_api import ensure_origin
import setup_deployment
import setup_state
import setup_tls
import wifiapi


WIRED = '192.0.2.10'
WIFI = '192.0.2.20'
PRIMARY = 'https://' + WIRED
SECONDARY = 'https://' + WIFI
ISSUER = PRIMARY + proxy.REALM_PATH


class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict('os.environ', {
            'MODULINKR_SETUP_ORIGIN': PRIMARY, 'MODULINKR_MANAGEMENT_IPV4': WIFI,
            'MODULINKR_INSTALLATION_PLATFORM': 'container'}))

    def test_identity_accepts_only_same_origin_on_either_link(self):
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=SECONDARY))
        app = FastAPI()

        @app.post('/operate')
        async def operate(request: Request):
            ensure_origin(request, manager)
            return True

        with TestClient(app) as client:
            for origin in (PRIMARY, SECONDARY):
                self.assertEqual(client.post(origin + '/operate', headers={'origin': origin}).status_code, 200)
                self.assertEqual(client.post(origin + '/operate', headers={'origin': origin, 'sec-fetch-site': 'cross-site'}).status_code, 403)
            for url, origin in ((PRIMARY, SECONDARY), (SECONDARY, PRIMARY), ('https://192.0.2.99', 'https://192.0.2.99')):
                self.assertEqual(client.post(url + '/operate', headers={'origin': origin}).status_code, 403)
            duplicate = [('origin', PRIMARY), ('origin', SECONDARY)]
            self.assertEqual(client.post(PRIMARY + '/operate', headers=duplicate).status_code, 403)

    def test_preflight_selects_single_https_entry_for_an_authorized_local_address(self):
        for host in (WIRED, WIFI):
            self.assertEqual(setup_deployment.destination_mode('container', 'container', SECONDARY, host), 'cohosted')
        self.assertEqual(setup_deployment.destination_mode('container', 'container', PRIMARY, '192.0.2.99'), 'container')
        with self.assertRaises(setup_state.SetupError):
            setup_deployment.destination_mode('cohosted', 'container', PRIMARY, '192.0.2.99')
        with self.assertRaises(setup_state.SetupError):
            setup_deployment.destination_mode('native', 'container', PRIMARY, WIRED)

    def test_only_the_gateway_publishes_443_when_cohosted(self):
        directory = Path(__file__).resolve().parents[3] / 'deploy'
        gateway = (directory / 'gateway/compose.yml').read_text()
        server = (directory / 'server/compose.yml').read_text()
        shared = (directory / 'server/compose.cohosted.yml').read_text()
        self.assertIn('MODULINKR_WEB_PORT:-443', gateway)
        self.assertIn('ports: !override', shared)
        self.assertIn('modulinkr-gateway-identity', gateway)
        self.assertIn('modulinkr-gateway-identity', shared)
        ports = {line for line in server.splitlines() if 'MODULINKR_SERVER_BIND' in line}
        exposed = {line for line in shared.splitlines() if 'MODULINKR_SERVER_BIND' in line}
        self.assertEqual(len(ports - exposed), 1)
        self.assertIn(':443:443', next(iter(ports - exposed)))
        self.assertNotIn(':5432:', shared)
        self.assertEqual(ports, exposed | (ports - exposed))

    def test_management_list_rejects_non_unicast_or_arbitrary_hostnames(self):
        for value in ('0.0.0.0', '127.0.0.1', '224.0.0.1', '169.254.1.1', 'example.test', '192.0.2.3:80'):
            with self.subTest(value=value), patch.dict('os.environ', {'MODULINKR_MANAGEMENT_IPV4': value}):
                with self.assertRaises(ValueError):
                    setup_state.management_addresses()

    def test_wireless_status_does_not_copy_the_default_route_address(self):
        network = [{'kind': 'ethernet', 'name': 'eth0', 'addresses': [{'address': WIRED}]},
                   {'kind': 'wifi', 'name': 'wlan0', 'addresses': [{'address': WIFI}]}]
        with patch.dict('os.environ', {'MODULINKR_INSTALLATION_PLATFORM': 'native'}), \
                patch.object(wifiapi, 'host_network', return_value=network), \
                patch.object(wifiapi.subprocess, 'run', return_value=SimpleNamespace(stdout='yes:Planta:wlan0')):
            self.assertEqual(wifiapi.estado(), {'ssid': 'Planta', 'ip': WIFI})
            network.pop()
            self.assertIsNone(wifiapi.estado()['ip'])

    def test_private_proxy_filters_paths_browser_origins_and_session_cookies(self):
        settings = SimpleNamespace(issuer=ISSUER, cohosted=True, ca_certificate=None)
        app = FastAPI()
        app.include_router(proxy.router_for(lambda: SimpleNamespace(settings=settings)))
        with TestClient(app, base_url=PRIMARY) as client, patch.object(proxy.PrivateTransport, 'handle_request') as send:
            def request(path, headers=None, method='GET', body=b''):
                return client.request(method, path, headers=headers, content=body)
            send.return_value = httpx.Response(200, content=b'{}', headers=[
                ('set-cookie', 'KC_RESTART=opaque'), ('set-cookie', 'modulinkr_s=forbidden')])
            response = request('/realms/modulinkr/.well-known/openid-configuration', {
                'cookie': 'modulinkr_s=private; KC_RESTART=opaque; __Secure-modulinkr-setup=private',
                'x-forwarded-host': 'ignored.example', 'x-modulinkr-embedded-login': '1'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers.get_list('set-cookie'), ['KC_RESTART=opaque'])
            headers = send.call_args.args[0].headers
            self.assertEqual(headers['cookie'], 'KC_RESTART=opaque')
            self.assertNotIn('x-forwarded-host', headers)
            self.assertNotIn('x-modulinkr-embedded-login', headers)
            self.assertEqual(request('/resources/style.css').status_code, 200)
            self.assertEqual(request('/realms/modulinkr', {'host': WIFI}).status_code, 403)
            self.assertEqual(request('/realms/modulinkr', {'origin': SECONDARY}, 'POST').status_code, 403)
            self.assertEqual(request('/realms/modulinkr', method='POST', body=b'x' * (proxy.MAX_BODY + 1)).status_code, 413)
            for path in ('/admin/', '/realms/master', '/realms/modulinkr/%2e%2e/master'):
                self.assertEqual(request(path).status_code, 404)
            settings.cohosted = False
            self.assertEqual(request('/realms/modulinkr').status_code, 404)
            self.assertEqual(send.call_count, 2)

    def test_both_addresses_in_certificate_and_private_tls_uses_the_public_ip(self):
        certificate, key, root = setup_tls.local_material(WIRED, [WIFI])
        setup_tls.check_material(WIFI, certificate.decode(), key.decode(), root.decode())
        with self.assertRaisesRegex(ValueError, 'setup_certificate_chain_invalid'):
            setup_tls.check_material('192.0.2.99', certificate.decode(), key.decode(), root.decode())
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (temp / 'cert').write_bytes(certificate)
        (temp / 'key').write_bytes(key)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(temp / 'cert', temp / 'key')
        transport = proxy.PrivateTransport(ISSUER, ssl.create_default_context(cadata=root.decode()))
        left, right = socket.socketpair()
        left.settimeout(4)
        right.settimeout(4)
        def peer():
            with right, server.wrap_socket(right, server_side=True) as tls:
                data = tls.recv(8192)
                tls.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}')
                return data
        with left, ThreadPoolExecutor(1) as pool, httpx.Client(transport=transport) as client:
            result = pool.submit(peer)
            with patch.object(socket, 'create_connection', return_value=left) as connect, \
                    patch.object(socket.socket, 'setsockopt'):
                self.assertEqual(client.get(ISSUER).status_code, 200)
                self.assertEqual(connect.call_args.args[0], (proxy.PRIVATE_HOST, 443))
            self.assertIn(b'host: 192.0.2.10\r\n', result.result().lower())
            with self.assertRaises(httpx.RequestError):
                client.get('https://unrelated.example/realms/modulinkr')


if __name__ == '__main__':
    unittest.main()
