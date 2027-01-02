"""Comprueba renovación TLS compartida y recuperación con material temporal."""

from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
import fcntl
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'deploy/server'))
sys.path.insert(0, str(REPO / 'gateway/service'))

import renew_certificate
from renew_certificate import PublicCertificateOperations, fingerprint


HOST = 'service.example.test'
REQUEST = 'a' * 32


class SharedCertificateSetup:
    host = HOST

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.provider = PublicCertificateOperations('native', self.directory / 'state')
        self.provider.hostname = self.directory / 'host'
        self.provider.hostname.write_text(self.host + '\n')
        self.provider.provider = self.directory / 'no-acme'
        self.provider.leaf, self.provider.key, self.provider.root, self.provider.endpoint = (
            self.directory / name for name in ('active.pem', 'active.key', 'authority.pem', 'endpoint.json'))
        self.provider.local_ca_key = self.directory / 'authority.key'
        self.provider.paths = tuple((path,) for path in (self.provider.leaf, self.provider.key, self.provider.root))
        self.enterContext(patch.object(self.provider, '_reload'))
        self.verify = self.enterContext(patch('renew_certificate.verify_services'))
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.ca_key, self.authority = self.issue_ca()
        self.provider.local_ca_key.write_bytes(self.key_bytes(self.ca_key))
        self.provider.local_ca_key.chmod(0o600)
        self.provider.key.write_bytes(self.key_bytes(self.key))
        self.provider.root.write_bytes(self.authority.public_bytes(serialization.Encoding.PEM))
        self.leaf = self.sign(self.csr(), self.ca_key, self.authority)
        self.provider.leaf.write_bytes(self.leaf)
        self.endpoint = dict(server_ca=self.provider.root.read_text())
        self.provider.endpoint.write_text(json.dumps(self.endpoint) + '\n')
        self.expected = fingerprint(self.leaf)

    @staticmethod
    def key_bytes(key):
        return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())

    @staticmethod
    def issue_ca():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name.from_rfc4514_string('CN=Authority')
        now = datetime.now(timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                       .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                       .not_valid_after(now + timedelta(days=1000))
                       .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
                       .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), True)
                       .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                       .sign(key, hashes.SHA256()))
        return key, certificate

    def csr(self):
        return (x509.CertificateSigningRequestBuilder().subject_name(x509.Name.from_rfc4514_string('CN=' + self.host))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(self.host)]), False).sign(self.key, hashes.SHA256()))

    @staticmethod
    def sign(csr, ca_key, ca):
        now = datetime.now(timezone.utc)
        leaf = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(ca.subject).public_key(csr.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(days=330))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
                .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, False)
                .sign(ca_key, hashes.SHA256()))
        return leaf.public_bytes(serialization.Encoding.PEM)

    def operation(self, action, target='api_server', **options):
        return self.provider.operate(action, target, REQUEST, self.expected, **options)

