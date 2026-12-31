"""Pruebas de revisiones confirmadas, alcance por despliegue y restauración."""
from contextlib import closing, nullcontext
import os
from pathlib import Path
import secrets
import shlex
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote, urlencode

from fastapi.testclient import TestClient
import psycopg2
from psycopg2.pool import ThreadedConnectionPool

from test_postgres_queries import PostgresAdapter, PostgresCursor, PostgresLease, PostgresProcess
from test_security import CertificateFactory

from api.app import create_app
from api.configuration import Settings
from api.database import Database
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.node_config_store import NodeConfigKey
from backup_snapshot import capture_gateway, merge_gateway_database
from buffer import GatewayBuffer
from node_config_outbox import OUTBOX_TABLE, NodeConfigOutbox

DEPLOYMENT = 'aabbccddeeff'
OTHER_DEPLOYMENT = 'aabbccddee00'
DEVICE = 'aabbccddee11'
REPLACEMENT = 'aabbccddee22'
PATH = '/api/v1/node-configurations/1/revisions'
POSTGRES_BIN = os.environ.get('MODULINKR_TEST_POSTGRES_BIN')
PGLITE_AVAILABLE = os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node')
API_DIRECTORY = Path(__file__).resolve().parents[1]


class ByteaCursor(PostgresCursor):
    def execute(self, statement, params=()):
        super().execute(statement, params)
        for row in self.rows:
            for index, column in enumerate(row):
                if isinstance(column, dict) and set(column) == {'bytes'}:
                    row[index] = bytes.fromhex(column['bytes'])


class RevisionLease(PostgresLease):
    def cursor(self, *args, **kwargs):
        super().cursor(*args, **kwargs)
        return ByteaCursor(self.owner.process)


class RevisionDatabase(PostgresAdapter):
    def connection(self, deployment):
        return RevisionLease(self, deployment)


