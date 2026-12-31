"""Comprueba alcance, autorización y reintentos de retirada de una credencial MQTT."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from urllib.parse import quote
from uuid import uuid4

from cryptography import x509
from fastapi.testclient import TestClient

from test_security import CertificateFactory, LocalIssuer, NoDatabase
from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.mqtt_policy import policy_snapshot

GATEWAY = '112233445566'
NODE = '112233445577'
OTHER_GATEWAY = '112233445599'
OTHER_NODE = '112233445588'
PATH = '/api/v1/certificates/mqtt/revocations'


class CertificateRevocationTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        certificate_factory = CertificateFactory()
        self.factory = certificate_factory
        root = directory / 'root.pem'
        root.write_text(certificate_factory.root())
        self.settings = Settings(str(directory / 'registry.sqlite'), 'fixture-proxy-' * 4, ca_root=str(root))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.gateway = certificate_factory.identity(GATEWAY, 'gateway_api')
        self.registry.register(self.gateway, GATEWAY, GATEWAY, 'gateway_api')
        _, self.csr = self.factory.request(NODE, 'supernode_mqtt')
        self.fingerprint = self.create_node(NODE, GATEWAY, self.csr)
        self.other = self.create_node(OTHER_NODE, OTHER_GATEWAY)
        self.management = Mock()
        self.management.store.connection.side_effect = lambda: nullcontext(None)
        self.management.actor.return_value = {'user': {'id': 'fixture-user'}}
        app = create_app(self.settings, NoDatabase(), self.registry, LocalIssuer(certificate_factory),
                         user_management=self.management)
        self.client = self.enterContext(TestClient(app, raise_server_exceptions=False))
        self.headers = {'x-modulinkr-proxy-key': self.settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                        'x-modulinkr-client-cert': quote(self.gateway), 'authorization': 'Bearer fixture'}
        self.operation = dict(request_id=uuid4().hex, device_uid=NODE, expected_fingerprint=self.fingerprint)

    def create_node(self, uid, deployment, csr=None):
        certificate = self.factory.sign(csr) if csr else self.factory.identity(uid, 'supernode_mqtt')
        fingerprint = self.registry.register(certificate, uid, deployment, 'supernode_mqtt')
        self.registry.bind_mqtt(uid, deployment, 'supernode_mqtt', 1)
        return fingerprint

    def post(self, **values):
        return self.client.post(PATH, headers=self.headers, json=self.operation | values)

    def test_records_once_and_mqtt_policy_sees_exact_revocation(self):
        result = self.post()
        self.assertEqual(result.status_code, 200, result.json())
        self.assertEqual(result.json()['state'], 'recorded')
        self.assertEqual(self.post().json(), result.json())
        self.management.actor.assert_called_with('fixture', unittest.mock.ANY, None, admin=True)
        bound, _, revoked, _ = policy_snapshot(self.settings.registry_path)
        self.assertEqual([entry['fingerprint'] for entry in revoked], [self.fingerprint])
        self.assertEqual([entry['device_uid'] for entry in bound], [OTHER_NODE])
        self.assertEqual(self.post(request_id=uuid4().hex).status_code, 409)
        self.assertEqual(self.post(device_uid=OTHER_NODE, expected_fingerprint=self.other).status_code, 409)

    def test_rejects_missing_session_permission_or_wrong_deployment(self):
        self.headers.pop('authorization')
        self.assertEqual(self.post().status_code, 401)
        self.headers['authorization'] = 'Bearer fixture'
        self.management.actor.side_effect = ApiError(403, 'user_administration_required')
        self.assertEqual(self.post().status_code, 403)
        self.management.actor.side_effect = None
        self.assertEqual(self.post(device_uid=OTHER_NODE, expected_fingerprint=self.other).status_code, 404)
        self.assertFalse(policy_snapshot(self.settings.registry_path)[2])

    def test_stale_fingerprint_and_parallel_credentials_do_not_revoke(self):
        self.assertEqual(self.post(expected_fingerprint='a' * 64).status_code, 409)
        self.create_node(NODE, GATEWAY)
        result = self.post()
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json()['error']['code'], 'certificate_identity_has_multiple_active_credentials')
        self.assertFalse(policy_snapshot(self.settings.registry_path)[2])

    def test_rejects_same_key_signed_across_revocation_and_accepts_recovery_key(self):
        incoming = x509.load_pem_x509_csr(self.csr.encode())
        self.registry.require_unrevoked_key(incoming, NODE, 'supernode_mqtt')
        self.assertEqual(self.post().status_code, 200)
        late_certificate = self.factory.sign(self.csr)
        with self.assertRaises(ApiError) as rejected:
            self.registry.register(late_certificate, NODE, GATEWAY, 'supernode_mqtt')
        self.assertEqual(rejected.exception.detail, 'mqtt_identity_revoked')
        replacement = self.create_node(NODE, GATEWAY)
        self.assertNotEqual(replacement, self.fingerprint)
        bound, _, revoked, _ = policy_snapshot(self.settings.registry_path)
        self.assertEqual({row['device_uid'] for row in bound}, {NODE, OTHER_NODE})
        self.assertEqual([row['fingerprint'] for row in revoked], [self.fingerprint])
