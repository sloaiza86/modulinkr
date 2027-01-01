import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.x509.oid import NameOID

import backup_server_installation as baseline
from setup_state import SetupError


DEPLOYMENT = '010203040506'
OTHER_DEPLOYMENT = 'aabbccddeeff'
HOST = 'server.test'
ORIGIN = 'https://gateway.test'
SOURCE = {'server_version': '0.50.0', 'mode': 'compose', 'host': HOST,
          'snapshot_id': 'a' * 64, 'target_fingerprint': 'SHA256:' + 'b' * 43}


class RecoveryServerInstallationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}))
        bundle = io.BytesIO()
        with tarfile.open(fileobj=bundle, mode='w:gz') as package:
            content = b'{"version":"0.50.0"}'
            member = tarfile.TarInfo('modulinkr-installation.json')
            member.size = len(content)
            package.addfile(member, io.BytesIO(content))
        self.package = bundle.getvalue()
        self.program = self.enterContext(patch.object(baseline, 'remote_program', return_value=b'program'))
        self.run = Mock(return_value=b'{"api":"https://server.test:8444/api/v1"}')

    def installer(self, deployment=DEPLOYMENT, *, source=SOURCE):
        return baseline.temporary_server_installer(self.package, 'compose', HOST, ORIGIN, source=source,
                                                   recovery_deployment=deployment)

    def test_recovery_reuses_only_public_request_after_interrupted_installation(self):
        install = self.installer()
        interrupted = SetupError('setup_server_unreachable')
        self.run.side_effect = [interrupted, self.run.return_value]
        with self.assertRaisesRegex(SetupError, 'setup_server_unreachable'):
            install(self.run)
        first = self.program.call_args.args[1]
        discard = install(self.run)
        second = self.program.call_args.args[1]
        self.assertEqual(second['uid'], DEPLOYMENT)
        self.assertEqual(first, second)
        csr = x509.load_pem_x509_csr(second['csr'].encode('ascii'))
        self.assertTrue(csr.is_signature_valid)
        self.assertEqual(csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
                         'gateway-api-' + DEPLOYMENT)
        directory, = (self.root / 'server-backup-baselines').iterdir()
        self.assertEqual({name.name for name in directory.iterdir()}, {'request.csr', 'seed'})
        self.assertEqual((directory / 'request.csr').read_text(), second['csr'])
        discard()
        self.assertFalse(directory.exists())

    def test_workspace_is_bound_to_deployment_and_rejects_mismatched_csr(self):
        self.installer()(self.run)
        material = self.root / 'server-backup-baselines'
        first, = material.iterdir()
        self.installer(OTHER_DEPLOYMENT)(self.run)
        other, = set(material.iterdir()) - {first}
        changed = (other / 'request.csr').read_bytes()
        (first / 'request.csr').write_bytes(changed)
        with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
            self.installer()(self.run)
        self.assertEqual(self.run.call_count, 2)

    def test_recovery_requires_valid_deployment_and_verified_destination(self):
        for value in ('000000000000', 'AABBCCDDEEFF', 'short', 42):
            with self.subTest(value=value), self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
                self.installer(value)
        for field in ('snapshot_id', 'target_fingerprint'):
            with self.subTest(field=field), self.assertRaisesRegex(SetupError, 'backup_server_destination_mismatch'):
                self.installer(source={key: value for key, value in SOURCE.items() if key != field})(self.run)
        self.run.assert_not_called()
