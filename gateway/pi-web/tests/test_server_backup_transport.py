import base64
from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import server_backup_transport as transport
from setup_state import SetupError


class EquipmentRegistryTransportTest(unittest.TestCase):
    scope = {'mode': 'compose', 'snapshot_id': 'a' * 64, 'deployment_id': '0123456789ab', 'operation_id': 'b' * 32}
    checkpoint = b'{"fixture":true}'

    def setUp(self):
        self.run = Mock()
        self.remote = Mock()
        self.remote.connect.side_effect = lambda: nullcontext(self.run)
        self.challenge = {**self.scope, 'challenge': 'c' * 64, 'expires_at': 1850000000}
        self.receipt = {**self.scope, 'epoch': 'd' * 32, 'generation': 2, 'expires_at': 1850000000,
                        'checkpoint_sha256': sha256(self.checkpoint).hexdigest(), 'registry_state': 'verified'}
        self.proof = {key: base64.b64encode(value).decode('ascii') for key, value in {
            'checkpoint': self.checkpoint, 'attestation': b'fixture', 'signature': bytes(64),
        }.items()}

    def cli_fixture(self, root, process):
        storage = root / 'var' / 'transport'
        storage.parent.mkdir(mode=0o700)
        cli = root / 'opt' / 'modulinkr' / 'server-backup' / 'backup_restore.py'
        cli.parent.mkdir(mode=0o755, parents=True)
        cli.touch(mode=0o644)
        lstat, fstat = Path.lstat, os.fstat

        def root_info(info):
            fields = list(info)
            fields[4] = 0
            return os.stat_result(fields)

        def root_lstat(path):
            self.assertIn(root, path.parents)
            return root_info(lstat(path))

        def run(action, program, *, timeout):
            self.assertEqual(action, 'run')
            source = program.decode().replace('/var/lib/modulinkr-backup/transport', str(storage)).replace(
                '/opt/modulinkr/server-backup/backup_restore.py', str(cli))
            stdout = io.StringIO()
            namespace = {}
            mask = os.umask(0o077)
            try:
                with patch.object(Path, 'lstat', root_lstat), patch.object(os, 'fstat', lambda fd: root_info(fstat(fd))), \
                        patch.object(subprocess, 'run', process), redirect_stdout(stdout):
                    exec(compile(source, '<ssh equipment registry fixture>', 'exec'), namespace)
            finally:
                if 'transfer_lock' in namespace:
                    namespace['transfer_lock'].close()
                os.umask(mask)
            return stdout.getvalue().encode()

        self.run.side_effect = run
        return storage, cli

    def test_scoped_ssh_runs_the_cli_with_proof_only_in_stdin(self):
        with TemporaryDirectory() as temporary:
            process = Mock(side_effect=[subprocess.CompletedProcess([], 0, json.dumps(result).encode(), b'')
                                        for result in (self.challenge, self.receipt)])
            storage, cli = self.cli_fixture(Path(temporary), process)
            self.assertEqual(transport.request_equipment_registry_challenge(self.remote, **self.scope), self.challenge)
            self.assertEqual(transport.verify_equipment_registry(self.remote, **self.scope, proof=self.proof), self.receipt)
            self.assertEqual(list(storage.iterdir()), [])
            self.assertEqual(process.call_count, 2)
            flags = ['--deployment-id', self.scope['deployment_id'], '--operation-id', self.scope['operation_id'],
                     '--snapshot-id', self.scope['snapshot_id'], '--mode', self.scope['mode']]
            challenge, verified = process.call_args_list
            self.assertEqual(challenge.args[0], [sys.executable, '-I', str(cli), 'equipment-registry-challenge', *flags])
            self.assertIsNone(challenge.kwargs['input'])
            self.assertEqual(verified.args[0], [sys.executable, '-I', str(cli), 'verify-equipment-registry', *flags])
            self.assertEqual(verified.kwargs['pass_fds'], ())
            self.assertEqual(verified.kwargs['input'], json.dumps(self.proof, sort_keys=True, separators=(',', ':')).encode())

    def test_capture_cli_keeps_recovery_authority_out_of_a_plain_snapshot(self):
        for include_authority, outdated_source in ((False, False), (True, False), (False, True)):
            with self.subTest(encrypted=include_authority, outdated_source=outdated_source), TemporaryDirectory() as temporary:
                root = Path(temporary)

                def process(argv, **_kwargs):
                    self.assertEqual(argv[5:], ['--mode', 'native'] +
                                     (['--include-recovery-authority'] if include_authority else []))
                    stage = Path(argv[4])
                    (stage / 'manifest.json').write_bytes(b'fixture manifest')
                    if include_authority or outdated_source:
                        (stage / 'node-replacement.key').write_bytes(b'synthetic signing authority')
                    return subprocess.CompletedProcess(argv, 0, b'{}', b'')

                storage, _ = self.cli_fixture(root, process)
                transfer = 'd' * 32
                if outdated_source:
                    with self.assertRaisesRegex(SystemExit, '^backup_server_failed$'):
                        transport._request(self.run, 'capture', transfer, mode='native', include_recovery_authority=False)
                    self.assertFalse((storage / transfer / 'snapshot.tar.gz').exists())
                else:
                    transport._request(self.run, 'capture', transfer, mode='native',
                                       include_recovery_authority=include_authority)
                    with tarfile.open(storage / transfer / 'snapshot.tar.gz') as archive:
                        self.assertEqual('node-replacement.key' in archive.getnames(), include_authority)

    def test_activation_requests_the_proof_only_after_inspecting_the_exact_archive_and_cleans_the_stage(self):
        scope = self.scope
        summary = {**scope, 'host': 'server.test', 'source_fingerprint': 'e' * 64}
        receipt = {field: scope[field] for field in ('operation_id', 'snapshot_id', 'deployment_id')}
        receipt.update(state='activated', gateway_uid='121314151617', anchor_operation='f' * 32,
                       epoch='d' * 32, generation=2, checkpoint_sha256=sha256(self.checkpoint).hexdigest(), node_count=1,
                       previous_gateway_uid='121314151618', radio_generation=1, radio_profile_sha256='e' * 64,
                       gateway_uid_is_new=True)
        for scenario in ('activated', 'different snapshot', 'different operation', 'different checkpoint', 'proof failed'):
            with self.subTest(scenario=scenario), TemporaryDirectory() as temporary:
                root = Path(temporary)
                archive = root / 'snapshot.tar.gz'
                record = tarfile.TarInfo('manifest.json')
                record.size = len(self.checkpoint)
                with tarfile.open(archive, 'w:gz') as package:
                    package.addfile(record, io.BytesIO(self.checkpoint))
                archive.chmod(0o600)
                events = []

                def process(argv, **kwargs):
                    action = argv[3]
                    events.append(action)
                    stage = Path(argv[4])
                    self.assertEqual(stage.name, 'snapshot')
                    self.assertEqual(stage.parent.parent, storage)
                    self.assertEqual((stage / 'manifest.json').read_bytes(), self.checkpoint)
                    self.assertIsInstance(kwargs['pass_fds'][0], int)
                    if action == 'inspect':
                        result = ({**summary, 'snapshot_id': 'f' * 64} if scenario == 'different snapshot' else summary)
                    else:
                        self.assertEqual(action, 'activate-equipment-registry')
                        self.assertEqual(argv[5:], ['--fingerprint', summary['source_fingerprint'], '--host', summary['host'],
                            '--deployment-id', scope['deployment_id'], '--operation-id', scope['operation_id'],
                            '--snapshot-id', scope['snapshot_id'], '--mode', scope['mode']])
                        self.assertEqual(json.loads(kwargs['input']), self.proof)
                        result = dict(receipt)
                        if scenario == 'different operation':
                            result['operation_id'] = 'f' * 32
                        if scenario == 'different checkpoint':
                            result['checkpoint_sha256'] = 'f' * 64
                    return subprocess.CompletedProcess(argv, 0, json.dumps(result).encode(), b'')

                storage, _ = self.cli_fixture(root, process)

                def proof():
                    self.assertEqual(events, ['inspect'])
                    events.append('proof')
                    if scenario == 'proof failed':
                        raise SetupError('server_backup_trust_recovery_required')
                    return self.proof

                def activate():
                    return transport.activate_equipment_registry(self.remote, path=archive,
                        fingerprint=summary['source_fingerprint'], host=summary['host'], proof=proof, **scope)

                if scenario == 'activated':
                    self.assertEqual(activate(), receipt)
                else:
                    code = ('backup_server_destination_mismatch' if scenario == 'different snapshot'
                            else 'server_backup_trust_recovery_required')
                    with self.assertRaisesRegex(SetupError, f'^{code}$'):
                        activate()
                expected = ['inspect']
                if scenario != 'different snapshot':
                    expected.append('proof')
                    if scenario != 'proof failed':
                        expected.append('activate-equipment-registry')
                self.assertEqual(events, expected)
                self.assertEqual(list(storage.iterdir()), [])

    def test_refuses_challenge_for_a_different_restore(self):
        for field, value in {'mode': 'native', 'snapshot_id': 'c' * 64, 'deployment_id': '1123456789ab',
                             'operation_id': 'c' * 32, 'challenge': '0' * 64, 'expires_at': True}.items():
            with self.subTest(field=field):
                self.run.return_value = json.dumps({**self.challenge, field: value}).encode()
                with self.assertRaisesRegex(SetupError, '^server_backup_trust_recovery_required$'):
                    transport.request_equipment_registry_challenge(self.remote, **self.scope)

    def test_refuses_receipt_for_a_different_restore_or_checkpoint(self):
        for field, value in {'mode': 'native', 'snapshot_id': 'c' * 64, 'deployment_id': '1123456789ab',
                             'operation_id': 'c' * 32, 'registry_state': 'suspended', 'epoch': '0' * 32,
                             'checkpoint_sha256': 'c' * 64, 'generation': True, 'expires_at': -1}.items():
            with self.subTest(field=field):
                self.run.return_value = json.dumps({**self.receipt, field: value}).encode()
                with self.assertRaisesRegex(SetupError, '^server_backup_trust_recovery_required$'):
                    transport.verify_equipment_registry(self.remote, **self.scope, proof=self.proof)

    def test_refuses_ambiguous_remote_reply_and_noncanonical_or_oversized_proof(self):
        good = json.dumps(self.receipt).encode()
        for reply in (good[:-1] + b', "generation": 2}', good + bytes(1024), b'[]'):
            self.run.return_value = reply
            with self.assertRaisesRegex(SetupError, '^backup_transfer_invalid$'):
                transport.verify_equipment_registry(self.remote, **self.scope, proof=self.proof)

        self.remote.reset_mock()
        for proof in ({**self.proof, 'extra': 'YQ=='}, {**self.proof, 'attestation': 'YR=='},
                      {**self.proof, 'signature': 'YQ=='}, {**self.proof, 'attestation': 'á'},
                      {**self.proof, 'checkpoint': 'A' * transport.REGISTRY_PROOF_LIMIT}):
            with self.assertRaisesRegex(SetupError, '^backup_request_invalid$'):
                transport.verify_equipment_registry(self.remote, **self.scope, proof=proof)
        self.remote.connect.assert_not_called()
