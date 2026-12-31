"""El resumen del monitor se recupera aunque la base de datos no acepte conexiones."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from api import operation_routes as routes


class MonitorAvailabilityTests(unittest.TestCase):
    def test_db_failure_uses_only_a_recent_local_measurement_without_private_data(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / 'summary.json'
        summary = {'services': {'database': 'down', 'api': 'up'}, 'server_availability': {'measured_at': 100},
                   'consumer': {'last_saved': 12}}
        path.write_text(json.dumps(summary))
        with patch.object(routes, 'Path', return_value=root), patch.object(routes, 'connection', side_effect=OSError()), \
                patch.object(routes.time, 'time', return_value=120) as clock:
            result = routes.system_status()
            self.assertTrue(result['connected'])
            self.assertFalse(result['current'])
            self.assertEqual(result['services']['database'], 'down')
            self.assertEqual(result['monitor_status'], 'current')
            self.assertIsNone(result['consumer'])
            clock.return_value = 200
            self.assertNotIn('server_availability', routes.system_status())
            clock.return_value = 121
            path.chmod(0o666)
            self.assertNotIn('services', routes.system_status())
