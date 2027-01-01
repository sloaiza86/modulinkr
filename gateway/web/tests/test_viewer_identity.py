"""Comprueba el aprovisionamiento del visor con certificados temporales."""
from datetime import datetime, timedelta, timezone
import errno
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))

from cloud_client import CloudError, CloudSettings
import viewer_identity as viewer


HOST = 'viewer.example.test'
REQUEST = 'a' * 32


def make_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_certificate(host, key, *, signer=None, ca=False, usage=ExtendedKeyUsageOID.SERVER_AUTH):
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    if signer:
        issuer, signing_key = signer[0].subject, signer[1]
    else:
        issuer, signing_key = subject, key
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
               .not_valid_after(now + timedelta(days=180))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()), critical=False))
    if not ca:
        builder = (builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
                   .add_extension(x509.ExtendedKeyUsage([usage]), critical=False))
    return builder.sign(signing_key, hashes.SHA256())


class ViewerIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / 'identity'
        self.legacy_cert = self.root / 'legacy.pem'
        self.legacy_key = self.root / 'legacy.key'
        self.configuration = CloudSettings('https://api.example.test', str(self.root / 'api.pem'), str(self.root / 'api.key'))

    def arguments(self, action, **overrides):
        values = dict(action=action, directory=self.directory, active_certificate=self.legacy_cert,
                      active_key=self.legacy_key, origin=f'https://{HOST}:8443', identity_config=None,
                      key=None, issuer_root=None, request_id=REQUEST, system_trust=False,
                      bootstrap=False, san=['gateway.local', '127.0.0.1'])
        values.update(overrides)
        return SimpleNamespace(**values)

    def save_fixture(self, name, data, mode=0o644):
        path = self.root / name
        path.write_bytes(data)
        path.chmod(mode)
        return path

    def test_local_bootstrap_is_atomic_and_preserves_previous_material(self):
        with patch.object(viewer.socket, 'gethostname', return_value='gateway'):
            result = viewer.provision(self.arguments('bootstrap-local'), self.configuration)
        self.assertEqual((result['state'], result['mode']), ('installed', 'local'))
        certificate, private_key = Path(result['certificate_file']), Path(result['key_file'])
        self.assertEqual(private_key.stat().st_mode & 0o777, 0o600)
        leaf = x509.load_pem_x509_certificate(certificate.read_bytes())
        sans = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertEqual(sans.get_values_for_type(x509.DNSName), [HOST, 'gateway.local'])
        self.assertEqual([str(value) for value in sans.get_values_for_type(x509.IPAddress)], ['127.0.0.1'])
        self.assertFalse(leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertEqual((leaf.not_valid_after_utc - leaf.not_valid_before_utc).days, 3650)
        original = certificate.read_bytes(), private_key.read_bytes()
        repeated = viewer.provision(self.arguments('bootstrap'), self.configuration, client_factory=Mock())
        self.assertEqual(repeated['state'], 'preserved')
        self.assertEqual((certificate.read_bytes(), private_key.read_bytes()), original)
        self.legacy_cert.write_bytes(b'fixture')
        with self.assertRaisesRegex(ValueError, 'viewer_tls_pair_incomplete'):
            viewer.provision(self.arguments('bootstrap'), self.configuration)
        self.assertEqual(self.legacy_cert.read_bytes(), b'fixture')
        self.assertFalse(self.legacy_key.exists())

    def test_bootstrap_keeps_the_complete_dns_name_in_the_san(self):
        for host in ('g' * 51 + '.gateway.test', 'g' * 52 + '.gateway.test',
                     '.'.join(['g' * 63] * 3 + ['x' * 61])):
            with self.subTest(length=len(host)):
                result = viewer._local_pair(self.root / str(len(host)), host, ('192.0.2.10',))
                certificate = Path(result['certificate_file']).read_bytes()
                leaf = x509.load_pem_x509_certificate(certificate)
                self.assertEqual(bool(leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)), len(host) <= 64)
                viewer.validate_material(host, 'local', certificate, Path(result['key_file']).read_bytes())
                root = self.root / str(len(host))
                key, request = viewer._request(root, REQUEST, host, None)
                self.assertEqual(viewer._request(root, REQUEST, host, None), (key, request))
                csr = x509.load_pem_x509_csr(request)
                self.assertTrue(csr.is_signature_valid)
                names = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName)
                self.assertEqual(names.value.get_values_for_type(x509.DNSName), [host])
                self.assertEqual(names.critical, len(host) > 64)
                self.assertEqual(bool(csr.subject), len(host) <= 64)
                with self.assertRaisesRegex(ValueError, 'viewer_request_identity_changed'):
                    viewer._request(root, REQUEST, 'other.gateway.test', None)

    def test_failed_pair_publication_exposes_no_half_install(self):
        original = viewer.write_atomic
        def fail_key(path, data, mode):
            if path.name == viewer.PRIVATE_KEY:
                raise OSError('fixture publication failure')
            return original(path, data, mode)
        with patch.object(viewer, 'write_atomic', side_effect=fail_key), self.assertRaises(OSError):
            viewer.provision(self.arguments('bootstrap-local'), self.configuration)
        self.assertFalse((self.directory / 'live').exists())
        self.assertEqual(list(self.directory.glob('.viewer-*')), [])

    def test_external_issuer_is_validated_and_active_pair_is_untouched(self):
        authority_key, key = make_key(), make_key()
        authority = make_certificate('test root', authority_key, ca=True)
        root = self.save_fixture('root.pem', viewer._pem(authority))
        leaf = make_certificate(HOST, key, signer=(authority, authority_key))
        chain = self.save_fixture('chain.pem', viewer._pem(leaf))
        key_file = self.save_fixture('key.pem', viewer._key_pem(key), 0o600)
        self.legacy_cert.write_bytes(b'previous certificate')
        self.legacy_key.write_bytes(b'previous key')
        args = self.arguments('provision', mode='organization', bootstrap=True, certificate=chain, key=key_file, issuer_root=root)
        staged = viewer.provision(args, self.configuration)
        self.assertEqual(staged['state'], 'staged')
        self.assertEqual(Path(staged['issuer_root_file']).read_bytes(), root.read_bytes())
        self.assertEqual(self.legacy_cert.read_bytes(), b'previous certificate')
        self.assertFalse((self.directory / 'live').exists())
        self.assertEqual(viewer.provision(args, self.configuration), staged)
        chain.write_bytes(viewer._pem(leaf) + viewer._key_pem(key))
        with self.assertRaisesRegex(ValueError, 'viewer_public_certificate_invalid'):
            viewer.provision(args, self.configuration)
        bad_name = make_certificate('wrong.example.test', key, signer=(authority, authority_key))
        chain.write_bytes(viewer._pem(bad_name))
        with self.assertRaisesRegex(ValueError, 'viewer_certificate_san_mismatch'):
            viewer.provision(args, self.configuration)
        client_auth = make_certificate(HOST, key, signer=(authority, authority_key), usage=ExtendedKeyUsageOID.CLIENT_AUTH)
        chain.write_bytes(viewer._pem(client_auth))
        with self.assertRaisesRegex(ValueError, 'viewer_certificate_server_auth_required'):
            viewer.provision(args, self.configuration)

    def test_vm_csr_is_idempotent_and_returned_root_needs_local_pin(self):
        authority_key = make_key()
        authority = make_certificate('test root', authority_key, ca=True)
        root = self.save_fixture('issuer-root.pem', viewer._pem(authority))
        client = Mock()
        leaves = {}
        key = make_key()
        key_file = self.save_fixture('key.pem', viewer._key_pem(key), 0o600)
        def issue(method, path, body, **_):
            self.assertEqual((method, path), ('POST', 'certificates/viewer/requests'))
            self.assertEqual(set(body), {'request_id', 'csr'})
            request = x509.load_pem_x509_csr(body['csr'].encode())
            self.assertTrue(request.is_signature_valid)
            self.assertEqual(viewer._spki(request.public_key()), viewer._spki(key.public_key()))
            self.assertEqual(request.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,
                             x509.SubjectAlternativeName([x509.DNSName(HOST)]))
            if body['request_id'] not in leaves:
                leaves[body['request_id']] = viewer._pem(make_certificate(HOST, key, signer=(authority, authority_key))).decode()
            return dict(mode='modulinkr_private', state='issued', issuer_root=root.read_text(), certificate=leaves[body['request_id']])
        client.request.side_effect = issue
        args = self.arguments('request-vm', key=key_file, issuer_root=root)
        one = viewer.provision(args, self.configuration, client_factory=lambda _: client)
        two = viewer.provision(args, self.configuration, client_factory=lambda _: client)
        self.assertEqual(one, two)
        self.assertEqual(client.request.call_args_list[0].kwargs['body'], client.request.call_args_list[1].kwargs['body'])
        response = issue('POST', 'certificates/viewer/requests', client.request.call_args.kwargs['body'])
        response['issuer_root'] = viewer._pem(make_certificate('untrusted root', key, ca=True)).decode()
        client.request.side_effect = None
        client.request.return_value = response
        with self.assertRaisesRegex(ValueError, 'viewer_issuer_root_mismatch'):
            viewer.provision(args, self.configuration, client_factory=lambda _: client)
        self.assertFalse((self.directory / 'live').exists())
        client.request.side_effect = issue
        args.bootstrap = True
        installed = viewer.provision(args, self.configuration, client_factory=lambda _: client)
        self.assertEqual((installed['state'], installed['mode']), ('installed', 'modulinkr_private'))
        self.assertEqual(Path(installed['issuer_root_file']).read_bytes(), root.read_bytes())

    def test_bootstrap_only_falls_back_for_unavailable_transport(self):
        def offline(*_):
            try:
                raise ConnectionRefusedError(errno.ECONNREFUSED, 'fixture unavailable')
            except OSError:
                raise CloudError('api_unavailable') from None
        def invalid_tls(*_):
            try:
                raise ssl.SSLCertVerificationError('fixture invalid issuer')
            except OSError:
                raise CloudError('api_unavailable') from None
        args = self.arguments('bootstrap')
        with self.assertRaises(CloudError):
            viewer.provision(args, self.configuration, client_factory=invalid_tls)
        self.assertFalse((self.directory / 'live').exists())
        with patch.object(viewer.socket, 'gethostname', return_value='taller'):
            result = viewer.provision(args, self.configuration, client_factory=offline)
        self.assertEqual((result['state'], result['mode']), ('installed', 'local'))
        self.assertTrue(viewer.certificate_alias(result['certificate_file'], 'taller.local', HOST))

    def test_pending_public_issuance_is_retried_with_same_csr_without_installing(self):
        client = Mock()
        client.request.return_value = dict(request_id=REQUEST, mode='public_acme', state='pending')
        args = self.arguments('request-vm')
        with patch.object(viewer.time, 'monotonic', side_effect=[0, 1, 1, 4, 4, 120]), \
                patch.object(viewer.time, 'sleep'), self.assertRaisesRegex(ValueError, 'viewer_issuance_pending'):
            viewer.provision(args, self.configuration, client_factory=lambda _: client)
        self.assertEqual(client.request.call_count, 2)
        self.assertEqual(client.request.call_args_list[0].kwargs['body'], client.request.call_args_list[1].kwargs['body'])
        self.assertTrue((self.directory / 'requests' / REQUEST / 'request.csr').is_file())
        self.assertFalse((self.directory / 'live').exists())


if __name__ == '__main__':
    unittest.main()
