"""Reproduce el arranque por Ethernet sin instalar el servicio de recuperación Wi-Fi."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


class BacnetInstallerTests(unittest.TestCase):
    def test_wired_gateway_uses_its_own_network_modules(self):
        source = Path(__file__).resolve().parents[1] / 'install_bacnet.sh'
        checks, marker, _ = source.read_text().partition('verify_bacnet_library()')
        self.assertTrue(marker)
        with TemporaryDirectory() as work:
            root = Path(work)
            service = root / 'service'
            web = root / 'web'
            service.mkdir()
            (web / '.venv/bin').mkdir(parents=True)
            (web / '.venv/bin/python').touch(mode=0o755)
            (web / 'commandapi.py').touch()
            database = root / 'buffer.db'
            database.touch()
            for name in ('bacnet_service.py', 'bacnet_points.py', 'wifi_recovery.py'):
                (service / name).touch()
            # Solo se ejecutan las comprobaciones anteriores a la primera escritura.
            script = service / 'check.sh'
            checks = checks.replace('/usr/local/lib/modulinkr', str(root / 'no-hotspot'))
            script.write_text('id() { echo 0; }\n' + checks)
            command = ['bash', str(script), 'gateway', str(web), str(database)]
            result = subprocess.run(command, cwd=root, env={'PATH': os.defpath}, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            (service / 'wifi_recovery.py').unlink()
            self.assertNotEqual(subprocess.run(command, cwd=root, capture_output=True).returncode, 0)
