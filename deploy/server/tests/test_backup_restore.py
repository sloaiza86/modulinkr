"""Comprueba la autenticidad, la compatibilidad y el rollback del Servidor."""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from deploy.server import backup_restore as backup
from server import api
from server.api import configuration, mqtt_policy
from server.api.gateway_replacement import install_radio_recovery_lineage
from server.api.identities import IdentityRegistry


VERIFIER = 'SCRAM-SHA-256$4096:c2FsdA==$c3RvcmVk:a2V5'
HOST = 'server.test'


class BackupFixture(unittest.TestCase):
    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.control = self.root / 'control'
        self.control.mkdir(mode=0o700)
        self.stage = self.root / 'stage'
        self.stage.mkdir(mode=0o700)
        self.postgres = Mock()
        self.postgres.major.return_value = 16
        self.postgres.sizes.return_value = dict.fromkeys(backup.DATABASES, 32 * 1024 * 1024)
        self.postgres.extensions.return_value = {}
        self.postgres.dump.side_effect = self.dump

    @staticmethod
    def dump(name, destination):
        destination.touch(mode=0o600)
        destination.write_bytes(b'PGDMP' + name.encode())

    def make_server(self, mode):
        identity = {'hostname': HOST, 'version': '26.0.0', 'archive_sha256': 'a' * 64,
                    'postgresql_port': 5432, 'http_port': 9080, 'management_port': 9180}
        for relative in backup._selection(mode).required:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            if relative.endswith('.sqlite'):
                with sqlite3.connect(path) as connection:
                    connection.execute('CREATE TABLE certificate (name TEXT)')
                    connection.execute("INSERT INTO certificate VALUES ('example')")
            else:
                path.write_text(json.dumps(identity) if relative.endswith('install.json') else 'fixture\n')
            path.chmod(0o600)
        release = self.root / backup.MODE_CONFIG[mode][3]
        release.parent.mkdir(parents=True, exist_ok=True)
        release.write_text('0.50.0\n')
        self.postgres.verifier_snapshot.return_value = {
            name: None if name == 'modulinkr-api' else VERIFIER for name in backup.ROLE_NAMES[mode]
        }

    def capture(self, mode='native', *, include_recovery_authority=False):
        self.make_server(mode)
        metadata = {'owner': 'root', 'group': 'root', 'mode': 0o600}
        with patch.object(backup, 'Postgres', return_value=self.postgres), patch.object(backup, '_metadata', side_effect=lambda _: metadata.copy()):
            return backup._capture(self.stage, mode, self.root, self.control,
                                   include_recovery_authority=include_recovery_authority)

    def sign_manifest(self, change):
        path = self.stage / backup.MANIFEST
        manifest = backup._decode(path.read_bytes())
        change(manifest)
        raw = backup._json(manifest)
        backup._write(path, raw)
        backup._write(self.stage / backup.SIGNATURE, backup._sign(self.control / 'signing.pem', raw))


