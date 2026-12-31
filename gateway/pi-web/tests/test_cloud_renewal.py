"""Renovación HTTPS real, fallos seguros y continuidad del cliente de consultas."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB / 'tests'), str(WEB.parents[1] / 'server/api/tests'), str(WEB.parents[1] / 'server')]
from test_cloud_client import TestAuthority
from test_security import NoDatabase
from api.app import create_app
from api.configuration import Settings
from api.identities import IdentityRegistry
from api.issuer import validate_request
from cloud_client import CloudClient, CloudError, CloudSettings, SharedCloudClient, certificate_identity
from cloud_identity import activate_certificate, create_request
from cloud_renewal import (main, remember_issuer_root, renew_identity, renewal_lock, root_for_active_certificate,
                           root_for_renewal)
from certificate_root_transition import sign as sign_issuer_transition

UID = '112233445566'


class GatewayIssuerTrustTests(unittest.TestCase):
    @staticmethod
    def certificate(label, key, signer=None, *, ca=True):
        name = x509.Name.from_rfc4514_string('CN=' + label)
        authority, authority_key = signer or (None, key)
        now = datetime.now(timezone.utc)
        return (x509.CertificateBuilder().subject_name(name).issuer_name(authority.subject if authority else name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=120)).add_extension(x509.BasicConstraints(ca=ca, path_length=None), True)
                .sign(authority_key, hashes.SHA256()))

    @staticmethod
    def key():
        return ec.generate_private_key(ec.SECP256R1())

    def test_new_root_requires_the_old_issuer_signature_and_applies_only_to_the_candidate_fingerprint(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root_key, issuer_key, next_key = self.key(), self.key(), self.key()
        root = self.certificate('Current root', root_key)
        issuer = self.certificate('Current issuer', issuer_key, (root, root_key))
        leaf = self.certificate('Active identity', self.key(), (issuer, issuer_key), ca=False)
        upcoming = self.certificate('Next root', next_key)
        root_path = directory / 'issuer-root.pem'
        candidate_path = directory / 'candidate-root.pem'

        def pem(certificate):
            return certificate.public_bytes(serialization.Encoding.PEM)

        original = pem(root)
        chain = pem(leaf) + pem(issuer)
        root_path.write_bytes(original)
        proof = sign_issuer_transition(UID, root, upcoming, issuer, issuer_key)
        result = {'issuer_root': pem(upcoming).decode(), 'issuer_root_transition': proof}
        with self.assertRaisesRegex(ValueError, 'issuer_root_transition_invalid'):
            root_for_renewal(result, 'aabbccddeeff', chain, root_path, candidate_path)
        self.assertFalse(candidate_path.exists())
        self.assertEqual(root_for_renewal(result, UID, chain, root_path, candidate_path), candidate_path)
        self.assertEqual(candidate_path.read_bytes(), pem(upcoming))
        self.assertEqual(root_for_active_certificate(directory, 'a' * 64, root_path), root_path)
        remember_issuer_root(directory, 'b' * 64, candidate_path, root_path)
        self.assertEqual(root_for_active_certificate(directory, 'a' * 64, root_path).read_bytes(), original)
        self.assertEqual(root_for_active_certificate(directory, 'b' * 64, root_path).read_bytes(), pem(upcoming))


class RenewalIssuer:
    def __init__(self, authority):
        self.authority, self.calls = authority, 0

    def sign(self, csr, *, initial=False):
        request = x509.load_pem_x509_csr(csr.encode())
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(request.subject).issuer_name(self.authority.name)
            .public_key(request.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=21) if initial else now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=9 if initial else 365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), False)
            .sign(self.authority.key, hashes.SHA256()))
        return cert.public_bytes(serialization.Encoding.PEM).decode()

    def issue(self, csr, uid, purpose):
        self.calls += 1
        validate_request(csr, uid, purpose)
        return self.sign(csr)

    def close(self): pass


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args): pass

    def forward(self):
        pem = ssl.DER_cert_to_PEM_cert(self.connection.getpeercert(binary_form=True))
        headers = {'x-modulinkr-proxy-key': self.server.proxy_secret,
            'x-modulinkr-client-verify': 'SUCCESS', 'x-modulinkr-client-cert': quote(pem),
            'content-type': self.headers.get('content-type', 'application/json')}
        length = int(self.headers.get('content-length', '0'))
        response = self.server.api.request(self.command, self.path, headers=headers, content=self.rfile.read(length))
        self.send_response(response.status_code)
        for name in ('content-type', 'x-modulinkr-gateway-uid', 'x-modulinkr-deployment-id'):
            if name in response.headers:
                self.send_header(name, response.headers[name])
        self.send_header('Content-Length', str(len(response.content)))
        self.end_headers()
        self.wfile.write(response.content)

    do_GET = forward
    do_POST = forward


class CloudRenewalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='modulinkr-renewal-test-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.authority = TestAuthority(self.root)
        self.issuer = RenewalIssuer(self.authority)
        self.private = self.root / 'identity'
        create_request(self.private, UID)
        self.csr = (self.private / 'request.csr').read_text()
        self.original = self.issuer.sign(self.csr, initial=True)
        original_file = self.root / 'original.pem'
        original_file.write_text(self.original)
        activate_certificate(self.private, UID, original_file, self.authority.root)
        self.key = (self.private / 'client.key').read_bytes()
        settings = Settings(str(self.root / 'registry.sqlite'), secrets.token_urlsafe(48), ca_root=str(self.authority.root))
        self.registry = IdentityRegistry(settings.registry_path)
        self.registry.register(self.original, UID, UID, 'gateway_api')
        self.database = NoDatabase()
        api = TestClient(create_app(settings, self.database, self.registry, self.issuer,
            mqtt_endpoint={'host':'localhost','port':8883,'server_ca':self.authority.root.read_text(),'mtls_enabled':False}), raise_server_exceptions=False)
        self.addCleanup(api.close)
        cert, key = self.authority.issue('localhost', server=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        context.load_verify_locations(str(self.authority.root))
        context.verify_mode = ssl.CERT_REQUIRED
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), ProxyHandler)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.server.api, self.server.proxy_secret = api, settings.proxy_secret
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)
        self.settings = CloudSettings(f'https://localhost:{self.server.server_port}',
            str(self.private / 'client.pem'), str(self.private / 'client.key'), str(self.authority.root))

    def renew(self, **kwargs):
        return renew_identity(self.settings, UID, self.private, **kwargs)

    def test_real_mutual_tls_renews_and_drains_the_old_query_client(self):
        manager = SharedCloudClient()
        self.addCleanup(manager.close)
        with manager.lease(self.settings, expected_uid=UID) as previous:
            before = previous.request('GET', 'identity')
            result = self.renew()
            self.assertEqual(result['state'], 'renewed', result)
            with manager.lease(self.settings, expected_uid=UID) as current:
                self.assertIsNot(current, previous)
                self.assertEqual(current.request('GET', 'identity')['fingerprint'], result['fingerprint'])
            self.assertEqual(previous.request('GET', 'identity'), before)
        self.assertEqual((self.private / 'client.key').read_bytes(), self.key)
        self.assertEqual(self.database.calls, 0)
        self.assertEqual(self.issuer.calls, 1)
        self.assertEqual(self.renew()['state'], 'current')

    def test_connection_failure_keeps_working_certificate_and_reuses_the_request(self):
        with patch.object(CloudClient, 'request', side_effect=CloudError('api_unavailable')):
            result = self.renew()
        self.assertEqual(result['state'], 'retry')
        pending = json.loads((self.private / 'renewal.json').read_text())
        self.assertEqual(self.renew()['state'], 'waiting')
        self.assertEqual((self.private / 'client.pem').read_text(), self.original)
        result = self.renew(now=pending['retry_at'] + 1)
        self.assertEqual(result['state'], 'renewed', result)
        self.assertEqual(self.issuer.calls, 1)

    def test_lost_response_recovers_the_same_issued_certificate(self):
        original_request = CloudClient.request
        issued = []
        def lost(client, method, path, **kwargs):
            response = original_request(client, method, path, **kwargs)
            if path == 'identity/renewals':
                issued.append(response['certificate'])
                raise CloudError('api_unavailable')
            return response
        with patch.object(CloudClient, 'request', lost):
            self.assertEqual(self.renew()['state'], 'retry')
        state = json.loads((self.private / 'renewal.json').read_text())
        self.assertEqual(self.renew(now=state['retry_at'] + 1)['state'], 'renewed')
        self.assertEqual((self.private / 'client.pem').read_text(), issued[0])
        self.assertEqual(self.issuer.calls, 1)

    def test_untrusted_or_unregistered_candidate_never_replaces_the_current_certificate(self):
        for mode in ('untrusted', 'unregistered', 'unchanged'):
            (self.private / 'renewal.json').unlink(missing_ok=True)
            old_issue = self.issuer.issue
            if mode == 'untrusted':
                foreign_directory = self.root / 'foreign'
                foreign_directory.mkdir()
                foreign = TestAuthority(foreign_directory)
                issue = lambda *args: RenewalIssuer(foreign).sign(self.csr)
            elif mode == 'unchanged':
                issue = lambda *args: self.original
            else:
                issue = old_issue
            with patch.object(self.issuer, 'issue', issue):
                with patch.object(self.registry, 'register', return_value='not-registered') if mode == 'unregistered' else patch.dict({}, {}):
                    result = self.renew()
            self.assertEqual(result['state'], 'retry', (mode, result))
            self.assertEqual((self.private / 'client.pem').read_text(), self.original)
            self.assertEqual((self.private / 'client.key').read_bytes(), self.key)

    def test_revocation_and_parallel_execution_are_rejected(self):
        with renewal_lock(self.private):
            self.assertEqual(self.renew()['state'], 'busy')
        self.registry.revoke(certificate_identity(self.settings)['fingerprint'])
        self.assertEqual(self.renew()['state'], 'retry')
        self.assertEqual(self.issuer.calls, 0)


class IdentityMaintenanceTests(unittest.TestCase):
    def test_each_job_runs_and_either_failure_sets_exit_status(self):
        for api_result, mqtt_result in ((0, 0), (1, 0), (0, 1), (1, 1)):
            with self.subTest(api=api_result, mqtt=mqtt_result), \
                 patch('cloud_renewal._run_api_renewal', return_value=api_result) as api, \
                 patch('mqtt_identity.main', return_value=mqtt_result) as mqtt:
                result = main(['--database', '/synthetic.sqlite', '--directory', '/synthetic/api', '--with-mqtt'])
                self.assertEqual(result, int(bool(api_result or mqtt_result)))
                api.assert_called_once_with('/synthetic.sqlite', '/synthetic/api')
                mqtt.assert_called_once_with(['--database', '/synthetic.sqlite'])

    def test_mqtt_job_also_runs_if_api_raises(self):
        with patch('cloud_renewal._run_api_renewal', side_effect=RuntimeError('synthetic failure')), \
             patch('mqtt_identity.main', return_value=0) as mqtt:
            with self.assertRaises(RuntimeError):
                main(['--database', '/synthetic.sqlite', '--with-mqtt'])
            mqtt.assert_called_once_with(['--database', '/synthetic.sqlite'])

    def test_recovery_cli_remains_api_only(self):
        with patch('cloud_renewal._run_api_renewal', return_value=1), patch('mqtt_identity.main') as mqtt:
            self.assertEqual(main(['--database', '/synthetic.sqlite']), 1)
            mqtt.assert_not_called()

    def test_timer_is_separate_from_web_and_reads_the_current_environment(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory()))
        helper = WEB.parent / 'pi-service/install_api_identity.sh'
        subprocess.run(['bash', '-c', 'source "$1"; write_api_identity_units tester /srv/modulinkr/pi-web /etc/modulinkr/web.env "$2"',
                        'test', str(helper), str(target)], check=True)
        service = (target / 'modulinkr-api-identity.service').read_text()
        timer = (target / 'modulinkr-api-identity.timer').read_text()
        self.assertIn('EnvironmentFile=/etc/modulinkr/web.env', service)
        starts = [line for line in service.splitlines() if line.startswith('ExecStart=')]
        self.assertEqual(starts, ['ExecStart="/srv/modulinkr/pi-web/.venv/bin/python" '
                                  '"/srv/modulinkr/pi-web/cloud_renewal.py" --with-mqtt'])
        self.assertNotIn('Restart=', service)
        self.assertIn('OnCalendar=hourly', timer)
        self.assertIn('Persistent=true', timer)


if __name__ == '__main__': unittest.main()
