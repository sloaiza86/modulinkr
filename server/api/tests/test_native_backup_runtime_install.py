"""Comprueba la actualización nativa con el journal del instalador existente."""
from pathlib import Path
from tempfile import TemporaryDirectory
import fcntl
import hashlib
import io
from contextlib import redirect_stderr
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'gateway/service'))

import update_install

from api import install_native_update as native_update


class NativeBackupRuntimeInstallTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.root = Path(directory) / 'runtime'
        state = Path(directory) / 'state'
        state.mkdir()
        self.root.mkdir()
        self.enterContext(patch.object(update_install, 'ROOT', self.root))
        self.enterContext(patch.object(update_install, 'STATE', state))
        self.enterContext(patch.object(update_install, 'protected_directory', lambda path, **_: path))
        self.enterContext(patch.object(update_install, 'version', return_value='2.7.0'))
        self.migration_members = tuple(f'db/migrations/{name}' for name in
                                       (native_update.HISTORY_MIGRATION, native_update.REPLACEMENT_RECEIPT_MIGRATION,
                                        native_update.AVAILABILITY_MIGRATION, native_update.HEALTH_MIGRATION,
                                        native_update.ACTIVATION_MIGRATION))
        self.enterContext(patch.object(native_update, 'TARGETS',
                                      frozenset({'api/app.py', 'server-backup/backup_restore.py',
                                                 *self.migration_members})))
        self.check = self.enterContext(patch.object(update_install, 'healthy'))
        self.commands = self.enterContext(patch.object(update_install, 'systemctl'))
        self.transaction = update_install.Transaction('server')
        self.digest = 'f' * 64

        application = self.root / 'api/app.py'
        application.parent.mkdir()
        application.write_text('before\n')
        self.package = Path(directory) / 'package'
        files = {'api/app.py': 'after\n', 'server-backup/backup_restore.py': 'helper\n',
                 **dict.fromkeys(self.migration_members, 'BEGIN; COMMIT;\n')}
        for entry, value in files.items():
            path = self.package / entry
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)
        self.enterContext(patch.object(native_update, 'local_package', return_value=self.package))
        self.migration_patch = patch.object(native_update, 'apply_migration')
        self.migration_patch.start()
        self.addCleanup(self.migration_patch.stop)

        def simulated_files(names, units):
            for relative in names:
                path = self.root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                yield relative, path
            for unit in units:
                yield 'systemd/' + unit, self.root / unit

        self.enterContext(patch.object(update_install.Transaction, 'file_targets', staticmethod(simulated_files)))

    def install(self):
        native_update.install(update_install, self.package, self.digest, self.transaction,
                              (native_update.API, native_update.ALARMS, native_update.CONSUMER))

    def test_copies_reviewed_helper_preserves_catalog_and_allows_one_rollback(self):
        self.install()
        self.assertEqual((self.root / 'api/app.py').read_text(), 'after\n')
        self.assertEqual((self.root / 'server-backup/backup_restore.py').read_text(), 'helper\n')
        for member in self.migration_members:
            self.assertTrue((self.root / member).exists())
        self.assertFalse((self.root / 'update-versions/server').exists())
        self.assertFalse(self.transaction.directory.exists())
        self.assertTrue(native_update.rollback_reference(update_install, self.digest).exists())
        self.install()
        self.assertEqual(self.check.call_count, 1)
        native_update.rollback(update_install, self.digest, self.transaction)
        self.assertEqual((self.root / 'api/app.py').read_text(), 'before\n')
        self.assertFalse((self.root / 'server-backup/backup_restore.py').exists())
        for member in self.migration_members:
            self.assertFalse((self.root / member).exists())
        self.assertFalse(self.transaction.directory.exists())

    def test_certificate_worker_uses_the_installed_helper_and_can_recover_it(self):
        helper = self.root / native_update.RENEWAL
        helper.parent.mkdir()
        helper.write_text('before')
        (self.package / 'renew_certificate.py').write_text('after')
        with patch.object(native_update, 'TARGETS', native_update.TARGETS | {native_update.RENEWAL}):
            self.install()
            self.assertEqual(helper.read_text(), 'after')
            self.assertFalse((self.root / 'renew_certificate.py').exists())
            native_update.rollback(update_install, self.digest, self.transaction)
            self.assertEqual(helper.read_text(), 'before')

    def test_failed_readiness_restores_application_and_removes_new_helper(self):
        self.check.side_effect = [update_install.UpdateError('update_server_health_check_failed'), None]
        with self.assertRaisesRegex(update_install.UpdateError, 'update_server_health_check_failed'):
            self.install()
        self.assertEqual((self.root / 'api/app.py').read_text(), 'before\n')
        self.assertFalse((self.root / 'server-backup/backup_restore.py').exists())
        self.assertFalse((update_install.STATE / update_install.DATABASE_REVIEW).exists())
        self.commands.assert_any_call('start', native_update.API, native_update.ALARMS, native_update.CONSUMER)

    def test_service_units_are_reloaded_and_restored_in_the_systemd_directory(self):
        units = (native_update.API, native_update.ALARMS)
        (self.package / 'systemd').mkdir()
        for unit in units:
            (self.root / unit).write_text('before')
            (self.package / 'systemd' / unit).write_text('after')
        with patch.object(native_update, 'TARGETS', native_update.TARGETS | {'systemd/' + unit for unit in units}):
            self.install()
            for unit in units:
                self.assertEqual((self.root / unit).read_text(), 'after')
            self.commands.assert_any_call('daemon-reload')
            native_update.rollback(update_install, self.digest, self.transaction)
        for unit in units:
            self.assertEqual((self.root / unit).read_text(), 'before')

    def test_local_refresh_restores_the_enrolled_capture_on_rollback(self):
        member = update_install.SERVER_BACKUP_CAPTURE
        new = self.package / member
        new.write_bytes(b'def check_ssh_configuration():\n    pass\n')
        previous = self.root / member
        previous.parent.mkdir()
        previous.write_bytes(b'# previous executable\n')
        previous.chmod(0o755)
        config = self.root / 'ssh.conf'
        config.write_bytes(b'current restriction\n')
        config.chmod(0o644)
        with (patch.object(update_install, 'SERVER_BACKUP_SSH', config),
              patch.object(update_install, 'safe_target', side_effect=lambda path: path)):
            self.install()
            self.assertEqual(previous.read_bytes(), new.read_bytes())
            self.assertEqual(previous.stat().st_mode & 0o777, 0o755)
            native_update.rollback(update_install, self.digest, self.transaction)
        self.assertEqual(previous.read_bytes(), b'# previous executable\n')
        self.assertEqual(previous.stat().st_mode & 0o777, 0o755)
        self.assertEqual(config.read_bytes(), b'current restriction\n')

    def test_entry_checks_backup_lock_before_install_rollback_or_recovery(self):
        control = self.root / 'backup-control'
        control.mkdir(mode=0o700)
        with (patch.object(update_install, 'BACKUP_CONTROL', control),
              patch.object(update_install, 'safe_target', side_effect=lambda path: path),
              patch.object(native_update, 'load_updater', return_value=update_install),
              patch.object(native_update, 'os') as operating_system,
              patch.object(native_update, 'check_runtime') as check_runtime,
              patch.object(native_update, 'install') as install,
              patch.object(native_update, 'rollback') as rollback,
              patch.object(native_update, 'recover') as recover,
              (control / 'lock').open('xb') as lock):
            operating_system.geteuid.return_value = 0
            (control / 'lock').chmod(0o600)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for args in (('--package', str(self.package)), ('--rollback',), ('--recover',)):
                with self.subTest(args=args):
                    argv = ['install_native_update.py', '--sha256', self.digest, *args]
                    with patch.object(native_update.sys, 'argv', argv), redirect_stderr(io.StringIO()) as stderr:
                        with self.assertRaises(SystemExit) as exited:
                            native_update.main()
                    self.assertEqual(exited.exception.code, 1)
                    self.assertIn('update_operation_busy', stderr.getvalue())
            for call in (check_runtime, install, rollback, recover):
                call.assert_not_called()
            fcntl.flock(lock, fcntl.LOCK_UN)
            argv = ['install_native_update.py', '--sha256', self.digest, '--package', str(self.package)]
            with patch.object(native_update.sys, 'argv', argv):
                native_update.main()
            check_runtime.assert_called_once()
            install.assert_called_once()

    def test_migration_uses_only_the_packaged_scope_and_the_original_peer_role(self):
        self.migration_patch.stop()
        with TemporaryDirectory() as area:
            root = Path(area)
            source = root / 'db/migrations'
            source.mkdir(parents=True)
            for migration in native_update.MIGRATIONS:
                (source / migration).write_text('BEGIN; COMMIT;')
            digest = hashlib.sha256((source / native_update.MIGRATIONS[0]).read_bytes()).hexdigest()
            with (patch.object(update_install, 'database_name', return_value='modulinkr'),
                  patch.object(update_install, 'safe_target'),
                  patch.object(update_install, 'run') as run,
                  patch.object(update_install, 'backup_database') as backup,
                  patch.object(native_update, 'sql', side_effect=['t', digest, *([''] * (len(native_update.MIGRATIONS) - 1)), 't']) as query):
                native_update.apply_migration(update_install, root, transaction=self.transaction, digest=self.digest)
            backup.assert_called_once_with(self.transaction, self.digest, 'modulinkr')
            self.assertEqual(sorted(p.name for p in (root / 'migration').iterdir()), list(native_update.MIGRATIONS))
            self.assertEqual(query.call_args_list[-1].args[1], 'modulinkr-api')
            self.assertEqual(run.call_args.args[-2:], ('--dir', str(root / 'migration')))

    def test_rollback_after_replacing_health_index_does_not_start_the_old_consumer(self):
        def migrate(updater, staging, *, transaction, digest):
            self.commands.assert_called_with('stop', native_update.API, native_update.ALARMS, native_update.CONSUMER)
            (transaction.directory / 'database-backup').write_text('database.dump')

        with patch.object(native_update, 'apply_migration', side_effect=migrate):
            self.install()
        self.commands.reset_mock()
        with self.assertRaisesRegex(ValueError, 'native_update_database_review_required'):
            native_update.rollback(update_install, self.digest, self.transaction)
        self.assertEqual((update_install.STATE / update_install.DATABASE_REVIEW).read_text(), 'database.dump')
        self.commands.assert_called_once_with('stop', native_update.API, native_update.ALARMS, native_update.CONSUMER)
