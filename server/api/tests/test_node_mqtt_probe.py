"""Verifica la prueba MQTT separada del relevo de un supernodo."""

import base64
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding
from fastapi.testclient import TestClient

from api import node_mqtt_probe
from api.app import create_app
from api.certificate_policy import ENROLLMENT_SIGNING_TTL_SECONDS
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.mqtt_policy import policy_snapshot, render_acl
from api.node_replacement_ticket import BootChallenge, Phase, verify
from test_node_replacement_authority import ActiveNodeDatabase
from test_security import CertificateFactory, LocalIssuer


class NodeMqttProbeTests(unittest.TestCase):
    def setUp(self):
        scope, current, candidate = '001122334455', 'aabbccddee01', 'aabbccddee02'
        self.scope, self.current, self.candidate = scope, current, candidate
        self.digest, self.operation, self.request_id = 'a' * 64, '4' * 32, '9' * 32
        folder = Path(self.enterContext(TemporaryDirectory()))
        factory = CertificateFactory()
        root = folder / 'root.pem'
        root.write_text(factory.root())
        self.settings = Settings(str(folder / 'identities.sqlite'), secrets.token_urlsafe(36), ca_root=str(root))
        self.registry = IdentityRegistry(self.settings.registry_path)
        certificate = factory.identity(scope, 'gateway_api')
        self.registry.register(certificate, scope, scope, 'gateway_api')
        for uid, purpose, publisher in ((scope, 'gateway_mqtt', 255), (current, 'supernode_mqtt', 7)):
            self.registry.bind_mqtt(uid, scope, purpose, publisher)
            self.registry.register(factory.identity(uid, purpose), uid, scope, purpose)
        management = Mock()
        management.store.connection.side_effect = nullcontext
        self.claims = {'iss': 'https://identity.example.test/realms/modulinkr', 'sub': 'test-operator'}
        management.actor.return_value = {'claims': self.claims}
        self.app = create_app(self.settings, ActiveNodeDatabase({7: current}), self.registry, LocalIssuer(factory),
                              mqtt_endpoint={'host': 'broker.example.test', 'port': 8883, 'server_ca': root.read_text()},
                              user_management=management)
        self.client = self.enterContext(TestClient(self.app))
        self.auth = {'x-modulinkr-proxy-key': self.settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                     'x-modulinkr-client-cert': certificate.replace('\n', '\t'), 'authorization': 'Bearer test-operator'}
        self.path = '/api/v1/node-replacement-tickets'
        self.attempt = f'{self.path}/operations/{self.operation}'
        self.scope_payload = {'request_id': self.request_id, 'device_uid': candidate, 'configuration_hash': self.digest, 'boot_id': 91}
        self.key, csr = factory.request(candidate, 'supernode_mqtt')
        self.tag = '02' * 8
        self.enrollment = {**self.scope_payload, 'csr': csr, 'catalog_tag': self.tag}
        response = self.client.post(f'{self.path}/nodes/7', headers=self.auth, json={
            'operation_id': self.operation, 'previous_device_uid': current,
            'device_uid': candidate, 'configuration_hash': self.digest})
        self.assertEqual(response.status_code, 200, response.text)

    def enroll(self):
        response = self.client.post(self.attempt + '/mqtt-identity', headers=self.auth, json=self.enrollment)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def ack(self, encoded, *, cutover=False, **override):
        context = node_mqtt_probe.CUTOVER_CONTEXT if cutover else node_mqtt_probe.PROBE_CONTEXT
        message = context + base64.b64decode(encoded)
        value = base64.b64encode(self.key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode('ascii')
        action = 'mqtt-cutover-ack' if cutover else 'mqtt-ack'
        return self.client.post(self.attempt + '/' + action, headers=self.auth,
                                json={**self.scope_payload, 'signature': value, **override})

    def public_acl(self):
        bindings, delegations, _, _, probes = policy_snapshot(self.settings.registry_path, include_probes=True)
        return render_acl(bindings, delegations, probes=probes)

    def ticket(self, conn):
        return conn.execute('SELECT * FROM node_replacement_tickets WHERE operation_id=?', (self.operation,)).fetchone()

    def cutover_request(self, action, **override):
        return self.client.post(f'{self.attempt}/{action}', headers=self.auth,
                                json={**self.scope_payload, **override})

    def signed_claims(self, value):
        response = self.client.get(f'{self.path}/authority', headers=self.auth)
        self.assertEqual(response.status_code, 200, response.text)
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(response.json()['public_key']))
        return verify(public, base64.b64decode(value), deployment_uid=bytes.fromhex(self.scope),
                      gateway_uid=bytes.fromhex(self.scope), now=int(time.time()))

    def test_scoped_ack_and_atomic_cutover_keep_the_incumbent_until_commit(self):
        offer = self.enroll()
        exact = json.loads(base64.b64decode(offer['probe_challenge']))
        for key, value in self.scope_payload.items():
            self.assertEqual(exact[key], value)
        self.assertEqual(exact['catalog_tag'], self.tag)
        self.assertEqual(self.cutover_request('mqtt-prepare-cutover').status_code, 409)
        self.assertEqual(self.cutover_request('mqtt-commit').status_code, 409)
        self.assertEqual((exact['operation_id'], exact['fingerprint']), (self.operation, offer['fingerprint']))
        self.assertEqual(self.enroll()['certificate'], offer['certificate'])
        self.registry.require_mqtt_binding(self.current, self.scope, 7)
        with self.assertRaises(ApiError):
            self.registry.bind_mqtt(self.candidate, self.scope, 'supernode_mqtt', 9)
        parties = {part.splitlines()[0]: part.splitlines()[1:] for part in self.public_acl().split('\n\n')[1:]}
        self.assertEqual(parties['user supernode-mqtt-' + self.candidate], ['topic write ' + offer['probe_topic']])
        self.assertIn('topic read ' + offer['probe_topic'], parties['user gateway-mqtt-' + self.scope])
        self.assertEqual(self.ack(offer['probe_challenge'], configuration_hash='b' * 64).status_code, 409)
        self.assertEqual(self.ack(offer['probe_challenge'], boot_id=92).status_code, 409)
        self.assertEqual(self.ack(offer['probe_challenge'], signature='bad').status_code, 403)
        self.claims['sub'] = 'another-operator'
        self.assertEqual(self.ack(offer['probe_challenge']).status_code, 403)
        self.claims['sub'] = 'test-operator'
        self.assertEqual(self.ack(offer['probe_challenge']).json()['state'], 'probe_acknowledged')

        response = self.cutover_request('mqtt-prepare-cutover')
        self.assertEqual(response.status_code, 200, response.text)
        arm = response.json()
        self.assertEqual(self.cutover_request('mqtt-prepare-cutover').json(), arm)
        challenge = json.loads(base64.b64decode(arm['cutover_challenge']))
        self.assertEqual(challenge['prepare_hash'], hashlib.sha256(base64.b64decode(arm['ticket'])).hexdigest())
        prepared = self.signed_claims(arm['ticket'])
        evidence = BootChallenge(91, bytes.fromhex(self.tag), bytes.fromhex(exact['nonce'])[:16])
        self.assertEqual((prepared.phase, prepared.evidence), (Phase.MQTT_PREPARE, evidence))
        self.assertEqual(self.cutover_request('mqtt-commit').status_code, 409)
        self.registry.require_mqtt_binding(self.current, self.scope, 7)
        self.assertEqual(self.ack(offer['probe_challenge'], cutover=True).status_code, 403)
        self.assertEqual(self.ack(arm['cutover_challenge'], cutover=True).json()['state'], 'cutover_acknowledged')
        fallback = self.client.post(f'{self.attempt}/commit', headers=self.auth, json={
            'configuration_hash': self.digest, 'boot_id': 91, 'catalog_tag': self.tag, 'nonce': evidence.nonce.hex()})
        self.assertEqual(fallback.status_code, 409, fallback.text)
        self.assertEqual(fallback.json()['error']['code'], 'node_mqtt_replacement_authorization_required')
        authority = self.app.state.node_replacement_authority
        with patch.object(authority, '_commit_binding', side_effect=RuntimeError('fixture cutover failure')):
            with self.assertRaises(RuntimeError):
                self.cutover_request('mqtt-commit')
        self.registry.require_mqtt_binding(self.current, self.scope, 7)
        response = self.cutover_request('mqtt-commit')
        self.assertEqual(response.status_code, 200, response.text)
        committed = response.json()
        self.assertFalse(committed['replacement_policy_applied'])
        self.assertNotIn('ticket', committed)
        self.assertEqual(self.cutover_request('mqtt-commit').json(), committed)
        with patch('api.node_mqtt_probe_routes.policy_applied', return_value=True):
            activated = self.cutover_request('mqtt-commit').json()
            self.assertTrue(activated['replacement_policy_applied'])
            applied = self.signed_claims(activated['ticket'])
            self.assertEqual((applied.phase, applied.evidence, applied.generation), (Phase.COMMIT, evidence, 1))
            self.assertEqual(self.cutover_request('mqtt-commit').json(), activated)
        with self.registry.connection() as conn:
            binding = conn.execute('SELECT device_uid,generation FROM node_replacement_bindings').fetchone()
            self.assertEqual(tuple(binding), (self.candidate, 1))
        self.registry.require_mqtt_binding(self.candidate, self.scope, 7)
        self.assertNotIn(offer['probe_topic'], self.public_acl())
        acknowledged = self.enroll()
        self.assertEqual((acknowledged['replacement_state'], acknowledged['fingerprint']), ('activated', offer['fingerprint']))
        self.assertFalse(acknowledged['replacement_policy_applied'])
        self.assertEqual({row['device_uid'] for row in policy_snapshot(self.settings.registry_path)[2]}, {self.current})

    def test_new_candidate_boot_invalidates_both_previous_proofs(self):
        old = self.enroll()
        self.assertEqual(self.ack(old['probe_challenge']).status_code, 200)
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            cut = node_mqtt_probe.arm_cutover(conn, self.ticket(conn), b'old-prepare', now=int(time.time()))
        self.assertEqual(self.ack(cut['cutover_challenge'], cutover=True).status_code, 200)
        self.enrollment['boot_id'] = self.scope_payload['boot_id'] = 92
        refreshed = self.enroll()
        self.assertNotEqual(refreshed['probe_challenge'], old['probe_challenge'])
        self.assertEqual(refreshed['fingerprint'], old['fingerprint'])
        self.assertEqual(self.ack(old['probe_challenge']).status_code, 403)
        self.assertEqual(self.ack(cut['cutover_challenge'], cutover=True).status_code, 409)
        with self.assertRaises(ApiError), self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            node_mqtt_probe.arm_cutover(conn, self.ticket(conn), b'old-prepare', now=int(time.time()))
        self.registry.require_mqtt_binding(self.current, self.scope, 7)

    def test_expired_provisional_can_resume_before_a_new_candidate_retires_it(self):
        offer = self.enroll()
        payload = {'operation_id': self.operation, 'previous_device_uid': self.current,
                   'device_uid': self.candidate, 'configuration_hash': self.digest}
        with self.registry.connection() as conn:
            expires = self.ticket(conn)['expires_at']
        with patch('api.node_replacement_routes.time.time', return_value=expires):
            current = self.client.get(self.attempt + '/applied', headers=self.auth)
            self.assertEqual((current.status_code, current.json()['state']), (200, 'expired'))
            with self.registry.connection() as conn:
                self.assertEqual(self.ticket(conn)['state'], 'prepared')
            restarted = self.client.post(f'{self.path}/nodes/7', headers=self.auth, json=payload)
            self.assertEqual(restarted.status_code, 200, restarted.text)
            self.assertEqual(self.enroll()['fingerprint'], offer['fingerprint'])

        successor, candidate = '6' * 32, 'aabbccddee03'
        with self.registry.connection() as conn:
            expiry = self.ticket(conn)['expires_at']
        with patch('api.node_replacement_routes.time.time', return_value=expiry):
            next_payload = {**payload, 'operation_id': successor, 'device_uid': candidate}
            authority = self.app.state.node_replacement_authority
            with patch.object(authority, '_issue', side_effect=ApiError(503, 'fixture_permit_unavailable')):
                failed = self.client.post(f'{self.path}/nodes/7', headers=self.auth, json=next_payload)
            self.assertEqual(failed.status_code, 503, failed.text)
            with self.registry.connection() as conn:
                self.assertEqual(self.ticket(conn)['state'], 'prepared')
                self.assertIsNotNone(node_mqtt_probe._probe(conn, self.scope, self.operation))
                self.assertIsNone(conn.execute('SELECT revoked_at FROM certificates WHERE fingerprint=?',
                                               (offer['fingerprint'],)).fetchone()[0])
            opened = self.client.post(f'{self.path}/nodes/7', headers=self.auth, json=next_payload)
            self.assertEqual(opened.status_code, 200, opened.text)

            self.assertEqual(self.ack(offer['probe_challenge']).status_code, 409)
            self.assertEqual(self.client.post(self.attempt + '/mqtt-identity', headers=self.auth,
                                              json=self.enrollment).status_code, 409)
            self.registry.require_mqtt_binding(self.current, self.scope, 7)
            with self.registry.connection() as conn:
                self.assertEqual(self.ticket(conn)['state'], 'expired')
                self.assertIsNone(node_mqtt_probe._probe(conn, self.scope, self.operation))
                self.assertIsNotNone(conn.execute('SELECT certificate FROM enrollments WHERE request_id=?',
                                                  (self.request_id,)).fetchone()[0])
                self.assertEqual(conn.execute('SELECT revoked_at FROM certificates WHERE fingerprint=?',
                                              (offer['fingerprint'],)).fetchone()[0], expiry)
            self.assertEqual({row['fingerprint'] for row in policy_snapshot(self.settings.registry_path)[2]},
                             {offer['fingerprint']})

            _, csr = CertificateFactory().request(candidate, 'supernode_mqtt')
            new_enrollment = {**self.enrollment, 'request_id': '8' * 32, 'device_uid': candidate, 'csr': csr}
            route = f'{self.path}/operations/{successor}/mqtt-identity'
            with patch('api.node_mqtt_probe_routes.policy_applied', return_value=False) as applied:
                response = self.client.post(route, headers=self.auth, json=new_enrollment)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertFalse(response.json()['probe_policy_applied'])
            self.assertNotEqual(response.json()['fingerprint'], offer['fingerprint'])
            applied.assert_called_once_with(self.settings, confirmed_revocations=True)
            self.registry.require_mqtt_binding(self.current, self.scope, 7)

    def test_interrupted_signing_blocks_replacement_only_during_its_lease(self):
        authority = self.app.state.node_replacement_authority
        gateway = self.registry.authenticate(self.auth['x-modulinkr-client-cert'].replace('\t', '\n'))
        with self.registry.connection() as conn:
            ticket = self.ticket(conn)
        expires = ticket['expires_at']
        issue = self.app.state.issuer.issue

        def delayed_signature(*args):
            def replace(at):
                return authority.prepare(gateway, ticket['actor'], 7, '6' * 32, self.current,
                                         'aabbccddee03', self.digest, self.current, now=at)

            with self.assertRaises(ApiError) as busy:
                replace(expires)
            self.assertEqual(busy.exception.detail, 'enrollment_in_progress')
            replace(expires - 1 + ENROLLMENT_SIGNING_TTL_SECONDS)
            return issue(*args)

        with patch('api.node_mqtt_probe_routes.time.time', return_value=expires - 1), \
                patch.object(self.app.state.issuer, 'issue', side_effect=delayed_signature):
            late = self.client.post(self.attempt + '/mqtt-identity', headers=self.auth, json=self.enrollment)
        self.assertEqual((late.status_code, late.json()['error']['code']), (409, 'node_mqtt_probe_scope_mismatch'))
        self.registry.require_mqtt_binding(self.current, self.scope, 7)
        with self.registry.connection() as conn:
            self.assertIsNone(conn.execute('SELECT 1 FROM certificates WHERE device_uid=?', (self.candidate,)).fetchone())
            self.assertEqual(self.ticket(conn)['state'], 'expired')

    def test_expired_cutover_resumes_with_current_credential_and_fresh_boot(self):
        offer = self.enroll()
        self.assertEqual(self.ack(offer['probe_challenge']).status_code, 200)
        prepare = self.cutover_request('mqtt-prepare-cutover').json()
        self.assertEqual(self.ack(prepare['cutover_challenge'], cutover=True).status_code, 200)
        self.assertEqual(self.cutover_request('mqtt-commit').status_code, 200)
        with self.registry.connection() as conn:
            original = self.ticket(conn)
            credentials = [tuple(row) for row in conn.execute('''SELECT fingerprint,revoked_at
                FROM certificates ORDER BY fingerprint''')]
        payload = {**self.scope_payload, 'boot_id': 92, 'catalog_tag': self.tag, 'nonce': 'c2' * 16}

        def resume(action, **changes):
            return self.client.post(f'{self.attempt}/mqtt-resume/{action}', headers=self.auth,
                                    json={**payload, **changes})

        self.assertEqual(resume('prepare').status_code, 409)
        following_operation = '6' * 32
        with patch('api.node_mqtt_probe_routes.time.time', return_value=original['expires_at'] + 1):
            successor = self.client.post(f'{self.path}/nodes/7', headers=self.auth, json={
                'operation_id': following_operation, 'previous_device_uid': self.candidate,
                'device_uid': 'aabbccddee03', 'configuration_hash': self.digest})
            self.assertEqual(successor.status_code, 200, successor.text)
        with self.registry.connection() as conn:
            expires = conn.execute('SELECT expires_at FROM node_replacement_tickets WHERE operation_id=?',
                                   (following_operation,)).fetchone()['expires_at']
        with patch('api.node_mqtt_probe_routes.time.time', return_value=expires - 1):
            response = resume('prepare')
            self.assertEqual((response.status_code, response.json()['error']['code']),
                             (409, 'node_replacement_ticket_conflict'))
        with patch('api.node_mqtt_probe_routes.time.time', return_value=expires):
            response = resume('prepare')
            self.assertEqual(response.status_code, 200, response.text)
            fresh = response.json()
            self.assertEqual(fresh['fingerprint'], offer['fingerprint'])
            self.assertNotIn('certificate', fresh)
            scope = self.signed_claims(fresh['ticket'])
            evidence = BootChallenge(92, bytes.fromhex(self.tag), bytes.fromhex(payload['nonce']))
            self.assertEqual((scope.phase, scope.generation, scope.evidence), (Phase.MQTT_PREPARE, 1, evidence))
            self.assertEqual(resume('prepare').json(), fresh)
            self.assertEqual(resume('prepare', boot_id=93).status_code, 409)
            successor = self.client.post(f'{self.path}/nodes/7', headers=self.auth, json={
                'operation_id': '5' * 32, 'previous_device_uid': self.candidate,
                'device_uid': 'aabbccddee03', 'configuration_hash': self.digest})
            self.assertEqual((successor.status_code, successor.json()['error']['code']),
                             (409, 'node_replacement_resume_pending'))
            message = node_mqtt_probe.RESUME_CONTEXT + base64.b64decode(fresh['ticket'])
            signature = base64.b64encode(self.key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode('ascii')
            self.assertEqual(resume('commit', signature=signature).json()['error']['code'],
                             'node_mqtt_resume_policy_pending')
            with patch('api.node_mqtt_probe_routes.policy_applied', return_value=True):
                self.assertEqual(resume('commit', signature='invalid').status_code, 403)
                self.assertEqual(resume('commit', signature=signature, nonce='d3' * 16).status_code, 409)
                response = resume('commit', signature=signature)
                self.assertEqual(response.status_code, 200, response.text)
                committed = response.json()
                claims = self.signed_claims(committed['ticket'])
                self.assertEqual((claims.phase, claims.generation, claims.evidence), (Phase.COMMIT, 1, evidence))
                self.assertEqual(resume('commit', signature=signature).json(), committed)
                self.registry.require_mqtt_binding(self.candidate, self.scope, 7)
                with self.registry.connection() as conn:
                    self.assertEqual(tuple(self.ticket(conn)), tuple(original))
                    self.assertEqual([tuple(row) for row in conn.execute('''SELECT fingerprint,revoked_at
                        FROM certificates ORDER BY fingerprint''')], credentials)
                    conn.execute('''UPDATE node_replacement_bindings SET device_uid=?,generation=2
                        WHERE deployment_id=? AND node_id=7''', ('aabbccddee03', self.scope))
                self.assertEqual(resume('commit', signature=signature).json()['error']['code'],
                                 'node_replacement_incumbent_changed')