class NativePostgres:
    def __init__(self, root):
        self.binaries = Path(POSTGRES_BIN)
        self.data = root / 'pg-data'
        self.socket = root / 'pg-socket'
        self.socket.mkdir(mode=0o700)
        self.options = {'host': str(self.socket), 'dbname': 'postgres', 'connect_timeout': 3}
        self.started = False

    def _command(self, name, *args):
        subprocess.run([str(self.binaries / name), *map(str, args)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45)

    def start(self):
        self._command('initdb', '-D', self.data, '--username=postgres',
                      '--auth-local=trust', '--auth-host=reject', '--no-instructions')
        self._command('pg_ctl', '-D', self.data, '-l', self.data.parent / 'postgres.log',
                      '-o', "-h '' -k " + shlex.quote(str(self.socket)), '-w', 'start')
        self.started = True
        with closing(self.connect('postgres')) as conn:
            conn.autocommit = True
            with conn.cursor() as cursor:
                migrations = API_DIRECTORY.parent / 'db' / 'migrations'
                for migration in sorted(migrations.glob('*.sql')):
                    cursor.execute(migration.read_text())
                cursor.execute((API_DIRECTORY / 'database_role.sql').read_text())

    def connect(self, user):
        return psycopg2.connect(user=user, **self.options)

    def database(self, settings):
        pool = ThreadedConnectionPool(1, settings.pool_size, user='modulinkr-api', **self.options)
        return Database(settings, pool=pool)

    def query(self, statement):
        with closing(self.connect('modulinkr-api')) as conn, conn.cursor() as cursor:
            cursor.execute(statement)
            return {'rows': cursor.fetchall()}

    def close(self):
        if self.started:
            self._command('pg_ctl', '-D', self.data, '-m', 'fast', '-w', 'stop')


def snapshot(operation=1, expected=0, *, credentials=True, device=DEVICE, deployment=DEPLOYMENT,
             previous_device=None, name='Sensor'):
    security = {'enabled': True}
    nbiot = {'apn': 'carrier.example'}
    if credentials:
        security['key'] = 'a1' * 16
        nbiot['apn_user'] = 'fixture-user'
        nbiot['apn_pass'] = 'fixture-apn'
    return dict(operation_id=f'{operation:032x}', device_uid=device, expected_revision=expected,
                credentials_complete=credentials, previous_device_uid=previous_device, configuration={
                    'schema_version': '3.8',
                    'node': {'id': 1, 'name': name, 'type': 'super_node', 'deployment_id': deployment},
                    'transport': {'lora': {'security': security}, 'mesh': {}, 'nbiot': nbiot,
                                  'mqtt': {'authentication': 'client_certificate'}},
                    'modbus': {},
                })


class NodeConfigKeyTests(unittest.TestCase):
    def test_existing_key_survives_initialization_and_requires_protected_file(self):
        with TemporaryDirectory() as area:
            path = Path(area) / 'node-config.key'
            storage = NodeConfigKey(path)
            first = storage.read(create=True)
            self.assertEqual(len(first), 32)
            self.assertEqual(storage.read(create=True), first)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.chmod(0o644)
            with self.assertRaisesRegex(ApiError, 'node_configuration_key_unavailable'):
                storage.read(create=True)
            path.unlink()
            path.symlink_to(Path(area) / 'other')
            with self.assertRaisesRegex(ApiError, 'node_configuration_key_unavailable'):
                storage.read(create=True)
            self.assertFalse(path.resolve().exists())


@unittest.skipUnless(POSTGRES_BIN or PGLITE_AVAILABLE, 'PostgreSQL temporal no configurado')
class NodeConfigRevisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.factory = CertificateFactory()

    def setUp(self):
        # La ruta completa del socket de PostgreSQL debe caber en la dirección Unix de macOS.
        directory = TemporaryDirectory(prefix='modulinkr-node-config-test-', dir='/tmp' if POSTGRES_BIN else None)
        self.addCleanup(directory.cleanup)
        self.key_path = Path(directory.name) / 'node-config.key'
        settings = Settings(str(Path(directory.name) / 'registry.sqlite'), secrets.token_urlsafe(48))
        registry = IdentityRegistry(settings.registry_path)
        if POSTGRES_BIN:
            self.pg = NativePostgres(Path(directory.name))
            self.addCleanup(self.pg.close)
            self.pg.start()
            self.database = self.pg.database(settings)
            self.addCleanup(self.database.close)
        else:
            self.pg = PostgresProcess()
            self.addCleanup(self.pg.close)
            self.pg.query('SET SESSION AUTHORIZATION postgres')
            self.pg.execute_script((API_DIRECTORY / 'database_role.sql').read_text())
            self.pg.query('SET SESSION AUTHORIZATION "modulinkr-api"')
            self.database = RevisionDatabase(self.pg)
        self.management = Mock()
        self.management.store.connection.side_effect = nullcontext

        def actor(token, gateway, conn, *, admin):
            if token != 'admin-session' or not admin:
                raise ApiError(403, 'user_administration_required')

        self.management.actor.side_effect = actor
        app = create_app(settings, self.database, registry, user_management=self.management)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.headers = {}
        for deployment, gateway in [(DEPLOYMENT, 'aabbccddee77'), (OTHER_DEPLOYMENT, 'aabbccddee88')]:
            certificate = self.factory.identity(gateway, 'gateway_api')
            registry.register(certificate, gateway, deployment, 'gateway_api')
            self.headers[deployment] = {'x-modulinkr-proxy-key': settings.proxy_secret,
                                        'x-modulinkr-client-verify': 'SUCCESS',
                                        'x-modulinkr-client-cert': quote(certificate)}

    def tearDown(self):
        if not POSTGRES_BIN:
            self.assertEqual(self.database.active, 0)

    def call(self, method, suffix='', *, data=None, admin=False, deployment=DEPLOYMENT):
        headers = self.headers[deployment].copy()
        if admin:
            headers['Authorization'] = 'Bearer admin-session'
        return self.client.request(method, PATH + suffix, headers=headers, json=data)

    def assert_api_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {'error': {'code': code}})

    def test_records_are_idempotent_and_the_deployment_identity_is_authoritative(self):
        first = self.call('POST', data=snapshot())
        self.assertEqual(first.status_code, 200, first.text)
        receipt = first.json()
        self.assertEqual(receipt['revision'], 1)
        self.assertEqual(receipt['device_uid'], DEVICE)
        self.assertEqual(self.call('POST', data=snapshot()).json(), receipt)
        self.assert_api_error(self.call('POST', data=snapshot(name='Other')), 409,
                              'node_configuration_operation_conflict')
        self.assert_api_error(self.call('POST', data=snapshot(2)), 409,
                              'node_configuration_revision_conflict')
        self.assert_api_error(self.call('POST', data=snapshot(2, 1, device=REPLACEMENT)), 409,
                              'node_configuration_device_mismatch')
        self.assertEqual(self.call('GET', deployment=OTHER_DEPLOYMENT).json(), {'revisions': [], 'recovery_enrollment': None})
        self.assert_api_error(self.call('POST', data=snapshot(), deployment=OTHER_DEPLOYMENT), 422,
                              'node_configuration_invalid')
        other = self.call('POST', data=snapshot(deployment=OTHER_DEPLOYMENT), deployment=OTHER_DEPLOYMENT)
        self.assertEqual(other.status_code, 200, other.text)
        self.assertEqual(other.json()['revision'], 1)

    def test_selected_backup_requires_the_exact_base_and_replays_its_receipt(self):
        first = self.call('POST', data=snapshot())
        self.assertEqual(first.status_code, 200, first.text)
        receipt = first.json()
        reference = {field: receipt[field] for field in ('revision', 'device_uid', 'operation_id', 'configuration_hash')}
        changed_identity = {**reference, 'operation_id': f'{9:032x}'}
        write = snapshot(2, 1, name='Selected configuration')
        self.assert_api_error(self.call('POST', data={**write, 'expected_backup': changed_identity}), 409,
                              'node_configuration_revision_conflict')
        self.assertEqual(self.call('GET').json()['revisions'], [receipt])

        selected = {**write, 'expected_backup': reference}
        created = self.call('POST', data=selected)
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()['revision'], 2)
        later = self.call('POST', data=snapshot(3, 2, name='Later configuration'))
        self.assertEqual(later.status_code, 200, later.text)

        repeated = self.call('POST', data=selected)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json(), created.json())
        self.assert_api_error(self.call('POST', data={**write, 'expected_backup': changed_identity}), 409,
                              'node_configuration_operation_conflict')
        self.assertEqual(self.call('GET').json()['revisions'], [later.json(), created.json(), receipt])

    def test_selected_backup_requires_a_complete_reference_to_the_previous_holder(self):
        first = self.call('POST', data=snapshot())
        self.assertEqual(first.status_code, 200, first.text)
        receipt = first.json()
        reference = {field: receipt[field] for field in ('revision', 'device_uid', 'operation_id', 'configuration_hash')}
        write = snapshot(2, 1, device=REPLACEMENT, previous_device=DEVICE)
        incomplete = {field: item for field, item in reference.items() if field != 'operation_id'}
        for invalid in (None, incomplete, {**reference, 'extra': True}, {**reference, 'revision': 2},
                        {**reference, 'device_uid': REPLACEMENT}, {**reference, 'device_uid': '0' * 12},
                        {**reference, 'operation_id': 'invalid'}, {**reference, 'configuration_hash': 'invalid'}):
            with self.subTest(reference=invalid):
                self.assert_api_error(self.call('POST', data={**write, 'expected_backup': invalid}), 422,
                                      'node_configuration_invalid')
        result = self.call('POST', data={**write, 'expected_backup': reference})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['device_uid'], REPLACEMENT)
        self.assertEqual(result.json()['revision'], 2)

    def test_registrations_preserve_history_and_protect_credentials(self):
        first = self.call('POST', data=snapshot())
        self.assertEqual(first.status_code, 200, first.text)
        candidate = snapshot(2, 1, credentials=False, name='Revised')
        candidate['configuration']['transport']['nbiot']['apn_pass'] = ''
        incomplete = self.call('POST', data=candidate)
        self.assertEqual(incomplete.status_code, 200, incomplete.text)
        self.assertTrue(incomplete.json()['credentials_complete'])
        self.assert_api_error(self.call('GET', '/2'), 401, 'user_identity_required')
        self.assert_api_error(self.call('POST', '/2/restore'), 401, 'user_identity_required')
        protected = self.call('GET', '/2', admin=True)
        self.assertEqual(protected.status_code, 200, protected.text)
        self.assertEqual(protected.headers['Cache-Control'], 'no-store')
        self.assertNotIn('fixture-apn', protected.text)
        self.assertNotIn('a1' * 16, protected.text)
        validated = self.call('POST', '/2/restore', admin=True)
        self.assertEqual(validated.status_code, 200, validated.text)
        self.assertEqual(validated.headers['Cache-Control'], 'no-store')
        self.assertEqual(validated.json()['configuration']['node']['name'], 'Revised')
        self.assertEqual(validated.json()['configuration']['transport']['nbiot']['apn_pass'], 'fixture-apn')

        replacement = self.call('POST', data=snapshot(3, 2, device=REPLACEMENT, previous_device=DEVICE))
        self.assertEqual(replacement.status_code, 200, replacement.text)
        self.assertEqual(self.call('GET', '?limit=2').json()['revisions'][0]['device_uid'], REPLACEMENT)
        self.assertEqual([r['revision'] for r in self.call('GET', '?before=3').json()['revisions']], [2, 1])
        self.assertEqual(self.call('GET', '/1', admin=True).json()['device_uid'], DEVICE)
        self.assertEqual(self.call('GET', '/1', admin=True).json()['configuration']['node']['name'], 'Sensor')

        result = self.pg.query('''
            SELECT configuration_redacted::text, encode(configuration_encrypted, 'hex')
            FROM modulinkr_configuration.node_config_revisions ORDER BY revision LIMIT 1
        ''')
        self.assertNotIn('fixture-apn', result['rows'][0][0])
        self.assertNotIn('fixture-apn'.encode(), bytes.fromhex(result['rows'][0][1]))

    def test_role_can_append_but_cannot_change_saved_revisions(self):
        result = self.pg.query('''
            SELECT has_table_privilege(current_user, 'modulinkr_configuration.node_config_revisions', 'SELECT'),
                   has_table_privilege(current_user, 'modulinkr_configuration.node_config_revisions', 'INSERT'),
                   has_table_privilege(current_user, 'modulinkr_configuration.node_config_revisions', 'UPDATE'),
                   has_table_privilege(current_user, 'modulinkr_configuration.node_config_revisions', 'DELETE'),
                   has_table_privilege(current_user, 'modulinkr_configuration.node_config_revisions', 'TRUNCATE')
        ''')
        self.assertEqual(tuple(result['rows'][0]), (True, True, False, False, False))

    def test_missing_key_does_not_destroy_existing_snapshots(self):
        recorded = self.call('POST', data=snapshot(credentials=False))
        self.assertEqual(recorded.status_code, 200, recorded.text)
        self.assertFalse(recorded.json()['credentials_complete'])
        self.assert_api_error(self.call('POST', '/1/restore', admin=True), 409,
                              'node_configuration_credentials_incomplete')
        second = self.call('POST', data=snapshot(2, 1))
        self.assertEqual(second.status_code, 200, second.text)
        self.key_path.unlink()
        self.assert_api_error(self.call('POST', data=snapshot(3, 2)), 503,
                              'node_configuration_key_unavailable')
        self.assert_api_error(self.call('POST', '/2/restore', admin=True), 503,
                              'node_configuration_key_unavailable')
        self.assertFalse(self.key_path.exists())
        self.assertEqual(len(self.call('GET').json()['revisions']), 2)

    def _restore_gateway_with_pending_configuration(self):
        root = self.key_path.parent
        stage = root / 'gateway-backup'
        stage.mkdir()
        source_db = root / 'original' / 'data.db'
        destination_db = root / 'restored' / 'data.db'
        for path in (source_db, destination_db):
            path.parent.mkdir()
            GatewayBuffer(str(path)).close()
        source = NodeConfigOutbox(source_db)
        calls = []
        for operation, name in ((1, 'Initial configuration'), (2, 'Configuration in the backup'), (3, 'Pending edit')):
            body = snapshot(operation, name=name)
            source.enqueue(DEPLOYMENT, 1, DEVICE, body['configuration'], credentials_complete=True,
                           operation_id=body['operation_id'])
            if operation < 3:
                self.assertEqual(self._deliver_restored_node_backup(source, calls)['state'], 'synced')
        self.assertEqual(calls, [('POST', None), ('GET', {'limit': 1, 'before': 2}), ('POST', None)])
        capture_gateway(stage, database=source_db, preferences=root / 'settings.json',
                        deployment_id=DEPLOYMENT, include_pending=True)
        result = merge_gateway_database(stage, database=destination_db, deployment_id=DEPLOYMENT)
        self.assertEqual(result[OUTBOX_TABLE], 1)
        restored = NodeConfigOutbox(destination_db)
        self.assertEqual(restored.status(DEPLOYMENT, 1)['confirmed']['operation_id'], f'{2:032x}')
        return restored

    def _deliver_restored_node_backup(self, outbox, calls, *, restoring=False):
        from cloud_client import CloudError
        import web_service

        def request(method, path, *, params=None, body=None, timeout):
            self.assertEqual(path, 'node-configurations/1/revisions')
            with web_service.setup_state.runtime_write_access(exclusive=True) as allowed:
                self.assertFalse(allowed)
            calls.append((method, params))
            response = self.call(method, '?' + urlencode(params) if params else '', data=body)
            if response.status_code != 200:
                raise CloudError(response.json()['error']['code'], response.status_code)
            return response.json()

        with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(outbox.db_path.parent / 'identity.json')}), \
                patch.object(web_service.node_backup_api, 'sync_queue', return_value=outbox), \
                patch.object(web_service.cloud_runtime, 'deployment_id', return_value=DEPLOYMENT), \
                patch.object(web_service.cloud_runtime, 'request', side_effect=request):
            if restoring:
                with web_service.setup_state.runtime_write_access(exclusive=True) as allowed:
                    self.assertTrue(allowed)
                    return web_service._deliver_node_backup()
            return web_service._deliver_node_backup()

    def test_gateway_replacement_keeps_pending_edit_when_same_revision_has_different_history(self):
        restored = self._restore_gateway_with_pending_configuration()
        # Se reproduce el punto de copia del Servidor antes de su segunda revisión.
        without_second_revision = '''DELETE FROM modulinkr_configuration.node_config_revisions
            WHERE revision = 2 AND node_id = 1 AND deployment_id = 'aabbccddeeff';'''
        if POSTGRES_BIN:
            with closing(self.pg.connect('postgres')) as connection, connection, connection.cursor() as cursor:
                cursor.execute(without_second_revision)
        else:
            self.pg.query('SET SESSION AUTHORIZATION postgres')
            self.pg.query(without_second_revision)
            self.pg.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        receipt = self.call('POST', data=snapshot(4, 1, name='Live branch'))
        self.assertEqual(receipt.status_code, 200, receipt.text)
        self.assertEqual(receipt.json()['revision'], 2)
        self.assertEqual(receipt.json()['device_uid'], DEVICE)

        calls = []
        self.assertIsNone(self._deliver_restored_node_backup(restored, calls, restoring=True))
        self.assertEqual(restored.status(DEPLOYMENT, 1)['pending']['state'], 'pending')
        self.assertEqual(calls, [])
        result = self._deliver_restored_node_backup(restored, calls)
        self.assertEqual((result['state'], result['code']), ('conflict', 'node_configuration_revision_conflict'))
        self.assertEqual(calls, [('GET', {'limit': 1, 'before': 3})])
        self.assertEqual([row['operation_id'] for row in self.call('GET').json()['revisions']], [f'{4:032x}', f'{1:032x}'])
        with closing(sqlite3.connect(restored.db_path)) as local:
            row = local.execute(f'SELECT encrypted FROM {OUTBOX_TABLE} WHERE operation_id=?', (f'{3:032x}',)).fetchone()
        self.assertIsInstance(row[0], bytes)

        self.assertTrue(restored.dismiss_conflict(DEPLOYMENT, 1, f'{3:032x}'))
        adopted = snapshot(5, 2, name='Explicitly selected configuration')
        restored.enqueue(DEPLOYMENT, 1, DEVICE, adopted['configuration'], credentials_complete=True,
                         operation_id=adopted['operation_id'], expected_revision=2)
        calls.clear()
        self.assertEqual(self._deliver_restored_node_backup(restored, calls)['state'], 'synced')
        self.assertEqual(calls, [('POST', None)])
        self.assertEqual(self.call('GET', '?limit=1').json()['revisions'][0]['operation_id'], adopted['operation_id'])

    def test_explicit_node_backup_rebases_automatic_delivery_after_server_restore(self):
        path = self.key_path.parent / 'queue' / 'data.db'
        path.parent.mkdir()
        GatewayBuffer(str(path)).close()
        outbox = NodeConfigOutbox(path)
        calls = []

        def enqueue(operation, **options):
            body = snapshot(operation, name=f'Configuration {operation}')
            return outbox.enqueue(DEPLOYMENT, 1, DEVICE, body['configuration'], credentials_complete=True,
                                  operation_id=body['operation_id'], **options)

        for operation in (1, 2, 3):
            enqueue(operation)
            self.assertEqual(self._deliver_restored_node_backup(outbox, calls)['state'], 'synced')
        self.assertEqual(outbox.status(DEPLOYMENT, 1)['confirmed']['revision'], 3)

        restore_point = '''DELETE FROM modulinkr_configuration.node_config_revisions
            WHERE revision > 1 AND node_id = 1 AND deployment_id = 'aabbccddeeff';'''
        if POSTGRES_BIN:
            with closing(self.pg.connect('postgres')) as connection, connection, connection.cursor() as cursor:
                cursor.execute(restore_point)
        else:
            self.pg.query('SET SESSION AUTHORIZATION postgres')
            self.pg.query(restore_point)
            self.pg.query('SET SESSION AUTHORIZATION "modulinkr-api"')

        base = self.call('GET', '?limit=1').json()['revisions'][0]
        reference = {key: base[key] for key in ('revision', 'device_uid', 'operation_id', 'configuration_hash')}
        adopted = enqueue(4, expected_revision=1, expected_backup=reference, source_operation_id=f'{40:032x}')
        calls.clear()
        self.assertEqual(self._deliver_restored_node_backup(outbox, calls)['state'], 'synced')
        self.assertEqual(outbox.status(DEPLOYMENT, 1)['confirmed']['operation_id'], adopted)
        self.assertEqual(calls, [('POST', None), ('GET', {'limit': 1})])

        subsequent = enqueue(5)
        calls.clear()
        self.assertEqual(self._deliver_restored_node_backup(outbox, calls)['state'], 'synced')
        self.assertEqual(calls, [('GET', {'limit': 1, 'before': 3}), ('POST', None)])
        remote = self.call('GET').json()['revisions']
        self.assertEqual([(entry['revision'], entry['operation_id']) for entry in remote],
                         [(3, subsequent), (2, adopted), (1, base['operation_id'])])

    def test_gateway_replacement_recovers_confirmed_receipt_after_further_server_revisions(self):
        restored = self._restore_gateway_with_pending_configuration()
        original_receipt = self.call('POST', data=snapshot(3, 2, name='Pending edit'))
        self.assertEqual(original_receipt.status_code, 200, original_receipt.text)
        self.assertEqual(self.call('POST', data=snapshot(5, 3, name='Further revision')).status_code, 200)
        calls = []
        result = self._deliver_restored_node_backup(restored, calls)
        self.assertEqual((result['state'], result['operation_id']), ('synced', f'{3:032x}'))
        self.assertEqual(calls, [('GET', {'limit': 1, 'before': 3}), ('POST', None)])
        state = restored.status(DEPLOYMENT, 1)
        self.assertEqual(state['confirmed']['configuration_hash'], original_receipt.json()['configuration_hash'])
        self.assertIsNone(state['pending'])
        self.assertEqual([row['revision'] for row in self.call('GET').json()['revisions']], [4, 3, 2, 1])
