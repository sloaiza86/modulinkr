"""Comprueba la instalación de MCP y la recuperación sin reactivar autorizaciones."""
from collections import Counter
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'server'), str(ROOT / 'server/api/tests')]

from deploy.server import backup_restore
from keycloak.https import proxy_configuration


DEPLOYMENT = '010203040506'
HOST = 'server.example.test'


class InstallationTests(unittest.TestCase):
    def test_new_snapshots_omit_mcp_grants_and_commands_but_keep_settings(self):
        with TemporaryDirectory() as runtime, patch.object(backup_restore.Postgres, '_run') as run:
            backup_restore.Postgres().dump('modulinkr', Path(runtime) / 'snapshot')
            self.assertIn('--exclude-table-data=modulinkr_mcp.clients', run.call_args.args)
            self.assertIn('--exclude-table-data=modulinkr_mcp.commands', run.call_args.args)
            self.assertIn('--exclude-table-data=modulinkr_mcp.activity', run.call_args.args)
            self.assertNotIn('--exclude-table-data=modulinkr_mcp.service', run.call_args.args)

    def test_installed_renderer_runs_without_the_source_tree(self):
        from api import install_native_update
        targets = {'api/mcp_install.py', 'api/mcp_identity.py', 'api/mcp_access.sql'}
        self.assertTrue(targets <= install_native_update.TARGETS)
        self.assertIn('modulinkr-external-mcp.service', install_native_update.OPTIONAL_UNITS)
        self.assertIn('!server/db/apply_migrations.sh', (ROOT / '.dockerignore').read_text().splitlines())
        with TemporaryDirectory() as runtime:
            (Path(runtime) / 'api').mkdir()
            for name in targets:
                shutil.copyfile(ROOT / 'server' / name, Path(runtime) / name)
            script = subprocess.check_output(
                [sys.executable, '-E', '-s', '-B', '-m', 'api.mcp_install', DEPLOYMENT, HOST, 'modulinkr'],
                cwd=runtime, text=True)
            self.assertIn('CREATE SCHEMA IF NOT EXISTS modulinkr_mcp;', script)
            self.assertIn(f"https://{HOST}/mcp", script)

    def test_signed_upgrade_accepts_only_the_managed_identity_site(self):
        from api.mcp_install import enable_proxy
        args = (HOST, 9080, '/etc/test/cert', '/etc/test/key')
        previous = proxy_configuration(*args)
        expected = proxy_configuration(*args, mcp=True)
        self.assertEqual(enable_proxy(previous, HOST), expected)
        self.assertEqual(enable_proxy(expected, HOST), expected)
        for text in (previous.replace('return 404', 'return 403'), previous + '# custom', ''):
            with self.assertRaisesRegex(ValueError, 'proxy_unmanaged'):
                enable_proxy(text, HOST)
        with self.assertRaisesRegex(ValueError, 'proxy_unmanaged'):
            enable_proxy(previous, 'other.example.test')

    def test_public_proxy_separates_mcp_connection_from_administration(self):
        conf = proxy_configuration(HOST, 9080, '/etc/test/cert', '/etc/test/key', mcp=True)
        self.assertIn('location = /mcp {', conf)
        self.assertIn('location = /.well-known/oauth-protected-resource/mcp {', conf)
        for path in ('/.well-known/oauth-authorization-server/realms/modulinkr', '/mcp/register', '/mcp/authorize'):
            self.assertIn('location = ' + path + ' {', conf)
        self.assertEqual(conf.count('proxy_pass http://127.0.0.1:8082;'), 5)
        self.assertNotIn('/internal/', conf)
        self.assertNotIn('/api/v1/', conf)
        self.assertNotIn('/admin/', conf)
        self.assertNotIn('/mcp', proxy_configuration(HOST, 9080, '/etc/test/cert', '/etc/test/key'))

    def test_container_expands_the_previous_site_without_overwriting_it(self):
        from api.mcp_install import identity_site
        with patch.object(sys, 'path', [str(ROOT / 'gateway/service'), *sys.path]):
            from deploy.server import container_runtime as runtime
        args = (HOST, 9080, '/etc/test/cert', '/etc/test/key', 'modulinkr')
        prefix = 'events {}\nhttp {\n# modulinkr-keycloak-https\n'
        earlier = prefix + identity_site(*args, mcp=True, discovery=False) + '\n}\n'
        with TemporaryDirectory() as name:
            state = Path(name)
            (state / 'install.json').write_text('{"hostname":"' + HOST + '"}')
            stored = state / 'nginx.conf'
            stored.write_text(earlier)
            with patch.multiple(runtime, KC_STATE=state, REVERSE_PROXY=stored), patch.object(runtime, 'save') as save:
                target = runtime.local_proxy()
            self.assertNotEqual(target, stored)
            save.assert_called_once_with(target, prefix + identity_site(*args, mcp=True) + '\n}\n')
            self.assertEqual(stored.read_text(), earlier)

    def test_native_and_container_share_the_same_runtime_and_restore_boundaries(self):
        for mode, name in (('native', 'external-mcp.env'), ('compose', 'mcp-deployment')):
            selection = backup_restore._selection(mode)
            self.assertTrue(selection.contains('etc/modulinkr/' + name))
            self.assertTrue(selection.contains('etc/modulinkr/mcp-applications/test.json'))
            self.assertTrue(selection.contains('etc/modulinkr/mcp-registrations/test.json'))
        unit = (ROOT / 'server/api/systemd/modulinkr-external-mcp.service').read_text()
        self.assertIn('User=modulinkr-mcp', unit)
        self.assertIn('-m api.mcp_service', unit)
        self.assertIn('modulinkr-external-mcp.service', backup_restore.NATIVE_SERVICES)
        self.assertIn('external-mcp', backup_restore.COMPOSE_SERVICES)
        compose = (ROOT / 'deploy/server/compose.yml').read_text()
        self.assertIn('command: [external-mcp]', compose)
        self.assertIn('command: [mcp-registration]', compose)
        self.assertIn('modulinkr-mcp-registration.service', backup_restore.NATIVE_SERVICES)
        self.assertIn('mcp-registration', backup_restore.COMPOSE_SERVICES)
        self.assertNotIn(':8082:8082', compose)
        self.assertIn('external-mcp', (ROOT / 'deploy/server/compose_bootstrap.py').read_text())
        self.assertIn("action == 'external-mcp'", (ROOT / 'deploy/server/container_runtime.py').read_text())
        self.assertIn('mcp_access.sql', (ROOT / 'server/install_api.sh').read_text())
        self.assertIn('requirements-mcp.txt', (ROOT / 'deploy/server/Dockerfile').read_text())
        self.assertIn('requirements-mcp.txt', (ROOT / 'server/install_api.sh').read_text())


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PGlite required')
class McpRestoreTests(unittest.TestCase):
    def setUp(self):
        from test_postgres_queries import PostgresProcess
        self.db = PostgresProcess()
        self.addCleanup(self.db.close)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.execute_script((ROOT / 'server/api/database_role.sql').read_text())

    def test_restart_preserves_explicit_grants_but_restoring_a_snapshot_revokes_them(self):
        from api.mcp_install import provision_sql
        from api.mcp_commands import claim
        from test_postgres_queries import PostgresCursor

        statement = provision_sql(DEPLOYMENT, HOST, 'modulinkr')
        self.db.execute_script(statement)
        snapshot = '''SELECT deployment,issuer,resource,enabled FROM modulinkr_mcp.service'''
        expected = [DEPLOYMENT, 'https://' + HOST + '/realms/modulinkr', 'https://' + HOST + '/mcp', False]
        self.assertEqual(self.db.query(snapshot)['rows'], [expected])
        self.authorize_points()
        self.db.execute_script(statement)
        self.assertTrue(self.db.query(snapshot)['rows'][0][-1])
        self.assertEqual(self.db.query('SELECT state FROM modulinkr_mcp.commands')['rows'], [['pending']])
        # Se reproduce la recuperación de una copia anterior a la revocación.
        self.db.execute_script('BEGIN; SAVEPOINT snapshot; DELETE FROM modulinkr_mcp.clients;')
        self.assertIsNone(claim(PostgresCursor(self.db), DEPLOYMENT)['command'])
        self.db.execute_script('ROLLBACK TO snapshot; COMMIT;')
        self.assertEqual(self.db.query('SELECT state FROM modulinkr_mcp.commands')['rows'], [['pending']])
        self.db.execute_script(backup_restore.MCP_RESTORE_POLICY)
        self.db.execute_script(backup_restore.MCP_RESTORE_POLICY)
        self.assertEqual(self.db.query(snapshot)['rows'], [expected])
        for table in ('clients', 'commands'):
            self.assertEqual(self.db.query('SELECT count(*)::int FROM modulinkr_mcp.' + table)['rows'], [[0]])
        self.db.query('UPDATE modulinkr_mcp.service SET enabled=true')
        self.assertIsNone(claim(PostgresCursor(self.db), DEPLOYMENT)['command'])

    def authorize_points(self):
        from api.mcp_commands import WriteCommands, points
        from api.reading_queries import QueryError, ReadAccess, ReadingQueries
        from consumer import identity_ingest
        from test_postgres_queries import PostgresCursor

        action = dict(id='pump', name='Bomba', device=0, signature=101, function='write_single_register',
                      type='int16', count=1, scale=1, offset=0, ui=dict(min=0, max=2, step=1))
        record = dict(schema_version='4.0', deployment_id=DEPLOYMENT, node_id=7, device_uid='aabbccddee07',
                      catalog_tag='0011223344556677', boot_id=1, name='Sensor', write_capable=True,
                      reads=[dict(id='temp', name='Temperatura', unit='C', device=0),
                             dict(id='hum', name='Humedad', unit='%', device=0)],
                      writes=[action, dict(action, id='other')])
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        stats = Counter()
        identity_ingest.register(self.db, 7, record, stats)
        self.assertEqual(stats['reg_ok'], 1)
        self.db.execute_script('SET SESSION AUTHORIZATION "modulinkr-api"; SET search_path=ml_010203040506,pg_catalog;')
        cursor = PostgresCursor(self.db)
        keys = {point['entry_id']: key for key, point in points(cursor).items()}
        client = 'mcp_' + 'a' * 24
        cursor.execute("""INSERT INTO modulinkr_mcp.clients
            (client_id,deployment,name,oauth_client_id,subject,read_points,write_points,created_at)
            VALUES(%s,%s,'Fixture','client','operator',ARRAY[%s],ARRAY[%s],1)""",
            (client, DEPLOYMENT, keys['temp'], keys['pump']))
        self.db.execute_script('UPDATE modulinkr_mcp.service SET enabled=true; SET SESSION AUTHORIZATION "modulinkr-mcp";')
        cursor.execute('SELECT read_points,write_points FROM modulinkr_mcp.clients WHERE client_id=%s', (client,))
        reads, writes = cursor.fetchone()
        readings = ReadingQueries(cursor, ReadAccess(frozenset(reads), False))
        commands = WriteCommands(cursor, client, writes)
        self.assertEqual([p['point_key'] for p in readings.list_points()['points']], [keys['temp']])
        self.assertEqual([p['point_key'] for p in commands.list_write_points()['points']], [keys['pump']])
        deadline = int(time.time()) + 60
        with self.assertRaisesRegex(QueryError, 'point_unavailable'):
            commands.write_point(keys['other'], 'other', 1, deadline)
        self.assertEqual(commands.write_point(keys['pump'], 'pump', 1, deadline)['state'], 'pending')
        self.db.query('SET SESSION AUTHORIZATION postgres')

    def test_restore_with_no_mcp_tables_does_not_create_grants(self):
        self.db.execute_script(backup_restore.MCP_RESTORE_POLICY)
        self.assertEqual(self.db.query("SELECT to_regclass('modulinkr_mcp.clients')")['rows'], [[None]])

    def test_container_provisioning_assigns_ingestion_and_reader_privileges_to_distinct_roles(self):
        from api.mcp_install import provision_sql
        self.db.execute_script('''CREATE ROLE modulinkr_consumer LOGIN;
            GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO modulinkr_consumer;''')
        self.db.execute_script(provision_sql(DEPLOYMENT, HOST, 'modulinkr_consumer'))
        self.assertEqual(self.db.query("""SELECT
            has_table_privilege('modulinkr_consumer','ml_010203040506.samples','INSERT'),
            has_table_privilege('modulinkr-mcp','ml_010203040506.samples','SELECT'),
            has_table_privilege('modulinkr-mcp','ml_010203040506.samples','INSERT,UPDATE,DELETE'),
            has_column_privilege('modulinkr-mcp','modulinkr_mcp.commands','value','INSERT'),
            has_column_privilege('modulinkr-mcp','modulinkr_mcp.commands','state','UPDATE')
            """)['rows'], [[True, True, False, True, False]])
