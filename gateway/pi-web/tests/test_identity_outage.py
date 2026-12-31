"""Comprueba las rutas reales cuando se demora la validación de acceso."""
import asyncio
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import anyio
import httpx

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))

import web_service
from cloud_client import CloudError
from identity_session import IdentitySettings, SessionManager


class IdentityOutageTests(unittest.IsolatedAsyncioTestCase):
    async def exercise_outage(self, dependency):
        start, release = threading.Event(), threading.Event()
        clock_offset = 0
        calls = []
        unavailable = True
        revoked = False

        def clock():
            return time.monotonic() + clock_offset

        def fail_while_unavailable():
            if unavailable:
                calls.append(dependency)
                start.set()
                if not release.wait(6):
                    raise AssertionError('La comprobación pública no terminó a tiempo')
                if dependency == 'refresh':
                    raise httpx.ReadTimeout('outage fixture')
                raise CloudError('api_unavailable', 503)

        def refresh():
            if dependency == 'refresh':
                fail_while_unavailable()

        def access(_item):
            if dependency == 'access':
                fail_while_unavailable()
            if revoked:
                raise CloudError('access_revoked', 403)
            return {'policy': {'idleMinutes': 30, 'maximumHours': 8}, 'permissions': ['readings.view']}

        origin = 'https://gateway.example'
        settings = IdentitySettings('https://identity.example/realms/modulinkr', 'gateway', 'test-only', origin)
        manager = SessionManager(settings, clock=clock, authorization_loader=access)
        sid, item = manager.create()
        item.authenticated_at = clock()
        item.checked_at = clock() - (61 if dependency == 'refresh' else 0)
        item.adapter = SimpleNamespace(claims={'sub': 'operator', 'exp': time.time()+300}, refresh=refresh, close=lambda: None)
        item.adapter.claims['realm_access'] = {'roles': ['modulinkr-user']}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'index.html').write_text('ModuLinkr login fixture')
            (root / 'assets').mkdir()
            (root / 'assets' / 'app.js').write_text('void 0;')
            with patch.object(web_service, 'IDENTITY', manager), \
                    patch.object(web_service.gui_v2, 'dist', return_value=root), \
                    patch.object(web_service.netstatus, 'snapshot', return_value={'protected': True, 'state': {}}) as snapshot:
                limiter = anyio.to_thread.current_default_thread_limiter()
                original_tokens = limiter.total_tokens
                limiter.total_tokens = 4
                pending = []
                try:
                    transport = httpx.ASGITransport(app=web_service.app)
                    async with httpx.AsyncClient(transport=transport, base_url=origin) as public, \
                            httpx.AsyncClient(transport=transport, base_url=origin, cookies={'modulinkr_s': sid}) as protected:
                        pending = [asyncio.create_task(protected.get('/api/red/resumen')) for _ in range(10)]
                        self.assertTrue(await asyncio.to_thread(start.wait, 3))
                        login, script = await asyncio.wait_for(asyncio.gather(
                            public.get('/login'), public.get('/assets/app.js')), 3)
                        self.assertEqual([login.status_code, script.status_code], [200, 200])
                        self.assertEqual(calls, [dependency])
                        release.set()
                        failed = await asyncio.gather(*pending)
                        self.assertEqual([response.status_code for response in failed], [503] * 10)
                        self.assertEqual(calls, [dependency])
                        snapshot.assert_not_called()
                        unavailable = False
                        clock_offset = 2
                        recovered = await protected.get('/api/red/resumen')
                        self.assertEqual(recovered.status_code, 200)
                        self.assertTrue(recovered.json()['protected'])
                        self.assertEqual(recovered.json()['state']['gateway_name'], web_service.settingsapi.gateway_name())
                        revoked = True
                        denied = await protected.get('/api/red/resumen')
                        self.assertEqual(denied.status_code, 401)
                        snapshot.assert_called_once()
                finally:
                    release.set()
                    await asyncio.gather(*pending, return_exceptions=True)
                    limiter.total_tokens = original_tokens
                    manager.close()

    async def test_slow_permission_check_keeps_public_routes_available(self):
        await self.exercise_outage('access')

    async def test_slow_token_refresh_keeps_public_routes_available(self):
        await self.exercise_outage('refresh')
