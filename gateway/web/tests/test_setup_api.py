"""Pruebas del acceso local sin Keycloak y del estado compartido con la consola."""

from concurrent.futures import ThreadPoolExecutor
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import json
import struct
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

import setup_api
import setup_deployment
import setup_radio
import setup_state
import radio_firmware


ORIGIN = 'https://192.0.2.10'


class SetupAccessTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.now = 1000
        self.state = setup_state.SetupState(self.root, clock=lambda: self.now)
        self.identity = self.root / 'identity.json'
        environment = patch.dict('os.environ', {
            'MODULINKR_SETUP_DIRECTORY': str(self.root),
            'MODULINKR_SETUP_ORIGIN': ORIGIN,
            'MODULINKR_SETUP_PLATFORM': 'native',
            'MODULINKR_IDENTITY_CONFIG': str(self.identity),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.save_locale = patch('setup_api.settingsapi.save_installation_locale').start()
        self.addCleanup(patch.stopall)
        app = FastAPI()
        app.include_router(setup_api.router_for(lambda: self.identity.exists()))
        self.client = TestClient(app, base_url=ORIGIN)

    def test_setup_accepts_wired_and_wifi_without_cross_origin_unlock(self):
        wifi = 'https://192.0.2.20'
        body = {'code': self.state.issue(), 'locale': 'es'}
        with patch.dict('os.environ', {'MODULINKR_MANAGEMENT_IPV4': '192.0.2.10,192.0.2.20'}), \
                patch('setup_state.time.time', lambda: self.now), TestClient(self.client.app, base_url=wifi) as client:
            self.assertEqual(self.client.get('/api/setup').status_code, 200)
            self.assertEqual(client.get('/api/setup').status_code, 200)
            self.assertEqual(client.get('/api/setup', headers={'host': '192.0.2.55'}).status_code, 404)
            self.assertEqual(client.get('/api/setup', headers={'host': '192.0.2.20:8443'}).status_code, 404)
            for origin in (ORIGIN, 'https://192.0.2.55'):
                self.assertEqual(client.post('/api/setup/unlock', json=body, headers={'origin': origin}).status_code, 403)
            self.assertEqual(client.post('/api/setup/unlock', json=body, headers={'origin': wifi}).status_code, 200)

    def test_heltec_requires_a_local_check_and_one_confirmation_before_writing(self):
        path = '/api/setup/radio-preparation'
        headers = {'origin': ORIGIN}
        check = {'action': 'check', 'confirmation': None}
        self.assertEqual(self.client.post(path, headers=headers, json=check).status_code, 401)
        image = self.root / 'lora-radio.bin'
        data = bytearray(0x10200)
        data[0] = data[0x10000] = 0xE9
        struct.pack_into('<HBBII', data, 0x8000, 0x50AA, 1, 2, 0x9000, 0x5000)
        struct.pack_into('<I', data, 0x10020, 0xABCD5432)
        data[0x100b0:0x100b6] = bytes.fromhex('010203040506')
        image.write_bytes(data + b'MLFW:1.0.0\x00')
        port = '/dev/modulinkr-radio'
        host = '/dev/ttyUSB0'
        version = '1.0.0+010203040506'
        release = Mock()
        silent = radio_firmware.RadioUpdateError('radio_boot_unconfirmed')
        with patch.dict('os.environ', {'MODULINKR_SETUP_PLATFORM': 'container', 'MODULINKR_SETUP_HOST_PORT': host}), \
                patch('setup_state.time.time', lambda: self.now), patch.object(setup_radio, 'IMAGE', image), \
                patch.object(radio_firmware, 'setup_device', return_value=[port]), \
                patch.object(radio_firmware, 'read_version', side_effect=[silent, silent, version]), \
                patch.object(radio_firmware, 'program') as program:
            self.assertEqual(self.client.post('/api/setup/unlock', headers=headers,
                                              json={'code': self.state.issue(), 'locale': 'es'}).status_code, 200)
            self.assertEqual(self.client.post(path, headers={'origin': 'https://other.example'}, json=check).status_code, 403)
            self.assertEqual(self.client.post(path, headers=headers, json={**check, 'port': host}).status_code, 400)
            self.assertEqual(self.client.post(path, headers=headers, json=check).json()['phase'], 'queued')
            setup_radio.process(self.state, port, release)
            proposal = self.client.get(path).json()
            self.assertEqual(proposal['phase'], 'install')
            self.assertEqual(proposal['port'], host)
            self.assertEqual(proposal['available'], version)
            self.assertNotIn('device', proposal)
            for action, confirmation in [('install', None), ('install', 'stale'), ('update', proposal['id'])]:
                self.assertEqual(self.client.post(path, headers=headers, json=dict(
                    action=action, confirmation=confirmation)).status_code, 409)
            program.assert_not_called()
            write = dict(action='install', confirmation=proposal['id'])
            self.assertEqual(self.client.post(path, headers=headers, json=write).json()['phase'], 'queued')
            setup_radio.process(self.state, port, release)
            setup_radio.process(self.state, port, release)
            self.assertEqual(self.client.get(path).json()['phase'], 'ready')
            self.assertEqual(self.client.post(path, headers=headers, json=write).status_code, 409)
            self.assertEqual(release.call_count, 2)
            program.assert_called_once()
            self.assertEqual(program.call_args.args[0], port)
            self.assertEqual([offset for offset, _ in program.call_args.args[1]], [0, 0xe000])

    def test_setup_does_not_repeat_an_interrupted_write_or_accept_a_stale_confirmation(self):
        token = self.state.redeem(self.state.issue(), 'es')
        release = Mock()
        def propose(image, port, job, report):
            report('install', port=port, available='1.0.0')

        with patch.object(radio_firmware, 'prepare_setup', side_effect=propose) as prepare:
            for attempt in range(2):
                check = setup_radio.request(self.state, token, 'check')
                setup_radio.process(self.state, '/dev/ttyUSB0', release)
                if attempt == 0:
                    self.now += 301
                    with self.assertRaisesRegex(setup_state.SetupError, 'setup_radio_retry'):
                        setup_radio.request(self.state, token, 'install', check['id'])
            setup_radio.request(self.state, token, 'install', check['id'])
            prepare.side_effect = lambda image, port, job, report: report('writing')
            setup_radio.process(self.state, '/dev/ttyUSB0', release)
            self.now += setup_radio.LIMITS['writing'] + 1
            restarted = setup_state.SetupState(self.root, clock=lambda: self.now)
            setup_radio.process(restarted, '/dev/ttyUSB0', release)
            self.assertEqual(prepare.call_count, 3)
            self.assertEqual(setup_radio.request(restarted, token)['phase'], 'failed')
            self.assertEqual(setup_radio.request(restarted, token, 'check')['phase'], 'queued')

    def test_radio_setup_requires_local_access_hardware_and_confirmed_receiver(self):
        body = dict(region='CN470', band='LF', frequency_hz=490000000, sf=7, bw_khz=125,
                    network_id=1, max_ttl=4, tx_power_dbm=10, confirmed=True)
        path = '/api/setup/radio'
        headers = {'origin': ORIGIN}
        self.assertEqual(self.client.post(path, headers=headers, json=body).status_code, 401)
        code = self.state.issue()
        with patch('setup_state.time.time', lambda: self.now), \
                patch('setup_deployment.netstatus.radio_present', return_value=True) as present, \
                patch('setup_deployment.cloud_identity.local_uid', return_value='0123456789ab'), \
                patch('setup_deployment.radio.commission_radio') as commission:
            self.assertEqual(self.client.post('/api/setup/unlock', headers=headers,
                                              json={'code': code, 'locale': 'es'}).status_code, 200)
            self.assertEqual(self.client.post(path, headers={'origin': 'https://other.example'}, json=body).status_code, 403)
            self.assertEqual(self.client.post(path, headers=headers, json=body).json()['detail'], 'setup_radio_retry')
            self.assertEqual(self.client.post(path+'-hardware', headers=headers,
                                              json={'band': 'LF', 'confirmed': True}).status_code, 409)
            self.assertEqual(self.client.post(path+'-preparation', headers=headers,
                                              json={'action': 'check', 'confirmation': None}).status_code, 200)
            with patch.object(radio_firmware, 'prepare_setup', side_effect=lambda *args: args[-1]('ready')):
                setup_radio.process(self.state, '/dev/ttyUSB0', Mock())
            for change in (dict(confirmed=1), dict(band='HF'), dict(frequency_hz=869525000),
                           dict(tx_power_dbm=23), dict(sf=True), dict(bw_khz=500, frequency_hz=470249999)):
                response = self.client.post(path, headers=headers, json={**body, **change})
                self.assertIn(response.status_code, (400, 409))
            self.assertEqual(self.client.post(path+'-hardware', headers=headers,
                                              json={'band': 'LF', 'confirmed': True}).json(), {'ok': True})
            hardware = self.root / 'radio-hardware.json'
            self.assertTrue(hardware.is_file())
            self.assertEqual(self.client.post(path+'-hardware', headers=headers,
                                              json={'band': 'HF', 'confirmed': False}).json()['detail'],
                             'setup_radio_confirmation_required')
            self.assertFalse(hardware.exists())
            self.assertEqual(self.client.post(path+'-hardware', headers=headers,
                                              json={'band': 'LF', 'confirmed': True}).json(), {'ok': True})
            present.return_value = False
            self.assertEqual(self.client.post(path, headers=headers, json=body).json()['detail'], 'setup_radio_required')
            self.assertFalse(hardware.exists())
            commission.assert_not_called()
            present.return_value = True
            self.assertEqual(self.client.post(path, headers=headers, json=body).json(), {'ok': True})
            self.assertTrue((self.root / 'radio-confirmed.json').is_file())
            self.assertEqual(commission.call_args.args[0], {k: v for k, v in body.items() if k != 'confirmed'})
            commission.side_effect = ValueError()
            self.assertEqual(self.client.post(path, headers=headers, json=body).json()['detail'], 'setup_radio_unconfirmed')
            self.assertFalse((self.root / 'radio-confirmed.json').exists())

    def test_https_exact_origin_and_session_cookie(self):
        code = self.state.issue()
        with TestClient(self.client.app, base_url=ORIGIN.replace('https:', 'http:')) as http:
            self.assertEqual(http.get('/api/setup').status_code, 404)
        body = {'code': code, 'locale': 'oc-aranes'}
        foreign = self.client.post('/api/setup/unlock', json=body, headers={'origin': 'https://other.test'})
        self.assertEqual(foreign.status_code, 403)
        with patch('setup_state.time.time', lambda: self.now):
            self.assertEqual(self.client.get('/api/setup').json(), {'platform': 'native', 'locale': None})
            response = self.client.post('/api/setup/unlock', json=body, headers={'origin': ORIGIN})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(code, response.text)
            cookie = response.headers['set-cookie'].lower()
            for attribute in ('httponly', 'secure', 'samesite=strict', 'path=/api/setup'):
                self.assertIn(attribute, cookie)
            self.save_locale.assert_called_once_with('oc-aranes')
            self.assertEqual(self.client.get('/api/setup').json()['locale'], 'oc-aranes')
            self.assertEqual(self.client.post('/api/setup/unlock', json=body, headers={'origin': ORIGIN}).status_code, 401)
            self.assertEqual(self.client.post('/api/setup/locale', json={'locale': 'eu'}, headers={'origin': ORIGIN}).status_code, 200)
            self.assertEqual(self.client.get('/api/setup').json()['locale'], 'eu')
        self.assertIsNone(self.state.display())
        self.identity.touch()
        self.assertEqual(self.client.get('/api/setup').status_code, 404)

    def test_setup_uses_only_the_configured_ipv4(self):
        self.assertEqual(setup_state.ipv4_https_origin('https://192.0.2.10:443'), 'https://192.0.2.10')
        for origin in ('https://gateway.local:8443', 'https://[2001:db8::1]:8443',
                       'https://0.0.0.0:8443', 'https://224.0.0.1:8443',
                       'https://192.0.2.10:0', 'https://192.0.2.10:8443/setup'):
            with self.subTest(origin=origin), patch.dict('os.environ', {'MODULINKR_SETUP_ORIGIN': origin}):
                self.assertIsNone(setup_state.configured())
                self.assertEqual(self.client.get('/api/setup').status_code, 404)

    def test_expiry_and_failed_attempts_require_a_local_code(self):
        code = self.state.issue()
        self.assertEqual(self.state.display(), (code, setup_state.CODE_LIFETIME))
        self.now += setup_state.CODE_LIFETIME
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_code_required'):
            self.state.redeem(code, 'es')
        code = self.state.issue()
        wrong = '00000000' if code != '00000000' else '00000001'
        for _ in range(setup_state.ATTEMPT_LIMIT):
            with self.assertRaisesRegex(setup_state.SetupError, 'setup_code_invalid'):
                self.state.redeem(wrong, 'es')
        self.assertIsNone(self.state.display())
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_code_required'):
            self.state.redeem(code, 'es')

    def test_startup_status_only_exposes_known_native_stages(self):
        marker = self.root / 'startup-failure'
        with patch('setup_api.STARTUP_FAILURE', marker):
            marker.write_text('communications\n')
            self.assertEqual(self.client.get('/api/setup').json()['startupFailure'], 'gateway_communications')
            self.assertIsNone(setup_api.startup_failure('container'))
            marker.write_text('private trace\n')
            self.assertNotIn('startupFailure', self.client.get('/api/setup').json())

    def test_one_code_has_one_winner_even_in_parallel(self):
        code = self.state.issue()

        def try_redeem(_):
            try:
                return self.state.redeem(code, 'ca-valencia')
            except setup_state.SetupError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(try_redeem, range(4)))
        self.assertEqual(results.count('setup_code_required'), 3)
        token = next(value for value in results if value != 'setup_code_required')
        self.assertEqual(self.state.session(token), 'ca-valencia')
        self.assertEqual(self.state.finish(token), 'ca-valencia')
        self.assertTrue(self.state.completed())
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_closed'):
            self.state.issue(renew=True)
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_session_required'):
            self.state.session(token)

    def test_storage_must_be_private_and_session_expires(self):
        code = self.state.issue()
        token = self.state.redeem(code, 'gl')
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_session_active'):
            self.state.issue()
        self.now += setup_state.SESSION_LIFETIME
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_session_required'):
            self.state.session(token)
        self.state.path.chmod(0o640)
        with self.assertRaisesRegex(setup_state.SetupError, 'setup_storage_unavailable'):
            self.state.issue(renew=True)

    def test_installer_key_only_exposes_the_public_half_to_an_unlocked_session(self):
        headers = {'origin': ORIGIN}
        with patch('setup_state.time.time', lambda: self.now):
            self.assertEqual(self.client.post('/api/setup/ssh-key', json={}, headers=headers).status_code, 401)
            code = self.state.issue()
            unlocked = self.client.post('/api/setup/unlock', json={'code': code, 'locale': 'es'}, headers=headers)
            self.assertEqual(unlocked.status_code, 200)
            self.assertEqual(self.client.post('/api/setup/ssh-key', json={}, headers={'origin': 'https://other.test'}).status_code, 403)
            issued = self.client.post('/api/setup/ssh-key', json={}, headers=headers)
            self.assertEqual(issued.status_code, 200)
            self.assertEqual(set(issued.json()), {'publicKey'})
            self.assertRegex(issued.json()['publicKey'], r'^ssh-ed25519 [A-Za-z0-9+/]+ modulinkr-install$')
            self.assertEqual(self.client.post('/api/setup/ssh-key', json={}, headers=headers).json(), issued.json())
            self.now += setup_state.SESSION_LIFETIME
            self.assertEqual(self.client.post('/api/setup/ssh-key', json={}, headers=headers).status_code, 401)

    def test_activation_distinguishes_future_identity_from_other_rejections_and_network_failure(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
        public.update(kid='test', alg='RS256')
        issuer = ORIGIN + '/realms/modulinkr'
        now = int(time.time())
        for changes, expected in (
            ({'iat': now + 60}, 'setup_identity_not_yet_valid'),
            ({'nbf': now + 60}, 'setup_identity_not_yet_valid'),
            ({'exp': now - 60}, 'setup_request_failed'),
            ({'aud': 'other'}, 'setup_request_failed'),
            ({'nonce': 'other'}, 'setup_request_failed'),
            (None, 'setup_server_unreachable'),
        ):
            with self.subTest(changes=changes):
                def provider(request):
                    if changes is None:
                        raise httpx.ConnectError('offline', request=request)
                    return httpx.Response(200, json={'keys': [public]})

                client = setup_deployment.GatewayAdapter(issuer, 'gateway', self.root.name, ORIGIN + '/auth/callback',
                                                         transport=httpx.MockTransport(provider))
                activation = setup_deployment.SetupActivation()
                activation.client = client
                activation.token = self.root.name
                activation.expires = time.monotonic() + 120
                claims = dict(iss=issuer, aud='gateway', sub='operator', nonce=client.nonce, iat=now, exp=now + 120)
                claims.update(changes or {})
                token = jwt.encode(claims, key, algorithm='RS256', headers={'kid': 'test'})
                tokens = dict(id_token=token, access_token=self.root.name, refresh_token=self.root.name)
                with patch.object(client, 'submit', side_effect=lambda _: client.accept_tokens(tokens, initial=True)):
                    with self.assertRaisesRegex(setup_state.SetupError, '^' + expected + '$'):
                        activation.advance(self.root.name, self.state, None, {}, start=False)
                self.assertIsNone(activation.client)
                self.assertIsNone(activation.token)
                self.assertIsNone(client.claims)
                self.assertIsNone(client.tokens)
                self.assertIsNone(activation.recovery_confirmation)

    def test_completion_requires_verified_activation(self):
        code = self.state.issue()
        headers = {'origin': ORIGIN}
        with patch('setup_state.time.time', lambda: self.now):
            self.assertEqual(self.client.get('/api/setup/activation').status_code, 401)
            self.assertEqual(self.client.post('/api/setup/unlock', headers=headers,
                                              json={'code': code, 'locale': 'es'}).status_code, 200)
            response = self.client.post('/api/setup/complete', headers=headers, json={})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail'], 'setup_activation_required')
            self.assertFalse(self.identity.exists())
            self.assertFalse(self.state.completed())

    def _activate(self, roles=('modulinkr-admin',), logged_out=True):
        self.deployment = setup_deployment.Deployment(self.root)
        setup_deployment._write(self.deployment.result, {'phase': 'ready', 'administrator': 'operator'})
        self.candidate = dict(issuer=ORIGIN + '/realms/modulinkr', client_id='gateway',
                              client_secret=self.root.name, public_origin=ORIGIN)
        setup_deployment._write(self.deployment.pending_identity, self.candidate)
        headers = {'origin': ORIGIN}
        with patch('setup_state.time.time', lambda: self.now), patch('setup_deployment.GatewayAdapter') as adapter:
            unlocked = self.client.post('/api/setup/unlock', headers=headers,
                                        json={'code': self.state.issue(renew=True), 'locale': 'gl'})
            self.assertEqual(unlocked.status_code, 200)
            self.original = self.client.cookies.get(setup_api.COOKIE)
            adapter.return_value.submit.side_effect = [{'step': 'otp'}, {'step': 'authenticated'}]
            adapter.return_value.claims = {'realm_access': {'roles': roles}}
            adapter.return_value.logout.return_value = logged_out
            credentials = {'fields': {'username': 'operator', 'password': self.root.name}}
            start = self.client.post('/api/setup/activation/start', headers=headers, json=credentials)
            self.assertEqual(start.json()['step'], 'otp')
            self.assertIsNone(self.state.welcome())
            path = '/api/setup/activation/step'
            result = self.client.post(path, headers=headers, json={'fields': {}})
            if result.status_code != 200:
                return result
            pending = result.json()
            self.assertEqual(pending['step'], 'gateway_recovery')
            self.assertTrue(pending['code'])
            self.assertEqual(result.headers['cache-control'], 'no-store')
            self.assertIsNone(self.state.welcome())
            self.assertNotIn('code', self.client.get('/api/setup/activation').json())
            self.assertEqual(self.client.post('/api/setup/complete', headers=headers, json={}).status_code, 409)
            fields = {'gatewayRecovery': pending['confirmation'], 'saved': False}
            self.assertEqual(self.client.post(path, headers=headers, json={'fields': fields}).status_code, 400)
            fields['saved'] = True
            return self.client.post(path, headers=headers, json={'fields': fields})

    def test_welcome_resumes_without_credentials_and_only_once_across_clients_and_restarts(self):
        with patch.object(setup_deployment.viewer, 'DIRECTORY', self.root):
            self.assertEqual(self._activate().json(), {'step': 'authenticated'})
            self.assertNotIn(setup_api.COOKIE, self.client.cookies)
            self.assertEqual(self.state.display_status(), (None, True))
            with self.assertRaisesRegex(setup_state.SetupError, 'setup_session_required'):
                self.state.session(self.original)
            self.now += setup_state.SESSION_LIFETIME * 4
            with self.assertRaisesRegex(setup_state.SetupError, 'setup_session_active'):
                self.state.issue(renew=True)
            self.deployment.gateway_tls.mkdir()
            (self.deployment.gateway_tls / 'issuer-root.pem').write_bytes(b'public')
            app = FastAPI()
            activated = []
            app.include_router(setup_api.router_for(lambda: self.identity.exists(), activated.append))
            headers = {'origin': ORIGIN}
            with TestClient(app, base_url=ORIGIN) as other:
                result = other.get('/api/setup')
                self.assertEqual(result.headers['cache-control'], 'no-store')
                self.assertEqual(result.json(), {'platform': 'native', 'locale': None, 'welcome': {
                    'locale': 'gl', 'gatewayAuthority': True}})
                self.assertEqual(other.get('/api/setup/gateway-authority').content, b'public')
                self.assertEqual(other.get('/api/setup/deployment').status_code, 401)
                self.assertEqual(other.get('/api/setup/activation').status_code, 401)
                self.assertEqual(other.post('/api/setup/ssh-key', headers=headers, json={}).status_code, 401)
                self.assertEqual(other.post('/api/setup/complete', json={}).status_code, 403)
                self.assertEqual(other.post('/api/setup/complete', headers=headers, json={'unexpected': 1}).status_code, 400)
                self.assertFalse(self.identity.exists())
                with patch('setup_deployment._activate_gateway_tls'):
                    response = other.post('/api/setup/complete', headers=headers, json={})
                self.assertEqual(response.json(), {'phase': 'ready', 'origin': ORIGIN})
                self.assertTrue(self.identity.is_file())
                self.assertEqual(len(activated), 1)
                self.assertTrue(self.state.completed())
                self.assertIsNone(self.state.welcome())
                self.assertEqual(other.post('/api/setup/complete', headers=headers, json={}).status_code, 404)
                self.assertEqual(self.client.get('/api/setup').status_code, 404)

    def test_only_the_verified_identity_can_be_activated(self):
        self.assertEqual(self._activate().status_code, 200)
        setup_deployment._write(self.deployment.pending_identity, {**self.candidate, 'client_id': 'another'})
        result = self.client.post('/api/setup/complete', headers={'origin': ORIGIN}, json={})
        self.assertEqual(result.json()['detail'], 'setup_activation_required')
        self.assertFalse(self.identity.exists())
        self.assertFalse(self.state.completed())

    def test_welcome_never_opens_for_non_admin_or_failed_sign_out(self):
        self.assertEqual(self._activate(roles=[]).status_code, 409)
        self.assertIsNone(self.state.welcome())
        self.assertEqual(self._activate(logged_out=False).status_code, 409)
        self.assertIsNone(self.state.welcome())

    def test_ssh_requires_the_local_session_and_a_verified_replacement(self):
        address = 'server.example.test'
        headers = {'origin': ORIGIN}
        code = self.state.issue()

        def host_key(value):
            key = b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + bytes([value]) * 32
            return (f'{address} ssh-ed25519 {b64encode(key).decode()}\n',
                    'SHA256:' + b64encode(sha256(key).digest()).decode().rstrip('='))

        def discover():
            return self.client.post('/api/setup/ssh-host', json={'address': address}, headers=headers)

        def trust(fingerprint, expected=None):
            return self.client.post('/api/setup/ssh-trust', headers=headers,
                                    json={'address': address, 'fingerprint': fingerprint, 'expected': expected})

        first_scan, first = host_key(1)
        replacement_scan, replacement = host_key(2)
        self.assertEqual(discover().status_code, 401)
        with patch('setup_state.time.time', lambda: self.now), \
                patch('setup_ssh.scan_host', return_value=first_scan) as scan, \
                patch('setup_api.scan_host', side_effect=scan):
            self.assertEqual(self.client.post('/api/setup/unlock', headers=headers,
                                              json={'code': code, 'locale': 'es'}).status_code, 200)
            self.assertEqual(discover().json()['trust'], 'new')
            self.assertEqual(trust(first, replacement).status_code, 409)
            self.assertEqual(trust(first).status_code, 200)
            self.assertEqual(discover().json()['trust'], 'known')
            scan.return_value = replacement_scan
            self.assertEqual(discover().json()['trust'], 'changed')
            self.assertEqual(trust(first, first).status_code, 409)
            self.assertEqual(trust(replacement).status_code, 409)
            self.assertEqual(trust(replacement, replacement).status_code, 200)
            self.assertEqual(discover().json()['trust'], 'known')


if __name__ == '__main__':
    unittest.main()
