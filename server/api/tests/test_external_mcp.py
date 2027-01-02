"""Pruebas de administración privada y consulta MCP sobre PostgreSQL efímero."""
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import httpx
import jwt
import psycopg2
from psycopg2.pool import ThreadedConnectionPool

from api.app import create_app
from api.configuration import Settings
from api.database import Database
from api.errors import ApiError
from api.identities import IdentityRegistry
from api import external_mcp, mcp_directory
from api.mcp_identity import Endpoint
from api.reading_queries import reading_points, ReadAccess, ReadingQueries, QueryError
from consumer import identity_ingest
from test_external_mqtt_postgres import PostgresFixture, DEPLOYMENT, TAG, UID
from test_security import CertificateFactory, LocalIssuer, NoDatabase

BASE = '/api/v1/external-mcp'
ISSUER = 'https://auth.example.test/realms/modulinkr'
RESOURCE = 'https://readings.example.test/mcp'
SUBJECT = 'operator'
CLIENT = 'reader'
SCOPE = 'modulinkr.mcp.read'
HAS_SDK = importlib.util.find_spec('mcp') is not None


def admin_api(case, database):
    path = case.enterContext(TemporaryDirectory())
    settings = Settings(path + '/registry.sqlite', secrets.token_urlsafe(32))
    registry = IdentityRegistry(settings.registry_path)
    factory = CertificateFactory()
    management = Mock()
    management.store.connection.side_effect = lambda: nullcontext(None)
    management.actor.return_value = {'profile': {'administrator': True}, 'user': {'id': 'admin'}}
    app = create_app(settings, database, registry, LocalIssuer(factory), user_management=management)
    case.admin = case.enterContext(TestClient(app))
    case.management = management
    case.headers = []
    for uid in (DEPLOYMENT, '111213141516'):
        pem = factory.identity(uid, 'gateway_api')
        registry.register(pem, uid, DEPLOYMENT, 'gateway_api')
        case.headers.append({'x-modulinkr-proxy-key': settings.proxy_secret,
                             'x-modulinkr-client-verify': 'SUCCESS', 'x-modulinkr-client-cert': quote(pem),
                             'authorization': 'Bearer ' + secrets.token_urlsafe()})
    case.admin.headers.update(case.headers[0])


class AdminBoundaryTests(unittest.TestCase):
    def test_status_separates_unit_binding_process_and_user_setting(self):
        from api import external_mcp
        cursor = Mock()
        origin = 'https://viewer.example.test'
        cursor.fetchone.return_value = (False, RESOURCE, ISSUER, origin)
        cursor.fetchall.return_value = []
        self.enterContext(patch.object(external_mcp.mcp_commands, 'points', return_value={}))
        probe = self.enterContext(patch.object(external_mcp, 'process_health', return_value='down'))
        installed = self.enterContext(patch.object(external_mcp, 'service_installed', return_value=False))

        def status(bound):
            with patch.object(external_mcp, 'session', return_value=nullcontext((cursor, DEPLOYMENT, None, bound))):
                result = external_mcp.external_mcp_status(Mock(state=Mock(integration_admin=True)))
                self.assertEqual(set(result), {'configured', 'installed', 'enabled', 'available', 'resource',
                                                'issuer', 'viewer_origin', 'clients', 'points'})
                self.assertEqual(result['viewer_origin'], origin if bound else None)
                self.assertEqual(result['clients'], [])
                return tuple(result[key] for key in ('installed', 'configured', 'available', 'enabled'))

        self.assertEqual(status(False), (False, False, False, False))
        probe.assert_not_called()
        installed.return_value = True
        self.assertEqual(status(True), (True, True, False, False))
        probe.return_value = 'up'
        self.assertEqual(status(True), (True, True, True, False))
        cursor.fetchone.return_value = (True, RESOURCE, ISSUER, origin)
        self.assertEqual(status(True), (True, True, True, True))

    def test_delegated_reactivation_refuses_stored_write_grants_before_update(self):
        cursor = Mock()
        cursor.fetchone.return_value = (1,)
        request = Mock(state=Mock(integration_admin=False))
        with patch.object(external_mcp, 'session',return_value=nullcontext((cursor, DEPLOYMENT, 'vega', True))):
            with self.assertRaises(ApiError) as error:
                external_mcp.configure_external_mcp(request, external_mcp.SettingsInput(enabled=True))
        self.assertEqual(error.exception.status_code,403)
        self.assertEqual(cursor.execute.call_count,1)
        self.assertIn('cardinality(write_points)',cursor.execute.call_args.args[0])

    def test_no_arbitrary_discovery_or_deployment(self):
        for values in [('0'*12, ISSUER, RESOURCE), (DEPLOYMENT, 'http://auth.example.test/realms/a', RESOURCE),
                       (DEPLOYMENT, ISSUER, 'https://other@host.test/mcp'), (DEPLOYMENT, ISSUER, RESOURCE + '?key=1'),
                       (DEPLOYMENT, ISSUER, 'https://readings.example.test/api/v1')]:
            with self.assertRaises(ValueError):
                Endpoint(*values)

    def test_gateway_certificate_and_mcp_view_are_both_required(self):
        admin_api(self, NoDatabase())
        self.admin.headers.clear()
        for headers, status in (({}, 401), (self.headers[1], 403),
                                ({k: v for k, v in self.headers[0].items() if k != 'authorization'}, 401)):
            self.assertEqual(self.admin.get(BASE + '/status', headers=headers).status_code, status)
        self.management.actor.side_effect = ApiError(403, 'permission_denied')
        self.assertEqual(self.admin.get(BASE + '/status', headers=self.headers[0]).status_code, 403)
        self.assertEqual(self.management.actor.call_args.kwargs['permissions'], ('integrations.mcp.view',))
        self.assertEqual(self.admin.get(BASE + '/directory', headers=self.headers[0]).status_code, 403)
        self.management.provider.users.assert_not_called()


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PGlite required')
class McpVerificationTests(unittest.TestCase):
    def test_only_a_conflict_retracts_verification_and_preserves_the_original_command(self):
        from api import mcp_commands
        from test_postgres_queries import PostgresCursor, PostgresProcess

        db = PostgresProcess()
        self.addCleanup(db.close)
        db.execute_script("""SET SESSION AUTHORIZATION postgres;
            SELECT public.ensure_modulinkr_assignments('010203040506');
            CREATE ROLE "modulinkr-api" LOGIN;
            SET modulinkr.mcp_deployment='010203040506';
            SET modulinkr.mcp_issuer='https://auth.example.invalid/realms/m';
            SET modulinkr.mcp_resource='https://m.example.invalid/mcp';""")
        db.execute_script((Path(__file__).resolve().parents[1] / 'mcp_access.sql').read_text())
        db.execute_script("""INSERT INTO modulinkr_mcp.clients
            (client_id,deployment,name,oauth_client_id,subject,read_points,write_points,created_at)
            VALUES('mcp_'||repeat('a',24),'010203040506','Fixture','client','operator','{}',ARRAY[repeat('b',32)],1);
            INSERT INTO modulinkr_mcp.commands(command_id,client_id,request_id,point_key,origin,value,expires_at,state)
            VALUES(repeat('c',32),'mcp_'||repeat('a',24),'pump',repeat('b',32),7,'1',120,'claimed');
            SET SESSION AUTHORIZATION "modulinkr-api";""")
        for state, conflict, expected in [('queued', False, 'queued'), ('confirmed', False, 'confirmed'),
                                           ('verified', False, 'verified'), ('confirmed', False, 'verified'),
                                           ('confirmed', True, 'confirmed'), ('confirmed', True, 'confirmed')]:
            result = mcp_commands.record(PostgresCursor(db), DEPLOYMENT, 'c' * 32, state, verification_conflict=conflict)
            self.assertEqual(result, dict(state=expected))
        self.assertEqual(db.query('SELECT command_id,request_id,state FROM modulinkr_mcp.commands')['rows'],
                         [['c' * 32, 'pump', 'confirmed']])


