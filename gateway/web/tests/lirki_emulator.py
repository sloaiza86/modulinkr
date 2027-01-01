"""Simulador local de Lirki con sesiones privadas y equipos ficticios."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parents[1] / 'server')]

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.concurrency import run_in_threadpool
from gui_v2_workspace_fixture import create_handler
from lirki_fixture import DemoGateway, simulated_response
from lirki_management_fixture import attach_management
import assistant_api as ai
import lirki_api as chat
from lirki_store import Conversations
from user_permissions import authorize

OWNER = 'local-emulator'


def workspace_services(app, gateway, directory, admin, permissions):
    # La página y las consultas internas de Lirki comparten la misma simulación, sin abrir otra conexión.
    workspace = create_handler(str(WEB/'frontend/dist'), str(directory/'scenario'), True, True,
                               review_backups=gateway.review_backups)
    app.state.workspace_handler = workspace

    class LocalRequest(workspace):
        def __init__(self, path, headers, raw):
            self.path = path
            self.headers = headers
            self.rfile = BytesIO(raw)

        def reply(self, value, status=200, content_type='application/json'):
            return JSONResponse(value, status_code=status)

        def send_error(self, code, *args, **kwargs):
            raise HTTPException(code)

    async def dispatch(request: Request):
        path = request.url.path
        authorize(request.method, path, dict(canManage=admin, permissions=permissions))
        if request.method == 'POST' and request.headers.get('x-modulinkr-csrf') != 'workspace-fixture':
            raise HTTPException(403, 'identity_csrf_invalid')
        call = LocalRequest(path, request.headers, await request.body())
        return await run_in_threadpool(call.do_GET if request.method == 'GET' else call.do_POST)

    for path in ('/api/updates', '/api/integrations/{service}', '/api/integrations/mcp/directory',
                 '/api/bacnet', '/api/radio/estado', '/api/mqtt/estado', '/api/cloud/connection',
                 '/api/conexiones/proxy', '/api/ajustes', '/api/config/lora/firmware/difusion'):
        app.add_api_route(path, dispatch, methods=['GET'])
    for path in ('/api/updates/check', '/api/updates/prepare/{component}', '/api/updates/install/{component}',
                 '/api/integrations/{service}/settings', '/api/integrations/{service}/clients',
                 '/api/integrations/{service}/clients/{client}/revoke', '/api/bacnet', '/api/radio/puerto',
                 '/api/mqtt/probar', '/api/mqtt/guardar', '/api/cloud/connection', '/api/cloud/connection/test',
                 '/api/conexiones/proxy', '/api/conexiones/proxy/test', '/api/ajustes'):
        app.add_api_route(path, dispatch, methods=['POST'])


def application(gateway, access, directory, origin, admin=True, permissions=None):
    app = FastAPI()
    app.state.conversations = Conversations(directory / 'lirki.sqlite3')
    app.state.lirki_gateway = gateway
    if permissions is None:
        permissions = {'readings.view', 'nodes.configure', 'controls.write'} if admin else {'readings.view'}
    app.state.simulator_admin = admin
    app.state.simulator_permissions = permissions

    def identity(request: Request):
        authorize(request.method, request.url.path, dict(permissions=permissions))
        request.state.identity_subject = access.owner[0]
        request.state.identity_can_manage = admin
        request.state.ai_access = access
        request.state.ai_can_configure = False
        request.state.identity_origin = origin
        request.state.ai_permissions = permissions
        request.state.ai_recheck = lambda: ai.personal(request)
        request.state.ai_alarms = gateway.alarms
        if (request.url.path in ('/api/ai/chat/decision', '/api/ai/chat/prepare', '/api/ai/chat/execute', '/api/ai/chat/equipment')
                and request.headers.get('x-modulinkr-csrf') != 'workspace-fixture'):
            raise HTTPException(403, 'identity_csrf_invalid')
    attach_management(app, gateway, directory, access.owner[0], admin)
    workspace_services(app, gateway, directory, admin, permissions)
    for router in (ai.router, chat.router):
        app.include_router(router, dependencies=[Depends(identity)])
    return app


def handler_for(client, gateway, origin):
    parent = client.app.state.workspace_handler
    class Handler(parent):
        def allowed_host(self):
            if self.headers.get_all('Host') == [urlsplit(origin).netloc]:
                return True
            self.send_error(403)
            return False

        def end_headers(self):
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('X-Content-Type-Options', 'nosniff')
            super().end_headers()

        def dispatch(self):
            if not self.allowed_host():
                return True
            path = urlsplit(self.path).path
            if not path.startswith(('/api/ai/', '/api/alarms', '/api/smtp')):
                if (not client.app.state.simulator_admin and path.startswith('/api/')
                        and not (self.command == 'GET' and path in ('/api/identity/me', '/api/test/usb-runtime.js'))):
                    try:
                        authorize(self.command, path, dict(permissions=client.app.state.simulator_permissions))
                    except HTTPException as error:
                        self.reply({'detail': error.detail}, error.status_code)
                        return True
                return False
            if (self.headers.get('Origin') not in (origin, None) or
                    self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin') or
                    (self.command != 'GET' and self.headers.get_all('Origin') != [origin])):
                self.reply({'detail': 'local_session_required'}, 403)
                return True
            length = self.headers.get('Content-Length', '0')
            if not length.isdecimal() or len(length) > 8 or int(length) > 14 * 1024 * 1024:
                self.send_error(413)
                return True
            headers = {k: self.headers[k] for k in ('Content-Type', 'X-Modulinkr-Command', 'X-Modulinkr-CSRF')
                       if k in self.headers}
            result = client.request(self.command, self.path, content=self.rfile.read(int(length)), headers=headers)
            self.send_response(result.status_code)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(result.content)))
            self.end_headers()
            self.wfile.write(result.content)
            return True

        def do_GET(self):
            if self.dispatch():
                return
            url = urlsplit(self.path)
            if not client.app.state.simulator_admin and url.path == '/api/identity/me':
                return self.reply(dict(revision=1, actorId=OWNER, canManage=False,
                                       permissions=sorted(client.app.state.simulator_permissions),
                                       accounts=[], profiles=[], policy={}))
            if url.path == '/api/red/resumen':
                return self.reply(gateway.snapshot())
            if url.path == '/api/datos/nodos':
                return self.reply(gateway.channels())
            if url.path == '/api/comandos/nodos/7':
                return self.reply(gateway.control(7))
            if url.path == '/api/datos/series':
                return self.reply(gateway.data.readings_response(url.path, parse_qs(url.query), time.time()))
            super().do_GET()

        def do_POST(self):
            if not self.dispatch():
                super().do_POST()
    return Handler


class Simulator(ThreadingHTTPServer):
    request_queue_size = 128

    def handle_error(self, request, client_address):
        print('Local request interrupted', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=58644)
    parser.add_argument('--reader', action='store_true')
    parser.add_argument('--stale', action='store_true')
    parser.add_argument('--without-mail', action='store_true')
    parser.add_argument('--without-backup-source', action='store_true')
    parser.add_argument('--outcome', choices=['verified', 'unconfirmed', 'rejected', 'unverified'], default='verified')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('invalid_simulator_options')
    origin = 'http://127.0.0.1:' + str(args.port)
    os.environ['MODULINKR_AI_ALLOW_INSECURE_DEV'] = '1'
    if not (WEB/'frontend/dist/index.html').is_file():
        raise FileNotFoundError('frontend_build_required')
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        ai._store = ai.Sessions(root/'catalog.sqlite3')
        ai.provider = ai.Provider()
        gateway = DemoGateway()
        gateway.stale = args.stale
        gateway.result = args.outcome
        chat.agent.transport.post_responses = simulated_response
        ai.provider.state.update(dict(provider='openai', model='fixture', base_url='https://api.openai.com/v1'), 'fixture')
        access = ai.AssistantAccess(OWNER, secrets.token_urlsafe(32))
        stack.callback(access.close)
        gateway.fixture_directory = root
        app = application(gateway, access, root, origin, not args.reader)
        gateway.needs_backup_access = args.without_backup_source
        if args.without_mail:
            gateway.smtp_state = 'unconfigured'
        client = stack.enter_context(TestClient(app, base_url=origin, raise_server_exceptions=False))
        handler = handler_for(client, gateway, origin)
        server = stack.enter_context(Simulator(('127.0.0.1', args.port), handler))
        print('Local simulator', origin, 'mode fixture', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
