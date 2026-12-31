"""Comprueba transferencias autorizadas y el estado de un trabajo de puesta en marcha."""

import base64
from contextlib import nullcontext
import fcntl
import hashlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from setup_bundle import BOOTSTRAP, BUNDLE_DOMAIN, load_bundle, remote_program
from setup_deployment import Deployment, InstallationAttempt, _activate_gateway_tls, _write, validated, viewer
from setup_ssh import COMMANDS, Remote, host_address, matching_key
from setup_state import SetupError, viewer_origin
import setup_tls


class InstallationTests(unittest.TestCase):
    def test_gateway_supports_dns_and_only_configured_management_addresses(self):
        origin = 'https://192.0.2.10:8443'
        details = {
            'mode': 'native', 'address': 'server.example.test', 'sshUser': 'installer',
            'sshFingerprint': 'ignored', 'administrator': 'candidate',
            'administratorPassword': 'synthetic-password',
            'gatewayCertificate': setup_tls.EMPTY_CHOICE, 'serverCertificate': setup_tls.EMPTY_CHOICE,
        }
        inputs = validated(details, 'native', origin, object())
        self.assertEqual(inputs['gateway_certificate']['host'], '192.0.2.10')
        self.assertEqual(inputs['server_certificate']['host'], 'server.example.test')
        for host in ('gateway.local', 'Planta-1.empresa.test'):
            choice = {**setup_tls.EMPTY_CHOICE, 'host': host}
            inputs = validated({**details, 'gatewayCertificate': choice}, 'native', origin, object())
            self.assertEqual(inputs['gateway_certificate']['host'], host.lower())
        self.assertEqual(viewer_origin('https://planta.example:443'), 'https://planta.example')
        for host in ('localhost', 'gw.localhost', 'gw', '0.0.0.0', '192.0.2.96', 'bad..test',
                     'bad.test.', 'user@gw.local', 'gw.local:80', '127.1', 'gw.123', 'gw.0xff', '::1'):
            with self.subTest(host=host):
                choice = {**setup_tls.EMPTY_CHOICE, 'host': host}
                with self.assertRaisesRegex(SetupError, 'setup_gateway_host_invalid'):
                    validated({**details, 'gatewayCertificate': choice}, 'native', origin, object())

    def test_compose_waits_for_identity_before_completing_bootstrap(self):
        root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            bootstrap = ModuleType('bootstrap')
            bootstrap.ROOT = directory / 'artifact'
            bootstrap.STATE = directory / 'state'
            bootstrap.ROOT.mkdir()
            bootstrap.STATE.mkdir()
            bootstrap.artifact_version = lambda: '0.0.0'
            bootstrap.install_step = lambda _name: nullcontext()
            bootstrap.installation_owner = lambda data: {name: data[name] for name in ('host', 'uid', 'admin', 'csr')}
            bootstrap.write_private = lambda path, content: path.write_text(content)
            calls = []

            image = 'sha256:' + 'a' * 64

            def run(command, **options):
                calls.append((command, options))
                if command[-2:] == ['config', '--images']:
                    return 'modulinkr/server:local\n'
                if command[:3] == ['docker', 'image', 'inspect']:
                    return 'linux arm64 ' + image
                return '{}'

            bootstrap.run = run
            spec = importlib.util.spec_from_file_location('compose_bootstrap_test', root / 'deploy/server/compose_bootstrap.py')
            module = importlib.util.module_from_spec(spec)
            with patch.dict(sys.modules, {'bootstrap': bootstrap}):
                spec.loader.exec_module(module)
            module.SOURCE = directory / 'installed'
            module.IMAGE_RECORD = directory / 'server-image'
            path_stat = Path.stat

            def stat(path, **options):
                result = path_stat(path, **options)
                return SimpleNamespace(st_uid=0, st_mode=result.st_mode) if path == module.SOURCE else result

            with patch.object(Path, 'stat', stat):
                module.install_container({
                    'mode': 'container', 'host': 'server.example.test', 'uid': '02a003000001',
                    'admin': 'candidate', 'csr': 'test request',
                })
            complete = next(index for index, (command, _) in enumerate(calls) if command[-1] == 'complete')
            command, options = calls[complete - 1]
            self.assertEqual(command[-5:], ['up', '--wait', '--wait-timeout', '1200', 'identity'])
            self.assertGreater(options['timeout'], int(command[-2]))
            worker = next(index for index, (command, _) in enumerate(calls)
                          if any(str(argument).endswith('install_compose_updates.py') for argument in command))
            self.assertGreater(worker, complete)
            self.assertIn(bootstrap.STATE / 'compose.env', calls[worker][0])
            overlay = module.SOURCE / 'deploy/server/compose.cohosted.yml'
            self.assertNotIn(overlay, calls[worker][0])
            self.assertTrue(any(command[-2:] == ['build', 'entry'] for command, _ in calls))
            calls.clear()
            helpers = ModuleType('install_compose_updates')
            helpers.checked_path = lambda path: path
            module.IMAGE_RECORD.write_text('0.0.0 linux arm64 ' + image + '\n')
            with (patch.object(Path, 'stat', stat), patch.object(module.platform, 'machine', return_value='aarch64'),
                  patch.dict(sys.modules, {'install_compose_updates': helpers})):
                module.SOURCE = directory / 'shared'
                bootstrap.STATE = directory / 'shared-state'
                module.STATE = bootstrap.STATE
                bootstrap.STATE.mkdir()
                module.install_container({'mode': 'cohosted', 'host': '192.0.2.10', 'uid': '02a003000001',
                                          'admin': 'candidate', 'csr': 'test request'})
                self.assertFalse(any('build' in command for command, _ in calls))
                self.assertTrue(any(command[-4:] == ['--no-build', '--pull', 'never', 'entry'] for command, _ in calls))
                self.assertIn(module.SOURCE / 'deploy/server/compose.cohosted.yml', calls[-1][0])
                for record in ('', '1.0.0 linux arm64 ' + image, '0.0.0 linux amd64 ' + image,
                               '0.0.0 linux arm64 sha256:' + 'b' * 64):
                    module.IMAGE_RECORD.write_text(record)
                    with self.subTest(record=record), self.assertRaisesRegex(ValueError, 'bootstrap_image_incompatible'):
                        module.prepared_image(['docker', 'compose'])
            self.assertIn('MODULINKR_COHOSTED=1', (bootstrap.STATE / 'compose.env').read_text())

    def test_remote_probe_requires_a_matching_owner_and_an_idle_installer(self):
        root = Path(__file__).resolve().parents[3]
        spec = importlib.util.spec_from_file_location('native_bootstrap_test', root / 'deploy/server/bootstrap.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        data = {'mode': 'native', 'host': 'server.example.test', 'uid': '02a003000001',
                'admin': 'candidate', 'csr': 'test request'}
        with tempfile.TemporaryDirectory() as temporary, patch.object(module, 'STATE', Path(temporary)):
            self.assertEqual(module.inspect_installation(data), {'state': 'unknown'})
            module.write_private(module.STATE / 'installation.json', module.json.dumps(module.installation_owner(data)))
            with (module.STATE / 'lock').open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(module.inspect_installation(data), {'state': 'running'})
            self.assertEqual(module.inspect_installation({**data, 'csr': 'other'}), {'state': 'unknown'})
            self.assertEqual(module.inspect_installation(data), {'state': 'resumable'})

    def test_check_status_only_inspects_and_only_the_original_session_can_resume(self):
        with tempfile.TemporaryDirectory() as temporary:
            deployment = Deployment(temporary)
            attempt = InstallationAttempt('original', {}, 'https://gateway.example.test', uid='02a003000001', csr='test')
            deployment.attempt = attempt
            _write(deployment.result, {'phase': 'uncertain', 'error': 'setup_install_status_unknown', 'recovery': 'check_status'})
            with patch('setup_deployment._remote', side_effect=['running', 'resumable']) as remote:
                with self.assertRaisesRegex(SetupError, 'setup_request_invalid'):
                    deployment.recover('another', 'check_status')
                self.assertEqual(deployment.recover('original', 'check_status')['error'], 'setup_install_running')
                self.assertEqual(deployment.recover('original', 'check_status')['recovery'], 'resume')
                self.assertTrue(all(call.kwargs == {'probe': True} for call in remote.call_args_list))
            self.assertNotIn('recovery', deployment.status('another'))

    def test_retry_rechecks_current_radio_before_resuming_the_installer(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict('os.environ', {'MODULINKR_SETUP_DIRECTORY': temporary}), \
                patch('setup_deployment.radio.read_radio_profile') as active, \
                patch('setup_deployment.cloud_identity.local_uid', return_value='02a003000001'), \
                patch('setup_deployment.threading.Thread') as worker, patch('setup_deployment._remote') as remote:
            deployment = Deployment(temporary)
            deployment.attempt = InstallationAttempt('owner', {}, 'https://gateway.test', uid='02a003000001')
            marker = Path(temporary) / 'radio-confirmed.json'
            profile = dict(band='HF', region='EU868', frequency_hz=869525000, sf=7, bw_khz=125,
                           network_id=1, max_ttl=4, tx_power_dbm=10)
            active.return_value.values = profile
            for action, accepted in (
                    ('resume', None),
                    ('check_services', {'uid': '02a003000002', 'settings': profile}),
                    ('check_gateway', {'uid': '02a003000001', 'settings': dict(profile, sf=10)})):
                _write(deployment.result, {'phase': 'failed', 'recovery': action})
                if accepted:
                    _write(marker, accepted)
                with self.subTest(action=action), self.assertRaisesRegex(SetupError, 'setup_radio_unconfirmed'):
                    deployment.recover('owner', action)
            worker.assert_not_called()
            remote.assert_not_called()
            _write(marker, {'uid': '02a003000001', 'settings': profile})
            worker.return_value.start.side_effect = lambda: worker.call_args.kwargs['args'][1].close()
            self.assertEqual(deployment.recover('owner', 'check_gateway')['phase'], 'checking')
            worker.return_value.start.assert_called_once()

    def test_gateway_verification_reuses_the_installed_server_profile(self):
        with tempfile.TemporaryDirectory() as temporary:
            deployment = Deployment(temporary)
            profile = {'synthetic': 'profile'}
            attempt = InstallationAttempt('original', {'admin': 'candidate'}, 'https://gateway.example.test',
                                          uid='02a003000001', csr='test', profile=profile)
            deployment.attempt = attempt

            def verify(received, _inputs, _origin, _uid, _pending, _tls, confirmed, checking):
                self.assertEqual(received, profile)
                confirmed('server')
                checking('mqtt')
                raise SetupError('setup_server_unreachable')

            with patch('setup_deployment.cloud_identity.local_uid', return_value=attempt.uid), \
                    patch('setup_deployment.netstatus.gateway_link_state', return_value={'lora_link': True}), \
                    patch('setup_deployment._remote') as remote, patch('setup_deployment._apply', side_effect=verify):
                deployment._run(attempt, deployment._lock())
            remote.assert_not_called()
            result = deployment.status('original')
            self.assertEqual(result['confirmed'], ['radio', 'server'])
            self.assertEqual(result['recovery'], 'check_services')
            self.assertEqual(result['lastCompleted'], 'server_installation')
            self.assertEqual(result['failedStage'], 'mqtt')

    def test_backup_access_retry_reuses_the_installed_server(self):
        with tempfile.TemporaryDirectory() as temporary:
            deployment = Deployment(temporary)
            attempt = InstallationAttempt('original', {'mode': 'native', 'admin': 'candidate'},
                                          'https://gateway.example.test', uid='02a003000001', csr='test')
            deployment.attempt = attempt
            profile = {'synthetic': 'profile'}
            peer = {'address': 'server.example.test'}
            with patch('setup_deployment.cloud_identity.local_uid', return_value=attempt.uid), \
                    patch('setup_deployment.netstatus.gateway_link_state', return_value={'lora_link': True}), \
                    patch('setup_deployment._remote', return_value=(profile, peer)) as remote, \
                    patch('setup_deployment._apply') as apply, \
                    patch('scheduled_server_backup.activate', side_effect=[SetupError('setup_backup_access_failed'), None]) as activate:
                deployment._run(attempt, deployment._lock())
                self.assertEqual(deployment.status('original')['recovery'], 'check_services')
                self.assertEqual(deployment.status('original')['failedStage'], 'management')
                apply.assert_not_called()
                deployment._run(attempt, deployment._lock())
                self.assertEqual(deployment.status('original')['phase'], 'ready')
                remote.assert_called_once()
                self.assertEqual(activate.call_count, 2)
                apply.assert_called_once()

    def test_local_tls_includes_the_full_dns_name_beyond_the_common_name_limit(self):
        for host in ('g' * 51 + '.gateway.test', 'g' * 52 + '.gateway.test',
                     '.'.join(['g' * 63] * 3 + ['x' * 61])):
            with self.subTest(length=len(host)):
                certificate, key, authority = setup_tls.local_material(host, ('192.0.2.10',))
                for name in (host, '192.0.2.10'):
                    setup_tls.check_material(name, certificate.decode(), key.decode(), authority.decode())

    def test_tls_validates_the_requested_identity_and_private_key(self):
        hostname = 'gateway.example.test'
        cert, key, authority = setup_tls.local_material(hostname)
        imported = setup_tls.choice(
            dict(mode='organization', host=hostname, certificate=cert.decode(),
                 key=key.decode(), authority=authority.decode()), 'other.example.test')
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(setup_tls.material(imported, temporary, 'gateway'), (cert, key, authority))
            with self.assertRaisesRegex(ValueError, 'setup_certificate_chain_invalid'):
                setup_tls.material({**imported, 'host': 'other.example.test'}, temporary, 'gateway')
            with self.assertRaisesRegex(ValueError, 'setup_acme_provider_unavailable'):
                setup_tls.acme_material('gateway.example.com', temporary, 'gateway',
                                        config=Path(temporary) / 'missing.ini')
        _, other_key, _ = setup_tls.local_material('other.example.test')
        with self.assertRaisesRegex(ValueError, 'setup_certificate_key_mismatch'):
            setup_tls.check_material(hostname, cert.decode(), other_key.decode(), authority.decode())
        with self.assertRaisesRegex(ValueError, 'setup_acme_public_name_required'):
            setup_tls.choice({**setup_tls.EMPTY_CHOICE, 'mode': 'public_acme'}, '192.0.2.18')

    def test_gateway_tls_keeps_the_initial_certificate_when_activation_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            live = directory / 'live'
            candidate = directory / 'setup-candidate'
            for path, marker in ((live, 'initial'), (candidate, 'chosen')):
                path.mkdir()
                (path / viewer.CERTIFICATE).write_text(marker)
            environment = {
                'MODULINKR_WEB_CERT': str(live / viewer.CERTIFICATE),
                'MODULINKR_WEB_KEY': str(live / viewer.PRIVATE_KEY),
            }
            with patch.object(viewer, 'DIRECTORY', directory), patch.dict('os.environ', environment):
                with self.assertRaisesRegex(ValueError, 'activation_failed'):
                    with _activate_gateway_tls(candidate):
                        self.assertEqual((live / viewer.CERTIFICATE).read_text(), 'chosen')
                        raise ValueError('activation_failed')
                self.assertEqual((live / viewer.CERTIFICATE).read_text(), 'initial')
                self.assertEqual((candidate / viewer.CERTIFICATE).read_text(), 'chosen')
                with _activate_gateway_tls(candidate):
                    self.assertEqual((live / viewer.CERTIFICATE).read_text(), 'chosen')
            self.assertEqual(list(directory.iterdir()), [live])

    def test_native_bundle_contains_the_update_installer_and_units(self):
        root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / 'server-install.tar.gz'
            subprocess.run([sys.executable, str(root / 'tools/build_install_bundle.py'), 'build',
                            str(archive), '--version', '0.0.0'], check=True)
            with tarfile.open(archive, 'r:gz') as bundle:
                self.assertTrue({
                    'gateway/pi-service/install_package_updates.sh',
                    'gateway/pi-service/update_install.py',
                    'gateway/pi-service/verify_viewer_build.py',
                    'gateway/pi-service/compose_update.py',
                    'gateway/pi-service/compose_update_worker.py',
                    'deploy/install_compose_updates.py',
                    'deploy/server/compose.updates.yml',
                    'server/api/server_update_worker.py',
                    'server/api/systemd/modulinkr-server-operations.service',
                    'server/api/systemd/modulinkr-server-package-recovery.service',
                }.issubset(bundle.getnames()))

    def test_signed_bundle_rejects_replacement_and_unsafe_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            archive = directory / 'server-install.tar.gz'
            signature = directory / 'server-install.sig'
            public = directory / 'catalog.pub'
            key = Ed25519PrivateKey.generate()
            public.write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))

            def bundle(name):
                with tarfile.open(archive, 'w:gz') as output:
                    content = b'import sys; sys.stdout.write(sys.stdin.read())'
                    member = tarfile.TarInfo(name)
                    member.size = len(content)
                    output.addfile(member, io.BytesIO(content))
                signature.write_bytes(key.sign(BUNDLE_DOMAIN + hashlib.sha256(archive.read_bytes()).digest()))

            bundle(BOOTSTRAP)
            tool = Path(__file__).resolve().parents[3] / 'tools/build_install_bundle.py'
            verify = [sys.executable, str(tool), 'verify', str(directory), str(public)]
            subprocess.run(verify, check=True, capture_output=True)
            verified = load_bundle(directory, public)
            received = subprocess.run([sys.executable, '-I', '-'], input=remote_program(verified, {'synthetic': True}),
                                      capture_output=True, check=True)
            self.assertEqual(received.stdout, b'{"synthetic": true}')
            archive.write_bytes(archive.read_bytes() + b'changed')
            failure = subprocess.run(verify, check=False, capture_output=True, text=True)
            self.assertEqual(failure.returncode, 1)
            self.assertEqual(failure.stderr, 'setup_artifact_unavailable\n')
            with self.assertRaisesRegex(SetupError, 'setup_artifact_unavailable'):
                load_bundle(directory, public)
            bundle('../outside.py')
            with self.assertRaisesRegex(SetupError, 'setup_artifact_unavailable'):
                load_bundle(directory, public)

    def test_ssh_uses_only_the_verified_host_key_and_fixed_command(self):
        key = b'ssh-ed25519'
        binary = len(key).to_bytes(4, 'big') + key + b'\x00\x00\x00\x20' + b'S' * 32
        public = base64.b64encode(binary).decode()
        good = 'SHA256:' + base64.b64encode(hashlib.sha256(binary).digest()).decode().rstrip('=')
        credentials = 'synthetic-prompt-only'
        discovered = f'server.example.test ssh-ed25519 {public}\n'
        self.assertEqual(matching_key(discovered, good), ('ssh-ed25519', public))
        with self.assertRaisesRegex(SetupError, 'setup_host_unverified'):
            matching_key(discovered, 'SHA256:' + 'A' * 43)
        for rejected in ('-oProxyCommand=oops', 'https://server.example.test', '127.0.0.1', '0.0.0.0'):
            with self.assertRaisesRegex(SetupError, 'setup_request_invalid'):
                host_address(rejected)

        seen = []

        def invoke(command, **options):
            seen.append(command)
            if command[0] == 'ssh-keyscan':
                self.assertNotIn('MODULINKR_SSH_PASSWORD', options.get('env', {}))
                return subprocess.CompletedProcess(command, 0, discovered, '')
            self.assertIn('StrictHostKeyChecking=yes', command)
            self.assertIn('PreferredAuthentications=publickey', command)
            self.assertIn('PasswordAuthentication=no', command)
            self.assertNotIn(credentials, command)
            self.assertNotIn(credentials, options['env'].values())
            identity = Path(command[command.index('-i') + 1])
            self.assertEqual(identity.read_bytes(), b'private fixture')
            self.assertEqual(identity.stat().st_mode & 0o777, 0o600)
            known = next(item.split('=', 1)[1] for item in command if item.startswith('UserKnownHostsFile='))
            self.assertEqual(Path(known).read_text(), f'modulinkr-install ssh-ed25519 {public}\n')
            if command[-1] == 'LC_ALL=C /usr/bin/sudo -n -- ' + COMMANDS['check']:
                self.assertEqual(options['input'], b'')
                return subprocess.CompletedProcess(command, 1, b'', b'sudo: a password is required\n')
            self.assertEqual(options['input'], credentials.encode() + b'\n')
            return subprocess.CompletedProcess(command, 0, b'', b'')

        with patch('setup_ssh.subprocess.run', side_effect=invoke), patch('setup_ssh._run_authenticated') as install:
            install.return_value = subprocess.CompletedProcess([], 0, b'{}', b'')
            with Remote('server.example.test', 'installer', b'private fixture', good).connect() as execute:
                with self.assertRaisesRegex(SetupError, 'setup_sudo_password_required'):
                    execute('check')
            with Remote('server.example.test', 'installer', b'private fixture', good, credentials).connect() as execute:
                execute('check')
                self.assertEqual(execute('run', b'fixture'), b'{}')
                install.return_value = subprocess.CompletedProcess([], 1, b'', b'private trace\nbootstrap_stage:keycloak:api\n')
                with self.assertRaisesRegex(SetupError, '^bootstrap_stage:keycloak:api$'):
                    execute('run', b'fixture')
                install.return_value = subprocess.CompletedProcess([], 255, b'', b'Connection closed by remote host.\n')
                with self.assertRaisesRegex(SetupError, '^setup_install_status_unknown$'):
                    execute('run', b'fixture')
        self.assertEqual(seen[1][-1], 'LC_ALL=C /usr/bin/sudo -n -- ' + COMMANDS['check'])
        self.assertEqual(seen[3][-1], "LC_ALL=C /usr/bin/sudo -S -p '' -- " + COMMANDS['check'])
        command, password, program, _ = install.call_args.args
        self.assertEqual(password, credentials.encode())
        self.assertEqual(program, b'fixture')
        self.assertIn('/usr/bin/sudo -S -p', command[-1])
        self.assertNotIn(credentials, command[-1])


if __name__ == '__main__':
    unittest.main()
