"""Comprueba el plan TLS, las pruebas por credencial y las rutas de coordinación."""

import os
from pathlib import Path
import socket
import sqlite3
import ssl
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi.testclient import TestClient

from api.app import create_app
from api.configuration import Settings
from api.identities import IdentityRegistry
from api.public_trust_transition import PublicTrustTransition
from api.tests.test_consumer_issuer_rotation import PEM, fingerprint, issue_certificate, make_root
from api.tests.test_security import LocalIssuer, NoDatabase
from api.tests.test_server_certificate_operations import HOST, REQUEST as PROVIDER_REQUEST, SharedCertificateSetup


DEPLOYMENT = '112233445566'
NODE = 'aabbccddeeff'
SECOND_NODE = 'aabbccddee00'
REQUEST = 'a1' * 16
ENDPOINT = '/api/v1/certificates/public-trust-transition'


class PublicTrustTransitionTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory = directory / 'worker'
        self.directory.mkdir(mode=0o700)
        self.settings = Settings(str(directory / 'registry.sqlite'), 't' * 64)
        self.coordinator = PublicTrustTransition(self.settings, self.directory)
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.old_root, self.old_key = make_root('Active public root')
        self.next_root, _ = make_root('Next public root')
        self.gateway = self.register(DEPLOYMENT, 'gateway_api')
        self.plan = dict(request_id=REQUEST, deployment_id=DEPLOYMENT, expected_fingerprint='1' * 64,
                         candidate_fingerprint='2' * 64, next_root_fingerprint=fingerprint(self.next_root),
                         old_ca=self.old_root.public_bytes(PEM).decode(), next_ca=self.next_root.public_bytes(PEM).decode(),
                         probe_port=9443, expires_at=int(time.time() + 900))

    def register(self, uid, purpose, deployment=DEPLOYMENT):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, purpose.replace('_', '-') + '-' + uid)])
        leaf = issue_certificate(subject, key.public_key(), self.old_root.subject, self.old_key, [
            (x509.BasicConstraints(ca=False, path_length=None), True),
            (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), False)])
        pem = leaf.public_bytes(PEM).decode()
        return self.registry.register(pem, uid, deployment, purpose), pem

    def destination(self, uid, publisher):
        identity = self.register(uid, 'supernode_mqtt')
        self.registry.bind_mqtt(uid, DEPLOYMENT, 'supernode_mqtt', publisher)
        return identity

    def ack(self, plan, *, device=None, publisher=None, finger=None):
        body = {key: plan[key] for key in ('request_id', 'candidate_fingerprint', 'next_root_fingerprint')}
        if device is None:
            return dict(body, bundle_fingerprint=plan['bundle_fingerprint'])
        return dict(body, device_uid=device, publisher_id=publisher, client_fingerprint=finger, purpose='supernode_mqtt')

    def test_probe_rejects_all_reserved_server_ports(self):
        for port in (2222, 8444, 8883, 8884, 8885):
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, 'public_trust_plan_invalid'):
                self.coordinator.publish(dict(self.plan, probe_port=port))
        self.assertEqual(self.coordinator.status(DEPLOYMENT), {'state': 'idle'})

    def test_waits_for_each_enrolled_destination_and_persists_evidence(self):
        node = self.destination(NODE, 5)
        second = self.destination(SECOND_NODE, 6)
        plan = self.coordinator.publish(self.plan)
        self.assertEqual(self.coordinator.status(DEPLOYMENT)['targets'],
                         [{'device_uid': SECOND_NODE, 'publisher_id': 6}, {'device_uid': NODE, 'publisher_id': 5}])
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan))
        self.assertTrue(self.coordinator.observe(REQUEST, self.gateway[1]))
        self.assertTrue(self.coordinator.observe(REQUEST, node[1]))
        self.assertFalse(self.coordinator.ready(REQUEST))
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan, device=NODE, publisher=5, finger=node[0]))
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan, device=SECOND_NODE, publisher=6, finger=second[0]))
        self.assertFalse(self.coordinator.ready(REQUEST))
        self.assertTrue(self.coordinator.observe(REQUEST, second[1].encode()))
        restored = PublicTrustTransition(self.settings, self.directory)
        self.assertTrue(restored.ready(REQUEST))
        self.assertEqual(restored.status(DEPLOYMENT)['state'], 'verified')
        self.assertEqual(restored.status('fa1234567890'), {'state': 'idle'})

    def test_ack_and_probe_must_refer_to_the_same_live_leaf(self):
        competing = self.register(DEPLOYMENT, 'gateway_api')
        plan = self.coordinator.publish(self.plan)
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan))
        self.assertTrue(self.coordinator.observe(REQUEST, competing[1]))
        self.assertFalse(self.coordinator.ready(REQUEST))
        self.assertTrue(self.coordinator.observe(REQUEST, self.gateway[1]))
        self.assertTrue(self.coordinator.ready(REQUEST))
        self.registry.revoke(self.gateway[0])
        self.assertFalse(self.coordinator.ready(REQUEST))
        self.assertFalse(self.coordinator.observe(REQUEST, self.gateway[1]))

    def test_rechecks_new_bindings_scope_and_revocation_on_install(self):
        plan = self.coordinator.publish(self.plan)
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan))
        self.coordinator.observe(REQUEST, self.gateway[1])
        self.assertTrue(self.coordinator.ready(REQUEST))
        node = self.destination(NODE, 5)
        self.assertFalse(self.coordinator.ready(REQUEST))
        self.registry.revoke(node[0])
        self.assertTrue(self.coordinator.ready(REQUEST))
        second = 'fefefefefefe'
        self.register(second, 'gateway_api', second)
        self.assertFalse(self.coordinator.ready(REQUEST))

    def test_ack_cannot_select_wrong_uid_binding_or_bundle(self):
        node = self.destination(NODE, 5)
        plan = self.coordinator.publish(self.plan)
        with self.assertRaisesRegex(ValueError, 'public_trust_bundle_mismatch'):
            self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], dict(self.ack(plan), bundle_fingerprint='9' * 64))
        with self.assertRaisesRegex(ValueError, 'public_trust_evidence_invalid'):
            self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan, device=NODE, publisher=6, finger=node[0]))
        with self.assertRaisesRegex(ValueError, 'public_trust_transition_conflict'):
            self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], dict(self.ack(plan), next_root_fingerprint='9' * 64))
        self.assertFalse(self.coordinator.observe('b2' * 16, self.gateway[1]))
        self.assertFalse(self.coordinator.ready(REQUEST))

    def test_same_plan_is_idempotent_and_expiry_cannot_reuse_its_evidence(self):
        first = self.coordinator.publish(self.plan)
        later = self.coordinator.publish(dict(self.plan, expires_at=self.plan['expires_at'] + 100))
        self.assertEqual(first, later)
        self.assertEqual(self.coordinator.plan_path.stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(ValueError, 'public_trust_transition_busy'):
            self.coordinator.publish(dict(self.plan, candidate_fingerprint='8' * 64))
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(first))
        self.coordinator.observe(REQUEST, self.gateway[1])
        with patch('api.public_trust_transition.time.time', return_value=self.plan['expires_at'] + 5):
            self.assertFalse(self.coordinator.ready(REQUEST))
            with self.assertRaisesRegex(ValueError, 'public_trust_transition_expired'):
                self.coordinator.publish(dict(self.plan, expires_at=self.plan['expires_at'] + 100))
            self.coordinator.finish(REQUEST)
            self.assertEqual(self.coordinator.status(DEPLOYMENT), {'state': 'idle'})

    def test_activation_rechecks_and_serializes_other_registry_writes(self):
        plan = self.coordinator.publish(self.plan)
        self.coordinator.acknowledge(DEPLOYMENT, self.gateway[0], self.ack(plan))
        with self.assertRaisesRegex(ValueError, 'certificate_service_trust_destinations_unverified'):
            with self.coordinator.activation(REQUEST):
                self.fail('Activation cannot precede observed TLS')
        self.coordinator.observe(REQUEST, self.gateway[1])
        with self.coordinator.activation(REQUEST) as active:
            self.assertEqual(active['candidate_fingerprint'], plan['candidate_fingerprint'])
            with sqlite3.connect(self.settings.registry_path, timeout=0.01) as concurrent:
                with self.assertRaisesRegex(sqlite3.OperationalError, 'database is locked'):
                    concurrent.execute('UPDATE certificates SET revoked_at=1 WHERE fingerprint=?', (self.gateway[0],))
        self.coordinator.finish(REQUEST)
        with self.assertRaisesRegex(ValueError, 'public_trust_transition_already_closed'):
            self.coordinator.publish(self.plan)

    def test_requires_mtls_and_preserves_its_gateway_fingerprint_in_http_ack(self):
        def rpc(body):
            if body['action'] == 'public_trust_plan':
                return self.coordinator.status(body['deployment_id'])
            return self.coordinator.acknowledge(body['deployment_id'], body['gateway_fingerprint'], body['evidence'])

        with TestClient(create_app(self.settings, NoDatabase(), self.registry, LocalIssuer(None))) as client:
            self.assertEqual(client.get(ENDPOINT).status_code, 401)
            headers = {'x-modulinkr-proxy-key': self.settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                       'x-modulinkr-client-cert': quote(self.gateway[1])}
            with patch('api.public_trust_transition_routes.worker_call', side_effect=rpc) as invoke:
                self.assertEqual(client.get(ENDPOINT, headers=headers).json(), {'state': 'idle'})
                plan = self.coordinator.publish(self.plan)
                body = self.ack(plan)
                self.assertEqual(client.get(ENDPOINT, headers=headers).json()['bundle_fingerprint'], plan['bundle_fingerprint'])
                response = client.post(ENDPOINT + '/ack', headers=headers, json=body)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['client_fingerprint'], self.gateway[0])
                self.assertEqual(invoke.call_args.args[0]['gateway_fingerprint'], self.gateway[0])
                self.assertFalse(self.coordinator.ready(REQUEST))


