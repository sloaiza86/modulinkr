"""Registro aislado con índice real, transporte local y un doble del ámbito administrado."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode

from fastapi.testclient import TestClient
import psycopg2

from api import external_mcp, mcp_directory, mcp_registration as protocol
from api.errors import ApiError
from api.mcp_identity import APPLICATIONS, Endpoint, SCOPE, WRITE_SCOPE
from consumer import identity_ingest
from keycloak import mcp_registration as broker
from keycloak.installation import STATE_DIR, Installer, System
from keycloak.management import CONFIGURATION
from keycloak.mcp_client import register
from keycloak.realm import CONFIG_DIR, MANAGED_ATTRIBUTE, LocalIdentity
import test_external_mcp as fixture
from test_external_mcp import BASE, DEPLOYMENT, ISSUER, SUBJECT

RESOURCE = 'https://auth.example.test/mcp'
ENDPOINT = Endpoint(DEPLOYMENT, ISSUER, RESOURCE)
CALLBACK = 'https://assistant.example.test/callback'
CLIENT = 'ml_assistant_' + 'a' * 32
REQUEST = 'b' * 64
ACCOUNT = SimpleNamespace(pw_uid=os.geteuid(), pw_gid=os.getegid())


class Identity(LocalIdentity):
    def __init__(self, path):
        self.system = System(path)
        self.installer = Installer(self.system)
        self.metadata = dict(hostname='auth.example.test')
        self.clients = {}
        self.scopes = [dict(name='basic')]
        self.settings = dict(issuer=ISSUER, gateway_clients={'a': dict(deployment_id=DEPLOYMENT)})
        self.installer.directory(STATE_DIR, 0o750)
        self.installer.directory(CONFIGURATION.parent)
        self.installer.write_file(CONFIGURATION, json.dumps(self.settings))

    def bootstrap(self):
        pass

    def state(self):
        return dict(state='ready', installation_id='c' * 32)

    def owned_realm(self, state):
        return dict(enabled=True, attributes={MANAGED_ATTRIBUTE: 'true'})

    def call(self, path, method='GET', data=None, expected=(200,)):
        if path == '/client-scopes':
            if method == 'POST':
                self.scopes.append(data)
            return self.scopes
        if path.startswith('/clients?'):
            client = parse_qs(path.split('?')[1])['clientId'][0]
            return [self.clients[client]] if client in self.clients else []
        if path == '/clients' and method == 'POST':
            client = data['clientId']
            if client in self.clients:
                raise ValueError('duplicate')
            self.clients[client] = dict(data, id=client)
            return
        client, _, suffix = path.removeprefix('/clients/').partition('/')
        actual = self.clients[client]
        if suffix == 'service-account-user':
            return dict(id='machine-' + client, enabled=True)
        if suffix == 'client-secret':
            return dict(value=actual['secret'])
        if suffix or method != 'GET':
            raise AssertionError(path)
        return actual


class LocalRegistrationTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory(dir='/tmp'))
        self.identity = Identity(root)
        self.enterContext(patch('keycloak.management.pwd.getpwnam', return_value=ACCOUNT))
        self.message = dict(deployment=DEPLOYMENT, resource=RESOURCE, issuer=ISSUER, name='Lectura',
                            allow_writes=False, oauth_client_id=CLIENT, redirect_uri=CALLBACK, mode='direct')

    def provision(self, **changes):
        return broker.provision(self.message | changes, lambda: self.identity, ACCOUNT.pw_gid)

    def test_shared_installation_lock_preserves_existing_directory_mode(self):
        state = self.identity.system.path(STATE_DIR)
        before = state.stat()
        self.provision()
        after = state.stat()
        self.assertEqual(after.st_mode & 0o777, 0o750)
        self.assertEqual((after.st_uid, after.st_gid), (before.st_uid, before.st_gid))
        with self.identity.installer.lock(), self.assertRaises(BlockingIOError):
            self.provision()
        state.chmod(0o770)
        with self.assertRaises(ValueError):
            self.provision()

    def test_fixed_registration_and_trusted_binding(self):
        for changes in (dict(deployment='ab' * 6), dict(resource=RESOURCE + '/other'), dict(mode='other'),
                        dict(issuer=ISSUER + 'other'), dict(mode='agent'), dict(mode='manual'),
                        dict(oauth_client_id='modulinkr-management'), dict(allow_writes=1),
                        dict(redirect_uri='http://elsewhere.test/return'), dict(redirect_uri=None),
                        dict(name='a\nb'), dict(subject='admin'), dict(secret='unknown')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.provision(**changes)
        self.assertFalse(self.identity.clients)
        with patch.object(self.identity, 'owned_realm', return_value={'enabled': False}), self.assertRaises(ValueError):
            self.provision()
        settings = self.identity.settings
        for changes in (dict(issuer=ISSUER + 'other'), dict(gateway_clients={}),
                        dict(gateway_clients=dict(settings['gateway_clients'], b=dict(deployment_id='ab' * 6)))):
            with patch('keycloak.mcp_client.read_configuration', return_value=settings | changes), self.assertRaises(ValueError):
                self.provision()
        self.assertFalse(self.identity.clients)
        self.assertEqual(self.provision(), self.provision())
        for changes in (dict(allow_writes=True), dict(redirect_uri=CALLBACK + '/elsewhere')):
            with self.assertRaises(ValueError):
                self.provision(**changes)
        self.assertEqual(self.identity.clients[CLIENT]['redirectUris'], [CALLBACK])
        self.assertFalse(self.identity.clients[CLIENT]['optionalClientScopes'])
        self.identity.clients[CLIENT]['fullScopeAllowed'] = True
        with self.assertRaises(ValueError):
            self.provision()

    def test_legacy_credentials_and_registry_are_never_overwritten(self):
        owner = self.identity.state()['installation_id']
        old = register(self.identity, owner, ENDPOINT, 'old-service', None, False)
        register(self.identity, owner, ENDPOINT, CLIENT, CALLBACK, False)
        self.assertNotIn('client_secret', old)
        paths = [self.identity.system.path(old['handover_file']), *self.identity.system.path(APPLICATIONS).iterdir()]
        before = {path: path.read_bytes() for path in paths}
        with self.assertRaises(ValueError):
            self.provision()
        args = dict(mode='agent', oauth_client_id=None, redirect_uri=None)
        with patch('keycloak.mcp_registration.secrets.token_hex', side_effect=['e' * 32, 'f' * 64, 'e' * 32]):
            agent = self.provision(**args)
            with self.assertRaises(ValueError):
                self.provision(**args)
        self.assertEqual(set(agent), {'subject', 'client_secret', 'oauth_client_id'})
        self.assertEqual({path: path.read_bytes() for path in paths}, before)
        self.assertEqual(list(self.identity.system.path(CONFIG_DIR / 'mcp').iterdir()), paths[:1])
        directory = self.identity.system.path(protocol.REGISTRATIONS)
        self.assertEqual(directory.stat().st_mode & 0o777, 0o750)
        index, = directory.iterdir()
        self.assertEqual(index.stat().st_mode & 0o777, 0o640)
        self.assertNotIn(agent['client_secret'], index.read_text())

    def test_socket_roundtrip_and_rejection(self):
        location = self.identity.system.root / 'register.sock'
        options = dict(mode='agent', name='Control', redirect_uri=None, oauth_client_id=None, allow_writes=False)
        self.enterContext(patch.object(protocol, 'SOCKET', location))
        self.enterContext(patch.object(protocol, 'check_socket', side_effect=[None, FileNotFoundError(), None, None]))
        with patch.object(os, 'chown'):
            server = self.enterContext(broker.listener(ACCOUNT.pw_gid))
        server.settimeout(4)

        def accept():
            channel, _ = server.accept()
            with channel:
                broker.handle(channel, ACCOUNT, lambda: self.identity)

        with (ThreadPoolExecutor(1) as pool, patch.object(protocol, 'check_peer') as check):
            worker = pool.submit(accept)
            result = protocol.register(ENDPOINT, **options)
            worker.result(timeout=5)
            self.assertEqual([call.args[1] for call in check.call_args_list], [0, ACCOUNT.pw_uid])
        self.assertEqual(result['client_secret'], self.identity.clients[result['oauth_client_id']]['secret'])
        channel = Mock()
        channel.getsockopt.return_value = struct.pack('iII', 20, 101, 101)
        with patch.object(socket, 'SO_PEERCRED', 17, create=True):
            protocol.check_peer(channel, 101)
            with self.assertRaises(ValueError):
                protocol.check_peer(channel, 102)
            factory = Mock()
            broker.handle(channel, SimpleNamespace(pw_uid=102), factory)
            factory.assert_not_called()
            self.assertEqual(channel.sendall.call_args.args[0], b'{}')
        for data in (b'{}{}', b'[]', b'a' * (protocol.MAX_MESSAGE + 1)):
            channel.recv.side_effect = [data, b'']
            with self.assertRaises(ValueError):
                protocol.receive(channel, 1)


@unittest.skipUnless(fixture.HAS_SDK and os.environ.get('MODULINKR_TEST_POSTGRES_BIN'), 'MCP and PostgreSQL required')
class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(fixture, 'RESOURCE', RESOURCE))
        self.case = fixture.McpPostgresTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.admin = self.case.admin
        self.case.provider.users.return_value.append(dict(id='admin', enabled=True, username='admin'))
        self.identity = Identity(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch('keycloak.management.pwd.getpwnam', return_value=ACCOUNT))
        self.index = self.identity.system.path(protocol.REGISTRATIONS)
        self.enterContext(patch.object(mcp_directory, 'REGISTRATIONS', self.index))
        self.enterContext(patch('api.mcp_connect.pending', side_effect=self.pending))
        self.register = self.enterContext(patch.object(protocol, 'register', side_effect=self.provision))
        self.apps = {}
        with self.case.root, self.case.root.cursor() as cursor:
            cursor.execute("""CREATE TABLE modulinkr_mcp.test_requests (id text PRIMARY KEY);
                           GRANT SELECT,DELETE ON modulinkr_mcp.test_requests TO "modulinkr-api" """)
        self.request()
        self.read = dict(read_points=[self.case.temp], write_points=[], allow_history=False)
        self.direct = dict(self.read, mode='direct', request_id=REQUEST)
        self.manual = dict(self.read, mode='manual', redirect_uri=CALLBACK, name='Lectura')
        self.agent = dict(self.read, mode='agent', name='Automatización')
        self.assertTrue(self.admin.put(BASE + '/settings', json={'enabled': True}).json()['enabled'])
        sample = dict(origin=7, device_uid=fixture.UID, catalog_tag=fixture.TAG, boot_id=1, seq=1,
                      ts=self.case.now - 1, v=[21.5, 60.0], st=[0, 0])
        identity_ingest.telemetry(self.case.writer, 255, dict(deployment_id=DEPLOYMENT, samples=[sample]), Counter())
        self.http = self.enterContext(TestClient(self.case.application(), base_url=RESOURCE.removesuffix('/mcp')))

    def provision(self, endpoint, **options):
        self.assertEqual(endpoint, ENDPOINT)
        return broker.provision(dict(options, **vars(endpoint)), lambda: self.identity, ACCOUNT.pw_gid)

    def request(self, key=REQUEST, **changes):
        with self.case.root, self.case.root.cursor() as cursor:
            cursor.execute('INSERT INTO modulinkr_mcp.test_requests VALUES (%s)', (key,))
        query = urlencode(dict(client_id=CLIENT, redirect_uri=CALLBACK, scope=SCOPE, state='opaque'))
        self.apps[key] = dict(oauth_client_id=CLIENT, name='Sensor Ambiental', redirect_uri=CALLBACK,
                              allow_writes=True, authorization_url=ISSUER + '/protocol/openid-connect/auth?' + query) | changes

    def pending(self, cursor, endpoint, request_id, *, consume=False, writes=False):
        self.assertEqual(endpoint, ENDPOINT)
        sql = ('DELETE FROM modulinkr_mcp.test_requests WHERE id=%s RETURNING id' if consume
               else 'SELECT id FROM modulinkr_mcp.test_requests WHERE id=%s')
        cursor.execute(sql, (request_id,))
        if not cursor.fetchone():
            raise ApiError(410, 'external_mcp_request_expired')
        app = self.apps[request_id].copy()
        if consume:
            app['authorization_url'] += '&prompt=consent'
            if writes:
                app['authorization_url'] = app['authorization_url'].replace(SCOPE, SCOPE + '+' + WRITE_SCOPE)
        return app

    def connect(self, body):
        response = self.admin.post(BASE + '/connect', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return response.json()

    def clients(self):
        return {row['client_id']: row for row in self.admin.get(BASE + '/status').json()['clients']}

    def tool(self, client, subject, name=None, **args):
        token = self.case.signed(azp=client, sub=subject, scope=SCOPE + ' ' + WRITE_SCOPE)
        return self.http.post('/mcp', headers={'Authorization': 'Bearer ' + token,
                              'Accept': 'application/json, text/event-stream'},
                              json=dict(jsonrpc='2.0', id=3, method='tools/call' if name else 'tools/list',
                                        params=dict(name=name, arguments=args) if name else {}))

    def test_preview_cancel_or_expire_then_commit_and_reuse_without_widening(self):
        for _ in range(2):
            preview = self.admin.post(BASE + '/preview', json=dict(request_id=REQUEST))
            self.assertEqual(preview.json(), dict(name='Sensor Ambiental', redirect_uri=CALLBACK, allow_writes=True))
            self.assertEqual(preview.headers['cache-control'], 'no-store')
        self.register.assert_not_called()
        self.assertFalse(self.clients())
        self.assertEqual(self.tool(CLIENT, 'admin').status_code, 401)
        result = self.connect(self.direct)
        self.assertEqual(set(result), {'client_id', 'status', 'oauth_client_id', 'authorization_url'})
        self.assertEqual(result['oauth_client_id'], CLIENT)
        self.assertEqual(result['authorization_url'], self.apps[REQUEST]['authorization_url'] + '&prompt=consent')
        self.assertFalse(self.identity.clients[CLIENT]['optionalClientScopes'])
        before = self.clients()
        self.assertEqual(before[result['client_id']]['subject'], 'admin')
        for action, body in (('/preview', dict(request_id=REQUEST)), ('/connect', self.direct)):
            reply = self.admin.post(BASE + action, json=body)
            self.assertEqual(reply.json()['error']['code'], 'external_mcp_request_expired')
        self.request()
        again = self.connect(dict(self.direct, allow_history=True, read_points=[self.case.humidity],
                                  write_points=[self.case.write]))
        self.assertEqual(again['client_id'], result['client_id'])
        self.assertNotIn(WRITE_SCOPE, again['authorization_url'])
        self.assertEqual(self.clients(), before)
        self.assertEqual(len(self.identity.clients), 1)

    def test_explicit_write_scope_and_read_only_reuse_by_another_account(self):
        grant = self.connect(dict(self.direct, write_points=[self.case.write], allow_history=True))
        self.assertIn(WRITE_SCOPE, grant['authorization_url'])
        self.assertEqual(self.identity.clients[CLIENT]['optionalClientScopes'], [WRITE_SCOPE])
        self.assertIn('integrations.mcp.writes', self.case.management.actor.call_args.kwargs['permissions'])
        self.request()
        self.case.management.actor.return_value['user']['id'] = SUBJECT
        second = self.connect(self.direct)
        self.assertNotIn(WRITE_SCOPE, second['authorization_url'])
        self.assertFalse(self.register.call_args.kwargs['allow_writes'])
        clients = self.clients()
        self.assertEqual(clients[grant['client_id']]['write_points'], [self.case.write])
        self.assertFalse(clients[second['client_id']]['write_points'])
        external_mcp.revoke_account_access(self.case.reader, DEPLOYMENT, ISSUER, SUBJECT)
        self.assertEqual(set(self.clients()), {grant['client_id']})
        self.assertEqual(self.tool(CLIENT, SUBJECT).status_code, 401)
        self.assertEqual(self.tool(CLIENT, 'admin', 'list_write_points').status_code, 200)

    def test_activity_upgrade_minimal_permissions_and_stale_call(self):
        from api.mcp_service import ServerQueries

        grant = self.admin.post(BASE + '/clients', json=self.case.grant).json()['client_id']
        before = self.clients()[grant]
        with self.case.root, self.case.root.cursor() as cursor:
            # La instalación anterior ya tiene concesiones y carece de la tabla de actividad.
            cursor.execute('DROP TABLE modulinkr_mcp.activity')
            ENDPOINT.provision(cursor)
            cursor.execute("""SELECT has_column_privilege('modulinkr-mcp','modulinkr_mcp.activity','last_used_at','UPDATE'),
                has_column_privilege('modulinkr-mcp','modulinkr_mcp.activity','client_id','UPDATE'),
                has_column_privilege('modulinkr-api','modulinkr_mcp.activity','last_used_at','UPDATE'),
                has_column_privilege('modulinkr-mcp','modulinkr_mcp.clients','read_points','UPDATE')""")
            self.assertEqual(cursor.fetchone(), (True, False, False, False))
        self.assertEqual(self.clients()[grant], before)
        self.assertEqual(self.tool(fixture.CLIENT, SUBJECT, 'list_points').status_code, 200)
        after = self.clients()[grant]
        self.assertIsNotNone(after['last_used_at'])
        with self.case.root, self.case.root.cursor() as cursor:
            ENDPOINT.provision(cursor)
        self.assertEqual(self.clients()[grant], after)
        self.admin.delete(BASE + '/clients/' + grant)
        new = self.admin.post(BASE + '/clients', json=self.case.grant).json()['client_id']
        token = SimpleNamespace(client_id=fixture.CLIENT, subject=SUBJECT, claims=dict(grant_id=grant))
        ServerQueries(self.case.mcp_db, ENDPOINT).note_activity(token)
        self.assertIsNone(self.clients()[new]['last_used_at'])

    def test_failed_registration_rolls_back_request_and_grant(self):
        with patch.object(protocol, 'register', side_effect=OSError('private failure')):
            reply = self.admin.post(BASE + '/connect', json=self.direct)
        self.assertEqual(reply.json(), {'error': {'code': 'external_mcp_registration_failed'}})
        with patch.object(external_mcp, 'insert_grant', side_effect=psycopg2.OperationalError()):
            reply = self.admin.post(BASE + '/connect', json=self.direct)
        self.assertEqual(reply.status_code, 503)
        self.assertIn(CLIENT, self.identity.clients)
        self.assertFalse(self.clients())
        self.assertEqual(self.tool(CLIENT, 'admin', 'list_points').status_code, 401)
        retry = self.connect(self.direct)
        self.assertIn(retry['client_id'], self.clients())
        self.assertEqual(len(self.identity.clients), 1)

    def test_malformed_or_unauthorized_request_does_not_register_anything(self):
        for body in (dict(self.direct, subject=SUBJECT), dict(self.agent, oauth_client_id='forced'),
                     dict(self.agent, redirect_uri=CALLBACK), dict(self.agent, client_secret='forced'),
                     dict(self.manual, issuer=ISSUER), dict(self.manual, subject='unknown'),
                     dict(self.manual, read_points=['e' * 32]), dict(self.agent, read_points=[]),
                     dict(self.direct, request_id='wrong'), dict(self.direct, read_points=[self.case.write])):
            with self.subTest(fields=sorted(body)):
                self.assertIn(self.admin.post(BASE + '/connect', json=body).status_code, (409, 422))
        for value in ('http://public.test/callback', CALLBACK + '#token', CALLBACK + '?forward=yes',
                      'https://app.test:99999/return', 'https://a@b.test/return', 'https://app.test/*'):
            reply = self.admin.post(BASE + '/connect', json=dict(self.manual, redirect_uri=value))
            self.assertEqual(reply.json()['error']['code'], 'external_mcp_callback_invalid')
        app = self.apps[REQUEST]
        url = app['authorization_url']
        for invalid in (url.replace('auth.example', 'elsewhere.example'), url.replace(CLIENT, 'unknown'),
                        url + '&client_secret=a', url + '&redirect_uri=b', url + '#fragment'):
            with patch.dict(app, authorization_url=invalid):
                self.assertEqual(self.admin.post(BASE + '/connect', json=self.direct).status_code, 503)
        with patch.dict(app, allow_writes=False):
            body = dict(self.direct, write_points=[self.case.write])
            self.assertEqual(self.admin.post(BASE + '/connect', json=body).status_code, 403)
        self.case.management.actor.side_effect = ApiError(403, 'permission_denied')
        for action, data in (('/preview', dict(request_id=REQUEST)), ('/connect', self.agent), ('/connect', body)):
            self.assertEqual(self.admin.post(BASE + action, json=data).status_code, 403)
            expected = ('integrations.mcp.view', 'integrations.mcp.credentials', 'integrations.mcp.configure')
            if data == body:
                expected += ('integrations.mcp.writes',)
            self.assertEqual(self.case.management.actor.call_args.kwargs['permissions'], expected)
        self.register.assert_not_called()

    def test_interactive_manual_and_agent_scopes_real_read_and_revocation(self):
        legacy = self.admin.post(BASE + '/clients', json=self.case.grant).json()['client_id']
        for body in (self.direct, self.manual, dict(self.manual, subject=SUBJECT), self.agent):
            with self.subTest(mode=body['mode']):
                result = self.connect(body)
                client, grant = result['oauth_client_id'], result['client_id']
                subject = self.clients()[grant]['subject']
                if body['mode'] == 'agent':
                    self.assertRegex(client, r'^ml_agent_[0-9a-f]{32}$')
                    self.assertEqual(subject, 'machine-' + client)
                    self.assertEqual(set(result), {'client_id', 'oauth_client_id', 'status', 'client_secret'})
                    secret = result['client_secret']
                    self.assertEqual(self.identity.clients[client]['secret'], secret)
                    self.assertNotIn(secret, json.dumps(result['status']))
                    for route in ('/directory', '/status'):
                        self.assertNotIn(secret, self.admin.get(BASE + route).text)
                    for path in self.index.iterdir():
                        self.assertNotIn(secret, path.read_text())
                else:
                    self.assertNotIn('client_secret', result)
                    self.assertEqual(subject, body.get('subject', 'admin'))
                self.assertEqual(self.tool(client, subject).status_code, 200)
                self.assertEqual(self.tool(client, 'unknown').status_code, 401)
                for name, args in (('get_latest_reading', dict(point_key=self.case.humidity)),
                                   ('get_measurement_history', dict(point_key=self.case.temp, start=1, end=2)),
                                   ('write_point', dict(point_key=self.case.write, value=1))):
                    denial = self.tool(client, subject, name, **args)
                    self.assertTrue(denial.json()['result']['isError'])
                self.assertIsNone(self.clients()[grant]['last_used_at'])
                call = self.tool(client, subject, 'get_latest_reading', point_key=self.case.temp)
                reading = call.json()['result']['structuredContent']
                self.assertEqual((reading['unit'], reading['reading']['value']), ('°C', 21.5))
                self.assertGreaterEqual(self.clients()[grant]['last_used_at'], self.case.now)
                self.assertIsNone(self.clients()[legacy]['last_used_at'])
                self.assertEqual(self.admin.delete(BASE + '/clients/' + grant).status_code, 200)
                self.assertEqual(self.tool(client, subject, 'list_points').status_code, 401)
                with self.case.root, self.case.root.cursor() as cursor:
                    cursor.execute('SELECT 1 FROM modulinkr_mcp.activity WHERE client_id=%s', (grant,))
                    self.assertIsNone(cursor.fetchone())
        self.assertEqual(set(self.clients()), {legacy})
        self.assertEqual(self.tool(fixture.CLIENT, SUBJECT, 'list_points').status_code, 200)
        self.assertIsNotNone(self.clients()[legacy]['last_used_at'])