class SharedCertificateOperationsTests(SharedCertificateSetup, unittest.TestCase):
    def test_renews_a_current_certificate_without_replacing_shared_trust(self):
        self.assertEqual(self.provider.capabilities(), dict.fromkeys(('api_server', 'mqtt_server', 'keycloak_server'), self.expected))
        candidate = self.operation('stage', 'mqtt_server')['candidate']
        self.assertNotEqual(candidate['fingerprint'], self.expected)
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.assertEqual(self.operation('validate')['candidate'], candidate)
        self.assertEqual(self.operation('install', 'keycloak_server')['candidate'], candidate)
        self.assertEqual(fingerprint(self.provider.leaf.read_bytes()), candidate['fingerprint'])
        self.assertEqual(json.loads(self.provider.endpoint.read_text()), self.endpoint)
        self.assertEqual(self.provider.key.read_bytes(), self.key_bytes(self.key))
        self.assertFalse(self.provider.journal.exists())

    def test_disallows_new_root_and_restores_previous_leaf_if_activation_fails(self):
        self.provider.local_ca_key.unlink()
        self.assertEqual(self.operation('stage', mode='organization_manual')['state'], 'awaiting_certificate')
        csr = x509.load_pem_x509_csr(self.provider.material('api_server', REQUEST).encode())
        another_key, another_ca = self.issue_ca()
        with self.assertRaisesRegex(ValueError, 'certificate_service_trust_change_required'):
            self.operation('upload', certificate=self.sign(csr, another_key, another_ca).decode(),
                           ca_bundle=another_ca.public_bytes(serialization.Encoding.PEM).decode())
        candidate = self.sign(csr, self.ca_key, self.authority).decode()
        self.assertEqual(self.operation('upload', certificate=candidate, ca_bundle=self.provider.root.read_text())['state'],
                         'staged')
        self.assertEqual(self.operation('validate')['state'], 'validated')
        self.verify.side_effect = [ValueError('certificate_service_tls_unverified'), None]
        with self.assertRaisesRegex(ValueError, 'certificate_service_tls_unverified'):
            self.operation('install')
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.assertFalse(self.provider.journal.exists())
        self.assertEqual(self.verify.call_count, 2)

    def test_new_root_can_prepare_but_install_waits_for_all_connections(self):
        self.provider.trust = Mock()
        self.provider.trust.current.return_value = None
        self.provider.trust.activation.side_effect = ValueError('certificate_service_trust_destinations_unverified')
        self.provider.probe_port = '18885'
        probe = self.enterContext(patch.object(self.provider, '_start_probe'))
        ca_key, authority = self.issue_ca()
        self.assertIn('organization_manual', self.provider.modes()['api_server'])
        self.operation('stage', mode='organization_manual')
        csr = x509.load_pem_x509_csr(self.provider.material('api_server', REQUEST).encode())
        authority_pem = authority.public_bytes(serialization.Encoding.PEM)
        issued = self.sign(csr, ca_key, authority)
        candidate = self.operation('upload', mode='organization_manual', certificate=issued.decode(),
                                   ca_bundle=authority_pem.decode())['candidate']
        self.assertEqual(candidate['root_fingerprint'], fingerprint(authority_pem))
        self.assertTrue(candidate['root_requires_approval'])
        with self.assertRaisesRegex(ValueError, 'issuer_root_approval_required'):
            self.operation('validate', mode='organization_manual', deployment_id='112233445566')
        self.provider.trust.publish.assert_not_called()
        self.operation('validate', mode='organization_manual', deployment_id='112233445566',
                       approved_root_sha256=candidate['root_fingerprint'])
        plan = self.provider.trust.publish.call_args.args[0]
        self.assertEqual(plan['candidate_fingerprint'], candidate['fingerprint'])
        self.assertEqual(plan['expected_fingerprint'], self.expected)
        self.assertEqual(plan['old_ca'], self.provider.root.read_text())
        self.assertEqual(plan['next_ca'], authority_pem.decode())
        self.assertGreater(plan['expires_at'], time.time())
        probe.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'certificate_service_trust_destinations_unverified'):
            self.operation('install', mode='organization_manual')
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.assertEqual(json.loads(self.provider.endpoint.read_text()), self.endpoint)
        self.verify.assert_not_called()
        self.provider.trust.activation.side_effect = None
        self.provider.trust.activation.return_value = nullcontext(dict(plan, candidate_fingerprint='f' * 64))
        with self.assertRaisesRegex(ValueError, 'certificate_candidate_changed'):
            self.operation('install', mode='organization_manual')
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.provider.trust.activation.return_value = nullcontext(plan)
        self.operation('install', mode='organization_manual')
        self.assertEqual(self.provider.leaf.read_bytes(), issued)
        self.assertEqual(self.provider.root.read_bytes(), authority_pem)
        self.assertEqual(self.provider.current_mode('api_server'), 'organization_manual')
        self.provider.trust.finish.assert_called_once_with(REQUEST)

    def test_resume_rejects_a_missing_leaf_without_stopping_the_worker(self):
        self.provider.trust = Mock()
        self.provider.probe_port = '18885'
        self.provider._candidate_path(REQUEST).mkdir()
        self.provider.trust.current.return_value = {
            'request_id': REQUEST, 'probe_port': 18885, 'expected_fingerprint': self.expected,
            'candidate_fingerprint': 'f' * 64,
        }
        with patch.object(self.provider, '_start_probe') as probe:
            self.provider.resume_probe()
        probe.assert_not_called()
        self.provider.trust.finish.assert_called_once_with(REQUEST)


