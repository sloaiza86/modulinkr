"""Cambio del origen del visor en la identidad administrada, sin modificar los permisos."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import mcp_connect, mcp_registration, user_routes, viewer_address
from api.errors import ApiError
from api.user_management import UserManagement
from api.user_provider import KeycloakManagement
from api.user_store import UserStore
from keycloak import management, mcp_registration as broker
from keycloak.realm import OWNER_ATTRIBUTE
from test_user_management import Provider


OLD = 'https://previous.example.test'
NEW = 'https://next.example.test'


class StoredOriginTests(unittest.TestCase):
    def test_reload_only_for_the_same_issuer_and_deployment(self):
        issuer = 'https://accounts.example.test/realms/modulinkr'
        with tempfile.TemporaryDirectory() as folder, patch.object(viewer_address, 'DIRECTORY', Path(folder)):
            with patch.object(os, 'fchown') as change_owner:
                viewer_address.save(issuer, 'gateway', '010203040506', NEW, 120)
                self.assertEqual(change_owner.call_args.args[1:], (0, 120))
            trusted = os.fstat

            def root_file(fd):
                return SimpleNamespace(st_uid=0, st_mode=trusted(fd).st_mode)

            clients = {'gateway': dict(origin=OLD, deployment_id='010203040506')}
            with patch.object(os, 'fstat', root_file):
                viewer_address.restore('https://other.example.test/realms/modulinkr', clients)
                self.assertEqual(clients['gateway']['origin'], OLD)
                clients['gateway']['deployment_id'] = '010203040507'
                viewer_address.restore(issuer, clients)
                self.assertEqual(clients['gateway']['origin'], OLD)
                clients['gateway']['deployment_id'] = '010203040506'
                viewer_address.restore(issuer, clients)
                self.assertEqual(clients['gateway']['origin'], NEW)
                viewer_address.filename('gateway').chmod(0o644)
                with self.assertRaisesRegex(ValueError, 'untrusted'):
                    viewer_address.restore(issuer, clients)


class ViewerBindingTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.provider = Provider()
        self.settings = self.provider.settings
        self.binding = self.settings.gateway_clients['gateway']
        self.binding['origin'] = OLD
        endpoint = SimpleNamespace(issuer=self.settings.issuer, deployment=self.binding['deployment_id'])
        self.identity = Mock()
        self.identity.client.return_value = dict(id='gateway-client')
        self.record = dict(clientId='gateway', publicClient=False, serviceAccountsEnabled=False,
                           redirectUris=[OLD + '/auth/callback', OLD + '/auth/recovery/complete'],
                           attributes={OWNER_ATTRIBUTE: 'verified', 'modulinkr.embedded_login': 'true',
                                       'post.logout.redirect.uris': OLD + '/auth/logout/callback',
                                       'pkce.code.challenge.method': 'S256'})

        def call(path, method='GET', value=None, expected=(200,)):
            self.assertEqual(path, '/clients/gateway-client')
            if method == 'GET':
                return self.record
            self.assertEqual(method, 'PUT')
            self.assertEqual(set(value), {'attributes', 'redirectUris'})
            self.record.update(value)

        self.identity.call.side_effect = call
        self.enterContext(patch.object(broker, 'managed_endpoint', return_value=('verified', endpoint)))
        self.enterContext(patch.object(management, 'read_configuration', return_value=vars(self.settings)))
        self.save = self.enterContext(patch.object(viewer_address, 'save'))
        self.exchange = self.enterContext(patch.object(mcp_registration, 'exchange',
            side_effect=lambda message: broker.change_origin(self.identity, message, 120)))
        self.refresh = self.enterContext(patch.object(mcp_connect, 'update_viewer'))
        self.enterContext(patch.object(user_routes, 'current_gateway',
            return_value=SimpleNamespace(deployment_id=endpoint.deployment)))
        app = FastAPI()
        app.state.user_management = UserManagement(self.provider, UserStore(directory / 'users.sqlite'))
        app.state.database = Mock()
        app.include_router(user_routes.router, prefix='/api/v1')
        self.client = self.enterContext(TestClient(app))

    def submit(self, action, actor='admin_a', **changes):
        request = dict(action=action, previous=OLD, candidate=NEW)
        request.update(changes)
        return self.client.post('/api/v1/identity/viewer-address', json=request,
                                headers={'Authorization': 'Bearer ' + actor})

    def test_only_confirm_switches_recovery_and_mcp_and_can_be_retried(self):
        self.assertEqual(self.submit('confirm').status_code, 503)
        self.assertEqual(self.submit('verify').json(), dict(origin=OLD))
        self.assertEqual(self.binding['origin'], OLD)
        self.assertEqual(set(self.record['redirectUris']), {o + p for o in (OLD, NEW)
                         for p in ('/auth/callback', '/auth/recovery/complete')})
        self.assertEqual(self.submit('cancel').json(), dict(origin=OLD))
        self.assertEqual(self.record['attributes']['post.logout.redirect.uris'], OLD + '/auth/logout/callback')
        self.save.assert_not_called()
        self.refresh.assert_not_called()
        self.assertEqual(self.submit('verify').status_code, 200)
        for _ in range(2):
            self.assertEqual(self.submit('confirm').json(), dict(origin=NEW))
        self.assertEqual(self.record['redirectUris'], [NEW + '/auth/callback', NEW + '/auth/recovery/complete'])
        self.assertEqual(self.record['attributes']['post.logout.redirect.uris'], NEW + '/auth/logout/callback')
        self.assertEqual(self.record['attributes']['pkce.code.challenge.method'], 'S256')
        self.save.assert_called_with(self.settings.issuer, 'gateway', self.binding['deployment_id'], NEW, 120)
        self.assertEqual(self.refresh.call_args.kwargs['confirm'], self.binding['deployment_id'])
        sender = Mock(settings=self.settings, identity_mail=None)
        sender.user_path.return_value = '/users/viewer'
        KeycloakManagement.email(sender, 'viewer', 'gateway', ['UPDATE_PASSWORD'], 'viewer@example.test')
        self.assertEqual(sender.call.call_args.kwargs['params']['redirect_uri'], NEW + '/auth/recovery/complete')
        self.assertEqual(self.submit('cancel').status_code, 409)

    def test_retry_confirmation_after_mcp_binding_outage(self):
        self.assertEqual(self.submit('verify').status_code, 200)
        self.refresh.side_effect = [ApiError(503, 'viewer_address_unavailable'), None]
        self.assertEqual(self.submit('confirm').status_code, 503)
        self.assertEqual(self.submit('confirm').json(), dict(origin=NEW))
        self.assertEqual(self.refresh.call_count, 2)
        self.assertEqual(self.refresh.call_args.kwargs['confirm'], self.binding['deployment_id'])

    def test_validate_authority_origin_and_client_before_changing_returns(self):
        self.assertEqual(self.submit('verify', actor='viewer').status_code, 403)
        self.assertEqual(self.submit('verify', previous=NEW, candidate=OLD).status_code, 409)
        for invalid in ('http://example.test', 'https://admin@example.test', NEW + '/login', NEW + '?a=1', None):
            self.assertEqual(self.submit('verify', candidate=invalid).status_code, 400)
        self.exchange.assert_not_called()
        self.record['attributes'][OWNER_ATTRIBUTE] = 'different'
        self.assertEqual(self.submit('verify').status_code, 503)
        self.record['attributes'][OWNER_ATTRIBUTE] = 'verified'
        self.record['redirectUris'].append('https://unrelated.example.test')
        self.assertEqual(self.submit('verify').status_code, 503)
        self.save.assert_not_called()
        self.assertEqual(self.binding['origin'], OLD)
