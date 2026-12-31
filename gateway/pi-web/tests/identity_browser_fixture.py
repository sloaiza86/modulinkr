"""Revisión local de formularios con datos sintéticos; no autentica cuentas reales."""
import base64
from io import BytesIO
from pathlib import Path
import secrets
import sys
from urllib.parse import urlencode

import qrcode
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gui_v2_browser_fixture as fixture
fixture.request_log = Path(fixture.control_directory.name) / 'requests.log'
fixture.scenario = Path(fixture.control_directory.name) / 'scenario'
from test_identity_session import SyntheticAdapter


class FormAdapter(SyntheticAdapter):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')
        image = qrcode.make('otpauth://totp/ModuLinkr:sample?' + urlencode({'secret': self.secret, 'issuer': 'ModuLinkr'}))
        data = BytesIO()
        image.save(data, format='PNG')
        self.qr = base64.b64encode(data.getvalue()).decode()
        self.codes = ['sample-' + str(index).zfill(4) for index in range(1, 13)]

    def submit(self, fields):
        step = self.step
        if step == 'credentials':
            self.step = 'update_password' if fields.get('username') == 'new' else 'otp'
        elif step == 'update_password':
            self.step = 'configure_totp'
        elif step == 'configure_totp':
            self.step = 'configure_recovery_codes'
        elif step == 'otp' and fields.get('try_another_way'):
            self.step = 'select_factor'
        elif step == 'select_factor':
            self.step = 'recovery_code' if fields.get('factor') == 'recovery' else 'otp'
        else:
            super().submit(fields)

    def public_state(self):
        state = super().public_state()
        if self.step == 'configure_totp':
            state.update(totp_qr=self.qr, totp_secret_encoded=self.secret)
        if self.step == 'configure_recovery_codes':
            state['recovery_codes'] = self.codes
        if self.step == 'otp':
            state['can_select_factor'] = True
        if self.step == 'select_factor':
            state['factors'] = [{'id': 'recovery', 'label': 'recovery'}, {'id': 'otp', 'label': 'otp'}]
        return state


# Este transporte HTTP solo presenta respuestas sintéticas. La API y las cookies
# de producción se comprueban aparte con HTTPS en test_identity_session.py.
from fastapi.responses import JSONResponse
flows = {}
fixture.web_service.app.dependency_overrides[fixture.web_service.require_auth] = lambda: None


async def session_ok(sid):
    return sid in flows and flows[sid].tokens is not None


fixture.web_service._session_ok = session_ok


@fixture.app.middleware('http')
async def access_fixture(request, call_next):
    if not request.url.path.startswith('/auth/'):
        return await call_next(request)
    sid = request.cookies.get('modulinkr_s')
    if sid not in flows:
        sid = secrets.token_urlsafe(32)
        flows[sid] = FormAdapter()
    adapter = flows[sid]
    if request.url.path in ('/auth/start', '/auth/step'):
        fields = (await request.json()).get('fields', {})
        if request.url.path.endswith('/start'):
            adapter = flows[sid] = FormAdapter()
        adapter.submit(fields)
    if request.url.path == '/auth/reset':
        adapter = flows[sid] = FormAdapter()
    if request.url.path == '/auth/logout':
        flows.pop(sid, None)
        result = JSONResponse({'logged_out': True, 'provider_logout_confirmed': True})
        result.delete_cookie('modulinkr_s')
        return result
    result = JSONResponse(dict(adapter.public_state(), csrf_token='synthetic-csrf'), headers={'Cache-Control': 'no-store'})
    result.set_cookie('modulinkr_s', sid, httponly=True, samesite='strict')
    return result


if __name__ == '__main__':
    try:
        uvicorn.run(fixture.app, host='127.0.0.1', port=58431, lifespan='off', access_log=False)
    finally:
        fixture.control_directory.cleanup()