class ArchiveTests(BackupFixture):
    def test_native_capture_and_inspect_verify_independent_fingerprint(self):
        optional = self.root / 'var/lib/modulinkr-api/node-config.key'
        optional.parent.mkdir(parents=True)
        optional.write_bytes(b'fixture-key-data')
        authority = optional.with_name('node-replacement.key')
        authority.write_bytes(b'fixture-replacement-authority')
        forbidden = self.root / 'var/lib/modulinkr-pki/secrets/root_ca_key'
        forbidden.parent.mkdir(parents=True)
        forbidden.write_bytes(b'fixture-private-root')
        summary = self.capture()
        self.assertEqual(backup.inspect(self.stage, trusted_fingerprint=summary['source_fingerprint']), summary)
        self.assertIn('created_at', summary)
        self.assertTrue((self.stage / 'files/var/lib/modulinkr-api/node-config.key').is_file())
        authority_member = 'files/var/lib/modulinkr-api/node-replacement.key'
        self.assertFalse((self.stage / authority_member).exists())
        manifest = backup._decode((self.stage / backup.MANIFEST).read_bytes())
        self.assertNotIn(authority_member, manifest['files'])
        self.assertEqual(authority.read_bytes(), b'fixture-replacement-authority')
        self.assertFalse((self.stage / 'files/var/lib/modulinkr-pki/secrets/root_ca_key').exists())
        self.assertFalse(any(path.name == 'signing.pem' for path in self.stage.rglob('*')))
        self.assertEqual(len(self.postgres.dump.call_args_list), 2)

    def test_explicit_recovery_authority_keeps_the_seed_and_signed_digest(self):
        seed = b'\x11' * 32
        for mode in backup.MODES:
            with self.subTest(mode=mode):
                self.stage = self.root / ('archive-authority-' + mode)
                self.stage.mkdir(mode=0o700)
                relative = Path(backup.MODE_CONFIG[mode][1]) / 'node-replacement.key'
                authority = self.root / relative
                authority.parent.mkdir(parents=True, exist_ok=True)
                backup._write(authority, seed)
                summary = self.capture(mode, include_recovery_authority=True)
                manifest, _ = backup._inspect(self.stage, summary['source_fingerprint'])
                member = backup.FILE_DIR + str(relative)
                self.assertEqual((self.stage / member).read_bytes(), seed)
                self.assertEqual(manifest['files'][member]['sha256'], backup._fingerprint(seed))
                self.assertEqual(backup._archived_equipment_authority(self.stage, manifest, '102030405060'),
                                 (seed.hex(), None))

    def test_capture_cli_requires_flag_to_include_recovery_authority(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                argv = ['backup_restore.py', 'capture', str(self.stage), '--mode', 'compose']
                if enabled:
                    argv.append('--include-recovery-authority')
                with patch.multiple(backup.sys, argv=argv, platform='linux'), \
                        patch.object(backup.os, 'geteuid', return_value=0), patch.object(backup.os, 'umask'), \
                        patch.object(backup, 'capture', return_value={}) as capture, patch('builtins.print'):
                    backup.main()
                capture.assert_called_once_with(self.stage, mode='compose', include_recovery_authority=enabled)

    def test_compose_mode_keeps_role_verifiers_and_operational_boundaries(self):
        summary = self.capture('compose')
        self.assertEqual(summary['mode'], 'compose')
        self.assertEqual(summary['server_version'], '0.50.0')
        roles = backup._decode((self.stage / backup.ROLES_PATH).read_bytes())
        self.assertEqual(set(roles), set(backup.ROLE_NAMES['compose']))
        self.assertNotIn('postgres', roles)
        self.assertFalse((self.stage / 'files/var/lib/modulinkr/postgres/PG_VERSION').exists())

    def test_compose_capture_and_compatibility_use_the_updated_image_version(self):
        release = self.root / 'opt/modulinkr/update-versions/server'
        release.parent.mkdir(parents=True)
        release.write_text('0.50.1\n')

        summary = self.capture('compose')
        self.assertEqual(summary['server_version'], '0.50.1')
        manifest = backup._decode((self.stage / backup.MANIFEST).read_bytes())
        self.assertEqual(backup._safe_keycloak(self.root, 'compose', manifest), 5432)
        with self.assertRaisesRegex(backup.BackupError, 'server_backup_version_incompatible'):
            backup._safe_keycloak(self.root, 'compose', {**manifest, 'server_version': '0.50.0'})

    def test_compose_rejects_an_invalid_image_version_even_with_a_bootstrap_version(self):
        release = self.root / 'opt/modulinkr/update-versions/server'
        release.parent.mkdir(parents=True)
        release.write_text('invalid image version\n')

        with self.assertRaisesRegex(backup.BackupError, 'server_backup_version_invalid'):
            self.capture('compose')

    def test_wrong_fingerprint_and_hostname_rejected(self):
        result = self.capture()
        for fingerprint, host, error in (
            ('1' * 64, HOST, 'source_untrusted'),
            (result['source_fingerprint'], 'wrong.test', 'host_mismatch'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(backup.BackupError, error):
                backup.inspect(self.stage, trusted_fingerprint=fingerprint, expected_host=host)

    def test_modified_dump_or_manifest_rejected(self):
        result = self.capture()
        dump = self.stage / backup.DB_PATHS[0]
        original = dump.read_bytes()
        dump.write_bytes(original[:-1] + b'!')
        options = {'trusted_fingerprint': result['source_fingerprint']}
        with self.assertRaisesRegex(backup.BackupError, 'checksum_mismatch'):
            backup.inspect(self.stage, **options)
        dump.write_bytes(original)
        with (self.stage / backup.MANIFEST).open('ab') as stream:
            stream.write(b' ')
        with self.assertRaisesRegex(backup.BackupError, 'signature_invalid'):
            backup.inspect(self.stage, **options)

    def test_unapproved_file_and_symlink_rejected_even_if_manifest_signed(self):
        result = self.capture()
        record = {'owner': 'root', 'group': 'root', 'mode': 0o600,
                  'size': 1, 'sha256': hashlib.sha256(b'x').hexdigest()}
        name = 'files/etc/shadow'
        destination = self.stage / name
        destination.write_bytes(b'x')
        destination.chmod(0o600)
        self.sign_manifest(lambda data: data['files'].update({name: record}))
        with self.assertRaisesRegex(backup.BackupError, 'path_invalid'):
            backup.inspect(self.stage, trusted_fingerprint=result['source_fingerprint'])
        destination.unlink()
        destination.symlink_to('/etc/shadow')
        with self.assertRaisesRegex((OSError, backup.BackupError), 'symbolic|path_invalid|Too many'):
            backup.inspect(self.stage, trusted_fingerprint=result['source_fingerprint'])

    def test_sqlite_snapshot_includes_live_wal_state(self):
        relative = 'var/lib/modulinkr-api/identities.sqlite'
        source = self.root / relative
        source.parent.mkdir(parents=True)
        with sqlite3.connect(source) as writer:
            self.addCleanup(writer.close)
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute('CREATE TABLE recent (value INTEGER)')
            writer.execute('INSERT INTO recent VALUES (42)')
            writer.commit()
            self.assertTrue(source.with_name(source.name + '-wal').is_file())
            metadata = {'owner': 'root', 'group': 'root', 'mode': 0o600}
            selection = backup.Selection(frozenset({relative}), frozenset(), frozenset({relative}))
            with patch.object(backup, '_metadata', return_value=metadata):
                backup._copy_files(self.root, self.stage, selection)
        with sqlite3.connect(self.stage / 'files' / relative) as result:
            self.assertEqual(result.execute('SELECT value FROM recent').fetchone(), (42,))


class ComposeLayoutTests(BackupFixture):
    def setUp(self):
        super().setUp()
        root = self.root.resolve()
        self.source = root / 'source'
        self.state = root / 'compose-updates'
        self.bootstrap = root / 'bootstrap'
        self.unit = root / 'compose-worker.service'
        for directory in (self.source, self.state, self.bootstrap):
            directory.mkdir()
        self.environment = self.bootstrap / 'compose.env'
        self.environment.write_text('MODULINKR_PUBLIC_TLS_PROBE_PORT=8444\n')
        self.marker = self.state / 'compose-blueprint'
        self.blueprint = self.state / 'blueprints' / ('a' * 64)
        self.enterContext(patch.multiple(backup, COMPOSE_HOST=self.source, BOOTSTRAP_STATE=self.bootstrap,
                                         COMPOSE_UPDATE_STATE=self.state, COMPOSE_UPDATE_UNIT=self.unit))

    def test_backup_uses_active_blueprint_and_keeps_tls_override_in_original_project(self):
        self.blueprint.mkdir(parents=True)
        for name in ('compose.yml', 'compose.updates.yml'):
            (self.blueprint / name).write_text('services: {}\n')
        self.marker.write_text(self.blueprint.name)
        command = backup._compose()
        self.assertEqual(command[command.index('--project-directory') + 1], self.source)
        self.assertEqual(command[command.index('--env-file') + 1], self.environment)
        self.assertEqual([command[index + 1] for index, value in enumerate(command) if value == '-f'], [
            self.blueprint / 'compose.yml', self.source / 'compose.public-tls-probe.yml',
            self.blueprint / 'compose.updates.yml',
        ])

    def test_fresh_layout_keeps_original_files_and_detects_a_broken_marker(self):
        self.unit.touch()
        command = backup._compose()
        self.assertEqual([command[index + 1] for index, value in enumerate(command) if value == '-f'], [
            self.source / 'compose.yml', self.source / 'compose.public-tls-probe.yml',
            self.source / 'compose.updates.yml',
        ])
        for receipt in ('', 'invalid', self.blueprint.name):
            self.marker.write_text(receipt)
            with self.subTest(receipt=receipt), self.assertRaisesRegex(backup.BackupError, 'server_backup_compose_layout_invalid'):
                backup._compose()
        self.marker.unlink()
        self.marker.symlink_to(self.state / 'missing')
        with self.assertRaisesRegex(backup.BackupError, 'server_backup_compose_layout_invalid'):
            backup._compose()


class AddressBackupTests(BackupFixture):
    target = 'new.example.test'
    deployment = '010203040506'

    def make_server(self, mode):
        super().make_server(mode)
        settings = {'issuer': f'https://{HOST}/realms/modulinkr', 'gateway_clients': {
            'gw': {'deployment_id': self.deployment, 'origin': 'https://viewer.example.test'}}}
        (self.root / backup.PRIV_CONFIG / 'user-management.json').write_bytes(backup._json(settings))
        (self.root / backup.IDENTITY_CONFIG / 'keycloak.conf').write_text('hostname=https://' + HOST + '\n')

    def migrated(self, mode):
        summary = self.capture(mode)
        self.trust = summary['source_fingerprint']
        self.state = self.root / backup.IDENTITY_STATE
        self.marker = self.state / 'server-address.json'
        info = backup._decode((self.state / 'install.json').read_bytes())
        backup._write(self.state / 'install.json', backup._json(dict(info, hostname=self.target)))
        path = self.root / backup.PRIV_CONFIG / 'user-management.json'
        settings = backup._decode(path.read_bytes())
        settings['issuer'] = 'https://' + self.target + '/realms/modulinkr'
        backup._write(path, backup._json(settings))
        backup._write(self.marker, backup._json(dict(host=self.target, aliases=[HOST],
                                                      deployment_id=self.deployment, request_id='a' * 32)))
        self.enterContext(patch.multiple(backup, CONTROL_DIR=self.control, BOOTSTRAP_STATE=self.root))
        (self.root / ('installation.json' if mode == 'native' else 'compose-installation.json')).touch()
        return summary

    def test_signed_name_and_scope(self):
        summary = self.migrated('native')
        original = (self.stage / backup.MANIFEST).read_bytes()
        check = backup._address_target
        options = dict(trusted_fingerprint=self.trust, expected_host=self.target)
        with patch.object(backup, '_address_target', side_effect=lambda root, control, **kwargs:
                          check(self.root, control, **kwargs)):
            self.assertEqual(backup.inspect(self.stage, **options), dict(summary, target_host=self.target))
            self.assertEqual((self.stage / backup.MANIFEST).read_bytes(), original)
            with self.assertRaisesRegex(backup.BackupError, 'host_mismatch'):
                backup.prepare_target(self.stage, mode='native', suspend_equipment=True, **options)
            with self.assertRaisesRegex(backup.BackupError, 'host_mismatch'):
                backup.inspect(self.stage, trusted_fingerprint=self.trust, expected_host='unknown.test')
            pending = self.state / 'server-address.pending'
            pending.touch()
            with self.assertRaisesRegex(backup.BackupError, 'host_mismatch'):
                backup.inspect(self.stage, **options)
            pending.unlink()
            self.marker.chmod(0o644)
            with self.assertRaisesRegex(backup.BackupError, 'host_mismatch'):
                backup.inspect(self.stage, **options)
            self.marker.chmod(0o600)
            (self.control / 'signing.pem').unlink()
            with self.assertRaisesRegex(backup.BackupError, 'host_mismatch'):
                backup.inspect(self.stage, **options)
            self.assertFalse((self.control / 'signing.pem').exists())

    def test_compose_uses_persistent_state(self):
        summary = self.migrated('compose')

        def verify(compose, action, options):
            self.assertEqual(action, 'address-target')
            return {'deployment': backup._address_target(self.root, self.control, **options)}

        with patch.object(backup, '_compose'), patch.object(backup, '_compose_job', side_effect=verify):
            self.assertEqual(backup.inspect(self.stage, trusted_fingerprint=self.trust, expected_host=self.target),
                             dict(summary, target_host=self.target))
            self.marker.unlink()
            with self.assertRaisesRegex(backup.BackupError, 'host_mismatch'):
                backup.inspect(self.stage, trusted_fingerprint=self.trust, expected_host=self.target)

    def test_restore_changes_only_managed_origins(self):
        self.make_server('native')
        callback = 'https://' + HOST + '/callback'
        client = self.root / backup.PRIV_CONFIG / 'mcp-registrations/client.json'
        client.parent.mkdir()
        client.write_bytes(backup._json(dict(issuer='https://' + HOST + '/realms/modulinkr',
                                            deployment=self.deployment, resource='https://' + HOST + '/mcp',
                                            redirect_uri=callback, allow_writes=False)))
        selected = (client, self.root / backup.PRIV_CONFIG / 'user-management.json',
                    self.root / backup.IDENTITY_CONFIG / 'keycloak.conf', self.root / backup.IDENTITY_STATE / 'install.json')
        files = {backup.FILE_DIR + str(path.relative_to(self.root)) for path in selected}
        pg = Mock()
        pg.sql.return_value = self.deployment
        backup._restore_address(self.root, 'native', files, pg, ('data', 'identity'), self.deployment, HOST, self.target)
        record = backup._decode(client.read_bytes())
        self.assertEqual(record['redirect_uri'], callback)
        self.assertFalse(record['allow_writes'])
        self.assertEqual(record['resource'], 'https://' + self.target + '/mcp')
        self.assertEqual(backup._state(self.root, 'native')[0], self.target)
        self.assertEqual(backup._decode(selected[1].read_bytes())['gateway_clients']['gw']['origin'],
                         'https://viewer.example.test')
        self.assertEqual([item.args[0] for item in pg.sql.call_args_list], ['data', 'identity'])


class TransactionTests(BackupFixture):
    def test_backup_transaction_refuses_an_unfinished_server_update(self):
        native, compose = self.root / 'native-update', self.root / 'compose-update'
        markers = ((native / 'pending-server' / 'journal.json', 'native'),
                   (native / 'postgres-review', 'native'), (compose / 'transaction.json', 'compose'))
        with patch.multiple(backup, NATIVE_UPDATE_STATE=native, COMPOSE_UPDATE_STATE=compose,
                            CONTROL_DIR=self.control), patch.object(backup, 'inspect') as inspect, \
                patch.object(backup, '_service_controller') as services:
            for path, mode in markers:
                with self.subTest(path=path):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('{}')
                    inspect.return_value = {'mode': mode}
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_transaction_pending'):
                        backup.capture(self.stage, mode=mode)
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_transaction_pending'):
                        backup.restore(self.stage, mode=mode, expected_host=HOST, trusted_fingerprint='a' * 64)
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_transaction_pending'):
                        backup.prepare_target(self.stage, mode=mode, expected_host=HOST,
                                              trusted_fingerprint='a' * 64, suspend_equipment=True)
                    path.unlink()
            services.assert_not_called()
            self.assertEqual(list(self.stage.iterdir()), [])
            self.assertEqual({path.name for path in self.control.iterdir()}, {'lock'})

    def test_restore_preflight_rejects_wrong_target_before_writing(self):
        snapshot = self.capture()
        with patch.object(backup, 'CONTROL_DIR', self.control), patch.object(backup, '_destination_empty', return_value=False):
            with self.assertRaisesRegex(backup.BackupError, 'destination_exists'):
                backup.prepare_target(self.stage, expected_host=HOST, mode='native',
                                      trusted_fingerprint=snapshot['source_fingerprint'], suspend_equipment=True)
        self.assertFalse((self.control / 'prepared.json').exists())

    def test_prepare_requires_suspension_and_matching_bootstrap_confirmation(self):
        source = self.capture()
        options = dict(expected_host=HOST, mode='native', trusted_fingerprint=source['source_fingerprint'])
        with patch.object(backup, 'CONTROL_DIR', self.control), patch.object(backup, '_destination_empty', return_value=True):
            with self.assertRaisesRegex(backup.BackupError, 'trust_recovery_required'):
                backup.prepare_target(self.stage, **options)
            self.assertEqual(backup.equipment_status(), {})
            expected = {**source, 'equipment_state': 'suspended'}
            self.assertEqual(backup.prepare_target(self.stage, **options, suspend_equipment=True), expected)
            self.assertEqual(backup.prepare_target(self.stage, **options, suspend_equipment=True), expected)
            self.assertEqual(backup.equipment_status(), {'state': 'equipment_pending', 'snapshot_id': source['snapshot_id'],
                                                         'mode': 'native', 'equipment_state': 'suspended'})
            with self.assertRaisesRegex(backup.BackupError, 'trust_recovery_required'):
                backup._trusted_target(self.control, source, None)
            ready = self.control / 'bootstrap-ready.json'
            backup._write(ready, backup._json({'snapshot_id': 'a' * 64}))
            with self.assertRaisesRegex(backup.BackupError, 'destination_mismatch'):
                backup._trusted_target(self.control, source, None)
            backup._write(ready, backup._json({'snapshot_id': source['snapshot_id']}))
            self.assertTrue(backup._trusted_target(self.control, source, None))

    def test_restore_rejects_invalid_signature_before_opening_postgres(self):
        snapshot = self.capture()
        (self.stage / backup.SIGNATURE).write_bytes(b'X' * 64)
        with patch.object(backup, 'Postgres') as postgres, self.assertRaisesRegex(backup.BackupError, 'signature_invalid'):
            backup._apply(self.stage, 'native', self.root, self.control, expected_host=HOST,
                          trusted_fingerprint=snapshot['source_fingerprint'], fresh=True)
        postgres.assert_not_called()

    def test_extensions_and_postgres_version_checked_before_write(self):
        pg = backup.Postgres()
        data = {'postgres_major': 16, 'extensions': {'modulinkr': {'timescaledb': '2.21.0'}},
                'database_sizes': {'modulinkr': 32 * 1024 * 1024}}
        with patch.object(pg, 'major', return_value=15), self.assertRaisesRegex(backup.BackupError, 'postgres_incompatible'):
            pg.validate_target(data)
        with patch.object(pg, 'major', return_value=16), patch.object(pg, 'sql', return_value=self.root), \
                patch.object(pg, 'extensions', return_value={'timescaledb': '2.20.0'}), \
                self.assertRaisesRegex(backup.BackupError, 'extensions_incompatible'):
            pg.validate_target(data)

    def test_timescale_restored_serially_between_restore_hooks(self):
        pg = backup.Postgres()
        target = self.root / 'snapshot'
        target.write_bytes(b'PGDMP')
        migrations = Path(__file__).resolve().parents[3] / 'server/db/migrations'
        with patch.object(backup, 'INSTALLED_MIGRATIONS', migrations), \
                patch.object(pg, 'sql', side_effect=['', 't', 't', 't', 't', *[''] * len(backup.HISTORY_MIGRATIONS), '']) as sql, \
                patch.object(pg, '_run') as command, patch.object(pg, 'extensions', return_value={'timescaledb': '2.21.0'}):
            pg.restore_database(target, 'modulinkr', 'ml_candidate', {'timescaledb': '2.21.0'}, 'native')
        statements = [arguments[0][1] for arguments in sql.call_args_list]
        creation = statements[0]
        self.assertIn('ALLOW_CONNECTIONS false CONNECTION LIMIT 0;', creation)
        self.assertLess(creation.index('REVOKE ALL ON DATABASE "ml_candidate" FROM PUBLIC;'),
                        creation.index('ALTER DATABASE "ml_candidate" ALLOW_CONNECTIONS true;'))
        self.assertIn("CREATE EXTENSION timescaledb VERSION '2.21.0';", statements)
        self.assertLess(statements.index('SELECT public.timescaledb_pre_restore();'),
                        statements.index('SELECT public.timescaledb_post_restore();'))
        self.assertIn('--single-transaction', command.call_args.args)
        self.assertNotIn('--jobs', command.call_args.args)
        self.assertEqual(sql.call_args.args, ('ml_candidate', backup.MCP_RESTORE_POLICY))
        for (candidate, statement), filename in zip([call.args for call in sql.call_args_list[-len(backup.HISTORY_MIGRATIONS)-1:-1]],
                                                   backup.HISTORY_MIGRATIONS, strict=True):
            self.assertEqual(candidate, 'ml_candidate')
            source = (migrations / filename).read_bytes()
            self.assertIn(source.decode().strip().removesuffix('COMMIT;'), statement)
            self.assertIn(hashlib.sha256(source).hexdigest(), statement)
            self.assertLess(statement.index('INSERT INTO public.schema_migrations'), statement.rindex('COMMIT;'))

    def test_restore_checks_node_history_schema_before_activating_candidate(self):
        pg = backup.Postgres()
        target = self.root / 'snapshot'
        target.write_bytes(b'PGDMP')
        with patch.object(pg, 'sql', side_effect=['', 'f']) as sql, patch.object(pg, '_run'), \
                patch.object(pg, 'extensions', return_value={}), \
                self.assertRaisesRegex(backup.BackupError, 'server_backup_database_incomplete'):
            pg.restore_database(target, 'modulinkr', 'ml_candidate', {}, 'native')
        database, statement = sql.call_args.args
        self.assertEqual(database, 'ml_candidate')
        self.assertIn("to_regclass('modulinkr_configuration.node_config_revisions') IS NOT NULL", statement)
        self.assertIn("to_regclass('public.identity_node_replacements') IS NOT NULL", statement)

    def test_rollback_after_database_switch_recovers_files_and_role_passwords(self):
        journal = {'suffix': '0' * 16, 'fresh': False, 'previous_files': {}, 'source_files': {},
                   'roles': {name: None if name == 'modulinkr-api' else VERIFIER for name in backup.ROLE_NAMES['native']}}
        directory = self.control / 'transaction'
        directory.mkdir(mode=0o700)
        backup._write(directory / 'rollback.json', backup._json(journal))
        backup._write(directory / 'files-applying', b'1\n')
        candidates, previous = backup._database_names(journal)
        self.postgres.sql.return_value = '\n'.join(previous)
        with patch.object(backup, 'Postgres', return_value=self.postgres), patch.object(backup, '_restore_files') as files:
            backup._rollback('native', self.root, self.control)
        self.assertIn('ALTER DATABASE "modulinkr" RENAME', self.postgres.sql.call_args.args[1])
        self.assertIn('ALTER ROLE "modulinkr_identity" PASSWORD', self.postgres.sql.call_args.args[1])
        self.assertNotIn('CONNECTION LIMIT', self.postgres.sql.call_args.args[1])
        self.postgres.drop.assert_called_once_with(candidates)
        files.assert_called_once()
        self.assertFalse(directory.exists())

    def test_existing_target_restores_data_and_keeps_current_equipment_trust(self):
        for mode in backup.MODES:
            with self.subTest(mode=mode), TemporaryDirectory() as destination:
                root = Path(destination)
                self.stage = self.root / ('archive-' + mode)
                self.stage.mkdir(mode=0o700)
                relative_signer = Path(backup.MODE_CONFIG[mode][1]) / 'node-replacement.key'
                source_signer = self.root / relative_signer
                source_signer.parent.mkdir(parents=True, exist_ok=True)
                source_signer.write_bytes(b'old equipment replacement authority')
                summary = self.capture(mode)
                control = root / 'backup-control'
                control.mkdir(mode=0o700)
                for relative in backup._selection(mode).required:
                    target = root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(self.stage / backup.FILE_DIR / relative, target)
                    target.chmod(0o600)
                version = backup.MODE_CONFIG[mode][3]
                (root / version).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / version, root / version)
                registry = root / backup.MODE_CONFIG[mode][1] / 'identities.sqlite'
                with sqlite3.connect(registry) as connection:
                    connection.execute('CREATE TABLE certificates(uid TEXT, revoked_at INTEGER)')
                    connection.execute('CREATE TABLE mqtt_bindings(device_uid, purpose, deployment_id, publisher_id)')
                    connection.executemany('INSERT INTO certificates VALUES (?,?)', [('retired', 1), ('current', None)])
                current_authority = root / backup.PRIV_CONFIG / 'pki/root_ca.crt'
                current_authority.write_bytes(b'current equipment authority')
                current_signer = root / relative_signer
                current_signer.write_bytes(b'current equipment replacement authority')
                configuration = root / backup.PRIV_CONFIG / 'user-management.json'
                configuration.write_bytes(b'newer configuration')
                self.postgres.reset_mock()

                with patch.object(backup, 'Postgres', return_value=self.postgres), \
                        patch.object(backup, '_metadata', return_value={'owner': 'root', 'group': 'root', 'mode': 0o600}), \
                        patch.object(backup.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=os.geteuid())), \
                        patch.object(backup.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=os.getegid())):
                    backup._apply(self.stage, mode, root, control, expected_host=HOST,
                                  trusted_fingerprint=summary['source_fingerprint'], fresh=False)

                with sqlite3.connect(registry) as connection:
                    self.assertEqual(connection.execute('SELECT * FROM certificates ORDER BY uid').fetchall(),
                                     [('current', None), ('retired', 1)])
                self.assertEqual(current_signer.read_bytes(), b'current equipment replacement authority')
                self.assertEqual(current_authority.read_bytes(), b'current equipment authority')
                self.assertEqual(configuration.read_bytes(),
                                 (self.stage / backup.FILE_DIR / backup.PRIV_CONFIG / 'user-management.json').read_bytes())
                journal = backup._decode((control / 'transaction' / 'rollback.json').read_bytes())
                candidates, previous = backup._database_names(journal)
                self.postgres.assert_has_calls([
                    call.restore_database(self.stage / archive, name, candidate, {}, mode)
                    for archive, name, candidate in zip(backup.DB_PATHS, backup.DATABASES, candidates)
                ] + [call.preserve_replacements(backup.DATABASES[0], candidates[0])])
                switch = self.postgres.sql.call_args.args[1]
                for database, saved in zip(backup.DATABASES, previous):
                    self.assertLess(switch.index(f'RENAME TO "{database}"'), switch.index(f"datname = '{saved}'"))
                    self.assertLess(switch.index(f"datname = '{saved}'"), switch.index('COMMIT;'))
                relative = backup.FILE_DIR + backup.MODE_CONFIG[mode][1] + '/identities.sqlite'
                self.assertNotIn(relative, journal['source_files'])
                self.assertNotIn(relative, journal['previous_files'])

    def test_conflicting_replacements_discard_candidate_before_switch(self):
        summary = self.capture()
        registry = self.root / backup.MODE_CONFIG['native'][1] / 'identities.sqlite'
        with sqlite3.connect(registry) as connection:
            connection.execute('CREATE TABLE certificates (uid TEXT)')
            connection.execute("INSERT INTO certificates VALUES ('fixture')")
            connection.execute('CREATE TABLE mqtt_bindings (device_uid, purpose, deployment_id, publisher_id)')
        conflict = 'server_backup_identity_history_conflict'
        self.postgres.preserve_replacements.side_effect = backup.BackupError(conflict)
        self.postgres.sql.return_value = ''
        with patch.object(backup, 'Postgres', return_value=self.postgres), \
                patch.object(backup, '_metadata', return_value={'owner': 'root', 'group': 'root', 'mode': 0o600}), \
                patch.object(backup, '_restore_files') as restore_files, patch.object(backup, '_swap') as swap, \
                patch.object(backup.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=os.geteuid())), \
                patch.object(backup.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=os.getegid())), \
                self.assertRaisesRegex(backup.BackupError, conflict):
            backup._apply(self.stage, 'native', self.root, self.control, expected_host=HOST,
                          trusted_fingerprint=summary['source_fingerprint'], fresh=False)
        restore_files.assert_not_called()
        swap.assert_not_called()
        self.postgres.drop.assert_called_once()
        self.assertFalse((self.control / 'transaction').exists())

    def test_server_with_missing_registry_requires_assisted_trust_recovery(self):
        summary = self.capture()
        (self.root / backup.MODE_CONFIG['native'][1] / 'identities.sqlite').unlink()
        with patch.object(backup, 'Postgres') as postgres:
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_trust_recovery_required'):
                backup._apply(self.stage, 'native', self.root, self.control, expected_host=HOST,
                              trusted_fingerprint=summary['source_fingerprint'], fresh=False)
            postgres.assert_not_called()
        self.assertFalse((self.control / 'transaction').exists())

    def test_fresh_restore_keeps_the_bootstrap_registry_and_equipment_trust(self):
        for mode in backup.MODES:
            with self.subTest(mode=mode), TemporaryDirectory() as destination:
                root = Path(destination)
                self.stage = self.root / ('archive-fresh-' + mode)
                self.stage.mkdir(mode=0o700)
                self.make_server(mode)
                registry_path = Path(backup.MODE_CONFIG[mode][1]) / 'identities.sqlite'
                with IdentityRegistry(self.root / registry_path).connection() as archived:
                    archived.execute('BEGIN IMMEDIATE')
                    archived.execute('''INSERT INTO gateway_replacements
                        (operation_id,deployment_id,previous_device_uid,device_uid,api_csr_hash,mqtt_csr_hash,
                         challenge,expires_at,activated_at,state) VALUES(?,?,?,?,?,?,?,?,?,'activated')''',
                        ('a' * 32, '010203040506', '010203040506', '010203040508', 'b' * 64, 'c' * 64,
                         'fixture', 1800000000, 1799999000))
                    install_radio_recovery_lineage(archived, '010203040506', 'a' * 32,
                                                   ['010203040506', '010203040507'])
                metadata = {'owner': 'root', 'group': 'root', 'mode': 0o600}
                with patch.object(backup, 'Postgres', return_value=self.postgres), \
                        patch.object(backup, '_metadata', side_effect=lambda _: metadata.copy()):
                    summary = backup._capture(self.stage, mode, self.root, self.control)
                control = root / 'backup-control'
                control.mkdir(mode=0o700)
                for relative in backup._selection(mode).required:
                    if Path(relative) == registry_path:
                        continue
                    target = root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(self.stage / backup.FILE_DIR / relative, target)
                    target.chmod(0o600)
                version = backup.MODE_CONFIG[mode][3]
                (root / version).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / version, root / version)
                registry = root / registry_path
                with IdentityRegistry(registry).connection() as connection:
                    connection.execute('CREATE TABLE provisional_gateway(uid TEXT)')
                    connection.execute("INSERT INTO provisional_gateway VALUES ('provisional')")
                registry_bytes = registry.read_bytes()
                current_authority = root / backup.PRIV_CONFIG / 'pki/root_ca.crt'
                current_authority.write_bytes(b'new equipment authority')
                root_backup = root / ('var/backups/modulinkr-pki' if mode == 'native' else 'var/lib/modulinkr/root-backup')
                root_backup.mkdir(parents=True)
                (root_backup / 'root_ca_key.pem').write_bytes(b'local root backup fixture')
                passphrase = root / backup.MODE_CONFIG[mode][0] / 'root-backup-passphrase'
                passphrase.write_bytes(b'local root recovery fixture')
                consumer = root / ('etc/modulinkr/consumer.env' if mode == 'native'
                                   else 'etc/modulinkr/bootstrap/postgres-consumer')
                consumer.write_bytes(b'new consumer fixture')
                marker = root / backup.PRIV_CONFIG / 'mqtt-mtls.enabled'
                marker.write_bytes(b'client_certificate\n')
                broker = root / ('etc/mosquitto/conf.d/modulinkr.conf' if mode == 'native'
                                 else 'var/lib/modulinkr/broker/mosquitto.conf')
                baseline_broker = (b'per_listener_settings false\nallow_anonymous false\n'
                                   b'listener 8883\nrequire_certificate true\nuse_identity_as_username true\n'
                                   b'listener 8884 127.0.0.1\nrequire_certificate true\nuse_identity_as_username true\n')
                broker.write_bytes(baseline_broker + b'password_file /etc/mosquitto/passwd\n')
                options = dict(expected_host=HOST, trusted_fingerprint=summary['source_fingerprint'], fresh=True)
                with patch.object(backup, 'Postgres') as postgres:
                    with self.assertRaisesRegex(backup.BackupError, 'trust_recovery_required'):
                        backup._apply(self.stage, mode, root, control, **options)
                    postgres.assert_not_called()
                broker.write_bytes(baseline_broker)
                configuration = root / backup.PRIV_CONFIG / 'user-management.json'
                configuration.write_bytes(b'newer configuration')
                role = backup.ROLE_NAMES[mode][0]
                consumer_verifier = VERIFIER.replace('4096', '8192')
                self.postgres.verifier_snapshot.return_value[role] = consumer_verifier
                with patch.object(backup, 'Postgres', return_value=self.postgres), \
                        patch.object(backup, '_metadata', return_value={'owner': 'root', 'group': 'root', 'mode': 0o600}), \
                        patch.object(backup.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=os.geteuid())), \
                        patch.object(backup.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=os.getegid())):
                    backup._apply(self.stage, mode, root, control, **options)

                self.assertEqual(registry.read_bytes(), registry_bytes)
                with IdentityRegistry(registry).connection() as current:
                    self.assertIsNone(current.execute('SELECT 1 FROM gateway_recovery_lineage_bases').fetchone())
                self.assertEqual(broker.read_bytes(), baseline_broker)
                self.assertEqual(current_authority.read_bytes(), b'new equipment authority')
                self.assertEqual(consumer.read_bytes(), b'new consumer fixture')
                self.assertEqual((root_backup / 'root_ca_key.pem').read_bytes(), b'local root backup fixture')
                self.assertEqual(passphrase.read_bytes(), b'local root recovery fixture')
                self.assertEqual(configuration.read_bytes(),
                                 (self.stage / backup.FILE_DIR / backup.PRIV_CONFIG / 'user-management.json').read_bytes())
                self.assertIn(f'ALTER ROLE "{role}" PASSWORD \'{consumer_verifier}\'', self.postgres.sql.call_args.args[1])
                self.postgres.preserve_replacements.assert_not_called()

    def test_resume_clears_fresh_target_after_commit_on_native_and_compose(self):
        checks = dict.fromkeys(backup.RUNTIME_CHECKS, True)
        snapshot = 'b' * 64
        operation = 'a' * 32
        for mode in backup.MODES:
            with self.subTest(mode=mode):
                control = self.root / mode
                control.mkdir(mode=0o700)
                worker = control if mode == 'native' else self.root / 'compose-worker'
                worker.mkdir(mode=0o700, exist_ok=True)
                directory = worker / 'transaction'
                journal = {'suffix': '0' * 16}
                _, previous = backup._database_names(journal)
                for name in ('prepared.json', 'bootstrap-ready.json'):
                    backup._write(control / name, b'{}')
                backup._write(control / backup.EQUIPMENT_RECOVERY, backup._json({
                    'state': 'equipment_pending', 'snapshot_id': snapshot, 'mode': mode}))

                def simulate_apply():
                    directory.mkdir(mode=0o700)
                    backup._write(directory / 'rollback.json', backup._json(journal))

                def compose_job(_compose, action, _stage=None, *, options=None):
                    if action == 'apply':
                        return simulate_apply()
                    if action == 'verify':
                        return checks
                    if action == 'commit':
                        return backup._commit(worker)
                    if action == 'resume':
                        return backup._resume_worker(mode, worker, **options)
                    self.fail(f'Unexpected Compose operation: {action}')

                compose = None if mode == 'native' else ['compose']
                services = ['nginx.service'] if mode == 'native' else ['proxy']
                operate = Mock()
                self.postgres.reset_mock()
                with patch.object(backup, 'CONTROL_DIR', control), \
                        patch.object(backup, 'inspect', return_value={'mode': mode, 'snapshot_id': snapshot}), \
                        patch.object(backup, '_service_controller', return_value=(services, operate, compose)), \
                        patch.object(backup, '_trusted_target', return_value=True) as target, \
                        patch.object(backup, 'Postgres', return_value=self.postgres), \
                        patch.object(backup, '_compose_job', side_effect=compose_job), \
                        patch.object(backup, '_apply', side_effect=lambda *_, **__: simulate_apply()), \
                        patch.object(backup, '_verify_runtime', return_value=checks):
                    with patch.object(backup, '_clear_preparation', side_effect=OSError('interrupted')):
                        with self.assertRaisesRegex(OSError, 'interrupted'):
                            backup.restore(self.stage, expected_host=HOST, trusted_fingerprint='a' * 64, mode=mode,
                                           operation_id=operation)
                    self.assertFalse(directory.exists())
                    self.assertTrue((control / 'prepared.json').is_file())
                    self.assertTrue(backup._decode((control / 'resume.json').read_bytes())['verified'])
                    self.assertEqual(backup.resume_pending(operation_id=operation), {
                        'state': 'recovered', 'restored_snapshot': snapshot, 'checks': checks,
                        'restored_operation_id': operation, 'equipment_state': 'suspended'})
                    service_calls = operate.call_count
                    self.assertEqual(backup.restore(self.stage, expected_host=HOST, trusted_fingerprint='a' * 64,
                                                    mode=mode, operation_id=operation),
                                     {'mode': mode, 'snapshot_id': snapshot, 'checks': checks, 'equipment_state': 'suspended'})
                    self.assertEqual(operate.call_count, service_calls)
                    self.assertEqual(backup.equipment_status()['equipment_state'], 'suspended')
                    self.assertIs(backup._equipment_recovery(control)['data_restored'], True)
                self.postgres.drop.assert_called_once_with(previous)
                target.assert_called_once()
                operate.assert_called_with('start', services)
                for name in ('prepared.json', 'bootstrap-ready.json', 'resume.json'):
                    self.assertFalse((control / name).exists())

    def test_completed_operation_rechecks_signed_source_and_cannot_replace_newer_restore(self):
        source = self.capture()
        checks = dict.fromkeys(backup.RUNTIME_CHECKS, True)
        options = {'expected_host': HOST, 'trusted_fingerprint': source['source_fingerprint'], 'mode': 'native'}
        first, second = '1' * 32, '2' * 32
        operate = Mock()
        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_service_controller', return_value=(['nginx.service'], operate, None)), \
                patch.object(backup, '_trusted_target', return_value=False), \
                patch.object(backup, '_apply') as apply, \
                patch.object(backup, '_verify_runtime', return_value=checks):
            expected = {**source, 'checks': checks}
            backup.restore(self.stage, **options, operation_id=first)
            self.assertFalse((self.control / 'resume.json').exists())
            operate.reset_mock()
            self.assertEqual(backup.restore(self.stage, **options, operation_id=first), expected)
            operate.assert_not_called()
            apply.assert_called_once()

            dump = self.stage / backup.DB_PATHS[0]
            original = dump.read_bytes()
            dump.write_bytes(b'PGDMPchanged')
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_checksum_mismatch'):
                backup.restore(self.stage, **options, operation_id=first)
            dump.write_bytes(original)
            self.sign_manifest(lambda manifest: manifest.update(server_version='0.50.1'))
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                backup.restore(self.stage, **options, operation_id=first)
            self.sign_manifest(lambda manifest: manifest.update(server_version=source['server_version']))
            operate.assert_not_called()

            self.assertEqual(backup.restore(self.stage, **options, operation_id=second), expected)
            operate.reset_mock()
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                backup.restore(self.stage, **options, operation_id=first)
            operate.assert_not_called()
            self.assertEqual(apply.call_count, 2)

            self.assertEqual(backup.restore(self.stage, **options), expected)
            operate.reset_mock()
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                backup.restore(self.stage, **options, operation_id=second)
            operate.assert_not_called()
            self.assertEqual(apply.call_count, 3)

    def test_restart_after_partial_or_completed_publication_of_restore_receipt(self):
        source = self.capture()
        checks = dict.fromkeys(backup.RUNTIME_CHECKS, True)
        options = {'expected_host': HOST, 'trusted_fingerprint': source['source_fingerprint'], 'mode': 'native'}
        operate = Mock()
        original_write = backup._write
        receipt_dir = self.control / 'restore-receipts'
        resume = self.control / 'resume.json'
        for operation, pointer_written, resume_requested in (('1' * 32, False, True),
                                                              ('2' * 32, True, True),
                                                              ('3' * 32, True, False)):
            with self.subTest(pointer_written=pointer_written, resume_requested=resume_requested):
                def interrupt(path, content):
                    if path == receipt_dir / 'current':
                        if pointer_written:
                            original_write(path, content)
                        raise OSError('interrupted')
                    original_write(path, content)

                with patch.object(backup, 'CONTROL_DIR', self.control), \
                        patch.object(backup, '_service_controller', return_value=(['nginx.service'], operate, None)), \
                        patch.object(backup, '_trusted_target', return_value=False), \
                        patch.object(backup, '_apply') as apply, \
                        patch.object(backup, '_verify_runtime', return_value=checks):
                    with patch.object(backup, '_write', side_effect=interrupt):
                        with self.assertRaisesRegex(OSError, 'interrupted'):
                            backup.restore(self.stage, **options, operation_id=operation)
                    self.assertTrue(resume.exists())
                    self.assertTrue((receipt_dir / (operation + '.json')).exists())
                    operate.reset_mock()
                    if not pointer_written:
                        with self.assertRaisesRegex(backup.BackupError, 'server_backup_transaction_pending'):
                            backup.restore(self.stage, **options, operation_id=operation)
                        operate.assert_not_called()
                    if resume_requested:
                        self.assertEqual(backup.resume_pending(), {
                            'state': 'recovered', 'restored_snapshot': source['snapshot_id'],
                            'checks': checks, 'restored_operation_id': operation})
                        if not pointer_written:
                            operate.assert_called_with('start', ['nginx.service'])
                            operate.reset_mock()
                    self.assertEqual(backup.restore(self.stage, **options, operation_id=operation),
                                     {**source, 'checks': checks})
                    operate.assert_not_called()
                    apply.assert_called_once()
                    self.assertFalse(resume.exists())

    def test_restore_rejects_noncanonical_operation_id_before_source_inspection(self):
        with patch.object(backup, 'inspect') as inspect:
            for operation in ('1' * 31, 'A' * 32, '../restore-receipts', 42):
                with self.subTest(operation=operation):
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_invalid'):
                        backup.restore(self.stage, expected_host=HOST, trusted_fingerprint='a' * 64,
                                       mode='native', operation_id=operation)
        inspect.assert_not_called()

    def test_scoped_resume_preserves_another_operation_before_contacting_services(self):
        operation, other = '1' * 32, '2' * 32
        resume_path = self.control / 'resume.json'
        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_service_controller') as controller, \
                patch.object(backup, '_resume_worker') as native_worker, \
                patch.object(backup, '_compose_job') as compose_worker:
            for mode in backup.MODES:
                for journal in ({'operation': 'restore', 'restore_id': other}, {'operation': 'restore'},
                                {'operation': 'capture', 'capture_id': operation, 'restore_id': operation}):
                    with self.subTest(mode=mode, journal=journal):
                        original = backup._json({'mode': mode, 'services': [], **journal})
                        backup._write(resume_path, original)
                        with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                            backup.resume_pending(operation_id=operation)
                        self.assertEqual(resume_path.read_bytes(), original)
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_invalid'):
                backup.resume_pending(operation_id='A' * 32)
        controller.assert_not_called()
        native_worker.assert_not_called()
        compose_worker.assert_not_called()

    def test_capture_resume_remains_bound_to_the_capture_id(self):
        operation, other = '1' * 32, '2' * 32
        resume_path = self.control / 'resume.json'
        services = ['nginx.service']
        operate = Mock()
        original = backup._json({'mode': 'native', 'services': services, 'operation': 'capture',
                                 'capture_id': operation})
        backup._write(resume_path, original)
        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_service_controller', return_value=(services, operate, None)) as controller:
            self.assertEqual(backup.resume_pending(capture_only=True, operation_id=other), {'state': 'idle'})
            controller.assert_not_called()
            self.assertEqual(resume_path.read_bytes(), original)
            self.assertEqual(backup.resume_pending(capture_only=True, operation_id=operation), {'state': 'recovered'})
            operate.assert_called_once_with('start', services)
            self.assertFalse(resume_path.exists())
            self.assertEqual(backup.resume_pending(capture_only=True, operation_id=operation), {'state': 'idle'})

    def test_compose_capture_starts_services_after_its_own_worker_finishes(self):
        resume_path = self.control / 'resume.json'
        permits = self.control / backup.COMPOSE_CAPTURE_PERMITS
        services = ['proxy', 'api', 'identity', 'broker']
        compose = ['docker', 'compose']
        events = []

        def operate(action, names):
            events.append(action)
            self.assertEqual(names, services if action == 'stop' else services[::-1])
            if action == 'start':
                self.assertTrue(resume_path.is_file())
                self.assertEqual(list(permits.iterdir()), [])

        def command(*argv, **options):
            journal = backup._decode(resume_path.read_bytes())
            worker = journal['capture_worker']
            if 'run' in argv:
                events.append('capture')
                self.assertIn(f'{backup.COMPOSE_CAPTURE_LABEL}={worker}', argv)
                self.assertIn(f'{permits.resolve()}:{backup.CONTAINER_CAPTURE_PERMITS}:ro', argv)
                self.assertEqual(backup._decode(options['input']),
                                 {'capture_worker': worker, 'include_recovery_authority': True})
                self.assertTrue((permits / worker).is_file())
                return b'{"captured":true}'
            self.assertIn('ls', argv)
            self.assertIn(f'label={backup.COMPOSE_CAPTURE_LABEL}={worker}', argv)
            self.assertIn('label=com.docker.compose.project=modulinkr-server', argv)
            self.assertFalse((permits / worker).exists())
            events.append('confirm_exit')
            return b''

        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_service_controller', return_value=(services, operate, compose)), \
                patch.object(backup, '_command', side_effect=command):
            self.assertEqual(backup.capture(self.stage, mode='compose', include_recovery_authority=True),
                             {'captured': True})
        self.assertEqual(events, ['stop', 'capture', 'confirm_exit', 'start'])
        self.assertFalse(resume_path.exists())

    def test_recovering_compose_keeps_services_stopped_until_worker_exit_is_confirmed(self):
        operation, worker, container = '1' * 32, '2' * 32, 'a' * 64
        resume_path = self.control / 'resume.json'
        permits = backup._private_dir(self.control / backup.COMPOSE_CAPTURE_PERMITS, create=True)
        permit = permits / worker
        backup._write(permit, b'')
        services = ['proxy', 'api', 'identity', 'broker']
        backup._write(resume_path, backup._json({'mode': 'compose', 'services': services, 'operation': 'capture',
                                               'capture_id': operation, 'capture_worker': worker}))
        order = []
        operate = Mock(side_effect=lambda *_: order.append('start'))
        active = (container + '\n').encode()
        interrupted = backup.BackupError('server_backup_command_failed')
        responses = iter((active, interrupted, active, active, interrupted, b''))

        def command(*argv, **options):
            self.assertFalse(permit.exists())
            response = next(responses)
            if 'wait' in argv:
                order.append('wait')
                self.assertEqual(argv[-1], container)
                self.assertEqual(options, {'timeout': 30})
            else:
                order.append('inspect')
                self.assertIn(f'label={backup.COMPOSE_CAPTURE_LABEL}={worker}', argv)
            if isinstance(response, backup.BackupError):
                raise response
            return response

        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_service_controller', return_value=([], operate, ['docker', 'compose'])), \
                patch.object(backup, '_command', side_effect=command):
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_command_failed'):
                backup.resume_pending(capture_only=True, operation_id=operation)
            operate.assert_not_called()
            self.assertTrue(resume_path.is_file())
            self.assertEqual(backup.resume_pending(capture_only=True, operation_id=operation), {'state': 'recovered'})
        self.assertEqual(order, ['inspect', 'wait', 'inspect', 'inspect', 'wait', 'inspect', 'start'])
        operate.assert_called_once_with('start', services[::-1])
        self.assertFalse(resume_path.exists())

    def test_compose_capture_worker_refuses_to_start_after_recovery_withdraws_its_permit(self):
        worker = '2' * 32
        permits = backup._private_dir(self.root / 'permits', create=True)
        permit = permits / worker
        backup._write(permit, b'')

        def run_worker():
            options = {'capture_worker': worker, 'include_recovery_authority': True}
            stream = SimpleNamespace(buffer=io.BytesIO(backup._json(options)))
            with patch.object(backup.sys, 'stdin', stream):
                return backup._worker('capture')

        with patch.multiple(backup, CONTAINER_CONTROL_DIR=self.control, CONTAINER_CAPTURE_PERMITS=permits), \
                patch.object(backup, '_capture', return_value={'captured': True}) as capture:
            self.assertEqual(run_worker(), {'captured': True})
            permit.unlink()
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_capture_interrupted'):
                run_worker()
        capture.assert_called_once_with(Path('/run/modulinkr-backup-transfer'), 'compose', Path('/'), self.control,
                                        include_recovery_authority=True)

    def test_periodic_recovery_recovers_manual_capture_without_resuming_a_restore(self):
        resume_path = self.control / 'resume.json'
        operation = '1' * 32
        for mode, services in (('native', ['nginx.service', 'mosquitto.service']),
                               ('compose', ['proxy', 'broker'])):
            with self.subTest(mode=mode):
                operate = Mock()
                details = {'mode': mode, 'services': services}
                with patch.object(backup, 'CONTROL_DIR', self.control), \
                        patch.object(backup, '_mode', return_value=mode), \
                        patch.object(backup, '_service_controller', return_value=(services, operate, None)) as controller:
                    restore = backup._json({**details, 'operation': 'restore', 'restore_id': operation})
                    backup._write(resume_path, restore)
                    self.assertEqual(backup.resume_pending(capture_only=True), {'state': 'idle'})
                    controller.assert_not_called()
                    self.assertEqual(resume_path.read_bytes(), restore)

                    capture = backup._json({**details, 'operation': 'capture'})
                    backup._write(resume_path, capture)
                    self.assertEqual(backup.resume_pending(capture_only=True, operation_id=operation), {'state': 'idle'})
                    controller.assert_not_called()
                    self.assertEqual(resume_path.read_bytes(), capture)
                    self.assertEqual(backup.resume_pending(capture_only=True), {'state': 'recovered'})
                    operate.assert_called_once_with('start', list(reversed(services)))
                    self.assertFalse(resume_path.exists())

    def test_resume_commit_cleans_directory_even_if_its_journal_was_already_removed(self):
        journal = {'suffix': '0' * 16}
        _, previous = backup._database_names(journal)
        directory = self.control / 'transaction'
        directory.mkdir(mode=0o700)
        backup._write(directory / 'rollback.json', backup._json(journal))
        cleanup = self.control / 'transaction-committed'

        def interrupt_cleanup(path):
            self.assertEqual(path, cleanup)
            (path / 'rollback.json').unlink()
            raise OSError('interrupted')

        with patch.object(backup, 'Postgres', return_value=self.postgres):
            with patch.object(shutil, 'rmtree', side_effect=interrupt_cleanup):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    backup._commit(self.control)
            self.assertTrue(cleanup.is_dir())
            self.assertFalse(directory.exists())
            self.assertEqual(backup._resume_worker('native', self.control), {'state': 'committed'})
        self.postgres.drop.assert_called_once_with(previous)
        self.assertFalse(cleanup.exists())

    def test_resume_without_verification_keeps_fresh_target_for_another_attempt(self):
        services = ['nginx.service']
        operate = Mock()
        backup._write(self.control / 'prepared.json', b'{}')
        backup._write(self.control / backup.EQUIPMENT_RECOVERY, backup._json({
            'state': 'equipment_pending', 'snapshot_id': 'a' * 64, 'mode': 'native'}))
        backup._write(self.control / 'resume.json', backup._json({
            'mode': 'native', 'services': services, 'operation': 'restore', 'equipment_state': 'suspended'}))
        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_service_controller', return_value=(services, operate, None)):
            self.assertEqual(backup.resume_pending(), {'state': 'recovered'})
        self.assertTrue((self.control / 'prepared.json').is_file())
        self.assertFalse((self.control / 'resume.json').exists())
        self.assertNotIn('data_restored', backup._equipment_recovery(self.control))

    def test_resume_cannot_use_an_old_preparation_that_might_import_equipment_trust(self):
        backup._write(self.control / 'prepared.json', b'{}')
        resume_path = self.control / 'resume.json'
        backup._write(resume_path, backup._json({'mode': 'native', 'services': [], 'operation': 'restore'}))
        with patch.object(backup, 'CONTROL_DIR', self.control), patch.object(backup, '_service_controller') as controller:
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.resume_pending()
        controller.assert_not_called()
        self.assertTrue(resume_path.is_file())


