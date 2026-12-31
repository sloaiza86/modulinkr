"""Comprueba la ayuda del instalador del Servidor sin cargar las bibliotecas de instalación."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class ServerInstallHelpTests(unittest.TestCase):
    def test_help_stops_before_loading_installation_code(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'install.sh'
            shutil.copyfile(Path(__file__).resolve().parents[2] / 'server/install.sh', script)
            for flag in ('--help', '-h'):
                with self.subTest(flag=flag):
                    result = subprocess.run(
                        ['bash', str(script), flag], cwd=directory, stdin=subprocess.DEVNULL,
                        capture_output=True, text=True, timeout=5, check=True,
                    )
                    self.assertEqual(result.stderr, '')
                    self.assertIn('sudo ./install.sh --components database', result.stdout)
                    self.assertTrue(result.stdout.rstrip().endswith(
                        'Componentes: broker | database | consumer | all'))
                    self.assertNotIn('set -euo', result.stdout)
                    self.assertNotIn('SERVER_DIR', result.stdout)
            self.assertEqual(list(Path(directory).iterdir()), [script])
