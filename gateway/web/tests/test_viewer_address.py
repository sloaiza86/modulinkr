"""Cambio de dirección con la sesión real del visor y un proveedor local de prueba."""
from dataclasses import replace
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'service')]
import identity_api
import viewer_address
import web_service
from identity_session import IdentitySettings, SessionManager

OLD = 'https://previous.example.test'
NEW = 'https://next.example.test'
API = '/api/viewer-address'


class Account:
    def __init__(self, _issuer, _client, _key, callback, **_options):
        self.callback = callback
        self.tokens = None

    def start(self):
        pass

    def submit(self, fields):
        self.claims = dict(sub=fields['user'], exp=time.time() + 300, realm_access={'roles': ['modulinkr-admin']})
        self.tokens = dict(access_token=secrets.token_urlsafe(18))

    def close(self):
        pass

    def logout(self):
        return True

    def public_state(self):
        return dict(step='authenticated')


class ViewerAddressTests(unittest.TestCase):
    def setUp(self):
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'identity.json'
        settings = IdentitySettings('https://auth.example.test/realms/modulinkr', 'gateway', secrets.token_urlsafe(), OLD)
        self.file.write_text(json.dumps(vars(settings)))
        self.file.chmod(0o600)
        self.admin = True
        self.manager = SessionManager(settings, Account, authorization_loader=lambda item:
            dict(canManage=self.admin, permissions=['readings.view'], policy=dict(idleMinutes=10, maximumHours=2)))
        self.addCleanup(self.manager.close)
        self.enterContext(patch.object(web_service, 'IDENTITY', self.manager))
        self.change = viewer_address.AddressChange(self.file)
        self.app = FastAPI()
        self.app.state.viewer_address = self.change
        self.app.include_router(identity_api.router_for(lambda: self.manager))
        self.app.include_router(viewer_address.router_for(lambda: self.manager, web_service.require_auth, self.change))
        self.remote = self.enterContext(patch('viewer_address.cloud_runtime.request', return_value={'origin': OLD}))
        self.old = self.login(OLD)

    def login(self, origin, user='operator'):
        browser = self.enterContext(TestClient(self.app, base_url=origin))
        csrf = browser.get('/auth/session').json()['csrf_token']
        browser.headers.update({'Origin': origin, 'X-Modulinkr-Csrf': csrf})
        reply = browser.post('/auth/start', json={'fields': {'user': user}})
        self.assertEqual(reply.status_code, 200, reply.text)
        browser.headers['X-Modulinkr-Csrf'] = reply.json()['csrf_token']
        return browser

    def prepare(self):
        response = self.old.post(API + '/prepare', json={'origin': NEW + ':443/'})
        self.assertEqual(response.json(), {'origin': NEW})
        reply = self.old.get(NEW + API + '/check')
        self.assertEqual(reply.headers['access-control-allow-origin'], OLD)
        self.assertNotIn('access-control-allow-credentials', reply.headers)
        return reply.json()

    def test_only_a_login_by_the_same_administrator_on_the_new_host_can_confirm(self):
        proof = self.prepare()
        self.assertEqual(self.old.post(API + '/verify', json=proof).json()['pending_origin'], NEW)
        self.assertEqual(IdentitySettings.load(self.file).public_origin, OLD)
        self.assertEqual(self.old.post(API + '/confirm', json={}).status_code, 403)
        self.change.load(self.manager.settings)
        self.assertEqual(self.login(NEW, 'other').post(API + '/confirm', json={}).status_code, 403)
        other = self.login(NEW)
        self.assertTrue(other.get(API).json()['can_confirm'])
        self.remote.side_effect = TimeoutError()
        self.assertEqual(other.post(API + '/confirm', json={}).status_code, 503)
        self.assertEqual(self.old.get(API).json()['configured_origin'], OLD)
        self.remote.side_effect = None
        self.remote.return_value = {'origin': NEW}
        self.assertEqual(other.post(API + '/confirm', json={}).json()['configured_origin'], NEW)
        self.assertEqual(self.old.get('/auth/session').status_code, 403)
        self.assertEqual(IdentitySettings.load(self.file), self.manager.settings)
        self.assertEqual(other.post('/auth/logout', json={}).status_code, 200)

    def test_cancel_keeps_the_old_configuration(self):
        before = self.file.read_bytes()
        self.old.post(API + '/verify', json=self.prepare()).raise_for_status()
        self.assertIsNone(self.old.post(API + '/cancel', json={}).json()['pending_origin'])
        self.assertEqual(self.old.get(NEW + '/auth/session').status_code, 403)
        self.assertEqual(self.file.read_bytes(), before)

    def test_open_management_address_requires_new_login_and_keeps_lan_and_vpn(self):
        primary = 'https://192.168.1.15'
        vpn = 'https://10.8.0.4'
        self.enterContext(patch.dict(os.environ, {'MODULINKR_SETUP_ORIGIN': primary,
                                                 'MODULINKR_MANAGEMENT_IPV4': '10.8.0.4'}))
        self.manager.settings = replace(self.manager.settings, public_origin=primary)
        self.file.write_text(json.dumps(vars(self.manager.settings)))
        self.remote.return_value = {'origin': primary}
        # El nombre ya se ha autorizado para esta instalación. No se toma de Host.
        allowed = viewer_address.setup_state.management_origins
        self.enterContext(patch.object(viewer_address.setup_state, 'management_origins',
                                       lambda origin: (*allowed(origin), NEW)))
        browser = self.login(NEW)
        self.assertEqual(browser.get(API).json()['configured_origin'], primary)
        self.assertEqual(browser.post(API + '/prepare', json={'origin': NEW}).json(), {'origin': NEW})
        check = self.enterContext(TestClient(self.app, base_url=NEW))
        marker = {'X-Modulinkr-Viewer-Check': '1'}
        for invalid in ({}, marker | {'origin': primary}, marker | {'sec-fetch-site': 'cross-site'},
                        marker | {'host': 'unrelated.example.test'}, marker | {'authorization': 'invalid'}):
            self.assertEqual(check.get(API + '/check', headers=invalid).status_code, 404)
        self.assertEqual(browser.get(API + '/check', headers=marker).status_code, 404)
        proof = check.get(API + '/check', headers=marker).json()
        self.assertEqual(self.login(NEW, 'other').post(API + '/verify', json=proof).status_code, 403)
        pending = browser.post(API + '/verify', json=proof).json()
        self.assertEqual(pending['pending_origin'], NEW)
        self.assertFalse(pending['can_confirm'])
        self.assertEqual(browser.post(API + '/confirm', json={}).status_code, 403)
        self.assertEqual(self.login(NEW, 'other').post(API + '/confirm', json={}).status_code, 403)
        self.assertEqual(browser.post(API + '/verify', json=proof).status_code, 409)
        self.remote.return_value = {'origin': NEW}
        self.assertEqual(self.login(NEW).post(API + '/confirm', json={}).json()['configured_origin'], NEW)
        self.change.load(self.manager.settings)
        for origin in (primary, vpn, NEW):
            self.assertEqual(self.login(origin).get(API).json()['current_origin'], origin)
        self.assertEqual(check.get('https://another.example.test/auth/session').status_code, 403)

    def test_cancel_from_candidate_and_reopen_does_not_reuse_login(self):
        self.old.post(API + '/verify', json=self.prepare()).raise_for_status()
        browser = self.login(NEW)
        self.assertTrue(browser.get(API).json()['can_confirm'])
        cancelled = browser.post(API + '/cancel', json={}).json()
        self.assertEqual(cancelled['configured_origin'], OLD)
        self.assertIsNone(cancelled['pending_origin'])
        self.assertEqual(browser.get(API).status_code, 403)
        self.old.post(API + '/verify', json=self.prepare()).raise_for_status()
        self.assertFalse(browser.get(API).json()['can_confirm'])
        self.assertEqual(browser.post(API + '/confirm', json={}).status_code, 403)
        self.assertTrue(self.login(NEW).get(API).json()['can_confirm'])

    def test_same_ip_proof_requires_an_authorized_source_and_target(self):
        self.enterContext(patch.dict(os.environ, {'MODULINKR_MANAGEMENT_IPV4': '10.8.0.4'}))
        target = 'https://10.8.0.4'
        browser = self.login(target)
        browser.post(API + '/prepare', json={'origin': target}).raise_for_status()
        anonymous = self.enterContext(TestClient(self.app, base_url=target))
        headers = {'X-Modulinkr-Viewer-Check': '1', 'Sec-Fetch-Site': 'same-origin'}
        proof = anonymous.get(API + '/check', headers=headers).json()
        self.assertEqual(self.old.post(API + '/verify', json=proof).status_code, 403)
        self.assertEqual(browser.post(API + '/verify', json=proof).json()['pending_origin'], target)
        self.assertEqual(browser.post(API + '/cancel', json={}).json()['configured_origin'], OLD)
        self.assertEqual(browser.get(API).status_code, 200)

    def test_unverified_destination_and_unprivileged_account_never_change_the_binding(self):
        for invalid in ('http://new.example.test', NEW + '/login', NEW + '?x', 'https://a@b.test'):
            self.assertEqual(self.old.post(API + '/prepare', json={'origin': invalid}).status_code, 400)
        self.assertEqual(self.old.post(API + '/prepare', json={'origin': OLD}).status_code, 409)
        proof = self.prepare()
        self.assertEqual(self.old.get('https://unrelated.example.test' + API + '/check').status_code, 404)
        self.assertEqual(self.old.get(NEW + API + '/check', headers={'origin': NEW}).status_code, 404)
        self.assertEqual(self.old.post(API + '/verify', json={'proof': '0' * 64}).status_code, 409)
        self.change.challenge['expires'] = 0
        self.assertEqual(self.old.post(API + '/verify', json=proof).json()['detail'], 'viewer_address_expired')
        self.assertEqual(self.old.post(API + '/prepare', json={'origin': NEW}, headers={'x-modulinkr-csrf': 'bad'}).status_code, 403)
        self.admin = False
        self.assertFalse(self.old.get(API).json()['can_change'])
        self.assertEqual(self.old.post(API + '/prepare', json={'origin': NEW}).status_code, 403)
        self.remote.assert_not_called()
