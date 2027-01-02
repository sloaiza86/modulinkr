"""Prueba la descarga firmada y el alta de Compose sin utilizar el Docker del anfitrión."""

import hashlib
import io
import json
import os
from pathlib import Path
import pty
import shutil
import stat
import subprocess
import tarfile
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / 'deploy/gateway/bootstrap.sh'
VERSION = (ROOT / 'VERSION').read_text().strip()


@unittest.skipUnless(shutil.which('openssl') and shutil.which('sha256sum'), 'requires openssl and sha256sum')
class BootstrapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = dict(os.environ, RUNNER_TEMP=str(self.root), RELEASE_TAG='v' + VERSION, INSTALLERS='true')
        subprocess.run(['bash', 'tools/prepare_linux_installer.sh'], cwd=ROOT, env=env, check=True)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
        script = (self.root / 'linux-installer/install.sh').read_text()
        script = script.replace((ROOT / 'gateway/service/update-catalog.pub').read_text().strip(), public.strip())
        script = script.replace('/run/systemd/system', '.').replace('for path in /opt/', 'for path in ./opt/')
        script = script.replace('/var/lib/modulinkr', './var/lib/modulinkr').replace('/etc/modulinkr', './etc/modulinkr')
        script = script.replace('/usr/lib/modulinkr', './usr/lib/modulinkr')
        script = script.replace('/opt/modulinkr-compose', './opt/modulinkr-compose')
        stub = r"""
base=$PWD
ip() { exit 91; }
docker() { exit 92; }
systemctl() { exit 93; }
uname() { if [[ $1 == -s ]]; then echo Linux; else echo "$kernel"; fi; }
curl() {
    local url="${!#}"
    echo "${url##*/}" >> "$base/downloads"
    [[ "$url" == "$releases/download/v$version/"* ]] && cp "$base/${url##*/}" .
}
sudo() { echo "$*" >>"$base/calls"; }
"""
        (self.root / 'install.sh').write_text(stub + script)
        self.calls = self.root / 'calls'
        self.downloads = self.root / 'downloads'

    def invoke(self, *args, kernel='x86_64', terminal=True):
        reader, writer = pty.openpty()
        try:
            return subprocess.run(['bash', 'install.sh', *args], cwd=self.root, env=dict(os.environ, kernel=kernel),
                                  stdout=writer if terminal else subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        finally:
            os.close(writer)
            os.close(reader)

    def test_bad_arguments_architecture_or_redirect_never_start_an_install(self):
        for args in (('',), ('--other',), ('--docker', 'unexpected'), ('--docker', '--docker')):
            self.assertNotEqual(self.invoke(*args).returncode, 0)
        self.assertNotEqual(self.invoke('--docker', kernel='i686').returncode, 0)
        self.assertNotEqual(self.invoke('--docker', terminal=False).returncode, 0)
        self.assertFalse(self.calls.exists())
        self.assertFalse(self.downloads.exists())

    def test_native_install_preserves_existing_compose_directory(self):
        (self.root / 'opt/modulinkr-compose').mkdir(parents=True)
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'modulinkr-compose', result.stderr)
        self.assertFalse(self.downloads.exists())
        self.assertFalse(self.calls.exists())

    def test_signed_download_for_both_architectures_before_sudo(self):
        for kernel, arch in (('x86_64', 'amd64'), ('aarch64', 'arm64')):
            file = 'compose-' + arch + '.tar.gz'
            for fault in ('signature', 'list', 'duplicate', 'package', None):
                with self.subTest(kernel=kernel, fault=fault):
                    data = b'compose'
                    sums = f'{hashlib.sha256(data).hexdigest()}  {file}\n'.encode()
                    if fault == 'duplicate':
                        sums += sums
                    sig = self.key.sign(sums)
                    (self.root / 'SHA256SUMS').write_bytes(sums + (b'!' if fault == 'list' else b''))
                    (self.root / 'SHA256SUMS.sig').write_bytes(sig[::-1] if fault == 'signature' else sig)
                    (self.root / file).write_bytes(data + (b'!' if fault == 'package' else b''))
                    self.downloads.unlink(missing_ok=True)
                    self.calls.unlink(missing_ok=True)
                    result = self.invoke('--docker', kernel=kernel)
                    downloads = ['SHA256SUMS', 'SHA256SUMS.sig']
                    if fault in (None, 'package'):
                        downloads.append(file)
                    self.assertEqual(self.downloads.read_text().splitlines(), downloads)
                    if fault:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertFalse(self.calls.exists())
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        call, = self.calls.read_text().splitlines()
                        self.assertIn('/' + file, call)
                        self.assertTrue(call.endswith(f' {VERSION} {arch}'))
                        self.assertNotIn('apt-get', call)


