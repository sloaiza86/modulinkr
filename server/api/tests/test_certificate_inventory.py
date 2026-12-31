"""Inventario autenticado a partir de hojas públicas y metadatos temporales."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID
from fastapi.testclient import TestClient

from test_security import CertificateFactory, LocalIssuer, NoDatabase
from test_viewer_certificates import HOST, UID, make_request
from api.app import create_app
from api.certificate_inventory import load_sources, read_public_leaf
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.viewer_certificates import ViewerCertificatePolicy
from api.viewer_issuer import ViewerCertificate

URL = '/api/v1/certificates'
OTHER = '66778899aabb'


class CertificateInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = CertificateFactory()
        cls.gateway_pem = cls.authority.identity(UID, 'gateway_api')
        cls.other_pem = cls.authority.identity(OTHER, 'gateway_api')
        cls.mqtt_pem = cls.authority.identity(UID, 'gateway_mqtt')

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        root = self.directory / 'root.pem'
        root.write_text(self.authority.root())
        self.manifest = self.directory / 'certificate-inventory.json'
        self.settings = Settings(str(self.directory / 'registry.sqlite'), 'inventory-fixture-' * 3,
                                 ca_root=str(root), certificate_inventory_file=str(self.manifest))
        self.registry = IdentityRegistry(self.settings.registry_path)
        self.fingerprint = self.registry.register(self.gateway_pem, UID, UID, 'gateway_api')
        self.registry.register(self.other_pem, OTHER, OTHER, 'gateway_api')
        self.registry.register(self.mqtt_pem, UID, UID, 'gateway_mqtt')
        self.registry.bind_mqtt(UID, UID, 'gateway_mqtt', 255)
        self.database = NoDatabase()
        self.viewer_policy = ViewerCertificatePolicy('modulinkr_private', UID, (HOST,), ())
        self.issuer = Mock()
        self.issuer.issue.side_effect = self.viewer_issue
        self.app = create_app(self.settings, self.database, self.registry, LocalIssuer(self.authority),
                              viewer_policy_loader=lambda: self.viewer_policy, viewer_step_issuer=self.issuer)
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.enterContext(patch('api.certificate_inventory.load_sources',
                                side_effect=lambda file, deployment: load_sources(file, deployment, owner=os.getuid())))

    def headers(self, pem=None):
        return {'x-modulinkr-proxy-key': self.settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                'x-modulinkr-client-cert': quote(pem or self.gateway_pem)}

    def inventory(self, pem=None):
        response = self.client.get(URL, headers=self.headers(pem))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def fields(self, payload, key, uid=None):
        return next(row for row in payload['certificates'] if row['kind'] == key and (uid is None or row['device_uid'] == uid))

    def manifest_sources(self, sources, deployment=UID):
        self.manifest.write_text(json.dumps(dict(deployment_id=deployment, sources=sources)))
        self.manifest.chmod(0o640)

    def viewer_issue(self, _request_id, pem, _policy):
        csr = x509.load_pem_x509_csr(pem.encode())
        now = datetime.now(timezone.utc)
        leaf = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(self.authority.name)
                .public_key(csr.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
                .sign(self.authority.key, hashes.SHA256()))
        return ViewerCertificate(leaf.public_bytes(serialization.Encoding.PEM).decode(),
                                 Path(self.settings.ca_root).read_text())

    def test_mtls_filters_other_deployment_and_prefers_api_leaf_used_in_request(self):
        successor = self.authority.identity(UID, 'gateway_api')
        self.registry.register(successor, UID, UID, 'gateway_api')
        self.registry.bind_mqtt('aabbccddeeff', OTHER, 'supernode_mqtt', 7)
        self.assertEqual(self.client.get(URL).status_code, 401)
        self.assertEqual(self.client.get(URL, headers=self.headers(self.mqtt_pem)).status_code, 403)
        result = self.inventory()
        self.assertEqual(result['deployment_id'], UID)
        self.assertFalse(result['revocation_available'])
        self.assertNotIn(OTHER, json.dumps(result))
        self.assertNotIn('aabbccddeeff', json.dumps(result))
        api = self.fields(result, 'gateway_api')
        self.assertEqual((api['fingerprint'], api['evidence'], api['source']),
                         (self.fingerprint, 'observed', 'gateway_mtls'))
        self.assertEqual(api['observed_at'], result['measured_at'])
        mqtt = self.fields(result, 'gateway_mqtt')
        self.assertEqual((mqtt['evidence'], mqtt['publisher_id'], mqtt['issuer']), ('issued', 255, 'test-authority'))
        self.assertEqual(self.fields(result, 'gateway_probe_mqtt')['state'], 'not_installed')
        self.assertEqual(self.fields(result, 'viewer_https')['state'], 'unavailable')
        with self.registry.connection() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='viewer_certificate_requests'").fetchone())
        self.assertEqual(self.database.calls, 0)
        self.issuer.issue.assert_not_called()

    def test_public_tls_files_observation_and_installed_consumer_are_scoped(self):
        pem = self.viewer_issue(None, make_request(), self.viewer_policy).certificate
        leaf = self.directory / 'public-chain.pem'
        leaf.write_text(pem + Path(self.settings.ca_root).read_text())
        fingerprint = x509.load_pem_x509_certificate(pem.encode()).fingerprint(hashes.SHA256()).hex()
        old_consumer = self.authority.identity(UID, 'consumer_mqtt')
        original = self.registry.register(old_consumer, UID, UID, 'consumer_mqtt')
        self.registry.bind_mqtt(UID, UID, 'consumer_mqtt', 0)
        self.registry.register(self.authority.identity(UID, 'consumer_mqtt'), UID, UID, 'consumer_mqtt')
        consumer = self.directory / 'consumer.pem'
        consumer.write_text(old_consumer)
        self.manifest_sources({
            'api_server': dict(certificate=str(leaf), mode='public_acme',
                               observed_fingerprint=fingerprint, observed_at=time.time()),
            'mqtt_server': dict(certificate=str(leaf), mode='public_acme',
                                observed_fingerprint=fingerprint, observed_at=time.time() - 301),
            'consumer_mqtt': dict(certificate=str(consumer), mode='modulinkr_private'),
        })
        result = self.inventory()
        api = self.fields(result, 'api_server')
        mqtt = self.fields(result, 'mqtt_server')
        self.assertEqual((api['evidence'], mqtt['evidence']), ('observed', 'installed'))
        self.assertEqual((api['fingerprint'], mqtt['fingerprint'], api['issuer']), (fingerprint, fingerprint, 'test-authority'))
        self.assertEqual(api['dns_names'], [HOST])
        current = self.fields(result, 'consumer_mqtt')
        self.assertEqual((current['fingerprint'], current['evidence'], current['publisher_id']), (original, 'installed', 0))
        self.assertNotIn(str(self.directory), json.dumps(result))
        self.assertNotIn('BEGIN CERTIFICATE', json.dumps(result))
        foreign = self.inventory(self.other_pem)
        self.assertEqual(self.fields(foreign, 'api_server')['state'], 'unavailable')
        self.assertEqual(self.fields(foreign, 'api_server')['error_code'], 'certificate_inventory_scope_unavailable')
        self.assertNotIn(fingerprint, json.dumps(foreign))

    def test_certificates_without_confirmation_keep_issued_state(self):
        revoked_uid, expired_uid = 'aabbccddeeff', 'bbccddeeff01'
        revoked = self.registry.register(self.authority.identity(revoked_uid, 'supernode_mqtt'), revoked_uid, UID, 'supernode_mqtt')
        self.registry.revoke(revoked)
        expired = self.authority.identity(expired_uid, 'supernode_mqtt', expired=True)
        self.registry.register(expired, expired_uid, UID, 'supernode_mqtt')
        self.registry.bind_mqtt(revoked_uid, UID, 'supernode_mqtt', 7)
        self.registry.bind_mqtt(expired_uid, UID, 'supernode_mqtt', 8)
        result = self.inventory()
        first = self.fields(result, 'supernode_mqtt', revoked_uid)
        self.assertEqual((first['state'], first['evidence'], first['publisher_id']), ('revoked', 'issued', 7))
        self.assertIsNotNone(first['revoked_at'])
        second = self.fields(result, 'supernode_mqtt', expired_uid)
        self.assertEqual((second['state'], second['evidence'], second['publisher_id']), ('expired', 'issued', 8))

    def test_default_local_public_leaf_requires_single_current_deployment(self):
        path = self.directory / 'loopback.pem'
        path.write_text(self.viewer_issue(None, make_request(), self.viewer_policy).certificate)
        defaults = {'mqtt_local_server': {'certificate': str(path), 'mode': 'local'}}
        with patch('api.certificate_inventory.DEFAULT_LOCAL_SOURCES', defaults):
            self.assertEqual(self.fields(self.inventory(), 'mqtt_local_server')['evidence'], 'unknown')
            self.registry.revoke_identity(OTHER, 'gateway_api')
            self.assertEqual(self.fields(self.inventory(), 'mqtt_local_server')['evidence'], 'installed')

    def test_generated_manifest_is_used_only_without_manual_configuration(self):
        generated = self.directory / 'generated.json'
        leaf = self.directory / 'generated-leaf.pem'
        leaf.write_text(self.viewer_issue(None, make_request(), self.viewer_policy).certificate)
        generated.write_text(json.dumps(dict(deployment_id=UID, sources={
            'api_server': dict(certificate=str(leaf), mode=None),
        })))
        with patch('api.certificate_inventory.MANUAL_INVENTORY_FILE', str(self.manifest)), \
             patch('api.certificate_inventory.AUTO_INVENTORY_FILE', str(generated)):
            self.assertEqual(self.fields(self.inventory(), 'api_server')['evidence'], 'installed')
            self.manifest_sources({})
            self.assertEqual(self.fields(self.inventory(), 'api_server')['evidence'], 'unknown')
            self.manifest.chmod(0o660)
            self.assertEqual(self.fields(self.inventory(), 'api_server')['error_code'], 'certificate_inventory_invalid')

    def test_viewer_policy_is_current_while_issued_leaf_remains_unconfirmed(self):
        identifier = uuid4().hex
        response = self.client.post(URL + '/viewer/requests', headers=self.headers(),
                                    json={'request_id': identifier, 'csr': make_request()})
        self.assertEqual(response.status_code, 200, response.text)
        self.viewer_policy = replace(self.viewer_policy, mode='organization')
        result = self.inventory()
        self.assertEqual(result['viewer_policy'], {'mode': 'organization', 'state': 'available'})
        leaf = self.fields(result, 'viewer_https')
        self.assertEqual((leaf['mode'], leaf['evidence'], leaf['request_id']), ('modulinkr_private', 'issued', identifier))
        self.assertEqual(leaf['issuer'], 'test-authority')
        self.assertIsNone(leaf['renewal_at'])

    def test_unconfigured_policy_and_unsafe_source_paths_keep_partial_inventory(self):
        private_path = self.directory / 'wrong.pem'
        private_path.write_text('-----BEGIN PRIVATE KEY-----\nsynthetic\n')
        with self.assertRaises(ValueError):
            read_public_leaf(private_path)
        self.manifest_sources({'api_server': dict(certificate=str(private_path), mode='organization')})
        with patch.object(self.app.state, 'viewer_policy_loader',
                          side_effect=ApiError(503, 'viewer_certificate_policy_required')):
            result = self.inventory()
        self.assertEqual(result['viewer_policy'], {'mode': None, 'state': 'unconfigured'})
        self.assertEqual(self.fields(result, 'api_server')['error_code'], 'certificate_source_unavailable')
        self.assertEqual(self.fields(result, 'gateway_api')['fingerprint'], self.fingerprint)
        self.manifest.chmod(0o660)
        self.assertEqual(self.fields(self.inventory(), 'api_server')['error_code'], 'certificate_inventory_invalid')


if __name__ == '__main__':
    unittest.main()
