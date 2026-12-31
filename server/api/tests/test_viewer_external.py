"""Prueba la separación de organización y ACME con el proveedor controlado."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.viewer_external import ExternalViewerIssuer
from api.errors import ApiError


class ViewerExternalTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = SimpleNamespace(registry_path=str(root / 'identity.sqlite'))
        self.directory = root / 'configuration'
        self.uid = '0123456789ab'
        self.config = self.directory / self.uid
        self.config.mkdir(parents=True)
        self.mode = SimpleNamespace(mode='public_acme', deployment_id=self.uid,
                                    dns_names=('gateway.example.com',), ip_addresses=())

    def test_acme_passes_only_csr_and_looks_up_provider_configuration(self):
        (self.config / 'certbot.ini').write_text('authenticator = dns-provider\n')

        def cli(command, **options):
            self.assertEqual(command[:3], ['/usr/bin/certbot', 'certonly', '--non-interactive'])
            self.assertEqual(command[command.index('--preferred-challenges') + 1], 'dns')
            self.assertNotIn('--key-path', command)
            self.assertEqual(Path(command[command.index('--csr') + 1]).read_text(), 'fixture CSR')
            Path(command[command.index('--fullchain-path') + 1]).write_text('fixture public chain')
            self.assertTrue(options['capture_output'])
            return subprocess.CompletedProcess(command, 0)

        issuer = ExternalViewerIssuer(self.settings, directory=self.directory, owner=os.geteuid(), run=cli)
        result = issuer.issue('a' * 32, 'fixture CSR', self.mode)
        self.assertEqual(result.certificate, 'fixture public chain')
        self.assertIsNone(result.issuer_root)

    def test_acme_rejects_local_names_before_invoking_provider(self):
        self.mode.dns_names = ('gateway.local',)
        issuer = ExternalViewerIssuer(self.settings, directory=self.directory, owner=os.geteuid(),
                                      run=lambda *args, **kwargs: self.fail('ACME se invocó para un nombre local'))
        with self.assertRaisesRegex(ApiError, 'viewer_acme_public_dns_required'):
            issuer.issue('a' * 32, 'fixture CSR', self.mode)

    def test_organization_separates_pending_material_from_untrusted_reference(self):
        self.mode.mode = 'organization'
        issuer = ExternalViewerIssuer(self.settings, directory=self.directory, owner=os.geteuid())
        with self.assertRaisesRegex(ApiError, 'viewer_organization_certificate_pending'):
            issuer.issue('b' * 32, 'fixture CSR', self.mode)
        certificate = self.config / 'organization-chain.pem'
        certificate.write_text('fixture leaf')
        root = self.config / 'organization-root.pem'
        root.write_text('fixture public root')
        self.assertEqual(issuer.issue('b' * 32, 'fixture CSR', self.mode).issuer_root, 'fixture public root')
        certificate.unlink()
        certificate.symlink_to(root)
        with self.assertRaisesRegex(ApiError, 'viewer_organization_material_unavailable'):
            issuer.issue('b' * 32, 'fixture CSR', self.mode)
