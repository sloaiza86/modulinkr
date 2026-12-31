"""Validación del alta automática y del alcance de la credencial de copias."""

import base64
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_restore as backup
import bootstrap
import server_backup_capture as access


KEY = 'ssh-ed25519 ' + base64.b64encode(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + bytes(32)).decode()
OPERATION = '1' * 32


class EnrollmentTests(unittest.TestCase):
    def test_bootstrap_accepts_only_an_ed25519_public_key_for_each_installation_mode(self):
        fields = dict(host='server.example', gateway_origin='https://gateway.example', uid='010203040506',
                      csr='-----BEGIN CERTIFICATE REQUEST-----', admin='admin', password='synthetic-example')
        for mode in ('native', 'container', 'cohosted'):
            with self.subTest(mode=mode):
                result = bootstrap.safe_installation(dict(fields, mode=mode, backup_public_key=KEY + ' generated'))
                self.assertEqual(result['backup_public_key'], KEY)
        for malformed in (KEY + '\n' + KEY, 'command="shell" ' + KEY, KEY.replace('ssh-ed25519', 'ssh-rsa'),
                          'ssh-ed25519 ' + 'c' * 68):
            with self.subTest(malformed=malformed), self.assertRaisesRegex(ValueError, 'backup_access_public_key_invalid'):
                bootstrap.safe_installation(dict(fields, mode='native', backup_public_key=malformed))

    def test_install_authorizes_only_the_restricted_helper_and_checks_system_configuration(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name) / 'backup-home'
        account = SimpleNamespace(pw_uid=999, pw_gid=999, pw_dir=str(home), pw_shell='/bin/sh')
        self.addCleanup(os.umask, os.umask(0o077))
        keys = [f'authorizedkeysfile {access.AUTHORIZED_KEYS}', f'forcecommand {access.TOOL}', 'disableforwarding yes',
                'permittty no', 'authenticationmethods publickey', 'passwordauthentication no',
                'kbdinteractiveauthentication no', 'authorizedkeyscommand none', 'trustedusercakeys none',
                'permituserrc no', 'permittunnel no', 'exposeauthinfo yes', 'permituserenvironment no']

        def commands(*argv):
            if argv[0] == '/usr/bin/passwd':
                return access.USERNAME + ' L'
            if '-T' in argv:
                return '\n'.join(keys)
            return ''

        with patch.object(access, 'getpwnam', return_value=account), patch.object(access.os, 'getgrouplist', return_value=[999]), \
                patch.object(access, 'LOGIN_HOME', home), patch.object(access, 'check_directory'), \
                patch.object(access, 'install_file') as install, patch.object(access, 'run', side_effect=commands) as run:
            for mode in ('native', 'compose'):
                with self.subTest(mode=mode):
                    result = access.install(KEY, mode)
                    self.assertEqual(result, {'version': 1, 'username': access.USERNAME, 'mode': mode})
                    self.assertEqual(home.stat().st_mode & 0o777, 0o755)
            files = {call.args[0]: (call.args[1], call.args[2]) for call in install.call_args_list}
            self.assertEqual(files[access.SUDO_RULE],
                             (f'{access.USERNAME} ALL=(root) NOPASSWD:NOSETENV: {access.TOOL} ""\n'.encode(), 0o440))
            self.assertEqual(files[access.AUTHORIZED_KEYS][0], f'restrict,command="{access.TOOL}" {KEY}\n'.encode())
            self.assertIn(b'    AuthenticationMethods publickey', files[access.SSH_CONFIG][0])
            self.assertIn(b'    ExposeAuthInfo yes', files[access.SSH_CONFIG][0])
            self.assertIn(b'Restart=on-failure\nRestartSec=30s\n', files[access.SYSTEMD / access.RECOVERY_UNIT][0])
            run.assert_any_call('/usr/sbin/visudo', '-c', '-q')
            run.assert_any_call('/usr/sbin/sshd', '-t')
            run.assert_any_call('/usr/bin/systemctl', 'reload', 'ssh.service')

    def test_ssh_forced_command_only_accepts_the_exact_capture_entrypoint(self):
        raw = b'{"action":"probe"}\n'
        auth_path = '/tmp/sshauth.Authorized'
        with patch.object(access.os, 'geteuid', return_value=999), \
                patch.object(access.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as execute, \
                patch.object(access, 'require_current_credential', return_value=access.credential_id(KEY)) as require, \
                patch.object(sys, 'stdin', SimpleNamespace(buffer=BytesIO(raw))), \
                patch.object(sys, 'argv', [str(access.TOOL)]):
            for command in ('', 'internal-sftp', 'sh', access.SSH_COMMAND + ' root'):
                with patch.dict(os.environ, {'SSH_ORIGINAL_COMMAND': command}), \
                        self.assertRaisesRegex(SystemExit, 'backup_access_command_invalid'):
                    access.main()
            execute.assert_not_called()
            with patch.dict(os.environ, {'SSH_ORIGINAL_COMMAND': access.SSH_COMMAND, 'SSH_USER_AUTH': auth_path}), \
                    self.assertRaisesRegex(SystemExit, '^0$'):
                access.main()
            require.assert_called_once_with(auth_path, 999)
            execute.assert_called_once_with(['/usr/bin/sudo', '-n', '--', str(access.TOOL)],
                                            env=access.COMMAND_ENV, input=access.credential_id(KEY).encode() + b'\n' + raw)

    def test_request_requires_the_current_ssh_credential(self):
        auth_path = '/tmp/sshauth.Authorized'
        other_key = KEY[:-1] + 'B'
        configured = f'restrict,command="{access.TOOL}" {KEY}\n'.encode()
        authenticated = f'publickey {KEY}\n'.encode()
        with patch.object(access, 'read_authentication_file', side_effect=(authenticated, configured)) as read:
            self.assertEqual(access.require_current_credential(auth_path, 999), access.credential_id(KEY))
            self.assertEqual([call.args[0] for call in read.call_args_list], [auth_path, access.AUTHORIZED_KEYS])
        for evidence in (f'publickey {other_key}\n'.encode(), authenticated * 2, b'password\n'):
            with self.subTest(evidence=evidence), \
                    patch.object(access, 'read_authentication_file', side_effect=(evidence, configured)), \
                    self.assertRaisesRegex(ValueError, 'backup_access_credential_inactive'):
                access.require_current_credential(auth_path, 999)
        with patch.object(access, 'read_authentication_file') as read, \
                self.assertRaisesRegex(ValueError, 'backup_access_credential_inactive'):
            access.require_current_credential('', 999)
        read.assert_not_called()

    def test_authentication_evidence_requires_a_private_regular_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            evidence = directory / 'evidence'
            link = directory / 'link'
            evidence.write_bytes(b'publickey\n')
            evidence.chmod(0o600)
            self.assertEqual(access.read_authentication_file(evidence, uid=os.geteuid(), mode=0o600), b'publickey\n')
            link.symlink_to(evidence)
            with self.assertRaises(OSError):
                access.read_authentication_file(link, uid=os.geteuid(), mode=0o600)
            evidence.chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'backup_access_credential_inactive'):
                access.read_authentication_file(evidence, uid=os.geteuid(), mode=0o600)

    def test_existing_installation_keeps_its_helper_if_ssh_configuration_cannot_be_applied(self):
        candidate = access.ssh_configuration()
        previous = candidate.replace(b'    ExposeAuthInfo yes\n', b'')
        failure = subprocess.CalledProcessError(1, 'systemctl')
        with patch.object(access, 'checked_upgrade_configuration', return_value=previous), \
                patch.object(access, 'replace_managed_file') as replace, \
                patch.object(access, 'check_ssh_configuration'), patch.object(access, 'run', side_effect=failure):
            with self.assertRaises(subprocess.CalledProcessError):
                access.upgrade_ssh_access()
        self.assertEqual([operation.args for operation in replace.call_args_list],
                         [(access.SSH_CONFIG, candidate, 0o644), (access.SSH_CONFIG, previous, 0o644)])


class CaptureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.spool = root / 'scheduled'
        self.control = root / 'engine'
        keys = root / 'keys'
        keys.write_text(f'restrict,command="{access.TOOL}" {KEY}\n')
        keys.chmod(0o644)
        self.enterContext(patch.object(access, 'AUTHORIZED_KEYS', keys))
        read = access.read_authentication_file
        self.enterContext(patch.object(access, 'read_authentication_file',
                                      side_effect=lambda path, uid, mode: read(path, uid=os.geteuid(), mode=mode)))
        patcher = patch.object(access, 'SPOOL', self.spool)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(backup, 'CONTROL_DIR', self.control)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, action, *, key=KEY, **data):
        return access.rpc(backup, access.request(json.dumps(dict(action=action, **data)).encode()),
                          owner=access.credential_id(key))

    def test_gateway_change_preserves_unconfirmed_capture_without_holding_the_next_schedule(self):
        previous = self.spool / OPERATION
        following = '2' * 32
        other_key = KEY[:-1] + 'B'
        with access.spool_lock(backup):
            previous.mkdir(mode=0o700)
            archive = previous / 'snapshot.tar.gz'
            backup._write(archive, b'previous')
            digest = sha256(archive.read_bytes()).hexdigest()
            access.finish(backup, previous, {'state': 'ready', 'size': 8, 'sha256': digest})
        original_time = previous.stat().st_mtime_ns
        with self.assertRaisesRegex(ValueError, 'backup_capture_transfer_pending'):
            self.call('start', operation_id=following)
        with patch.object(access, 'replace_managed_file', side_effect=OSError), self.assertRaises(OSError):
            access.rotate_credential(backup, KEY, other_key)
        self.assertEqual(self.call('status', operation_id=OPERATION)['state'], 'ready')
        access.rotate_credential(backup, KEY, other_key)
        access.rotate_credential(backup, other_key, other_key)
        self.assertEqual(previous.stat().st_mtime_ns, original_time)
        with self.assertRaisesRegex(ValueError, 'backup_access_credential_inactive'):
            self.call('read', operation_id=OPERATION, offset=0)
        self.assertEqual(self.call('status', key=other_key, operation_id=OPERATION), {'state': 'missing'})
        for action, fields in [('start', {}), ('read', {'offset': 0}), ('ack', {'sha256': digest})]:
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'backup_capture_not_ready'):
                self.call(action, key=other_key, operation_id=OPERATION, **fields)
        with patch.object(access, 'run') as launch, patch.object(access, 'running', return_value=True):
            for _ in range(2):
                self.assertEqual(self.call('start', key=other_key, operation_id=following), {'state': 'running'})
            launch.assert_called_once()
            deadline = previous.stat().st_mtime + access.RETENTION
            with patch.object(access.time, 'time', return_value=deadline - 1):
                access.prune(backup)
                self.assertEqual(archive.read_bytes(), b'previous')
            with patch.object(access.time, 'time', return_value=deadline + 1):
                access.prune(backup)
            self.assertFalse(previous.exists())
            self.assertTrue((self.spool / following).exists())

    def test_gateway_change_never_starts_two_captures_at_once(self):
        other_key = KEY[:-1] + 'B'
        with patch.object(access, 'run') as launch, patch.object(access, 'running', return_value=True):
            self.call('start', operation_id=OPERATION)
            access.rotate_credential(backup, KEY, other_key)
            with self.assertRaisesRegex(ValueError, 'backup_capture_busy'):
                self.call('start', key=other_key, operation_id='2' * 32)
            launch.assert_called_once()
            access.finish(backup, self.spool / OPERATION, {'state': 'ready'})
            self.assertEqual(self.call('start', key=other_key, operation_id='2' * 32), {'state': 'running'})
            self.assertEqual(launch.call_count, 2)

    def test_capture_is_idempotent_and_removes_archive_only_after_exact_acknowledgment(self):
        def capture_stage(path, *, operation_id, include_recovery_authority):
            self.assertEqual(operation_id, OPERATION)
            self.assertIs(include_recovery_authority, False)
            (path / 'server.json').write_text('fixture')
            return {'host': 'server.example', 'server_version': '0.1.0', 'source_fingerprint': 'e' * 64,
                    'created_at': '2026-01-01T00:00:00+00:00', 'snapshot_id': 'f' * 64}

        with patch.object(access, 'run') as run, patch.object(access, 'running', return_value=True):
            self.assertEqual(self.call('status', operation_id=OPERATION), {'state': 'missing'})
            self.assertEqual(self.call('start', operation_id=OPERATION), {'state': 'running'})
            self.assertEqual(self.call('start', operation_id=OPERATION, include_recovery_authority=True),
                             {'state': 'running'})
            run.assert_called_once()
            self.assertIn('--property=ExecStopPost=' + str(access.TOOL) + ' --recover ' + OPERATION, run.call_args.args)
            self.assertIn(f'--property=OnFailure={access.RECOVERY_UNIT}', run.call_args.args)
        with patch.object(backup, 'capture', side_effect=capture_stage):
            access.capture(backup, OPERATION)
        archive = self.spool / OPERATION / 'snapshot.tar.gz'
        with tarfile.open(archive, 'r:gz') as package:
            self.assertEqual(package.getnames(), ['server.json'])
        response = self.call('status', operation_id=OPERATION)
        self.assertEqual(response['state'], 'ready')
        self.assertIs(response['include_recovery_authority'], False)
        self.assertEqual(response['size'], archive.stat().st_size)
        self.assertEqual(response['sha256'], sha256(archive.read_bytes()).hexdigest())
        self.assertEqual(base64.b64decode(self.call('read', operation_id=OPERATION, offset=0)['block']), archive.read_bytes())
        with self.assertRaisesRegex(ValueError, 'backup_capture_not_ready'):
            self.call('ack', operation_id=OPERATION, sha256='d' * 64)
        self.assertTrue(archive.exists())
        self.assertEqual(self.call('ack', operation_id=OPERATION, sha256=response['sha256']), {'state': 'complete'})
        self.assertEqual(self.call('ack', operation_id=OPERATION, sha256=response['sha256']), {'state': 'complete'})
        self.assertFalse(archive.exists())

    def test_protected_capture_retains_its_mode_after_interruption(self):
        request = {'operation_id': OPERATION, 'include_recovery_authority': True}
        with patch.object(access, 'run', side_effect=subprocess.CalledProcessError(1, 'systemd-run')):
            self.assertEqual(self.call('start', **request)['state'], 'failed')
        with self.assertRaisesRegex(ValueError, 'backup_capture_mode_conflict'):
            self.call('start', operation_id=OPERATION)
        with patch.object(access, 'run'), patch.object(access, 'running', return_value=False):
            self.assertEqual(self.call('start', **request), {'state': 'running'})

        def capture_stage(path, *, operation_id, include_recovery_authority):
            self.assertEqual(operation_id, OPERATION)
            self.assertIs(include_recovery_authority, True)
            (path / 'node-replacement.key').write_text('fixture')
            return {'host': 'server.example', 'server_version': '0.1.0', 'source_fingerprint': 'e' * 64,
                    'created_at': '2026-01-01T00:00:00+00:00', 'snapshot_id': 'f' * 64}

        with patch.object(backup, 'capture', side_effect=capture_stage):
            access.capture(backup, OPERATION)
        ready = self.call('status', operation_id=OPERATION)
        self.assertIs(ready['include_recovery_authority'], True)
        self.assertEqual(self.call('start', **request), ready)
        with self.assertRaisesRegex(ValueError, 'backup_capture_mode_conflict'):
            self.call('start', operation_id=OPERATION, include_recovery_authority=False)

    def test_plain_capture_rejects_an_unexpected_authority_file(self):
        with patch.object(access, 'run'):
            self.call('start', operation_id=OPERATION)

        def capture_stage(path, **_):
            (path / 'node-replacement.key').write_text('fixture')
            return {}

        with patch.object(backup, 'capture', side_effect=capture_stage):
            access.capture(backup, OPERATION)
        self.assertEqual(self.call('status', operation_id=OPERATION),
                         {'state': 'failed', 'error': 'backup_capture_failed'})
        self.assertFalse((self.spool / OPERATION / 'snapshot.tar.gz').exists())

    def test_failed_capture_can_restart_only_after_checking_recovery_and_up_to_attempt_limit(self):
        with patch.object(access, 'run', side_effect=subprocess.CalledProcessError(1, 'systemd-run')) as run, \
                patch.object(access, 'running', return_value=False), patch.object(backup, 'resume_pending') as resume:
            for attempt in range(access.MAX_ATTEMPTS + 1):
                result = self.call('start', operation_id=OPERATION)
                self.assertEqual(result['state'], 'failed')
                self.assertEqual(result['error'], 'backup_capture_start_failed')
                self.assertEqual(result.get('exhausted', False), attempt >= access.MAX_ATTEMPTS)
                self.assertEqual(run.call_count, min(attempt + 1, access.MAX_ATTEMPTS))
            self.assertEqual(resume.call_count, access.MAX_ATTEMPTS - 1)
            resume.assert_called_with(capture_only=True, operation_id=OPERATION)

    def test_recovery_does_not_resume_a_restore_or_another_capture(self):
        self.control.mkdir(mode=0o700)
        journal = self.control / 'resume.json'
        with patch.object(backup, '_service_controller') as controller:
            for details in ({'operation': 'restore'}, {'operation': 'capture'},
                            {'operation': 'capture', 'capture_id': '2' * 32}):
                backup._write(journal, backup._json(details))
                self.assertEqual(backup.resume_pending(capture_only=True, operation_id=OPERATION), {'state': 'idle'})
                self.assertEqual(backup._decode(journal.read_bytes()), details)
            controller.assert_not_called()
            controller.return_value = ([], lambda _action, _services: None, None)
            details = {'operation': 'capture', 'capture_id': OPERATION, 'mode': 'native', 'services': []}
            backup._write(journal, backup._json(details))
            self.assertEqual(backup.resume_pending(capture_only=True, operation_id=OPERATION), {'state': 'recovered'})
            self.assertFalse(journal.exists())

    def test_cleanup_expires_unacknowledged_output_without_removing_a_running_capture(self):
        with access.spool_lock(backup) as spool:
            expired = spool / OPERATION
            running = spool / ('2' * 32)
            for directory, status in ((expired, 'ready'), (running, 'running')):
                directory.mkdir(mode=0o700)
                access.finish(backup, directory, {'state': status})
                (directory / 'snapshot.tar.gz').touch()
                os.utime(directory, (1, 1))
        with patch.object(access, 'running', return_value=True) as checks:
            access.prune(backup)
        self.assertFalse(expired.exists())
        self.assertTrue(running.exists())
        checks.assert_called_once_with(running.name)

    def test_wire_request_cannot_execute_commands_or_pass_paths(self):
        requests = [{'action': 'restore', 'operation_id': OPERATION}, {'action': 'start', 'operation_id': '../..'},
                    {'action': 'read', 'operation_id': OPERATION, 'offset': -1},
                    {'action': 'read', 'operation_id': OPERATION, 'offset': True},
                    {'action': 'probe', 'shell': 'sh'}, {'action': 'start', 'operation_id': OPERATION, 'mode': 'native'},
                    {'action': 'start', 'operation_id': OPERATION, 'include_recovery_authority': 1},
                    {'action': 'status', 'operation_id': OPERATION, 'include_recovery_authority': True},
                    {'action': 'start', 'operation_id': OPERATION, 'owner': 'a' * 64}]
        for data in requests:
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, 'backup_access_request_invalid'):
                access.request(json.dumps(data).encode())


if __name__ == '__main__':
    unittest.main()
