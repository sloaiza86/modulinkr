"""Comprueba la selección de equipo y el instalador sin modificar el anfitrión."""

from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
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

    def test_radio_prompt_accepts_only_a_valid_port(self):
        self.shell = self.shell.replace('/dev/', str(self.root) + '/').replace('-c "', '-f "')
        self.assertIn('sudo /usr/lib/modulinkr-gateway/install.sh', self.invoke('select_radio', '').stderr)
        ports = [self.root / name for name in ('ttyUSB0', 'ttyACM1')]
        for port in ports:
            port.touch()
        for answer in (*ports, self.root / 'ttyS0', ''):
            command = self.shell.replace('[[ -t 0 ]]', 'true') + '\nselect_radio ""'
            result = subprocess.run(['/bin/bash', '-c', command], input=f'{answer}\n',
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, answer in ports, result.stderr)
            self.assertEqual(result.stderr.splitlines()[:2], [str(port) for port in ports])
            if answer in ports:
                self.assertEqual(result.stdout.strip(), str(answer))

    @unittest.skipUnless(shutil.which('dpkg-deb'), 'requires dpkg-deb')
    def test_debian_packages_have_identical_contents_and_native_dependencies(self):
        output = self.root / 'packages'
        files = {'install.sh': b'#!/bin/bash\n', 'VERSION': b'1.1.0\n',
                 'install-material/server-install.sig': b'test'}
        package.build_packages(output, '1.1.0', files)
        self.assertEqual(len(list(output.iterdir())), 2)
        for arch in ('amd64', 'arm64'):
            deb = output / f'modulinkr-gateway_1.1.0_{arch}.deb'
            def field(name):
                return subprocess.check_output(['dpkg-deb', '-f', deb, name], text=True).strip()

            self.assertEqual(field('Package'), 'modulinkr-gateway')
            self.assertEqual(field('Architecture'), arch)
            self.assertEqual(field('Version'), '1.1.0')
            depends = field('Depends')
            for item in ('network-manager', 'python3 (>= 3.11)', 'python3-venv', 'python3-serial', 'iw'):
                self.assertIn(item, depends)
            target = self.root / arch
            subprocess.run(['dpkg-deb', '-R', deb, target], check=True)
            self.assertFalse((target / 'DEBIAN/postinst').exists())
            root = target / 'usr/lib/modulinkr-gateway'
            self.assertEqual((root / 'install.sh').stat().st_mode & 0o777, 0o755)
            for name, data in files.items():
                self.assertEqual((root / name).read_bytes(), data)
            self.assertEqual((root / 'SHA256SUMS').read_text(),
                             ''.join(f'{sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())))

    @unittest.skipUnless(shutil.which('openssl') and shutil.which('sha256sum'), 'requires openssl and sha256sum')
    def test_guide_rejects_bad_downloads_before_sudo(self):
        guide = (ROOT / 'gateway/service/installer/README.md').read_text()
        block = guide.split('### Instalación inicial', 1)[1].split('```bash\n')[1].split('```')[0]
        self.assertEqual(block, 'curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&\nbash install.sh\n')
        version = (ROOT / 'VERSION').read_text().strip()
        env = dict(os.environ, RUNNER_TEMP=str(self.root), RELEASE_TAG='v' + version, INSTALLERS='true')
        subprocess.run(['bash', 'tools/prepare_linux_installer.sh'], cwd=ROOT, env=env, check=True)
        installer = (self.root / 'linux-installer/install.sh').read_text()
        self.assertIn(f'\nversion={version}\n', installer)
        # Al preparar paquetes de prueba, el Gateway ya lleva una clave efímera.
        public = installer.split("<<'KEY'\n", 1)[1].split('\nKEY\n', 1)[0]
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', 'test.pem'],
                       cwd=self.root, check=True)
        subprocess.run(['openssl', 'pkey', '-in', 'test.pem', '-pubout', '-out', 'update-catalog.pub'],
                       cwd=self.root, check=True)
        stub = """base="$PWD"
dpkg() { echo amd64; }
uname() { echo x86_64; }
apt-get() { return 1; }
curl() {
    local url="${!#}"
    [[ "$url" == "$releases/download/v$version/"* ]] && cp "$base/${url##*/}" .
}
sudo() { echo "$*" >>"$base/calls"; }
"""
        installer = installer.replace(public, (self.root / 'update-catalog.pub').read_text().strip())
        installer = installer.replace('/etc/os-release', 'os-release').replace('/run/systemd/system', '.')
        installer = installer.replace('/proc/device-tree/model', 'model').replace('for path in /opt/', 'for path in ./opt/')
        (self.root / 'os-release').write_text('ID=debian\n')
        (self.root / 'bootstrap.sh').write_text(stub + installer)
        download = 'curl() { cp bootstrap.sh install.sh; }\n'
        payload = self.root / f'modulinkr-gateway_{version}_amd64.deb'
        sums = self.root / 'SHA256SUMS'
        signature = self.root / 'SHA256SUMS.sig'
        calls = self.root / 'calls'
        payload.write_bytes(b'package')
        sums.write_text(f'{sha256(payload.read_bytes()).hexdigest()}  {payload.name}\n')
        subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', 'test.pem',
                        '-in', sums, '-out', signature], cwd=self.root, check=True)
        (self.root / 'install.sh').write_text('touch calls')
        result = subprocess.run(['/bin/bash', '-c', 'curl() { return 22; }\n' + block], cwd=self.root)
        self.assertEqual(result.returncode, 22)
        self.assertFalse(calls.exists())
        for target in (signature, sums, payload, None):
            if target:
                original = target.read_bytes()
                target.write_bytes(original + b'!')
            result = subprocess.run(['/bin/bash', '-c', download + block], cwd=self.root, capture_output=True)
            if target:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(calls.exists())
                target.write_bytes(original)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls.read_text().splitlines(), [
                    'apt-get update',
                    f'apt-get install --no-install-recommends --no-remove ./{payload.name}',
                    '/usr/lib/modulinkr-gateway/install.sh',
                ])

    @unittest.skipUnless(shutil.which('openssl') and shutil.which('sha256sum'), 'requires openssl and sha256sum')
    def test_partial_release_keeps_only_the_previous_verified_installer(self):
        source = self.root / 'previous'
        source.mkdir()
        key = self.root / 'gateway/service/update-catalog.pub'
        key.parent.mkdir(parents=True)
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', 'test.pem'], cwd=self.root, check=True)
        subprocess.run(['openssl', 'pkey', '-in', 'test.pem', '-pubout', '-out', key], cwd=self.root, check=True)
        installer = source / 'install.sh'
        installer.write_text('#!/bin/bash\nversion=1.2.0\n')
        sums = source / 'SHA256SUMS'
        sums.write_text(f'{sha256(installer.read_bytes()).hexdigest()}  install.sh\n')
        signature = source / 'SHA256SUMS.sig'
        subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', 'test.pem',
                        '-in', sums, '-out', signature], cwd=self.root, check=True)
        # La descarga se simula. La comprobación de la firma y de la suma usa archivos reales.
        gh = self.root / 'gh'
        gh.write_text('#!/bin/sh\ncp "$RUNNER_TEMP"/previous/* .\n')
        gh.chmod(0o700)
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'],
                   RUNNER_TEMP=str(self.root), INSTALLERS='false', GITHUB_REPOSITORY='example/test')
        for target in (signature, installer, None):
            with self.subTest(target=target):
                if target:
                    original = target.read_bytes()
                    target.write_bytes(original + b'!')
                result = subprocess.run(['bash', ROOT / 'tools/prepare_linux_installer.sh'],
                                        cwd=self.root, env=env, capture_output=True)
                if target:
                    self.assertNotEqual(result.returncode, 0)
                    target.write_bytes(original)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual((self.root / 'linux-installer/install.sh').read_bytes(), installer.read_bytes())
                shutil.rmtree(self.root / 'linux-installer')

    def test_diagnostics_backup_preserves_paths_from_an_unrelated_directory(self):
        script = (ROOT / 'gateway/service/install_gateway_diagnostics.sh').read_text()
        backup = script[script.index('for ml_file in '):script.index('ml_done=0')]
        unit = self.root / 'etc/systemd/system/modulinkr-diagnostics.service'
        program = self.root / 'opt/modulinkr/service/gateway_diagnostics.py'
        target = self.root / 'backup'
        target.mkdir()
        for source in (unit, program):
            source.parent.mkdir(parents=True)
            source.write_text(source.name)
            source.chmod(0o640)
        subprocess.run(['/bin/bash', '-eu', '-c', 'ml_unit=$1; ml_program=$2; ml_backup=$3\n' + backup,
                        'test', unit, program, target], cwd=self.root, check=True)
        for source in (unit, program):
            saved = target / source.relative_to('/')
            self.assertEqual(saved.read_bytes(), source.read_bytes())
            self.assertEqual(saved.stat().st_mode & 0o777, 0o640)

    def test_code_is_not_printed_to_a_pipe(self):
        result = self.invoke('setup_code')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('terminal privada', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_package_includes_runtime_and_excludes_development_state(self):
        web = self.root / 'web'
        write_viewer(web / 'frontend/dist')
        for name in ('private.env', 'helper.bak.py', 'identity.json', 'debug.tmp.py'):
            (web / name).touch()
        with patch.object(release_packages, 'WEB', web):
            names = [name for _, name in package.sources()]
        self.assertEqual(len(names), len(set(names)))
        for name in ('install.sh', 'gateway/service/systemd/modulinkr-package-recovery.service',
                     'gateway/service/backup_archive.py', 'gateway/service/durable_queue.py',
                     'gateway/service/node_replacement_ticket.py', 'gateway/service/update-catalog.pub',
                     'gateway/service/installer/install.sh', 'gateway/service/installer/lib/web.sh',
                     'gateway/web/frontend/dist/index.html', 'gateway/web/static/vendor/esptool-bundle.js',
                     'gateway/service/setup_radio.py', 'gateway/service/lora-radio.bin'):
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
        destination = self.root / 'packages'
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
