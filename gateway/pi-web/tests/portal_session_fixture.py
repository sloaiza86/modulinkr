"""Prueba local de la GUI y los servicios de sesión con un proveedor sintético."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from unittest.mock import AsyncMock, patch

import httpx
import uvicorn

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]
for setting in tuple(os.environ):
    if setting.startswith('MODULINKR_'):
        del os.environ[setting]
os.environ['MODULINKR_GUI_V2_DIST'] = str(WEB / 'frontend' / 'dist')

import web_service
import cloud_runtime
from cloud_client import CloudError
from identity_session import IdentitySettings, SessionManager
from keycloak_auth import AuthenticationError
from test_identity_session import SyntheticAdapter


class PortalProvider(SyntheticAdapter):
    """Solo sustituye el proveedor externo. No se conectan cuentas del banco."""

    recovery = False
    invalid = False

    def start_recovery(self, token):
        if token == 'invalid':
            raise AuthenticationError('identity_recovery_token_invalid')
        self.recovery = True
        self.interrupted = token == 'interrupted'
        self.step = 'expired' if token == 'expired' else 'confirm_action'

    def submit(self, fields):
        self.invalid = False
        if self.step == 'credentials':
            user = fields['username']
            if user == 'outage':
                raise httpx.ConnectError('offline')
            if user == 'rejected':
                self.invalid = True
                return
            self.authorized = user != 'denied'
            self.logout_result = user != 'pending'
            self.step = {'first': 'update_password', 'enrol': 'configure_totp'}.get(user, 'otp')
        elif self.step == 'configure_totp' and fields.get('totp') == '123456':
            self.step = 'configure_recovery_codes'
        elif self.step == 'configure_recovery_codes' and fields.get('confirm') is True:
            super().submit(fields)
        elif self.step == 'otp' and fields.get('try_another_way'):
            self.step = 'select_factor'
        elif self.step == 'select_factor':
            self.step = {'method-1': 'otp', 'method-2': 'recovery_code'}[fields['factor']]
        elif self.step == 'confirm_action' and fields.get('confirm'):
            if self.interrupted:
                raise CloudError('identity_provider_unavailable', 503)
            self.step = 'update_password'
        elif self.step == 'update_password' and fields.get('password-new') == fields.get('password-confirm'):
            self.step = 'recovery_complete' if self.recovery else 'otp'
        elif ((self.step == 'otp' and fields.get('otp') == '123456') or
              (self.step == 'recovery_code' and fields.get('recovery_code') == 'sample')):
            super().submit(fields)
        else:
            self.invalid = True

    def public_state(self):
        state = super().public_state()
        if self.recovery:
            state['purpose'] = 'password_reset'
        if self.invalid:
            state['errors'] = [{'field': self.step, 'code': 'invalid'}]
        if self.step == 'otp':
            state['can_select_factor'] = True
        if self.step == 'select_factor':
            state['factors'] = [{'id': 'method-1', 'label': 'OTP'},
                                {'id': 'method-2', 'label': 'Recovery authentication code'}]
        if self.step == 'configure_totp':
            qr = Path(__file__).with_name('fixtures') / 'totp-qr.base64'
            state.update(totp_qr=qr.read_text(encoding='ascii').strip(), totp_secret_encoded='SAMPLE')
        if self.step == 'configure_recovery_codes':
            state['recovery_codes'] = [f'sample-{i}' for i in range(12)]
        return state


def mail_service(method, path, *, body=None):
    if (method, path) == ('GET', 'identity/recovery-policy/gateway'):
        return {'emailDelivery': 'available'}
    if (method, path) == ('POST', 'identity/recovery') and body['clientId'] == 'gateway':
        if body['email'] == 'unavailable@example.invalid':
            raise CloudError('mail_unavailable', 503)
        return {'accepted': True}
    raise AssertionError('Unexpected external request')


def serve(port):
    origin = f'https://127.0.0.1:{port}'
    settings = IdentitySettings('https://identity.invalid/realms/modulinkr', 'gateway',
                                secrets.token_urlsafe(32), origin)
    with tempfile.TemporaryDirectory(prefix='modulinkr-portal-') as directory, ExitStack() as stack:
        root = Path(directory)
        key, cert = root / 'key.pem', root / 'cert.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=127.0.0.1', '-keyout', str(key), '-out', str(cert)],
                       check=True, stderr=subprocess.PIPE)
        manager = SessionManager(settings, PortalProvider)
        stack.callback(manager.close)
        stack.enter_context(patch.object(web_service, 'IDENTITY', manager))
        stack.enter_context(patch.object(web_service.netstatus, 'DB_PATH', str(root / 'buffer.db')))
        stack.enter_context(patch.object(web_service.settingsapi, 'load_settings', return_value={'locale': 'es'}))
        stack.enter_context(patch.object(web_service.wifi_recovery_api, 'hotspot_status', AsyncMock(return_value=False)))
        stack.enter_context(patch.object(cloud_runtime, 'request', mail_service))
        uvicorn.run(web_service.app, host='127.0.0.1', port=port, lifespan='off', access_log=False,
                    ssl_certfile=str(cert), ssl_keyfile=str(key))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('port', type=int)
    serve(parser.parse_args().port)
