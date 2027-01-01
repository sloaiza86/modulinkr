"""La API de red no expone credenciales ni ejecuta operaciones distintas."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

spec = importlib.util.spec_from_file_location('tested_network_api', Path(__file__).resolve().parents[1]/'networkapi.py')
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


class NetworkApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        helper = Path(self.directory.name)/'helper.py'
        helper.touch()
        change = patch.object(api, 'HELPER', helper)
        change.start()
        self.addCleanup(change.stop)
        app = FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)

    def test_container_never_invokes_native_network_or_time_helper(self):
        with patch.dict(api.os.environ, MODULINKR_INSTALLATION_PLATFORM='container'), patch.object(api, 'helper') as run:
            for path in ('/estado', '/ntp'):
                self.assertEqual(self.client.get('/api/conexiones/red' + path).status_code, 409)
            self.assertEqual(self.client.post('/api/conexiones/red/ntp', json={}).status_code, 409)
            run.assert_not_called()

    def test_wireless_scan_is_native_only_and_connection_uses_the_change_controller(self):
        import wifiapi
        app = FastAPI()
        app.include_router(wifiapi.router)
        client = TestClient(app)
        with patch.dict(api.os.environ, MODULINKR_INSTALLATION_PLATFORM='container'), \
                patch.object(wifiapi, '_wireless_status', return_value={}) as status, \
                patch.object(wifiapi.subprocess, 'run') as command:
            for path in ('/estado', '/escanear'):
                self.assertEqual(client.get('/api/wifi' + path).status_code, 409)
            self.assertEqual(client.post('/api/wifi/conectar', json={}).status_code, 404)
            status.assert_not_called()
            command.assert_not_called()

    def test_native_time_settings_use_dedicated_operations(self):
        with patch.object(api, 'helper', return_value={'synchronized': False}) as run:
            path = '/api/conexiones/red/ntp'
            self.assertFalse(self.client.get(path).json()['synchronized'])
            run.assert_called_once_with('time-status')
            self.assertEqual(self.client.post(path, json={'server':'time.example.org'}).status_code, 200)
            run.assert_called_with('time-save', {'server':'time.example.org'})

    def test_credentials_only_travel_in_standard_input(self):
        password = ''.join(chr(65+i) for i in range(12))
        response = SimpleNamespace(returncode=0, stdout=json.dumps(dict(ok=True, data=dict(id='operation', state='prepared'))), stderr='')
        with patch.object(api.subprocess, 'run', return_value=response) as run:
            result = self.client.post('/api/conexiones/red/preparar', json=dict(interface='wlan0', password=password))
        self.assertEqual(result.status_code, 200)
        args, options = run.call_args
        self.assertNotIn(password, ' '.join(args[0]))
        self.assertEqual(args[0][-1], 'prepare')
        self.assertIn('-I', args[0])
        self.assertEqual(json.loads(options['input'])['password'], password)
        self.assertNotIn(password, result.text)

    def test_unknown_action_cannot_reach_the_privileged_helper(self):
        with patch.object(api.subprocess, 'run') as run:
            response = self.client.post('/api/conexiones/red/shell', json={})
        self.assertEqual(response.status_code, 404)
        run.assert_not_called()

    def test_invalid_input_retains_its_field_and_does_not_report_success(self):
        response = SimpleNamespace(returncode=1, stdout=json.dumps(dict(ok=False, code='invalid', field='gateway', error='La puerta de enlace no es válida.')), stderr='')
        with patch.object(api.subprocess, 'run', return_value=response):
            result = self.client.post('/api/conexiones/red/preparar', json={})
        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.json(), {'code': 'invalid', 'field': 'gateway',
                                         'error': {'code': 'network_operation_failed'}})

    def test_profile_and_runtime_failures_have_stable_localization_codes(self):
        for payload, status in (
            (dict(code='invalid', field='gateway', error={'code': 'network_gateway_subnet'}), 400),
            (dict(code='network', error={'code': 'network_confirmation_expired'}), 409),
        ):
            with self.subTest(status=status):
                reply = SimpleNamespace(returncode=1, stdout=json.dumps(dict(ok=False, **payload)), stderr='')
                with patch.object(api.subprocess, 'run', return_value=reply):
                    result = self.client.post('/api/conexiones/red/preparar', json={})
                self.assertEqual((result.status_code, result.json()), (status, payload))

    def test_rejects_non_codes_and_arbitrary_fields(self):
        for code in ['not a code', 'network_private diagnostic', 'network_' + 'a' * 65, None, {}]:
            reply = SimpleNamespace(returncode=1, stdout=json.dumps(dict(
                ok=False, code='invalid', field='private diagnostic', error=dict(code=code))), stderr='')
            with patch.object(api.subprocess, 'run', return_value=reply):
                result = self.client.post('/api/conexiones/red/preparar', json={})
            self.assertEqual(result.json(), {'code': 'invalid', 'error': {'code': 'network_operation_failed'}})

    def test_missing_helper_and_invalid_json_are_distinguished(self):
        with patch.object(api, 'HELPER', Path(self.directory.name)/'absent'):
            result = self.client.get('/api/conexiones/red')
        self.assertEqual((result.status_code, result.json()['error']['code']), (503, 'network_helper_missing'))
        result = self.client.post('/api/conexiones/red/preparar', content=b'[')
        self.assertEqual((result.status_code, result.json()['error']['code']), (400, 'network_profile_invalid'))

    def test_unstructured_error_output_is_never_returned(self):
        response = SimpleNamespace(returncode=1, stdout='not JSON', stderr='private diagnostic data')
        with patch.object(api.subprocess, 'run', return_value=response):
            result = self.client.get('/api/conexiones/red')
        self.assertEqual(result.status_code, 503)
        self.assertNotIn(response.stderr, result.text)

    def test_oversized_body_does_not_reach_the_helper(self):
        with patch.object(api.subprocess, 'run') as run:
            response = self.client.post('/api/conexiones/red/preparar', content='x'*65537)
        self.assertEqual(response.status_code, 400)
        run.assert_not_called()
