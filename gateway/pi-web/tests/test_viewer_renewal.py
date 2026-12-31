"""Comprueba la renovación pública y la recuperación del visor con material temporal."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket
import ssl
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from test_viewer_identity import HOST, make_certificate, make_key, viewer
import viewer_renewal as renewal


GATEWAY_UID = '123456abcdef'


class ViewerRenewalTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.now = datetime.now(timezone.utc)
        self.key = make_key()
        self.issuer_key = make_key()
        self.issuer = make_certificate('fixture root', self.issuer_key, ca=True)
        self.old = self.leaf(2)
        self.candidate = self.leaf(90)
        self.old_fingerprint = renewal._fingerprint(self.old)
        self.candidate_fingerprint = renewal._fingerprint(self.candidate)
        self.key_pem = viewer._key_pem(self.key)
        directory = viewer.private_directory(self.path / 'tls')
        result = viewer._install(directory / 'live', 'public_acme', self.old, self.key_pem)
        self.site = renewal.ManagedViewer(directory, Path(result['certificate_file']), Path(result['key_file']),
                                          f'https://{HOST}', 443)
        self.journal = directory / 'renewal' / 'trial'
        self.origin_file = self.path / 'identity.json'
        self.origin_file.write_text(json.dumps({'public_origin': self.site.origin}))
        self.env = {'MODULINKR_WEB_CERT': str(self.site.certificate), 'MODULINKR_WEB_KEY': str(self.site.key),
                    'MODULINKR_IDENTITY_CONFIG': str(self.origin_file), 'MODULINKR_VIEWER_TRUST_CERT': ''}
        root = self.path / 'root.pem'
        root.write_bytes(viewer._pem(self.issuer))
        self.enterContext(patch.dict('os.environ', {'SSL_CERT_FILE': str(root)}))
        self.client = Mock(identity={'device_uid': GATEWAY_UID})
        self.client.request.side_effect = self.issue
        self.restarts = []

    def leaf(self, days):
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
        leaf = (x509.CertificateBuilder().subject_name(subject).issuer_name(self.issuer.subject)
                .public_key(self.key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(self.now - timedelta(days=5)).not_valid_after(self.now + timedelta(days=days))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .sign(self.issuer_key, hashes.SHA256()))
        return viewer._pem(leaf)

    def issue(self, method, path, *, body=None, timeout=None):
        if method == 'GET':
            self.assertEqual(path, 'certificates')
            return {'deployment_id': GATEWAY_UID, 'viewer_policy': {'state': 'available', 'mode': 'public_acme'}}
        self.assertEqual((method, path), ('POST', 'certificates/viewer/requests'))
        csr = x509.load_pem_x509_csr(body['csr'].encode())
        self.assertTrue(csr.is_signature_valid)
        self.assertEqual(viewer._spki(csr.public_key()), viewer._spki(self.key.public_key()))
        self.assertEqual(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,
                         x509.SubjectAlternativeName([x509.DNSName(HOST)]))
        return {'request_id': body['request_id'], 'state': 'issued', 'mode': 'public_acme',
                'certificate': self.candidate.decode(), 'issuer_root': None}

    def restart(self):
        self.restarts.append(renewal._fingerprint(self.site.certificate.read_bytes()))

    def renew(self, verify):
        return renewal.renew(self.site, None, GATEWAY_UID, now=self.now, client_factory=lambda _: self.client,
                             restart=self.restart, verify=verify)

    def test_renewal_keeps_the_same_origin_and_key_and_never_uses_manual_stage(self):
        staged = self.site.directory / 'staged' / ('a' * 32)
        viewer._install(staged, 'organization', self.old, self.key_pem, staged=True)
        verify = Mock(return_value=True)
        result = self.renew(verify)
        self.assertEqual((result['state'], result['fingerprint']), ('renewed', self.candidate_fingerprint))
        verify.assert_called_once_with(self.site, self.candidate_fingerprint, renewal.VERIFY_SECONDS)
        self.assertEqual(self.restarts, [self.candidate_fingerprint])
        self.assertEqual(self.site.certificate.read_bytes(), self.candidate)
        self.assertEqual(self.site.key.read_bytes(), self.key_pem)
        self.assertEqual((staged / viewer.CERTIFICATE).read_bytes(), self.old)
        self.assertFalse(self.journal.exists())

    def test_failed_https_restores_old_leaf_and_restarts_again(self):
        verify = Mock(side_effect=lambda site, fingerprint, seconds: fingerprint == self.old_fingerprint)
        result = self.renew(verify)
        self.assertEqual(result, dict(state='rolled_back', fingerprint=self.old_fingerprint, https_verified=True,
                                      reason='viewer_renewal_https_unverified'))
        self.assertEqual(self.restarts, [self.candidate_fingerprint, self.old_fingerprint])
        self.assertEqual(self.site.certificate.read_bytes(), self.old)
        self.assertEqual(self.site.key.read_bytes(), self.key_pem)
        self.assertFalse(self.journal.exists())

    def test_unverified_restore_retains_journal_for_next_recovery(self):
        result = self.renew(Mock(return_value=False))
        self.assertFalse(result['https_verified'])
        self.assertTrue(self.journal.is_dir())
        self.assertEqual(self.site.certificate.read_bytes(), self.old)
        result = renewal.recover(self.site, restart=self.restart, verify=Mock(return_value=True))
        self.assertTrue(result['https_verified'])
        self.assertFalse(self.journal.exists())

    def test_identity_is_unchanged_when_vm_policy_is_not_public(self):
        self.client.request.side_effect = None
        self.client.request.return_value = {'deployment_id': GATEWAY_UID,
                                            'viewer_policy': {'state': 'available', 'mode': 'organization'}}
        with self.assertRaisesRegex(ValueError, 'viewer_renewal_policy_unavailable'):
            self.renew(Mock())
        self.assertEqual(self.client.request.call_count, 1)
        self.assertEqual(self.restarts, [])
        self.assertEqual(self.site.certificate.read_bytes(), self.old)

    def test_legacy_custom_trust_or_unselected_pair_stays_unmanaged(self):
        self.assertEqual(renewal.configuration(self.site.directory, self.env), self.site)
        external = dict(self.env, MODULINKR_VIEWER_TRUST_CERT='/trusted/private/root.pem')
        legacy = dict(self.env, MODULINKR_WEB_CERT=str(self.path / 'legacy.pem'))
        self.assertIsNone(renewal.configuration(self.site.directory, external))
        self.assertIsNone(renewal.configuration(self.site.directory, legacy))
        (self.site.certificate.parent / 'mode').write_text('local')
        self.assertIsNone(renewal.configuration(self.site.directory, self.env))

    def test_inventory_requires_enabled_timer_and_uses_lifetime_schedule(self):
        link = self.path / 'enabled.timer'
        target = self.path / 'installed.timer'
        with patch.object(renewal, 'TIMER_LINK', link), patch.dict('os.environ', self.env):
            self.assertFalse(renewal.automatic_renewal_available(self.site.directory))
            target.touch()
            link.symlink_to(target)
            self.assertTrue(renewal.automatic_renewal_available(self.site.directory))
        self.assertEqual(renewal.renewal_at(0, 90 * renewal.DAY), 60 * renewal.DAY)
        self.assertEqual(renewal.renewal_at(0, 6 * renewal.DAY), 4 * renewal.DAY)

    def test_container_reports_automatic_renewal_with_live_server_and_public_certificate(self):
        with patch.dict('os.environ', {**self.env, 'MODULINKR_SETUP_PLATFORM': 'container'}), \
                patch.object(renewal, 'TIMER_LINK', self.path / 'absent.timer'), \
                patch.object(renewal, '_reload_port', None):
            self.assertFalse(renewal.automatic_renewal_available(self.site.directory))
            renewal.enable_live_reload(self.site.port)
            self.assertTrue(renewal.automatic_renewal_available(self.site.directory))
            self.origin_file.unlink()
            self.assertFalse(renewal.automatic_renewal_available(self.site.directory))

    def test_setup_verifies_the_live_certificate_and_issuer_before_keeping_connections(self):
        authority = viewer._pem(self.issuer)
        (self.site.certificate.parent / viewer.ISSUER_ROOT).write_bytes(authority)
        with patch.dict('os.environ', self.env), patch.object(viewer, 'DIRECTORY', self.site.directory), \
                patch.object(renewal, '_reload_port', None), patch.object(renewal, 'verify_https') as verify:
            self.assertFalse(renewal.setup_certificate_active())
            verify.assert_not_called()
            renewal.enable_live_reload(self.site.port)
            verify.return_value = True
            self.assertTrue(renewal.setup_certificate_active())
            verify.assert_called_once_with(self.site, self.old_fingerprint, seconds=5, trust=authority)
            verify.return_value = False
            self.assertFalse(renewal.setup_certificate_active())
            self.origin_file.unlink()
            self.assertFalse(renewal.setup_certificate_active())

    def test_https_probe_verifies_real_peer_and_fetches_login_at_original_origin(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.site.certificate, self.site.key)
        visited = []
        context.set_servername_callback(lambda connection, host, selected: visited.append(host))
        client, server = socket.socketpair()
        client.settimeout(3)
        server.settimeout(3)

        def serve_login():
            with server, context.wrap_socket(server, server_side=True) as tls:
                request = tls.recv(8192)
                tls.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 0\r\n\r\n')
                return request

        with client, ThreadPoolExecutor(max_workers=1) as executor:
            request = executor.submit(serve_login)
            with patch.object(renewal.socket, 'create_connection', return_value=client) as connect:
                self.assertTrue(renewal._probe(self.site, self.old_fingerprint))
                connect.assert_called_once_with(('127.0.0.1', self.site.port), timeout=3)
            self.assertTrue(request.result().startswith(f'GET /login HTTP/1.1\r\nHost: {HOST}\r\n'.encode()))
        self.assertEqual(visited, [HOST])


if __name__ == '__main__':
    unittest.main()
