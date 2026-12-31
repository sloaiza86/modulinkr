"""Verifica las restricciones del túnel con claves y bases de datos efímeras."""
import asyncio
from contextlib import closing
import os
from pathlib import Path
import secrets
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import asyncssh
import psycopg2
from psycopg2.extensions import encrypt_password

from api import external_database as routes, query_access as service
from api.errors import ApiError

ROOT = Path(__file__).resolve().parents[2]
DEPLOYMENT = '010203040506'


class AccessTests(unittest.TestCase):
    def test_only_valid_public_keys_and_stable_fingerprints(self):
        key = asyncssh.generate_private_key('ssh-ed25519')
        text = key.export_public_key().decode().strip()
        self.assertEqual(routes.fingerprint(text + ' lector'), key.get_fingerprint())
        for invalid in [text + '\n' + text, 'invalid', 'ssh-ed25519 bad', key.export_private_key().decode(),
                        asyncssh.generate_private_key('ssh-rsa', key_size=2048).export_public_key().decode()]:
            with self.assertRaises(ApiError):
                routes.fingerprint(invalid)

    def test_preserve_private_host_identity(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'host-key'
            self.assertEqual(service.identity(path).get_fingerprint(), service.identity(path).get_fingerprint())
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                service.identity(path)

    def test_restricted_destination_and_authentication(self):
        policy = service.Policy()
        ssh = service.QueryServer(policy, 'modulinkr')
        key = asyncssh.generate_private_key('ssh-ed25519')
        policy.update({key.get_fingerprint(): 'reader'})
        self.assertFalse(ssh.validate_public_key('other', key))
        self.assertTrue(ssh.validate_public_key(service.USER, key))
        self.assertFalse(ssh.connection_requested('localhost', 5432, '', 0))
        self.assertFalse(ssh.connection_requested('127.0.0.1', 22, '', 0))
        self.assertTrue(callable(ssh.connection_requested('127.0.0.1', 5432, '', 0)))
        self.assertFalse(ssh.session_requested())
        self.assertFalse(ssh.server_requested('127.0.0.1', 8080))


@unittest.skipUnless(os.environ.get('MODULINKR_QUERY_TEST_BIN'), 'postgres_test_bin_required')
class PostgreSQLTests(unittest.TestCase):
    def setUp(self):
        binaries = Path(os.environ['MODULINKR_QUERY_TEST_BIN'])
        home = Path(self.enterContext(TemporaryDirectory()))
        self.home = str(home)
        self.port = free_port()
        cluster = home / 'data'
        subprocess.run([binaries / 'initdb', '-U', 'postgres', '-D', cluster, '--no-locale', '-E', 'UTF8',
                        '--auth-local=trust', '--auth-host=scram-sha-256'], stdout=subprocess.DEVNULL, check=True)
        subprocess.run([binaries / 'pg_ctl', '-D', cluster, '-l', home / 'log', '-w', 'start',
                        '-o', f'-k {home} -h 127.0.0.1 -p {self.port}'], check=True)
        self.addCleanup(subprocess.run, [binaries / 'pg_ctl', '-D', cluster, '-w', 'stop', '-m', 'fast'], check=True)
        admin = self.local('postgres')
        with admin.cursor() as cursor:
            for migration in sorted((ROOT / 'db/migrations').glob('*.sql')):
                cursor.execute(migration.read_text())
            cursor.execute("SELECT public.ensure_modulinkr_deployment(%s)", (DEPLOYMENT,))
            cursor.execute("SELECT public.ensure_modulinkr_events('aaaaaaaaaaaa')")
            cursor.execute('''INSERT INTO ml_010203040506.nodes(node_id, name) VALUES(7,'test');
                INSERT INTO ml_010203040506.channels(node_id,read_id,name,position) VALUES(7,'power','Power',0);
                INSERT INTO ml_010203040506.samples(origin,ts,seq,source,device_uid,boot_id,catalog_tag,read_statuses)
                VALUES(7,now(),1,'lora','000000000007',1,'0000000000000001','[0,4]');
                INSERT INTO ml_010203040506.identity_catalogs VALUES
                   ('000000000007','0000000000000001',7,ARRAY[1],
                    '{"name":"Lab","reads":[{"device":0,"slave_id":5}],"raw_modbus":{"devices":[{"name":"Meter"}]}}');
                UPDATE ml_010203040506.channels SET position=1;
                INSERT INTO ml_010203040506.sample_values VALUES(1,1,25.5)''')
            for script in ('database_role.sql', 'query_access.sql', 'query_access.sql'):
                cursor.execute((ROOT / 'api' / script).read_text())
        self.api = self.local('modulinkr-api')

    def local(self, user):
        conn = self.enterContext(closing(psycopg2.connect(host=self.home, port=self.port, user=user, dbname='postgres')))
        conn.autocommit = True
        return conn

    def test_api_authorization_single_delivery_and_alarm_projection(self):
        from contextlib import nullcontext
        from fastapi.testclient import TestClient
        from psycopg2.pool import ThreadedConnectionPool
        from unittest.mock import Mock
        from urllib.parse import quote

        from api.alarm_worker import publish_episodes
        from api.app import create_app
        from api.configuration import Settings
        from api.database import Database
        from api.identities import IdentityRegistry
        from test_security import CertificateFactory, LocalIssuer

        pool = ThreadedConnectionPool(1, 4, host=self.home, port=self.port, user='modulinkr-api', dbname='postgres')
        factory = CertificateFactory()
        root = Path(self.home) / 'root.pem'
        root.write_text(factory.root())
        settings = Settings(str(root.with_name('registry.sqlite')), secrets.token_hex(32), ca_root=str(root))
        registry = IdentityRegistry(settings.registry_path)
        database = Database(settings, pool)
        management = Mock()
        management.store.connection.side_effect = lambda: nullcontext(None)
        management.actor.return_value = {'profile': {'administrator': True}, 'user': {'id': 'test'}}
        app = create_app(settings, database, registry, LocalIssuer(factory),
                         user_management=management, mqtt_endpoint=dict(host='db.example.invalid'))
        api = self.enterContext(TestClient(app))
        certificate = factory.identity(DEPLOYMENT, 'gateway_api')
        registry.register(certificate, DEPLOYMENT, DEPLOYMENT, 'gateway_api')
        path = '/api/v1/external-database'
        headers = {'x-modulinkr-proxy-key': settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                   'x-modulinkr-client-cert': quote(certificate), 'authorization': 'Bearer fixture'}
        key = asyncssh.generate_private_key('ssh-ed25519')
        body = dict(name='BI', public_key=key.export_public_key().decode())
        self.assertIn(api.get(path + '/status').status_code, [401, 403])
        response = api.get(path + '/status', headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['available'])
        self.assertEqual(management.actor.call_args.kwargs['permissions'], ('integrations.database.view',))
        self.assertEqual(api.post(path + '/clients', json=body, headers=headers).status_code, 503)
        self.assertEqual(api.post(path + '/clients', json=dict(body, public_key='bad'), headers=headers).status_code, 400)
        self.assertEqual(self.sync(False), {})
        created = api.post(path + '/clients', json=body, headers=headers)
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.headers['Cache-Control'], 'no-store')
        result = created.json()
        self.assertTrue(result['status']['enabled'])
        self.assertEqual(management.actor.call_args.kwargs['permissions'], ('integrations.database.credentials',))
        with patch.object(management.actor, 'return_value',
                          dict(profile=dict(administrator=False),permissions=['integrations.database.view'],user=dict(id='vega'))):
            public = api.get(path+'/status',headers=headers).json()
            self.assertTrue(public['enabled'])
            self.assertFalse(public['clients'])
        self.assertEqual(self.sync(True), {key.get_fingerprint(): result['client_id']})
        self.assertEqual(result['status']['views'], routes.VIEWS)
        self.assertEqual(api.post(path + '/clients', json=body, headers=headers).status_code, 409)
        snapshot = api.get(path + '/status', headers=headers)
        self.assertNotIn(result['password'], snapshot.text)
        self.assertNotIn(body['public_key'].strip(), snapshot.text)
        store = app.state.alarm_store
        with store.connection(write=True, create=True) as alarms:
            alarms.execute("INSERT INTO rules(id,deployment_id,revision,specification) VALUES('r1',?,1,'{}')", (DEPLOYMENT,))
            alarms.execute("""INSERT INTO episodes(id,rule_id,specification,opened_at,opening_reason,reason,value)
                              VALUES('e1','r1','{}',100,'test','test',1.25)""")
        publish_episodes(store, database)
        with store.connection(write=True) as alarms:
            alarms.execute("UPDATE episodes SET closed_at=120 WHERE id='e1'")
        publish_episodes(store, database)
        with closing(psycopg2.connect(host='127.0.0.1', port=self.port, dbname='postgres',
                                      user=result['client_id'], password=result['password'])) as remote:
            with remote.cursor() as cursor:
                cursor.execute('SELECT value,extract(epoch from closed_at) FROM alarms')
                self.assertEqual(cursor.fetchone(), (1.25, 120))
            revoked = api.delete(path + '/clients/' + result['client_id'], headers=headers)
            self.assertEqual(revoked.status_code, 200)
            self.assertEqual(revoked.json()['clients'], [])
            self.assertEqual(self.sync(False), {})
            with self.assertRaises((psycopg2.OperationalError, psycopg2.InterfaceError)):
                remote.cursor().execute('SELECT * FROM alarms')
        self.assertEqual(api.delete(path + '/clients/' + result['client_id'], headers=headers).status_code, 404)

    def sync(self, active):
        connect = psycopg2.connect
        with patch.object(psycopg2, 'connect', side_effect=lambda **opts: connect(**dict(opts, host=self.home, port=self.port))):
            return service.synchronize('postgres', asyncssh.generate_private_key('ssh-ed25519').get_fingerprint(), active)

    def test_backup_keeps_telemetry_without_reactivating_tools(self):
        from deploy.server import backup_restore

        with self.api.cursor() as cursor:
            role = 'mlq_' + secrets.token_hex(12)
            key = asyncssh.generate_private_key('ssh-ed25519')
            verifier = encrypt_password(secrets.token_urlsafe(32), role, self.api, 'scram-sha-256')
            cursor.execute('SELECT modulinkr_queries.provision(%s,%s,%s,%s,%s)',
                           (DEPLOYMENT, role, 'test', key.get_fingerprint(), verifier))
        binaries = Path(os.environ['MODULINKR_QUERY_TEST_BIN'])
        archive = Path(self.home) / 'telemetry.dump'
        def dump(tool, *args, output, **kwargs):
            flags = [value for value in args if value.startswith('--exclude')]
            subprocess.run([binaries / tool, '-U', 'postgres', '-h', self.home, '-p', str(self.port),
                            '-Fc', *flags, 'postgres'], stdout=output, check=True)
        with patch.object(backup_restore.Postgres, '_run', side_effect=dump):
            backup_restore.Postgres().dump(backup_restore.DATABASES[0], archive)
        with self.api.cursor() as cursor:
            cursor.execute('SELECT modulinkr_queries.revoke_client(%s,%s)', (DEPLOYMENT, role))
        with self.local('postgres').cursor() as cursor:
            cursor.execute('CREATE DATABASE restored')
        subprocess.run([binaries / 'pg_restore', '-U', 'postgres', '-h', self.home, '-p', str(self.port),
                        '-d', 'restored', '--single-transaction', archive], check=True)
        with closing(psycopg2.connect(host=self.home, port=self.port, user='postgres', dbname='restored')) as conn:
            with conn.cursor() as cursor:
                cursor.execute('SELECT value FROM ml_010203040506.sample_values')
                self.assertEqual(cursor.fetchone()[0], 25.5)
                cursor.execute('SELECT count(*) FROM modulinkr_queries.clients')
                self.assertEqual(cursor.fetchone()[0], 0)
                cursor.execute("SELECT to_regclass('query_010203040506.measurements')")
                self.assertIsNone(cursor.fetchone()[0])

    def test_queries_and_revocation(self):
        key = asyncssh.generate_private_key('ssh-ed25519')
        role = 'mlq_' + secrets.token_hex(12)
        password = secrets.token_urlsafe(32)
        with self.api.cursor() as cursor:
            verifier = encrypt_password(password, role, self.api, 'scram-sha-256')
            cursor.execute('SELECT modulinkr_queries.provision(%s,%s,%s,%s,%s)',
                           (DEPLOYMENT, role, 'test', key.get_fingerprint(), verifier))
            status = routes.snapshot(cursor, DEPLOYMENT, 'host')
            self.assertEqual(status['clients'][0]['client_id'], role)
            self.assertNotIn(password, str(status))
            self.assertNotIn(verifier, str(status))
            cursor.execute("SELECT modulinkr_queries.revoke_client('aaaaaaaaaaaa',%s)", (role,))
            self.assertFalse(cursor.fetchone()[0])
        with self.local('modulinkr-query').cursor() as cursor:
            cursor.execute('SELECT client_id FROM modulinkr_queries.clients')
            self.assertEqual(cursor.fetchone()[0], role)
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                cursor.execute('SELECT * FROM ml_010203040506.samples')
        asyncio.run(self.exercise_tunnel(key, role, password))
        with self.api.cursor() as cursor:
            cursor.execute('SELECT modulinkr_queries.revoke_client(%s,%s)', (DEPLOYMENT, role))
            self.assertTrue(cursor.fetchone()[0])
        with self.assertRaises(psycopg2.OperationalError):
            psycopg2.connect(host='127.0.0.1', port=self.port, dbname='postgres', user=role, password=password)

    async def exercise_tunnel(self, key, role, password):
        policy = service.Policy()
        policy.update({key.get_fingerprint(): role})
        host = asyncssh.generate_private_key('ssh-ed25519')
        server = await asyncssh.create_server(lambda: service.QueryServer(policy, 'postgres'), '127.0.0.1', 0,
            server_host_keys=[host], password_auth=False, kbdint_auth=False, agent_forwarding=False, x11_forwarding=False)
        try:
            async with asyncssh.connect('127.0.0.1', server.get_port(), username=service.USER,
                    client_keys=[key], known_hosts=([host.convert_to_public()], [], [])) as client:
                with self.assertRaises(asyncssh.ChannelOpenError):
                    await client.open_connection('127.0.0.1', 22)
                with self.assertRaises(asyncssh.ChannelOpenError):
                    await client.create_process()
                listener = await client.forward_local_port('127.0.0.1', 0, '127.0.0.1', 5432)
                with patch.object(service, 'tunnel', new=lambda r, w, u, db: original_tunnel(r, w, u, db, self.port)):
                    await asyncio.to_thread(self.read_only, listener.get_port(), role, password)
                policy.update({})
                await asyncio.wait_for(client.wait_closed(), 4)
        finally:
            server.close()
            await server.wait_closed()

    def read_only(self, port, role, password):
        def connect(user=role, dbname='postgres', secret=password):
            return psycopg2.connect(host='127.0.0.1', port=port, dbname=dbname, user=user, password=secret, connect_timeout=4)
        for kwargs in (dict(user='postgres'), dict(dbname='template1'), dict(secret=secrets.token_urlsafe())):
            with self.assertRaises(psycopg2.OperationalError):
                connect(**kwargs)
        with closing(connect()) as conn, conn.cursor() as cursor:
            conn.autocommit = True
            for view in routes.VIEWS:
                cursor.execute('SELECT * FROM ' + view)
                self.assertIsNotNone(cursor.description)
            cursor.execute('SELECT value,status,quality FROM measurements')
            self.assertEqual(cursor.fetchone(), (25.5, 0, 'good'))
            cursor.execute('SELECT node_name,device_index,device_name,slave_id FROM catalog')
            self.assertEqual(cursor.fetchone(), ('Lab', 0, 'Meter', 5))
            cursor.execute('SET default_transaction_read_only=off')
            for sql in ('DELETE FROM events', 'SELECT * FROM ml_010203040506.samples',
                        'SELECT * FROM ml_aaaaaaaaaaaa.nodes', 'SELECT * FROM modulinkr_queries.clients',
                        'CREATE TABLE public.custom (id int)', 'CREATE ROLE forbidden'):
                with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                    cursor.execute(sql)


original_tunnel = service.tunnel


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]
