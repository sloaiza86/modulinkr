"""Comprueba la delegación y la protección de cuentas, seguridad y recuperación."""
import asyncio
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from contextlib import nullcontext

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient, MockTransport, Response as HttpResponse
from cloud_client import CloudError
from keycloak_auth import AuthenticationError, GatewayAdapter
from identity_recovery import COOKIE as RECOVERY_COOKIE, router_for as recovery_router
from identity_security import router_for as security_router
from identity_session import PREAUTH_WORKERS, IdentitySettings, SessionManager
from user_management_api import router_for, current_access, clean_accounts, run_account_cleanup


class Manager:
    settings = SimpleNamespace(public_origin='https://gateway.test', issuer='https://identity.test/realms/example',
                               client_id='gateway', client_secret='synthetic-fixture', ca_certificate=None)

    def __init__(self):
        self.item = SimpleNamespace(lock=threading.RLock(), security=None, csrf='synthetic-csrf',
                                    adapter=SimpleNamespace(tokens={'access_token':'synthetic-human-token'}))
        self.authorizations = []
        self.removed = None
        self.adapter_factory = Mock()

    async def require_async(self, sid, *, account_loader=None):
        item = await asyncio.to_thread(self.require, sid)
        return (item, None) if account_loader else item

    def require(self,sid):
        self.authorizations.append(sid)
        if sid!='synthetic-session': raise AuthenticationError('identity_session_expired')
        return self.item

    async def run_identity(self, handler, *args):
        return await asyncio.to_thread(handler, *args)

    def is_current(self, sid, item):
        return sid == 'synthetic-session' and sid != self.removed and item is self.item

    def verify_csrf(self,item,csrf):
        if csrf!='synthetic-csrf': raise AuthenticationError('identity_csrf_invalid')
    def remove(self,sid): self.removed=sid


class AccountCleanupTests(unittest.TestCase):
    def setUp(self):
        self.issuer = Manager.settings.issuer
        self.manager = Mock()
        self.manager.settings.issuer = self.issuer
        self.client = Mock()
        self.job = {'id': '4dd697b2-e207-42c0-91a6-33e4f35da831', 'subject': 'removed'}
        self.reply = {'issuer': self.issuer, 'pending': [self.job]}
        self.purge = patch('lirki_cleanup.purge_account').start()
        patch('user_management_api.cloud_runtime.lease', return_value=nullcontext(self.client)).start()
        self.addCleanup(patch.stopall)

    def run_batch(self):
        return clean_accounts(self.manager, lambda: self.manager)

    def test_expired_cloud_session_or_malformed_job_never_authorizes_cleanup(self):
        for reply in ({'issuer': 'other', 'pending': [self.job]},
                      {'issuer': self.issuer, 'pending': [self.job, self.job]},
                      {'issuer': self.issuer, 'pending': [self.job, dict(self.job, subject='../')]},
                      {'issuer': self.issuer, 'pending': [dict(self.job, id='invalid')]}):
            self.client.request.return_value = reply
            with self.assertRaises(CloudError):
                self.run_batch()
        self.client.request.return_value = self.reply
        with self.assertRaises(CloudError):
            clean_accounts(self.manager, lambda: None)
        self.manager.revoke_subject.assert_not_called()
        self.purge.assert_not_called()
        self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))

    def test_busy_account_does_not_consume_its_order_or_block_another_account(self):
        second = {'id': 'e78fd14f-bbde-4b13-9864-b357864c48c5', 'subject': 'another'}
        self.purge.side_effect = [OSError(), None, None]
        self.client.request.side_effect = [dict(self.reply, pending=[self.job, second]), {'accepted': True},
                                           self.reply, {'accepted': True}]
        self.assertTrue(self.run_batch())
        self.assertEqual(self.client.request.call_args.kwargs['body'], {'id': second['id']})
        self.assertFalse(self.run_batch())
        self.assertEqual(self.client.request.call_count, 4)
        self.assertEqual(self.client.request.call_args.kwargs['body'], {'id': self.job['id']})
        self.purge.assert_called_with(self.issuer, 'removed')

    def test_worker_retries_offline_gateway_and_lost_confirmation(self):
        async def run():
            wake = asyncio.Event()
            finished = asyncio.Event()
            loop = asyncio.get_running_loop()
            requests = iter((CloudError('api_unavailable'), self.reply, {'accepted': False},
                             self.reply, {'accepted': True}))
            def request(*args, **kwargs):
                result = next(requests)
                if isinstance(result, CloudError):
                    loop.call_soon_threadsafe(wake.set)
                    raise result
                if args[0] == 'POST':
                    self.purge.assert_called_with(self.issuer, 'removed')
                    loop.call_soon_threadsafe(finished.set if result['accepted'] else wake.set)
                return result
            self.client.request.side_effect = request
            work = asyncio.create_task(run_account_cleanup(lambda: self.manager, wake))
            try:
                await asyncio.wait_for(finished.wait(), 4)
            finally:
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(self.purge.call_count, 2)
        self.assertEqual(self.manager.revoke_subject.call_count, 2)
        self.assertEqual(self.client.request.call_count, 5)

    def test_only_selected_sessions_and_provider_links_are_closed(self):
        manager = SessionManager(Manager.settings)
        self.addCleanup(manager.close)
        for sid, subject in (('one', 'removed'), ('two', 'removed'), ('three', 'kept')):
            session = SimpleNamespace(lock=threading.RLock(), adapter=Mock(), ai_access=Mock(), security=None)
            session.adapter.claims = {'sub': subject}
            manager.sessions[sid] = session
        sessions = list(manager.sessions.values())
        manager.revoke_subject('removed')
        manager.revoke_subject('removed')
        self.assertEqual(list(manager.sessions), ['three'])
        for i, session in enumerate(sessions):
            self.assertEqual(session.adapter.close.call_count, int(i != 2))
            self.assertEqual(session.ai_access.close.call_count, int(i != 2))


