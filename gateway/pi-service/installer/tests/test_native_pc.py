"""Comprueba la selección de equipo y el instalador sin modificar el anfitrión."""

from hashlib import sha256
import io
from pathlib import Path
import tarfile
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/tests')]
import build_gateway_install as package
import release_packages
from viewer_fixture import write_viewer


class NativePcTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        source = (ROOT / 'deploy/gateway/install-native.sh').read_text()
        self.shell = source.rsplit('main "$@"', 1)[0]

    def invoke(self, function, *args):
        return subprocess.run(['/bin/bash', '-c', self.shell + '\n' + function + ' "$@"', 'test', *args],
                              text=True, capture_output=True)

    def test_platform_requires_matching_system_kernel_and_package_architecture(self):
        for system in ('ubuntu', 'debian'):
            for arch, kernel in (('amd64', 'x86_64'), ('arm64', 'aarch64')):
                result = self.invoke('check_platform', 'Linux', system, arch, kernel, '')
                self.assertEqual(result.returncode, 0, result.stderr)
        for args in (('Linux', 'debian', 'arm64', 'aarch64', 'Raspberry Pi 5'),
                     ('Linux', 'ubuntu', 'amd64', 'aarch64', ''), ('Linux', 'ubuntu', 'i386', 'i686', ''),
                     ('Linux', 'other', 'arm64', 'aarch64', ''), ('Darwin', 'debian', 'arm64', 'aarch64', '')):
            self.assertNotEqual(self.invoke('check_platform', *args).returncode, 0, args)

    def test_radio_requires_a_real_choice_and_prefers_the_stable_path(self):
        # Se simulan los dispositivos de caracteres en un árbol de prueba.
        self.shell = self.shell.replace('/dev/', str(self.root) + '/').replace('-c "', '-f "')
        self.assertNotEqual(self.invoke('select_radio', '').returncode, 0)
        first = self.root / 'ttyUSB0'
        first.touch()
        self.assertEqual(self.invoke('select_radio', '').stdout.strip(), str(first))
        stable = self.root / 'serial/by-id/usb-Heltec_123'
        stable.parent.mkdir(parents=True)
        stable.symlink_to(first)
        self.assertEqual(self.invoke('select_radio', '').stdout.strip(), str(stable))
        second = self.root / 'ttyACM1'
        second.touch()
        self.assertNotEqual(self.invoke('select_radio', '').returncode, 0)
        self.assertEqual(self.invoke('select_radio', str(second)).stdout.strip(), str(second))
        self.assertEqual(self.invoke('select_radio', str(stable)).stdout.strip(), str(stable))
        other = self.root / 'ttyS1'
        other.touch()
        stable.unlink()
        stable.symlink_to(other)
        for port in (other, stable, self.root / 'ttyUSB8', str(second) + '\nBAD=1'):
            self.assertNotEqual(self.invoke('select_radio', str(port)).returncode, 0)

    def test_code_is_not_printed_to_a_pipe(self):
        result = self.invoke('setup_code')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('terminal privada', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_package_includes_runtime_and_excludes_development_state(self):
        web = self.root / 'pi-web'
        write_viewer(web / 'frontend/dist')
        for name in ('private.env', 'helper.bak.py', 'identity.json', 'debug.tmp.py'):
            (web / name).touch()
        with patch.object(release_packages, 'WEB', web):
            names = [name for _, name in package.sources()]
        self.assertEqual(len(names), len(set(names)))
        for name in ('install.sh', 'gateway/pi-service/systemd/modulinkr-package-recovery.service',
                     'gateway/pi-service/backup_archive.py', 'gateway/pi-service/durable_queue.py',
                     'gateway/pi-service/node_replacement_ticket.py', 'gateway/pi-service/update-catalog.pub',
                     'gateway/pi-service/installer/install.sh', 'gateway/pi-service/installer/lib/web.sh',
                     'gateway/pi-web/frontend/dist/index.html', 'gateway/pi-web/static/vendor/esptool-bundle.js',
                     'gateway/pi-service/setup_radio.py', 'gateway/pi-service/lora-radio.bin'):
            self.assertIn(name, names)
        self.assertFalse(any(name.startswith('compose/') or 'private.env' in name or '.bak.' in name or
                             'identity.json' in name or '.tmp.' in name for name in names))

    def test_node_images_and_metadata_come_from_the_verified_archive(self):
        archive = self.root / 'nodes.tar.gz'
        revision = 'a' * 40
        application = b'application'
        digest = sha256(application).hexdigest()
        with tarfile.open(archive, mode='w:gz') as output:
            for name, data in (('nodo-app.bin', application), ('nodo.bin', b'usb')):
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                output.addfile(entry, io.BytesIO(data))
        with patch.object(package, 'verify_node', return_value=('1.0.0', digest)) as verify:
            result = dict(package.node_files(archive, revision))
            verify.assert_called_once()
            self.assertEqual(verify.call_args.args[2], revision)
        self.assertEqual(result, {'nodo-app.bin': application, 'nodo.bin': b'usb',
                                  'nodo-app.bin.sha256': digest.encode(), 'nodo.bin.version': b'1.0.0',
                                  'nodo-app.bin.version': b'1.0.0'})

    def test_bad_firmware_stops_packaging_before_output(self):
        destination = self.root / 'candidate.tar.gz'
        nodes = self.root / 'nodes.tar.gz'
        with tarfile.open(nodes, mode='w:gz'):
            pass
        with patch.object(package, 'verify_radio'):
            for revision, error in (('main', 'update_node_revision_invalid'),
                                    ('a' * 40, 'update_node_package_invalid')):
                with self.assertRaisesRegex(ValueError, error):
                    package.build(destination, '1.0.0', None, nodes, revision)
        with patch.object(package, 'verify_radio', side_effect=ValueError('radio_distribution_mismatch')):
            with self.assertRaisesRegex(ValueError, 'radio_distribution_mismatch'):
                package.build(destination, '1.0.0', None, nodes, 'a' * 40)
        self.assertFalse(destination.exists())
