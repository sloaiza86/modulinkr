"""Pruebas de recuperación de una actualización interrumpida en Compose."""

from pathlib import Path
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'deploy/server'))
import recover_update as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.controller = Mock(state=self.state, journal=self.state / 'transaction.json', docker='docker')
        self.operation = recovery.Recovery(self.controller)
        self.enterContext(patch.object(recovery, 'safe_target', side_effect=lambda path: path))
        self.services = list(recovery.SERVICES['server'][:-1])
        self.record = dict(tag='modulinkr/server:local', image='sha256:' + 'a' * 64, replacement='sha256:' + 'b' * 64,
                           migration_started=True, previous_version='0.64.1', services=self.services,
                           previous_services=self.services, blueprint='d' * 64, previous_blueprint=None,
                           backup_runner_rollback=True, backup_runner={'previous': None})
        self.status = dict(action='install', component='server', phase='recovery_required', sha256='e' * 64)
        self.save()
        self.configuration = self.enterContext(patch.object(self.operation, 'configuration', return_value='1' * 64))
        self.running = set(recovery.BASE)
        self.enterContext(patch.object(self.operation, 'layout', side_effect=lambda: self.running.copy()))
        self.data = dict(schema='c' * 64, backup='b' * 64, migrations=21)
        self.enterContext(patch.object(self.operation, 'database', side_effect=lambda: self.data.copy()))
        self.controller.run_compose.side_effect = lambda *a, **kw: self.running.update(self.services)
        self.controller.stop_dependents.side_effect = lambda *a: self.running.intersection_update(recovery.BASE)

    def save(self):
        recovery.write_bytes(self.controller.journal, recovery.canonical(self.record))
        recovery.write_bytes(self.operation.status, recovery.canonical(self.status))

    def test_diagnosis_is_read_only_and_repetition_never_restarts(self):
        before = {p: p.read_bytes() for p in self.state.iterdir()}
        token = self.operation.run(None)['confirmation']
        self.assertEqual(before, {p: p.read_bytes() for p in self.state.iterdir()})
        self.controller.run_compose.assert_not_called()
        self.assertEqual(self.operation.run(token)['result'], 'recovered')
        self.assertFalse(self.controller.journal.exists())
        self.assertEqual(self.operation.run(token)['result'], 'already_recovered')
        self.controller.run_compose.assert_called_once()
        self.assertNotIn('database', self.controller.run_compose.call_args.args)
        self.assertNotIn('entry', self.controller.run_compose.call_args.args)
        self.controller.migrate.assert_not_called()
        self.assertEqual(recovery.read_record(self.operation.status)['phase'], 'rolled_back')
        with self.assertRaises(recovery.UpdateError):
            self.operation.run('f' * 64)

    def test_different_backup_invalidates_confirmation(self):
        token = self.operation.run(None)['confirmation']
        self.data['backup'] = '0' * 64
        with self.assertRaisesRegex(recovery.UpdateError, 'confirmation_changed'):
            self.operation.run(token)
        self.controller.run_compose.assert_not_called()
        self.assertTrue(self.controller.journal.is_file())

    def test_unconfirmed_or_inconsistent_transactions(self):
        for change in (dict(migration_started=False), dict(installed='0.65.0'), dict(image=self.record['replacement']),
                       dict(previous_version=None), dict(previous_services=['api']), dict(backup_runner_rollback=False),
                       dict(tag='modulinkr/gateway:local'), dict(previous_blueprint='../other')):
            with self.subTest(change=change), self.assertRaises(recovery.UpdateError):
                recovery.validate(dict(self.record, **change))
        self.status['phase'] = 'checking_boot'
        self.save()
        with self.assertRaises(recovery.UpdateError):
            self.operation.run(None)
        self.controller.run_compose.assert_not_called()

    def test_interruption_at_boot_is_retryable(self):
        token = self.operation.run(None)['confirmation']
        self.controller.verify.side_effect = [subprocess.TimeoutExpired('compose', 10), None]
        with self.assertRaises(subprocess.TimeoutExpired):
            self.operation.run(token)
        self.assertEqual(self.running, recovery.BASE)
        self.assertEqual(recovery.read_record(self.controller.journal), self.record)
        self.assertEqual(self.operation.run(token)['result'], 'recovered')

    def test_changed_schema_after_health_check_stops_dependents(self):
        token = self.operation.run(None)['confirmation']
        self.controller.verify.side_effect = lambda *a: self.data.update(schema='0' * 64)
        with self.assertRaises(recovery.UpdateError):
            self.operation.run(token)
        self.assertEqual(self.running, recovery.BASE)
        self.assertTrue(self.controller.journal.exists())
        self.assertEqual(recovery.read_record(self.operation.status), self.status)

    def test_crash_after_progress_before_commit(self):
        token = self.operation.run(None)['confirmation']
        unlink = Path.unlink

        def interrupt(path, *args, **kwargs):
            if path == self.controller.journal:
                raise OSError('interrupted')
            return unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', interrupt), self.assertRaises(OSError):
            self.operation.run(token)
        self.assertTrue(self.controller.journal.exists())
        self.assertEqual(self.operation.run(token)['result'], 'recovered')

    def test_journal_permissions_and_hard_link(self):
        journal = self.controller.journal
        journal.chmod(0o644)
        with self.assertRaises(recovery.UpdateError):
            self.operation.run(None)
        journal.chmod(0o600)
        (self.state / 'other').hardlink_to(journal)
        with self.assertRaises(recovery.UpdateError):
            self.operation.run(None)

    def test_migrations_require_exact_names_and_checksums(self):
        files = {'db/migrations/001_base.sql': 'a' * 64}
        row = '001_base.sql|' + 'a' * 64
        self.assertEqual(recovery.migrations(files, row), 1)
        for actual in ('', row[:-1] + 'b', row + '\n' + row, row.replace('base', 'other')):
            with self.assertRaisesRegex(recovery.UpdateError, 'migrations_changed'):
                recovery.migrations(files, actual)

    def test_schema_includes_grants_and_revocations(self):
        text = b'CREATE TABLE public.schema_migrations();\n'
        first = recovery.schema_digest(text + b'\\restrict ABC123\n')
        self.assertEqual(first, recovery.schema_digest(text + b'\\restrict XYZ321\n'))
        self.assertNotEqual(first, recovery.schema_digest(text + b'REVOKE ALL ON t FROM reader;\n'))

    def test_current_database_permissions_and_images(self):
        real = recovery.Recovery(self.controller)
        real.record = self.record
        self.controller.run.return_value = recovery.canonical(recovery.expected_files())
        rows = '\n'.join(f'{Path(k).name}|{v}' for k, v in recovery.expected_files().items() if k not in recovery.POLICY)
        with patch.object(real, 'query', side_effect=[rows, 'f']), self.assertRaisesRegex(
                recovery.UpdateError, 'permissions_changed'):
            real.database()
        self.controller.run.return_value = b'{}'
        with self.assertRaisesRegex(recovery.UpdateError, 'migrations_changed'):
            real.database()

    def test_rejects_non_root_before_accessing_state(self):
        with patch.object(recovery.os, 'geteuid', return_value=1000), self.assertRaisesRegex(
                recovery.UpdateError, 'privileges_required'):
            recovery.recover(None)

    def test_changed_configuration_never_starts_services(self):
        for template in (False, True):
            for change in ('compose', 'override', 'environment', 'interpolation', 'image', 'missing', 'tag'):
                with self.subTest(template=template, change=change):
                    self.check_configuration(template, change)

    def check_configuration(self, template, change):
        base, extra, env = [self.state / name for name in ('compose.yml', 'extra.yml', 'server.env')]
        for path in (base, extra, env):
            path.write_text('LANG=C')
        identifier = '2' * 64 if template else None
        self.record['previous_blueprint'] = identifier
        if template:
            directory = self.state / 'blueprints' / identifier
            directory.mkdir(parents=True, exist_ok=True)
            for name in recovery.BLUEPRINT_FILES:
                (directory / name).write_text('LANG=C')
            base = directory / base.name
        self.save()
        compose = ['--file', str(self.state / 'compose.yml'), '--file', str(extra), '--env-file', str(env)]
        c = recovery.ComposeUpdate('server', compose, self.state)
        c.current_blueprint = Mock(return_value=identifier)
        c.run = Mock(return_value=self.record['image'].encode())
        config = {name: {'image': self.record['tag']} for name in self.services}
        config['api']['environment'] = {'LANG': 'C'}
        c.run_compose = Mock(side_effect=lambda *a, **kw: json.dumps(
            {'name': 'modulinkr-server', 'services': config}).encode())
        op = recovery.Recovery(c)
        op.layout = Mock(return_value=recovery.BASE)
        op.database = Mock(return_value=self.data)
        op.backup.write_bytes(b'original')
        before = c.journal.read_bytes()
        token = op.run(None)['confirmation']
        if change in ('compose', 'override', 'environment'):
            {'compose': base, 'override': extra, 'environment': env}[change].write_text('LANG=es_ES.UTF-8')
        elif change == 'interpolation':
            config['api']['environment']['LANG'] = 'es_ES.UTF-8'
        elif change == 'image':
            config['api']['image'] = 'modulinkr/server:other'
        elif change == 'tag':
            c.run.return_value = self.record['replacement'].encode()
        else:
            del config['api']
        with self.assertRaises(recovery.UpdateError):
            op.run(token)
        self.assertTrue(all(call.args == ('config', '--format', 'json') for call in c.run_compose.call_args_list))
        self.assertEqual(c.journal.read_bytes(), before)
        self.assertEqual(op.backup.read_bytes(), b'original')

    def test_changed_while_inspecting_database(self):
        token = self.operation.run(None)['confirmation']
        self.configuration.side_effect = ['1' * 64, '2' * 64]
        with self.assertRaisesRegex(recovery.UpdateError, 'confirmation_changed'):
            self.operation.run(token)
        self.controller.run_compose.assert_not_called()
        self.assertTrue(self.controller.journal.is_file())

    def test_signed_installer_contents(self):
        from build_install_bundle import build
        target = self.state / 'server-install.tar.gz'
        build(target, '0.0.0')
        with tarfile.open(target) as archive:
            for name in ('deploy/server/recover_update.py', 'tools/install_package_updates.sh',
                         'tools/install_update_runtime.py', 'deploy/install_compose_updates.py',
                         'gateway/pi-service/compose_update.py', 'gateway/pi-service/update_install.py'):
                self.assertEqual(archive.extractfile(name).read(), (ROOT / name).read_bytes())
            self.assertNotIn('deploy/server/tests/test_recover_update.py', archive.getnames())


if __name__ == '__main__':
    unittest.main()