class UnconfiguredMcpTests(PostgresFixture):
    def test_account_revocation_needs_no_mcp_installation(self):
        external_mcp.revoke_account_access(self.reader, DEPLOYMENT, ISSUER, SUBJECT)
        with self.root.cursor() as cursor:
            cursor.execute("SELECT to_regclass('modulinkr_mcp.service')")
            self.assertIsNone(cursor.fetchone()[0])


class McpPostgresTests(PostgresFixture):
    def setUp(self):
        super().setUp()
        admin_api(self, self.reader)
        self.applications = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(mcp_directory, 'APPLICATIONS', self.applications))
        self.enterContext(patch.object(mcp_directory, 'REGISTRY_OWNER', os.geteuid()))
        self.enterContext(patch.object(mcp_directory, 'REGISTRATIONS', self.applications / 'registrations'))
        self.application_metadata = dict(deployment=DEPLOYMENT, issuer=ISSUER, resource=RESOURCE, name='Assistant',
                                oauth_client_id=CLIENT, subject=None, allow_writes=True)
        self.register_application()
        self.provider = self.management.provider
        self.provider.settings.issuer = ISSUER
        self.provider.users.return_value = [dict(id=user, enabled=True, username=user)
                                            for user in (SUBJECT, 'observer', 'readonly', 'second')]
        self.provider.user_path.side_effect = lambda subject: '/users/' + subject
        self.provider.call.side_effect = lambda path: dict(enabled=True, id=path.split('/')[-1])
        self.now = int(time.time())
        action = dict(id='setpt', device=0, signature=101, name='Consigna', unit='°C',
                      function='write_single_register', type='int16', count=1, scale=0.1, offset=0,
                      ui=dict(min=-10, max=10, step=0.1))
        writes = [action, dict(action, id='other'), dict(action, id='advanced', ui={'advanced': True}),
                  dict(action, id='confirm', ui={'confirm': True}),
                  dict(id='lights', device=0, signature=102, name='Luces', function='write_multiple_coils', count=2)]
        self.entry = dict(deployment_id=DEPLOYMENT, node_id=7, device_uid=UID, catalog_tag=TAG, boot_id=1,
                          name='Sensor', reads=[dict(id='temp', name='Temperatura', unit='°C', device=0),
                                               dict(id='hum', name='Humedad', unit='%', device=0)],
                          writes=writes, write_capable=True, schema_version='4.0')
        stats = Counter()
        identity_ingest.register(self.writer, 7, self.entry, stats)
        self.assertEqual(stats['reg_ok'], 1)
        self.assertFalse(self.admin.get(BASE + '/status').json()['configured'])
        self.assertEqual(self.admin.put(BASE + '/settings', json={'enabled': True}).status_code, 503)
        self.root.autocommit = False
        for _ in range(2):
            with self.root, self.root.cursor() as cur:
                Endpoint(DEPLOYMENT, ISSUER, RESOURCE).provision(cur)
        self.mcp_db = Database(self.reader.settings, pool=ThreadedConnectionPool(1, 2, **self.db, user='modulinkr-mcp'))
        self.addCleanup(self.mcp_db.close)
        status = self.admin.get(BASE + '/status').json()
        self.assertFalse(status['enabled'])
        self.assertTrue(status['configured'])
        self.assertTrue(all('definition' not in p for p in status['points']))
        self.temp, self.humidity = [p['key'] for p in status['points'] if p['direction'] == 'read']
        actions = {p['entry_id']: p['key'] for p in status['points'] if p['direction'] == 'write'}
        self.assertEqual(set(actions), {'setpt', 'other', 'lights'})
        self.write, self.coils, self.other = actions['setpt'], actions['lights'], actions['other']
        self.grant = dict(name='Lab', oauth_client_id=CLIENT, subject=SUBJECT, read_points=[self.temp],
                          allow_history=True)

    def test_existing_mcp_writer_prevents_delegated_reactivation(self):
        self.grant.update(write_points=[self.write])
        self.enable()
        self.assertFalse(self.admin.put(BASE+'/settings', json=dict(enabled=False)).json()['enabled'])
        self.management.actor.return_value = dict(profile=dict(administrator=False),user=dict(id='vega'),
            permissions=['integrations.mcp.view','integrations.mcp.toggle'])
        status = self.admin.get(BASE+'/status').json()
        self.assertEqual(status['clients'], [])
        self.assertEqual(status['points'], [])
        self.assertTrue(status['has_writes'])
        self.assertEqual(self.admin.put(BASE+'/settings',json=dict(enabled=True)).status_code,403)
        self.assertEqual(self.management.actor.call_args.kwargs['permissions'],
                         ('integrations.mcp.view','integrations.mcp.toggle'))
        self.assertFalse(self.admin.get(BASE+'/status').json()['enabled'])

    def register_application(self, **changes):
        app = self.application_metadata | changes
        file = self.applications / (app['oauth_client_id'] + '.json')
        file.write_text(json.dumps(app))
        file.chmod(0o640)
        return file

    def test_system_status_checks_only_local_mcp_metadata_when_enabled(self):
        monitor = dict(monitor_status='current', services=dict(mqtt='up', external_mqtt='down'),
                       server_availability=dict(measured_at=self.now))
        self.enterContext(patch('api.operation_routes._local_health', return_value=monitor))
        probe = self.enterContext(patch('api.external_mcp.HTTPConnection'))
        env = self.enterContext(patch.dict(os.environ, MODULINKR_MCP_PORT='0'))

        def state():
            response = self.admin.get('/api/v1/system/status')
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertTrue(result['current'])
            self.assertEqual(result['services']['external_mqtt'], 'down')
            self.assertEqual(result['services']['mqtt'], 'up')
            self.assertNotIn(RESOURCE, response.text)
            self.assertNotIn(ISSUER, response.text)
            return result['services']['external_mcp']

        self.assertEqual(state(), 'disabled')
        self.assertTrue(self.admin.put(BASE + '/settings', json={'enabled': True}).json()['enabled'])
        self.assertEqual(state(), 'unknown')
        probe.assert_not_called()
        env['MODULINKR_MCP_PORT'] = '12345'
        response = probe.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(dict(resource=RESOURCE, authorization_servers=[ISSUER])).encode()
        self.assertEqual(state(), 'up')
        probe.assert_called_once_with('127.0.0.1', 12345, timeout=1)
        probe.return_value.request.assert_called_once_with('GET', '/.well-known/oauth-protected-resource/mcp',
                                                          headers={'Host': 'readings.example.test'})
        for data in (b'{}', b'bad', b'x' * 8193, json.dumps(dict(resource=RESOURCE, authorization_servers=[])).encode()):
            response.read.return_value = data
            self.assertEqual(state(), 'down')
        probe.side_effect = TimeoutError()
        self.assertEqual(state(), 'down')
        self.provider.users.assert_not_called()

    def test_private_directory_filters_metadata_and_disallows_other_bindings(self):
        self.register_application(oauth_client_id='agent', name='Machine', subject='machine')
        self.register_application(oauth_client_id='wrong-issuer', issuer='https://wrong.test/realms/a')
        self.register_application(oauth_client_id='wrong-resource', resource='https://wrong.test/mcp')
        self.register_application(oauth_client_id='other', deployment='111213141516')
        self.provider.users.return_value = [dict(id=SUBJECT, enabled=True, username='operator', firstName='Ada',
                                                email='unused@example.test', attributes={'private': True}),
                                            dict(id='disabled', enabled=False),
                                            dict(id='machine', enabled=True, serviceAccountClientId='agent')]
        reply = self.admin.get(BASE + '/directory')
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json(), dict(current_subject='admin', applications=[
            dict(name='Assistant', oauth_client_id=CLIENT, subject=None, allow_writes=True),
            dict(name='Machine', oauth_client_id='agent', subject='machine', allow_writes=True)],
            accounts=[dict(name='Ada', username='operator', subject=SUBJECT)]))
        for changes in (dict(oauth_client_id='wrong-issuer'), dict(oauth_client_id='wrong-resource'),
                        dict(oauth_client_id='other'), dict(oauth_client_id='agent'), dict(oauth_client_id='unknown')):
            self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant | changes).status_code, 409)
        self.provider.call.assert_not_called()
        self.register_application(allow_writes=False)
        self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant | dict(write_points=[self.write])).status_code, 409)
        self.provider.call.assert_not_called()
        for user in (dict(id=SUBJECT, enabled=False), dict(id='other', enabled=True),
                     dict(id=SUBJECT, enabled=True, serviceAccountClientId='agent')):
            self.provider.users.return_value = [dict(user, username='operator')]
            self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant).status_code, 409)
        self.provider.users.return_value = [dict(id='machine', enabled=True, username='agent')]
        self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant | dict(subject='machine')).status_code, 409)
        agent = self.grant | dict(oauth_client_id='agent', subject='machine')
        self.provider.call.side_effect = None
        for changes in (dict(enabled=False), dict(id='wrong'), dict(serviceAccountClientId='wrong')):
            self.provider.call.return_value = dict(id='machine', enabled=True) | changes
            self.assertEqual(self.admin.post(BASE + '/clients', json=agent).status_code, 409)
        self.provider.call.side_effect = ApiError(404, 'user_record_missing')
        self.assertEqual(self.admin.post(BASE + '/clients', json=agent).status_code, 409)
        self.assertEqual(self.admin.get(BASE + '/status').json()['clients'], [])

    def test_account_revocation_preserves_other_people_agents_and_the_shared_application(self):
        self.enable()
        self.register_application(oauth_client_id='second-reader')
        self.register_application(oauth_client_id='agent', subject='machine')
        for change in (dict(oauth_client_id='second-reader'), dict(subject='observer'),
                       dict(oauth_client_id='agent', subject='machine')):
            response = self.admin.post(BASE + '/clients', json=self.grant | change)
            self.assertEqual(response.status_code, 200, response.text)
        before = response.json()['status']
        for deployment, issuer, subject in (('111213141516', ISSUER, SUBJECT),
                                             (DEPLOYMENT, 'https://other.invalid/realms/test', SUBJECT),
                                             (DEPLOYMENT, ISSUER, 'machine')):
            external_mcp.revoke_account_access(self.reader, deployment, issuer, subject)
        self.assertEqual(self.admin.get(BASE + '/status').json(), before)
        for _ in range(2):
            external_mcp.revoke_account_access(self.reader, DEPLOYMENT, ISSUER, SUBJECT)
        after = self.admin.get(BASE + '/status').json()
        self.assertTrue(after['enabled'])
        self.assertEqual(after['clients'], [row for row in before['clients'] if row['subject'] != SUBJECT])
        self.assertEqual(len(after['clients']), 2)
        self.assertEqual(set(mcp_directory.registered(Endpoint(DEPLOYMENT, ISSUER, RESOURCE))),
                         {'reader', 'second-reader', 'agent'})

    def test_account_revocation_retries_missing_metadata_and_rolls_back_database_failure(self):
        self.enable()
        self.register_application().unlink()
        with self.assertRaises(ApiError) as missing:
            external_mcp.revoke_account_access(self.reader, DEPLOYMENT, ISSUER, SUBJECT)
        self.assertEqual(missing.exception.detail, 'external_mcp_directory_unavailable')
        self.register_application()
        with self.root, self.root.cursor() as cursor:
            cursor.execute('REVOKE DELETE ON modulinkr_mcp.clients FROM "modulinkr-api"')
        with self.assertRaises(ApiError) as denied:
            external_mcp.revoke_account_access(self.reader, DEPLOYMENT, ISSUER, SUBJECT)
        self.assertEqual(denied.exception.detail, 'external_mcp_unavailable')
        self.assertEqual(len(self.admin.get(BASE + '/status').json()['clients']), 1)
        with self.root, self.root.cursor() as cursor:
            cursor.execute('GRANT DELETE ON modulinkr_mcp.clients TO "modulinkr-api"')
        self.assertFalse(self.admin.put(BASE + '/settings', json={'enabled': False}).json()['enabled'])
        external_mcp.revoke_account_access(self.reader, DEPLOYMENT, ISSUER, SUBJECT)
        self.assertEqual(self.admin.get(BASE + '/status').json()['clients'], [])

    def test_account_revocation_waits_for_a_validated_grant_and_prevents_recreation(self):
        checked, release = threading.Event(), threading.Event()
        validate = mcp_directory.check_identity

        def pause(*args):
            validate(*args)
            checked.set()
            self.assertTrue(release.wait(10))

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(mcp_directory, 'check_identity', pause):
            create = pool.submit(self.admin.post, BASE + '/clients', json=self.grant)
            try:
                self.assertTrue(checked.wait(10))
                self.provider.users.return_value[0]['enabled'] = False
                revoke = pool.submit(external_mcp.revoke_account_access, self.reader, DEPLOYMENT, ISSUER, SUBJECT)
                deadline = time.monotonic() + 5
                with self.root, self.root.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted")
                        if cursor.fetchone():
                            break
                        self.assertFalse(revoke.done())
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
            finally:
                release.set()
            self.assertEqual(create.result().status_code, 200)
            revoke.result()
        self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant).status_code, 409)
        self.assertEqual(self.admin.get(BASE + '/status').json()['clients'], [])

    def test_invalid_registration_does_not_prevent_revocation_or_deactivation(self):
        self.enable()
        self.provider.users.reset_mock()
        file = self.register_application()
        for invalid in ('permissions', 'extra', 'link'):
            if invalid == 'permissions':
                file.chmod(0o644)
            elif invalid == 'extra':
                self.register_application(extra='private')
            else:
                file.unlink()
                file.symlink_to(self.applications / 'missing')
            self.assertEqual(self.admin.get(BASE + '/directory').status_code, 503)
            self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant).status_code, 503)
        self.assertFalse(self.admin.put(BASE + '/settings', json={'enabled': False}).json()['enabled'])
        self.assertEqual(self.admin.delete(BASE + '/clients/' + self.client_id).json()['clients'], [])
        file.unlink()
        self.provider.users.assert_not_called()
        directory = self.admin.get(BASE + '/directory').json()
        self.assertEqual(directory['applications'], [])
        self.assertEqual(directory['current_subject'], 'admin')
        self.assertEqual([user['subject'] for user in directory['accounts']],
                         [SUBJECT, 'observer', 'readonly', 'second'])

    def enable(self):
        response = self.admin.post(BASE + '/clients', json=self.grant)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(set(response.json()), {'client_id', 'status'})
        self.client_id = response.json()['client_id']
        self.assertTrue(self.admin.put(BASE + '/settings', json={'enabled': True}).json()['enabled'])

    def writing_client(self, *, write_only=False):
        self.grant.update(write_points=[self.write, self.coils])
        if write_only:
            self.grant.update(read_points=[], allow_history=False)
        self.enable()
        self.http = self.enterContext(TestClient(self.application(), base_url=RESOURCE.removesuffix('/mcp')))
        self.order = dict(point_key=self.write, value=-1.2, expires_at=int(time.time())+120, request_id='order_1')

    def request_tool(self, name=None, *, subject=SUBJECT, scope=SCOPE + ' modulinkr.mcp.write', **args):
        headers = {'Authorization': 'Bearer ' + self.signed(sub=subject, scope=scope),
                   'Accept': 'application/json, text/event-stream'}
        response = self.http.post('/mcp', headers=headers,
            json=dict(jsonrpc='2.0', id=3, method='tools/call' if name else 'tools/list',
                      params=dict(name=name, arguments=args) if name else {}))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['result']

    def success(self, name, **args):
        result = self.request_tool(name, **args)
        self.assertFalse(result.get('isError'), result)
        return result['structuredContent']

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_scoped_network_and_direct_lora_with_expired_and_replaced_observations(self):
        import uuid
        from consumer import resource_observations

        self.grant['allow_history'] = False
        self.writing_client()
        self.assertEqual(self.success('get_network_status')['unknown'], 1)
        self.assertIsNone(self.success('get_lora_signal', node_id=7)['nodes'][0]['rssi_dbm'])
        for name in ('get_lora_signal', 'get_network_status'):
            self.assertTrue(self.request_tool(name, node_id=8)['isError'])
            self.assertTrue(self.request_tool(name, node_id=True)['isError'])
            self.assertTrue(self.request_tool(name, node_id=7, device_uid=UID)['isError'])
        def observe(age, uid, available, **extra):
            at = self.now - age
            items = [dict(origin=7, device_uid=uid, available=available, **extra),
                     dict(origin=8, device_uid='123456123456', available=True, signal_at=at, snr=42)]
            row = dict(ts=at, valid_until=at+35, nodes=items,
                       resources=dict(sample_id=str(uuid.uuid4()), measured_at=at))
            resource_observations.process_gateway(self.writer,
                dict(deployment_id=DEPLOYMENT, gateway_observations=[row]))
        observe(60, UID, True, last_seen=self.now-61, signal_at=self.now-80, rssi=-81.5, snr=0)
        state = self.success('get_network_status')
        self.assertEqual((state['total'], state['online'], state['unknown']), (1, 0, 1))
        self.assertFalse(state['nodes'][0]['observation_current'])
        self.assertEqual(state['nodes'][0]['last_seen'], self.now-61)
        signal = self.success('get_lora_signal')['nodes']
        self.assertEqual(len(signal), 1)
        self.assertEqual((signal[0]['rssi_dbm'], signal[0]['snr_db']), (-81.5, 0))
        self.assertGreaterEqual(signal[0]['age_seconds'], 80)
        observe(5, UID, False)
        self.assertEqual(self.success('get_network_status')['offline'], 1)
        self.assertIsNone(self.success('get_lora_signal')['nodes'][0]['snr_db'])
        observe(4, UID, True, signal_at=self.now-5, rssi=-75, snr=-2.5)
        self.assertEqual(self.success('get_network_status', node_id=7)['online'], 1)
        self.assertEqual(self.success('get_lora_signal')['nodes'][0]['snr_db'], -2.5)
        observe(3, '112233445566', True, signal_at=self.now-4, rssi=-100)
        self.assertEqual(self.success('get_network_status')['unknown'], 1)
        self.assertIsNone(self.success('get_lora_signal')['nodes'][0]['rssi_dbm'])
        with self.assertRaises(ValueError):
            observe(2, UID, True, signal_at=self.now, rssi=0)
        with self.assertRaises(ValueError):
            observe(1, UID, True, signal_at=self.now-3, snr=True)

    def claim(self):
        reply = self.admin.post(BASE + '/commands/claim')
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()['command']

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_scopes_and_grants_are_both_required_for_writes(self):
        for changes in (dict(write_points=[self.temp], read_points=[]),
                        dict(read_points=[self.write]), dict(write_points=['f'*32])):
            reply = self.admin.post(BASE + '/clients', json=self.grant | dict(allow_history=False) | changes)
            self.assertEqual(reply.status_code, 409, reply.text)
        self.writing_client(write_only=True)
        self.assertEqual(self.request_tool(scope=SCOPE)['tools'], [])
        tools = {t['name']: t['annotations'] for t in self.request_tool()['tools']}
        self.assertEqual(set(tools), {'list_write_points', 'write_point', 'get_write_status'})
        self.assertFalse(tools['write_point']['readOnlyHint'])
        self.assertTrue(tools['write_point']['destructiveHint'])
        self.assertTrue(tools['get_write_status']['readOnlyHint'])
        self.assertTrue(self.request_tool('get_latest_reading', point_key=self.temp)['isError'])
        self.assertTrue(self.request_tool('write_point', **self.order, scope=SCOPE)['isError'])
        items = self.success('list_write_points', node_id=7)['points']
        self.assertEqual({i['point_key'] for i in items}, {self.write, self.coils})
        self.assertTrue(all('signature' not in p and 'definition' not in p for p in items))
        point = next(p for p in items if p['point_key'] == self.write)
        self.assertEqual(point['constraints'], dict(min=-10, max=10, step=0.1))
        self.assertEqual(self.success('list_write_points', node_id=1)['points'], [])
        for changes in (dict(point_key=self.temp), dict(point_key='f'*32), dict(point_key=self.other),
                        dict(expires_at=self.now-1), dict(expires_at=self.now+3600), dict(value=11),
                        dict(value=1.01), dict(value=True), dict(value='1'), dict(value=[True]),
                        dict(value=None), dict(value={'raw': 1}), dict(address=1), dict(request_id=''),
                        dict(point_key=self.coils, value=[True, 1]), dict(point_key=self.coils, value=True)):
            self.assertTrue(self.request_tool('write_point', **(self.order | changes))['isError'], changes)
        self.assertIsNone(self.claim())
        coils = self.order | dict(point_key=self.coils, value=[True, False])
        self.assertEqual(self.success('write_point', **coils)['state'], 'pending')
        self.assertEqual(self.claim()['value'], [True, False])

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_simultaneous_retries_cannot_enqueue_twice(self):
        self.writing_client()
        with ThreadPoolExecutor(max_workers=2) as pool:
            submissions = list(pool.map(lambda _: self.success('write_point', **self.order), range(2)))
        self.assertEqual(submissions[0], submissions[1])
        self.assertEqual(self.claim()['command_id'], submissions[0]['command_id'])
        self.assertIsNone(self.claim())

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_modbus_order_lifecycle_deduplication_and_isolation(self):
        self.writing_client()
        for subject, keys in [('second', [self.write]), ('readonly', [])]:
            grant = self.grant | dict(subject=subject, write_points=keys)
            self.assertEqual(self.admin.post(BASE + '/clients', json=grant).status_code, 200)
        self.assertTrue(self.request_tool('write_point', subject='readonly', **self.order)['isError'])
        self.assertEqual(len(self.request_tool(subject='readonly')['tools']), 7)
        first = self.success('write_point', **self.order)
        self.assertEqual(first['state'], 'pending')
        self.assertEqual(self.success('write_point', **self.order), first)
        self.assertTrue(self.request_tool('write_point', **dict(self.order, value=1))['isError'])
        self.assertTrue(self.request_tool('write_point', **dict(self.order, request_id='other'))['isError'])
        self.assertTrue(self.request_tool('get_write_status', subject='second', request_id='order_1')['isError'])
        self.assertTrue(self.request_tool('write_point', subject='second', **self.order)['isError'])
        self.assertEqual(self.admin.post(BASE + '/commands/claim', headers=self.headers[1]).status_code, 403)
        command = self.claim()
        self.assertEqual((command['command_id'], command['device_uid'], command['value'], command['client_id']),
                         (first['command_id'], UID, -1.2, self.client_id))
        self.assertIsNone(self.claim())
        self.assertEqual(self.success('write_point', **self.order)['state'], 'claimed')
        path = BASE + '/commands/' + command['command_id'] + '/result'
        for state in ('queued', 'confirmed', 'verified'):
            result = self.admin.post(path, json=dict(state=state))
            self.assertEqual(result.json(), {'state': state})
            self.assertEqual(self.success('get_write_status', request_id='order_1')['state'], state)
        self.assertEqual(self.admin.post(path, json=dict(state='rejected')).status_code, 409)
        self.assertEqual(self.success('write_point', **self.order)['state'], 'verified')
        for _ in range(2):
            correction = dict(state='confirmed', verification_conflict=True)
            self.assertEqual(self.admin.post(path, json=correction).json(), dict(state='confirmed'))
        self.assertEqual(self.success('get_write_status', request_id='order_1')['state'], 'confirmed')
        self.assertEqual(self.success('write_point', **self.order)['state'], 'confirmed')
        self.assertIsNone(self.claim())
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            with self.mcp_db.connection(DEPLOYMENT) as conn:
                conn.set_session(readonly=False)
                with conn.cursor() as cur:
                    cur.execute("UPDATE modulinkr_mcp.commands SET state='verified'")

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_pending_orders_cannot_survive_disable_revocation_or_catalog_conflict(self):
        self.writing_client()
        self.success('write_point', **self.order)
        self.admin.put(BASE + '/settings', json={'enabled': False})
        self.admin.put(BASE + '/settings', json={'enabled': True})
        self.assertEqual(self.success('get_write_status', request_id='order_1')['state'], 'rejected')
        self.success('write_point', **dict(self.order, request_id='second'))
        self.assertEqual(self.admin.delete(BASE + '/clients/' + self.client_id).status_code, 200)
        self.enable()
        self.assertIsNone(self.claim())
        self.assertTrue(self.request_tool('get_write_status', request_id='second')['isError'])
        self.success('write_point', **dict(self.order, request_id='third'))
        with self.ingest.cursor() as cur:
            cur.execute("INSERT INTO identity_incidents VALUES ('catalog_conflict',7,'test')")
        self.ingest.commit()
        self.assertIsNone(self.claim())
        self.assertEqual(self.success('get_write_status', request_id='third')['state'], 'rejected')
        self.assertEqual(self.success('list_write_points')['points'], [])
        self.assertTrue(self.request_tool('write_point', **self.order)['isError'])

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_command_timeout_rate_limit_and_late_result(self):
        self.writing_client()
        self.success('write_point', **self.order)
        with patch('api.mcp_commands.time.time', return_value=self.order['expires_at'] + 1):
            self.assertIsNone(self.claim())
        self.assertEqual(self.success('get_write_status', request_id='order_1')['state'], 'expired')
        self.success('write_point', **dict(self.order, request_id='second'))
        command = self.claim()
        with patch('api.mcp_commands.time.time', return_value=self.order['expires_at'] + 31):
            self.assertIsNone(self.claim())
        self.assertEqual(self.success('get_write_status', request_id='second')['state'], 'uncertain')
        path = BASE + '/commands/' + command['command_id'] + '/result'
        self.assertEqual(self.admin.post(path, json={'state': 'confirmed'}).json()['state'], 'confirmed')
        with self.root, self.root.cursor() as cur:
            cur.execute("""INSERT INTO modulinkr_mcp.commands
                (command_id,client_id,request_id,point_key,origin,value,expires_at,state)
                SELECT md5(i::text),%s,'test_' || i,%s,7,'1',%s,'confirmed' FROM generate_series(1,28) i""",
                        (self.client_id, self.write, self.order['expires_at']))
        limited = self.request_tool('write_point', **dict(self.order, request_id='limited'))
        self.assertEqual(limited['content'][0]['text'], 'rate_limited')
        self.assertEqual(self.success('write_point', **self.order)['state'], 'expired')

    def ingest_samples(self):
        batch = [dict(origin=7, device_uid=UID, catalog_tag=TAG, boot_id=1, seq=seq, ts=self.now+delta,
                      v=[value, 60.0], st=[status, 0])
                 for seq, delta, value, status in ((1, -60, 0.0, 0), (2, -60, 20.0, 0), (3, -45, 50.0, 1),
                                                   (4, -10, None, 7), (5, 600, 99.0, 0))]
        identity_ingest.telemetry(self.writer, 255, dict(deployment_id=DEPLOYMENT, samples=batch), Counter())

    def test_grant_validation_and_database_privileges(self):
        for changes, code in ((dict(allow_history=1), 422), (dict(write_points=[self.temp]), 400),
                              (dict(read_points=[]), 422), (dict(read_points=['f'*32]), 409),
                              (dict(read_points=[self.temp, self.temp]), 400)):
            self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant | changes).status_code, code)
        self.enable()
        self.assertEqual(self.admin.post(BASE + '/clients', json=self.grant).status_code, 409)
        with self.assertRaisesRegex(psycopg2.Error, 'mcp_configuration_mismatch'):
            with self.root, self.root.cursor() as cur:
                Endpoint(DEPLOYMENT, ISSUER, 'https://elsewhere.example.test/mcp').provision(cur)
        self.assertTrue(self.admin.get(BASE + '/status').json()['enabled'])
        with self.mcp_db.connection(DEPLOYMENT) as conn, conn.cursor() as cur:
            cur.execute("""SELECT current_user, current_setting('transaction_read_only'),
                 has_table_privilege('samples','INSERT,UPDATE,DELETE'),
                 has_table_privilege('modulinkr_mcp.clients','INSERT,UPDATE,DELETE'),
                 has_table_privilege('modulinkr_mcp.service','UPDATE'),
                 has_table_privilege('quarantine','SELECT')""")
            self.assertEqual(cur.fetchone(), ('modulinkr-mcp', 'on', False, False, False, False))
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            with self.mcp_db.connection(DEPLOYMENT) as conn:
                conn.set_session(readonly=False)
                with conn.cursor() as cur:
                    cur.execute('DELETE FROM modulinkr_mcp.clients')

    def test_no_samples_unknown_quality_and_replaced_catalog(self):
        access = ReadAccess(frozenset([self.temp]), False)
        with self.mcp_db.connection(DEPLOYMENT) as conn, conn.cursor() as cur:
            queries = ReadingQueries(cur, access)
            self.assertIsNone(queries.get_latest_reading(self.temp)['reading'])
            with self.assertRaises(QueryError):
                queries.get_measurement_history(self.temp, self.now-100, self.now)
        self.ingest_samples()
        with self.root, self.root.cursor() as cur:
            cur.execute('UPDATE ml_010203040506.samples SET read_statuses=NULL WHERE seq=2')
        with self.mcp_db.connection(DEPLOYMENT) as conn, conn.cursor() as cur:
            queries = ReadingQueries(cur, ReadAccess(access.points, True))
            data = queries.get_measurement_history(self.temp, self.now-60, self.now-45)
            self.assertEqual([r['quality'] for r in data['readings']], ['unknown', 'good'])
            self.assertIsNone(data['readings'][0]['value'])
            stats = queries.get_measurement_statistics(self.temp, self.now-5, self.now)
            self.assertEqual(stats['valid_count'], 0)
            self.assertIsNone(stats['maximum'])
        identity_ingest.register(self.writer, 7, dict(self.entry, boot_id=2, catalog_tag='1'*16), Counter())
        with self.mcp_db.connection(DEPLOYMENT) as conn, conn.cursor() as cur:
            self.assertNotIn(self.temp, reading_points(cur))
            queries = ReadingQueries(cur, access)
            self.assertEqual(queries.list_nodes()['nodes'], [])
            with self.assertRaises(QueryError):
                queries.get_latest_reading(self.temp)

    def signed(self, **overrides):
        claims = dict(iss=ISSUER, aud=RESOURCE, iat=self.now-2, exp=self.now+180,
                      sub=SUBJECT, azp=CLIENT, scope=SCOPE, typ='Bearer', modulinkr_deployment_id=DEPLOYMENT)
        return jwt.encode(claims | overrides, self.key, algorithm='RS256', headers={'kid': 'current'})

    def application(self):
        from api.mcp_service import create_app
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        def jwks(request):
            self.assertEqual(str(request.url), ISSUER + '/protocol/openid-connect/certs')
            self.assertNotIn('authorization', request.headers)
            return httpx.Response(200, json={'keys': [dict(public, kid='current', alg='RS256', use='sig')]})
        return create_app(self.mcp_db, Endpoint(DEPLOYMENT, ISSUER, RESOURCE), transport=httpx.MockTransport(jwks))

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_metadata_token_validation_and_revocation(self):
        app = self.application()
        with TestClient(app, base_url=RESOURCE.removesuffix('/mcp')) as client:
            metadata = client.get('/.well-known/oauth-protected-resource/mcp').json()
            self.assertEqual((metadata['resource'], metadata['authorization_servers']), (RESOURCE, [ISSUER]))
            self.assertEqual(client.get(BASE + '/status').status_code, 404)
            self.assertIn('resource_metadata=', client.post('/mcp', json={}).headers['www-authenticate'])
            def post(token, **headers):
                return client.post('/mcp', headers={'authorization': 'Bearer ' + token,
                    'accept': 'application/json, text/event-stream', **headers},
                    json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
            token = self.signed()
            self.assertEqual(post(token).status_code, 401)
            self.enable()
            for different in (dict(iss='other'), dict(aud='gateway'), dict(typ='ID'), dict(exp=self.now-30),
                              dict(sub='other'), dict(azp='other'), dict(modulinkr_deployment_id='111213141516')):
                self.assertEqual(post(self.signed(**different)).status_code, 401)
            header, claims, _ = token.split('.')
            forged = header + '.' + claims + '.' + secrets.token_urlsafe(256)
            self.assertEqual(post(forged).status_code, 401)
            self.assertEqual(post(self.signed(scope='profile')).status_code, 403)
            self.assertEqual(post(token, origin='https://other.example.test').status_code, 403)
            valid = post(token)
            self.assertEqual(valid.status_code, 200)
            self.assertEqual(valid.headers['cache-control'], 'no-store')
            duplicated = [('authorization', 'Bearer ' + token)] * 2
            self.assertEqual(client.post('/mcp', headers=duplicated, json={}).status_code, 400)
            self.assertFalse(self.admin.put(BASE + '/settings', json={'enabled': False}).json()['enabled'])
            self.assertEqual(post(token).status_code, 401)
            self.admin.put(BASE + '/settings', json={'enabled': True})
            revoke = self.admin.delete(BASE + '/clients/' + self.client_id)
            self.assertEqual(revoke.json()['clients'], [])
            self.assertEqual(post(token).status_code, 401)

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_isolated_grants_for_same_oauth_client(self):
        self.enable()
        self.ingest_samples()
        second = dict(self.grant, subject='observer', read_points=[self.humidity], allow_history=False)
        self.assertEqual(self.admin.post(BASE + '/clients', json=second).status_code, 200)
        with TestClient(self.application(), base_url=RESOURCE.removesuffix('/mcp')) as client:
            def call(subject, name=None, **args):
                headers = {'Authorization': 'Bearer ' + self.signed(sub=subject),
                           'Accept': 'application/json, text/event-stream'}
                payload = dict(jsonrpc='2.0', id=2, method='tools/call' if name else 'tools/list',
                               params=dict(name=name, arguments=args) if name else {})
                reply = client.post('/mcp', headers=headers, json=payload)
                self.assertEqual(reply.status_code, 200, reply.text)
                return reply.json()['result']
            self.assertEqual(len(call(SUBJECT)['tools']), 7)
            self.assertEqual({row['name'] for row in call('observer')['tools']},
                             {'list_nodes', 'list_points', 'get_latest_reading', 'get_network_status', 'get_lora_signal'})
            self.assertEqual(call('observer', 'list_points')['structuredContent']['points'][0]['point_key'],
                             self.humidity)
            sample = call('observer', 'get_latest_reading', point_key=self.humidity)['structuredContent']
            self.assertEqual((sample['unit'], sample['reading']['value']), ('%', 60))
            self.assertTrue(call('observer', 'get_latest_reading', point_key=self.temp)['isError'])
            self.assertTrue(call('observer', 'get_measurement_statistics', point_key=self.humidity,
                                 start=self.now-300, end=self.now)['isError'])
            self.assertTrue(call(SUBJECT, 'get_latest_reading', point_key=self.humidity)['isError'])
            self.assertTrue(call(SUBJECT, 'write_point', point_key=self.temp, value=1)['isError'])
            with self.ingest.cursor() as cur:
                cur.execute("INSERT INTO identity_incidents VALUES ('node_conflict',7,'test')")
            self.ingest.commit()
            self.assertEqual(call(SUBJECT, 'list_nodes')['structuredContent']['nodes'], [])
            self.assertTrue(call(SUBJECT, 'get_latest_reading', point_key=self.temp)['isError'])

    @unittest.skipUnless(HAS_SDK, 'MCP SDK required')
    def test_official_client_scoping_quality_statistics_and_pagination(self):
        import httpx2
        from mcp import Client
        from mcp.client.streamable_http import streamable_http_client

        self.ingest_samples()
        self.enable()
        app = self.application()

        async def exercise():
            async with app.router.lifespan_context(app):
                async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                              headers={'Authorization': 'Bearer ' + self.signed()}) as http:
                    async with Client(streamable_http_client(RESOURCE, http_client=http), read_timeout_seconds=8) as client:
                        tools = (await client.list_tools()).tools
                        self.assertEqual(len(tools), 7)
                        self.assertTrue(all(t.annotations.read_only_hint and not t.annotations.destructive_hint for t in tools))
                        async def call(name, **args):
                            reply = await client.call_tool(name, args)
                            self.assertFalse(reply.is_error, reply.content)
                            return reply.structured_content
                        self.assertEqual((await call('list_nodes'))['nodes'], [dict(node_id=7, name='Sensor')])
                        points = (await call('list_points', node_id=7))['points']
                        self.assertEqual([p['point_key'] for p in points], [self.temp])
                        latest = (await call('get_latest_reading', point_key=self.temp))['reading']
                        self.assertEqual((latest['value'], latest['status'], latest['quality']), (None, 7, 'error'))
                        interval = dict(point_key=self.temp, start=self.now-60, end=self.now)
                        first = await call('get_measurement_history', **interval, limit=3)
                        last = await call('get_measurement_history', **interval, before=first['next_before'])
                        self.assertEqual([r['value'] for r in first['readings'] + last['readings']], [None, None, 20, 0])
                        self.assertIsNone(last['next_before'])
                        stats = await call('get_measurement_statistics', **interval)
                        self.assertEqual((stats['sample_count'], stats['valid_count']), (4, 2))
                        self.assertEqual((stats['minimum'], stats['maximum'], stats['average']), (0, 20, 10))
                        for args in (dict(interval, point_key=self.humidity), dict(interval, limit=201),
                                     dict(interval, end=self.now+32*86400), dict(interval, limit=True),
                                     dict(interval, before=[1, 1]), dict(interval, deployment_id=DEPLOYMENT)):
                            self.assertTrue((await client.call_tool('get_measurement_history', args)).is_error)
        asyncio.run(exercise())