class NativeWebrootRenewalTests(SharedCertificateSetup, unittest.TestCase):
    host = 'service.example.net'

    def setUp(self):
        super().setUp()
        self.provider.local_ca_key.unlink()
        self.provider.hostname = self.provider.hostname.resolve()
        self.profile = self.provider.hostname.with_name('webroot-acme.json')
        self.config = {'lineage': self.host, 'root_sha256': fingerprint(self.authority.public_bytes(
            serialization.Encoding.PEM))}
        self.profile.write_text(json.dumps(self.config))
        directory = self.directory.resolve()
        self.certbot_state = directory / 'letsencrypt'
        self.webroot = directory / 'public'
        self.webroot.mkdir()
        archive = self.certbot_state / 'archive' / self.host
        live = self.certbot_state / 'live' / self.host
        archive.mkdir(parents=True)
        live.mkdir(parents=True)
        self.renewal = self.certbot_state / 'renewal' / (self.host + '.conf')
        self.renewal.parent.mkdir()
        self.renewal.write_text(f'archive_dir = {archive}\n' + ''.join(
            f'{field} = {live / name}\n' for field, name in (
                ('cert', 'cert.pem'), ('privkey', 'privkey.pem'), ('chain', 'chain.pem'),
                ('fullchain', 'fullchain.pem'))) + '[renewalparams]\ninstaller = nginx\n')
        self.certbot_leaf, self.certbot_key = archive / 'fullchain1.pem', archive / 'privkey1.pem'
        self.certbot_leaf.write_bytes(self.leaf)
        self.certbot_key.write_bytes(self.key_bytes(self.key))
        self.certbot_key.chmod(0o600)
        (live / 'fullchain.pem').symlink_to(self.certbot_leaf)
        (live / 'privkey.pem').symlink_to(self.certbot_key)
        self.lock = directory / 'package.lock'
        self.lock.touch()
        self.enterContext(patch.multiple(renew_certificate, NATIVE_ACME_STATE=self.certbot_state,
                                        NATIVE_ACME_WEBROOT=self.webroot,
                                        NATIVE_ACME_USER_CONFIG=directory / 'absent.ini',
                                        NATIVE_ACME_LOCK=self.lock))
        self.enterContext(patch('renew_certificate.shutil.which', return_value='/usr/bin/certbot'))
        self.issued = self.sign(self.csr(), self.ca_key, self.authority)
        self.certbot = Mock()
        run = subprocess.run

        def issue(command, *args, **kwargs):
            if command[0] != '/usr/bin/certbot':
                return run(command, *args, **kwargs)
            self.certbot(command)
            self.certbot_leaf.write_bytes(self.issued)
            return subprocess.CompletedProcess(command, 0)

        self.enterContext(patch('renew_certificate.subprocess.run', side_effect=issue))

    def test_address_uses_an_independent_series_and_keeps_both_dns_names(self):
        candidate = 'new.example.net'
        names = x509.SubjectAlternativeName([x509.DNSName(candidate), x509.DNSName(self.host)])
        csr = (x509.CertificateSigningRequestBuilder().subject_name(self.csr().subject)
               .add_extension(names, False).sign(self.key, hashes.SHA256()))
        leaf = self.sign(csr, self.ca_key, self.authority)
        lineage = 'modulinkr-' + REQUEST
        previous = self.renewal.read_bytes()
        run = subprocess.run

        def issue(command, *args, **kwargs):
            if command[0] != '/usr/bin/certbot':
                return run(command, *args, **kwargs)
            self.assertEqual(command[command.index('--cert-name') + 1], lineage)
            self.assertEqual(json.loads(command[command.index('--webroot-map') + 1]),
                             {candidate: str(self.webroot), self.host: str(self.webroot)})
            live = self.certbot_state / 'live' / lineage
            live.mkdir()
            (live / 'fullchain.pem').write_bytes(leaf)
            (live / 'privkey.pem').write_bytes(self.key_bytes(self.key))
            (live / 'privkey.pem').chmod(0o600)
            (self.renewal.parent / (lineage + '.conf')).write_bytes(previous.replace(self.host.encode(), lineage.encode()))
            return subprocess.CompletedProcess(command, 0)

        with patch('renew_certificate.subprocess.run', side_effect=issue):
            values, updates = self.provider.address_material(candidate, REQUEST)
        self.assertEqual(values[0], leaf)
        self.assertEqual(self.renewal.read_bytes(), previous)
        self.assertEqual(self.provider._host(), self.host)
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.provider.hostname.write_text(candidate + '\n')
        self.provider.hostname.with_name('service-aliases.json').write_text(json.dumps([self.host]))
        self.provider.leaf.write_bytes(leaf)
        self.profile.write_bytes(updates[self.profile])
        self.assertEqual(self.provider.capabilities()['api_server'], fingerprint(leaf))
        with self.assertRaises(ValueError):
            self.provider._trusted_material(self.issued.decode(), self.provider.key.read_text())

    def test_manual_renewal_uses_webroot_and_stages_before_install(self):
        self.assertEqual(self.provider.current_mode('api_server'), 'public_acme')
        self.assertIn('public_acme', self.provider.modes()['api_server'])
        candidate = self.operation('stage', 'mqtt_server')['candidate']
        self.certbot.assert_called_once_with([
            '/usr/bin/certbot', 'certonly', '--non-interactive', '--server', renew_certificate.LETS_ENCRYPT,
            '--config-dir', str(self.certbot_state), '--cert-name', self.host, '--webroot',
            '--webroot-map', json.dumps({self.host: str(self.webroot)}), '--no-directory-hooks', '--force-renewal'])
        self.assertEqual(candidate['fingerprint'], fingerprint(self.issued))
        self.assertNotIn('root_requires_approval', candidate)
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.assertEqual(self.operation('validate')['state'], 'validated')
        self.assertEqual(self.operation('install', 'keycloak_server')['state'], 'completed')
        self.assertEqual(self.provider.leaf.read_bytes(), self.issued)
        self.assertEqual(json.loads(self.provider.endpoint.read_text()), self.endpoint)

    def test_automatic_renewal_uses_webroot_without_forcing(self):
        with patch('renew_certificate.setup_tls.due_for_renewal', return_value=True):
            self.provider.auto_renew()
        self.certbot.assert_called_once()
        args = self.certbot.call_args.args[0]
        self.assertIn('--keep-until-expiring', args)
        self.assertNotIn('--force-renewal', args)
        self.assertEqual(self.provider.leaf.read_bytes(), self.issued)

    def test_existing_candidate_is_reused_without_another_issuance(self):
        self.certbot_leaf.write_bytes(self.issued)
        result = self.operation('stage')
        self.assertEqual(result['candidate']['fingerprint'], fingerprint(self.issued))
        self.certbot.assert_not_called()

    def test_candidate_from_another_root_cannot_be_installed(self):
        key, authority = self.issue_ca()
        self.issued = self.sign(self.csr(), key, authority)
        with self.assertRaises(ValueError):
            self.operation('stage')
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        self.assertFalse(self.provider._candidate_path(REQUEST).exists())

    def test_protection_rejects_legacy_hooks_and_untrusted_inputs(self):
        config = self.renewal.read_text()
        self.renewal.write_text(config + "deploy_hook = /etc/unsafe\n")
        self.assertEqual(self.provider.capabilities(), {})
        self.renewal.write_text(config)
        cli_config = self.certbot_state / 'cli.ini'
        cli_config.write_text('installer = nginx\n')
        self.assertEqual(self.provider.capabilities(), {})
        cli_config.unlink()
        self.webroot.chmod(0o777)
        self.assertEqual(self.provider.capabilities(), {})
        self.webroot.chmod(0o755)
        self.profile.chmod(0o666)
        self.assertEqual(self.provider.capabilities(), {})
        self.profile.chmod(0o600)
        self.profile.write_text(json.dumps(dict(self.config, root_sha256='0' * 64)))
        self.assertEqual(self.provider.capabilities(), {})
        self.profile.write_text(json.dumps(self.config))
        self.provider.root.write_bytes(self.provider.root.read_bytes() * 2)
        self.assertEqual(self.provider.capabilities(), {})
        self.certbot.assert_not_called()

    def test_active_legacy_owner_and_package_update_block_issuance(self):
        legacy = self.profile.with_name('public-certbot-owner')
        legacy.touch()
        self.assertEqual(self.provider.capabilities(), {})
        legacy.unlink()
        with self.lock.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, 'certificate_operation_busy'):
                self.operation('stage')
        self.certbot.assert_not_called()

    def test_compose_and_existing_dns_renewal_ignore_the_native_profile(self):
        self.provider.platform = 'compose'
        self.assertEqual(self.provider.current_mode('api_server'), 'organization_manual')
        self.provider.provider.write_text(self.host)
        root = self.provider.root.read_bytes()
        for platform in ('native', 'compose'):
            with self.subTest(platform=platform):
                self.provider.platform = platform
                with patch('renew_certificate.setup_tls.server_material', side_effect=[
                        (self.leaf, self.key_bytes(self.key), root), (self.issued, self.key_bytes(self.key), root)]) as dns:
                    self.assertEqual(self.provider._issue_acme(self.expected, manual=True)[0], self.issued)
                self.assertEqual(dns.call_count, 2)
                self.assertEqual(dns.call_args.kwargs, {'renew': True, 'force': True})
        self.certbot.assert_not_called()


