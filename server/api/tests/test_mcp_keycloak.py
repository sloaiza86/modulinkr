"""Prueba OAuth con el Keycloak nativo, certificados temporales y PostgreSQL local."""
import base64
from collections import Counter
import hashlib
from html.parser import HTMLParser
import os
from pathlib import Path
import secrets
import ssl
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlsplit

from fastapi.testclient import TestClient
import httpx

from api import mcp_directory
from api.mcp_identity import APPLICATIONS, Endpoint, SCOPE, WRITE_SCOPE
from keycloak.installation import Installer, System
from keycloak.mcp_client import client_definition, register
import test_external_mcp as fixture


class RegistrationTests(unittest.TestCase):
    def test_only_exact_callbacks_and_separate_flows(self):
        endpoint = Endpoint(fixture.DEPLOYMENT, fixture.ISSUER, fixture.RESOURCE)
        for uri in ('http://public.test/callback', 'https://app.test/*', 'https://a@b.test/callback',
                    'https://app.test/a/../redirect', 'https://app.test/callback?next=/',
                    'https://app.test/callback#fragment', 'https://app.test/%2A', 'http://127.0.0.1/callback'):
            with self.assertRaises(ValueError):
                client_definition('mcp-test', endpoint, 'owner', uri, False)
        interactive = client_definition('mcp-test', endpoint, 'owner', 'http://127.0.0.1:9413/return', False)
        self.assertTrue(interactive['publicClient'] and interactive['consentRequired'])
        self.assertEqual(interactive['attributes']['pkce.code.challenge.method'], 'S256')
        self.assertFalse(interactive['optionalClientScopes'] or interactive['serviceAccountsEnabled'])
        agent = client_definition('mcp-test', endpoint, 'owner', None, True)
        self.assertFalse(agent['standardFlowEnabled'] or agent['redirectUris'] or agent['fullScopeAllowed'])
        self.assertEqual(agent['optionalClientScopes'], [WRITE_SCOPE])
        self.assertTrue(agent['serviceAccountsEnabled'])


