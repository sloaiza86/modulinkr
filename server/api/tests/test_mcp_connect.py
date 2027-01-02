"""Consentimiento desde el visor y compatibilidad con los clientes MCP registrados."""
from types import SimpleNamespace
import secrets
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from api import mcp_connect
from api.errors import ApiError
from api.mcp_identity import Endpoint, SCOPE, WRITE_SCOPE
from api.mcp_install import identity_site, enable_proxy
import test_external_mcp as fixture


class DiscoveryTests(unittest.TestCase):
    def test_only_public_routes_are_added_to_managed_proxy(self):
        args = ('id.example.test', 9080, '/etc/test.crt', '/etc/test.key', 'modulinkr')
        marker = '# modulinkr-keycloak-https\n'
        for previous in [identity_site(*args, mcp=False), identity_site(*args, mcp=True, discovery=False)]:
            revised = enable_proxy(marker + previous, args[0])
            self.assertEqual(enable_proxy(revised, args[0]), revised)
            self.assertIn('location = /mcp/register {', revised)
            self.assertIn('location = /mcp/authorize {', revised)
            self.assertNotIn('/internal/', revised)
            with self.assertRaises(ValueError):
                enable_proxy(marker + previous + 'extra', args[0])

    def test_viewer_comes_from_one_deployment_and_has_no_query_or_path(self):
        active = dict(deployment_id=fixture.DEPLOYMENT, origin='https://gateway.example.test:8443')
        config = SimpleNamespace(gateway_clients={'gateway': active})
        self.assertEqual(mcp_connect.viewer_origin(config, fixture.DEPLOYMENT), active['origin'])
        self.assertIsNone(mcp_connect.viewer_origin(config, '111213141516'))
        config.gateway_clients['another'] = dict(active, origin='https://another.example.test')
        self.assertIsNone(mcp_connect.viewer_origin(config, fixture.DEPLOYMENT))
        del config.gateway_clients['another']
        active['origin'] = 'https://gateway.example.test/?url=other'
        self.assertIsNone(mcp_connect.viewer_origin(config, fixture.DEPLOYMENT))


