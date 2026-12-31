"""Rotación de la emisora local con comprobación de certificados y recuperación."""

from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from api.configuration import Settings
from api.consumer_authority import authority, authority_root, crl, initialize, issue_for_authority, trust_anchor
from api.consumer_issuer_rotation import TARGET, ConsumerIssuerRotation, fingerprint
from api.identities import IdentityRegistry
from api.mqtt_certificate_operations import MqttCertificateOperations
from api.mqtt_config import broker_configuration
from api.mqtt_consumer_identity import consumer_request, validate_consumer_certificate
from api.mqtt_local_server import ensure_local_server
from api.mqtt_policy import consumer_rotation_pending, policy_snapshot, render_acl, renew_consumer_crl


UID = '112233445566'
REQUEST = 'fa' * 16
PEM = serialization.Encoding.PEM


def pem_key(key):
    return key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def issue_certificate(subject, key, issuer, signing_key, extensions, *, expires_at=None):
    now = datetime.now(UTC)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key)
               .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
               .not_valid_after(expires_at or now + timedelta(days=90)))
    for extension, critical in extensions:
        builder = builder.add_extension(extension, critical=critical)
    return builder.sign(signing_key, hashes.SHA256())


def make_root(label):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    root = issue_certificate(name, key.public_key(), name, key, [
        (x509.BasicConstraints(ca=True, path_length=2), True),
        (x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)])
    return root, key


class TestMqtt(MqttCertificateOperations):
    def __init__(self, directory, settings):
        super().__init__('compose', directory / 'worker', settings=settings)
        self.consumer = directory / 'consumer'
        self.broker = directory / 'broker/local'
        self.consumer.mkdir()
        self.broker.mkdir(mode=0o700, parents=True)
        self.events = []
        self.failure = None
        self.crash = None

    def capabilities(self):
        return {'consumer_mqtt': 'enabled'}

    def signal(self, service, action):
        self.events.append((service, action, self.rotation.anchor.read_bytes()))

    def verify_mqtt(self, server, client, key, *, server_ca):
        with tempfile.TemporaryDirectory() as temporary:
            leaf = Path(temporary) / 'leaf.pem'
            leaf.write_bytes(x509.load_pem_x509_certificate(client.read_bytes()).public_bytes(PEM))
            result = subprocess.run(['openssl', 'verify', '-purpose', 'sslclient',
                '-CAfile', str(self.rotation.anchor), '-CRLfile', str(self.rotation.crl),
                '-crl_check', '-untrusted', str(client), str(leaf)], capture_output=True, timeout=5)
        if result.returncode:
            raise ValueError('mqtt_client_certificate_not_accepted')

    def reconnect(self, target):
        client, key = self.files(target)
        if self.failure:
            failure, self.failure = self.failure, None
            raise failure
        if self.crash:
            crash, self.crash = self.crash, None
            raise crash
        self.verify_mqtt(None, client, key, server_ca=None)
        self.events.append(('consumer', 'connected', fingerprint(x509.load_pem_x509_certificate(client.read_bytes()))))


class ConsumerIssuerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        pki = directory / 'pki'
        pki.mkdir(mode=0o700)
        self.initial_root, self.initial_root_key = make_root('ModuLinkr private root')
        self.root_file = pki / 'root_ca.crt'
        self.root_file.write_bytes(self.initial_root.public_bytes(PEM))
        settings = Settings(str(directory / 'registry.sqlite'), 'a' * 64, ca_root=str(self.root_file))
        initial_directory = pki / 'consumer-issuer'
        initialize(initial_directory, self.initial_root, self.initial_root_key)
        self.mqtt = TestMqtt(directory, settings)
        self.rotation = self.mqtt.rotation = ConsumerIssuerRotation(self.mqtt)
        self.initial_issuer, self.initial_key = authority(settings, private=True)
        self.initial = fingerprint(self.initial_issuer)
        client, client_key = self.mqtt.files('consumer_mqtt')
        self.client_key = ec.generate_private_key(ec.SECP256R1())
        client_key.write_bytes(pem_key(self.client_key))
        client_key.chmod(0o600)
        old_payload = issue_for_authority(consumer_request(self.client_key, UID), UID, self.initial_issuer, self.initial_key)
        client.write_text(old_payload)
        self.mqtt.publish_consumer_metadata(old_payload.encode(), UID)
        self.registry = IdentityRegistry(settings.registry_path)
        self.old_leaf = self.registry.register(old_payload, UID, UID, 'consumer_mqtt')
        self.rotation.anchor.write_bytes(trust_anchor(initial_directory / 'certificate.pem'))
        self.rotation.crl.write_bytes(crl(self.initial_issuer, self.initial_key, []))
        self.initial_anchor = self.rotation.anchor.read_bytes()
        self.initial_crl = self.rotation.crl.read_bytes()

    def run_action(self, action, **kwargs):
        return self.rotation.operate(action, TARGET, REQUEST, self.initial, **kwargs)

    def sign_request(self, root, root_key, override=None, *, expires_at=None):
        request = x509.load_pem_x509_csr(self.rotation.material(TARGET, REQUEST).encode())
        extensions = [(item.value, item.critical) for item in request.extensions]
        if override:
            extensions = [(override if isinstance(item, type(override)) else item, critical)
                          for item, critical in extensions]
        certificate = issue_certificate(request.subject, request.public_key(), root.subject, root_key, extensions,
                                        expires_at=expires_at or root.not_valid_after_utc)
        return dict(certificate=certificate.public_bytes(PEM).decode(), ca_bundle=root.public_bytes(PEM).decode())

    def stage_corporate(self):
        root, key = make_root('Corporate private root')
        self.assertEqual(self.run_action('stage', mode='organization_manual'), {'state': 'awaiting_certificate'})
        materials = self.sign_request(root, key)
        uploaded = self.run_action('upload', **materials)
        self.assertTrue(uploaded['candidate']['root_requires_approval'])
        self.assertEqual(uploaded['candidate']['root_fingerprint'], fingerprint(root))
        self.run_action('validate', approved_root_sha256=fingerprint(root))
        return root, uploaded['candidate']

    def test_requires_root_approval_and_preserves_status_until_install(self):
        self.assertEqual(self.rotation.current_mode(TARGET), 'modulinkr_private')
        self.run_action('stage', mode='organization_manual')
        root, key = make_root('Corporate private root')
        self.run_action('upload', **self.sign_request(root, key))
        for confirmation in (None, 'f' * 64):
            with self.assertRaisesRegex(ValueError, 'consumer_issuer_root_approval_required'):
                self.run_action('validate', approved_root_sha256=confirmation)
        result = self.run_action('validate', approved_root_sha256=fingerprint(root))
        self.assertEqual(result['state'], 'validated')
        self.assertEqual(self.rotation.capabilities(), {TARGET: self.initial})
        self.assertEqual(self.rotation.anchor.read_bytes(), self.initial_anchor)
        self.assertEqual(self.mqtt.events, [])

    def test_rejects_incorrect_ca_profile_and_unrelated_root(self):
        self.run_action('stage', mode='organization_manual')
        root, key = make_root('Corporate private root')
        for extension in [
            x509.BasicConstraints(ca=True, path_length=1),
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH]),
            x509.KeyUsage(False, False, False, False, False, True, False, False, False),
        ]:
            with self.assertRaisesRegex(ValueError, 'consumer_issuer_profile_invalid'):
                self.run_action('upload', **self.sign_request(root, key, extension))
        materials = self.sign_request(root, key)
        other, _ = make_root('Unrelated private root')
        with self.assertRaisesRegex(ValueError, 'consumer_issuer_chain_invalid'):
            self.run_action('upload', **dict(materials, ca_bundle=other.public_bytes(PEM).decode()))

    def test_rejects_issuer_outliving_root_by_one_second(self):
        self.run_action('stage', mode='organization_manual')
        expires_at = self.initial_root.not_valid_after_utc + timedelta(seconds=1)
        materials = self.sign_request(self.initial_root, self.initial_root_key, expires_at=expires_at)
        with self.assertRaisesRegex(ValueError, 'consumer_issuer_profile_invalid'):
            self.run_action('upload', **materials)

    def test_shared_root_needs_no_new_approval(self):
        self.run_action('stage', mode='organization_manual')
        result = self.run_action('upload', **self.sign_request(self.initial_root, self.initial_root_key))
        self.assertFalse(result['candidate']['root_requires_approval'])
        self.assertEqual(self.run_action('validate')['state'], 'validated')

    def test_switches_after_overlap_and_excludes_retired_issuer_from_device_policy(self):
        root, candidate = self.stage_corporate()
        pending_key = self.rotation.state / REQUEST / 'authority.key'
        self.assertEqual(pending_key.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_action('install'), {'state': 'completed', 'candidate': candidate})
        self.assertEqual(self.rotation.capabilities(), {TARGET: candidate['fingerprint']})
        self.assertEqual(self.rotation.current_mode(TARGET), 'organization_manual')
        self.assertEqual(authority_root(self.mqtt.settings).read_bytes(), root.public_bytes(PEM))
        self.assertEqual(self.root_file.read_bytes(), self.initial_root.public_bytes(PEM))
        self.assertFalse(pending_key.exists())
        self.assertFalse(consumer_rotation_pending(self.mqtt.settings).exists())
        client, _ = self.mqtt.files('consumer_mqtt')
        leaf = validate_consumer_certificate(self.mqtt.settings, client, self.client_key, UID)
        self.assertEqual(json.loads((self.mqtt.consumer / 'metadata.json').read_text())['fingerprint'], fingerprint(leaf))
        self.assertIn(self.initial_anchor, self.mqtt.events[0][2])
        self.assertEqual(self.mqtt.events[0][2].count(b'BEGIN TRUSTED CERTIFICATE'), 2)
        self.assertEqual(self.mqtt.events[1][2], fingerprint(leaf))
        self.assertEqual(self.mqtt.events[2][2].count(b'BEGIN TRUSTED CERTIFICATE'), 1)
        self.assertNotIn(self.initial_anchor, self.mqtt.events[2][2])
        self.assertNotIn(root.public_bytes(PEM), self.rotation.anchor.read_bytes())
        fingerprints, changed = renew_consumer_crl(self.mqtt.settings, self.rotation.crl, None, self.initial_root)
        self.assertIn(self.old_leaf, fingerprints)
        self.assertFalse(changed)
        with self.registry.connection() as connection:
            self.assertIsNotNone(connection.execute('SELECT revoked_at FROM certificates WHERE fingerprint=?',
                                                    (self.old_leaf,)).fetchone()[0])

    def test_failed_reconnection_rolls_back_and_can_be_retried(self):
        self.stage_corporate()
        self.mqtt.failure = ValueError('mqtt_consumer_reconnection_unverified')
        with self.assertRaisesRegex(ValueError, 'mqtt_consumer_reconnection_unverified'):
            self.run_action('install')
        self.assertEqual(self.rotation.capabilities(), {TARGET: self.initial})
        self.assertEqual(self.rotation.anchor.read_bytes(), self.initial_anchor)
        self.assertEqual(self.rotation.crl.read_bytes(), self.initial_crl)
        self.assertEqual(self.mqtt.events[-1], ('consumer', 'connected', self.old_leaf))
        self.assertEqual(self.run_action('install')['state'], 'completed')

    def test_recovers_power_loss_before_retiring_original_trust(self):
        self.stage_corporate()
        self.mqtt.crash = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_action('install')
        self.assertTrue(self.rotation.pending.is_file())
        self.assertEqual(self.rotation.anchor.read_bytes().count(b'BEGIN TRUSTED CERTIFICATE'), 2)
        overlap = self.rotation.crl.read_bytes()
        self.assertEqual(overlap.count(b'BEGIN X509 CRL'), 2)
        self.assertEqual(renew_consumer_crl(self.mqtt.settings, self.rotation.crl, None, self.initial_root), (set(), False))
        self.assertEqual(self.rotation.crl.read_bytes(), overlap)
        ConsumerIssuerRotation(self.mqtt).recover()
        self.assertEqual(self.rotation.capabilities(), {TARGET: self.initial})
        self.assertEqual(self.rotation.anchor.read_bytes(), self.initial_anchor)
        self.assertEqual(self.rotation.crl.read_bytes(), self.initial_crl)
        self.assertEqual(self.mqtt.events[-1], ('consumer', 'connected', self.old_leaf))

    def test_recovers_commit_without_reinstating_previous_anchor(self):
        _, candidate = self.stage_corporate()
        complete = self.rotation._finish

        def interrupted(*_):
            raise KeyboardInterrupt()

        self.rotation._finish = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.run_action('install')
        self.rotation._finish = complete
        self.assertEqual(json.loads(self.rotation.pending.read_text())['state'], 'committed')
        self.assertEqual(self.rotation.anchor.read_bytes().count(b'BEGIN TRUSTED CERTIFICATE'), 1)
        ConsumerIssuerRotation(self.mqtt).recover()
        self.assertFalse(self.rotation.pending.exists())
        self.assertEqual(self.rotation.capabilities(), {TARGET: candidate['fingerprint']})
        self.assertEqual(self.rotation.anchor.read_bytes().count(b'BEGIN TRUSTED CERTIFICATE'), 1)

    @unittest.skipUnless(os.environ.get('MODULINKR_TEST_MOSQUITTO'), 'Mosquitto local de pruebas no configurado')
    def test_live_broker_accepts_new_issuer_and_preserves_device_listener(self):
        mqtt = self.mqtt
        directory = mqtt.broker.parent
        client, client_key = mqtt.files('consumer_mqtt')
        previous = directory / 'previous-client.pem'
        previous.write_bytes(client.read_bytes())
        self.registry.bind_mqtt(UID, UID, 'consumer_mqtt', 0)
        device_key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'gateway-mqtt-' + UID)])
        device_leaf = issue_certificate(subject, device_key.public_key(), self.initial_root.subject, self.initial_root_key, [
            (x509.BasicConstraints(ca=False, path_length=None), True),
            (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), False)])
        device, device_private = directory / 'device.pem', directory / 'device.key'
        device.write_bytes(device_leaf.public_bytes(PEM))
        device_private.write_bytes(pem_key(device_key))
        self.registry.register(device_leaf.public_bytes(PEM).decode(), UID, UID, 'gateway_mqtt')
        self.registry.bind_mqtt(UID, UID, 'gateway_mqtt', 255)
        acl = directory / 'acl'
        bindings, delegations, _, _ = policy_snapshot(self.registry.filename)
        acl.write_text(render_acl(bindings, delegations))
        public_crl = directory / 'devices.crl.pem'
        public_crl.write_bytes(crl(self.initial_root, self.initial_root_key, []))
        local = ensure_local_server(mqtt.broker, trust=mqtt.consumer / 'broker-ca.pem')
        first, second = socket.socket(), socket.socket()
        with first, second:
            for probe in (first, second):
                probe.bind(('127.0.0.1', 0))
            public_port, internal_port = (probe.getsockname()[1] for probe in (first, second))
        configuration = directory / 'mosquitto.conf'
        local_server = Path(local['certificate'])
        (mqtt.consumer / 'broker-ca.pem').write_bytes(local_server.read_bytes())
        configuration.write_text(broker_configuration(public_port, local_server, local['key'], self.root_file,
            acl, public_crl, bind='127.0.0.1', local_listener=(internal_port, local_server, local['key']),
            local_trust=(self.rotation.anchor, self.rotation.crl)))
        process = None

        def stop():
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)

        def verify(server, leaf, key, *, server_ca=None, port=internal_port):
            MqttCertificateOperations.verify_mqtt(server or local_server, leaf, key, port=port, server_ca=server_ca)

        def restart(service, operation):
            nonlocal process
            self.assertEqual((service, operation), ('broker', 'restart'))
            stop()
            process = subprocess.Popen([os.environ['MODULINKR_TEST_MOSQUITTO'], '-c', str(configuration)],
                                       stdout=subprocess.DEVNULL, stderr=log)
            for _ in range(100):
                if process.poll() is not None:
                    self.fail((directory / 'broker.log').read_text()[-1200:])
                try:
                    verify(local_server, device, device_private, port=public_port)
                    return
                except OSError:
                    time.sleep(0.05)
            self.fail('mqtt_public_listener_not_ready')

        with (directory / 'broker.log').open('ab') as log:
            try:
                restart('broker', 'restart')
                verify(local_server, previous, client_key)
                _, candidate = self.stage_corporate()
                with patch.object(mqtt, 'signal', side_effect=restart), patch.object(mqtt, 'verify_mqtt', side_effect=verify):
                    self.assertEqual(self.run_action('install')['candidate'], candidate)
                verify(local_server, client, client_key)
                verify(local_server, device, device_private, port=public_port)
                with self.assertRaises((OSError, ValueError)):
                    verify(local_server, previous, client_key)
                with self.assertRaises((OSError, ValueError)):
                    verify(local_server, client, client_key, port=public_port)
            finally:
                stop()