class ManagementApiTests(unittest.TestCase):
    def setUp(self):
        self.manager = Manager()
        self.manager.item.access = dict(canManage=True)
        self.app = FastAPI()
        self.app.include_router(router_for(lambda: self.manager))
        self.app.include_router(security_router(lambda: self.manager))
        self.client=TestClient(self.app,base_url='https://gateway.test');self.addCleanup(self.client.close)
        self.client.cookies.set('modulinkr_s','synthetic-session')
        self.headers={'origin':'https://gateway.test','x-modulinkr-csrf':'synthetic-csrf'}
        self.cloud=patch('user_management_api.cloud_runtime.request',return_value={'revision':2}).start()
        self.addCleanup(patch.stopall)
    def test_session_authorization_uses_access_without_account_directory(self):
        current_access(self.manager.item)
        self.cloud.assert_called_once_with('GET', 'identity/access', bearer='synthetic-human-token')

    def test_profile_and_creation_receipts_require_management_even_with_forged_grants(self):
        self.manager.item.access = dict(canManage=False, permissions=['users.manage'])
        self.assertEqual(self.client.get('/api/identity/users').status_code,403)
        for action in ('edit', 'create', 'create_status', 'profile_update', 'policy', 'invitation', 'delete'):
            with self.subTest(action=action):
                result = self.client.post('/api/identity/operations/'+action,json={},headers=self.headers)
                self.assertEqual(result.status_code,403)
        self.cloud.assert_not_called()

    def test_account_cleanup_is_internal_and_wakes_only_after_delete(self):
        self.app.state.account_cleanup_wake = Mock()
        path = '/api/identity/operations/delete'
        self.assertEqual(self.client.get('/api/identity/account-cleanup').status_code, 404)
        self.assertEqual(self.client.post(path, json={}).status_code, 403)
        self.app.state.account_cleanup_wake.set.assert_not_called()
        self.cloud.assert_not_called()
        body = dict(subject='synthetic', requestId='4dd697b2-e207-42c0-91a6-33e4f35da831',
                    data={'username': 'tester'}, revision=1)
        result = self.client.post(path, headers=self.headers, json=body)
        self.assertEqual(result.status_code, 200)
        self.app.state.account_cleanup_wake.set.assert_called_once()
        self.cloud.assert_called_once_with('POST', 'identity/operations/delete', body=body, bearer='synthetic-human-token')

    def test_origin_and_csrf_are_required_before_forwarding_mutations(self):
        for headers in ({},dict(self.headers,origin='https://elsewhere.test'),dict(self.headers,**{'x-modulinkr-csrf':'wrong'}),dict(self.headers,**{'sec-fetch-site':'cross-site'})):
            self.assertEqual(self.client.post('/api/identity/operations/account',headers=headers,json={}).status_code,403)
        self.cloud.assert_not_called()
    def test_proxy_uses_only_the_server_session_bearer(self):
        result=self.client.get('/api/identity/me',headers={'authorization':'Bearer attacker'})
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.cloud.call_args.kwargs['bearer'],'synthetic-human-token')
        self.assertNotIn('synthetic-human-token',result.text)
        self.assertEqual(result.headers['cache-control'],'no-store')

    def test_login_lock_is_administrative_and_exposes_only_public_status(self):
        path = '/api/identity/users/synthetic-user/login-lock'
        self.manager.item.access = {'canManage': False, 'permissions': ['gateway.configure']}
        self.assertEqual(self.client.get(path).json(), {'detail': 'user_administration_required'})
        self.cloud.assert_not_called()
        self.manager.item.access = {'canManage': True}
        status = {'state': 'temporary', 'until': 1920000000, 'can_unlock': True}
        self.cloud.return_value = dict(status, lastIPFailure='192.0.2.10', numFailures=6)
        result = self.client.get(path, headers={'sec-fetch-site': 'same-origin', 'authorization': 'Bearer other'})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), status)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.cloud.assert_called_once_with('GET', 'identity/users/synthetic-user/login-lock',
                                           bearer='synthetic-human-token', timeout=12)

    def test_history_requires_live_administrator_and_uses_only_server_bearer(self):
        path = '/api/identity/history'
        self.manager.item.access = {'canManage': False, 'permissions': ['gateway.configure']}
        self.assertEqual(self.client.get(path).json(), {'detail': 'user_administration_required'})
        self.cloud.assert_not_called()
        self.manager.item.access = {'canManage': True}
        with patch.object(self.manager, 'is_current', return_value=False):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.cloud.assert_not_called()
        self.cloud.return_value = {'events': [], 'state': 'available'}
        result = self.client.get(path + '?subject=other&limit=1000', headers={
            'sec-fetch-site': 'same-origin', 'authorization': 'Bearer browser-token',
        })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), self.cloud.return_value)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertNotIn('set-cookie', result.headers)
        self.cloud.assert_called_once_with('GET', 'identity/history', bearer='synthetic-human-token', timeout=12)

    def test_history_preserves_origin_and_reports_provider_failure(self):
        self.manager.item.access = {'canManage': True}
        path = '/api/identity/history'
        for headers in ({'origin': 'https://elsewhere.test'}, {'sec-fetch-site': 'same-site'}):
            self.assertEqual(self.client.get(path, headers=headers).json(), {'detail': 'identity_origin_invalid'})
        self.cloud.assert_not_called()
        self.cloud.side_effect = CloudError('user_history_unavailable')
        response = self.client.get(path)
        self.assertEqual((response.status_code, response.json()), (503, {'detail': 'user_history_unavailable'}))
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertIsNone(self.manager.removed)

    def test_login_lock_rejects_wrong_origin_invalid_subject_and_stale_session(self):
        self.manager.item.access = {'canManage': True}
        path = '/api/identity/users/synthetic-user/login-lock'
        for headers in ({'origin': 'https://elsewhere.test'}, {'sec-fetch-site': 'same-site'}):
            self.assertEqual(self.client.get(path, headers=headers).status_code, 403)
        self.assertEqual(self.client.get('/api/identity/users/invalid%3Fsubject/login-lock').status_code, 400)
        with patch.object(self.manager, 'is_current', return_value=False):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.cloud.assert_not_called()

    def test_inconsistent_lock_status_fails_closed_without_returning_provider_data(self):
        self.manager.item.access = {'canManage': True}
        self.cloud.return_value = {'state': 'clear', 'until': None, 'can_unlock': True}
        result = self.client.get('/api/identity/users/synthetic-user/login-lock')
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json(), {'detail': 'user_login_lock_invalid'})

    def test_unlock_uses_the_existing_human_operation_and_requires_csrf(self):
        path = '/api/identity/operations/unlock'
        data = {'revision': 2, 'data': {}, 'subject': 'synthetic-user'}
        self.assertEqual(self.client.post(path, headers={'origin': 'https://gateway.test'}, json=data).status_code, 403)
        self.cloud.assert_not_called()
        result = self.client.post(path, headers=self.headers, json=data)
        self.assertEqual(result.status_code, 200)
        self.cloud.assert_called_once_with('POST', 'identity/operations/unlock', body=data,
                                           bearer='synthetic-human-token')

    def test_session_revocation_clears_the_gui_cookie(self):
        self.cloud.return_value={'requiresLogin':True,'revision':3}
        result=self.client.post('/api/identity/operations/sessions',headers=self.headers,json={'revision':2,'data':{}})
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.manager.removed,'synthetic-session')
        self.assertIn('Max-Age=0',result.headers['set-cookie'])
        self.assertEqual(self.manager.authorizations, ['synthetic-session'])

    def test_user_write_rechecks_local_session_before_forwarding(self):
        with patch.object(self.manager, 'is_current', return_value=False):
            result = self.client.post('/api/identity/operations/account', headers=self.headers, json={})
        self.assertEqual(result.status_code, 401)
        self.assertEqual(result.json(), {'detail': 'identity_session_expired'})
        self.assertEqual(self.manager.authorizations, ['synthetic-session'])
        self.cloud.assert_not_called()

    def test_user_write_waiting_for_authorization_does_not_block_asgi(self):
        @self.app.get('/ready')
        async def ready():
            return {'ready': True}

        require = self.manager.require
        entered = threading.Event()
        release = threading.Event()

        def slow_require(sid):
            entered.set()
            if not release.wait(2):
                raise CloudError('api_unavailable', 503)
            return require(sid)

        async def exercise():
            transport = ASGITransport(app=self.app)
            async with AsyncClient(transport=transport, base_url='https://gateway.test',
                                   cookies={'modulinkr_s': 'synthetic-session'}) as client:
                operation = asyncio.create_task(client.post('/api/identity/operations/account',
                                                             headers=self.headers, json={}))
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                    probe = await asyncio.wait_for(client.get('/ready'), timeout=1)
                    self.assertEqual(probe.json(), {'ready': True})
                    self.assertFalse(operation.done())
                finally:
                    release.set()
                    result = await operation
                self.assertEqual(result.status_code, 200)

        with patch.object(self.manager, 'require', side_effect=slow_require):
            asyncio.run(exercise())
        self.assertEqual(self.manager.authorizations, ['synthetic-session'])

    def test_security_rechecks_session_before_starting_reauthentication(self):
        with patch.object(self.manager, 'is_current', return_value=False):
            result = self.client.post('/auth/security/step', headers=self.headers, json={'action': 'setup'})
        self.assertEqual(result.status_code, 403)
        self.assertEqual(result.json(), {'detail': 'identity_session_expired'})
        self.assertEqual(self.manager.authorizations, ['synthetic-session'])
        self.manager.adapter_factory.assert_not_called()
        self.cloud.assert_not_called()

    def test_security_starts_existing_totp_flow_with_one_authorization(self):
        adapter = self.manager.adapter_factory.return_value
        adapter.tokens = None
        adapter.public_state.return_value = {'step': 'credentials'}
        result = self.client.post('/auth/security/step', headers=self.headers, json={'action': 'setup'})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {'step': 'credentials', 'csrf_token': 'synthetic-csrf'})
        self.assertEqual(self.manager.authorizations, ['synthetic-session'])
        self.cloud.assert_called_once_with('GET', 'identity/security', bearer='synthetic-human-token')
        adapter.start.assert_called_once_with(action='CONFIGURE_TOTP', reauthenticate=True)

    def test_central_failure_is_reported_without_forwarding(self):
        with patch.object(self.manager,'require_async',side_effect=CloudError('api_unavailable',503)):
            result=self.client.get('/api/identity/me')
        self.assertEqual(result.status_code,503)
        self.cloud.assert_not_called()
    def test_no_browser_session_means_no_provider_request(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get('/api/identity/users').status_code,401)
        self.cloud.assert_not_called()


