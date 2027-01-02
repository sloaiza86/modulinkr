"""Pruebas aisladas del cambio de dirección en una instalación de Planta Norte."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_server_certificate_operations import SharedCertificateSetup, HOST, REQUEST
from test_external_mqtt_postgres import PostgresFixture
from api import server_address, server_address_config as config
from api.identities import Principal
from api.server_address_worker import AddressChanges
from keycloak.installation import Installer, System
from keycloak.mcp_client import register


NEW = 'server.example.test'
DEPLOYMENT = '010203040506'
OWNER = dict(deployment_id=DEPLOYMENT, device_uid='abcdefabcdef', gateway_fingerprint='b' * 64)
ACCOUNT = 'c' * 64
OLD_ENDPOINT = config.endpoint(DEPLOYMENT, HOST)
NEW_ENDPOINT = config.endpoint(DEPLOYMENT, NEW)


@unittest.skipUnless(all(os.environ.get(key) for key in ('MODULINKR_TEST_JAVA_HOME', 'MODULINKR_TEST_KEYCLOAK_HOME')),
                     'Requiere Java y Keycloak locales')
class KeycloakAddressTests(unittest.TestCase):
    def test_existing_oauth_clients(self):
        from keycloak.embedded_validation import run_validation
        with TemporaryDirectory() as output, patch.object(run_validation, 'validate', self.exercise):
            run_validation.run(Path(os.environ['MODULINKR_TEST_JAVA_HOME']),
                               Path(os.environ['MODULINKR_TEST_KEYCLOAK_HOME']), Path(output))

    def exercise(self, base, api, certificate):
        from keycloak.embedded_validation.run_validation import prepare_realm
        realm, identity, *_ = prepare_realm(api)
        try:
            with TemporaryDirectory() as storage:
                identity.system = System(storage)
                identity.installer = Installer(identity.system)
                owner = secrets.token_hex(16)
                identity.bootstrap = lambda: None
                identity.state = lambda: dict(installation_id=owner, state='ready')
                identity.owned_realm = lambda _: identity.call('')
                callback = 'https://assistant.example.test/callback'
                register(identity, owner, OLD_ENDPOINT, 'mcp-assistant', callback, False)
                agent = register(identity, owner, OLD_ENDPOINT, 'mcp-agent', None, True)
                secret = identity.read(agent['handover_file'])['client_secret']
                config.mcp_clients(identity, OLD_ENDPOINT, NEW_ENDPOINT, change=False)
                for source, target in ((OLD_ENDPOINT, NEW_ENDPOINT), (NEW_ENDPOINT, OLD_ENDPOINT)):
                    config.mcp_clients(identity, source, target, change=True)
                    item = identity.client('mcp-assistant')
                    self.assertEqual(item['redirectUris'], [callback])
                    self.assertEqual(item['attributes']['modulinkr.mcp.resource'], target.resource)
                    with httpx.Client(verify=ssl.create_default_context(cafile=str(certificate)), trust_env=False, timeout=10) as http:
                        reply = http.post(base + '/realms/' + realm + '/protocol/openid-connect/token',
                                          data=dict(grant_type='client_credentials', client_id='mcp-agent',
                                                    client_secret=secret))
                        self.assertEqual(reply.status_code, 200)
                        import jwt
                        token = reply.json()['access_token']
                        issuer = base + '/realms/' + realm
                        keys = http.get(issuer + '/protocol/openid-connect/certs').json()['keys']
                        key = next(k for k in keys if k['kid'] == jwt.get_unverified_header(token)['kid'])
                        claims = jwt.decode(token, jwt.PyJWK.from_dict(key).key, algorithms=['RS256'],
                                            issuer=issuer, audience=target.resource)
                        audiences = claims['aud'] if isinstance(claims['aud'], list) else [claims['aud']]
                        self.assertIn(target.resource, audiences)
                        self.assertNotIn(source.resource, audiences)
        finally:
            api.call('/admin/realms/' + realm, 'DELETE', expected=(204,))


class AddressContract(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(server_address.router, prefix='/api/v1')
        manage = Mock()
        manage.store.connection.return_value = nullcontext(None)
        manage.actor.return_value = {'claims': {'sub': 'operator'}}
        app.state.user_management = manage
        self.client = self.enterContext(TestClient(app))
        self.actor = manage.actor
        self.scope = self.enterContext(patch.object(server_address, '_require_service_scope', return_value=Principal(
            OWNER['gateway_fingerprint'], OWNER['device_uid'], DEPLOYMENT, 'gateway_api')))
        self.worker = self.enterContext(patch.object(server_address, 'worker_call', return_value=dict(
            state='preparing', previous=HOST, host=NEW, request_id=REQUEST, expires_at=time.time() + 300,
            reason=None, certificate_sha256=None, certificate_pem=None)))

    def test_strict_admin_and_machine_scope(self):
        url = '/api/v1/server-address'
        body = dict(action='prepare', request_id=REQUEST, host=NEW, previous=HOST)
        self.assertEqual(self.client.post(url, json=body).status_code, 401)
        self.assertEqual(self.client.post(url, json=dict(body, command='anything')).status_code, 422)
        self.assertEqual(self.client.post(url, json=dict(body, action='cancel')).status_code, 400)
        self.worker.assert_not_called()
        headers = {'Authorization': 'Bearer test', 'Host': 'other.test'}
        self.assertEqual(self.client.post(url, json=body, headers=headers).status_code, 200)
        message = self.worker.call_args.args[0]
        self.assertEqual(message['host'], NEW)
        self.assertEqual(message['gateway_fingerprint'], OWNER['gateway_fingerprint'])
        self.assertTrue(self.actor.call_args.kwargs['admin'])
        self.assertNotIn('Bearer', str(message))
        self.assertNotIn('operator', str(message))
        self.assertEqual(self.client.post(url, json=dict(action='apply', request_id=REQUEST)).status_code, 401)
        for action in ('status', 'confirm', 'cancel'):
            self.assertEqual(self.client.post(url, json=dict(action=action, request_id=REQUEST)).status_code, 200)
        from api.errors import ApiError
        self.scope.side_effect = ApiError(403, 'permission_denied')
        self.assertEqual(self.client.post(url, json=body, headers=headers).status_code, 403)

    def test_unrelated_destination(self):
        for other in ('192.0.2.2', '127.0.0.1', '169.254.169.254'):
            with patch.object(socket, 'getaddrinfo', side_effect=[
                    [(None, None, None, None, ('192.0.2.1', 0))], [(None, None, None, None, (other, 0))]]):
                with self.assertRaisesRegex(ValueError, 'server_address_mismatch'):
                    config.same_destination(HOST, NEW)


class AddressTransaction(SharedCertificateSetup, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.directory = self.directory.resolve()
        for attr in ('hostname', 'provider', 'leaf', 'key', 'root', 'local_ca_key', 'endpoint'):
            setattr(self.provider, attr, getattr(self.provider, attr).resolve())
        self.provider.paths = tuple((path,) for path in (self.provider.leaf, self.provider.key, self.provider.root))
        self.executor = self.enterContext(ThreadPoolExecutor(max_workers=1))
        self.jobs = self.directory / 'jobs'
        self.jobs.mkdir()
        self.enterContext(patch.object(config, 'same_destination'))
        self.clients = self.enterContext(patch.object(config, 'mcp_clients'))
        self.database = self.enterContext(patch.object(config, 'mcp_database'))
        self.pending_accounts = self.enterContext(patch.object(config, 'pending_accounts'))
        self.services = self.enterContext(patch.object(config, 'check_services'))
        self.tls = self.enterContext(patch.object(config, 'verify_services'))
        self.enterContext(patch.object(config.ServerConfiguration, '_lock', return_value=nullcontext(None)))
        self.enterContext(patch.object(config.ServerConfiguration, '_restart'))
        self.enterContext(patch.object(config.ServerConfiguration, '_reload_tls'))
        self.enterContext(patch('api.server_address_worker.ServerConfiguration',
                                side_effect=lambda *args: config.ServerConfiguration(*args, root=self.directory)))
        self.restart()
        self.fixture()

    def fixture(self):
        cfg = self.ops.configuration
        self.endpoint.update(host=HOST, port=9883)
        self.provider.endpoint.write_text(json.dumps(self.endpoint))
        self.origin = 'https://viewer.example.test:9443'
        self.callback = 'https://application.example.test/login'
        self.files = {
            cfg.identity / 'keycloak.conf': 'hostname=https://' + HOST + '\nhttp-host=127.0.0.1\n',
            cfg.state / 'install.json': dict(hostname=HOST),
            cfg.state / 'https.json': dict(host=HOST),
            cfg.etc / 'user-management.json': dict(issuer=OLD_ENDPOINT.issuer,
                gateway_clients={'gw': dict(deployment_id=DEPLOYMENT, origin=self.origin)}),
            cfg.identity / 'gateways/gw.json': dict(issuer=OLD_ENDPOINT.issuer, public_origin=self.origin),
            cfg.etc / 'viewer-address/gw.json': dict(issuer=OLD_ENDPOINT.issuer, deployment=DEPLOYMENT, origin=self.origin),
            cfg.etc / 'mcp-registrations/id.json': dict(**vars(OLD_ENDPOINT), allow_writes=False,
                                                       redirect_uri=self.callback),
        }
        proxy = f'    server_name {HOST};\n    proxy_set_header Host {HOST};\n'
        if cfg.native:
            for name in ('api', 'keycloak'):
                self.files[cfg.root / 'etc/nginx/conf.d' / ('modulinkr-' + name + '.conf')] = proxy
            self.files[cfg.etc / 'broker.env'] = 'MODULINKR_BROKER_ADDR=' + HOST + '\nLOCAL=127.0.0.1\n'
        else:
            self.files[cfg.etc / 'nginx.conf'] = proxy
        for path, data in self.files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data if isinstance(data, str) else json.dumps(data))
            path.chmod(0o600)
        self.originals = {path: path.read_bytes() for path in (*self.files, self.provider.leaf, self.provider.key,
                                                           self.provider.hostname, self.provider.endpoint)}

    def restart(self):
        self.ops = AddressChanges(self.provider, self.jobs, self.executor, threading.RLock())

    def request(self, operation, **extra):
        data = dict(action='server_address', operation=operation, request_id=REQUEST, **OWNER)
        if operation in ('prepare', 'apply'):
            data['account'] = ACCOUNT
        if operation == 'prepare':
            data.update(host=NEW, previous=HOST)
        return self.ops.call({**data, **extra})

    def wait(self):
        self.executor.submit(lambda: None).result(timeout=10)
        return self.request('status')

    def prepare(self):
        self.assertEqual(self.request('prepare')['state'], 'preparing')
        prepared = self.wait()
        self.assertEqual(prepared['state'], 'prepared', prepared['reason'])
        self.assertEqual(prepared['certificate_sha256'], config.fingerprint(self.provider.leaf.read_bytes()))
        self.assertNotIn('PRIVATE', prepared['certificate_pem'])
        self.assertEqual(self.provider._host(), HOST)
        self.assertNotEqual(self.leaf, self.provider.leaf.read_bytes())
        self.assertEqual(self.request('prepare'), prepared)

    def apply(self):
        self.prepare()
        self.assertEqual(self.request('apply')['state'], 'applying')
        self.assertEqual(self.wait()['state'], 'applied')
        cfg = self.ops.configuration
        self.assertEqual(self.provider._host(), NEW)
        self.assertEqual(config.read_json(self.provider.endpoint), dict(self.endpoint, host=NEW))
        self.assertEqual(config.read_json(cfg.etc / 'viewer-address/gw.json')['origin'], self.origin)
        self.assertEqual(config.read_json(cfg.etc / 'mcp-registrations/id.json'),
                         dict(**vars(NEW_ENDPOINT), allow_writes=False, redirect_uri=self.callback))
        self.assertEqual(config.read_json(cfg.identity / 'gateways/gw.json')['issuer'], NEW_ENDPOINT.issuer)
        self.assertEqual(config.read_json(cfg.etc / 'user-management.json')['gateway_clients']['gw']['origin'], self.origin)
        self.assertEqual(config.read_json(cfg.state / 'install.json')['hostname'], NEW)
        self.assertEqual(self.provider._aliases(), (HOST,))

    def unchanged(self):
        for path, original in self.originals.items():
            self.assertEqual(path.read_bytes(), original, path.name)
        self.assertFalse(self.ops.configuration.pending.exists())
        self.assertFalse(self.ops.backup.exists())

    def test_private_api_socket_authorization_and_effective_mqtt(self):
        from urllib.parse import quote
        from api import certificate_operation_routes as routes, certificate_operation_worker as worker
        from api.app import create_app
        from api.configuration import Settings
        from api.identities import IdentityRegistry
        from test_security import CertificateFactory, LocalIssuer, NoDatabase

        binding = Path(self.enterContext(TemporaryDirectory(dir='/tmp'))) / 'tls.sock'
        listener = self.enterContext(worker.CertificateSocketServer(str(binding), worker.CertificateRequest))
        with (patch.object(worker, 'PublicCertificateOperations', return_value=self.provider),
              patch.object(worker, 'MqttCertificateOperations'),
              patch.object(worker, 'ConsumerIssuerRotation'),
              patch.object(worker, 'EquipmentIssuerRotation')):
            listener.operations = worker.CertificateOperations('native', self.directory / 'worker')
        self.addCleanup(listener.operations.executor.shutdown)
        thread = threading.Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(listener.shutdown)
        self.enterContext(patch.dict(routes.PATHS, native=str(binding), compose=str(binding)))
        factory = CertificateFactory()
        settings = Settings(str(self.directory / 'registry.sqlite'), 'fixture-proxy-' * 4,
                            mqtt_endpoint_file=str(self.provider.endpoint))
        registry = IdentityRegistry(settings.registry_path)
        management = Mock()
        management.store.connection.side_effect = lambda: nullcontext(None)
        management.actor.return_value = {'claims': {'sub': 'first'}}
        app = create_app(settings, NoDatabase(), registry, LocalIssuer(factory), user_management=management)
        api = self.enterContext(TestClient(app))
        pem = factory.identity(DEPLOYMENT, 'gateway_api')
        registry.register(pem, DEPLOYMENT, DEPLOYMENT, 'gateway_api')
        headers = {'x-modulinkr-proxy-key': settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                   'x-modulinkr-client-cert': quote(pem)}
        admin = {**headers, 'authorization': 'Bearer fixture'}
        url = '/api/v1/server-address'
        start = dict(action='prepare', request_id=REQUEST, previous=HOST, host=NEW)
        self.assertEqual(api.post(url, json=start).status_code, 401)
        self.assertEqual(api.post(url, json=start, headers=admin).json()['state'], 'preparing')
        listener.operations.executor.submit(lambda: None).result(timeout=10)
        status = api.post(url, json=dict(action='status', request_id=REQUEST), headers=headers)
        self.assertEqual(status.json()['state'], 'prepared')
        self.assertEqual(status.headers['x-modulinkr-gateway-uid'], DEPLOYMENT)
        self.assertEqual(status.headers['x-modulinkr-deployment-id'], DEPLOYMENT)
        self.assertEqual(api.get('/api/v1/mqtt/endpoint', headers=headers).json()['host'], HOST)
        management.actor.return_value = {'claims': {'sub': 'other'}}
        apply = dict(action='apply', request_id=REQUEST)
        self.assertEqual(api.post(url, json=apply, headers=admin).status_code, 403)
        management.actor.return_value = {'claims': {'sub': 'first'}}
        self.assertEqual(api.post(url, json=apply, headers=admin).json()['state'], 'applying')
        listener.operations.executor.submit(lambda: None).result(timeout=10)
        self.assertEqual(api.post(url, json=dict(action='confirm', request_id=REQUEST),
                                  headers=headers).json()['state'], 'confirmed')
        broker = api.get('/api/v1/mqtt/endpoint', headers=headers).json()
        self.assertEqual((broker['host'], broker['port']), (NEW, 9883))

    def test_native_confirmation_and_renewal(self):
        self.apply()
        self.assertEqual(self.request('confirm')['state'], 'confirmed')
        self.restart()
        self.assertEqual(self.request('confirm')['state'], 'confirmed')
        self.assertFalse(self.ops.backup.exists())
        self.assertEqual(config.read_json(self.ops.configuration.history)['aliases'], [HOST])
        leaf, key, ca = self.provider._issue_local()
        for host in (HOST, NEW):
            config.setup_tls.check_material(host, leaf.decode(), key.decode(), ca.decode())

    def test_compose_cancel_after_restart(self):
        self.provider.platform = 'compose'
        self.restart()
        self.fixture()
        self.apply()
        self.restart()
        self.request('cancel')
        self.assertEqual(self.wait()['state'], 'cancelled')
        self.unchanged()

    def test_ownership_expiry_and_replay(self):
        self.prepare()
        for operation, extra in [('status', dict(gateway_fingerprint='e' * 64)), ('apply', dict(account='d' * 64)),
                                 ('cancel', dict(device_uid='ab' * 6)), ('confirm', dict(deployment_id='12' * 6))]:
            with self.assertRaisesRegex(ValueError, 'forbidden'):
                self.request(operation, **extra)
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.request('prepare', request_id='e' * 32)
        with patch('api.server_address_worker.time.time', return_value=time.time() + 1800):
            self.ops.tick()
        self.assertEqual(self.wait()['reason'], 'server_address_expired')
        self.unchanged()

    def test_denies_invalid_names_and_foreign_material(self):
        for host in ('', 'local', 'https://other.test', '127.0.0.1', 'host:444', 'bad.test/path', '169.254.0.1'):
            with self.assertRaisesRegex(ValueError, 'invalid'):
                self.request('prepare', host=host)
        self.provider.local_ca_key.unlink()
        self.request('prepare')
        self.assertEqual(self.wait()['reason'], 'server_address_certificate_invalid')
        self.unchanged()

    def test_failed_service_check_reverts_all(self):
        self.prepare()
        self.services.side_effect = [OSError('private'), None]
        self.request('apply')
        self.assertEqual(self.wait()['state'], 'rolled_back')
        self.assertNotIn('private', self.ops.record.read_text())
        self.unchanged()

    def test_interruption_restores_previous_configuration(self):
        self.apply()
        self.ops._save('applying')
        self.restart()
        self.assertEqual(self.wait()['state'], 'rolled_back')
        self.unchanged()

    def test_interruption_after_confirmation_keeps_the_new_host(self):
        self.apply()
        self.ops.configuration.confirm(self.ops.job)
        self.restart()
        self.assertEqual(self.wait()['state'], 'confirmed')
        self.assertEqual(self.provider._host(), NEW)
        self.assertFalse(self.ops.backup.exists())

    def test_expired_confirmation_and_changed_destination(self):
        self.apply()
        with patch('api.server_address_worker.time.time', return_value=time.time() + 301):
            self.ops.tick()
        self.assertEqual(self.wait()['state'], 'rolled_back')
        self.unchanged()

    def test_dns_change_during_review(self):
        self.prepare()
        with patch.object(config, 'same_destination', side_effect=ValueError(config.MISMATCH)):
            self.request('apply')
            self.assertEqual(self.wait()['reason'], config.MISMATCH)
        self.unchanged()

    def test_write_interruption_restores_partial_files(self):
        self.prepare()
        replace = config.change_file
        interrupted = False

        def partial(path, value):
            nonlocal interrupted
            replace(path, value)
            if not interrupted and path == self.provider.endpoint:
                interrupted = True
                raise OSError()

        with patch.object(config, 'change_file', side_effect=partial):
            self.request('apply')
            self.assertEqual(self.wait()['state'], 'rolled_back')
        self.assertTrue(interrupted)
        self.unchanged()

    def test_registration_lock_protects_the_pending_transition(self):
        from keycloak.mcp_registration import registration_lock
        from types import SimpleNamespace
        self.prepare()
        identity = SimpleNamespace(system=SimpleNamespace(path=lambda _: self.ops.configuration.state,
                                                          owner=os.geteuid()))
        with self.assertRaisesRegex(ValueError, 'server_address_pending'), registration_lock(identity):
            self.fail()
        self.request('cancel')
        self.assertEqual(self.wait()['state'], 'cancelled')
        with registration_lock(identity):
            self.assertFalse(self.ops.configuration.pending.exists())

    def test_cancellation_during_preparation(self):
        started, finish = threading.Event(), threading.Event()

        def delay(*args, **kwargs):
            started.set()
            finish.wait(3)

        self.tls.side_effect = delay
        self.request('prepare')
        self.assertTrue(started.wait(5))
        self.request('cancel')
        finish.set()
        self.assertEqual(self.wait()['state'], 'cancelled')
        self.unchanged()

    def test_recovery_retries(self):
        self.prepare()
        self.services.side_effect = [OSError(), OSError(), None]
        self.request('apply')
        self.assertEqual(self.wait()['state'], 'recovery_required')
        self.assertTrue(self.ops.backup.exists())
        self.request('cancel')
        self.assertEqual(self.wait()['state'], 'cancelled')
        self.unchanged()


class AddressConfigIntegration(unittest.TestCase):
    def test_runtime_checks_require_protected_api_and_new_authorization_urls(self):
        from unittest.mock import MagicMock
        issuer, resource = NEW_ENDPOINT.issuer, NEW_ENDPOINT.resource
        token = issuer + '/protocol/openid-connect/token'
        metadata = [
            dict(issuer=issuer, authorization_endpoint=issuer + '/protocol/openid-connect/auth',
                 token_endpoint=token),
            dict(resource=resource, authorization_servers=[issuer]),
            dict(issuer=issuer, authorization_endpoint=resource + '/authorize',
                 registration_endpoint=resource + '/register', token_endpoint=token,
                 jwks_uri=issuer + '/protocol/openid-connect/certs'),
        ]
        public = Mock()
        context = MagicMock()
        self.enterContext(patch.object(config, 'verify_services'))
        self.enterContext(patch.object(config.setup_tls, 'trusted_context', return_value=context))
        local = self.enterContext(patch.object(config.http.client, 'HTTPConnection')).return_value.getresponse.return_value
        local.status, local.read.return_value = 401, b'{"error":{"code":"proxy_identity_required"}}'
        connect = self.enterContext(patch.object(config.socket, 'create_connection'))
        reply = self.enterContext(patch.object(config.http.client, 'HTTPResponse')).return_value
        reply.status = 200
        reply.read.side_effect = [config.encoded(item) for item in metadata]
        config.check_services(NEW, public)
        self.assertEqual(connect.call_count, 3)
        for call in connect.call_args_list:
            self.assertEqual(call.args[0], ('127.0.0.1', 443))
        metadata[2]['authorization_endpoint'] = OLD_ENDPOINT.resource + '/authorize'
        reply.read.side_effect = [config.encoded(item) for item in metadata]
        with patch.object(config.time, 'monotonic', side_effect=[0, 151]):
            with self.assertRaisesRegex(ValueError, 'server_address_unavailable'):
                config.check_services(NEW, public)

    def test_proxy_keeps_both_names_and_the_current_identity(self):
        from api.mcp_install import enable_proxy
        from keycloak.https import proxy_configuration
        text = proxy_configuration(HOST, 9080, '/etc/test/cert', '/etc/test/key', mcp=True)
        changed = config.proxy_names(text, HOST, NEW, ())
        self.assertEqual(changed.count(f'server_name {NEW} {HOST};'), 2)
        self.assertNotIn('proxy_set_header Host ' + HOST, changed)
        self.assertIn('proxy_set_header X-Forwarded-Host ' + NEW, changed)
        self.assertEqual(enable_proxy(changed, NEW), changed)
        with self.assertRaises(ValueError):
            enable_proxy(changed.replace('return 404', 'return 200'), NEW)

    def test_pending_accounts_reversible_without_role_changes(self):
        from api.user_store import UserStore
        with TemporaryDirectory() as root:
            path = Path(root) / 'users.sqlite'
            store = UserStore(path)
            with store.connection(write=True) as conn:
                conn.execute('INSERT INTO account_cleanup VALUES(?,?,?,?)', ('id', OLD_ENDPOINT.issuer, DEPLOYMENT, 'person'))
                initial = tuple(conn.execute('SELECT * FROM management_state').fetchone())
            for source, target in ((OLD_ENDPOINT, NEW_ENDPOINT), (NEW_ENDPOINT, OLD_ENDPOINT)):
                server_address.move_pending_accounts(path, source.issuer, target.issuer)
                with store.connection() as conn:
                    self.assertEqual(tuple(conn.execute('SELECT * FROM management_state').fetchone()), initial)
                    self.assertEqual(tuple(conn.execute('SELECT * FROM account_cleanup').fetchone()),
                                     ('id', target.issuer, DEPLOYMENT, 'person'))

    def test_service_ownership_checked_before_worker(self):
        from api.certificate_operation_routes import deployment_is_exclusive
        gateway = Principal(OWNER['gateway_fingerprint'], OWNER['device_uid'], DEPLOYMENT, 'gateway_api')
        with patch('api.certificate_operation_routes.authoritative_gateway', return_value=True):
            conn = Mock()
            conn.execute.return_value.fetchall.return_value = [(DEPLOYMENT,), ('abcdef123456',)]
            self.assertFalse(deployment_is_exclusive(conn, gateway, time.time()))
            conn.execute.return_value.fetchall.return_value = [(DEPLOYMENT,)]
            self.assertTrue(deployment_is_exclusive(conn, gateway, time.time()))


class AddressPostgresTests(PostgresFixture):
    def test_effective_endpoint_and_existing_grants(self):
        from types import SimpleNamespace
        with self.root.cursor() as cur:
            self.root.autocommit = False
            cur.execute("SET LOCAL SESSION AUTHORIZATION modulinkr")
            cur.execute("SELECT public.ensure_modulinkr_assignments(%s)", (DEPLOYMENT,))
            cur.execute("SET LOCAL SESSION AUTHORIZATION postgres")
            OLD_ENDPOINT.provision(cur)
            cur.execute("UPDATE modulinkr_mcp.service SET enabled=true,viewer_origin='https://viewer.example.test'")
            cur.execute("""INSERT INTO modulinkr_mcp.clients
                (client_id,deployment,name,oauth_client_id,subject,read_points,write_points,created_at)
                VALUES ('mcp_'||repeat('a',24), %s, 'Planta Norte', 'client', 'person', ARRAY[repeat('b',32)], '{}', 1)""",
                        (DEPLOYMENT,))
            self.root.commit()
            self.root.autocommit = True

            def run(args, *, input, **options):
                self.assertEqual(args[-1], 'modulinkr')
                cur.execute(input.decode())
                return SimpleNamespace(stdout=('\n'.join(item[0] for item in cur.fetchall())).encode())

            with patch.object(config.subprocess, 'run', side_effect=run):
                for source, target in ((OLD_ENDPOINT, NEW_ENDPOINT), (NEW_ENDPOINT, OLD_ENDPOINT)):
                    config.mcp_database(source, target, change=False)
                    config.mcp_database(source, target, change=True)
                    config.mcp_database(source, target, change=True)
                    cur.execute('SELECT issuer,resource,enabled,viewer_origin FROM modulinkr_mcp.service')
                    self.assertEqual(cur.fetchone(), (target.issuer, target.resource, True, 'https://viewer.example.test'))
                    cur.execute('SELECT oauth_client_id,subject,read_points,write_points FROM modulinkr_mcp.clients')
                    self.assertEqual(cur.fetchall(), [('client', 'person', ['b' * 32], [])])


    def test_isolated_restore_updates_only_the_matching_realm_and_service(self):
        import backup_restore
        from types import SimpleNamespace
        with self.root.cursor() as cur, TemporaryDirectory() as work:
            cur.execute("""
                CREATE SCHEMA modulinkr_mcp;
                CREATE TABLE modulinkr_mcp.service (deployment text, issuer text, resource text);
                CREATE TABLE public.realm (id text, name text);
                CREATE TABLE public.client (id text, realm_id text);
                CREATE TABLE public.client_attributes (client_id text, name text, value text);
                CREATE TABLE public.protocol_mapper (id text, name text, client_id text);
                CREATE TABLE public.protocol_mapper_config (protocol_mapper_id text, name text, value text);
                INSERT INTO public.realm VALUES ('1','modulinkr'),('2','other');
                INSERT INTO public.client VALUES ('1','1'),('2','2');
                INSERT INTO public.protocol_mapper VALUES ('1','modulinkr-mcp-audience','1'),('2','modulinkr-mcp-audience','2');
            """)
            cur.execute('INSERT INTO modulinkr_mcp.service VALUES(%s,%s,%s)',
                        (DEPLOYMENT, OLD_ENDPOINT.issuer, OLD_ENDPOINT.resource))
            for key in ('1', '2'):
                cur.execute("""INSERT INTO public.client_attributes VALUES (%s,'modulinkr.mcp.deployment',%s),
                               (%s,'modulinkr.mcp.resource',%s)""", (key, DEPLOYMENT, key, OLD_ENDPOINT.resource))
                cur.execute("INSERT INTO public.protocol_mapper_config VALUES (%s,'included.custom.audience',%s)",
                            (key, OLD_ENDPOINT.resource))

            def execute(name, sql):
                cur.execute(sql)
                return cur.fetchone()[0] if cur.description else ''

            backup_restore._restore_address(Path(work), 'native', [], SimpleNamespace(sql=execute),
                                            ('data', 'identity'), DEPLOYMENT, HOST, NEW)
            cur.execute("SELECT value FROM public.client_attributes WHERE name='modulinkr.mcp.resource' ORDER BY client_id")
            self.assertEqual(cur.fetchall(), [(NEW_ENDPOINT.resource,), (OLD_ENDPOINT.resource,)])
            cur.execute("SELECT value FROM public.protocol_mapper_config ORDER BY protocol_mapper_id")
            self.assertEqual(cur.fetchall(), [(NEW_ENDPOINT.resource,), (OLD_ENDPOINT.resource,)])
            cur.execute("SELECT issuer,resource FROM modulinkr_mcp.service")
            self.assertEqual(cur.fetchone(), (NEW_ENDPOINT.issuer, NEW_ENDPOINT.resource))