class Form(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.fields = {}
        self.action = None
        self.feed(response.text)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'form' and values.get('method', '').lower() == 'post':
            self.action = values['action']
        if tag == 'input' and values.get('type') == 'hidden' and 'name' in values:
            self.fields[values['name']] = values.get('value', '')


@unittest.skipUnless(fixture.HAS_SDK and all(os.environ.get(key) for key in
                     ('MODULINKR_TEST_JAVA_HOME', 'MODULINKR_TEST_KEYCLOAK_HOME', 'MODULINKR_TEST_POSTGRES_BIN')),
                     'Local Keycloak, Java, PostgreSQL and MCP SDK required')
class NativeOAuthTests(unittest.TestCase):
    def test_interactive_and_service_tokens_on_the_same_deployment(self):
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
                self.clients(identity, base + '/realms/' + realm, ssl.create_default_context(cafile=str(certificate)))
        finally:
            api.call('/admin/realms/' + realm, 'DELETE', expected=(204,))

    def clients(self, identity, issuer, context):
        from api.mcp_service import create_app
        owner = secrets.token_hex(16)
        endpoint = Endpoint(fixture.DEPLOYMENT, issuer, fixture.RESOURCE)
        callback = 'https://assistant.example.test/callback'
        user = 'mcp-operator'
        password = secrets.token_urlsafe(32)
        identity.call('/users', 'POST', dict(username=user, enabled=True,
                      credentials=[dict(type='password', value=password, temporary=False)]), (201,))
        subject = identity.find_user(user)['id']
        for _ in range(2):
            public = register(identity, owner, endpoint, 'mcp-assistant', callback, False)
            service = register(identity, owner, endpoint, 'mcp-agent', None, True)
        self.assertNotIn('client_secret', service)
        self.assertNotIn('handover_file', public)
        self.assertEqual(identity.system.path(service['handover_file']).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            register(identity, owner, endpoint, 'mcp-assistant', 'https://other.example.test/callback', False)
        with self.assertRaises(ValueError):
            register(identity, secrets.token_hex(16), endpoint, 'mcp-agent', None, True)
        secret = identity.read(service['handover_file'])['client_secret']
        with httpx.Client(verify=context, trust_env=False, timeout=10) as http:
            metadata = http.get(issuer + '/.well-known/openid-configuration').json()
            self.assertIn('S256', metadata['code_challenge_methods_supported'])
            self.assertEqual(metadata['issuer'], issuer)
            access = self.login(http, metadata, callback, user, password, public['oauth_client_id'])
            def machine(scope):
                reply = http.post(metadata['token_endpoint'],
                                  data=dict(grant_type='client_credentials', client_id=service['oauth_client_id'],
                                            client_secret=secret, resource=endpoint.resource, scope=scope))
                self.assertEqual(reply.status_code, 200)
                return reply.json()['access_token']
            basic = machine(SCOPE)
            writer = machine(SCOPE + ' ' + WRITE_SCOPE)
        case = fixture.McpPostgresTests()
        self.addCleanup(case.doCleanups)
        with patch.object(fixture, 'ISSUER', issuer):
            case.setUp()
        # El directorio lee el índice real del alta y comprueba la cuenta en el ámbito temporal.
        root = identity.system.path(APPLICATIONS)
        self.assertEqual(root.stat().st_mode & 0o777, 0o750)
        self.assertEqual(len(list(root.iterdir())), 2)
        for file in root.iterdir():
            self.assertEqual(file.stat().st_mode & 0o777, 0o640)
            self.assertNotIn(secret, file.read_text())
        self.enterContext(patch.object(mcp_directory, 'APPLICATIONS', root))
        case.provider.call.side_effect = identity.call
        case.provider.users.side_effect = lambda: identity.call('/users')
        directory = case.admin.get(fixture.BASE + '/directory').json()
        apps = {app['oauth_client_id']: app for app in directory['applications']}
        self.assertIsNone(apps['mcp-assistant']['subject'])
        self.assertFalse(apps['mcp-assistant']['allow_writes'])
        self.assertEqual(apps['mcp-agent']['subject'], service['subject'])
        self.assertTrue(apps['mcp-agent']['allow_writes'])
        self.assertIn(subject, [account['subject'] for account in directory['accounts']])
        self.assertNotIn(service['subject'], [account['subject'] for account in directory['accounts']])
        case.grant.update(subject=subject, oauth_client_id=public['oauth_client_id'])
        case.enable()
        grant = dict(case.grant, subject=service['subject'], oauth_client_id=service['oauth_client_id'],
                     read_points=[], write_points=[case.write], allow_history=False)
        wrong_account = dict(case.grant, subject=service['subject'])
        self.assertEqual(case.admin.post(fixture.BASE + '/clients', json=wrong_account).status_code, 409)
        self.assertEqual(case.admin.post(fixture.BASE + '/clients', json=dict(grant, subject=subject)).status_code, 409)
        auth = case.admin.post(fixture.BASE + '/clients', json=grant)
        self.assertEqual(auth.status_code, 200, auth.text)
        app = create_app(case.mcp_db, endpoint, transport=httpx.AsyncHTTPTransport(verify=context))
        with TestClient(app, base_url=endpoint.resource.removesuffix('/mcp'), client=('127.0.0.1', 9431),
                        follow_redirects=False) as client:
            def invoke(token, name=None, **args):
                headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json, text/event-stream'}
                payload = dict(jsonrpc='2.0', id=3, method='tools/call' if name else 'tools/list',
                               params=dict(name=name, arguments=args) if name else {})
                return client.post('/mcp', headers=headers, json=payload)
            reply = invoke(access, 'list_points')
            self.assertEqual(reply.status_code, 200)
            result = reply.json()['result']['structuredContent']
            self.assertEqual([p['point_key'] for p in result['points']], [case.temp])
            order = dict(point_key=case.write, value=2, expires_at=int(time.time())+60, request_id='request')
            for token in (access, basic):
                self.assertTrue(invoke(token, 'write_point', **order).json()['result']['isError'])
            answer = invoke(writer, 'write_point', **order)
            self.assertEqual(answer.status_code, 200)
            self.assertEqual(answer.json()['result']['structuredContent']['state'], 'pending')
            self.assertEqual(case.claim()['value'], 2)
            case.admin.delete(fixture.BASE + '/clients/' + auth.json()['client_id'])
            self.assertEqual(invoke(writer).status_code, 401)
            self.assertEqual(invoke(access).status_code, 200)
            self.direct(case, client, endpoint, identity, owner, callback, user, password, subject, metadata, context, invoke)
            self.assertEqual(invoke(access).status_code, 200)

    def direct(self, case, client, endpoint, identity, owner, callback, user, password, subject, metadata, context, invoke):
        from api import mcp_connect, mcp_registration
        from keycloak import mcp_registration as broker
        from keycloak.installation import STATE_DIR
        origin = 'https://gateway.example.test'
        case.management.actor.return_value['user']['id'] = subject
        case.provider.settings.gateway_clients = {'gateway': dict(origin=origin, deployment_id=endpoint.deployment)}
        mcp_connect.update_viewer(case.reader, case.provider.settings)
        sample = dict(origin=7, device_uid=fixture.UID, catalog_tag=fixture.TAG, boot_id=1, seq=1,
                      ts=case.now - 1, v=[21.5, 60.0], st=[0, 0])
        fixture.identity_ingest.telemetry(case.writer, 255, dict(deployment_id=endpoint.deployment, samples=[sample]), Counter())
        identity.installer.directory(STATE_DIR, 0o750)
        self.enterContext(patch.object(mcp_directory, 'REGISTRATIONS', identity.system.path(mcp_registration.REGISTRATIONS)))
        self.enterContext(patch.object(broker, 'managed_endpoint', return_value=(owner, endpoint)))

        # Se sustituyen los dos transportes locales. El registro, el código, el token y la consulta son reales.
        def provision(binding, **options):
            return broker.provision(dict(options, **vars(binding)), lambda: identity, os.getegid())

        connection = self.enterContext(patch.object(mcp_connect, 'HTTPConnection'))
        def post(method, path, body, headers):
            reply = client.request(method, path, content=body, headers=headers)
            connection.return_value.getresponse.return_value = SimpleNamespace(
                status=reply.status_code, read=lambda n: reply.content[:n])

        connection.return_value.request.side_effect = post
        self.enterContext(patch.object(mcp_registration, 'register', side_effect=provision))
        registered = client.post('/mcp/register', json=dict(client_name='Planta Norte', redirect_uris=[callback]))
        self.assertEqual(registered.status_code, 201)
        grant = {}

        def connect(params):
            repeated = params | dict(resource=[endpoint.resource, endpoint.resource])
            redirect = client.get('/mcp/authorize', params=repeated).headers['location']
            self.assertTrue(redirect.startswith(origin + '/#mcp-request='))
            ticket = redirect.split('=')[-1]
            preview = case.admin.post(fixture.BASE + '/preview', json=dict(request_id=ticket))
            self.assertEqual(preview.json()['name'], 'Planta Norte')
            reply = case.admin.post(fixture.BASE + '/connect', json=dict(mode='direct', request_id=ticket,
                                    read_points=[case.temp], write_points=[], allow_history=False))
            self.assertEqual(reply.status_code, 200)
            grant.update(reply.json())
            query = parse_qs(urlsplit(grant['authorization_url']).query)
            self.assertEqual(query['resource'], [endpoint.resource])
            return grant['authorization_url']

        with httpx.Client(verify=context, trust_env=False, timeout=10) as http:
            token = self.login(http, metadata, callback, user, password, registered.json()['client_id'], connect)
        def last_use():
            return next(row['last_used_at'] for row in case.admin.get(fixture.BASE + '/status').json()['clients']
                        if row['client_id'] == grant['client_id'])
        self.assertIsNone(last_use())
        reading = invoke(token, 'get_latest_reading', point_key=case.temp).json()['result']['structuredContent']
        self.assertEqual((reading['unit'], reading['reading']['value']), ('°C', 21.5))
        self.assertIsNotNone(last_use())
        self.assertTrue(invoke(token, 'get_latest_reading', point_key=case.humidity).json()['result']['isError'])
        self.assertEqual(case.admin.delete(fixture.BASE + '/clients/' + grant['client_id']).status_code, 200)
        self.assertEqual(invoke(token).status_code, 401)

    def login(self, http, metadata, callback, username, password, client, connect=None):
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        params = dict(client_id=client, response_type='code', redirect_uri=callback, state=state,
                      scope=SCOPE, resource=fixture.RESOURCE)
        url = metadata['authorization_endpoint']
        if not connect:
            blocked = http.get(url, params=params)
            self.assertEqual(parse_qs(urlsplit(blocked.headers['location']).query)['error'], ['invalid_request'])
        params.update(code_challenge=challenge, code_challenge_method='S256')
        form = http.get(connect(params)) if connect else http.get(url, params=params)
        for data in (dict(username=username, password=password), dict(accept='yes')):
            if form.status_code in (302, 303):
                # El consentimiento es una acción del mismo ámbito de Keycloak.
                consent = urljoin(url, form.headers['location'])
                self.assertEqual(consent.split('?')[0], metadata['issuer'] + '/login-actions/required-action')
                form = http.get(consent)
            self.assertEqual(form.status_code, 200)
            page = Form(form)
            self.assertTrue(page.action)
            target = urljoin(url, page.action)
            self.assertEqual(urlsplit(target).netloc, urlsplit(url).netloc)
            self.assertEqual(urlsplit(target).scheme, 'https')
            form = http.post(target, data=page.fields | data)
        self.assertIn(form.status_code, (302, 303))
        redirect = form.headers['location']
        self.assertEqual(redirect.split('?')[0], callback)
        args = parse_qs(urlsplit(redirect).query)
        self.assertEqual(args['state'], [state])
        self.assertEqual(args['iss'], [metadata['issuer']])
        reply = http.post(metadata['token_endpoint'], data=dict(client_id=client, grant_type='authorization_code',
                          code=args['code'][0], redirect_uri=callback, code_verifier=verifier, resource=fixture.RESOURCE))
        self.assertEqual(reply.status_code, 200)
        return reply.json()['access_token']