class ComposeTests(unittest.TestCase):
    def setUp(self):
        self.app = app = ModuleType('compose_bootstrap')
        code = BOOT.read_text().split("<<'COMPOSE'\n")[1].split('\nCOMPOSE\n')[0]
        exec(compile(code, str(BOOT), 'exec'), vars(app))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        app.ROOT = self.root / 'modulinkr-compose'
        app.GATEWAY = app.ROOT / 'deploy/gateway'
        app.SERVICE_PATHS = (self.root / 'update-state',)
        self.archive = self.root / 'compose.tar.gz'
        self.gateway, self.server = ['sha256:' + digit * 64 for digit in ('a', 'b')]
        self.install_files()
        self.commands = []
        self.answers = {}
        app.run = self.simulate

    def install_files(self, extra=None):
        files = {'VERSION': VERSION, 'images.tar': 'images', 'server-image': f'{VERSION} linux arm64 {self.server}',
                 'install-material/server-install.tar.gz': 'server', 'install-material/server-install.sig': 'sig',
                 'gateway/service/update-catalog.pub': 'public', 'deploy/install_compose_updates.py': 'update'}
        for name in (*self.app.FILES, 'compose.updates.yml'):
            files['deploy/gateway/' + name] = (ROOT / 'deploy/gateway' / name).read_text()
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name, value in files.items():
                member = tarfile.TarInfo('./' + name)
                content = value.encode()
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
            if extra:
                archive.addfile(extra)
        self.digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def simulate(self, *args, **kwargs):
        command = ' '.join(map(str, args))
        self.commands.append(command)
        for key, result in self.answers.items():
            if key in command:
                if isinstance(result, Exception):
                    raise result
                return result
        if 'docker context inspect' in command:
            return 'unix:///var/run/docker.sock'
        if 'compose version' in command:
            return '2.24.4'
        if 'image inspect' in command:
            return f'linux arm64 {self.gateway}\nlinux arm64 {self.server}'
        if ' ps --quiet ' in command:
            return 'c' * 64
        if 'docker inspect' in command:
            return 'running'
        return ''

    def invoke(self):
        app = self.app
        with patch.object(app, 'radio', return_value=('/dev/ttyUSB0', 20)), \
                patch.object(app, 'address', return_value='192.0.2.10'), \
                patch.object(app.os, 'isatty', return_value=True), patch.object(app.os, 'chdir'), \
                patch.object(app.os, 'umask'), patch.dict(os.environ), \
                patch.object(app.socket, 'socket'), patch.object(app.ssl, 'create_default_context'), \
                patch.object(app.http.client, 'HTTPSConnection') as client, \
                patch.object(app, 'trusted', wraps=self.local_owner):
            client.return_value.getresponse.return_value.status = 200
            app.install(self.archive, self.digest, VERSION, 'arm64')
            client.return_value.request.assert_called_once_with('GET', '/setup')

    def local_owner(self, path, directory=False):
        self.assertTrue(path.is_relative_to(self.root))
        self.assertFalse(path.is_symlink())
        self.assertTrue(path.is_dir() if directory else path.is_file())

    def test_install_checks_services_before_code_and_preserves_completed_install(self):
        self.invoke()
        env = self.app.GATEWAY / '.env'
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        content = env.read_text()
        for value in ('DEVICE=/dev/ttyUSB0', 'GROUP=20', 'PORT=443', 'ORIGIN=https://192.0.2.10',
                      'MATERIAL=' + str(self.app.ROOT / 'install-material')):
            self.assertIn(value, content)
        self.assertTrue(self.commands[-1].endswith('modulinkr-gateway code'))
        log = '\n'.join(self.commands)
        for value in ('--no-build --pull never', 'install_compose_updates.py gateway', 'compose.updates.yml',
                      'is-active', 'ps --quiet communications', 'ps --quiet gateway', '/dev/modulinkr-radio'):
            self.assertIn(value, log)
        self.assertFalse((self.app.ROOT / '.installing').exists())
        self.commands.clear()
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(env.read_text(), content)
        self.assertFalse(any(' up ' in cmd or ' load ' in cmd for cmd in self.commands))

    def test_new_installation_restricts_permissions_even_with_permissive_defaults(self):
        # La instalación de ensayo omite el cambio de umask. Se reproduce la escritura heredada de /opt.
        self.answers = {'install_compose_updates.py': subprocess.CalledProcessError(1, 'updates')}
        previous = os.umask(0)
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                self.invoke()
        finally:
            os.umask(previous)
        root = self.app.ROOT
        for path in (root, *root.rglob('*')):
            self.assertEqual(path.stat().st_mode & 0o022, 0, path)
        self.assertEqual(stat.S_IMODE((root / '.installing').stat().st_mode), 0o600)
        self.answers.clear()
        self.invoke()

    def test_failed_checks_do_not_report_success_and_resume_only_same_download(self):
        for step in ('install_compose_updates.py', 'is-active', 'ps --quiet communications',
                     'ps --quiet gateway', 'test -c', 'openssl x509'):
            self.answers = {step: subprocess.CalledProcessError(1, step)}
            with self.assertRaises(subprocess.CalledProcessError):
                self.invoke()
            self.assertFalse(any(cmd.endswith(' code') for cmd in self.commands))
            self.assertTrue((self.app.ROOT / '.installing').exists())
        self.answers.clear()
        previous = self.digest
        self.digest = '0' * 64
        with self.assertRaises(SystemExit):
            self.invoke()
        self.digest = previous
        self.invoke()
        self.assertEqual(sum('image load' in cmd for cmd in self.commands), 1)
        self.assertFalse(any(' down' in cmd or ' rm ' in cmd for cmd in self.commands))

    def test_remote_engine_rejected_before_contact(self):
        self.answers = {'docker context inspect': 'ssh://remote.example.org'}
        with self.assertRaisesRegex(SystemExit, 'Docker local'):
            self.invoke()
        self.assertEqual(len([cmd for cmd in self.commands if cmd.startswith('docker ')]), 1)
        self.assertFalse(self.app.ROOT.exists())

    def test_resume_rejects_replaced_images_before_start(self):
        self.answers = {'config --quiet': subprocess.CalledProcessError(1, 'config')}
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke()
        for name in ('gateway', 'server'):
            self.commands.clear()
            self.answers.clear()
            with self.subTest(name=name), patch.object(self, name, 'sha256:' + 'c' * 64), self.assertRaises(SystemExit):
                self.invoke()
            self.assertFalse(any(' up ' in cmd or ' load ' in cmd for cmd in self.commands))
            self.assertTrue((self.app.ROOT / '.installing').exists())

    def test_host_conflicts_stop_before_loading_images(self):
        for query, answer in [('volume ls', 'modulinkr-gateway_gateway-web'), ('network ls', 'modulinkr-gateway-identity'),
                              ('docker ps', 'container'), ('image ls', 'modulinkr/server:local'),
                              ('image ls', 'modulinkr/gateway:local')]:
            self.answers = {query: answer}
            with self.subTest(query=query, answer=answer), self.assertRaises(SystemExit):
                self.invoke()
        self.answers.clear()
        self.app.SERVICE_PATHS[0].touch()
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertFalse(any('image load' in cmd for cmd in self.commands))
        self.assertFalse(self.app.ROOT.exists())

    def test_archive_rejects_traversal_links_devices_and_changes(self):
        for name, kind in (('../outside', tarfile.REGTYPE), ('/outside', tarfile.REGTYPE),
                           ('sym', tarfile.SYMTYPE), ('hard', tarfile.LNKTYPE), ('dev', tarfile.CHRTYPE)):
            member = tarfile.TarInfo(name)
            member.type = kind
            self.install_files(member)
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.invoke()
        self.assertFalse((self.root / 'outside').exists())
        self.digest = '0' * 64
        with self.assertRaisesRegex(SystemExit, 'cambiado'):
            self.invoke()
        self.assertFalse(any('image load' in cmd for cmd in self.commands))

    def test_path_requires_root_and_no_links_or_writable_group(self):
        for uid, mode, links in ((1, 0o644, 1), (0, 0o664, 1), (0, 0o644, 2), (0, stat.S_IFLNK, 1)):
            path = Mock()
            path.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFREG | mode, st_uid=uid, st_nlink=links)
            with self.assertRaises(SystemExit):
                self.app.trusted(path)

    def test_radio_keeps_stable_name_and_deduplicates_ports(self):
        usb = Path('/dev/ttyUSB0')
        acm = Path('/dev/ttyACM1')
        link = Path('/dev/serial/by-id/usb-Radio_01')
        with patch.object(Path, 'glob', side_effect=[[usb], [link], [usb, acm], [link], [], []]), \
                patch.object(Path, 'resolve', side_effect=[usb, usb, usb, acm]), \
                patch.object(Path, 'is_symlink', return_value=False), patch.object(Path, 'is_char_device', return_value=True), \
                patch.object(Path, 'stat', return_value=SimpleNamespace(st_mode=stat.S_IFCHR | 0o660, st_gid=20)), \
                patch('builtins.open', return_value=io.StringIO('1\n')):
            self.assertEqual(self.app.radio(), (link, 20))
            self.assertEqual(self.app.radio(), (acm, 20))
            with self.assertRaises(SystemExit):
                self.app.radio()

    def test_only_usable_addresses_are_offered(self):
        self.answers = {'ip -j': json.dumps([{'ifname': name, 'addr_info': [{'local': ip}]} for name, ip in
                                             [('docker0', '172.17.0.1'), ('eth0', '192.0.2.1'), ('wlan0', '192.0.2.2')]])}
        with patch('builtins.open', return_value=io.StringIO('2\n')):
            self.assertEqual(self.app.address(), '192.0.2.2')
        with patch('builtins.open', return_value=io.StringIO('4\n')), self.assertRaises(SystemExit):
            self.app.address()
