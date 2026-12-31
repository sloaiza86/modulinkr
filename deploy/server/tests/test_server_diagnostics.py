"""Comprueba los directorios compartidos del diagnóstico de Servidor en Compose."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[3]
with patch.object(sys, 'path', [str(ROOT), str(ROOT / 'server'), str(ROOT / 'gateway/pi-service'), *sys.path]):
    from deploy.server import container_runtime as runtime


class ContainerDiagnosticsTests(unittest.TestCase):
    def test_only_api_writes_the_shared_deadlines_and_all_services_can_read_them(self):
        shared = runtime.STATE / 'diagnostics'
        for action in ('api', 'consumer', 'monitor', 'alarms'):
            with self.subTest(action=action), patch.dict(os.environ, clear=True), patch.object(os, 'umask'), \
                    patch.object(runtime, 'directory') as mkdir, patch.object(runtime, 'secret', return_value=''), \
                    patch.object(runtime.initial_admin, 'prepare') as prepare, \
                    patch.object(runtime, 'runtime', side_effect=SystemExit) as run, \
                    patch.object(runtime, 'serve_mqtt', side_effect=SystemExit) as mqtt:
                with self.assertRaises(SystemExit):
                    runtime.main(action)
                environment = mqtt.call_args.kwargs['environment'] if action == 'consumer' else run.call_args.args[2]
                self.assertEqual(environment['MODULINKR_DIAGNOSTIC_DIRECTORY'], str(shared))
                if action == 'api':
                    self.assertEqual(mkdir.call_args_list, [
                        call(runtime.initial_admin.RUNTIME.parent, mode=0o711),
                        call(shared, 'modulinkr-api', mode=0o755),
                    ])
                    prepare.assert_called_once_with()
                    self.assertEqual(environment['MODULINKR_USER_MANAGEMENT_CONFIG'], str(runtime.initial_admin.RUNTIME))
                    self.assertIn('--no-access-log', run.call_args.args[0])
                else:
                    prepare.assert_not_called()
                    self.assertNotIn('MODULINKR_USER_MANAGEMENT_CONFIG', environment)
                    self.assertNotIn(shared, [call.args[0] for call in mkdir.call_args_list])
