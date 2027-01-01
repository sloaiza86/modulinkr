"""Comprueba la preparación y la activación recuperable de actualizaciones de Compose."""

import base64
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import Mock, call, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'gateway/service'))
sys.path.insert(0, str(ROOT / 'deploy'))

import compose_update
import install_compose_updates
import update_install
import update_catalog
import update_space
from compose_update import ComposeUpdate
from compose_update_worker import Operations, Packages
from update_catalog import CATALOG_NAME, REPOSITORY, UpdateError, canonical, package_stamp, verify_catalog


class ComposeInstallerTests(unittest.TestCase):
    def test_worker_writable_paths_are_limited_to_component_directories(self):
        installer = install_compose_updates
        runtime = Path('/usr/local/libexec/modulinkr-compose-updates')
        for component, writable in (
                ('gateway', ('/var/lib/modulinkr-compose-updates/gateway', '/run/modulinkr-compose-updates/gateway')),
                ('server', ('/var/lib/modulinkr-compose-updates/server', '/run/modulinkr-compose-updates/server',
                            '/var/lib/modulinkr-backup', '/opt/modulinkr/server-backup'))):
            with self.subTest(component=component):
                unit = installer.worker_unit(component, runtime / 'venv/bin/python', runtime, 1000,
                                             Path('/opt/source'), runtime / 'catalog.pub', [], None)
                lines = unit.splitlines()
                self.assertIn('ProtectSystem=strict', lines)
                paths = [line.split('=', 1)[1] for line in lines if line.startswith('ReadWritePaths=')]
                self.assertEqual(paths, [' '.join(writable)])

    def test_server_backup_directories_retain_existing_files_on_reconfiguration(self):
        installer = install_compose_updates
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        control = root / 'backup-control'
        runtime = root / 'opt/modulinkr/server-backup'
        (root / 'opt').mkdir()
        original_lstat = Path.lstat

        def root_lstat(path):
            result = list(original_lstat(path))
            result[stat.ST_UID] = 0
            return os.stat_result(result)

        with (patch.multiple(installer, RUN=root / 'run', STATE=root / 'state', TMPFILES=root / 'tmpfiles',
                             DISTRIBUTION_RUN=root / 'run/distribution', DISTRIBUTION_STATE=root / 'distribution',
                             SERVER_BACKUP_CONTROL=control, SERVER_BACKUP_RUNTIME=runtime),
              patch.object(Path, 'lstat', root_lstat),
              patch.object(installer, 'checked_path', side_effect=lambda path, **_: path),
              patch.object(installer.pwd, 'getpwnam', return_value=Mock(pw_uid=1001)),
              patch.object(installer.os, 'chown') as chown,
              patch.object(installer, 'write')):
            installer.configure_directories('gateway', 1000)
            self.assertFalse(control.exists())
            self.assertFalse(runtime.exists())
            previous_umask = os.umask(0o077)
            try:
                installer.configure_directories('server', 1000)
            finally:
                os.umask(previous_umask)
            self.assertEqual(stat.S_IMODE(runtime.parent.stat().st_mode), 0o755)
            files = {control / 'resume.json': b'pending', runtime / 'backup_restore.py': b'pass\n'}
            for path, content in files.items():
                path.write_bytes(content)
            runtime.parent.chmod(0o700)
            installer.configure_directories('server', 1000)
            chown.assert_any_call(control, 0, 0)
            chown.assert_any_call(runtime, 0, 0)
        self.assertEqual(stat.S_IMODE(runtime.parent.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(control.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(runtime.stat().st_mode), 0o755)
        self.assertEqual({path: path.read_bytes() for path in files}, files)

    def test_attaching_distribution_preserves_configured_server_overlays(self):
        installer = install_compose_updates
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        systemd = root / 'systemd'
        systemd.mkdir()
        runtime = root / 'runtime/server'
        python = runtime / 'venv/bin/python'
        key = root / 'catalog.pub'
        environment = root / 'configured.env'
        files = [root / name for name in ('compose.yml', 'compose.site.yml', 'compose.public-tls-probe.yml',
                                         'compose.updates.yml')]
        unit = systemd / 'modulinkr-compose-updates-server.service'
        unit.write_text(installer.worker_unit('server', python, runtime, 1000, installer.DISTRIBUTION_STATE,
                                              runtime / 'catalog.pub', files, environment))
        argv = ['install_compose_updates.py', 'server', '--preserve-layout', '--compose-file',
                str(root / 'default/compose.yml'), '--env-file', str(root / 'default.env'),
                '--public-key', str(key)]

        self.enterContext(patch.multiple(installer, ROOT=root, RUNTIME=runtime.parent, SYSTEMD=systemd,
                                        STATE=root / 'state', RUN=root / 'run'))
        self.enterContext(patch.object(installer.sys, 'argv', argv))
        self.enterContext(patch.object(installer.sys, 'platform', 'linux'))
        self.enterContext(patch.object(installer.os, 'geteuid', return_value=0))
        self.enterContext(patch.object(installer.os, 'umask'))
        checked = self.enterContext(patch.object(installer, 'checked_path', side_effect=Path))
        run = self.enterContext(patch.object(installer, 'run', return_value='1000'))
        write = self.enterContext(patch.object(installer, 'write'))
        self.enterContext(patch.object(installer, 'prepare_runtime', return_value=(runtime, python)))
        self.enterContext(patch.object(installer, 'configure_directories'))
        self.enterContext(patch.object(installer, 'wait_for_worker'))
        distribution = self.enterContext(patch.object(installer, 'install_distribution'))
        key.write_bytes(b'catalog key')
        state = root / 'state/server'
        state.mkdir(parents=True)
        (state / 'installed-version').write_text('0.44.3\n')

        installer.main()

        for path in files:
            checked.assert_any_call(str(path))
        checked.assert_any_call(str(environment))
        write.assert_any_call(unit, installer.worker_unit('server', python, runtime, 1000,
                                                          installer.DISTRIBUTION_STATE, runtime / 'catalog.pub',
                                                          files, environment))
        stack = installer.compose_args('server', files, environment)
        run.assert_called_with(*stack, 'up', '--detach', '--no-deps', '--no-build', '--pull', 'never',
                               '--wait', 'api', timeout=240)
        distribution.assert_called_once_with(python, runtime, 1000, runtime / 'catalog.pub')

    def test_server_distribution_uses_only_the_catalog_public_key(self):
        installer = install_compose_updates
        runtime = installer.RUNTIME / 'server'
        with patch.object(installer, 'write') as write, patch.object(installer, 'run') as run:
            installer.install_distribution(runtime / 'venv/bin/python', runtime, 1000, runtime / 'catalog.pub')
        write.assert_called_once()
        path, unit = write.call_args.args
        self.assertEqual(path, installer.SYSTEMD / 'modulinkr-compose-update-distribution.service')
        self.assertIn(f'Environment=MODULINKR_UPDATE_CATALOG_PUBLIC_KEY={runtime}/catalog.pub', unit)
        self.assertIn(f'User={installer.DISTRIBUTION_USER}\nGroup=1000', unit)
        self.assertIn('--uds /run/modulinkr-updates/api.sock', unit)
        self.assertIn('ProtectSystem=strict', unit)
        self.assertNotIn('LoadCredential', unit)
        self.assertNotIn('EnvironmentFile', unit)
        run.assert_called_with('systemctl', 'is-active', '--quiet', path.name)


class ComposePackageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Ed25519PrivateKey.generate()
        self.public = self.root / 'catalog.pub'
        self.public.write_bytes(self.key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
        self.contents = b'archivo de prueba'
        self.digest = hashlib.sha256(self.contents).hexdigest()
        self.state = self.root / 'host'
        self.state.mkdir()

    def package(self, component, digest):
        return dict(version='1.2.3', commit='b' * 40, target='ubuntu' if component == 'server' else 'raspberry-pi',
                    tag='v1.2.3-test', asset=component + '.tar.gz', size=len(self.contents), sha256=digest,
                    requires={}, notes=[])

    def catalog(self, component, digest):
        now = int(time.time())
        payload = canonical(dict(schema=1, repository=REPOSITORY, tag='v1.2.3-test', sequence=1,
                                 published_at=now, expires_at=now + 120,
                                 packages={component: self.package(component, digest)}))
        return canonical({'payload': base64.b64encode(payload).decode(),
                          'signature': base64.b64encode(self.key.sign(payload)).decode()})

    def test_server_checks_runtime_before_preparing_or_stopping_services(self):
        controller = ComposeUpdate('server', (), self.state)
        for failure in (subprocess.CalledProcessError(1, 'exec'), subprocess.TimeoutExpired('exec', 15)):
            with (self.subTest(failure=failure),
                  patch.object(controller, 'live', return_value=('modulinkr/server:local', 'image', ['api'])),
                  patch.object(controller, 'active_version', return_value='1.2.2'),
                  patch.object(controller, 'run_compose', side_effect=failure) as probe,
                  patch.object(controller, 'run') as docker):
                with self.assertRaisesRegex(UpdateError, 'update_compose_runtime_unavailable'):
                    controller.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
                probe.assert_called_once_with('exec', '-T', 'api', '/opt/modulinkr/.venv/bin/python',
                                              '-I', '-B', '-c', compose_update.CHECK_SERVER_RUNTIME, timeout=15)
                docker.assert_not_called()
                self.assertFalse(controller.journal.exists())
                self.assertFalse(controller.blueprint_version.exists())

    def test_staged_image_remains_readable_to_service_users_under_worker_umask(self):
        archive = self.root / 'server.tar.gz'
        files = {'api/app.py': b'app = None\n', 'consumer/consumer_service.py': b'exit(0)\n',
                 'db/apply_migrations.sh': b'#!/bin/bash\n',
                 'server-backup/backup_restore.py': b'# Motor candidato\n'}
        helpers = self.root / 'libexec'
        (helpers / 'api').mkdir(parents=True)
        for name, path in update_catalog.runtime_paths('server', 'compose', source=ROOT).items():
            (helpers / name).write_bytes(path.read_bytes())
        self.enterContext(patch.object(update_catalog, 'RUNTIME_DIRECTORY', helpers))
        capture_member = update_install.SERVER_BACKUP_CAPTURE
        capture_content = b'pass\n'
        with tarfile.open(archive, 'w:gz') as stream:
            for name, content in {**files, capture_member: capture_content,
                                  update_catalog.RUNTIME_MANIFEST: update_catalog.runtime_manifest('server', ROOT)}.items():
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                stream.addfile(entry, io.BytesIO(content))
        container = 'b' * 64
        image = 'sha256:' + 'c' * 64
        copies = []

        def run(command, **_):
            if command[1:3] == ['container', 'create']:
                return container.encode()
            if command[1:3] == ['container', 'cp']:
                runtime = Path(command[3])
                self.assertEqual(stat.S_IMODE(runtime.parent.stat().st_mode), 0o700)
                for name in (*files, 'update-versions/server'):
                    staged = runtime / name
                    self.assertEqual(stat.S_IMODE(staged.parent.stat().st_mode), 0o755, name)
                    self.assertEqual(stat.S_IMODE(staged.stat().st_mode), 0o644, name)
                self.assertFalse((runtime / capture_member).exists())
                self.assertEqual((runtime.parent / Path(capture_member).name).read_bytes(), capture_content)
                copies.append(runtime)
            if command[1:3] == ['container', 'commit']:
                return image.encode()
            return b''

        controller = ComposeUpdate('server', (), self.state)
        old_umask = os.umask(0o077)
        try:
            with patch.object(controller, 'run', side_effect=run):
                self.assertEqual(controller.build(archive, {'version': '1.2.3'}, image, self.root), image)
        finally:
            os.umask(old_umask)
        self.assertEqual(len(copies), 1)

    def test_gateway_install_copies_only_the_current_verified_release(self):
        source = self.root / 'gateway'
        cached = source / 'packages' / self.digest
        cached.mkdir(parents=True)
        release = self.catalog('gateway', self.digest)
        (source / CATALOG_NAME).write_bytes(release)
        (cached / CATALOG_NAME).write_bytes(release)
        artifact = cached / 'gateway.tar.gz'
        artifact.write_bytes(self.contents)
        packages = Packages('gateway', source, self.public)
        ops = Operations(ComposeUpdate('gateway', (), self.state), packages)
        target = self.state / 'copy'
        self.assertEqual(ops.install_input(self.digest, target)['version'], '1.2.3')
        self.assertEqual(target.read_bytes(), self.contents)
        expires_at = verify_catalog(release, self.public).data['expires_at']
        with patch.object(time, 'time', return_value=expires_at):
            (source / CATALOG_NAME).write_bytes(self.catalog('gateway', self.digest))
            with self.assertRaisesRegex(UpdateError, 'update_catalog_expired'):
                ops.install_input(self.digest, target)
        (source / CATALOG_NAME).write_bytes(release)
        artifact.write_bytes(b'x' * len(self.contents))
        with self.assertRaisesRegex(UpdateError, 'update_package_hash_invalid'):
            ops.install_input(self.digest, target)
        self.assertEqual(target.read_bytes(), self.contents)
        artifact.unlink()
        artifact.symlink_to(target)
        with self.assertRaises(OSError):
            ops.install_input(self.digest, target)

    def test_server_requires_a_prepared_package_and_rejects_a_replaced_catalog(self):
        source = self.root / 'distribution'
        source.mkdir()
        (source / CATALOG_NAME).write_bytes(self.catalog('server', self.digest))
        ops = Operations(ComposeUpdate('server', (), self.state), Packages('server', source, self.public))
        target = self.state / 'copy'
        with self.assertRaisesRegex(UpdateError, 'update_package_not_downloaded'):
            ops.install_input(self.digest, target)
        prepared = self.state / ('prepared-' + self.digest)
        prepared.mkdir()
        (prepared / 'server.tar.gz').write_bytes(self.contents)
        (prepared / CATALOG_NAME).write_bytes(self.catalog('server', self.digest))
        catalog = verify_catalog((prepared / CATALOG_NAME).read_bytes(), self.public)
        receipt = {'sha256': self.digest, 'stamp': package_stamp(prepared / 'server.tar.gz'),
                   'catalog_stamp': package_stamp(prepared / CATALOG_NAME), 'expires_at': catalog.data['expires_at']}
        ops.receipt.write_bytes(canonical(receipt))
        self.assertEqual(ops.status()['prepared_sha256'], self.digest)
        self.assertEqual(ops.install_input(self.digest, target)['sha256'], self.digest)
        receipt['expires_at'] = int(time.time())
        ops.receipt.write_bytes(canonical(receipt))
        self.assertIsNone(ops.status()['prepared_sha256'])
        with self.assertRaisesRegex(UpdateError, 'update_package_not_downloaded'):
            ops.install_input(self.digest, target)
        receipt['expires_at'] = catalog.data['expires_at']
        ops.receipt.write_bytes(canonical(receipt))
        (source / CATALOG_NAME).write_bytes(self.catalog('server', '1' * 64))
        self.assertIsNone(ops.status()['prepared_sha256'])
        with self.assertRaisesRegex(UpdateError, 'update_package_changed'):
            ops.install_input(self.digest, target)
        (source / CATALOG_NAME).write_bytes(self.catalog('server', self.digest))
        (prepared / 'server.tar.gz').write_bytes(b'x' * len(self.contents))
        self.assertIsNone(ops.status()['prepared_sha256'])
        with self.assertRaisesRegex(UpdateError, 'update_package_not_downloaded'):
            ops.install_input(self.digest, target)

    def test_capabilities_and_initial_version_match_the_running_container(self):
        controller = ComposeUpdate('server', (), self.state)
        packages = Packages('server', self.root / 'unavailable', self.public)
        operations = Operations(controller, packages)
        self.assertFalse(controller.version.exists())
        with patch.object(controller, 'run_compose', return_value=b'1.2.0\n') as command:
            status = operations.status()
            self.assertEqual(status['installed'], '1.2.0')
            self.assertFalse(status['managed'])
            self.assertFalse(status['separate_operations'])
            self.assertEqual(controller.version.read_text(), '1.2.0')
            self.assertEqual(operations.status()['installed'], '1.2.0')
        command.assert_called_once()
        self.assertEqual(command.call_args.args[:3], ('exec', '-T', 'api'))
        self.assertEqual(command.call_args.args[-2:], ('/opt/modulinkr/update-versions/server',
                                                       '/var/lib/modulinkr/server-version'))


class ComposeTransactionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.previous = 'sha256:' + '2' * 64
        self.next_image = 'sha256:' + '3' * 64
        self.control = self.root / 'backup-control'
        self.enterContext(patch.multiple(update_install, BACKUP_CONTROL=self.control,
                                         protected_directory=lambda path: self.assertEqual(path, self.root)))

    def controller(self, component, services):
        operation = ComposeUpdate(component, (), self.root)
        tag = f'modulinkr/{component}:local'
        replacement = patch.multiple(operation, live=Mock(return_value=(tag, self.previous, services)),
                                     check_server_runtime=Mock(),
                                     build=Mock(return_value=self.next_image), run=Mock(), up=Mock(), verify=Mock(),
                                     active_version=Mock(side_effect=lambda: '1.2.3' if operation.up.called else '1.2.2'))
        self.enterContext(replacement)
        return operation, tag

    def server_with_backup_runner(self, *, existing=True, capture_enrolled=None):
        operation, tag = self.controller('server', ['entry', 'database', 'api', 'consumer'])
        control = self.control
        server = self.root / 'opt/modulinkr'
        runner = server / compose_update.BACKUP_RUNNER_MEMBER
        capture = server / update_install.SERVER_BACKUP_CAPTURE
        ssh = self.root / 'managed-sshd.conf'
        runner.parent.mkdir(parents=True)
        old, new = b'# Motor anterior\n', b'# Motor candidato\n'
        if existing:
            runner.write_bytes(old)
            runner.chmod(0o640)
        if capture_enrolled:
            capture.write_bytes(b'print(1)\n')
            capture.chmod(0o755)
            ssh.write_bytes(b'# Acceso restringido\n')
            ssh.chmod(0o644)

        def verify_directory(path, *, create=False):
            self.assertTrue(path.is_relative_to(self.root))
            if create:
                path.mkdir(exist_ok=True, parents=True)
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise UpdateError('update_runtime_directory_untrusted')

        def verify_target(path, *, create_parent=False):
            self.assertIn(path, (runner, capture, ssh))
            verify_directory(path.parent, create=create_parent)
            if path.is_symlink():
                raise UpdateError('update_runtime_file_untrusted')
            return path

        def stage_runner(_source, _package, _base, stage):
            candidate = stage / 'runtime' / compose_update.BACKUP_RUNNER_MEMBER
            candidate.parent.mkdir(parents=True)
            candidate.write_bytes(new)
            if capture_enrolled is not None:
                (stage / capture.name).write_bytes(b'print(2)\n')
            return self.next_image

        self.enterContext(patch.multiple(compose_update, BACKUP_RUNNER=runner, BACKUP_CAPTURE=capture,
                                         safe_target=verify_target))
        if capture_enrolled is not None:
            self.enterContext(patch.multiple(update_install, ROOT=server, SERVER_BACKUP_SSH=ssh,
                                             safe_target=verify_target, run=Mock()))
        self.enterContext(patch.multiple(operation, backup_database=Mock(), stop_dependents=Mock(), migrate=Mock()))
        operation.build.side_effect = stage_runner
        return operation, tag, runner, control, old, new

    def test_server_publishes_the_host_runner_after_verifying_services(self):
        operation, _, runner, _, old, new = self.server_with_backup_runner()
        original_finish = operation.finish

        def verify(*_):
            self.assertEqual(runner.read_bytes(), old)
            journal = json.loads(operation.journal.read_bytes())
            self.assertEqual(journal['backup_runner']['candidate']['sha256'], hashlib.sha256(new).hexdigest())
            self.assertEqual(journal['backup_runner']['previous']['sha256'], hashlib.sha256(old).hexdigest())
            self.assertEqual(stat.S_IMODE(operation.journal.stat().st_mode), 0o600)
            self.assertFalse(operation.version.exists())

        def finish(version):
            self.assertEqual(runner.read_bytes(), new)
            self.assertEqual(stat.S_IMODE(runner.stat().st_mode), 0o644)
            original_finish(version)

        operation.verify.side_effect = verify
        with patch.object(operation, 'finish', side_effect=finish):
            operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(operation.version.read_text(), '1.2.3')
        self.assertFalse(operation.journal.exists())

    def test_server_recovery_publishes_the_journaled_runner_after_rechecking_services(self):
        operation, tag, runner, _, old, new = self.server_with_backup_runner()
        original_write = compose_update.write_bytes

        def interrupt(path, content, mode=0o600):
            if path == runner:
                raise OSError('interrupted')
            original_write(path, content, mode)

        with patch.object(compose_update, 'write_bytes', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), old)
        self.assertTrue(operation.journal.exists())
        self.assertFalse(operation.version.exists())
        operation.verify.reset_mock()
        self.assertEqual(operation.recover(), 'completed')
        operation.verify.assert_called_once_with(tag, self.next_image, ['entry', 'database', 'api', 'consumer'])
        self.assertEqual(runner.read_bytes(), new)
        self.assertEqual(operation.version.read_text(), '1.2.3')
        self.assertFalse(operation.journal.exists())

    def test_server_update_does_not_enroll_capture_access(self):
        operation, _, runner, _, _, new = self.server_with_backup_runner(capture_enrolled=False)
        capture = compose_update.BACKUP_CAPTURE

        def verify(*_):
            self.assertNotIn('backup_capture', json.loads(operation.journal.read_bytes()))

        operation.verify.side_effect = verify
        operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), new)
        self.assertFalse(capture.exists())
        update_install.run.assert_not_called()

    def test_server_recovers_enrolled_capture_from_the_same_journal_after_partial_publication(self):
        operation, _, runner, _, _, new = self.server_with_backup_runner(capture_enrolled=True)
        capture = compose_update.BACKUP_CAPTURE
        original_write = compose_update.write_bytes

        def interrupt(path, content, mode=0o600):
            if path == capture:
                raise OSError('interrupted')
            original_write(path, content, mode)

        with patch.object(compose_update, 'write_bytes', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), new)
        self.assertEqual(capture.read_bytes(), b'print(1)\n')
        journal = json.loads(operation.journal.read_bytes())
        self.assertEqual(journal['backup_capture']['candidate']['mode'], 0o755)
        self.assertEqual(journal['backup_capture']['previous']['sha256'], hashlib.sha256(b'print(1)\n').hexdigest())
        self.assertIn('backup_runner', journal)
        self.assertFalse(operation.version.exists())
        update_install.run.assert_called_once()

        self.assertEqual(operation.recover(), 'completed')
        self.assertEqual(capture.read_bytes(), b'print(2)\n')
        self.assertEqual(stat.S_IMODE(capture.stat().st_mode), 0o755)
        self.assertEqual(runner.read_bytes(), new)
        self.assertEqual(operation.version.read_text(), '1.2.3')
        self.assertFalse(operation.journal.exists())

    def test_server_rollback_restores_both_enrolled_backup_files(self):
        operation, _, runner, _, old, new = self.server_with_backup_runner(capture_enrolled=True)
        capture = compose_update.BACKUP_CAPTURE
        with patch.object(operation, 'finish', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), new)
        self.assertEqual(capture.read_bytes(), b'print(2)\n')
        operation.verify.side_effect = UpdateError('update_health_check_failed')
        with patch.object(compose_update, 'write_bytes', wraps=compose_update.write_bytes) as write:
            self.assertEqual(operation.recover(), 'recovery_required')
        restored = [request.args[0] for request in write.call_args_list if request.args[0] in (runner, capture)]
        self.assertEqual(restored, [capture, runner])
        self.assertEqual(capture.read_bytes(), b'print(1)\n')
        self.assertEqual(stat.S_IMODE(capture.stat().st_mode), 0o755)
        self.assertEqual(runner.read_bytes(), old)
        self.assertEqual(stat.S_IMODE(runner.stat().st_mode), 0o640)

    def test_server_failed_health_check_does_not_publish_candidate_runner(self):
        operation, _, runner, _, old, _ = self.server_with_backup_runner()
        operation.verify.side_effect = UpdateError('update_health_check_failed')
        with self.assertRaisesRegex(UpdateError, 'update_health_check_failed'):
            operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(operation.recover(), 'recovery_required')
        self.assertEqual(runner.read_bytes(), old)

    def test_server_rollback_after_runner_publication_restores_previous_content_and_mode(self):
        operation, _, runner, _, old, new = self.server_with_backup_runner()
        with patch.object(operation, 'finish', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), new)
        operation.verify.side_effect = UpdateError('update_health_check_failed')
        self.assertEqual(operation.recover(), 'recovery_required')
        self.assertEqual(runner.read_bytes(), old)
        self.assertEqual(stat.S_IMODE(runner.stat().st_mode), 0o640)

    def test_server_recovery_cannot_publish_candidate_after_starting_runner_rollback(self):
        operation, _, runner, _, old, new = self.server_with_backup_runner()
        with patch.object(operation, 'finish', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), new)
        operation.verify.side_effect = UpdateError('update_health_check_failed')
        original_write = compose_update.write_bytes

        def interrupt(path, content, mode=0o600):
            if path == runner:
                raise OSError('interrupted')
            original_write(path, content, mode)

        with patch.object(compose_update, 'write_bytes', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.recover()
        self.assertTrue(json.loads(operation.journal.read_bytes())['backup_runner_rollback'])
        self.assertEqual(runner.read_bytes(), new)
        operation.verify.reset_mock(side_effect=True)
        self.assertEqual(operation.recover(), 'recovery_required')
        operation.verify.assert_not_called()
        self.assertEqual(runner.read_bytes(), old)

    def test_server_rollback_removes_candidate_runner_for_previous_installation_without_one(self):
        operation, _, runner, _, _, new = self.server_with_backup_runner(existing=False)
        with patch.object(operation, 'finish', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), new)
        operation.verify.side_effect = UpdateError('update_health_check_failed')
        self.assertEqual(operation.recover(), 'recovery_required')
        self.assertFalse(runner.exists())

    def test_server_runner_lock_rejects_active_or_interrupted_backup_operations(self):
        operation, _, runner, control, old, _ = self.server_with_backup_runner()
        control.mkdir(mode=0o700)
        archive = self.root / 'signed-server-package'
        with (control / 'lock').open('xb') as lock:
            (control / 'lock').chmod(0o600)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(UpdateError, 'update_operation_busy'):
                operation.install_verified(archive, {'version': '1.2.3'}, Mock())
        (control / 'resume.json').write_bytes(b'{}')
        with self.assertRaisesRegex(UpdateError, 'update_operation_busy'):
            operation.install_verified(archive, {'version': '1.2.3'}, Mock())
        self.assertEqual(runner.read_bytes(), old)
        operation.backup_database.assert_not_called()
        operation.run.assert_not_called()
        self.assertFalse(operation.journal.exists())

    def test_server_update_without_runner_also_honors_the_backup_lock(self):
        operation, _ = self.controller('server', ['entry', 'database', 'api', 'consumer'])
        self.control.mkdir(mode=0o700)
        (self.control / 'resume.json').write_bytes(b'{}')
        archive = self.root / 'signed-server-package'
        with patch.object(operation, 'backup_database') as backup_database:
            with self.assertRaisesRegex(UpdateError, 'update_operation_busy'):
                operation.install_verified(archive, {'version': '1.2.3'}, Mock())
        backup_database.assert_not_called()
        operation.run.assert_not_called()
        self.assertFalse(operation.journal.exists())

    def test_server_runner_update_rejects_symbolic_link(self):
        operation, _, runner, _, old, _ = self.server_with_backup_runner()
        target = self.root / 'not-a-runner'
        runner.rename(target)
        runner.symlink_to(target)
        with self.assertRaisesRegex(UpdateError, 'update_runtime_file_untrusted'):
            operation.install_verified(self.root / 'signed-server-package', {'version': '1.2.3'}, Mock())
        self.assertTrue(runner.is_symlink())
        self.assertEqual(target.read_bytes(), old)
        operation.run.assert_not_called()

    def test_gateway_space_includes_the_writable_layer_and_preserves_the_previous_image(self):
        operation, _ = self.controller('gateway', ['gateway'])
        database = self.root / 'modulinkr_buffer.db'
        mounts = [{'Type': 'volume', 'Destination': '/var/lib/modulinkr-data', 'Source': str(self.root.resolve())}]
        operation.run.side_effect = [canonical(mounts), str(self.root).encode(), canonical(mounts)]
        package = {'size': 100, 'unpacked_size': 300, 'file_count': 4}
        with (patch.object(operation, 'run_compose', return_value=b'a' * 64),
              patch.object(compose_update, 'reading_reserve', return_value=80) as reserve,
              patch.object(update_space, 'volume_at', return_value=(1, '/var', 1179, 1))):
            with self.assertRaises(update_space.SpaceRequired) as caught:
                operation.check_gateway_space(package, download=self.root)
            self.assertEqual(caught.exception.space, {'volume': '/var', 'missing_bytes': 1})
            operation.check_gateway_space(package, activating=True)
            reserve.assert_called_with(database.resolve())
            operation.up.assert_not_called()

    def test_gateway_marks_installation_after_the_new_image_and_viewer_pass_checks(self):
        services = ['gateway', 'communications', 'bacnet']
        operation, tag = self.controller('gateway', services)
        progress = Mock()
        operation.install_verified(self.root / 'package', {'version': '1.2.3'}, progress)
        operation.up.assert_called_once_with(services)
        operation.verify.assert_called_once_with(tag, self.next_image, services)
        self.assertEqual(operation.version.read_text(), '1.2.3')
        self.assertFalse(operation.journal.exists())

    def test_gateway_restores_the_previous_image_when_the_viewer_did_not_start(self):
        services = ['gateway', 'communications']
        operation, tag = self.controller('gateway', services)
        operation.verify.side_effect = [UpdateError('update_health_check_failed'),
                                        UpdateError('update_health_check_failed'), None]
        with self.assertRaisesRegex(UpdateError, 'update_health_check_failed'):
            operation.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
        self.assertFalse(operation.version.exists())
        self.assertEqual(operation.recover(), 'rolled_back')
        operation.run.assert_called_with(['docker', 'image', 'tag', self.previous, tag])
        operation.verify.assert_called_with(tag, self.previous, services, viewer_build=False)
        self.assertEqual(operation.up.call_count, 2)
        self.assertEqual(operation.version.read_text(), '1.2.2')

    def test_signed_blueprint_adds_service_and_recovers_previous_layout(self):
        services = ['gateway', 'communications']
        operation, tag = self.controller('gateway', services)
        base = self.root / 'compose.yml'
        custom = self.root / 'custom.yml'
        original_overlay = self.root / 'compose.updates.yml'
        operation.compose = ('--project-directory', str(self.root), '--file', str(base),
                             '--file', str(custom), '--file', str(original_overlay))
        baseline = operation.compose

        def build(source, package, image, staging):
            layout = staging / 'compose'
            layout.mkdir()
            (layout / 'compose.yml').write_text('new manifest')
            (layout / 'compose.updates.yml').write_text('socket override')
            return self.next_image

        operation.build.side_effect = build
        operation.run.return_value = b'gateway\ncommunications\nbacnet\n'
        operation.verify.side_effect = [UpdateError('update_health_check_failed'), None]
        with self.assertRaisesRegex(UpdateError, 'update_health_check_failed'):
            operation.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
        identifier = operation.current_blueprint()
        self.assertIsNotNone(identifier)
        self.assertIn(str(custom), operation.compose_arguments(identifier))
        self.assertNotIn(str(base), operation.compose_arguments(identifier))
        self.assertEqual(operation.up.call_args.args[0], ['gateway', 'communications', 'bacnet'])
        self.assertEqual(operation.recover(), 'rolled_back')
        self.assertIsNone(operation.current_blueprint())
        self.assertEqual(operation.compose_arguments(None), baseline)
        self.assertEqual(operation.verify.call_args, call(tag, self.previous, services, viewer_build=False))

    def test_initial_version_blocks_reinstall_and_rollback_without_interrupting_services(self):
        operation, _ = self.controller('gateway', ['gateway', 'communications'])
        self.assertFalse(operation.version.exists())
        for older in ('1.2.1', '1.2.2'):
            with self.assertRaisesRegex(UpdateError, 'update_package_older'):
                operation.apply(self.root / 'package', {'version': older}, Mock())
        operation.build.assert_not_called()
        operation.up.assert_not_called()
        operation.run.assert_not_called()

    def test_server_stops_dependent_services_if_a_migration_could_have_started(self):
        operation, tag = self.controller('server', ['entry', 'database', 'api', 'consumer'])
        with patch.multiple(operation, backup_database=Mock(), run_compose=Mock(),
                            migrate=Mock(side_effect=subprocess.CalledProcessError(1, 'migrate'))):
            with self.assertRaises(subprocess.CalledProcessError):
                operation.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
            self.assertEqual(operation.recover(), 'recovery_required')
            operation.backup_database.assert_called_once()
            operation.run.assert_called_with(['docker', 'image', 'tag', self.previous, tag])
            self.assertEqual(operation.run_compose.call_args_list,
                             [call('stop', 'api', 'consumer'), call('stop', 'api', 'consumer')])
            self.assertTrue(operation.journal.is_file())
            self.assertFalse(operation.version.exists())
            operation.up.assert_not_called()

    def test_signed_server_blueprint_starts_the_certificate_worker_on_an_existing_installation(self):
        services = ['entry', 'database', 'api', 'consumer']
        operation, tag = self.controller('server', services)
        operation.compose = ('--project-directory', str(self.root), '--file', str(self.root / 'compose.yml'))
        operation.run.return_value = b'entry\ndatabase\napi\nconsumer\ntls-renewal\nmonitor\nexternal-mqtt\nexternal-mcp\nmcp-registration\nquery-access\n'

        def build(source, package, image, staging):
            layout = staging / 'compose'
            layout.mkdir()
            (layout / 'compose.yml').write_text('manifest with certificate worker')
            (layout / 'compose.updates.yml').write_text('socket override')
            return self.next_image

        operation.build.side_effect = build
        with patch.multiple(operation, backup_database=Mock(), migrate=Mock()):
            operation.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
        operation.check_server_runtime.assert_called_once_with()
        expected = [*services, 'monitor', 'external-mqtt', 'external-mcp', 'mcp-registration', 'query-access', 'tls-renewal']
        operation.up.assert_called_once_with(expected)
        operation.verify.assert_called_once_with(tag, self.next_image, expected)
        self.assertIsNotNone(operation.current_blueprint())
        self.assertFalse(operation.journal.exists())

    def test_invalid_backup_never_changes_the_running_server(self):
        services = ['entry', 'database', 'api', 'consumer']
        operation, _ = self.controller('server', services)
        backup = operation.state / 'postgres-before-update.dump'
        backup.write_bytes(b'previous valid dump')

        def compose(*command, **options):
            if 'pg_dump' in command:
                options['stdout'].write(b'invalid dump')
            elif 'pg_restore' in command:
                self.assertEqual(options['stdin'].read(), b'invalid dump')
                raise subprocess.CalledProcessError(1, command)
            else:
                self.fail(f'Unexpected downtime action: {command}')

        with patch.object(operation, 'run_compose', side_effect=compose) as commands:
            with self.assertRaises(subprocess.CalledProcessError):
                operation.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
        self.assertIn('pg_dump', commands.call_args_list[0].args)
        self.assertIn('pg_restore', commands.call_args_list[1].args)
        operation.build.assert_called_once()
        operation.run.assert_not_called()
        operation.up.assert_not_called()
        self.assertFalse(operation.journal.exists())
        self.assertEqual(backup.read_bytes(), b'previous valid dump')

    def test_server_builds_and_verifies_backup_before_pausing_services(self):
        services = ['entry', 'database', 'api', 'consumer']
        operation, _ = self.controller('server', services)
        events = []

        def build(*args):
            events.append('image')
            return self.next_image

        def compose(*command, **options):
            if 'pg_dump' in command:
                events.append('dump')
                options['stdout'].write(b'valid dump')
            elif 'pg_restore' in command:
                events.append('validate')
                self.assertEqual(options['stdin'].read(), b'valid dump')
            elif command[0] == 'stop':
                events.append('pause')
                self.assertEqual(command, ('stop', 'api', 'consumer'))
            else:
                events.append('migrate')

        operation.build.side_effect = build
        operation.run.side_effect = lambda *args: events.append('tag')
        operation.up.side_effect = lambda *args: events.append('start')
        operation.verify.side_effect = lambda *args: events.append('health')
        with patch.object(operation, 'run_compose', side_effect=compose):
            operation.install_verified(self.root / 'package', {'version': '1.2.3'}, Mock())
        self.assertEqual(events, ['image', 'dump', 'validate', 'tag', 'tag', 'pause', 'migrate', 'start', 'health'])
        self.assertEqual((operation.state / 'postgres-before-update.dump').read_bytes(), b'valid dump')
        self.assertEqual(operation.version.read_text(), '1.2.3')

    def test_rollback_does_not_recreate_services_still_running_the_previous_image(self):
        services = ['gateway', 'communications']
        operation, tag = self.controller('gateway', services)
        operation.journal.write_bytes(canonical({'tag': tag, 'image': self.previous, 'services': services,
                                                 'migration_started': False, 'previous_version': '1.2.2',
                                                 'replacement': self.next_image}))
        self.assertEqual(operation.recover(), 'rolled_back')
        operation.verify.assert_called_once_with(tag, self.previous, services, viewer_build=False)
        operation.up.assert_not_called()
        self.assertEqual(operation.version.read_text(), '1.2.2')

    def test_recovery_rechecks_new_image_before_finalizing_a_verified_installation(self):
        services = ['gateway', 'communications']
        operation, tag = self.controller('gateway', services)
        operated = {'tag': tag, 'image': self.previous, 'services': services, 'migration_started': False,
                    'previous_version': '1.2.2', 'replacement': self.next_image, 'installed': '1.2.3'}
        operation.journal.write_bytes(canonical(operated))
        operation.active_version.return_value = '1.2.3'
        operation.active_version.side_effect = None
        self.assertEqual(operation.recover(), 'completed')
        operation.verify.assert_called_once_with(tag, self.next_image, services)
        operation.up.assert_not_called()
        self.assertEqual(operation.version.read_text(), '1.2.3')
        operation.active_version.return_value = '1.2.2'
        operation.journal.write_bytes(canonical(operated))
        self.assertEqual(operation.recover(), 'rolled_back')
        operation.verify.assert_called_with(tag, self.previous, services, viewer_build=False)
        self.assertEqual(operation.version.read_text(), '1.2.2')