@unittest.skipUnless(fixture.HAS_SDK, 'MCP SDK required')
class ConnectionTests(fixture.PostgresFixture):
    def test_authorize_only_after_review_and_keep_pkce_and_state(self):
        from api.mcp_service import create_app
        endpoint = Endpoint(fixture.DEPLOYMENT, fixture.ISSUER, fixture.RESOURCE)
        with self.ingest, self.ingest.cursor() as cursor:
            cursor.execute('SELECT public.ensure_modulinkr_assignments(%s)', (endpoint.deployment,))
        self.root.autocommit = False
        with self.root, self.root.cursor() as cursor:
            endpoint.provision(cursor)
            cursor.execute('UPDATE modulinkr_mcp.service SET enabled=true')
        viewer = 'https://gateway.example.test:8443'
        resource = endpoint.resource
        settings = SimpleNamespace(issuer=endpoint.issuer, gateway_clients={
            'gateway': dict(deployment_id=endpoint.deployment, origin=viewer)})
        mcp_connect.update_viewer(self.reader, settings, confirm=endpoint.deployment)
        app = create_app(self.reader, endpoint)
        browser = self.enterContext(TestClient(app, base_url=resource.removesuffix('/mcp'),
                                               follow_redirects=False, client=('127.0.0.1', 9431)))
        metadata = browser.get('/.well-known/oauth-authorization-server/realms/modulinkr').json()
        self.assertEqual(metadata['issuer'], endpoint.issuer)
        self.assertEqual(metadata['token_endpoint'], endpoint.issuer + '/protocol/openid-connect/token')
        self.assertEqual(metadata['code_challenge_methods_supported'], ['S256'])
        register, authorize = metadata['registration_endpoint'], metadata['authorization_endpoint']
        callback = 'https://assistant.example.test/callback'
        data = dict(redirect_uris=[callback], token_endpoint_auth_method='none', client_name='Assistant')
        for change in (dict(redirect_uris=['http://invalid.test/callback']), dict(redirect_uris=[callback + '#other']),
                       dict(grant_types=['client_credentials']), dict(grant_types=['authorization_code', 'password']),
                       dict(redirect_uris=['https://app.test/*']), dict(token_endpoint_auth_method='client_secret_post')):
            self.assertEqual(browser.post(register, json=data | change).status_code, 400)
        registration = browser.post(register, json=data)
        self.assertEqual(registration.status_code, 201)
        self.assertNotIn('client_secret', registration.json())
        client = registration.json()['client_id']
        params = dict(client_id=client, response_type='code', redirect_uri=callback,
                      code_challenge_method='S256', code_challenge=secrets.token_urlsafe(32),
                      resource=resource, state=secrets.token_urlsafe(), scope=SCOPE + ' ' + WRITE_SCOPE)
        for change in (dict(resource='https://other.example.test/mcp'), dict(redirect_uri=callback + '-other'),
                       dict(code_challenge_method='plain'), dict(code_challenge=''), dict(scope='other')):
            self.assertEqual(browser.get(authorize, params=params | change).status_code, 400)
        first = browser.get(authorize, params=params)
        self.assertEqual(first.status_code, 303)
        self.assertEqual(first.headers['cache-control'], 'no-store')
        address = first.headers['location']
        self.assertTrue(address.startswith(viewer + '/#mcp-request='))
        ticket = address.split('=')[-1]
        self.assertRegex(ticket, r'^[0-9a-f]{64}$')
        self.assertNotIn(params['state'], address)
        # La petición se puede volver a iniciar si se cierra la ventana antes de conceder acceso.
        # Algunos clientes incluyen el mismo recurso al descubrirlo y al iniciar OAuth.
        for field, value in (('state', params['state']), ('client_id', client), ('redirect_uri', callback),
                             ('resource', 'https://other.example.test/mcp'), ('resource', '')):
            for duplicated in ([value, params[field]], [params[field], value]):
                with self.subTest(field=field, values=duplicated):
                    bad = browser.get(authorize, params=params | {field: duplicated})
                    self.assertEqual(bad.status_code, 400)
        second = browser.get(authorize, params=params | {'resource': [resource, resource]})
        self.assertEqual(second.status_code, 303)
        self.assertNotEqual(second.headers['location'], address)
        with self.root, self.root.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM modulinkr_mcp.clients')
            self.assertEqual(cursor.fetchone(), (0,))
            with patch.object(mcp_connect, 'HTTPConnection') as connection:
                def post(method, path, body, headers):
                    reply = browser.request(method, path, content=body, headers=headers)
                    connection.return_value.getresponse.return_value = SimpleNamespace(
                        status=reply.status_code, read=lambda n: reply.content[:n])
                connection.return_value.request.side_effect = post
                with self.assertRaises(ApiError):
                    mcp_connect.pending(cursor, endpoint, ticket)
                ticket = second.headers['location'].split('=')[-1]
                before = mcp_connect.pending(cursor, endpoint, ticket)
                self.assertEqual(before['name'], data['client_name'])
                self.assertTrue(before['allow_writes'])
                grant = mcp_connect.pending(cursor, endpoint, ticket, consume=True, writes=False)
                url = grant['authorization_url']
                self.assertEqual(url.split('?')[0], endpoint.issuer + '/protocol/openid-connect/auth')
                self.assertEqual(parse_qs(urlsplit(url).query), {k: [v] for k, v in (params | dict(scope=SCOPE)).items()})
                with self.assertRaises(ApiError) as repeated:
                    mcp_connect.pending(cursor, endpoint, ticket)
                self.assertEqual(repeated.exception.status_code, 410)
            cursor.execute('UPDATE modulinkr_mcp.service SET viewer_origin=NULL')
        self.assertEqual(browser.get(authorize, params=params).status_code, 503)
        settings.gateway_clients['gateway']['origin'] = 'https://planta.example.test'
        other = SimpleNamespace(issuer='https://other.example.test/realms/modulinkr',
                                gateway_clients=settings.gateway_clients)
        with self.assertRaises(ApiError) as mismatch:
            mcp_connect.update_viewer(self.reader, other, confirm=endpoint.deployment)
        self.assertEqual(mismatch.exception.status_code, 409)
        mcp_connect.update_viewer(self.reader, settings, confirm=endpoint.deployment)
        next_client = browser.post(register, json=data).json()['client_id']
        changed = browser.get(authorize, params=params | {'client_id': next_client})
        self.assertTrue(changed.headers['location'].startswith('https://planta.example.test/#mcp-request='))
        old_ticket = changed.headers['location'].split('=')[-1]
        settings.gateway_clients['gateway']['origin'] = viewer
        mcp_connect.update_viewer(self.reader, settings, confirm=endpoint.deployment)
        for consume in (False, True):
            old = browser.post('/internal/mcp-request', json=dict(request_id=old_ticket, consume=consume))
            self.assertEqual(old.status_code, 404)
        resumed = browser.get(authorize, params=params | {'client_id': next_client})
        self.assertTrue(resumed.headers['location'].startswith(viewer + '/#mcp-request='))
        with self.root, self.root.cursor() as cursor:
            cursor.execute('UPDATE modulinkr_mcp.service SET enabled=false')
        self.assertEqual(browser.get(authorize, params=params).status_code, 503)
        self.assertEqual(browser.post(register, json=data).status_code, 503)
