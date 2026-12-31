"""Verifica persistencia del solapamiento y confirmación a través del certificado anterior."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))

from cloud_client import CloudSettings
from cloud_renewal import read_state, save_state
import mqtt_identity
import service_tls_trust as trust

UID = '112233445566'
OLD_LEAF = 'a' * 64
NEXT_LEAF = 'b' * 64


def authority(name):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name.from_rfc4514_string('CN=' + name)
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=60)).add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .sign(key, hashes.SHA256()))


class ServiceTlsTrustTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.api, self.mqtt = base / 'api-client', base / 'mqtt-client'
        self.api.mkdir(mode=0o700)
        self.mqtt.mkdir(mode=0o700)
        (self.mqtt / 'gateway').mkdir(mode=0o700)
        (self.mqtt / 'probe').mkdir(mode=0o700)
        (self.mqtt / 'connection.json').write_text(json.dumps({'host': 'server.example.test', 'port': 8883}))
        (self.mqtt / 'connection.json').chmod(0o600)
        self.api_root = self.api / 'server-ca.pem'
        self.gateway_root = self.mqtt / 'gateway/broker-ca.pem'
        self.probe_root = self.mqtt / 'probe/broker-ca.pem'
        old, new = authority('Original'), authority('Nueva')
        self.old = old.public_bytes(serialization.Encoding.PEM)
        self.new = new.public_bytes(serialization.Encoding.PEM)
        for path in (self.api_root, self.gateway_root):
            path.write_bytes(self.old)
        self.files = (self.api_root, self.gateway_root, self.probe_root)
        self.configuration = CloudSettings('https://server.example.test:8444', str(self.api / 'client.pem'),
                                           str(self.api / 'client.key'), str(self.api_root), 'https://server.example.test:8444')
        self.identity = SimpleNamespace(issuer='https://server.example.test/realms/modulinkr', ca_certificate=str(self.api_root))
        self.plan = {'state': 'staging', 'request_id': 'c' * 32, 'deployment_id': UID,
                     'expected_fingerprint': OLD_LEAF, 'candidate_fingerprint': NEXT_LEAF,
                     'next_root_fingerprint': new.fingerprint(hashes.SHA256()).hex(),
                     'bundle_fingerprint': trust.sha256(self.old + self.new), 'old_ca': self.old.decode(),
                     'next_ca': self.new.decode(), 'probe_port': 9443, 'expires_at': time.time() + 60}
        self.requests = []
        self.peer = OLD_LEAF
        client = SimpleNamespace(identity={'device_uid': UID, 'fingerprint': 'd' * 64},
                                 request=self.request, close=lambda: None)
        self.enterContext(patch.object(trust, 'CloudClient', return_value=client))
        self.enterContext(patch.object(trust, 'IDENTITY_DIRECTORY', self.api))
        self.enterContext(patch.object(trust, 'MQTT_DIRECTORY', self.mqtt))
        self.enterContext(patch.object(trust.cloud_runtime, 'settings', return_value=self.configuration))
        self.enterContext(patch.object(trust.cloud_runtime, 'gateway_uid', return_value=UID))
        self.enterContext(patch.object(trust.netstatus, 'gateway_link_state', return_value={'mqtt_connected': True}))
        self.probe = self.enterContext(patch.object(trust, '_probe_candidate'))
        self.active = self.enterContext(patch.object(trust, '_verify_current'))

    def request(self, method, path, **arguments):
        self.requests.append((method, path, arguments))
        if method == 'GET':
            return self.plan, self.peer
        self.assertEqual(path, trust.PLAN_PATH + '/ack')
        self.assertTrue(all(path.read_bytes() == self.old + self.new for path in self.files))
        self.assertEqual(arguments['body']['bundle_fingerprint'], self.plan['bundle_fingerprint'])
        return {'state': 'staged', 'request_id': self.plan['request_id'], 'client_fingerprint': 'd' * 64}, self.peer

    def test_reads_native_mqtt_endpoint_and_rejects_a_group_writable_file(self):
        path = self.mqtt / 'connection.json'
        path.chmod(0o644)
        paths = trust._local_paths(self.configuration, self.identity)
        self.assertEqual((paths.host, paths.mqtt_port), ('server.example.test', 8883))
        path.chmod(0o664)
        with self.assertRaisesRegex(ValueError, 'service_tls_bundle_permissions_invalid'):
            trust._local_paths(self.configuration, self.identity)

    def test_waits_for_publisher_after_durable_stage_and_replays_without_resending_ack(self):
        trust.run_once(self.identity)
        self.assertEqual([method for method, *_ in self.requests], ['GET'])
        self.assertEqual(tuple(path.read_bytes() for path in self.files), (self.old + self.new,) * 3)
        self.probe.assert_called_once()
        self.active.assert_not_called()
        metadata = self.mqtt / 'gateway' / mqtt_identity.PUBLIC_TRUST_OBSERVATION
        save_state(metadata, {'request_id': self.plan['request_id'], 'host': 'server.example.test', 'port': 8883,
                              'bundle_fingerprint': self.plan['bundle_fingerprint'], 'peer_fingerprint': OLD_LEAF})
        trust.run_once(self.identity)
        self.assertEqual([method for method, *_ in self.requests], ['GET', 'GET', 'POST'])
        self.active.assert_called_once()
        self.assertTrue(read_state(self.api / mqtt_identity.PUBLIC_TRUST_STATE)['acknowledged'])
        trust.run_once(self.identity)
        self.assertEqual([method for method, *_ in self.requests], ['GET', 'GET', 'POST', 'GET'])
        self.assertEqual(mqtt_identity._prepared_broker_trust(self.configuration,
                         {'host': 'server.example.test', 'port': 8883}, self.old), self.old + self.new)
        state = self.api / mqtt_identity.PUBLIC_TRUST_STATE
        self.plan = {'state': 'idle'}
        trust.run_once(self.identity)
        self.assertNotIn('confirmed_at', read_state(state))
        self.peer = NEXT_LEAF
        trust.run_once(self.identity)
        self.assertIn('confirmed_at', read_state(state))
        self.assertEqual(self.active.call_args.args[-1], NEXT_LEAF)
        self.assertTrue(self.active.call_args.kwargs['verify_gateway_mqtt'])
        self.assertEqual(tuple(path.read_bytes() for path in self.files), (self.old + self.new,) * 3)
        third = authority('Siguiente')
        third_pem = third.public_bytes(serialization.Encoding.PEM)
        self.plan = {'state': 'staging', 'request_id': 'd' * 32, 'deployment_id': UID,
                     'expected_fingerprint': NEXT_LEAF, 'candidate_fingerprint': 'e' * 64,
                     'next_root_fingerprint': third.fingerprint(hashes.SHA256()).hex(),
                     'bundle_fingerprint': trust.sha256(self.new + third_pem), 'old_ca': self.new.decode(),
                     'next_ca': third_pem.decode(), 'probe_port': 9443, 'expires_at': time.time() + 60}
        write = trust.write_atomic
        def interrupted(path, contents, **options):
            if path == self.gateway_root:
                raise OSError('simulated write failure')
            write(path, contents, **options)
        with patch.object(trust, 'write_atomic', side_effect=interrupted):
            with self.assertRaises(OSError):
                trust.run_once(self.identity)
        self.assertEqual(self.api_root.read_bytes(), self.new + third_pem)
        self.assertEqual(self.gateway_root.read_bytes(), self.old + self.new)
        trust.run_once(self.identity)
        self.assertEqual(tuple(path.read_bytes() for path in self.files), (self.new + third_pem,) * 3)
        self.assertFalse(read_state(state)['acknowledged'])

    def test_resumes_verified_plan_after_ack_receipt_write_failed(self):
        trust.run_once(self.identity)
        state = self.api / mqtt_identity.PUBLIC_TRUST_STATE
        metadata = self.mqtt / 'gateway' / mqtt_identity.PUBLIC_TRUST_OBSERVATION
        save_state(metadata, {'request_id': self.plan['request_id'], 'host': 'server.example.test', 'port': 8883,
                              'bundle_fingerprint': self.plan['bundle_fingerprint'], 'peer_fingerprint': OLD_LEAF})

        with patch.object(trust, 'save_state', side_effect=OSError('simulated receipt write failure')):
            with self.assertRaisesRegex(OSError, 'simulated receipt write failure'):
                trust.run_once(self.identity)
        self.assertEqual([method for method, *_ in self.requests], ['GET', 'GET', 'POST'])
        self.assertFalse(read_state(state)['acknowledged'])

        self.plan['state'] = 'verified'
        trust.run_once(self.identity)
        self.assertTrue(read_state(state)['acknowledged'])
        self.assertEqual([method for method, *_ in self.requests], ['GET', 'GET', 'POST', 'GET', 'POST'])
        self.assertEqual(self.requests[2][2]['body'], self.requests[4][2]['body'])
        self.assertEqual(self.active.call_count, 2)
        self.assertEqual(self.probe.call_count, 3)
        self.assertEqual(tuple(path.read_bytes() for path in self.files), (self.old + self.new,) * 3)

    def test_wrong_peer_and_wrong_bundle_are_rejected_before_persistence(self):
        valid_digest = self.plan['bundle_fingerprint']
        for status in ('staging', 'verified'):
            with self.subTest(status=status):
                self.plan.update(state=status, bundle_fingerprint=valid_digest)
                self.peer = 'f' * 64
                with self.assertRaisesRegex(ValueError, 'service_tls_plan_invalid'):
                    trust.run_once(self.identity)
                self.peer = OLD_LEAF
                self.plan['bundle_fingerprint'] = 'e' * 64
                with self.assertRaisesRegex(ValueError, 'service_tls_bundle_invalid'):
                    trust.run_once(self.identity)
        self.plan.update(state='staged', bundle_fingerprint=valid_digest)
        with self.assertRaisesRegex(ValueError, 'service_tls_plan_invalid'):
            trust.run_once(self.identity)
        self.assertEqual(self.api_root.read_bytes(), self.old)
        self.assertEqual(self.gateway_root.read_bytes(), self.old)
        self.assertFalse(self.probe_root.exists())
        self.probe.assert_not_called()
        self.assertEqual([method for method, *_ in self.requests], ['GET'] * 5)

    def test_symlinked_destination_and_unmanaged_api_anchor_are_never_overwritten(self):
        self.gateway_root.unlink()
        self.gateway_root.symlink_to(self.api_root)
        with self.assertRaises(OSError):
            trust.run_once(self.identity)
        self.assertEqual(self.api_root.read_bytes(), self.old)
        self.identity.ca_certificate = str(self.mqtt / 'custom.pem')
        with self.assertRaisesRegex(ValueError, 'service_tls_scope_unavailable'):
            trust.run_once(self.identity)
        self.probe.assert_not_called()


class ServiceTlsCanaryTests(unittest.TestCase):
    def test_real_candidate_head_uses_only_new_root_and_the_gateway_client_identity(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import ssl
        import threading

        from test_cloud_client import TestAuthority

        base = Path(self.enterContext(TemporaryDirectory()))
        current_dir, future_dir = base / 'current', base / 'future'
        current_dir.mkdir(mode=0o700)
        future_dir.mkdir(mode=0o700)
        current, future = TestAuthority(current_dir), TestAuthority(future_dir)
        client, key = current.issue('gateway-api-' + UID)
        candidate, candidate_key = future.issue('localhost', server=True)
        observed = []

        class Handler(BaseHTTPRequestHandler):
            def do_HEAD(self):
                if self.path != trust.PROBE_PATH:
                    self.send_error(404)
                    return
                observed.append(self.connection.getpeercert(binary_form=True))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(candidate, candidate_key)
        context.load_verify_locations(cafile=str(current.root))
        context.verify_mode = ssl.CERT_REQUIRED
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        leaf = x509.load_pem_x509_certificate(Path(candidate).read_bytes()).fingerprint(hashes.SHA256()).hex()
        configuration = CloudSettings('https://localhost:8444', client, key, str(current.root), 'https://localhost:8444')
        paths = SimpleNamespace(api=current_dir)
        transition = SimpleNamespace(port=server.server_port, new_root=future.root.read_bytes(), new_leaf=leaf)
        trust._probe_candidate(configuration, UID, paths, transition)
        self.assertEqual(observed, [x509.load_pem_x509_certificate(Path(client).read_bytes()).public_bytes(serialization.Encoding.DER)])
        self.assertFalse((current_dir / 'public-trust-canary.pem').exists())
        transition.new_leaf = OLD_LEAF
        with self.assertRaisesRegex(ValueError, 'service_tls_candidate_unverified'):
            trust._probe_candidate(configuration, UID, paths, transition)


class KeycloakTrustReloadTests(unittest.TestCase):
    def test_reloads_keycloak_tls_when_bundle_changes_and_preserves_browser_session(self):
        from keycloak_auth import GatewayAdapter

        base = Path(self.enterContext(TemporaryDirectory()))
        anchor = base / 'server-ca.pem'
        old, new = authority('Anterior'), authority('Nueva')
        previous = old.public_bytes(serialization.Encoding.PEM)
        anchor.write_bytes(previous)
        adapter = GatewayAdapter('https://server.example.test/realms/modulinkr', 'gateway-test', 'synthetic',
                                 'https://gateway.example.test/auth/callback', ca_certificate=anchor)
        self.addCleanup(adapter.close)
        adapter.tokens = {'access_token': 'synthetic'}
        adapter.http.cookies.set('session', 'synthetic', domain='server.example.test')
        previous_client = adapter.http
        trust.write_atomic(anchor, previous + new.public_bytes(serialization.Encoding.PEM), mode=0o600)
        self.assertIsNot(adapter.http, previous_client)
        self.assertTrue(previous_client.is_closed)
        self.assertEqual(adapter.http.cookies.get('session', domain='server.example.test'), 'synthetic')
        self.assertEqual(adapter.tokens, {'access_token': 'synthetic'})