class PublicTrustIntegrationTests(SharedCertificateSetup, unittest.TestCase):
    @unittest.skipUnless('MODULINKR_TEST_LOOPBACK' in os.environ, 'requiere sockets locales')
    def test_provider_cutover_requires_both_real_mtls_canary_connections_and_acknowledgements(self):
        from api.certificate_operation_worker import CertificateOperations, PUBLIC_TRUST_PENDING
        from api.public_trust_probe import HEAD, MQTT_RESULT

        settings = Settings(str(self.directory / 'registry.sqlite'), 't' * 64)
        registry = IdentityRegistry(settings.registry_path)
        custody = self.directory / 'trust-plan'
        custody.mkdir(mode=0o700)
        transition = PublicTrustTransition(settings, custody)
        client_root, client_signer = make_root('Private equipment identity CA')
        self.provider.client_ca = self.directory / 'equipment-ca.pem'
        self.provider.client_ca.write_bytes(client_root.public_bytes(PEM))
        self.provider.trust = transition
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            self.provider.probe_port = str(probe.getsockname()[1])
        self.enterContext(patch.dict(os.environ, {'MODULINKR_PUBLIC_TLS_PROBE_BIND': '127.0.0.1'}))
        self.addCleanup(self.provider._stop_probe)
        clients = {}
        for uid, purpose in ((DEPLOYMENT, 'gateway_api'), (NODE, 'supernode_mqtt')):
            client_key = ec.generate_private_key(ec.SECP256R1())
            subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, purpose.replace('_', '-') + '-' + uid)])
            leaf = issue_certificate(subject, client_key.public_key(), client_root.subject, client_signer, [
                (x509.BasicConstraints(ca=False, path_length=None), True),
                (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), False)])
            certificate, private = self.directory / (purpose + '.pem'), self.directory / (purpose + '.key')
            certificate.write_bytes(leaf.public_bytes(PEM))
            private.write_bytes(client_key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            active = registry.register(certificate.read_text(), uid, DEPLOYMENT, purpose)
            clients[purpose] = (certificate, private, active)
        registry.bind_mqtt(NODE, DEPLOYMENT, 'supernode_mqtt', 5)

        old_root = self.provider.root.read_bytes()
        new_key, new_root = self.issue_ca()
        new_ca = new_root.public_bytes(PEM).decode()
        selected = {'mode': 'organization_manual', 'deployment_id': DEPLOYMENT}
        self.assertEqual(self.provider.current_mode('api_server'), 'local')
        self.assertEqual(self.operation('stage', **selected)['state'], 'awaiting_certificate')
        csr = x509.load_pem_x509_csr(self.provider.material('api_server', PROVIDER_REQUEST).encode())
        candidate = self.sign(csr, new_key, new_root)
        self.assertEqual(self.operation('upload', certificate=candidate.decode(), ca_bundle=new_ca, **selected)['state'], 'staged')
        validated = self.operation('validate', approved_root_sha256=fingerprint(new_root), **selected)
        self.assertEqual(validated['state'], 'validated')
        worker = CertificateOperations.__new__(CertificateOperations)
        worker.public_trust = transition
        job = dict(validated, request_id=PROVIDER_REQUEST, target='api_server', reason=None)
        self.assertEqual(worker._view(job)['state'], 'validated')
        self.assertEqual(worker._view(job)['reason'], PUBLIC_TRUST_PENDING)
        plan = transition.status(DEPLOYMENT)
        self.assertEqual(plan['state'], 'staging')
        self.assertEqual(plan['old_ca'].encode(), old_root)
        self.assertEqual(self.provider.root.read_bytes(), old_root)
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)

        gateway_fingerprint = clients['gateway_api'][2]
        ack = {name: plan[name] for name in ('request_id', 'candidate_fingerprint', 'next_root_fingerprint')}
        transition.acknowledge(DEPLOYMENT, gateway_fingerprint, dict(ack, bundle_fingerprint=plan['bundle_fingerprint']))
        transition.acknowledge(DEPLOYMENT, gateway_fingerprint, dict(ack, device_uid=NODE, publisher_id=5,
            purpose='supernode_mqtt', client_fingerprint=clients['supernode_mqtt'][2]))
        with self.assertRaisesRegex(ValueError, 'certificate_service_trust_destinations_unverified'):
            self.operation('install', **selected)
        self.assertEqual(self.provider.root.read_bytes(), old_root)

        def probe(purpose, payload):
            certificate, private, _ = clients[purpose]
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_verify_locations(cadata=new_ca)
            context.load_cert_chain(certificate, private)
            with socket.create_connection(('127.0.0.1', plan['probe_port']), timeout=3) as connection:
                with context.wrap_socket(connection, server_hostname=HOST) as tls:
                    tls.sendall(payload)
                    return tls.recv(1024)

        self.assertTrue(probe('gateway_api', HEAD + b'\r\n').startswith(b'HTTP/1.1 204'))
        self.assertFalse(transition.ready(PROVIDER_REQUEST))
        self.assertEqual(self.provider.root.read_bytes(), old_root)
        connect = b'\x00\x04MQTT\x04\x02\x00\x1e\x00\x01n'
        self.assertEqual(probe('supernode_mqtt', bytes([0x10, len(connect)]) + connect), MQTT_RESULT)
        self.assertEqual(transition.status(DEPLOYMENT)['state'], 'verified')
        self.assertIsNone(worker._view(dict(job, reason=PUBLIC_TRUST_PENDING))['reason'])
        self.assertEqual(self.provider.root.read_bytes(), old_root)
        self.assertEqual(self.operation('install', **selected)['state'], 'completed')
        self.assertEqual(self.provider.root.read_bytes(), new_ca.encode())
        self.assertEqual(self.provider.leaf.read_bytes(), candidate)
        for target in ('api_server', 'mqtt_server', 'keycloak_server'):
            self.assertEqual(self.provider.current_mode(target), 'organization_manual')
        self.assertEqual(transition.status(DEPLOYMENT), {'state': 'idle'})
