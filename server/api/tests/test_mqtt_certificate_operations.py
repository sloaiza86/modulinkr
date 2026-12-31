"""Comprueba la preparación y recuperación de certificados del broker interno."""
from datetime import UTC, datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from api.configuration import Settings
from api.mqtt_certificate_operations import MqttCertificateOperations, descriptor
from api.mqtt_local_server import ensure_local_server


TARGET = 'mqtt_local_server'
REQUEST = 'a' * 32


class MqttCertificateOperationsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='modulinkr-mqtt-certificate-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.operations = MqttCertificateOperations('native', self.root / 'operations',
            settings=Settings(str(self.root / 'identity.sqlite'), 'a' * 32))
        self.operations.broker = self.root / 'broker'
        self.operations.consumer = self.root / 'consumer'
        self.operations.consumer.mkdir()
        server = ensure_local_server(self.operations.broker)
        self.active = Path(server['certificate'])
        self.private_key = Path(server['key'])
        self.trust = self.operations.consumer / 'broker-ca.pem'
        self.original = self.active.read_bytes()
        self.trust.write_bytes(self.original)
        self.expected = descriptor(self.original)['fingerprint']

    def action(self, action, **kwargs):
        return self.operations.operate(action, TARGET, REQUEST, self.expected, **kwargs)

    def corporate_certificate(self):
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Company CA')])
        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.now(UTC)
        root = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=365))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .sign(key, hashes.SHA256()))
        request = x509.load_pem_x509_csr(self.operations.material(TARGET, REQUEST).encode())
        leaf = (x509.CertificateBuilder().subject_name(request.subject).issuer_name(subject).public_key(request.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(days=180))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(request.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, critical=False)
                .sign(key, hashes.SHA256()))
        return tuple(item.public_bytes(serialization.Encoding.PEM).decode() for item in (leaf, root))

    def test_corporate_csr_and_proof_preserve_active_certificate_until_install(self):
        self.assertEqual(self.action('stage', mode='organization_manual')['state'], 'awaiting_certificate')
        certificate, root = self.corporate_certificate()
        self.assertEqual(self.action('upload', certificate=certificate, ca_bundle=root)['state'], 'staged')
        self.assertEqual(self.action('validate')['state'], 'validated')
        self.assertEqual(self.active.read_bytes(), self.original)
        self.assertEqual(self.trust.read_bytes(), self.original)

        def verify_overlap(_):
            self.assertEqual(self.active.read_text(), certificate)
            self.assertEqual(self.trust.read_bytes(), root.encode() + self.original)

        with patch.object(self.operations, 'reconnect', side_effect=verify_overlap):
            self.assertEqual(self.action('install')['state'], 'completed')
        self.assertEqual(self.trust.read_text(), root)
        self.assertEqual(self.operations.current_mode(TARGET), 'organization_manual')
        self.assertFalse(ensure_local_server(self.operations.broker, trust=self.trust)['changed'])

    def test_failure_to_reconnect_restores_previous_certificate_and_trust(self):
        self.action('stage')
        self.action('validate')
        with patch.object(self.operations, 'reconnect', side_effect=[ValueError('mqtt_failed'), None]):
            with self.assertRaisesRegex(ValueError, 'mqtt_failed'):
                self.action('install')
        self.assertEqual(self.active.read_bytes(), self.original)
        self.assertEqual(self.trust.read_bytes(), self.original)
        self.assertFalse((self.operations.state / 'pending.json').exists())

    def test_upload_with_unrelated_root_is_rejected(self):
        self.action('stage', mode='organization_manual')
        certificate, _ = self.corporate_certificate()
        _, wrong_root = self.corporate_certificate()
        with self.assertRaisesRegex(ValueError, 'certificate_chain_invalid'):
            self.action('upload', certificate=certificate, ca_bundle=wrong_root)
        self.assertEqual(self.active.read_bytes(), self.original)
