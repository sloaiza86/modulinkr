"""Autenticación, aislamiento de finalidad y revisión de operaciones sensibles."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import quote
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.issuer import certificate_subject, validate_request, validate_certificate


class CertificateFactory:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'test-authority')])

    def root(self):
        now = datetime.now(timezone.utc)
        return (x509.CertificateBuilder().subject_name(self.name).issuer_name(self.name)
            .public_key(self.key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
            .sign(self.key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())

    def request(self, uid, purpose, ca=False):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, certificate_subject(uid, purpose))])
        builder = x509.CertificateSigningRequestBuilder().subject_name(name)
        if ca:
            builder = builder.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        return key, builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()

    def sign(self, csr, expired=False, server=False):
        request = x509.load_pem_x509_csr(csr.encode())
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(request.subject).issuer_name(self.name)
                .public_key(request.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=2)).not_valid_after(now + timedelta(days=-1 if expired else 2))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
                .sign(self.key, hashes.SHA256()))
        return cert.public_bytes(serialization.Encoding.PEM).decode()

    def identity(self, uid, purpose, **options):
        _, csr = self.request(uid, purpose)
        return self.sign(csr, **options)


class NoDatabase:
    def __init__(self): self.calls = 0
    def connection(self, deployment):
        self.calls += 1
        raise AssertionError('Unexpected database access')
    def close(self): pass


class LocalIssuer:
    def __init__(self, factory): self.factory, self.calls = factory, 0
    def issue(self, csr, uid, purpose):
        self.calls += 1
        validate_request(csr, uid, purpose)
        return self.factory.sign(csr)
    def close(self): pass


class SecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.factory = CertificateFactory()

    def setUp(self, *, initial_gateway=False):
        self.directory = tempfile.TemporaryDirectory(prefix='modulinkr-api-test-')
        self.addCleanup(self.directory.cleanup)
        ca_root = Path(self.directory.name) / 'root.pem'
        ca_root.write_text(self.factory.root())
        self.settings = Settings(str(Path(self.directory.name) / 'registry.sqlite'), secrets.token_urlsafe(48), ca_root=str(ca_root))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.database = NoDatabase()
        self.issuer = LocalIssuer(self.factory)
        self.deployment = '010203040506'
        self.uid = self.deployment if initial_gateway else 'aabbccddeeff'
        self.pem = self.factory.identity(self.uid, 'gateway_api')
        self.fingerprint = self.registry.register(self.pem, self.uid, self.deployment, 'gateway_api')
        self.app = create_app(self.settings, self.database, self.registry, self.issuer,
            mqtt_endpoint={'host': 'broker.example.test', 'port': 8883, 'server_ca': ca_root.read_text()})
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.headers = {'x-modulinkr-proxy-key': self.settings.proxy_secret,
                        'x-modulinkr-client-verify': 'SUCCESS', 'x-modulinkr-client-cert': quote(self.pem),
                        'x-modulinkr-actor': hashlib.sha256(secrets.token_bytes(32)).hexdigest()}

    def test_missing_proxy_or_client_identity_is_rejected_before_database(self):
        for headers in ({}, {**self.headers, 'x-modulinkr-proxy-key': ''},
                        {**self.headers, 'x-modulinkr-proxy-key': b'\xe9'},
                        {**self.headers, 'x-modulinkr-client-verify': 'NONE'},
                        {**self.headers, 'x-modulinkr-client-cert': ''}):
            response = self.client.get('/api/v1/catalog/nodes', headers=headers)
            self.assertEqual(response.status_code, 401)
        self.assertEqual(self.database.calls, 0)

    def test_user_management_requires_both_gateway_certificate_and_human_bearer(self):
        service = MagicMock()
        service.read.return_value = {'actorId':'synthetic-human'}
        self.app.state.user_management = service
        for headers in ({'authorization':'Bearer synthetic-human'}, self.headers,
                        {**self.headers,'authorization':'Basic synthetic-human'}):
            self.assertEqual(self.client.get('/api/v1/identity/me',headers=headers).status_code,401)
        service.read.assert_not_called()
        result = self.client.get('/api/v1/identity/me',headers={**self.headers,'authorization':'Bearer synthetic-human'})
        self.assertEqual(result.status_code,200,result.text)
        token, gateway = service.read.call_args.args
        self.assertEqual(token,'synthetic-human')
        self.assertEqual(gateway.deployment_id,self.deployment)

    def test_access_requires_gateway_identity_and_human_bearer(self):
        service = MagicMock()
        service.access.return_value = {'canManage': False, 'permissions': ['readings.view'], 'policy': {}}
        self.app.state.user_management = service
        for headers in ({'authorization': 'Bearer synthetic-human'}, self.headers,
                        {**self.headers, 'authorization': 'Basic synthetic-human'}):
            self.assertEqual(self.client.get('/api/v1/identity/access', headers=headers).status_code, 401)
        service.access.assert_not_called()
        result = self.client.get('/api/v1/identity/access', headers={**self.headers, 'authorization': 'Bearer synthetic-human'})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(service.access.call_args.args[1].deployment_id, self.deployment)
        service.read.assert_not_called()

    def test_login_lock_routes_require_gateway_and_delegate_only_the_selected_account(self):
        service = MagicMock()
        status = {'state': 'temporary', 'until': 1900000000, 'can_unlock': True}
        service.login_lock.return_value = status
        service.mutate.return_value = {'revision': 3}
        self.app.state.user_management = service
        path = '/api/v1/identity/users/selected/login-lock'
        operation = '/api/v1/identity/operations/unlock'
        payload = {'revision': 2, 'data': {}, 'subject': 'selected'}
        for incomplete in ({'authorization': 'Bearer admin'}, self.headers):
            self.assertEqual(self.client.get(path, headers=incomplete).status_code, 401)
            self.assertEqual(self.client.post(operation, headers=incomplete, json=payload).status_code, 401)
        service.login_lock.assert_not_called()
        service.mutate.assert_not_called()
        headers = {**self.headers, 'authorization': 'Bearer admin'}
        self.assertEqual(self.client.get(path, headers=headers).json(), status)
        self.assertEqual(self.client.post(operation, headers=headers, json=payload).json(), {'revision': 3})
        token, gateway, subject = service.login_lock.call_args.args
        self.assertEqual((token, gateway.deployment_id, subject), ('admin', self.deployment, 'selected'))
        service.mutate.assert_called_once_with('admin', gateway, 'unlock', {'revision': 2, 'data': {}}, 'selected')

    def test_recovery_is_certificate_bound_without_requiring_a_human_session(self):
        service = MagicMock(); service.recovery_policy.return_value = {'emailDelivery':'available'}
        self.app.state.user_management = service
        payload = dict(clientId='gateway',email='synthetic@example.invalid',bucket='synthetic-bucket')
        self.assertEqual(self.client.post('/api/v1/identity/recovery',json=payload).status_code,401)
        service.recover.assert_not_called()
        response = self.client.post('/api/v1/identity/recovery',headers=self.headers,json=payload)
        self.assertEqual(response.json(),{'accepted':True})
        self.assertEqual(service.recover.call_args.args[0].deployment_id,self.deployment)

    def test_identity_operations_reject_open_or_malformed_envelopes(self):
        service = MagicMock(); self.app.state.user_management = service
        for value in ([], {'revision':1,'data':{},'administrator':True}):
            result = self.client.post('/api/v1/identity/operations/account',headers={**self.headers,'authorization':'Bearer synthetic'},json=value)
            self.assertEqual(result.status_code,400,result.text)
        service.mutate.assert_not_called()

    def test_partial_supervision_preserves_connection_without_exposing_query_details(self):
        connection=MagicMock()
        connection.__enter__.return_value=connection
        connection.cursor.return_value.__enter__.return_value.execute.side_effect=RuntimeError('private_query_detail')
        with patch.object(self.database,'connection',return_value=connection):
            response=self.client.get('/api/v1/system/status',headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.headers['x-modulinkr-gateway-uid'],self.uid)
        self.assertEqual(response.headers['x-modulinkr-deployment-id'],self.deployment)
        status=response.json()
        self.assertTrue(status['connected'])
        self.assertFalse(status['current'])
        self.assertEqual(status['error_code'],'system_status_incomplete')
        self.assertIsNone(status['size'])
        self.assertNotIn('private_query_detail',response.text)
        connection.__exit__.assert_called_once()

    def test_unregistered_and_mqtt_certificates_cannot_use_the_api(self):
        unknown = self.factory.identity('112233445566', 'gateway_api')
        mqtt = self.factory.identity(self.uid, 'supernode_mqtt')
        self.registry.register(mqtt, self.uid, self.deployment, 'supernode_mqtt')
        for pem in (unknown, mqtt):
            response = self.client.get('/api/v1/openapi.json', headers={**self.headers, 'x-modulinkr-client-cert': quote(pem)})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.database.calls, 0)

    def test_expired_certificate_and_duplicate_proxy_headers_are_rejected(self):
        expired = self.factory.identity(self.uid, 'gateway_api', expired=True)
        self.registry.register(expired, self.uid, self.deployment, 'gateway_api')
        response = self.client.get('/api/v1/openapi.json', headers={**self.headers, 'x-modulinkr-client-cert': quote(expired)})
        self.assertEqual(response.status_code, 401)
        response = self.client.get('/api/v1/openapi.json', headers=[*self.headers.items(), ('X-Modulinkr-Client-Verify', 'SUCCESS')])
        self.assertEqual(response.status_code, 401)

    def test_revocation_applies_to_existing_http_client_and_cannot_be_undone_by_register(self):
        self.assertEqual(self.client.get('/api/v1/openapi.json', headers=self.headers).status_code, 200)
        self.registry.revoke(self.fingerprint)
        self.assertEqual(self.client.get('/api/v1/openapi.json', headers=self.headers).status_code, 403)
        with self.assertRaises(ApiError): self.registry.register(self.pem, self.uid, self.deployment, 'gateway_api')

    def test_openapi_has_english_operations_and_no_database_or_deployment_selectors(self):
        response = self.client.get('/api/v1/openapi.json', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        self.assertIn('/api/v1/measurements/export', schema['paths'])
        for path, operations in schema['paths'].items():
            self.assertNotIn('cuarentena', path)
            for operation in operations.values():
                self.assertRegex(operation['operationId'], '^[a-z][a-z0-9_]+$')
                self.assertFalse({'schema', 'sql', 'deployment_id', 'desde', 'hasta', 'motivo'} &
                                 {parameter['name'] for parameter in operation.get('parameters', [])})

    def test_invalid_inputs_do_not_open_database_connections(self):
        for path in ('/api/v1/measurements/series?channels=1&start=bad&end=bad',
                     '/api/v1/measurements/series?channels=0&start=2026-01-01&end=2026-01-02',
                     '/api/v1/measurements/series?channels=9223372036854775808&start=2026-01-01&end=2026-01-02',
                     '/api/v1/measurements/series?channels=1&start=2026-01-01&end=2026-01-02&source=invalid',
                     '/api/v1/events?uid=bad', '/api/v1/events?before=nan,123',
                     '/api/v1/quarantine/records?limit=1000000'):
            self.assertIn(self.client.get(path, headers=self.headers).status_code, (400, 422))
        self.assertEqual(self.database.calls, 0)

    def test_enrollment_is_idempotent_and_never_requests_a_private_key(self):
        _, csr = self.factory.request('112233445566', 'supernode_mqtt')
        body = dict(request_id=uuid4().hex, device_uid='112233445566', publisher_id=7, csr=csr)
        refused = self.client.post('/api/v1/devices/enrollments', headers=self.headers, json=body)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()['error']['code'], 'gateway_identity_retired')
        self.assertEqual(self.issuer.calls, 0)
        original = self.factory.identity(self.deployment, 'gateway_api')
        self.registry.register(original, self.deployment, self.deployment, 'gateway_api')
        headers = {**self.headers, 'x-modulinkr-client-cert': quote(original)}
        first = self.client.post('/api/v1/devices/enrollments', headers=headers, json=body)
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post('/api/v1/devices/enrollments', headers=headers, json=body)
        self.assertEqual(second.json()['certificate'], first.json()['certificate'])
        self.assertEqual(self.issuer.calls, 1)
        self.assertEqual(first.json()['state'], 'issued')
        self.assertNotIn('PRIVATE KEY', first.text)
        changed = self.client.post('/api/v1/devices/enrollments', headers={**headers, 'x-modulinkr-actor': '0' * 64}, json=body)
        self.assertEqual(changed.status_code, 409)

    def test_unauthorized_enrollment_or_privileged_csr_is_rejected(self):
        for uid, purpose, ca in ((self.uid, 'gateway_api', False), ('112233445566', 'supernode_mqtt', True)):
            _, csr = self.factory.request(uid, purpose, ca=ca)
            response = self.client.post('/api/v1/devices/enrollments', headers=self.headers,
                json=dict(request_id=uuid4().hex, device_uid=uid, publisher_id=7, csr=csr))
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.issuer.calls, 0)

    def test_issued_certificate_must_match_key_identity_and_purpose(self):
        _, csr_pem = self.factory.request('112233445566', 'supernode_mqtt')
        csr = validate_request(csr_pem, '112233445566', 'supernode_mqtt')
        pem = self.factory.sign(csr_pem)
        validate_certificate(pem, csr, '112233445566', 'supernode_mqtt')
        for wrong in (self.factory.identity('112233445566', 'supernode_mqtt'), self.factory.sign(csr_pem, server=True)):
            with self.assertRaises(ApiError): validate_certificate(wrong, csr, '112233445566', 'supernode_mqtt')

    def test_registry_cannot_assign_an_api_purpose_to_a_mqtt_certificate(self):
        mqtt = self.factory.identity(self.uid, 'supernode_mqtt')
        with self.assertRaises(ValueError): self.registry.register(mqtt, self.uid, self.deployment, 'gateway_api')

    def test_deletion_plans_survive_restart_and_bind_actor_scope_and_single_use(self):
        token = self.registry.prepare_deletion('actor', self.deployment, 'selected', [1, 3])
        restored = IdentityRegistry(self.settings.registry_path)
        with self.assertRaises(ApiError): restored.consume_deletion(token, 'other', self.deployment)
        with self.assertRaises(ApiError): restored.consume_deletion(token, 'actor', self.uid)
        self.assertEqual(restored.consume_deletion(token, 'actor', self.deployment)['ids'], [1, 3])
        with self.assertRaises(ApiError): restored.consume_deletion(token, 'actor', self.deployment)
        with self.registry.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM deletion_plans').fetchone()[0], 0)


if __name__ == '__main__': unittest.main()
