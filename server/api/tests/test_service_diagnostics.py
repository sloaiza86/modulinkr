"""Comprueba la duración, la autorización y el contenido del diagnóstico temporal."""
import os
import unittest
from unittest.mock import Mock, patch

import test_alarm_routes as fixtures


URL = '/api/v1/diagnostics/services'


class ServiceDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.AlarmRoutesTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.client = fixture.client
        self.headers = fixture.headers[fixtures.GATEWAY]
        self.directory = fixture.directory / 'diagnostics'
        self.directory.mkdir()
        self.enterContext(patch.dict(os.environ, MODULINKR_DIAGNOSTIC_DIRECTORY=str(self.directory)))

    def change(self, name, enabled, headers=None):
        return self.client.post(URL, headers=self.headers if headers is None else headers,
                                json=dict(service=name, enabled=enabled))

    def test_advanced_diagnostics_are_independent_of_gateway_settings(self):
        operator = self.headers | {'authorization':'Bearer fixture-operator'}
        store = self.client.app.state.user_management.store
        for decision,expected in [('allow',200),('deny',403)]:
            with store.connection(write=True) as conn:
                data = store.metadata(conn,'fixture-operator')
                store.save(conn,'fixture-operator',dict(data,overrides={'diagnostics.run':decision}))
            self.assertEqual(self.client.get(URL,headers=operator).status_code,expected)
            self.assertEqual(self.change('api', True, operator).status_code,expected)

    def test_requires_permission_and_restricts_services_and_inputs(self):
        self.assertEqual(self.client.get(URL).status_code, 401)
        operator = self.headers | {'authorization': 'Bearer ' + fixtures.RECIPIENT}
        self.assertEqual(self.client.get(URL, headers=operator).status_code, 403)
        self.assertEqual(self.change('api', True, operator).status_code, 403)
        self.assertEqual(self.change('unknown', True).status_code, 422)
        self.assertEqual(self.change('api', 1).status_code, 422)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_only_selected_services_emit_detail_until_expiry_or_early_stop(self):
        from consumer import service_diagnostics as detail
        with patch.object(detail, 'now', return_value=1900000000), self.assertLogs('modulinkr.api', 'DEBUG') as logs:
            for name in ('api', 'consumer', 'monitor', 'alarms'):
                result = self.change(name, True)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.headers['cache-control'], 'no-store')
                self.assertEqual(detail.expiry(name), 1900000900)
            self.assertEqual(self.change('consumer', False).status_code, 200)
            self.assertIsNone(detail.expiry('consumer'))
            self.assertEqual(detail.expiry('api'), 1900000900)
            self.client.get(URL + '?opaque=private-query', headers=self.headers)
            self.assertEqual(self.change('api', False).status_code, 200)
        self.assertIn('DEBUG:modulinkr.api.diagnostic:event=diagnostic.request', '\n'.join(logs.output))
        output = '\n'.join(logs.output)
        self.assertIn('event=diagnostic.changed', output)
        self.assertIn('actor=' + fixtures.ADMIN, output)
        self.assertIn('service=api enabled=False', output)
        self.assertIn('event=diagnostic.request', output)
        self.assertNotIn('private-query', output)
        self.assertNotIn('Bearer', output)
        self.assertNotIn(self.headers['x-modulinkr-proxy-key'], output)
        with patch.object(detail, 'now', return_value=1900000899):
            self.assertEqual(detail.expiry('monitor'), 1900000900)
            self.assertEqual(self.change('monitor', True).status_code, 200)
            self.assertEqual(detail.expiry('monitor'), 1900000900)
        for moment in (1899999999, 1900000900):
            with patch.object(detail, 'now', return_value=moment):
                result = self.client.get(URL, headers=self.headers)
                self.assertEqual(result.json(), dict(services=[dict(service=service, enabled=False, expires_at=None)
                    for service in ('api', 'consumer', 'monitor', 'alarms')]))

    def test_corrupt_or_unavailable_markers_do_not_activate_logs_or_block_regular_work(self):
        from consumer import service_diagnostics as detail
        (self.directory / 'api').write_text('invalid')
        self.assertIsNone(detail.expiry('api'))
        with patch.dict(os.environ, MODULINKR_DIAGNOSTIC_DIRECTORY=str(self.directory / 'absent')):
            self.assertEqual(self.change('api', True).status_code, 503)
            self.assertEqual(self.client.get('/api/v1/alarms/options', headers=self.headers).status_code, 200)

    def test_alarm_cycle_records_only_task_and_duration(self):
        from api import alarm_worker
        self.assertEqual(self.change('alarms', True).status_code, 200)
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with self.assertLogs(alarm_worker.LOG, 'DEBUG') as logs:
            alarm_worker.periodic(15, lambda _: 'private-rule', 'evaluation', stop)
        self.assertIn('event=diagnostic.alarm_cycle task=evaluation duration_ms=', logs.output[0])
        self.assertNotIn('private-rule', logs.output[0])

    def test_native_service_expiry_is_readable_outside_the_api_account(self):
        import stat
        from consumer import service_diagnostics as detail
        from api import install_native_update
        from pathlib import Path
        self.assertEqual(self.change('monitor', True).status_code, 200)
        marker = detail.marker('monitor')
        self.assertEqual(stat.S_IMODE(marker.stat().st_mode), 0o644)
        self.assertEqual(int(marker.read_text()), detail.expiry('monitor'))
        self.assertTrue({'api/diagnostic_routes.py', 'api/authentication.py', 'consumer/service_diagnostics.py',
                         'systemd/modulinkr-api.service'} <= install_native_update.TARGETS)
        server = Path(__file__).resolve().parents[2]
        self.assertIn('RuntimeDirectory=modulinkr-diagnostics', (server / 'api/systemd/modulinkr-api.service').read_text())
        self.assertIn('consumer/service_diagnostics.py', (server / 'install_api.sh').read_text())
