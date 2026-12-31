"""Pruebas de recuperación autorizada y activación atómica de un Gateway."""
from dataclasses import replace
import base64
import hashlib
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
import unittest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from test_security import CertificateFactory

from api.configuration import Settings
from api.errors import ApiError
from api.gateway_replacement import (PROOF_CONTEXT, REPLACEMENT_SECONDS, ReplacementActivation,
                                     ReplacementPreparation, activate_replacement, parse_input,
                                     prepare_replacement, radio_recovery_generation)
from api.identities import IdentityRegistry, authoritative_gateway
from api.mqtt_policy import policy_snapshot, render_acl, revocation_digest

DEPLOYMENT = 'aabbccddeeff'
TARGET = '001122334455'
SENSOR = '112233445566'


class GatewayReplacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certificates = CertificateFactory()

    def setUp(self):
        self.area = TemporaryDirectory(prefix='modulinkr-gateway-replacement-')
        self.addCleanup(self.area.cleanup)
        self.root = Path(self.area.name)
        ca = self.root / 'root.crt'
        ca.write_text(self.certificates.root())
        self.settings = replace(Settings(str(self.root / 'identities.sqlite'), secrets.token_hex(24)),
                                ca_root=str(ca), mqtt_policy_status_file=str(self.root / 'mqtt-status.json'))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.old_key, self.old_csr = self.certificates.request(DEPLOYMENT, 'gateway_api')
        self.old_api = self.certificates.sign(self.old_csr)
        self.registry.register(self.old_api, DEPLOYMENT, DEPLOYMENT, 'gateway_api')
        self.register(DEPLOYMENT, 'gateway_mqtt', 255)
        self.register(DEPLOYMENT, 'gateway_probe_mqtt', 0)
        self.sensor = self.register(SENSOR, 'supernode_mqtt', 1)

        self.api_key, api_csr = self.certificates.request(TARGET, 'gateway_api')
        self.mqtt_key, mqtt_csr = self.certificates.request(TARGET, 'gateway_mqtt')
        self.scope = {'operation_id': '1' * 32, 'deployment_id': DEPLOYMENT,
                      'previous_device_uid': DEPLOYMENT, 'device_uid': TARGET}
        self.prepare_input = ReplacementPreparation(**self.scope, api_csr=api_csr, mqtt_csr=mqtt_csr)

    def register(self, uid, purpose, publisher_id=None):
        certificate = self.certificates.identity(uid, purpose)
        self.registry.register(certificate, uid, DEPLOYMENT, purpose)
        if publisher_id is not None:
            self.registry.bind_mqtt(uid, DEPLOYMENT, purpose, publisher_id)
        return certificate

    def issue(self, pem, uid, purpose):
        return self.certificates.sign(pem)

    def prepare(self, value=None, *, clock=time.time):
        return prepare_replacement(self.registry, self.settings, self, value or self.prepare_input, clock=clock)

    def activate(self, value, *, clock=time.time):
        return activate_replacement(self.registry, self.settings, value, clock=clock)

    def proof(self, candidate):
        challenge = base64.b64decode(candidate['challenge'])

        def sign(key, purpose):
            message = PROOF_CONTEXT + purpose + b'\0' + challenge
            return base64.b64encode(key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode()

        return ReplacementActivation(**self.scope, api_signature=sign(self.api_key, b'gateway_api'),
                                     mqtt_signature=sign(self.mqtt_key, b'gateway_mqtt'))

    def publish_broker_status(self, receipt, *, pending=0, age=0, stale=False):
        bindings, delegations, revoked, _ = policy_snapshot(self.settings.registry_path)
        digest = hashlib.sha256(render_acl(bindings, delegations).encode()).hexdigest()
        Path(self.settings.mqtt_policy_status_file).write_text(json.dumps({
            'digest': digest, 'applied': True, 'observed_at': receipt['activated_at'] + 1 - age,
            'pending_revocations': pending,
            'revocation_digest': revocation_digest([] if stale else [entry['fingerprint'] for entry in revoked]),
        }))

    def test_radio_generation_requires_a_current_active_operation_and_known_previous_root(self):
        candidate = self.prepare()
        operation = self.scope['operation_id']
        with self.registry.connection() as conn:
            with self.assertRaisesRegex(ApiError, 'target_changed'):
                radio_recovery_generation(conn, DEPLOYMENT, operation, TARGET, DEPLOYMENT, 0)
        self.activate(self.proof(candidate))
        with self.registry.connection() as conn:
            self.assertEqual(radio_recovery_generation(conn, DEPLOYMENT, operation, TARGET, DEPLOYMENT, 0), 1)
            for uid, generation in ((TARGET, 1), (DEPLOYMENT, 1), (SENSOR, 0)):
                with self.subTest(uid=uid, generation=generation), self.assertRaisesRegex(ApiError, 'generation_invalid'):
                    radio_recovery_generation(conn, DEPLOYMENT, operation, TARGET, uid, generation)

    def test_old_access_remains_until_both_new_identities_are_confirmed(self):
        candidate = self.prepare()
        self.assertEqual(self.prepare(), candidate)
        self.assertEqual(candidate['state'], 'prepared')
        payload = json.loads(base64.b64decode(candidate['challenge']))
        for key, value in self.scope.items():
            self.assertEqual(payload[key], value)
        self.assertEqual(self.registry.authenticate(self.old_api).deployment_id, DEPLOYMENT)
        with self.assertRaisesRegex(ApiError, 'client_certificate_not_authorized'):
            self.registry.authenticate(candidate['api_certificate'])

        proof = self.proof(candidate)
        with self.assertRaisesRegex(ApiError, 'gateway_replacement_proof_invalid'):
            self.activate(proof.model_copy(update={'mqtt_signature': proof.api_signature}))
        self.assertEqual(self.registry.authenticate(self.old_api).device_uid, DEPLOYMENT)
        receipt = self.activate(proof)
        self.assertEqual(receipt['state'], 'broker_pending')
        self.assertEqual(self.activate(proof), receipt)
        with self.assertRaisesRegex(ApiError, 'client_certificate_not_authorized'):
            self.registry.authenticate(self.old_api)
        gateway = self.registry.authenticate(candidate['api_certificate'])
        self.assertEqual(gateway.device_uid, TARGET)
        self.assertEqual(gateway.deployment_id, DEPLOYMENT)
        self.assertEqual(self.registry.authenticate(self.sensor).deployment_id, DEPLOYMENT)
        with self.registry.connection() as conn:
            self.assertTrue(authoritative_gateway(conn, gateway))
            revoked = conn.execute('SELECT purpose FROM certificates WHERE device_uid=? AND revoked_at IS NOT NULL',
                                   (DEPLOYMENT,)).fetchall()
            self.assertEqual({row[0] for row in revoked}, {'gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt'})
            bindings = conn.execute('SELECT device_uid,publisher_id FROM mqtt_bindings WHERE deployment_id=? ORDER BY publisher_id',
                                    (DEPLOYMENT,)).fetchall()
            self.assertEqual([tuple(row) for row in bindings], [(SENSOR, 1), (TARGET, 255)])
        with self.assertRaisesRegex(ApiError, 'gateway_identity_retired'):
            self.register(DEPLOYMENT, 'gateway_api')
        with self.assertRaisesRegex(ApiError, 'gateway_identity_retired'):
            self.registry.bind_mqtt(DEPLOYMENT, DEPLOYMENT, 'gateway_probe_mqtt', 0)

        self.publish_broker_status(receipt, pending=1)
        self.assertEqual(self.activate(proof)['state'], 'broker_pending')
        self.publish_broker_status(receipt, age=3)
        self.assertEqual(self.activate(proof)['state'], 'broker_pending')
        self.publish_broker_status(receipt)
        self.assertEqual(self.activate(proof)['state'], 'completed')

    def test_reservation_requires_explicit_matching_scope_and_expires(self):
        current = time.time()
        candidate = self.prepare(clock=lambda: current)
        with self.assertRaisesRegex(ApiError, 'gateway_replacement_operation_conflict'):
            self.prepare(self.prepare_input.model_copy(update={'deployment_id': TARGET}))
        with self.assertRaisesRegex(ApiError, 'gateway_replacement_pending'):
            self.prepare(self.prepare_input.model_copy(update={'operation_id': '2' * 32}))
        with self.assertRaisesRegex(ApiError, 'gateway_replacement_expired'):
            self.activate(self.proof(candidate), clock=lambda: current + REPLACEMENT_SECONDS + 1)
        self.assertEqual(self.registry.authenticate(self.old_api).device_uid, DEPLOYMENT)
        recovery = self.prepare(self.prepare_input.model_copy(update={'operation_id': '2' * 32}),
                                clock=lambda: current + REPLACEMENT_SECONDS + 1)
        self.assertNotEqual(recovery['challenge'], candidate['challenge'])

        with self.assertRaisesRegex(ApiError, 'gateway_replacement_request_invalid'):
            parse_input(b'{"operation_id":null}', ReplacementPreparation)


    def test_reinstalling_the_same_gateway_retires_only_old_keys_and_checks_broker_crl(self):
        self.api_key, api_csr = self.certificates.request(DEPLOYMENT, 'gateway_api')
        self.mqtt_key, mqtt_csr = self.certificates.request(DEPLOYMENT, 'gateway_mqtt')
        self.scope['device_uid'] = DEPLOYMENT
        prepared_request = {**self.scope, 'api_csr': api_csr, 'mqtt_csr': mqtt_csr}
        self.prepare_input = parse_input(json.dumps(prepared_request), ReplacementPreparation)
        with self.assertRaisesRegex(ApiError, 'gateway_replacement_key_already_registered'):
            self.prepare(self.prepare_input.model_copy(update={'api_csr': self.old_csr}))
        candidate = self.prepare()
        old_identity = self.registry.authenticate(self.old_api)
        self.assertEqual(old_identity.device_uid, DEPLOYMENT)
        in_flight = self.certificates.identity(DEPLOYMENT, 'gateway_api')

        proof = self.proof(candidate)
        receipt = self.activate(proof)
        self.assertEqual(receipt['state'], 'broker_pending')
        with self.assertRaisesRegex(ApiError, 'client_certificate_not_authorized'):
            self.registry.authenticate(self.old_api)
        current = self.registry.authenticate(candidate['api_certificate'])
        self.assertEqual(current.deployment_id, DEPLOYMENT)
        self.assertEqual(current.device_uid, DEPLOYMENT)
        with self.assertRaisesRegex(ApiError, 'gateway_identity_retired'):
            self.registry.register(in_flight, DEPLOYMENT, DEPLOYMENT, 'gateway_api',
                                   gateway_fingerprint=old_identity.fingerprint)
        self.registry.bind_mqtt(DEPLOYMENT, DEPLOYMENT, 'gateway_mqtt', 255)
        with self.registry.connection() as conn:
            self.assertTrue(authoritative_gateway(conn, current))

        self.publish_broker_status(receipt, stale=True)
        self.assertEqual(self.activate(proof)['state'], 'broker_pending')
        self.publish_broker_status(receipt)
        self.assertEqual(self.activate(proof)['state'], 'completed')
