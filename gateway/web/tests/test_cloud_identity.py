"""La clave API se conserva en el Gateway durante solicitud, firma y activación."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parents[1] / 'server/api/tests')]
from test_security import CertificateFactory
from cloud_client import CloudError, CloudClient, CloudSettings, SharedCloudClient
import cloud_identity
import cloud_runtime


class IdentityProvisioningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='modulinkr-gateway-identity-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.private = self.root / 'identity'
        self.uid = '010203040506'
        self.factory = CertificateFactory()
        now = datetime.now(timezone.utc)
        root = (x509.CertificateBuilder().subject_name(self.factory.name).issuer_name(self.factory.name)
                .public_key(self.factory.key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=True,path_length=None),True).sign(self.factory.key,hashes.SHA256()))
        self.ca = self.root / 'root.pem'
        self.ca.write_bytes(root.public_bytes(serialization.Encoding.PEM))

    def test_repeated_request_preserves_private_key_and_csr_and_exports_only_public_information(self):
        request = cloud_identity.create_request(self.private,self.uid)
        original = (self.private/'client.key').read_bytes()
        self.assertEqual(cloud_identity.create_request(self.private,self.uid),request)
        self.assertEqual((self.private/'client.key').read_bytes(),original)
        self.assertEqual(self.private.stat().st_mode & 0o777,0o700)
        self.assertEqual((self.private/'client.key').stat().st_mode & 0o777,0o600)
        self.assertNotIn('PRIVATE KEY',json.dumps(request))
        self.assertNotIn('PRIVATE KEY',(self.private/'request.csr').read_text())
        self.assertTrue(x509.load_pem_x509_csr((self.private/'request.csr').read_bytes()).is_signature_valid)
        with self.assertRaises(ValueError):cloud_identity.create_request(self.private,'102030405060')

    def test_activation_verifies_chain_identity_key_and_validity_before_replacing_the_certificate(self):
        cloud_identity.create_request(self.private,self.uid)
        key = (self.private/'client.key').read_bytes()
        certificate = self.root/'signed.pem'
        csr = (self.private/'request.csr').read_text()
        certificate.write_text(self.factory.sign(csr))
        public = cloud_identity.activate_certificate(self.private,self.uid,certificate,self.ca,self.ca)
        self.assertEqual(public['device_uid'],self.uid)
        self.assertEqual((self.private/'client.pem').read_bytes(),certificate.read_bytes())
        self.assertEqual((self.private/'server-ca.pem').read_bytes(),self.ca.read_bytes())
        self.assertEqual((self.private/'client.key').read_bytes(),key)
        accepted = (self.private/'client.pem').read_bytes()
        with self.assertRaises(ValueError):cloud_identity.activate_certificate(self.private,'102030405060',certificate,self.ca)
        for pem in (self.factory.sign(csr,expired=True),self.factory.sign(csr,server=True),
                    self.factory.identity(self.uid,'gateway_api'),CertificateFactory().sign(csr)):
            certificate.write_text(pem)
            with self.assertRaises((ValueError,CloudError)):
                cloud_identity.activate_certificate(self.private,self.uid,certificate,self.ca)
            self.assertEqual((self.private/'client.pem').read_bytes(),accepted)
            self.assertEqual((self.private/'client.key').read_bytes(),key)

    def test_unprotected_keys_and_source_directories_are_rejected(self):
        cloud_identity.create_request(self.private,self.uid)
        (self.private/'client.key').chmod(0o644)
        with self.assertRaises(ValueError):cloud_identity.create_request(self.private,self.uid)
        with self.assertRaises(ValueError):cloud_identity.private_directory(WEB/'identity-test')
        self.assertFalse((WEB/'identity-test').exists())
        link = self.root/'linked'
        link.symlink_to(self.private,target_is_directory=True)
        with self.assertRaises(ValueError):cloud_identity.private_directory(link)

    def test_expired_identity_keeps_its_public_expiration_but_cannot_open_an_api_client(self):
        cloud_identity.create_request(self.private,self.uid)
        certificate=self.root/'expired.pem'
        certificate.write_text(self.factory.sign((self.private/'request.csr').read_text(),expired=True))
        settings=CloudSettings('https://api.example.test/api/v1',str(certificate),str(self.private/'client.key'))
        with patch.object(cloud_runtime,'gateway_uid',return_value=self.uid):
            status=cloud_runtime.identity_status(settings)
        self.assertEqual(status['state'],'invalid')
        self.assertEqual(status['code'],'api_client_certificate_expired')
        self.assertEqual(status['device_uid'],self.uid)
        self.assertIsNotNone(status['expires_at'])
        with self.assertRaises(CloudError):CloudClient(settings)

    def test_replacing_a_cached_key_by_a_symlink_cannot_reuse_its_valid_identity(self):
        cloud_identity.create_request(self.private,self.uid)
        certificate=self.root/'client.pem'
        certificate.write_text(self.factory.sign((self.private/'request.csr').read_text()))
        key=self.private/'client.key'
        settings=CloudSettings('https://api.example.test/api/v1',str(certificate),str(key))
        clients=SharedCloudClient();self.addCleanup(clients.close)
        with clients.lease(settings,expected_uid=self.uid):pass
        original=self.private/'original.key'
        key.rename(original)
        key.symlink_to(original)
        with self.assertRaises(CloudError):
            with clients.lease(settings,expected_uid=self.uid):pass

    def test_request_uses_the_persisted_physical_gateway_uid_and_rejects_conflicts(self):
        database = self.root/'gateway.sqlite'
        with sqlite3.connect(database) as conn:
            conn.executescript('CREATE TABLE identity_bindings(origin,uid,conflict);')
            conn.execute('INSERT INTO identity_bindings VALUES(255,?,0)',(self.uid,))
        self.assertEqual(cloud_identity.local_uid(database),self.uid)
        with sqlite3.connect(database) as conn:conn.execute('UPDATE identity_bindings SET conflict=1')
        with self.assertRaises(ValueError):cloud_identity.local_uid(database)


if __name__=='__main__':unittest.main()
