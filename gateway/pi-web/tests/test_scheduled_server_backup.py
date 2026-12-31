from ast import literal_eval
from base64 import b64decode, b64encode
from contextlib import contextmanager
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import scheduled_server_backup as server_backup
from setup_state import SetupError


class ScheduledServerBackupTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.host = 'server.test'
        host_key = Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.OpenSSH,
                                                                        serialization.PublicFormat.OpenSSH)
        encoded = host_key.split()[1]
        fingerprint = 'SHA256:' + b64encode(sha256(b64decode(encoded)).digest()).decode('ascii').rstrip('=')
        self.remote = SimpleNamespace(host=self.host, fingerprint=fingerprint)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}).start()
        patch.object(server_backup, 'scan_host', return_value=self.host + ' ' + host_key.decode('ascii')).start()

    def test_setup_creates_and_activates_a_distinct_key_only_after_probe(self):
        public, peer = server_backup.prepare(self.remote, self.host, 'native')
        self.assertTrue(public.startswith('ssh-ed25519 '))
        self.assertEqual(public, server_backup.prepare(self.remote, self.host, 'native')[0])
        self.assertFalse(server_backup.available(self.host))
        with self.assertRaisesRegex(SetupError, 'setup_backup_access_failed'):
            server_backup.verify_installation(peer, {'version': 1, 'username': 'root', 'mode': 'native'})

        @contextmanager
        def connect(_peer):
            yield lambda action: {'version': 1, 'mode': 'native'} if action == 'probe' else None

        with patch.object(server_backup, '_connect', connect):
            server_backup.verify_installation(peer, {'version': 1, 'username': 'modulinkr-backup', 'mode': 'native'})
            server_backup.activate(peer)
        self.assertTrue(server_backup.available(self.host))
        self.assertFalse(server_backup.available('other.test'))
        self.assertEqual((self.root / 'scheduled-server-backup/active.json').stat().st_mode & 0o777, 0o600)

    def test_gateway_replacement_rotates_the_active_key_and_reuses_its_candidate_on_retry(self):
        requests = []
        probed = []

        def reauthorize(action, program, timeout):
            self.assertEqual(action, 'run')
            self.assertEqual(timeout, 30)
            self.assertNotIn(b'PRIVATE KEY', program)
            compile(program, '<backup-key-replacement>', 'exec')
            request = json.loads(literal_eval(program.split(b'\n', 1)[0].decode().removeprefix('REQUEST = ')))
            requests.append(request)
            if len(requests) == 1:
                raise OSError('fixture: reply lost')
            return b'{"version":1,"username":"modulinkr-backup","mode":"compose"}'

        @contextmanager
        def administrative_access():
            yield reauthorize

        @contextmanager
        def capture_access(peer):
            key = server_backup._local_key(peer['private_key'])
            public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
            self.assertEqual(public.decode(), requests[-1]['public_key'])
            yield lambda action: probed.append(action) or {'version': 1, 'mode': 'compose'}

        self.remote.connect = administrative_access
        previous = {'deployment_id': 'aabbcc000001', 'device_uid': 'aabbcc000001', 'operation_id': '9' * 32}
        old_public, old_peer = server_backup.prepare(self.remote, self.host, 'compose', replacement=previous)

        @contextmanager
        def existing_access(_peer):
            yield lambda action: {'version': 1, 'mode': 'compose'}

        with patch.object(server_backup, '_connect', existing_access):
            server_backup.activate(old_peer)

        active = self.root / 'scheduled-server-backup/active.json'
        replacement = {**previous, 'device_uid': 'aabbcc000002', 'operation_id': 'a' * 32}
        with patch.object(server_backup, '_connect', capture_access):
            with self.assertRaisesRegex(SetupError, 'setup_backup_access_failed'):
                server_backup.replace_access(self.remote, self.host, 'compose', **replacement)
            self.assertNotEqual(requests[0]['public_key'], old_public)
            self.assertEqual(json.loads(active.read_text())['replacement'], previous)
            self.assertEqual(probed, [])
            server_backup.replace_access(self.remote, self.host, 'compose', **replacement)
            server_backup.replace_access(self.remote, self.host, 'compose', **replacement)
            later = {**replacement, 'device_uid': 'aabbcc000003', 'operation_id': 'b' * 32}
            server_backup.replace_access(self.remote, self.host, 'compose', **later)

        self.assertEqual(requests[:3], [requests[0]] * 3)
        self.assertNotEqual(requests[-1]['public_key'], requests[0]['public_key'])
        self.assertEqual({name: requests[-1][name] for name in later}, later)
        self.assertEqual(probed, ['probe'] * 3)
        self.assertEqual(json.loads(active.read_text())['replacement'], later)
        self.assertTrue(server_backup.available(self.host))

    def test_gateway_replacement_uses_only_the_verified_helper_for_first_installation(self):
        module = b'# Limited access fixture\n'
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode='w:gz') as package:
            for name, contents in (('deploy/server/server_backup_capture.py', module),
                                   ('deploy/server/bootstrap.py', b'# Other installation material\n')):
                member = tarfile.TarInfo(name)
                member.size = len(contents)
                package.addfile(member, io.BytesIO(contents))
        received = []

        def reauthorize(action, program, timeout):
            self.assertEqual(action, 'run')
            request = json.loads(literal_eval(program.split(b'\n', 1)[0].decode().removeprefix('REQUEST = ')))
            if request == {'action': 'inspect'}:
                return b'{"installation_required":true}'
            self.assertEqual(b64decode(request['helper']['content']), module)
            self.assertEqual(request['helper']['sha256'], sha256(module).hexdigest())
            self.assertNotIn(b'PRIVATE KEY', program)
            received.append(request)
            if request.get('action') == 'check_initial':
                self.assertEqual(timeout, 90)
                return b'{"installation_checked":true}'
            self.assertEqual(timeout, 180)
            if len(received) == 2:
                raise SetupError('setup_install_status_unknown')
            return b'{"version":1,"username":"modulinkr-backup","mode":"native"}'

        @contextmanager
        def administrative_access():
            yield reauthorize

        @contextmanager
        def capture_access(_peer):
            yield lambda action: {'version': 1, 'mode': 'native'} if action == 'probe' else None

        self.remote.connect = administrative_access
        scope = {'deployment_id': 'aabbcc000001', 'device_uid': 'aabbcc000002', 'operation_id': 'a' * 32}
        with patch.object(server_backup, 'bundle_material', return_value=archive.getvalue()), \
                patch.object(server_backup, '_connect', capture_access):
            material = server_backup.prepare_replacement_material(self.remote, self.host, 'native', **scope)
            with self.assertRaisesRegex(SetupError, 'setup_install_status_unknown'):
                server_backup.replace_access(self.remote, self.host, 'native', material=material, **scope)
            self.assertFalse(server_backup.available(self.host))
            server_backup.replace_access(self.remote, self.host, 'native', material=material, **scope)
        self.assertEqual(received[0], {'action': 'check_initial', **received[1]})
        self.assertEqual(received[1], received[2])
        self.assertTrue(server_backup.available(self.host))

    def test_gateway_replacement_preflight_only_loads_material_when_the_server_needs_it(self):
        scope = {'deployment_id': 'aabbcc000001', 'device_uid': 'aabbcc000002', 'operation_id': 'a' * 32}
        with patch.object(server_backup, '_replacement_request', return_value={'installation_required': False}) as request, \
                patch.object(server_backup, 'bundle_material', side_effect=SetupError('setup_artifact_unavailable')) as bundle:
            self.assertIsNone(server_backup.prepare_replacement_material(self.remote, self.host, 'native', **scope))
            bundle.assert_not_called()
            for result in ({'installation_required': True}, {'installation_required': False, 'upgrade_required': True}):
                with self.subTest(result=result):
                    request.return_value = result
                    with self.assertRaisesRegex(SetupError, 'setup_artifact_unavailable'):
                        server_backup.prepare_replacement_material(self.remote, self.host, 'native', **scope)

    def test_capture_checks_hash_and_acknowledges_only_on_request(self):
        _, peer = server_backup.prepare(self.remote, self.host, 'container')
        blob = b'backup fixture'
        digest = sha256(blob).hexdigest()
        operation = 'a' * 32
        calls = []

        def request(action, **fields):
            calls.append((action, fields))
            if action == 'probe':
                return {'version': 1, 'mode': 'compose'}
            if action in ('start', 'status'):
                return dict(state='ready', host=self.host, size=len(blob), sha256=digest, server_version='1.0.0',
                            source_fingerprint='b' * 64, include_recovery_authority=False)
            if action == 'read':
                return {'block': b64encode(blob).decode('ascii')}
            return {'state': 'complete'}

        @contextmanager
        def connect(_peer):
            yield request

        with patch.object(server_backup, '_connect', connect):
            server_backup.activate_replacement(self.remote, self.host)
            stage = self.root / 'stage'
            stage.mkdir()
            files, summary = server_backup.capture(stage, operation, self.host)
            self.assertEqual(files[server_backup.SERVER_MEMBER].read_bytes(), blob)
            self.assertEqual(summary['sha256'], digest)
            self.assertEqual(summary['ssh_fingerprint'], self.remote.fingerprint)
            self.assertEqual([action for action, _ in calls], ['probe', 'start', 'read'])
            self.assertEqual(calls[1], ('start', {'operation_id': operation, 'include_recovery_authority': False}))

            stage = self.root / 'recovered'
            stage.mkdir()
            files, summary = server_backup.capture(stage, operation, self.host,
                                                   original=(self.remote.fingerprint, digest))
            self.assertEqual(files[server_backup.SERVER_MEMBER].read_bytes(), blob)
            self.assertEqual([action for action, _ in calls][-2:], ['status', 'read'])
            server_backup.acknowledge(operation, digest, self.host, ssh_fingerprint=self.remote.fingerprint)
            self.assertEqual(calls[-1], ('ack', {'operation_id': operation, 'sha256': digest}))

    def test_capture_checks_protected_mode_before_reading_and_repair_never_starts(self):
        blob = b'backup fixture'
        digest = sha256(blob).hexdigest()
        operation = 'a' * 32
        origin = (self.remote.fingerprint, digest)
        result = dict(state='ready', host=self.host, size=len(blob), sha256=digest, server_version='1.0.0',
                      source_fingerprint='b' * 64, include_recovery_authority=True)
        calls = []

        @contextmanager
        def connect(_peer):
            def request(action, **fields):
                calls.append((action, fields))
                if action == 'read':
                    return {'block': b64encode(blob).decode('ascii')}
                return result

            yield request

        with patch.object(server_backup, '_active_peer', return_value={'public_host': self.host,
                                                                        'fingerprint': self.remote.fingerprint}), \
                patch.object(server_backup, '_connect', connect):
            for attempt, (policy, options, allowed, actions) in enumerate((
                (True, {}, False, ['start']),
                (True, {'original': origin}, False, ['status']),
                (True, {'include_recovery_authority': True}, True, ['start', 'read']),
                (True, {'original': (origin[0], 'b' * 64), 'include_recovery_authority': True}, False, ['status']),
                (None, {}, False, ['start']),
                (None, {'original': origin, 'include_recovery_authority': True}, True, ['status', 'read']),
            )):
                with self.subTest(attempt=attempt):
                    calls.clear()
                    if policy is None:
                        result.pop('include_recovery_authority', None)
                    else:
                        result['include_recovery_authority'] = policy
                    stage = self.root / str(attempt)
                    stage.mkdir()
                    if allowed:
                        files, _ = server_backup.capture(stage, operation, self.host, **options)
                        self.assertEqual(files[server_backup.SERVER_MEMBER].read_bytes(), blob)
                    else:
                        with self.assertRaisesRegex(SetupError, 'backup_transfer_invalid'):
                            server_backup.capture(stage, operation, self.host, **options)
                    self.assertEqual([action for action, _ in calls], actions)
                    if actions[0] == 'start':
                        self.assertEqual(calls[0][1]['include_recovery_authority'],
                                         options.get('include_recovery_authority', False))

    def test_completed_restore_can_retry_activation_after_a_connection_error(self):
        server_backup.prepare(self.remote, self.host, 'native')
        with patch.object(server_backup, '_connect', side_effect=SetupError('backup_schedule_source_unavailable')):
            with self.assertRaisesRegex(SetupError, 'setup_backup_access_failed'):
                server_backup.activate_replacement(self.remote, self.host)
        self.assertFalse(server_backup.available(self.host))

        @contextmanager
        def connect(_peer):
            yield lambda action: {'version': 1, 'mode': 'native'} if action == 'probe' else None

        with patch.object(server_backup, '_connect', connect):
            server_backup.resume_replacement('another.test')
            self.assertFalse(server_backup.available(self.host))
            server_backup.resume_replacement(self.host)
        self.assertTrue(server_backup.available(self.host))
        self.assertFalse((self.root / 'scheduled-server-backup/restored-server.json').exists())

    def test_acknowledgement_retires_receipt_only_if_snapshot_is_gone_or_confirmed(self):
        _, peer = server_backup.prepare(self.remote, self.host, 'native')
        operation = 'a' * 32
        digest = 'b' * 64

        def result(state, failure):
            def request(action, **fields):
                if action == 'probe':
                    return {'version': 1, 'mode': 'native'}
                self.assertEqual(fields['operation_id'], operation)
                if action == 'ack':
                    self.assertEqual(fields['sha256'], digest)
                    if failure:
                        raise SetupError(failure)
                    return {'state': state}
                self.assertEqual(action, 'status')
                return {'state': state}

            @contextmanager
            def connect(_peer):
                yield request

            return connect

        with patch.object(server_backup, '_connect', result('complete', None)):
            server_backup.activate(peer)
            self.assertTrue(server_backup.acknowledge(operation, digest, self.host, ssh_fingerprint=self.remote.fingerprint))
        for state, error, expected in (
            ('missing', 'backup_server_failed', True),
            ('ready', 'backup_server_failed', False),
            ('missing', 'backup_server_unreachable', False),
        ):
            with self.subTest(state=state, error=error), patch.object(server_backup, '_connect', result(state, error)):
                self.assertEqual(server_backup.acknowledge(operation, digest, self.host,
                                                            ssh_fingerprint=self.remote.fingerprint), expected)

        different_host_key = 'SHA256:' + 'A' * 43
        with patch.object(server_backup, '_connect') as connect:
            self.assertFalse(server_backup.acknowledge(operation, digest, self.host, ssh_fingerprint=different_host_key))
            with self.assertRaisesRegex(SetupError, 'backup_schedule_source_unavailable'):
                server_backup.capture(self.root, operation, self.host, original=(different_host_key, digest))
        connect.assert_not_called()