class EquipmentConfirmationTests(BackupFixture):
    def setUp(self):
        super().setUp()
        self.options = dict(snapshot_id='a' * 64, deployment_id='f0' * 6, device_uid='f1' * 6,
                            api_fingerprint='b' * 64, mqtt_fingerprint='c' * 64)
        self.provisional = 'd' * 64

    def suspend(self, mode, *, data_restored=False):
        pending = dict(state='equipment_pending', mode=mode, snapshot_id=self.options['snapshot_id'])
        if data_restored:
            pending['data_restored'] = True
        path = self.control / backup.EQUIPMENT_RECOVERY
        backup._write(path, backup._json(pending))
        return path

    def test_equipment_status_requires_current_committed_receipt_in_each_mode(self):
        snapshot = self.options['snapshot_id']
        operation, later = '1' * 32, '2' * 32
        checks = dict.fromkeys(backup.RUNTIME_CHECKS, True)
        receipt = backup._verified_receipt(snapshot, checks, 'suspended')
        for mode, installation in (('native', 'installation.json'), ('compose', 'compose-installation.json')):
            with self.subTest(mode=mode):
                self.control = self.root / mode
                self.control.mkdir(mode=0o700)
                backup._write(self.control / installation, b'{}')
                query = dict(operation_id=operation, snapshot_id=snapshot, mode=mode)
                with patch.object(backup, 'CONTROL_DIR', self.control), \
                        patch.object(backup, 'BOOTSTRAP_STATE', self.control), \
                        patch.object(backup, '_service_controller') as controller, \
                        patch.object(backup, '_compose_job') as worker:
                    pending = self.suspend(mode)
                    state = dict(state='equipment_pending', snapshot_id=snapshot, mode=mode, equipment_state='suspended')
                    self.assertEqual(backup.equipment_status(), state)
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.equipment_status(**query)
                    self.suspend(mode, data_restored=True)
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.equipment_status(**query)

                    self.suspend(mode)
                    backup._record_restored_operation(self.control, operation, receipt)
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.equipment_status(**query)
                    self.suspend(mode, data_restored=True)
                    for marker in ('prepared.json', 'bootstrap-ready.json', 'resume.json', 'transaction',
                                   'transaction-committed'):
                        unfinished = self.control / marker
                        backup._write(unfinished, b'{}')
                        with self.subTest(marker=marker), self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                            backup.equipment_status(**query)
                        unfinished.unlink()

                    proof = dict(restored_operation_id=operation, data_restored=True, checks=checks)
                    self.assertEqual(backup.equipment_status(**query), state | proof)
                    self.assertEqual(backup.equipment_status(), state)
                    receipt_path = self.control / 'restore-receipts' / (operation + '.json')
                    backup._write(receipt_path, backup._json(receipt | {'checks': checks | {'mqtt': False}}))
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_transaction_invalid'):
                        backup.equipment_status(**query)
                    backup._write(receipt_path, backup._json(receipt))
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.equipment_status(**(query | {'mode': 'compose' if mode == 'native' else 'native'}))
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                        backup.equipment_status(**(query | {'snapshot_id': 'f' * 64}))

                    directory = self.control / 'equipment-receipts'
                    directory.mkdir(mode=0o700)
                    completed = backup._equipment_confirmation(mode, *(self.options[name] for name in backup.EQUIPMENT_FIELDS))
                    backup._write(directory / (snapshot + '.json'), backup._json(completed))
                    backup._write(directory / 'current.json', backup._json({'snapshot_id': snapshot}))
                    pending.unlink()
                    self.assertEqual(backup.equipment_status(**query), completed | proof)
                    self.assertEqual(backup.equipment_status(), completed)

                    backup._record_restored_operation(self.control, later, receipt)
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                        backup.equipment_status(**query)
                controller.assert_not_called()
                worker.assert_not_called()

    def test_equipment_status_rejects_noncanonical_or_incomplete_receipt_query(self):
        valid = dict(operation_id='1' * 32, snapshot_id=self.options['snapshot_id'], mode='native')
        for change in ({'operation_id': None}, {'operation_id': 'A' * 32}, {'snapshot_id': None},
                       {'snapshot_id': 'a' * 63}, {'mode': None}, {'mode': 'container'}):
            with self.subTest(change=change), self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_invalid'):
                backup.equipment_status(**(valid | change))

    def test_scoped_confirmation_rechecks_the_current_operation_after_status(self):
        pending = self.suspend('native', data_restored=True)
        backup._write(self.control / 'installation.json', b'{}')
        options = dict(mode='native', operation_id='1' * 32)
        snapshot = self.options['snapshot_id']
        receipt = backup._verified_receipt(snapshot, dict.fromkeys(backup.RUNTIME_CHECKS, True), 'suspended')
        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, 'BOOTSTRAP_STATE', self.control), \
                patch.object(backup, '_verify_reenrolled_gateway') as verify:
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_invalid'):
                backup.confirm_equipment(**(options | {'operation_id': 'not-valid'}), **self.options)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.confirm_equipment(**options, **self.options)
            backup._record_restored_operation(self.control, options['operation_id'], receipt)
            self.assertEqual(backup.equipment_status(snapshot_id=snapshot, **options)['equipment_state'], 'suspended')
            backup._record_restored_operation(self.control, '2' * 32, receipt)
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                backup.confirm_equipment(**options, **self.options)
            self.assertTrue(pending.exists())
            verify.assert_not_called()

            current = options | {'operation_id': '2' * 32}
            result = backup.confirm_equipment(**current, **self.options)
            self.assertEqual(result['equipment_state'], 'gateway_reenrolled')
            self.assertFalse(pending.exists())
            self.assertEqual(backup.confirm_equipment(**current, **self.options), result)
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                backup.confirm_equipment(**options, **self.options)
            self.assertEqual(backup.confirm_equipment(mode='native', **self.options), result)
            verify.assert_called_once()

    def test_confirmation_only_advances_a_committed_matching_recovery(self):
        pending = self.suspend('native')
        with patch.object(backup, 'CONTROL_DIR', self.control), \
                patch.object(backup, '_verify_reenrolled_gateway') as verify, \
                patch.object(backup, '_service_controller') as controller:
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.confirm_equipment(mode='native', **self.options)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.capture(self.stage, mode='native')
            self.suspend('native', data_restored=True)
            for change in ({'snapshot_id': 'e' * 64}, {'mode': 'compose'}, {'device_uid': '0' * 12},
                           {'api_fingerprint': self.options['mqtt_fingerprint']}):
                with self.subTest(change=change), self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                    backup.confirm_equipment(**({'mode': 'native', **self.options} | change))
            backup._write(self.control / 'resume.json', b'{}')
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.confirm_equipment(mode='native', **self.options)
        verify.assert_not_called()
        controller.assert_not_called()
        self.assertTrue(pending.is_file())

    def test_native_confirmation_recovers_interrupted_marker_removal(self):
        pending = self.suspend('native', data_restored=True)
        result = dict(state='gateway_reenrolled', equipment_state='gateway_reenrolled', mode='native', **self.options)
        with patch.object(backup, 'CONTROL_DIR', self.control), patch.object(backup, '_verify_reenrolled_gateway') as verify:
            with patch.object(Path, 'unlink', autospec=True, side_effect=self.interrupt(pending)):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    backup.confirm_equipment(mode='native', **self.options)
            self.assertEqual(backup.equipment_status()['equipment_state'], 'suspended')
            self.assertEqual(backup.confirm_equipment(mode='native', **self.options), result)
            self.assertEqual(backup.confirm_equipment(mode='native', **self.options), result)
            self.assertEqual(backup.equipment_status(), result)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.confirm_equipment(mode='native', **(self.options | {'device_uid': 'f2' * 6}))
            with patch.object(backup, '_service_controller', return_value=([], Mock(), None)), \
                    patch.object(backup, '_capture', return_value={'captured': True}):
                self.assertEqual(backup.capture(self.stage, mode='native'), {'captured': True})
        verify.assert_called_once_with('native', {name: self.options[name] for name in backup.EQUIPMENT_FIELDS[1:]})
        self.assertFalse(pending.exists())

    @staticmethod
    def interrupt(target):
        unlink = Path.unlink

        def attempting(path, *args, **kwargs):
            if path == target:
                raise OSError('interrupted')
            return unlink(path, *args, **kwargs)

        return attempting

    def test_compose_uses_worker_and_requires_positive_acknowledgement(self):
        pending = self.suspend('compose', data_restored=True)
        with patch.object(backup, 'CONTROL_DIR', self.control), patch.object(backup, '_compose', return_value=['compose']), \
                patch.object(backup, '_compose_job', side_effect=({}, {'verified': True})) as worker:
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.confirm_equipment(mode='compose', **self.options)
            self.assertTrue(pending.is_file())
            result = backup.confirm_equipment(mode='compose', **self.options)
        self.assertEqual(result['equipment_state'], 'gateway_reenrolled')
        self.assertEqual(result['mode'], 'compose')
        self.assertFalse(pending.exists())
        self.assertEqual(worker.call_count, 2)
        worker.assert_called_with(['compose'], 'confirm-equipment',
                                  options={name: self.options[name] for name in backup.EQUIPMENT_FIELDS[1:]})

    def test_worker_verifies_the_installed_bootstrap_certificate_as_the_api_account(self):
        options = {name: self.options[name] for name in backup.EQUIPMENT_FIELDS[1:]}
        for mode, path, python in (
                ('native', backup.BOOTSTRAP_STATE / 'gateways' / self.options['deployment_id'] / 'client.pem',
                 '/opt/modulinkr/api/.venv/bin/python'),
                ('compose', Path('/etc/modulinkr/bootstrap/gateway.pem'), '/opt/modulinkr/.venv/bin/python')):
            with self.subTest(mode=mode), patch.object(backup, '_read', return_value=b'pem') as read, \
                    patch.object(backup, '_command', side_effect=(b'der', b'')) as command:
                backup._verify_reenrolled_gateway(mode, options)
            read.assert_called_once_with(path, 65536)
            self.assertEqual(command.call_args.args[:6], ('runuser', '-u', 'modulinkr-api', '--', python, '-I'))
            self.assertEqual(backup._decode(command.call_args.kwargs['input']), {
                **options, 'provisional_fingerprint': hashlib.sha256(b'der').hexdigest()})

    def test_registry_requires_both_credentials_publisher_provisional_revocation_and_current_policy(self):
        path = self.root / 'identities.sqlite'
        status_path = self.root / 'policy.json'
        registry = IdentityRegistry(path)
        deployment, uid = self.options['deployment_id'], self.options['device_uid']
        api_fingerprint, mqtt_fingerprint = self.options['api_fingerprint'], self.options['mqtt_fingerprint']
        with registry.connection() as conn:
            conn.executemany('INSERT INTO certificates VALUES (?,?,?,?,?,?,?,?)', (
                (self.provisional, '1', deployment, deployment, 'gateway_api', 'fixture', 4_102_444_800, 15),
                (api_fingerprint, '2', uid, deployment, 'gateway_api', 'fixture', 4_102_444_800, None),
                (mqtt_fingerprint, '3', uid, deployment, 'gateway_mqtt', 'fixture', 4_102_444_800, None)))
            conn.execute('''INSERT INTO gateway_replacements VALUES
                ('operation',?,?,?,'api','mqtt','challenge',40,20,'api','mqtt','activated')''', (deployment, deployment, uid))
            conn.execute("INSERT INTO mqtt_bindings VALUES (?,'gateway_mqtt',?,255)", (uid, deployment))
        bindings, delegations, revoked, _ = mqtt_policy.policy_snapshot(path)
        status = {'applied': True, 'pending_revocations': 0, 'observed_at': 21,
                  'revocation_digest': mqtt_policy.revocation_digest(entry['fingerprint'] for entry in revoked),
                  'digest': hashlib.sha256(mqtt_policy.render_acl(bindings, delegations).encode()).hexdigest()}
        payload = {**self.options, 'provisional_fingerprint': self.provisional}
        settings = SimpleNamespace(registry_path=path, mqtt_policy_status_file=status_path)
        modules = {'api': api, 'api.configuration': configuration, 'api.mqtt_policy': mqtt_policy}

        def check(**values):
            with patch.object(configuration.Settings, 'from_environment', return_value=settings), \
                    patch.dict(sys.modules, modules), patch.object(sys, 'path', sys.path.copy()), \
                    patch.object(sys, 'stdin', io.StringIO(json.dumps(payload | values))):
                exec(backup._EQUIPMENT_POLICY_PROOF, {})

        status_path.write_text(json.dumps(status))
        check()
        for values in ({'api_fingerprint': 'e' * 64}, {'mqtt_fingerprint': api_fingerprint}, {'device_uid': deployment}):
            with self.subTest(values=values), self.assertRaises(SystemExit):
                check(**values)
        for issue in ({'pending_revocations': 1}, {'observed_at': 19}, {'revocation_digest': 'e' * 64},
                      {'digest': 'e' * 64}):
            status_path.write_text(json.dumps(status | issue))
            with self.subTest(issue=issue), self.assertRaises(SystemExit):
                check()
        status_path.write_text(json.dumps(status))
        with registry.connection() as conn:
            conn.execute('UPDATE mqtt_bindings SET publisher_id=254')
        with self.assertRaises(SystemExit):
            check()
        with registry.connection() as conn:
            conn.execute('UPDATE mqtt_bindings SET publisher_id=255')
            conn.execute('UPDATE certificates SET revoked_at=NULL WHERE fingerprint=?', (self.provisional,))
        with self.assertRaises(SystemExit):
            check()


if __name__ == '__main__':
    unittest.main()
