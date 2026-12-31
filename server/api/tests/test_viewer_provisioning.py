"""Comprueba la instalación aislada del perfil emisor del visor."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api import viewer_provisioning


class ViewerProvisioningTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state, self.public = root / 'step', root / 'public'
        (self.state / 'config').mkdir(parents=True)
        self.public.mkdir()
        (self.state / 'initialized.json').write_text('{}')
        self.configuration = self.state / 'config/ca.json'
        self.configuration.write_text(json.dumps({
            'address': '127.0.0.1:9000',
            'authority': {'claims': {'defaultTLSCertDuration': '8760h'},
                          'provisioners': [{'name': 'modulinkr', 'type': 'JWK', 'options': {'x509': {}}}]},
        }))
        self.args = dict(api_uid=os.geteuid(), api_gid=os.getegid())
        self.password = self.public / 'viewer-provisioner-password'

    def fake_step(self, command, **options):
        self.assertTrue(options['capture_output'])
        self.assertIn('--password-file', command)
        config = Path(command[command.index('--ca-config') + 1])
        state = json.loads(config.read_text())
        state['authority']['provisioners'].append({
            'type': 'JWK', 'name': 'viewer_https', 'key': {'kty': 'EC'}, 'encryptedKey': 'fixture'
        })
        config.write_text(json.dumps(state))
        return subprocess.CompletedProcess(command, 0)

    def test_keeps_client_profile_and_does_not_rotate_viewer_credentials_on_retry(self):
        old = json.loads(self.configuration.read_text())
        with patch.object(viewer_provisioning.subprocess, 'run', side_effect=self.fake_step) as run:
            self.assertTrue(viewer_provisioning.configure(self.state, self.public, **self.args))
            credential = self.password.read_bytes()
            self.assertFalse(viewer_provisioning.configure(self.state, self.public, **self.args))
            self.assertEqual(run.call_count, 1)
        config = json.loads(self.configuration.read_text())
        self.assertEqual(config['authority']['claims'], old['authority']['claims'])
        entries = config['authority']['provisioners']
        self.assertEqual(entries[0], old['authority']['provisioners'][0])
        self.assertEqual(entries[1]['claims']['defaultTLSCertDuration'], '8760h')
        self.assertIn('"serverAuth"', (self.state / 'config/viewer.tpl').read_text())
        self.assertEqual(credential, self.password.read_bytes())
        self.assertEqual(self.password.stat().st_mode & 0o777, 0o600)

    def test_only_the_known_original_template_is_updated_without_rotating_the_provisioner(self):
        template = self.state / 'config/viewer.tpl'
        with patch.object(viewer_provisioning.subprocess, 'run', side_effect=self.fake_step) as run:
            viewer_provisioning.configure(self.state, self.public, **self.args)
            before = self.configuration.read_bytes(), self.password.read_bytes()
            template.write_text(viewer_provisioning._ORIGINAL_TEMPLATE)
            self.assertTrue(viewer_provisioning.configure(self.state, self.public, **self.args))
            self.assertEqual(template.read_text(), viewer_provisioning.TEMPLATE)
            self.assertFalse(viewer_provisioning.configure(self.state, self.public, **self.args))
            template.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'viewer_provisioner_existing_invalid'):
                viewer_provisioning.configure(self.state, self.public, **self.args)
            self.assertEqual(template.read_text(), '{}')
            self.assertEqual((self.configuration.read_bytes(), self.password.read_bytes()), before)
            self.assertEqual(run.call_count, 1)

    def test_failure_during_creation_keeps_current_authority_and_no_extra_files(self):
        original = self.configuration.read_bytes()
        with patch.object(viewer_provisioning.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaisesRegex(ValueError, 'viewer_provisioner_creation_failed'):
                viewer_provisioning.configure(self.state, self.public, **self.args)
        self.assertEqual(self.configuration.read_bytes(), original)
        self.assertFalse(self.password.exists())
        self.assertFalse((self.state / 'config/viewer.tpl').exists())

    def test_recovers_own_preparation_after_interrupted_publication(self):
        self.password.write_bytes(b'k' * 48)
        self.password.chmod(0o600)
        (self.state / 'config/viewer.tpl').write_text(viewer_provisioning.TEMPLATE)
        with patch.object(viewer_provisioning.subprocess, 'run', side_effect=self.fake_step):
            self.assertTrue(viewer_provisioning.configure(self.state, self.public, **self.args))
        self.assertEqual(self.password.read_bytes(), b'k' * 48)