class RecoveryApiTests(unittest.TestCase):
    def test_password_change_checks_length_and_confirmation_before_contacting_provider(self):
        adapter = Mock(finished=False, challenge={'step': 'update_password', 'action': '/test'})
        for size in (0, 11, 12, 256, 257):
            value = '🔐' * size
            data = {'password-new': value, 'password-confirm': value}
            adapter.http.post.reset_mock()
            if size in (12, 256):
                GatewayAdapter.submit(adapter, data)
                adapter.http.post.assert_called_once()
            else:
                with self.assertRaises(AuthenticationError):
                    GatewayAdapter.submit(adapter, data)
                adapter.http.post.assert_not_called()
        for suffix in (' ', '\t'):
            value = '🔐' * 12 + suffix
            with self.assertRaises(AuthenticationError):
                GatewayAdapter.submit(adapter, {'password-new': value, 'password-confirm': value.strip() if suffix == ' ' else value})

    def setUp(self):
        self.origin = 'https://gateway.test'
        settings = IdentitySettings('https://identity.test/realms/example', 'gateway', 'synthetic-fixture', self.origin)
        self.manager = SessionManager(settings)
        self.addCleanup(self.manager.close)
        self.app = FastAPI()
        self.app.include_router(recovery_router(lambda: self.manager))
        self.cloud = patch('identity_recovery.cloud_runtime.request',
                           side_effect=[{'emailDelivery': 'available'}, {'accepted': True}]).start()
        self.addCleanup(patch.stopall)

    def test_get_policy_and_request_recovery_with_existing_csrf(self):
        with TestClient(self.app, base_url=self.origin) as client:
            session = client.get('/auth/recovery/session')
            self.assertEqual(session.status_code, 200)
            self.assertEqual(session.json()['emailDelivery'], 'available')
            self.assertIn('Path=/auth/recovery', session.headers['set-cookie'])
            headers = {'origin': self.origin, 'x-modulinkr-csrf': session.json()['csrf_token']}
            data = {'email': 'account@example.test'}
            denied = client.post('/auth/recovery/request', headers=dict(headers, origin='https://other.test'), json=data)
            self.assertEqual(denied.status_code, 403)
            denied = client.post('/auth/recovery/request', headers={'origin': self.origin}, json=data)
            self.assertEqual(denied.json(), {'detail': 'identity_csrf_invalid'})
            result = client.post('/auth/recovery/request', headers=headers, json=data)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {'accepted': True})
        self.assertEqual(self.cloud.call_count, 2)
        self.assertEqual(self.cloud.call_args_list[0].args, ('GET', 'identity/recovery-policy/gateway'))
        self.assertEqual(self.cloud.call_args.args, ('POST', 'identity/recovery'))
        sent = self.cloud.call_args.kwargs['body']
        self.assertEqual(sent['email'], data['email'])
        self.assertEqual(sent['clientId'], 'gateway')
        self.assertRegex(sent['bucket'], r'^[a-f0-9]{64}$')

    def test_purpose_from_keycloak_survives_each_email_action_without_creating_session(self):
        issuer = self.manager.settings.issuer
        for native_purpose in ('verify_email', 'invitation', 'password_reset', None):
            with self.subTest(purpose=native_purpose):
                sid, item = self.manager.create()
                headers = {'origin': self.origin, 'x-modulinkr-csrf': item.csrf}
                continuation = issuer + '/login-actions/action-token?confirm=1'
                required_action = issuer + '/login-actions/required-action'
                expected_purpose = native_purpose or 'password_reset'

                def provider(request):
                    if 'key' in request.url.params:
                        challenge = dict(schema_version=1, step='confirm_action', action=continuation)
                        if native_purpose is not None:
                            challenge['purpose'] = native_purpose
                        return HttpResponse(200, json=challenge)
                    if request.url.params.get('confirm') == '1':
                        if native_purpose == 'verify_email':
                            return HttpResponse(303, headers={'location': self.origin + '/auth/recovery/complete'})
                        return HttpResponse(200, json=dict(schema_version=1, step='update_password', action=required_action,
                                                           purpose='verify_email'))
                    if request.method == 'POST' and str(request.url) == required_action:
                        return HttpResponse(200, json=dict(schema_version=1, step='recovery_complete', purpose='verify_email'))
                    self.fail('Unexpected native provider request')

                self.manager.adapter_factory = lambda *args, **kwargs: GatewayAdapter(
                    *args, **kwargs, transport=MockTransport(provider))
                with TestClient(self.app, base_url=self.origin, cookies={RECOVERY_COOKIE: sid}) as client:
                    def step(data, state):
                        reply = client.post('/auth/recovery/step', json=data, headers=headers)
                        self.assertEqual(reply.status_code, 200)
                        self.assertEqual(reply.json(), {'step': state, 'purpose': expected_purpose, 'csrf_token': item.csrf})
                        self.assertNotIn('set-cookie', reply.headers)
                        self.assertIsNone(client.cookies.get('modulinkr_s'))

                    step({'token': 'synthetic.action.proof'}, 'confirm_action')
                    if native_purpose == 'verify_email':
                        step({'fields': {'confirm': True}}, 'recovery_complete')
                    else:
                        step({'fields': {'confirm': True}}, 'update_password')
                        step({'fields': {'password-new': 'fixture-password', 'password-confirm': 'fixture-password'}},
                             'recovery_complete')
                    self.assertIsNone(item.authenticated_at)
                    self.assertIsNone(item.adapter.tokens)
        self.cloud.assert_not_called()

    def test_invalid_native_purpose_and_browser_purpose_are_rejected(self):
        sid, item = self.manager.create()
        headers = {'origin': self.origin, 'x-modulinkr-csrf': item.csrf}
        native = Mock(return_value=HttpResponse(200, json=dict(schema_version=1, step='confirm_action',
            action=self.manager.settings.issuer + '/login-actions/action-token', purpose=['verify_email'])))
        self.manager.adapter_factory = lambda *args, **kwargs: GatewayAdapter(
            *args, **kwargs, transport=MockTransport(native))
        with TestClient(self.app, base_url=self.origin, cookies={RECOVERY_COOKIE: sid}) as client:
            forged = client.post('/auth/recovery/step', headers=headers,
                                 json={'token': 'synthetic.action.proof', 'purpose': 'verify_email'})
            self.assertEqual(forged.status_code, 400)
            self.assertEqual(forged.json(), {'detail': 'identity_form_fields_invalid'})
            native.assert_not_called()
            invalid = client.post('/auth/recovery/step', headers=headers, json={'token': 'synthetic.action.proof'})
            self.assertEqual(invalid.status_code, 400)
            self.assertEqual(invalid.json(), {'detail': 'identity_recovery_purpose_invalid'})
            native.assert_called_once()

    def test_recovery_uses_public_capacity_without_occupying_identity_workers(self):
        sid, item = self.manager.create()
        entered = threading.Barrier(PREAUTH_WORKERS + 1)
        release = threading.Event()

        def hold_worker():
            entered.wait(3)
            release.wait(3)

        async def exercise():
            transport = ASGITransport(app=self.app)
            async with AsyncClient(transport=transport, base_url=self.origin,
                                   cookies={RECOVERY_COOKIE: sid}) as client:
                work = [asyncio.create_task(self.manager.run_public(f'192.0.2.{peer}', hold_worker))
                        for peer in range(1, PREAUTH_WORKERS + 1)]
                try:
                    await asyncio.to_thread(entered.wait, 3)
                    session = await client.get('/auth/recovery/session')
                    request = await client.post('/auth/recovery/request', json={'email': 'account@example.test'},
                                                headers={'origin': self.origin, 'x-modulinkr-csrf': item.csrf})
                    for result in (session, request):
                        self.assertEqual(result.status_code, 429)
                        self.assertEqual(result.json(), {'detail': 'identity_session_capacity'})
                    self.assertTrue(await self.manager.run_identity(lambda: True))
                finally:
                    release.set()
                    await asyncio.gather(*work)

        asyncio.run(exercise())
        self.cloud.assert_not_called()


if __name__=='__main__': unittest.main()
