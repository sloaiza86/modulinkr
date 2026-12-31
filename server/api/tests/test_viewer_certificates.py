"""Emisión del visor con mTLS sintético y certificados temporales."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi.testclient import TestClient

from test_security import CertificateFactory, LocalIssuer, NoDatabase
from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.viewer_certificates import ViewerCertificatePolicy, load_viewer_policy
from api.viewer_issuer import ViewerCertificate, ViewerStepIssuer, validate_viewer_csr

UID = '112233445566'
HOST = 'gateway.example.test'
ADDRESS = '192.0.2.10'
REQUESTS = '/api/v1/certificates/viewer/requests'
STATUS = '/api/v1/certificates/viewer'


def make_request(dns=(HOST,), ips=(), *, extra_extension=False, subject=HOST, critical=False):
    key = ec.generate_private_key(ec.SECP256R1())
    names = [x509.DNSName(name) for name in dns] + [x509.IPAddress(ip_address(address)) for address in ips]
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([] if subject is None else [x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
           .add_extension(x509.SubjectAlternativeName(names), critical=critical))
    if extra_extension:
        csr = csr.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    return csr.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


class ViewerCertificateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = CertificateFactory()
        cls.other_authority = CertificateFactory()
        cls.other_root = cls.other_authority.root()
        cls.gateway = cls.authority.identity(UID, 'gateway_api')
        cls.mqtt = cls.authority.identity(UID, 'gateway_mqtt')

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.ca = root / 'root.pem'
        self.ca.write_text(self.authority.root())
        self.settings = Settings(str(root / 'identities.sqlite'), 'fixture-proxy-secret-' * 2, ca_root=str(self.ca))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.registry.register(self.gateway, UID, UID, 'gateway_api')
        self.registry.register(self.mqtt, UID, UID, 'gateway_mqtt')
        self.database = NoDatabase()
        self.policy = ViewerCertificatePolicy('modulinkr_private', UID, (HOST,), (ADDRESS,))
        self.issuer = Mock()
        self.issuer.issue.side_effect = self.sign
        self.external = Mock()
        self.external.issue.side_effect = self.sign
        self.app = create_app(self.settings, self.database, self.registry, LocalIssuer(self.authority),
                              viewer_policy_loader=lambda: self.policy, viewer_step_issuer=self.issuer,
                              viewer_external_issuer=self.external)
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))

    def headers(self, certificate=None):
        return {'x-modulinkr-proxy-key': self.settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                'x-modulinkr-client-cert': quote(certificate or self.gateway)}

    def sign(self, request_id, csr_pem, policy, *, csr_key=None, extra_san=False,
             use_other_root=False, extra_usage=False, expired=False):
        csr = x509.load_pem_x509_csr(csr_pem.encode())
        authority = self.other_authority if use_other_root else self.authority
        now = datetime.now(timezone.utc)
        names = [x509.DNSName(name) for name in policy.dns_names]
        names.extend(x509.IPAddress(ip_address(address)) for address in policy.ip_addresses)
        if extra_san:
            names.append(x509.DNSName('other.example.test'))
        usage = [ExtendedKeyUsageOID.SERVER_AUTH]
        if extra_usage:
            usage.append(ExtendedKeyUsageOID.CLIENT_AUTH)
        leaf = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(authority.name)
                .public_key(csr_key or csr.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=2)).not_valid_after(now + timedelta(days=-1 if expired else 30))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName(names), critical=not csr.subject)
                .add_extension(x509.ExtendedKeyUsage(usage), critical=False)
                .sign(authority.key, hashes.SHA256()))
        return ViewerCertificate(leaf.public_bytes(serialization.Encoding.PEM).decode(),
                                 self.other_root if use_other_root else self.ca.read_text())

    def post(self, csr=None, request_id=None, headers=None, **extra):
        return self.client.post(REQUESTS, headers=self.headers() if headers is None else headers,
                                json=dict(request_id=request_id or uuid4().hex, csr=csr or make_request(), **extra))

    def test_issues_expected_public_certificate_once_and_preserves_client_registry(self):
        identifier = uuid4().hex
        csr = make_request(ips=(ADDRESS,))
        first = self.post(csr, identifier)
        self.assertEqual(first.status_code, 200, first.text)
        data = first.json()
        self.assertEqual(set(data), {'request_id', 'mode', 'state', 'certificate', 'issuer_root'})
        self.assertEqual(data['state'], 'issued')
        self.assertEqual(self.post(csr, identifier).json(), data)
        self.issuer.issue.assert_called_once_with(identifier, csr, self.policy)
        self.external.issue.assert_not_called()
        leaf = x509.load_pem_x509_certificate(data['certificate'].encode())
        self.assertEqual(set(leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value),
                         {ExtendedKeyUsageOID.SERVER_AUTH})
        with self.registry.connection() as conn:
            recorded = conn.execute('SELECT gateway_uid,mode,serial,fingerprint,dns_names,ip_addresses '
                                    'FROM viewer_certificate_requests').fetchone()
            self.assertEqual(tuple(recorded), (UID, 'modulinkr_private', str(leaf.serial_number),
                                             leaf.fingerprint(hashes.SHA256()).hex(),
                                             json.dumps((HOST,)), json.dumps((ADDRESS,))))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM certificates').fetchone()[0], 2)
        self.assertEqual(self.client.get('/api/v1/identity', headers=self.headers(data['certificate'])).status_code, 401)
        self.assertEqual(self.client.get('/api/v1/identity', headers=self.headers()).status_code, 200)
        self.assertEqual(self.database.calls, 0)
        active = self.client.get(STATUS, headers=self.headers())
        self.assertEqual(active.status_code, 200, active.text)
        public = active.json()['request']
        self.assertEqual(set(public), {'request_id', 'mode', 'created_at', 'issued_at', 'not_before', 'expires_at',
                                      'fingerprint', 'dns_names', 'ip_addresses', 'error_code', 'retry_at', 'state'})
        self.assertEqual((public['request_id'], public['state'], public['fingerprint']),
                         (identifier, 'issued', leaf.fingerprint(hashes.SHA256()).hex()))
        self.assertEqual(public['not_before'], leaf.not_valid_before_utc.timestamp())
        self.assertEqual(public['expires_at'], leaf.not_valid_after_utc.timestamp())

    def test_status_only_shows_the_authenticated_gateway_and_does_not_initialize_storage(self):
        self.assertEqual(self.client.get(STATUS, headers=self.headers()).json(), {'request': None})
        with self.registry.connection() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='viewer_certificate_requests'").fetchone())
        self.assertEqual(self.post().status_code, 200)
        other = '223344556677'
        certificate = self.authority.identity(other, 'gateway_api')
        self.registry.register(certificate, other, other, 'gateway_api')
        self.assertEqual(self.client.get(STATUS, headers=self.headers(certificate)).json(), {'request': None})

    def test_intermediate_chain_is_served_with_leaf_and_separate_trust_anchor(self):
        intermediate = CertificateFactory()
        intermediate.name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'test-intermediate')])
        now = datetime.now(timezone.utc)
        ca = (x509.CertificateBuilder().subject_name(intermediate.name).issuer_name(self.authority.name)
              .public_key(intermediate.key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=90))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
              .sign(self.authority.key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())
        csr = make_request()
        request = x509.load_pem_x509_csr(csr.encode())
        leaf = (x509.CertificateBuilder().subject_name(request.subject).issuer_name(intermediate.name)
                .public_key(request.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
                .sign(intermediate.key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())
        self.issuer.issue.side_effect = None
        root = self.ca.read_text()
        self.issuer.issue.return_value = ViewerCertificate(leaf + ca + root, root)
        result = self.post(csr)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['certificate'], leaf + ca)
        self.assertEqual(result.json()['issuer_root'], root)

    def test_rejects_hosts_roles_and_other_deployments_before_signing(self):
        cases = [
            (401, dict(headers={})),
            (403, dict(headers=self.headers(self.mqtt))),
            (403, dict(csr=make_request(dns=(HOST, 'other.example.test')))),
            (403, dict(csr=make_request(ips=('192.0.2.20',)))),
            (400, dict(csr=make_request(extra_extension=True))),
            (400, dict(csr=make_request(subject='another.example.test'))),
            (422, dict(private_key='untrusted')),
        ]
        for expected, content in cases:
            with self.subTest(expected=expected):
                response = self.post(**content)
                self.assertEqual(response.status_code, expected, response.text)
        self.policy = replace(self.policy, deployment_id='66778899aabb')
        result = self.post()
        self.assertEqual(result.status_code, 403)
        self.assertEqual(result.json(), {'error': {'code': 'viewer_certificate_deployment_mismatch'}})
        self.issuer.issue.assert_not_called()

    def test_long_dns_requires_one_critical_authorized_san_if_subject_is_empty(self):
        host = 'g' * 52 + '.gateway.test'
        self.policy = replace(self.policy, dns_names=(host,), ip_addresses=())
        for dns, addresses, critical, expected in (
                ((host,), (), False, 400),
                ((host, HOST), (), True, 400),
                ((host,), (ADDRESS,), True, 400),
                (('g' * 51 + '.gateway.test',), (), True, 400),
                (('g' * 53 + '.gateway.test',), (), True, 403)):
            with self.subTest(dns=dns):
                result = self.post(make_request(dns, addresses, subject=None, critical=critical))
                self.assertEqual(result.status_code, expected, result.text)
        self.issuer.issue.assert_not_called()
        result = self.post(make_request((host,), subject=None, critical=True))
        self.assertEqual(result.status_code, 200, result.text)
        self.issuer.issue.assert_called_once()

    def test_invalid_issuer_response_never_persists_certificate_and_can_retry(self):
        csr = make_request()
        identifier = uuid4().hex
        for options in ({'extra_san': True}, {'extra_usage': True}, {'expired': True}, {'use_other_root': True},
                        {'csr_key': ec.generate_private_key(ec.SECP256R1()).public_key()}):
            with self.subTest(options=options.keys()):
                self.issuer.issue.side_effect = lambda *args: self.sign(*args, **options)
                response = self.post(csr, identifier)
                self.assertEqual(response.status_code, 502, response.text)
                with self.registry.connection() as conn:
                    row = conn.execute('SELECT certificate,fingerprint,lease FROM viewer_certificate_requests').fetchone()
                    self.assertEqual(tuple(row), (None, None, None))
        self.issuer.issue.side_effect = self.sign
        self.assertEqual(self.post(csr, identifier).status_code, 200)
        self.assertEqual(self.post(make_request(), identifier).status_code, 409)

    def test_concurrent_replay_signs_once(self):
        csr, identifier = make_request(), uuid4().hex
        entered, release = threading.Event(), threading.Event()

        def hold(*args):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('fixture_timeout')
            return self.sign(*args)

        self.issuer.issue.side_effect = hold
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(self.post, csr, identifier)
            try:
                self.assertTrue(entered.wait(2))
                duplicate = self.post(csr, identifier)
                self.assertEqual(duplicate.status_code, 409, duplicate.text)
                self.assertEqual(duplicate.json(), {'error': {'code': 'viewer_certificate_request_in_progress'}})
            finally:
                release.set()
            done = first.result(timeout=3)
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(self.post(csr, identifier).json(), done.json())
        self.issuer.issue.assert_called_once()

    def test_organization_uses_adapter_and_matches_authorized_subset(self):
        self.policy = replace(self.policy, mode='organization')
        csr = make_request()
        index = uuid4().hex
        self.external.issue.side_effect = ApiError(409, 'viewer_organization_certificate_pending')
        self.assertEqual(self.post(csr, index).status_code, 409)
        self.external.issue.side_effect = self.sign
        first = self.post(csr, index)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()['mode'], 'organization')
        self.assertEqual(self.external.issue.call_args.args, (index, csr, replace(self.policy, ip_addresses=())))
        self.issuer.issue.assert_not_called()

    def test_public_adapter_cannot_supply_a_private_root(self):
        self.policy = replace(self.policy, mode='public_acme')
        csr, identifier = make_request(), uuid4().hex
        self.assertEqual(self.post(csr, identifier).json(), {'request_id': identifier, 'mode': 'public_acme', 'state': 'pending'})
        response = self.post(csr, identifier)
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(self.client.get(STATUS, headers=self.headers()).json()['request']['state'], 'failed')
        self.assertEqual(self.external.issue.call_count, 1)
        self.issuer.issue.assert_not_called()

    def test_acme_uses_one_background_request_and_replays_the_signed_public_chain(self):
        self.policy = replace(self.policy, mode='public_acme')
        csr, identifier = make_request(), uuid4().hex
        entered, release = threading.Event(), threading.Event()

        def hold(*args):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('fixture_timeout')
            return replace(self.sign(*args), issuer_root=None)

        self.external.issue.side_effect = hold
        with patch('api.viewer_issuer._verify_chain') as verify, ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(self.post, csr, identifier)
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(self.client.get(STATUS, headers=self.headers()).json()['request']['state'], 'requested')
                pending = self.post(csr, identifier)
                self.assertEqual(pending.status_code, 200, pending.text)
                self.assertEqual(pending.json(), {'request_id': identifier, 'mode': 'public_acme', 'state': 'pending'})
                self.assertEqual(self.post(make_request(), identifier).status_code, 409)
                competing = self.post(csr)
                self.assertEqual(competing.status_code, 409, competing.text)
                self.assertEqual(competing.json(), {'error': {'code': 'viewer_certificate_request_in_progress'}})
            finally:
                release.set()
            self.assertEqual(first.result(timeout=3).json(), pending.json())
            issued = self.post(csr, identifier)
            self.assertEqual(issued.status_code, 200, issued.text)
            self.assertEqual((issued.json()['state'], issued.json()['issuer_root']), ('issued', None))
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(verify.call_args.args[1], [])
        self.external.issue.assert_called_once()

    def test_step_binds_token_to_csr_and_uses_dedicated_provisioner(self):
        password = self.ca.parent / 'viewer-password'
        password.write_text('synthetic-fixture')
        password.chmod(0o600)
        csr = make_request(ips=(ADDRESS,))
        token = 'synthetic-token'
        result = self.sign(None, csr, self.policy)
        response = Mock(status_code=201)
        response.json.return_value = {'crt': result.certificate, 'ca': self.ca.read_text()}
        with patch('api.viewer_issuer.subprocess.run',
                   return_value=subprocess.CompletedProcess([], 0, stdout=token)) as process, \
             patch('api.viewer_issuer.httpx.Client') as client:
            session = client.return_value.__enter__.return_value
            session.post.return_value = response
            issued = ViewerStepIssuer(self.settings, password_file=password).issue(uuid4().hex, csr, self.policy)
        args = process.call_args.args[0]
        self.assertIn('viewer_https', args)
        self.assertIn('--cnf-file', args)
        self.assertEqual([args[index + 1] for index, value in enumerate(args) if value == '--san'], [HOST, ADDRESS])
        self.assertNotIn(token, args)
        self.assertEqual(session.post.call_args.kwargs['json'], {'csr': csr, 'ott': token, 'notAfter': '8760h'})
        self.assertEqual(issued.issuer_root, self.ca.read_text())
        self.assertEqual(validate_viewer_csr(csr, self.policy)[1:], ((HOST,), (ADDRESS,)))


class ViewerPolicyTests(unittest.TestCase):
    def test_policy_protection_rejects_symlink_and_group_writable_file(self):
        path = Path(self.enterContext(TemporaryDirectory())) / 'policy.json'
        path.write_text(json.dumps(dict(mode='modulinkr_private', deployment_id=UID,
                                       dns_names=[HOST.upper()], ip_addresses=[ADDRESS])))
        path.chmod(0o640)
        self.assertEqual(load_viewer_policy(path, owner=os.getuid()),
                         ViewerCertificatePolicy('modulinkr_private', UID, (HOST,), (ADDRESS,)))
        link = path.with_name('link.json')
        link.symlink_to(path)
        path.chmod(0o660)
        for invalid in (path, link):
            with self.assertRaises(ApiError) as error:
                load_viewer_policy(invalid, owner=os.getuid())
            self.assertEqual(error.exception.detail, 'viewer_certificate_policy_invalid')


if __name__ == '__main__':
    unittest.main()
