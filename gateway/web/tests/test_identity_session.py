"""Comprueba sesiones, autorización, CSRF y aislamiento de transacciones de acceso."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from identity_api import router_for
from cloud_client import CloudError
from identity_session import CHECK_RETRY_SECONDS, IDENTITY_WORKERS, IdentitySettings, SessionManager
from keycloak_auth import AuthenticationError
from identity_preflight import verify_environment


class SyntheticAdapter:
    def __init__(self, *args, **kwargs):
        self.tokens = self.claims = None
        self.step = 'credentials'
        self.refreshed = 0
        self.closed = False
        self.logout_result = True
        self.authorized = True

    def start(self):
        return self.public_state()

    def submit(self, fields):
        if self.step == 'credentials':
            self.step = 'otp'
        else:
            self.tokens = {'id_token': secrets.token_urlsafe(32)}
            self.claims = {'sub': 'synthetic-subject', 'exp': time.time() + 300,
                           'realm_access': {'roles': ['modulinkr-admin'] if self.authorized else []}}
            self.step = 'authenticated'

    def public_state(self):
        return {'step': self.step}

    def refresh(self):
        self.refreshed += 1
        if not self.authorized:
            raise AuthenticationError('identity_refresh_failed')

    def logout(self):
        return self.logout_result

    def close(self):
        self.closed = True


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.settings = IdentitySettings('https://identity.example/realms/modulinkr', 'gateway', secrets.token_urlsafe(32), 'https://gateway.example')
        self.manager = SessionManager(self.settings, SyntheticAdapter, lambda: self.now)
        self.addCleanup(self.manager.close)
        self.sid, self.item = self.manager.create()
        self.csrf = self.item.csrf

    def login(self):
        sid, state = self.manager.submit(self.sid, self.csrf, {'username': 'synthetic'}, True)
        self.assertEqual(state['step'], 'otp')
        with self.assertRaises(AuthenticationError):
            self.manager.require(sid)
        self.sid, state = self.manager.submit(sid, self.csrf, {'otp': 'synthetic'})
        self.csrf = state['csrf_token']
        return state

    def test_session_rotates_only_after_all_factors(self):
        original = self.sid
        state = self.login()
        self.assertNotEqual(original, self.sid)
        self.assertNotEqual(self.item.csrf, '')
        self.assertEqual(state['step'], 'authenticated')
        self.assertNotIn('tokens', json.dumps(state))
        with self.assertRaises(AuthenticationError):
            self.manager.find(original)

    def test_provider_start_timeout_closes_incomplete_session_and_allows_retry(self):
        adapter = SyntheticAdapter()
        app = FastAPI()
        app.include_router(router_for(lambda: self.manager))
        with TestClient(app, base_url=self.settings.public_origin) as client:
            csrf = client.get('/auth/session').json()['csrf_token']
            with patch.object(self.manager, 'adapter_factory', return_value=adapter), \
                 patch.object(adapter, 'start', side_effect=httpx.ConnectTimeout('synthetic-sensitive-detail')), \
                 self.assertLogs('modulinkr.identity', level='WARNING') as events:
                failed = client.post('/auth/start', json={'fields': {'username': 'synthetic'}},
                                     headers={'Origin': self.settings.public_origin, 'X-Modulinkr-CSRF': csrf})
            self.assertEqual(failed.status_code, 503)
            self.assertTrue(adapter.closed)
            self.assertIn('phase=start error_type=ConnectTimeout', events.output[0])
            self.assertNotIn('synthetic-sensitive-detail', events.output[0])
            restarted = client.get('/auth/session').json()
            self.assertEqual(restarted['step'], 'credentials')
            self.assertNotEqual(restarted['csrf_token'], csrf)
            retried = client.post('/auth/start', json={'fields': {'username': 'synthetic'}},
                                  headers={'Origin': self.settings.public_origin,
                                           'X-Modulinkr-CSRF': restarted['csrf_token']})
            self.assertEqual(retried.json()['step'], 'otp')

    def test_polling_and_refresh_do_not_extend_idle_limit(self):
        self.login()
        for elapsed in (60, 600, 1200, 1799):
            self.now = 1000 + elapsed
            self.manager.require(self.sid)
        self.assertGreater(self.item.adapter.refreshed, 0)
        self.now = 2800
        with self.assertRaisesRegex(AuthenticationError, 'expired'):
            self.manager.require(self.sid)

    def test_human_activity_extends_idle_but_never_absolute_limit(self):
        self.login()
        for elapsed in range(1000, 28800, 1000):
            self.now = 1000 + elapsed
            self.manager.activity(self.sid, self.csrf)
        self.now = 29800
        with self.assertRaisesRegex(AuthenticationError, 'expired'):
            self.manager.require(self.sid)

    def test_invalid_csrf_never_changes_activity_or_logs_out(self):
        self.login()
        before = self.item.activity
        self.now += 100
        for action in (self.manager.activity, self.manager.logout):
            for token in ('invalid', 'ñ'):
                with self.assertRaisesRegex(AuthenticationError, 'csrf'):
                    action(self.sid, token)
        self.assertEqual(self.item.activity, before)
        self.assertIs(self.manager.require(self.sid), self.item)

    def test_revocation_fails_closed_at_next_central_check(self):
        self.login()
        self.item.ai_access = Mock()
        self.item.adapter.authorized = False
        self.now += 60
        with self.assertRaisesRegex(AuthenticationError, 'revoked'):
            self.manager.require(self.sid)
        self.item.ai_access.close.assert_called_once_with()
        self.assertNotIn(self.sid, self.manager.sessions)

    def test_provider_timeout_denies_request_without_destroying_session(self):
        from cloud_client import CloudError
        self.login()
        self.now += 60
        checked_at, activity = self.item.checked_at, self.item.activity
        with patch.object(self.item.adapter, 'refresh', side_effect=httpx.ReadTimeout('synthetic timeout')):
            with self.assertLogs('modulinkr.identity', level='WARNING') as logs:
                with self.assertRaises(CloudError) as failure:
                    self.manager.require(self.sid)
            self.assertEqual((failure.exception.status, failure.exception.code), (503, 'identity_provider_unavailable'))
            self.assertNotIn('synthetic timeout', '\n'.join(logs.output))
        self.assertIs(self.manager.sessions[self.sid], self.item)
        self.assertFalse(self.item.adapter.closed)
        self.assertEqual((self.item.checked_at, self.item.activity), (checked_at, activity))
        self.assertIs(self.manager.require(self.sid), self.item)
        self.assertEqual(self.item.checked_at, self.now)

    def test_provider_failure_never_extends_expiration(self):
        from cloud_client import CloudError
        self.login()
        self.now += 60
        with patch.object(self.item.adapter, 'refresh', side_effect=httpx.ConnectError('synthetic connection failure')):
            with self.assertRaises(CloudError):
                self.manager.require(self.sid)
        self.now = self.item.activity + self.settings.idle_seconds
        with self.assertRaisesRegex(AuthenticationError, 'expired'):
            self.manager.require(self.sid)
        self.assertNotIn(self.sid, self.manager.sessions)

    def test_provider_recovery_still_checks_revocation(self):
        from cloud_client import CloudError
        self.login()
        self.now += 60
        with patch.object(self.item.adapter, 'refresh', side_effect=httpx.ConnectError('synthetic connection failure')):
            with self.assertRaises(CloudError):
                self.manager.require(self.sid)
        self.item.adapter.authorized = False
        with self.assertRaisesRegex(AuthenticationError, 'revoked'):
            self.manager.require(self.sid)
        self.assertNotIn(self.sid, self.manager.sessions)

    def test_current_account_revocation_removes_the_browser_session(self):
        from cloud_client import CloudError
        self.login()
        access = self.item.ai_access = Mock()
        def rejected(item): raise CloudError('user_session_revoked',401)
        self.manager.authorization_loader=rejected
        with self.assertRaisesRegex(AuthenticationError,'identity_session_revoked'):
            self.manager.require(self.sid)
        self.assertNotIn(self.sid,self.manager.sessions)
        access.close.assert_called_once_with()

    def test_non_admin_cannot_obtain_a_gui_session(self):
        self.manager.submit(self.sid, self.csrf, {}, True)
        self.item.adapter.authorized = False
        with self.assertRaisesRegex(AuthenticationError, 'access_denied'):
            self.manager.submit(self.sid, self.csrf, {})
        self.assertNotIn(self.sid, self.manager.sessions)

    def test_logout_closes_local_session_even_without_provider_confirmation(self):
        self.login()
        adapter = self.item.adapter
        self.item.ai_access = Mock()
        adapter.logout_result = False
        self.assertFalse(self.manager.logout(self.sid, self.csrf))
        self.item.ai_access.close.assert_called_once_with()
        self.assertTrue(adapter.closed)
        self.assertNotIn(self.sid, self.manager.sessions)

    def test_reset_destroys_pending_challenge_and_rotates_browser_binding(self):
        self.manager.submit(self.sid, self.csrf, {}, True)
        adapter = self.item.adapter
        sid, state = self.manager.reset(self.sid, self.csrf)
        self.assertTrue(adapter.closed)
        self.assertNotEqual(sid, self.sid)
        self.assertEqual(state['step'], 'credentials')

    def test_pending_login_expires_and_capacity_is_bounded(self):
        self.now += 600
        with self.assertRaisesRegex(AuthenticationError, 'expired'):
            self.manager.find(self.sid)
        self.manager.maximum_preauth_sessions = 1
        self.manager.create()
        with self.assertRaisesRegex(AuthenticationError, 'capacity'):
            self.manager.create()

    def test_pending_sessions_do_not_consume_authenticated_capacity(self):
        self.manager.maximum_sessions = 1
        for _ in range(self.manager.maximum_preauth_per_peer):
            self.manager.create('192.0.2.11')
        with self.assertRaisesRegex(AuthenticationError, 'capacity'):
            self.manager.create('192.0.2.11')
        self.login()
        self.assertIs(self.manager.require(self.sid), self.item)
        sid, waiting = self.manager.create('192.0.2.12')
        self.manager.submit(sid, waiting.csrf, {}, True)
        with self.assertRaisesRegex(CloudError, 'capacity'):
            self.manager.submit(sid, waiting.csrf, {})
        self.assertNotIn(sid, self.manager.sessions)
        self.assertIs(self.manager.require(self.sid), self.item)

    def test_login_worker_for_one_peer_does_not_hold_another_peer_or_existing_session(self):
        self.login()
        first, first_item = self.manager.create('192.0.2.11')
        duplicate, duplicate_item = self.manager.create('192.0.2.11')
        other, other_item = self.manager.create('192.0.2.12')
        entered = threading.Event()
        release = threading.Event()

        def waiting(*_):
            entered.set()
            if not release.wait(3):
                raise AssertionError('login worker not released')

        async def controls():
            job = asyncio.create_task(self.manager.run_preauth(waiting, first, first_item.csrf))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                with self.assertRaisesRegex(CloudError, 'capacity'):
                    await self.manager.run_preauth(waiting, duplicate, duplicate_item.csrf)
                _, state = await self.manager.run_preauth(self.manager.submit, other, other_item.csrf, {}, True)
                self.assertEqual(state['step'], 'otp')
                self.assertIs(await self.manager.require_async(self.sid), self.item)
            finally:
                release.set()
                await job

        asyncio.run(controls())

    def test_private_configuration_and_https_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'identity.json'
            path.write_text(json.dumps(dict(issuer=self.settings.issuer, client_id='gateway', client_secret=secrets.token_urlsafe(32), public_origin='https://gateway.example')))
            path.chmod(0o600)
            self.assertEqual(IdentitySettings.load(path).public_origin, self.settings.public_origin)
            path.chmod(0o644)
            with self.assertRaisesRegex(AuthenticationError, 'permissions'):
                IdentitySettings.load(path)
        with self.assertRaises(AuthenticationError):
            IdentitySettings(self.settings.issuer, 'gateway', secrets.token_urlsafe(32), 'http://gateway.example')


class AccessRoutesTests(SessionTests):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        self.on_sign_in = AsyncMock()
        app.include_router(router_for(lambda: self.manager, on_signed_in=self.on_sign_in))
        self.client = TestClient(app, base_url=self.settings.public_origin, follow_redirects=False)
        self.addCleanup(self.client.close)

    def bootstrap(self):
        result = self.client.get('/auth/session')
        self.assertIn('secure', result.headers['set-cookie'].lower())
        self.assertIn('httponly', result.headers['set-cookie'].lower())
        self.assertIn('samesite=strict', result.headers['set-cookie'].lower())
        return result.json()['csrf_token']

    def test_origin_csrf_content_type_and_request_size_are_checked(self):
        csrf = self.bootstrap()
        self.assertEqual(self.client.post('/auth/start', json={'fields': {}}).status_code, 403)
        headers = {'origin': self.settings.public_origin, 'x-modulinkr-csrf': 'wrong'}
        self.assertEqual(self.client.post('/auth/start', json={'fields': {}}, headers=headers).status_code, 403)
        headers['x-modulinkr-csrf'] = csrf
        self.assertEqual(self.client.post('/auth/start', content='x', headers=headers).status_code, 415)
        headers['content-type'] = 'application/json'
        self.assertEqual(self.client.post('/auth/start', content='x' * 16385, headers=headers).status_code, 413)
        self.assertEqual(self.client.post('/auth/start', content='{', headers=headers).status_code, 400)

    def test_routes_complete_factors_rotate_cookie_and_logout_without_redirects(self):
        csrf = self.bootstrap()
        headers = {'origin': self.settings.public_origin, 'x-modulinkr-csrf': csrf}
        original = self.client.cookies.get('modulinkr_s')
        first = self.client.post('/auth/start', json={'fields': {}}, headers=headers)
        self.assertEqual(first.json()['step'], 'otp')
        self.on_sign_in.assert_not_awaited()
        final = self.client.post('/auth/step', json={'fields': {}}, headers=headers)
        self.assertEqual(final.json()['step'], 'authenticated')
        authorized_sid = self.client.cookies.get('modulinkr_s')
        self.assertNotEqual(authorized_sid, original)
        self.on_sign_in.assert_awaited_once()
        _, notified, sid = self.on_sign_in.await_args.args
        self.assertIs(notified, self.manager)
        self.assertEqual(sid, authorized_sid)
        headers['x-modulinkr-csrf'] = final.json()['csrf_token']
        self.assertEqual(self.client.get('/auth/session').headers['cache-control'], 'no-store')
        closed = self.client.post('/auth/logout', json={'fields': {}}, headers=headers)
        self.assertEqual(closed.status_code, 200)
        self.assertTrue(closed.json()['provider_logout_confirmed'])
        self.assertNotIn('location', closed.headers)
        self.assertIsNone(self.client.cookies.get('modulinkr_s'))

    def test_missing_configuration_never_opens_access(self):
        app = FastAPI()
        app.include_router(router_for(lambda: None))
        with TestClient(app) as client:
            self.assertEqual(client.get('/auth/session').status_code, 503)

    def test_refresh_timeout_returns_unavailable_without_creating_login_session(self):
        self.login()
        self.client.cookies.set('modulinkr_s', self.sid)
        self.now += 60
        with patch.object(self.item.adapter, 'refresh', side_effect=httpx.ReadTimeout('synthetic timeout')):
            result = self.client.get('/auth/session')
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json(), {'detail': 'identity_provider_unavailable'})
        self.assertNotIn('set-cookie', result.headers)
        self.assertIs(self.manager.sessions[self.sid], self.item)
        self.assertEqual(len(self.manager.sessions), 1)
        retry = self.client.get('/auth/session')
        self.assertEqual(retry.status_code, 503)
        self.assertNotIn('set-cookie', retry.headers)
        self.assertIs(self.manager.sessions[self.sid], self.item)
        self.now += CHECK_RETRY_SECONDS
        self.assertEqual(self.client.get('/auth/session').json()['step'], 'authenticated')


class AsyncValidationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 1000
        settings = IdentitySettings('https://identity.example/realms/test', 'gateway', secrets.token_urlsafe(32),
                                    'https://gateway.example')
        self.manager = SessionManager(settings, SyntheticAdapter, lambda: self.now)
        self.addCleanup(self.manager.close)
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.entered = threading.Event()
        self.calls = 0
        self.fault = None
        self.manager.authorization_loader = self.access

    def login(self):
        sid, item = self.manager.create()
        self.manager.submit(sid, item.csrf, {}, True)
        sid, _ = self.manager.submit(sid, item.csrf, {})
        return sid, item

    def access(self, item):
        self.calls += 1
        self.entered.set()
        if not self.gate.wait(3):
            raise AssertionError('test provider was not released')
        if self.fault:
            raise self.fault
        return {'policy': {'idleMinutes': 30, 'maximumHours': 8}}

    async def test_account_requires_current_subject_and_never_caches_personal_fields(self):
        from user_management_api import current_account
        sid, item = self.login()
        item.adapter.tokens['access_token'] = 'synthetic'
        profile = dict(actorId='synthetic-subject', revision=1, permissions=['gateway.configure'],
                       canManage=False, policy=dict(idleMinutes=10, maximumHours=2), name='Sample')
        with patch('user_management_api.cloud_runtime.request', return_value=profile) as request:
            checked, result = await self.manager.require_async(sid, account_loader=current_account)
            self.assertIs(checked, item)
            self.assertIs(result, profile)
            self.assertNotIn('name', item.access)
            self.assertEqual(item.idle_limit, 600)
            request.assert_called_once_with('GET', 'identity/me', bearer='synthetic')
            request.return_value = dict(profile, actorId='another-user')
            with self.assertRaisesRegex(AuthenticationError, 'identity_session_revoked'):
                await self.manager.require_async(sid, account_loader=current_account)
            self.assertEqual(request.call_count, 2)

    async def test_account_and_concurrent_checks_share_only_the_current_decision(self):
        sid, item = self.login()
        profile = dict(revision=1, permissions=['gateway.configure'], canManage=False,
                       accounts=[{}], policy=dict(idleMinutes=10, maximumHours=2))
        def load(current):
            self.access(current)
            return profile
        query = asyncio.create_task(self.manager.require_async(sid, account_loader=load))
        self.assertTrue(await asyncio.to_thread(self.entered.wait, 1))
        other = asyncio.create_task(self.manager.require_async(sid))
        await asyncio.sleep(0)
        self.gate.set()
        self.assertEqual(await query, (item, profile))
        self.assertIs(await other, item)
        self.assertEqual(self.calls, 1)
        self.assertNotIn('accounts', item.access)
        self.assertEqual((item.idle_limit, item.maximum_limit), (600, 7200))
        self.fault = CloudError('user_session_revoked', 401)
        with self.assertRaises(AuthenticationError):
            await self.manager.require_async(sid)
        self.assertEqual(self.calls, 2)
        self.assertFalse(self.manager.is_current(sid, item))

    async def test_saturation_still_coalesces_existing_checks_and_has_no_success_cache(self):
        sessions = [self.login() for _ in range(IDENTITY_WORKERS + 1)]
        pending = [asyncio.create_task(self.manager.require_async(sid)) for sid, _ in sessions[:-1]]
        await asyncio.sleep(0)
        with self.assertRaises(CloudError) as error:
            await self.manager.require_async(sessions[-1][0])
        self.assertEqual(error.exception.status, 503)
        with self.assertRaises(CloudError):
            await self.manager.run_identity(self.fail, 'work admitted while saturated')
        with self.assertRaises(AuthenticationError):
            await self.manager.require_async(None)
        sid, item = sessions[0]
        pending.append(asyncio.create_task(self.manager.require_async(sid)))
        await asyncio.sleep(0)
        self.gate.set()
        checked = await asyncio.gather(*pending)
        self.assertIs(checked[0], item)
        self.assertIs(checked[-1], item)
        self.assertEqual(self.calls, IDENTITY_WORKERS)
        self.assertIs(await self.manager.require_async(sid), item)
        self.assertEqual(self.calls, IDENTITY_WORKERS + 1)

    async def test_cancellation_and_timeout_do_not_free_or_duplicate_work_in_progress(self):
        sid, item = self.login()
        caller = asyncio.create_task(self.manager.require_async(sid))
        self.assertTrue(await asyncio.to_thread(self.entered.wait, 1))
        caller.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await caller
        with patch('identity_session.CHECK_WAIT_SECONDS', .01), self.assertRaises(CloudError) as error:
            await self.manager.require_async(sid)
        self.assertEqual(error.exception.status, 503)
        retry = asyncio.create_task(self.manager.require_async(sid))
        await asyncio.sleep(0)
        self.assertEqual(self.calls, 1)
        self.gate.set()
        self.assertIs(await retry, item)
        self.assertEqual(self.calls, 1)

    async def test_transient_failure_coalesces_expires_and_then_checks_revocation(self):
        sid, item = self.login()
        self.fault = CloudError('api_unavailable', 503)
        queries = [asyncio.create_task(self.manager.require_async(sid)) for _ in range(3)]
        await asyncio.sleep(0)
        self.gate.set()
        failures = await asyncio.gather(*queries, return_exceptions=True)
        for failure in failures:
            self.assertIsInstance(failure, CloudError)
            self.assertEqual((failure.code, failure.status), ('api_unavailable', 503))
        with self.assertRaises(CloudError):
            await self.manager.require_async(sid)
        self.assertEqual(self.calls, 1)
        self.assertTrue(self.manager.is_current(sid, item))
        self.now += CHECK_RETRY_SECONDS
        self.fault = CloudError('user_session_revoked', 403)
        with self.assertRaisesRegex(AuthenticationError, 'revoked'):
            await self.manager.require_async(sid)
        self.assertFalse(self.manager.is_current(sid, item))
        self.assertEqual(self.calls, 2)

    async def test_completed_check_cannot_restore_a_logged_out_session_or_outlive_expiry(self):
        self.gate.set()
        require = self.manager.require
        for outcome in ('logout', 'expiry', 'token_expiry'):
            with self.subTest(outcome=outcome):
                sid, item = self.login()
                checked = threading.Event()
                release = threading.Event()
                def hold_result(sid):
                    result = require(sid)
                    checked.set()
                    if not release.wait(2):
                        raise AssertionError('test result was not released')
                    return result
                with patch.object(self.manager, 'require', side_effect=hold_result):
                    query = asyncio.create_task(self.manager.require_async(sid))
                    try:
                        self.assertTrue(await asyncio.to_thread(checked.wait, 1))
                        if outcome == 'logout':
                            self.manager.logout(sid, item.csrf)
                        elif outcome == 'expiry':
                            self.now += self.manager.settings.maximum_seconds
                        else:
                            item.adapter.claims['exp'] = time.time() - 1
                    finally:
                        release.set()
                    with self.assertRaises(AuthenticationError):
                        await query
                self.assertFalse(self.manager.is_current(sid, item))

    async def test_admitted_mutation_returns_its_real_outcome_beyond_the_check_timeout(self):
        def change():
            self.entered.set()
            self.gate.wait(2)
            return 'committed'
        with patch('identity_session.CHECK_WAIT_SECONDS', .01):
            action = asyncio.create_task(self.manager.run_identity(change))
            self.assertTrue(await asyncio.to_thread(self.entered.wait, 1))
            await asyncio.sleep(.025)
            self.assertFalse(action.done())
            self.gate.set()
            self.assertEqual(await action, 'committed')


class IdentityPreflightTests(unittest.TestCase):
    def test_shared_password_environment_does_not_authorize_replacing_the_login(self):
        with self.assertRaisesRegex(ValueError, 'configuration_required'):
            verify_environment('MODULINKR_WEB_USER=synthetic\nMODULINKR_WEB_PASS=synthetic\n')

    def test_duplicate_and_relative_configuration_paths_are_rejected(self):
        for value in ('MODULINKR_IDENTITY_CONFIG=relative.json', 'MODULINKR_IDENTITY_CONFIG=/missing\nMODULINKR_IDENTITY_CONFIG=/other'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                verify_environment(value)
