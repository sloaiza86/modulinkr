"""Verificación TLS mutua, reutilización HTTPS y cierre de descargas canceladas."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import ssl
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_client import CloudClient, CloudError, CloudSettings, SharedCloudClient

IDENTITY_HEADERS = {'x-modulinkr-gateway-uid': '112233445566', 'x-modulinkr-deployment-id': '112233445566'}


class TestAuthority:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, secrets.token_hex(8))])
        self.cert = (self.builder(self.key, self.name).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
            .sign(self.key, hashes.SHA256()))
        self.root = self.directory / 'root.pem'
        self.root.write_bytes(self.cert.public_bytes(serialization.Encoding.PEM))

    def builder(self, key, name):
        now = datetime.now(timezone.utc)
        return (x509.CertificateBuilder().subject_name(name).issuer_name(self.name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(days=1)))

    def issue(self, prefix, server=False):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, prefix)])
        builder = (self.builder(key, name).add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH]), False))
        if server: builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), False)
        cert = builder.sign(self.key, hashes.SHA256())
        cert_path, key_path = self.directory / (prefix + '.pem'), self.directory / (prefix + '.key')
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        key_path.chmod(0o600)
        return str(cert_path), str(key_path)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *args): pass
    def do_GET(self):
        self.server.requests.append((self.client_address[1], self.connection.getpeercert(binary_form=True)))
        if self.path.startswith('/api/v1/measurements/export'):
            body, content_type = b'ts,value\n1,2\n', 'text/csv'
        else: body, content_type = b'[]', 'application/json'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        for name, value in IDENTITY_HEADERS.items(): self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


class ChunkStream(httpx.SyncByteStream):
    def __init__(self): self.closed = False
    def __iter__(self):
        yield b'ts,value\n'
        yield b'1,2\n'
    def close(self): self.closed = True


class CloudClientTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='modulinkr-cloud-client-')
        self.addCleanup(self.directory.cleanup)
        self.authority = TestAuthority(self.directory.name)
        self.certificate, self.key = self.authority.issue('gateway-api-112233445566')
        self.settings = CloudSettings('https://localhost', self.certificate, self.key, str(self.authority.root),
                                      'https://localhost:443')

    def client(self, transport=None, settings=None):
        client = CloudClient(settings or self.settings, transport=transport)
        self.addCleanup(client.close)
        return client

    def test_activation_requires_admin_bearer_and_a_matching_method_and_body(self):
        requests = []
        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        path = 'node-configurations/3/activation'
        data = dict(device_uid='112233445566', operation_id='a' * 32, active=False)
        for method, options in [('GET', {}), ('PUT', {'body': data}), ('GET', {'bearer':'admin', 'body':data}),
                                ('PUT', {'bearer':'admin'}), ('POST', {'bearer':'admin', 'body':data})]:
            with self.assertRaises(CloudError):
                client.request(method, path, **options)
        self.assertFalse(requests)
        client.request('GET', path, bearer='admin')
        client.request('PUT', path, body=data, bearer='admin')
        self.assertEqual(json.loads(requests[1].content), data)
        self.assertTrue(all(r.headers['authorization'] == 'Bearer admin' for r in requests))

    def test_activation_recovery_requires_only_the_current_gateway(self):
        requests = []
        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        path = 'node-configurations/activations'
        for method, options in [('PUT', {}), ('GET', {'params':{}}), ('GET', {'bearer':'admin'}),
                                ('GET', {'body':{}}), ('GET', {'actor':'a' * 64})]:
            with self.assertRaises(CloudError):
                client.request(method, path, **options)
        self.assertFalse(requests)
        client.request('GET', path)
        self.assertNotIn('authorization', requests[0].headers)

    def test_schedule_execute_uses_gateway_identity_only(self):
        requests = []
        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        path = 'updates/schedules'
        data = dict(component='server', sha256='b' * 64, scheduled_at=1900000020, operation_id='a' * 32)
        for action, bearer in [('reserve',None), ('cancel',None), ('execute','admin'), ('unknown',None)]:
            with self.assertRaises(CloudError):
                client.request('POST', path, body=dict(data, action=action), bearer=bearer)
        self.assertFalse(requests)
        client.request('POST', path, body=dict(data, action='reserve'), bearer='admin')
        client.request('POST', path, body=dict(data, action='execute'))
        client.request('GET', path, params={'operation_id': data['operation_id']})
        self.assertEqual(requests[0].headers['authorization'], 'Bearer admin')
        self.assertTrue(all('authorization' not in r.headers for r in requests[1:]))

    def test_diagnostic_services_require_bearer(self):
        requests = []
        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        for method, data in [('GET', None), ('POST', {'service':'api', 'enabled':True})]:
            with self.assertRaises(CloudError):
                client.request(method, 'diagnostics/services', body=data)
            client.request(method, 'diagnostics/services', body=data, bearer='admin')
        self.assertEqual([r.headers.get('authorization') for r in requests], ['Bearer admin'] * 2)

    def test_closed_operations_and_english_errors(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(403, json={'error': {'code': 'permission_denied'}})
        client = self.client(httpx.MockTransport(handle))
        for method, path in (('GET', 'https://other.test'), ('DELETE', 'catalog/nodes'), ('POST', '../admin')):
            with self.assertRaises(CloudError): client.request(method, path)
        self.assertEqual(captured, [])
        with self.assertRaises(CloudError) as error: client.request('GET', 'catalog/nodes', actor='a' * 64)
        self.assertEqual(error.exception.code, 'permission_denied')
        self.assertEqual(captured[0].headers['x-modulinkr-actor'], 'a' * 64)
        self.assertNotIn('PRIVATE KEY', captured[0].content.decode())

    def test_human_bearer_is_required_and_never_retained_for_other_requests(self):
        captured=[]
        def handle(request):
            captured.append(request)
            return httpx.Response(200,json={},headers=IDENTITY_HEADERS)
        client=self.client(httpx.MockTransport(handle))
        with self.assertRaises(CloudError):client.request('GET','identity/me')
        self.assertEqual(captured,[])
        client.request('GET','identity/me',bearer='synthetic-human-token')
        client.request('GET','identity/recovery-policy/gateway')
        client.request('GET','catalog/nodes')
        self.assertEqual(captured[0].headers['authorization'],'Bearer synthetic-human-token')
        self.assertNotIn('authorization',captured[1].headers)
        self.assertNotIn('authorization',captured[2].headers)

    def test_report_check_uses_only_the_bound_gateway_and_hashed_actor(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={'allowed': False}, headers=IDENTITY_HEADERS)
        path = 'identity/report-access'
        body = {'actor': 'a' * 64 + ':' + 'b' * 64}
        client = self.client(httpx.MockTransport(handle))
        for fields in ({'body': {'actor': 'user'}}, {'body': body, 'bearer': 'test'}, {'body': body, 'params': {}}):
            with self.assertRaises(CloudError):
                client.request('POST', path, **fields)
        wrong = self.client(httpx.MockTransport(handle), replace(self.settings, trusted_origin=''))
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            wrong.request('POST', path, body=body)
        self.assertFalse(captured)
        self.assertEqual(client.request('POST', path, body=body), {'allowed': False})
        self.assertNotIn('authorization', captured[0].headers)

    def test_account_cleanup_accepts_only_the_bound_gateway(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        path = 'identity/account-cleanup'
        client = self.client(httpx.MockTransport(handle))
        for method, fields in [('GET', {'params': {}}), ('GET', {'body': {}}), ('GET', {'bearer': 'test'}),
                               ('GET', {'actor': 'a' * 64}), ('POST', {'body': {'subject': 'demo'}}),
                               ('POST', {'body': {'id': None}}), ('DELETE', {})]:
            with self.assertRaises(CloudError):
                client.request(method, path, **fields)
        wrong = self.client(httpx.MockTransport(handle), replace(self.settings, trusted_origin=''))
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            wrong.request('GET', path)
        self.assertFalse(captured)
        client.request('GET', path)
        client.request('POST', path, body={'id': '4dd697b2-e207-42c0-91a6-33e4f35da831'})
        self.assertEqual(len(captured), 2)
        self.assertTrue(all('authorization' not in request.headers for request in captured))

    def test_access_check_is_human_bound_and_does_not_leak_bearer(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        with self.assertRaises(CloudError):
            client.request('GET', 'identity/access')
        self.assertEqual(captured, [])
        client.request('GET', 'identity/access', bearer='synthetic-human-token')
        client.request('GET', 'catalog/nodes')
        self.assertEqual(captured[0].headers['authorization'], 'Bearer synthetic-human-token')
        self.assertNotIn('authorization', captured[1].headers)

    def test_identity_requests_are_bound_to_the_provisioned_https_origin(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        for settings, expected in (
            (replace(self.settings, url='https://unexpected.example.test'), 'api_url_untrusted'),
            (replace(self.settings, url='https://localhost:8443'), 'api_url_untrusted'),
            (replace(self.settings, trusted_origin=''), 'api_trusted_origin_missing'),
        ):
            client = self.client(httpx.MockTransport(handle), settings)
            with self.assertRaisesRegex(CloudError, expected):
                client.request('GET', 'identity/access', bearer='synthetic-human-token')
            with self.assertRaisesRegex(CloudError, expected):
                client.request('POST', 'identity/recovery', body={'username': 'synthetic'})
        self.assertEqual(captured, [])
        self.client(httpx.MockTransport(handle)).request(
            'GET', 'identity/access', bearer='synthetic-human-token')
        self.assertEqual(captured[0].url.host, 'localhost')

    def test_login_lock_uses_only_the_exact_human_operation_paths(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        read = 'identity/users/synthetic-user/login-lock'
        write = 'identity/operations/unlock'
        for method, path in [('GET', read), ('POST', write)]:
            with self.assertRaises(CloudError) as error:
                client.request(method, path)
            self.assertEqual(error.exception.code, 'user_identity_required')
        for path in (read + '/sub', read + '?user=other', 'identity/users/../login-lock'):
            with self.assertRaises(CloudError) as error:
                client.request('GET', path, bearer='synthetic-human-token')
            self.assertEqual(error.exception.code, 'api_operation_invalid')
        self.assertEqual(captured, [])
        client.request('GET', read, bearer='synthetic-human-token')
        client.request('POST', write, bearer='synthetic-human-token')
        self.assertEqual([(request.method, request.url.path) for request in captured],
                         [('GET', '/api/v1/' + read), ('POST', '/api/v1/' + write)])
        self.assertTrue(all(request.headers['authorization'] == 'Bearer synthetic-human-token' for request in captured))

    def test_gateway_recovery_enrollment_uses_only_the_trusted_mtls_endpoint(self):
        requests = []

        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={'state': 'enrolled'}, headers=IDENTITY_HEADERS)

        path = 'devices/gateway-recovery-enrollments'
        client = self.client(httpx.MockTransport(handle))
        with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
            client.request('GET', path)
        with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
            client.request('POST', path, params={'deployment': 'other'}, body={})
        with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
            client.request('POST', path + '/other', body={})
        untrusted = self.client(httpx.MockTransport(handle), replace(self.settings, trusted_origin=''))
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            untrusted.request('POST', path, body={})
        self.assertEqual(requests, [])
        self.assertEqual(client.request('POST', path, body={}), {'state': 'enrolled'})
        self.assertEqual(requests[0].url.path, '/api/v1/' + path)
        self.assertNotIn('authorization', requests[0].headers)
        invitation = path + '/invitation'
        with self.assertRaisesRegex(CloudError, 'user_identity_required'):
            client.request('POST', invitation, body={})
        client.request('POST', invitation, body={}, bearer='fixture')
        self.assertEqual(requests[-1].url.path, '/api/v1/' + invitation)
        transition = path + '/3/transition'
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            untrusted.request('POST', transition, body={})
        client.request('POST', transition, body={})
        self.assertNotIn('authorization', requests[-1].headers)
        client.request('POST', transition, body={}, bearer='fixture')
        self.assertEqual(requests[-1].url.path, '/api/v1/' + transition)
        self.assertEqual(requests[-1].headers['authorization'], 'Bearer fixture')
        observations = path + '/observations'
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            untrusted.request('POST', observations, body={})
        client.request('POST', observations, body={})
        self.assertEqual(requests[-1].url.path, '/api/v1/' + observations)
        self.assertNotIn('authorization', requests[-1].headers)

    def test_gateway_radio_reservation_uses_only_the_current_mtls_identity(self):
        requests = []

        def handle(request):
            requests.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)

        path = 'devices/gateway-radio-sessions/reserve'
        client = self.client(httpx.MockTransport(handle))
        for method, route, options in (
                ('GET', path, {}), ('POST', path + '/other', {'body': {}}),
                ('POST', path, {'body': {}, 'params': {}}), ('POST', path, {'body': {}, 'bearer': 'synthetic'}),
                ('POST', path, {'body': {}, 'actor': 'a' * 64})):
            with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
                client.request(method, route, **options)
        untrusted = self.client(httpx.MockTransport(handle), replace(self.settings, trusted_origin=''))
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            untrusted.request('POST', path, body={})
        self.assertEqual(requests, [])
        self.assertEqual(client.request('POST', path, body={}), {})
        self.assertEqual(requests[0].url.path, '/api/v1/' + path)
        self.assertNotIn('authorization', requests[0].headers)

    def test_replacement_signing_operations_use_the_authorized_gateway_and_operator(self):
        captured = []

        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)

        client = self.client(httpx.MockTransport(handle))
        endpoint = 'node-replacement-tickets'
        operation = f'{endpoint}/operations/{"8" * 32}'
        with self.assertRaisesRegex(CloudError, 'user_identity_required'):
            client.request('POST', f'{operation}/mqtt-commit', body={})
        with self.assertRaisesRegex(CloudError, 'operator_identity_invalid'):
            client.request('POST', f'{operation}/welcome', body={})
        for path in (operation + '/mqtt-commit/extra', operation + '/begin', endpoint + '/operations/' + 'Z' * 32 + '/commit'):
            with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
                client.request('POST', path, body={}, bearer='fixture')
        with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
            client.request('GET', f'{endpoint}/authority', params={'scope': 'other'})
        untrusted = self.client(httpx.MockTransport(handle), replace(self.settings, trusted_origin=''))
        with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
            untrusted.request('GET', f'{endpoint}/authority')
        self.assertEqual(captured, [])
        client.request('GET', f'{endpoint}/authority')
        client.request('POST', f'{operation}/relay-admission', body={}, actor='9' * 64)
        client.request('POST', f'{operation}/mqtt-commit', body={}, bearer='fixture')
        self.assertNotIn('authorization', captured[0].headers)
        self.assertEqual(captured[1].headers['x-modulinkr-actor'], '9' * 64)
        self.assertNotIn('authorization', captured[1].headers)
        self.assertEqual(captured[2].headers['authorization'], 'Bearer fixture')

        for action in ('prepare', 'commit'):
            path = f'{operation}/mqtt-resume/{action}'
            with self.assertRaisesRegex(CloudError, 'user_identity_required'):
                client.request('POST', path, body={})
            with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
                client.request('POST', path, body={}, bearer='fixture', params={'scope': 'other'})
            with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
                client.request('GET', path, bearer='fixture')
            client.request('POST', path, body={}, bearer='fixture')
            self.assertEqual(captured[-1].headers['authorization'], 'Bearer fixture')
        with self.assertRaisesRegex(CloudError, 'api_operation_invalid'):
            client.request('POST', f'{operation}/mqtt-resume/status', body={}, bearer='fixture')

    def test_identity_history_allows_only_exact_bearer_read_without_parameters(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        with self.assertRaises(CloudError) as no_session:
            client.request('GET', 'identity/history')
        self.assertEqual(no_session.exception.code, 'user_identity_required')
        for method, path, options in (
            ('POST', 'identity/history', {}),
            ('GET', 'identity/history?subject=other', {}),
            ('GET', 'identity/history/other', {}),
            ('GET', 'identity/history', {'params': {'subject': 'other'}}),
            ('GET', 'identity/history', {'body': {'subject': 'other'}}),
        ):
            with self.subTest(path=path, options=options), self.assertRaises(CloudError) as disallowed:
                client.request(method, path, bearer='synthetic-human-token', **options)
            self.assertEqual(disallowed.exception.code, 'api_operation_invalid')
        self.assertEqual(captured, [])
        client.request('GET', 'identity/history', bearer='synthetic-human-token')
        client.request('GET', 'catalog/nodes')
        self.assertEqual(captured[0].url.path, '/api/v1/identity/history')
        self.assertEqual(captured[0].url.query, b'')
        self.assertEqual(captured[0].headers['authorization'], 'Bearer synthetic-human-token')
        self.assertNotIn('authorization', captured[1].headers)

    def test_smtp_accepts_only_exact_routes_with_the_human_session_bearer(self):
        captured = []
        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)
        client = self.client(httpx.MockTransport(handle))
        routes = [('GET', 'smtp'), ('POST', 'smtp'), ('POST', 'smtp/test')]
        for method, path in routes:
            with self.subTest(method=method, path=path), self.assertRaises(CloudError) as error:
                client.request(method, path)
            self.assertEqual(error.exception.code, 'user_identity_required')
        for method, path in [('GET', 'smtp/test'), ('POST', 'smtp/test?extra=1'), ('POST', 'smtp/other')]:
            with self.subTest(method=method, path=path), self.assertRaises(CloudError) as error:
                client.request(method, path, bearer='synthetic-human-token')
            self.assertEqual(error.exception.code, 'api_operation_invalid')
        self.assertEqual(captured, [])
        for method, path in routes:
            client.request(method, path, bearer='synthetic-human-token')
        client.request('GET', 'catalog/nodes')
        self.assertEqual([(request.method, request.url.path) for request in captured[:3]],
                         [(method, '/api/v1/' + path) for method, path in routes])
        self.assertTrue(all(request.headers['authorization'] == 'Bearer synthetic-human-token' for request in captured[:3]))
        self.assertNotIn('authorization', captured[3].headers)

    def test_alarms_accepts_only_exact_routes_and_scoped_bearer(self):
        captured = []

        def handle(request):
            captured.append(request)
            return httpx.Response(200, json={}, headers=IDENTITY_HEADERS)

        client = self.client(httpx.MockTransport(handle))
        episode = 'alarms/episodes/' + 'a' * 32
        routes = [('GET', 'alarms', None), ('GET', 'alarms/options', None), ('GET', episode, None),
                  ('POST', 'alarms/rules', {'name': 'Gateway offline'}),
                  ('POST', 'alarms/preview', {'name': 'Gateway offline'})]
        for method, path, value in routes:
            with self.subTest(method=method, path=path), self.assertRaises(CloudError) as error:
                client.request(method, path, body=value)
            self.assertEqual(error.exception.code, 'user_identity_required')
        for method, path, options in (
                ('GET', 'alarms/rules', {}), ('POST', episode, {'body': {}}), ('GET', episode + '/detail', {}),
                ('GET', 'alarms/episodes/abc', {}), ('GET', 'alarms/options?target=other', {}),
                ('GET', 'alarms', {'params': {'target': 'other'}}), ('GET', episode, {'body': {}}),
                ('POST', 'alarms/rules', {}), ('GET', 'alarms/preview', {}),
                ('POST', 'alarms/preview/other', {'body': {}}),
                ('POST', 'alarms/preview', {'body': {}, 'params': {'target': 'other'}}),
                ('POST', 'alarms/preview', {})):
            with self.subTest(method=method, path=path), self.assertRaises(CloudError) as error:
                client.request(method, path, bearer='synthetic-human-token', **options)
            self.assertEqual(error.exception.code, 'api_operation_invalid')
        self.assertFalse(captured)
        for method, path, value in routes:
            client.request(method, path, body=value, bearer='synthetic-human-token')
        self.assertEqual([(req.method, req.url.path) for req in captured],
                         [(method, '/api/v1/' + path) for method, path, _ in routes])
        self.assertTrue(all(req.headers['authorization'] == 'Bearer synthetic-human-token' for req in captured))

    def test_export_releases_connection_when_download_is_cancelled(self):
        stream = ChunkStream()
        client = self.client(httpx.MockTransport(lambda request: httpx.Response(200, stream=stream, headers={'content-type': 'text/csv', **IDENTITY_HEADERS})))
        with client.export({}) as response:
            self.assertEqual(next(response.iter_bytes()), b'ts,value\n')
        self.assertTrue(stream.closed)

    def test_csv_rejects_split_truncation_marker_and_broken_transfers(self):
        import asyncio
        from contextlib import contextmanager, nullcontext
        import dataapi
        from starlette.requests import ClientDisconnect

        media = b'application/vnd.modulinkr.csv-stream'
        disposition = 'attachment; filename="modulinkr_test.csv"'
        content = '\ufeffts,valor\r\n1,á€\r\n'.encode()
        terminator = b'\x00MLCSV1:' + b'%016x' % len(content) + b'\x00'

        class Download(ChunkStream):
            def __iter__(self):
                yield content[:-3]
                if not bodies:
                    raise AssertionError('first_chunk_buffered')
                if mode == 'partial':
                    return
                yield content[-3:]
                if mode == 'cut':
                    raise httpx.ReadError('connection_lost')
                if mode == 'truncated':
                    yield b'# trunc'
                    yield b'ado en,500000,filas,,,,,,,,\r\n'

        @contextmanager
        def lease():
            try:
                yield client
            finally:
                released.append(stream.closed)

        async def receive():
            return {'type': 'http.disconnect'}

        async def send(message):
            if message['type'] == 'http.response.start':
                headers.update(message['headers'])
            else:
                if mode == 'cancel':
                    raise OSError('client_closed')
                bodies.append(message)

        def upstream(request):
            return httpx.Response(200, stream=stream, headers={'content-type': 'text/csv',
                                  'content-disposition': disposition, **IDENTITY_HEADERS})

        client = self.client(httpx.MockTransport(upstream))
        for accept in (b'text/csv', media):
            framed = accept == media
            scope = {'type': 'http', 'asgi': {'spec_version': '2.4'}, 'headers': [(b'accept', accept)]}
            for mode, error in [('complete', None), ('truncated', CloudError), ('partial', CloudError),
                                ('cut', httpx.ReadError), ('cancel', ClientDisconnect)]:
                with self.subTest(mode=mode, framed=framed):
                    headers, bodies, released = {}, [], []
                    stream = Download()
                    with patch.object(dataapi.cloud_runtime, 'lease', side_effect=lease):
                        with self.assertRaises(error) if error else nullcontext():
                            asyncio.run(dataapi.CloudCsvResponse({})(scope, receive, send))
                    self.assertEqual(released, [True])
                    self.assertEqual(any(not m.get('more_body') for m in bodies), error is None)
                    body = b''.join(m['body'] for m in bodies)
                    if framed:
                        self.assertEqual(headers[b'content-type'], media)
                        self.assertEqual(headers[b'cache-control'], b'no-store')
                        self.assertEqual(headers[b'vary'], b'Accept')
                        self.assertNotIn(b'content-disposition', headers)
                    else:
                        self.assertEqual(headers[b'content-type'], b'text/csv; charset=utf-8')
                        self.assertEqual(headers[b'content-disposition'], disposition.encode())
                    if error:
                        self.assertNotIn(b'\x00MLCSV1:', body)
                    else:
                        self.assertEqual(body, content + (terminator if framed else b''))

    def test_redirect_or_invalid_content_is_rejected(self):
        for response in (httpx.Response(302, headers={'location': 'https://other.test'}),
                         httpx.Response(200, content='<html>', headers={'content-type': 'text/html'})):
            client = self.client(httpx.MockTransport(lambda request: response))
            with self.assertRaises(CloudError): client.request('GET', 'catalog/nodes')

    def test_url_credentials_query_and_unprotected_key_are_rejected(self):
        for url in ('http://localhost', 'https://name:password@localhost', 'https://localhost/?query=1',
                    'https://localhost/#fragment', 'https://localhost/private', 'https://localhost\n',
                    'https://$(command).test', 'https://`command`.test', 'https://[invalid'):
            with self.assertRaises(CloudError): CloudSettings(url, self.certificate, self.key).base_url()
        Path(self.key).chmod(0o644)
        with self.assertRaises(CloudError): self.client()

    def test_valid_tls_cannot_select_a_different_gateway_or_deployment(self):
        for headers in ({}, {**IDENTITY_HEADERS, 'x-modulinkr-deployment-id': 'aabbccddeeff'},
                        {**IDENTITY_HEADERS, 'x-modulinkr-gateway-uid': 'aabbccddeeff'}):
            client = self.client(httpx.MockTransport(lambda request: httpx.Response(200, json=[], headers=headers)))
            with self.assertRaises(CloudError) as error: client.request('GET', 'catalog/nodes')
            self.assertEqual(error.exception.code, 'api_deployment_mismatch')

    def test_url_change_retires_connection_only_after_its_active_download_finishes(self):
        manager = SharedCloudClient()
        self.addCleanup(manager.close)
        factory = lambda settings: CloudClient(settings, httpx.MockTransport(lambda request: httpx.Response(200, json=[], headers=IDENTITY_HEADERS)))
        with patch('cloud_client.CloudClient', side_effect=factory):
            with manager.lease(self.settings, expected_uid='112233445566') as first:
                with manager.lease(self.settings) as same: self.assertIs(same, first)
                with manager.lease(replace(self.settings, url='https://other.test')) as second:
                    self.assertIsNot(first, second)
                    self.assertFalse(first.session.is_closed)
                    self.assertEqual(first.request('GET', 'catalog/nodes'), [])
                self.assertFalse(first.session.is_closed)
            self.assertTrue(first.session.is_closed)
            self.assertFalse(second.session.is_closed)

    def test_certificate_rotation_reloads_identity_without_closing_an_active_connection(self):
        manager = SharedCloudClient()
        self.addCleanup(manager.close)
        factory = lambda settings: CloudClient(settings, httpx.MockTransport(lambda request: httpx.Response(200, json=[], headers=IDENTITY_HEADERS)))
        with patch('cloud_client.CloudClient', side_effect=factory):
            with manager.lease(self.settings) as first:
                self.authority.issue('gateway-api-112233445566')
                with manager.lease(self.settings) as second:
                    self.assertNotEqual(first.identity['fingerprint'], second.identity['fingerprint'])
                    self.assertFalse(first.session.is_closed)
            self.assertTrue(first.session.is_closed)
            with self.assertRaises(CloudError):
                with manager.lease(self.settings, expected_uid='aabbccddeeff'): pass

    def test_real_mutual_tls_reuses_https_and_rejects_wrong_ca_hostname_and_client(self):
        cert, key = self.authority.issue('server', server=True)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.requests = []
        server.daemon_threads = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        context.load_verify_locations(str(self.authority.root))
        context.verify_mode = ssl.CERT_REQUIRED
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        worker.start()
        try:
            url = 'https://localhost:' + str(server.server_address[1])
            settings = CloudSettings(url, self.certificate, self.key, str(self.authority.root))
            client = self.client(settings=settings)
            self.assertEqual(client.request('GET', 'catalog/nodes'), [])
            self.assertEqual(client.request('GET', 'catalog/nodes'), [])
            self.assertEqual(server.requests[0][0], server.requests[1][0])
            self.assertIsNotNone(server.requests[0][1])
            with client.export({}) as response: self.assertEqual(response.read(), b'ts,value\n1,2\n')
            other = Path(self.directory.name) / 'other'
            other.mkdir(mode=0o700)
            unrelated = TestAuthority(other)
            unrelated_cert, unrelated_key = unrelated.issue('unrelated')
            for wrong in (CloudSettings(url.replace('localhost', '127.0.0.1'), self.certificate, self.key, str(self.authority.root)),
                          CloudSettings(url, self.certificate, self.key, str(unrelated.root)),
                          CloudSettings(url, unrelated_cert, unrelated_key, str(self.authority.root)),
                          CloudSettings(url, cert, key, str(self.authority.root))):
                with self.assertRaises(CloudError): self.client(settings=wrong).request('GET', 'catalog/nodes')
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)


if __name__ == '__main__': unittest.main()
