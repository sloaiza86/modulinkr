"""Comprueba el idioma de instalación con el router y el archivo reales."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import web_service
from identity_fixture import authenticate, manager


class SettingsApiTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / 'web-settings.json'
        self.identity = manager()
        self.addCleanup(self.identity.close)
        self.settings = web_service.settingsapi
        self.enterContext(patch.object(self.settings, 'SETTINGS_PATH', self.path))
        self.enterContext(patch.object(web_service, 'IDENTITY', self.identity))
        self.enterContext(patch.object(web_service.maintenanceapi, 'pending', return_value=False))
        self.origin = self.identity.settings.public_origin
        self.client = TestClient(web_service.app, base_url=self.origin, headers={'Origin': self.origin})
        self.addCleanup(self.client.close)

    def test_canonical_locales_and_timezone_round_trip_in_the_same_file(self):
        self.client.cookies.set(web_service.COOKIE, authenticate(self.identity))
        endpoint = '/api/ajustes'
        self.assertEqual(self.client.get(endpoint).json(), {'locale': 'es', 'timezone': 'auto'})
        self.settings.set_section('mqtt_shadow', {'host': 'mqtt.example.invalid'})
        self.client.post(endpoint, json={'timezone': 'Europe/Madrid'}).raise_for_status()
        for locale in ['en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes', 'es']:
            with self.subTest(locale=locale):
                expected = {'locale': locale, 'timezone': 'Europe/Madrid'}
                self.assertEqual(self.client.post(endpoint, json={'locale': locale}).json(),
                                 {'ok': True, **expected})
                self.assertEqual(self.client.get(endpoint).json(), expected)
                self.assertEqual(json.loads(self.path.read_bytes()),
                                 {**expected, 'mqtt_shadow': {'host': 'mqtt.example.invalid'}})
        for invalid in ['fr', 'ES', 'es\nOLED bad', ' ca', None, {}, []]:
            with self.subTest(invalid=invalid):
                previous = self.path.read_bytes()
                response = self.client.post(endpoint, json={'locale': invalid, 'timezone': 'auto'})
                self.assertEqual((response.status_code, response.json()), (400, {'error': 'locale_invalid'}))
                self.assertEqual(self.path.read_bytes(), previous)
        self.path.write_text('{"locale":"bad","timezone":"Europe/Madrid"}', encoding='utf-8')
        self.assertEqual(self.client.get(endpoint).json(), {'locale': 'es', 'timezone': 'Europe/Madrid'})

    def test_name_is_an_installation_setting_and_does_not_change_other_sections(self):
        self.client.cookies.set(web_service.COOKIE, authenticate(self.identity))
        self.settings.set_section('mqtt_shadow', {'host': 'mqtt.example.invalid'})
        with patch.dict('os.environ', MODULINKR_GATEWAY_NAME='Inicial'):
            self.assertEqual(self.settings.gateway_name(), 'Inicial')
            response = self.client.post('/api/ajustes', json={'gateway_name': '  Río Norte  '})
            self.assertEqual(response.json()['gateway_name'], 'Río Norte')
            self.client.post('/api/ajustes', json={'locale': 'eu'}).raise_for_status()
            for value in (None, '', '  ', 'a' * 81, 'a\nb', 'a\u202eb', 123):
                self.assertEqual(self.client.post('/api/ajustes', json={'gateway_name': value}).status_code, 400)
            self.assertEqual(self.settings.gateway_name(), 'Río Norte')
            self.assertEqual(self.settings.get_section('mqtt_shadow'), {'host': 'mqtt.example.invalid'})
            self.assertEqual(self.client.get('/api/ajustes').json()['locale'], 'eu')

    def test_existing_settings_permissions_still_apply(self):
        self.identity.authorization_loader = lambda item: {
            'canManage': False, 'permissions': ['readings.view'],
            'policy': {'idleMinutes': 30, 'maximumHours': 8},
        }
        self.client.cookies.set(web_service.COOKIE, authenticate(self.identity))
        endpoint = '/api/ajustes'
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.assertEqual(self.client.post(endpoint, json={'locale': 'gl'}).status_code, 403)
        self.assertEqual(self.client.post(endpoint, json={'gateway_name': 'Sur'}).status_code, 403)
        self.assertFalse(self.path.exists())
