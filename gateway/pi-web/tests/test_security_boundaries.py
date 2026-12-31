import asyncio
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import Request

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]

from buffer import GatewayBuffer
from ai_settings import ProviderRuntime
import assistant_api
from assistant_sessions import Sessions
import debugapi
from keycloak_auth import AuthenticationError, GatewayAdapter
import netapi
import web_service


class GatewaySecurityBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_retired_assistants_are_unreachable(self):
        transport = httpx.ASGITransport(app=web_service.app)
        async with httpx.AsyncClient(transport=transport, base_url="https://gateway.example") as client:
            for method, path in (("GET", "/api/ia/estado"), ("POST", "/api/ia/guardar"),
                                 ("POST", "/api/ia/modbus/proponer"), ("POST", "/api/ia/modbus/validar"),
                                 ("POST", "/api/ai/sessions"), ("GET", "/api/ai/sessions/previous"),
                                 ("POST", "/api/ai/sessions/previous/analyze")):
                with self.subTest(method=method, path=path):
                    self.assertEqual((await client.request(method, path)).status_code, 404)

    async def test_assistant_requires_session_before_reading_the_document(self):
        manager = SimpleNamespace(
            settings=SimpleNamespace(public_origin="https://gateway.example"),
            require_async=AsyncMock(side_effect=AuthenticationError("identity_session_required")),
        )

        async def unread_body():
            self.fail("Request body was read before authorization")
            yield b"{}"

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web_service.app),
                                     base_url=manager.settings.public_origin) as client:
            with patch.object(web_service, "IDENTITY", manager):
                response = await client.post("/api/ai/catalogs", content=unread_body(),
                                             headers={"Origin": manager.settings.public_origin})
        self.assertEqual(response.status_code, 401)

    async def test_assistant_provider_preserves_credentials_only_for_the_saved_destination(self):
        item = SimpleNamespace(
            access={"permissions": ["gateway.configure"]},
            adapter=SimpleNamespace(claims={"sub": "operator"}),
        )
        origin = "https://gateway.example"
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=item),
                                  is_current=lambda *_: True)
        state = ProviderRuntime()
        form = {"provider": "openai", "base_url": "https://api.openai.com/v1",
                "model": "fixture-model", "api_key": "synthetic-key"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web_service.app),
                                     base_url=origin, headers={"Origin": origin}) as client:
            with tempfile.TemporaryDirectory() as directory, \
                 patch.dict(os.environ, {"MODULINKR_AI_ALLOW_INSECURE_DEV": "1", "MODULINKR_INSTALLATION_PLATFORM": "native"}), \
                 patch.object(web_service, "IDENTITY", manager), \
                 patch.object(assistant_api, "_store", Sessions(Path(directory) / "sessions.db")), \
                 patch.object(assistant_api, "provider", assistant_api.Provider(state)), \
                 patch.object(assistant_api.subprocess, "run") as persist, \
                 patch.object(assistant_api, "test_provider_connection") as check:
                response = await client.post("/api/ai/provider", json=form)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertNotIn(form["api_key"], response.text)
                response = await client.post("/api/ai/provider", json={**form, "model": "new-model", "api_key": ""})
                self.assertEqual(response.status_code, 200, response.text)
                current = await client.get("/api/ai/provider")
                self.assertEqual(current.json()["model"], "new-model")
                self.assertTrue(current.json()["credential_configured"])
                self.assertNotIn(form["api_key"], current.text)
                response = await client.post("/api/ai/provider", json={
                    **form, "provider": "openai_compatible", "base_url": "https://example.org/v1", "api_key": "",
                })
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"], "provider_key_required")
                self.assertEqual(check.call_count, 2)
                self.assertEqual(persist.call_count, 2)

    async def test_container_provider_saves_without_sudo_and_survives_restart(self):
        item = SimpleNamespace(
            access={"permissions": ["gateway.configure"]},
            adapter=SimpleNamespace(claims={"sub": "operator"}),
        )
        origin = "https://gateway.example"
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=item),
                                  is_current=lambda *_: True)
        form = {"provider": "openrouter", "base_url": "https://openrouter.ai/api/v1",
                "model": "fixture-router-model", "api_key": "synthetic-container-key"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web_service.app),
                                     base_url=origin, headers={"Origin": origin}) as client:
            with tempfile.TemporaryDirectory() as directory, \
                 patch.dict(os.environ, {"MODULINKR_INSTALLATION_PLATFORM": "container",
                                         "MODULINKR_IDENTITY_CONFIG": "/private/identity.json",
                                         "MODULINKR_WEB_CERT": "/private/cert.pem", "MODULINKR_WEB_KEY": "/private/key.pem"}), \
                 patch("ai_settings.CONTAINER_PROVIDER_FILE", Path(directory) / "provider.json"), \
                 patch.object(web_service, "IDENTITY", manager), \
                 patch.object(assistant_api, "_store", Sessions(Path(directory) / "sessions.db")), \
                 patch.object(assistant_api.subprocess, "run") as sudo, \
                 patch.object(assistant_api, "test_provider_connection") as check:
                with patch.object(assistant_api, "provider", assistant_api.Provider(ProviderRuntime())):
                    response = await client.post("/api/ai/provider", json=form)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertNotIn(form["api_key"], response.text)

                with patch.object(assistant_api, "provider", assistant_api.Provider(ProviderRuntime())):
                    state = await client.get("/api/ai/provider")
                    self.assertEqual(state.json(), {**{k: form[k] for k in ("provider", "model", "base_url")},
                                                    "credential_configured": True, "connection_tested": True,
                                                    "available": True})
                self.assertEqual(check.call_count, 1)
                sudo.assert_not_called()

    async def test_migration_status_masks_both_keys_without_changing_the_saved_profiles(self):
        before_key, after_key = 'a012' * 8, 'b987' * 8
        before = dict(network_id=10, freq_hz=868100000, sf=7, bw_khz=125,
                      max_ttl=4, sec_key=before_key)
        body = dict(region='EU868', network_id=11, frequency_hz=868100000, sf=7,
                    bw_khz=125, max_ttl=4, security_enabled=True, security_key=after_key)
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'migration.db')
            buffer = GatewayBuffer(path)
            try:
                request = SimpleNamespace(body=AsyncMock(return_value=json.dumps(body).encode()))
                with patch.object(netapi, 'DB_PATH', path), \
                     patch.object(netapi, '_current_network_profile', return_value=(before, None)), \
                     self.assertLogs(netapi.LOG, logging.INFO) as events:
                    created = await netapi.migracion_crear(request)
                    status = netapi.migracion_estado()
                for result in (created, status):
                    self.assertEqual(result['old_profile'], {**before, 'sec_key': '****'})
                    self.assertEqual(result['new_profile'], {**before, 'network_id': 11, 'sec_key': '****'})
                logged = '\n'.join(events.output)
                self.assertIn('event=network_migration.scheduled', logged)
                for key in (before_key, after_key):
                    self.assertNotIn(key, logged)
                old_saved, new_saved = buffer.conn.execute(
                    'SELECT old_profile, new_profile FROM net_migration').fetchone()
                self.assertEqual(json.loads(old_saved)['sec_key'], before_key)
                self.assertEqual(json.loads(new_saved)['sec_key'], after_key)
            finally:
                buffer.close()

    async def test_journal_stops_when_read_permission_is_removed(self):
        allow = {'policy': {'idleMinutes': 30, 'maximumHours': 8}, 'permissions': ['readings.view']}
        item = SimpleNamespace(access=allow, adapter=SimpleNamespace(claims={'sub': 'operator'}))
        manager = SimpleNamespace(require_async=AsyncMock(return_value=item), is_current=lambda *_: True,
                                  settings=SimpleNamespace(public_origin='https://gateway.example'))
        request = Request({'type': 'http', 'scheme': 'https', 'method': 'GET',
                           'path': '/api/debug/gateway', 'headers': [(b'host', b'gateway.example'),
                                                                    (b'cookie', b'modulinkr_s=test')]})
        with patch.object(web_service, 'IDENTITY', manager):
            await web_service.require_auth(request)
        pending = asyncio.Event()
        resume = asyncio.Event()

        async def next_line():
            pending.set()
            await resume.wait()
            return b'next journal line\n'

        proc = SimpleNamespace(stdout=SimpleNamespace(readline=next_line),
                               terminate=Mock(), wait=AsyncMock())
        with patch.object(request, 'is_disconnected', AsyncMock(return_value=False)), \
             patch.object(debugapi.asyncio, 'create_subprocess_exec', AsyncMock(return_value=proc)):
            stream = debugapi._journal_stream(request)
            resume.set()
            self.assertEqual(await anext(stream), 'data: next journal line\n\n')
            pending.clear()
            resume.clear()
            next_update = asyncio.create_task(anext(stream))
            await asyncio.wait_for(pending.wait(), 2)
            item.access = {**allow, 'permissions': []}
            resume.set()
            with self.assertRaises(StopAsyncIteration):
                await asyncio.wait_for(next_update, 2)
        proc.terminate.assert_called_once()
        proc.wait.assert_awaited_once()

    def test_keycloak_recovery_and_logout_do_not_log_request_urls(self):
        recovery_value, logout_value = 'synthetic-recovery-token', 'synthetic-logout-token'
        seen = []

        def reply(request):
            seen.append(request.url.path)
            if request.url.path.endswith('/action-token'):
                self.assertEqual(request.url.params['key'], recovery_value)
                return httpx.Response(200)
            self.assertEqual(request.url.params['id_token_hint'], logout_value)
            target = request.url.params['post_logout_redirect_uri'] + '?state=' + request.url.params['state']
            return httpx.Response(302, headers={'location': target})

        adapter = GatewayAdapter('https://identity.example/realms/modulinkr', 'gateway',
                                 'test-only', 'https://gateway.example/auth/callback',
                                 transport=httpx.MockTransport(reply))
        self.addCleanup(adapter.close)
        with self.assertNoLogs(level=logging.INFO), patch.object(adapter, 'consume', lambda response: response):
            self.assertEqual(adapter.start_recovery(recovery_value).status_code, 200)
            adapter.tokens = {'id_token': logout_value}
            self.assertTrue(adapter.logout())
        self.assertEqual(len(seen), 2)