class CertificateQueueTests(SharedCertificateSetup, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from api import certificate_operation_worker as worker

        with (patch.object(worker, 'PublicCertificateOperations', return_value=self.provider),
              patch.object(worker, 'MqttCertificateOperations') as mqtt,
              patch.object(worker, 'ConsumerIssuerRotation') as authority,
              patch.object(worker, 'EquipmentIssuerRotation') as equipment):
            mqtt.return_value.capabilities.return_value = {}
            mqtt.return_value.modes.return_value = {}
            authority.return_value.capabilities.return_value = {}
            authority.return_value.modes.return_value = {}
            equipment.return_value.capabilities.return_value = {}
            equipment.return_value.modes.return_value = {}
            operations = worker.CertificateOperations('compose', self.directory / 'worker')
        self.addCleanup(operations.executor.shutdown)
        self.operations = operations
        self.request = dict(target='api_server', request_id=REQUEST, expected_fingerprint=self.expected,
                            deployment_id='112233445566')

    def test_requires_validation_and_serializes_renewals_using_the_same_certificate(self):
        operations, request = self.operations, self.request
        self.assertEqual(operations.call(dict(action='stage', **request))['state'], 'requested')
        operations.executor.submit(lambda: None).result(timeout=10)
        staged = operations.call(dict(action='status', **request))
        self.assertEqual(staged['state'], 'staged')
        self.assertEqual(operations.call(dict(action='stage', **request)), staged)
        separate_flow = dict(request, target='mqtt_server', request_id='b' * 32)
        with self.assertRaisesRegex(ValueError, 'certificate_operation_busy'):
            operations.call(dict(action='stage', **separate_flow))
        with self.assertRaisesRegex(ValueError, 'certificate_candidate_state_invalid'):
            operations.call(dict(action='install', **request))
        operations.call(dict(action='validate', **request))
        operations.executor.submit(lambda: None).result(timeout=10)
        self.assertEqual(operations.call(dict(action='status', **request))['state'], 'validated')
        self.assertEqual(operations.call(dict(action='install', **request))['state'], 'installing')
        operations.executor.submit(lambda: None).result(timeout=10)
        self.assertEqual(operations.call(dict(action='status', **request))['state'], 'completed')
        self.assertEqual(fingerprint(self.provider.leaf.read_bytes()), staged['candidate']['fingerprint'])

    def test_expired_trust_plan_releases_the_shared_certificate_for_renewal(self):
        operations, request = self.operations, self.request
        operations.public_trust = Mock()
        operations.public_trust.current.return_value = {'request_id': REQUEST}
        operations.public_trust.ready.return_value = False
        job = dict(request, mode='organization_manual')
        candidate = dict(fingerprint='f' * 64, issuer='Candidate', not_after=time.time() + 86400,
                         root_requires_approval=True)
        operations._save(job, state='validated', candidate=candidate, reason=None)

        status = dict(action='status', **request)
        self.assertEqual(operations.call(status)['reason'], 'certificate_service_trust_destinations_unverified')
        operations.public_trust.ready.return_value = True
        self.assertIsNone(operations.call(status)['reason'])
        operations.public_trust.current.return_value = None
        self.assertEqual(operations.call(status), dict(state='failed', candidate=None,
                                                      reason='certificate_service_trust_check_expired'))
        self.assertEqual(self.provider.leaf.read_bytes(), self.leaf)
        replacement = dict(request, request_id='b' * 32)
        self.assertEqual(operations.call(dict(action='stage', **replacement))['state'], 'requested')


class PublicTrustProbeTests(SharedCertificateSetup, unittest.TestCase):
    @unittest.skipUnless('MODULINKR_TEST_LOOPBACK' in os.environ, 'requiere sockets locales')
    def test_candidate_endpoint_requires_mutual_tls_and_supports_both_clients(self):
        from api.public_trust_probe import HEAD, MQTT_RESULT, PublicTrustProbe

        authority, candidate_ca = self.issue_ca()
        leaf = self.sign(self.csr(), authority, candidate_ca)
        candidate_path = self.directory / 'candidate.pem'
        candidate_path.write_bytes(leaf)
        old_client = self.directory / 'client.pem'
        old_client.write_bytes(self.leaf)
        accepted = Mock(return_value=True)
        probe = PublicTrustProbe(('127.0.0.1', 0), candidate_path, self.provider.key, self.provider.root,
                                 REQUEST, int(time.time()) + 30, accepted)
        self.addCleanup(probe.close)
        candidate_pem = candidate_ca.public_bytes(serialization.Encoding.PEM).decode()
        address = probe.listener.server_address

        def request(ca_pem, payload, authenticate=True):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_verify_locations(cadata=ca_pem)
            if authenticate:
                context.load_cert_chain(old_client, self.provider.key)
            with socket.create_connection(address, timeout=3) as connection:
                with context.wrap_socket(connection, server_hostname=HOST) as tls:
                    tls.sendall(payload)
                    return tls.recv(1024)

        with self.assertRaises(ssl.SSLError):
            request(self.provider.root.read_text(), HEAD + b'\r\n')
        with self.assertRaises((ssl.SSLError, ConnectionError)):
            request(candidate_pem, HEAD + b'\r\n', authenticate=False)
        accepted.assert_not_called()

        self.assertTrue(request(candidate_pem, HEAD + b'\r\n').startswith(b'HTTP/1.1 204'))
        connect = b'\x00\x04MQTT\x04\x02\x00\x1e\x00\x01n'
        self.assertEqual(request(candidate_pem, bytes([0x10, len(connect)]) + connect), MQTT_RESULT)
        self.assertEqual(accepted.call_count, 2)
        for call in accepted.call_args_list:
            self.assertEqual(call.args[0], REQUEST)
            self.assertEqual(fingerprint(call.args[1].encode()), self.expected)

    @unittest.skipUnless('MODULINKR_TEST_LOOPBACK' in os.environ, 'requiere sockets locales')
    def test_slow_tls_handshake_has_its_own_timeout(self):
        from api import public_trust_probe

        self.enterContext(patch.multiple(public_trust_probe, TLS_HANDSHAKE_TIMEOUT=3, CLIENT_REQUEST_TIMEOUT=0.1))
        accepted = Mock(return_value=True)
        probe = public_trust_probe.PublicTrustProbe(
            ('127.0.0.1', 0), self.provider.leaf, self.provider.key, self.provider.root,
            REQUEST, time.time() + 10, accepted)
        self.addCleanup(probe.close)

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        context.load_verify_locations(cafile=str(self.provider.root))
        context.load_cert_chain(self.provider.leaf, self.provider.key)
        address = probe.listener.server_address
        handshake_started = Event()
        wrap_server_socket = probe.listener.context.wrap_socket

        def start_handshake(connection, **options):
            handshake_started.set()
            return wrap_server_socket(connection, **options)

        with patch.object(probe.listener.context, 'wrap_socket', side_effect=start_handshake):
            with socket.create_connection(address, timeout=3) as connection:
                self.assertTrue(handshake_started.wait(3))
                time.sleep(0.2)
                with context.wrap_socket(connection, server_hostname=HOST) as tls:
                    tls.sendall(public_trust_probe.HEAD + b'\r\n')
                    self.assertEqual(tls.recv(1024), public_trust_probe.HTTP_RESULT)

        with socket.create_connection(address, timeout=3) as connection:
            with context.wrap_socket(connection, server_hostname=HOST) as tls:
                tls.settimeout(1)
                self.assertEqual(tls.recv(1), b'')

        accepted.assert_called_once()
        request_id, certificate = accepted.call_args.args
        self.assertEqual(request_id, REQUEST)
        self.assertEqual(fingerprint(certificate.encode()), self.expected)
