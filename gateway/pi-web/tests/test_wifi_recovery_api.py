"""Comprueba el límite entre el hotspot y la sesión habitual de V2."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB.parent / 'pi-service'))
sys.path.insert(0, str(WEB))

import web_service
import wifi_recovery_api as api

ORIGIN = 'https://10.42.0.1:8443'
CLIENT = ('10.42.0.22', 6550)


class WifiRecoveryApiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / 'index.html').write_text('V2 fixture')
        self.addCleanup(patch.stopall)
        patch.object(web_service.gui_v2, 'dist', return_value=root).start()
        patch.object(web_service, 'IDENTITY', None).start()
        patch.object(web_service.radioapi, 'firmware_update_active', return_value=False).start()
        patch.object(web_service.maintenanceapi, 'pending', return_value=False).start()
        self.control = patch.object(api, 'control', return_value={'allowed': True, 'state': 'idle'}).start()
        self.client = TestClient(web_service.app, base_url=ORIGIN, client=CLIENT, follow_redirects=False)

    def test_hotspot_opens_recovery_without_an_identity_session(self):
        for path in ('/', '/login'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers['location'], '/wifi-recovery')
        self.assertEqual(self.client.get('/wifi-recovery').text, 'V2 fixture')
        self.assertEqual(self.client.get('/v2/wifi-recovery').status_code, 404)
        self.assertEqual(self.client.get('/api/wifi-recovery').json(), {'state': 'idle'})
        for path in ('/api/wifi/estado', '/api/conexiones/red'):
            self.assertIn(self.client.get(path).status_code, (401, 503))

    def test_lan_or_unavailable_hotspot_does_not_open_recovery(self):
        self.control.return_value = {'allowed': False}
        self.assertEqual(self.client.get('/').headers['location'], '/login')
        self.assertEqual(self.client.get(api.PAGE).status_code, 404)
        self.assertEqual(self.client.get('/api/wifi-recovery').status_code, 404)
        response = self.client.post('/api/wifi-recovery', headers={'Origin': ORIGIN}, json={'ssid': 'Other', 'password': ''})
        self.assertEqual(response.status_code, 404)
        self.control.assert_called_with('provision_wifi', {'local': '10.42.0.1', 'peer': CLIENT[0], 'ssid': 'Other', 'password': ''})

    def test_cross_origin_proxy_and_extra_fields_are_rejected(self):
        body = {'ssid': 'Other', 'password': ''}
        for headers, value, expected in (
                ({'Origin': 'https://another.example'}, body, 403),
                ({'Origin': ORIGIN, 'Sec-Fetch-Site': 'cross-site'}, body, 403),
                ({'Origin': ORIGIN, 'X-Forwarded-For': CLIENT[0]}, body, 404),
                ({'Origin': ORIGIN}, {**body, 'interface': 'eth0'}, 400)):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.post('/api/wifi-recovery', headers=headers, json=value).status_code, expected)
        self.control.assert_not_called()

    def test_invalid_unicode_does_not_reach_the_socket(self):
        response = self.client.post('/api/wifi-recovery', headers={'Origin': ORIGIN, 'Content-Type': 'application/json'},
                                    content=b'{"ssid":"\\ud800","password":""}')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': 'invalid', 'field': 'ssid'})
        self.control.assert_not_called()

    def test_success_passes_socket_addresses_and_returns_only_status(self):
        self.control.return_value = {'allowed': True, 'state': 'connecting', 'password': 'fixture-only'}
        response = self.client.post('/api/wifi-recovery', headers={'Origin': ORIGIN}, json={'ssid': 'Other', 'password': 'fixture-only'})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {'state': 'connecting'})
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.control.assert_called_once_with('provision_wifi', {'local': '10.42.0.1', 'peer': CLIENT[0], 'ssid': 'Other', 'password': 'fixture-only'})


if __name__ == '__main__':
    unittest.main()
