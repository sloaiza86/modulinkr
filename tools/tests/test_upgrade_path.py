"""Ensaya el salto desde la versión publicada con paquetes firmados y equipos temporales."""

from contextlib import closing, contextmanager, nullcontext
import importlib
from itertools import chain, repeat
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / path) for path in ('tools', 'tools/tests', 'gateway/web', 'gateway/service')]
import install_update_runtime as installer
import release_packages as release
import update_catalog as catalog
import update_gateway as viewer
from viewer_fixture import write_viewer


def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@contextmanager
def from_directory(directory):
    # Cada versión carga su propio verificador y la política del equipo.
    with (patch.dict(sys.modules), patch.object(sys, 'path', [str(directory), *sys.path]),
          patch.object(sys, 'dont_write_bytecode', True)):
        for name in ('update_catalog', 'update_install', 'update_space', 'verify_viewer_build',
                     'installer_server', 'installer_gateway', 'compose_update', 'update_handoff',
                     'compose_update_worker', 'server_update_worker'):
            sys.modules.pop(name, None)
        yield


def next_version(version):
    major, minor, patch_number = catalog.version_number(version)
    return f'{major}.{minor}.{patch_number + 1}'


def next_package(root, output, component):
    """La siguiente versión necesita un servicio y un archivo que la actual todavía desconoce."""
    service = root / 'gateway/service'
    for mode in ('native', 'compose'):
        for source in catalog.runtime_paths(component, mode, source=ROOT).values():
            put(root / source.relative_to(ROOT), source.read_bytes())
    policy = service / f'installer_{component}.py'
    paths = {name: path for path, name in release.release_paths(component)}
    if component == 'server':
        unit = 'modulinkr-upgrade-check.service'
        paths['systemd/' + unit] = put(root / unit, b'[Service]\nType=oneshot\nExecStart=/usr/bin/true\n')
        blueprint = paths['compose/compose.yml'].read_text()
        extra = '  upgrade-check:\n    <<: *server\n    command: [monitor]\n'
        blueprint = blueprint.replace('\nservices:\n', '\nservices:\n' + extra)
        paths['compose/compose.yml'] = put(root / 'compose.yml', blueprint.encode())
        extension = """
SERVER_OPTIONAL_UNITS += ('modulinkr-upgrade-check.service',)
SERVER_OPTIONAL_PACKAGES |= {'systemd/modulinkr-upgrade-check.service'}
COMPOSE_SERVICES += ('upgrade-check',)
ADDED_SERVICES += ('upgrade-check',)
previous_plan = registration_plan
def registration_plan(*args):
    return previous_plan(*args) + ('modulinkr-upgrade-check.service',)
"""
    else:
        paths['service/upgrade-check.json'] = put(root / 'upgrade-check.json', b'{"revision":2}')
        extension = """
previous_rule = permitted
def permitted(name):
    return name == 'service/upgrade-check.json' or previous_rule(name)
"""
    policy.write_text(policy.read_text() + extension)
    with (from_directory(service), patch.multiple(release, ROOT=root, SERVICE=service,
          release_paths=lambda _: [(path, name) for name, path in paths.items()])):
        release.package(output, component)


class UpgradePathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous = Path(os.environ['MODULINKR_PREVIOUS_SOURCE']).resolve(strict=True)
        cls.old_version = (cls.previous / 'VERSION').read_text().strip()
        with from_directory(cls.previous / 'gateway/service'):
            cls.old = importlib.import_module('update_catalog')
            cls.reader = importlib.import_module('update_install')
            if cls.old_version == '1.1.0':
                cls.services = importlib.import_module('compose_update').SERVICES
            else:
                cls.services = {name: cls.old.installer_policy(name).COMPOSE_SERVICES for name in ('gateway', 'server')}
        for module in (cls.old, cls.reader):
            if not Path(module.__file__).resolve().is_relative_to(cls.previous):
                raise ValueError('update_previous_source_missing')
        cls.directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.public = cls.directory / 'catalog.pub'
        private = cls.directory / 'catalog.pem'
        key = Ed25519PrivateKey.generate()
        private.touch(mode=0o600)
        private.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
        cls.public.write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
        web = release.WEB
        if not (web / 'frontend/dist').exists():
            web = cls.directory / 'web'
            for pattern in ('*.py', 'firmware-attempts.es.json', 'static/rak-onboarding.js', 'static/locales/*.json'):
                for path in release.WEB.glob(pattern):
                    put(web / path.relative_to(release.WEB), path.read_bytes())
            write_viewer(web / 'frontend/dist')
        version = (ROOT / 'VERSION').read_text().strip()
        if version == cls.old_version and not os.environ.get('RELEASE_TAG'):
            version = '1.2.0' if version == '1.1.0' else next_version(version)
        if cls.old_version == '1.1.0' and version != '1.2.0':
            raise ValueError('update_legacy_bridge_invalid')
        if catalog.version_number(version) <= catalog.version_number(cls.old_version):
            raise ValueError('update_package_older')
        cls.commit = 'b' * 40
        cls.candidate = cls.directory / 'candidate'
        metadata = {name: dict(requires={}, notes=[]) for name in ('server', 'gateway')}
        cls.following = cls.directory / 'next'
        with patch.object(release, 'WEB', web):
            for component in metadata:
                release.package(cls.candidate, component)
                next_package(cls.directory / 'source', cls.following, component)
        release.sign(cls.candidate, f'v{version}-bench-upgrade', cls.commit, metadata, cls.public, private, bench=True)
        previous = catalog.verify_catalog((cls.candidate / catalog.CATALOG_NAME).read_bytes(), cls.public)
        with patch.object(release, 'previous_release', return_value=previous.data):
            release.sign(cls.following, f'v{next_version(version)}-test-upgrade', 'c' * 40, metadata, cls.public, private)

    def local(self, path, *, create_parent=False, create=False):
        self.assertTrue(path.resolve().is_relative_to(self.root.resolve()), path)
        if create_parent:
            path.parent.mkdir(parents=True, exist_ok=True)
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def select(self, directory):
        self.envelope = (directory / catalog.CATALOG_NAME).read_bytes()
        self.package = catalog.verify_catalog(self.envelope, self.public).data['packages'][self.component]
        self.digest = self.package['sha256']
        self.archive = directory / self.package['asset']

    def equipment(self, component, mode):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.component = component
        # La distribución se ejecuta en el anfitrión.
        self.running = [name for name in self.services[component] if name != 'update-distribution']
        self.select(self.candidate)
        self.enterContext(patch.multiple(installer, LIBEXEC=self.root / 'libexec', APP=self.root / 'app',
                          STATE=self.root / 'state', KEY=self.root / 'etc/catalog.pub', SYSTEMD=self.root / 'units',
                          RUN=self.root / 'run', safe_target=self.local, protected_directory=self.local))
        host = self.host = installer.HostRuntime(component, mode)
        host.python = Path(sys.executable)
        host.state.mkdir(parents=True)
        put(host.key, self.public.read_bytes())
        put(host.version, self.old_version.encode())
        self.program = 'api/app.py' if component == 'server' else 'service/gateway_service.py'
        self.program_bytes = (ROOT / component / self.program).read_bytes()
        put(installer.APP / self.program, (self.previous / component / self.program).read_bytes())
        self.enterContext(patch.object(catalog, 'PUBLIC_KEY', host.key))
        for name, file in self.old.runtime_paths(component, mode, source=self.previous).items():
            put(self.old.runtime_target(host.home, name), file.read_bytes()).chmod(host.file_mode(name))
        self.buffer = self.root / 'data/modulinkr_buffer.db'
        self.buffer.parent.mkdir()
        with closing(sqlite3.connect(self.buffer)) as db:
            db.executescript('CREATE TABLE buffer_runtime AS SELECT 1 id, 100 capacity;'
                             'CREATE TABLE buffer_counts AS SELECT 1 id, 1 total;'
                             'CREATE TABLE measurements AS SELECT 7 node, 25.5 value;')
        accounts = put(self.root / 'data/users.sqlite', b'')
        with closing(sqlite3.connect(accounts)) as db:
            db.executescript("CREATE TABLE users AS SELECT 3 id, 'operator' profile;")
        etc = self.root / 'etc/modulinkr'
        config = (put(etc / 'gateway.env', b'MODULINKR_GATEWAY_NAME=test\n') if component == 'gateway'
                  else put(etc / 'api.env', b'MODULINKR_API_DB_NAME=modulinkr\n'))
        self.preserved = {p: p.read_bytes() for p in (self.buffer, accounts, config, host.key)}
        self.paths = dict(ROOT=installer.APP, STATE=host.state, ETC=self.root / 'etc',
                          SYSTEMD_DIRECTORY=installer.SYSTEMD, USER_STORE=accounts, GATEWAY_BUFFER=self.buffer,
                          BACKUP_CONTROL=self.root / 'backup', SERVER_BACKUP_SSH=self.root / 'ssh',
                          INBOX=self.root / 'inbox', DISTRIBUTION=self.root / 'cache',
                          protected_directory=self.local, safe_target=self.local)
        if self.old_version == '1.1.0':
            self.enterContext(patch.object(host, 'start'))
            self.enterContext(patch.object(host, 'stop'))
            self.prepare_legacy()
        self.enterContext(patch.object(installer.HostRuntime, 'change', side_effect=AssertionError('manual upgrade')))
        self.load_installed()

    def load_installed(self):
        # Se arranca la copia del equipo. Las importaciones del empaquetador pertenecen a la candidata.
        def installed(name):
            module = importlib.import_module(name)
            self.assertEqual(Path(module.__file__).parent, self.host.home)
            return module

        self.enterContext(from_directory(self.host.home))
        self.handoff = installed('update_handoff')
        installed('installer_' + self.component)
        self.native = installed('update_install')
        self.enterContext(patch.object(installed('update_catalog'), 'PUBLIC_KEY', self.host.key))
        self.enterContext(patch.multiple(self.native, **self.paths))
        if self.host.mode == 'compose':
            self.worker = installed('compose_update_worker')
            self.compose = installed('compose_update')
            self.compose_paths = dict(safe_target=self.local,
                                      BACKUP_RUNNER=installer.APP / self.compose.BACKUP_RUNNER_MEMBER,
                                      BACKUP_CAPTURE=installer.APP / self.native.SERVER_BACKUP_CAPTURE)
            self.enterContext(patch.multiple(self.compose, **self.compose_paths))
        elif self.component == 'server':
            self.worker = installed('server_update_worker')
            for unit in (self.previous / 'server/api/systemd').glob('*.service'):
                put(installer.SYSTEMD / unit.name, unit.read_bytes())
            put(self.native.ETC / self.native.IDENTITY_PROXY, b'proxy')

    def check_preserved(self, version):
        self.assertEqual(self.host.version.read_text().strip(), version)
        for file, value in self.preserved.items():
            self.assertTrue(file.read_bytes() == value, file)

    def prepare_legacy(self):
        host = self.host
        with (patch.object(self.old, 'RUNTIME_DIRECTORY', host.home),
              self.assertRaisesRegex(self.old.UpdateError, '^update_(archive_invalid|runtime_mismatch)$')):
            package = self.old.verify_catalog(self.envelope, host.key).data['packages'][self.component]
            stage = self.root / 'previous-check'
            self.reader.extract(self.component, self.archive, stage, unpacked_size=package.get('unpacked_size'),
                                file_count=package.get('file_count'))
            self.old.require_runtime(self.component, host.mode, stage)
        self.check_preserved(self.old_version)
        # La 1.1.0 necesita la única preparación previa, antes de pedir la instalación en el visor.
        host.change(self.candidate, self.commit)
        self.assertTrue(host.snapshot() == {name: path.read_bytes() for name, path in host.sources.items()})
        self.check_preserved(self.old_version)

    def run_native(self, command, **kwargs):
        # Solo la entrada de la orden exige ser root. Los archivos siguen perteneciendo al usuario de prueba.
        arguments = command[command.index(self.component):]
        with (patch.object(sys, 'argv', ['update_install.py', *arguments]),
              patch.object(os, 'geteuid', side_effect=chain([0], repeat(os.geteuid())))):
            self.native.main()
        return subprocess.CompletedProcess(command, 0)

    def native_host(self):
        native = self.native

        def systemctl(command, *args):
            if '--property=WorkingDirectory' in args:
                return str(installer.APP / ('web' if args[0] == native.GATEWAY_UNITS[1] else 'service'))
            if '--property=LoadState' in args:
                return 'not-found'
            return 'active'

        self.enterContext(patch('verify_viewer_build.verify_viewer_build'))
        self.paths.update(systemctl=Mock(side_effect=systemctl), run=Mock(),
                          healthy=Mock(), gateway_network_policy=Mock(return_value=None),
                          gateway_viewer_migration=Mock(return_value=None), private_api_plan=Mock(),
                          service_database=Mock(return_value='abc|https://example.test/realms/modulinkr'),
                          external_command=Mock(return_value=b'{"proxy":"proxy"}'),
                          host_target=lambda _, name: native.ETC / name, query_preflight=Mock(),
                          ensure_accounts=Mock(), migrate=Mock(), query_schema_present=Mock(return_value=True),
                          prepare_query_database=Mock(), prepare_query_state=Mock(), verify_query_service=Mock())
        self.enterContext(patch.multiple(native, **self.paths))
        if self.component == 'server':
            self.operations = self.worker.Worker.__new__(self.worker.Worker)
            self.operations.operation = threading.Lock()
            self.enterContext(patch.multiple(self.worker, CACHE=native.DISTRIBUTION, DISTRIBUTION=Mock(),
                              PREPARED=native.STATE / native.SERVER_RECEIPT, STATE=self.progress,
                              subprocess=Mock(run=self.run_native, SubprocessError=subprocess.SubprocessError)))

    def compose_host(self):
        native = self.native
        controller = self.compose.ComposeUpdate(self.component, (), self.host.state)
        self.image = self.root / ('image-' + self.package['version'])
        source = native.INBOX if self.component == 'gateway' else native.DISTRIBUTION
        packages = self.worker.Packages(self.component, source, self.host.key)
        self.operations = self.worker.Operations(controller, packages)
        self.progress = self.operations.progress_file
        tag = 'modulinkr/' + self.component + ':local'
        before, after = ('sha256:' + digit * 64 for digit in '12')

        def docker(command, **kwargs):
            if command[1:3] == ['container', 'create']:
                return b'1' * 64
            if command[1:3] == ['container', 'cp'] and command[3].endswith('/.'):
                shutil.copytree(command[3], self.image)
            if command[1:3] == ['container', 'commit']:
                return after.encode()
            return b''

        def live():
            if controller.up.called:
                return tag, after, controller.up.call_args.args[0]
            return tag, before, self.running

        def active_version():
            base = self.image / 'update-versions' / self.component
            return base.read_text().strip() if controller.up.called else self.old_version

        def run_compose(*args, **kwargs):
            if args == ('config', '--services'):
                blueprint = controller.state / 'blueprints' / kwargs['blueprint'] / 'compose.yml'
                services = blueprint.read_bytes().partition(b'services:\n')[2].partition(b'\nvolumes:')[0]
                return b' '.join(re.findall(rb'^  ([a-z0-9-]+):', services, re.MULTILINE))
            return b''

        self.docker = dict(live=live, run=docker, up=Mock(), active_version=active_version, run_compose=run_compose,
                           check_gateway_space=Mock(), check_server_runtime=Mock(), backup_database=Mock(),
                           stop_dependents=Mock(), migrate=Mock())
        self.enterContext(patch.multiple(controller, **self.docker))

    def request_install(self):
        native = self.native
        self.progress = native.Transaction(self.component).status_path
        managed = dict(managed=True, separate_operations=True, installed=self.old_version)
        queued = []
        is_compose = self.host.mode == 'compose'
        if is_compose:
            self.compose_host()
        else:
            self.native_host()
        publication = dict(catalog=json.loads(self.envelope), checked_at=int(time.time()))
        if self.component == 'server':
            put(native.DISTRIBUTION / self.digest, self.archive.read_bytes())
            put(native.DISTRIBUTION / catalog.CATALOG_NAME, self.envelope)
            http = self.enterContext(patch.object(native.httpx, 'Client'))
            http.return_value.__enter__.return_value.get.return_value.json.return_value = {
                'catalog': json.loads(self.envelope), 'sha256': self.digest}

        def dispatch(message):
            self.assertEqual(message['sha256'], self.digest)
            if message['action'] == 'space':
                return self.operations.check_download(self.digest)
            queued.append(message['action'])
            if is_compose or self.component == 'server':
                threads = []
                with patch.object(threading.Thread, 'start', lambda thread: threads.append(thread)):
                    self.assertEqual(self.operations.submit(message['action'], self.digest), {'accepted': True})
                thread, = threads
                thread.run()
            else:
                self.run_native(['gateway'])
            status = json.loads(self.progress.read_bytes())
            self.assertEqual(status['phase'], 'completed', status)
            self.assertEqual(status['sha256'], self.digest)
            return {'accepted': True}

        def remote(method, path, **kwargs):
            if path == 'updates/catalog':
                return publication
            self.assertEqual(path, 'updates/server-management')
            return dispatch(kwargs['body']) if method == 'POST' else managed

        cloud = Mock()
        cloud.request.side_effect = remote
        cloud.lease.return_value = nullcontext(cloud)
        cloud.update_package.return_value = nullcontext([self.archive.read_bytes()])
        starter = Mock(SubprocessError=subprocess.SubprocessError)
        starter.run.side_effect = lambda *a, **k: dispatch(dict(action='install', sha256=self.digest))
        body = viewer.Selection(sha256=self.digest)
        request = Mock()
        with (patch.multiple(viewer, STATE=native.INBOX, VERSIONS=installer.APP / 'update-versions',
                             RUNTIME=self.host.state, cloud_runtime=cloud, update_status=Mock(),
                             gateway_management=lambda: managed, installed_versions=lambda: {},
                             GATEWAY_UPDATE_SOCKET='local' if is_compose else None,
                             gateway_worker=dispatch, subprocess=starter),
              patch.object(viewer.netstatus, 'DB_PATH', self.buffer), patch('maintenanceapi.check_operations')):
            viewer.check()
            viewer.prepare_update(self.component, body, request)
            viewer.install_update(self.component, body, request)
        self.assertEqual(queued, ['download', 'install'] if self.component == 'server' else ['install'])
        self.check_preserved(self.package['version'])
        self.assertFalse(self.host.pending.exists())
        if is_compose:
            self.running = self.operations.controller.up.call_args.args[0]
        target = self.image if is_compose else installer.APP
        self.assertTrue((target / self.program).read_bytes() == self.program_bytes)
        if self.component == 'server':
            if is_compose:
                self.assertIn('mcp-registration', self.running)
            else:
                self.assertTrue((installer.SYSTEMD / 'modulinkr-mcp-registration.service').is_file())

    def resume(self, selected, component, mode, source, package, *, controller=None, progress=None):
        # El hijo real usa otro intérprete. Se cargan aquí los mismos módulos para aislar systemd y Docker.
        self.assertEqual((component, mode, package), (self.component, self.host.mode, self.package))
        with from_directory(selected):
            engine = importlib.import_module('update_install')
            self.assertEqual(Path(engine.__file__).parent, selected)
            with patch.multiple(engine, **self.paths), patch('verify_viewer_build.verify_viewer_build'):
                if mode == 'native':
                    return engine.install_verified(component, source, package)
                container = importlib.import_module('compose_update')
                renewed = container.ComposeUpdate(component, controller.compose, controller.state)
                with patch.multiple(container, **self.compose_paths), patch.multiple(renewed, **self.docker):
                    return renewed.install_verified(source, package, progress)

    def check_next(self):
        self.old_version = self.package['version']
        self.select(self.following)
        registry = self.host.state / ('installer-' + self.component)
        before = self.handoff.selection(registry)
        if self.component == 'server' and self.host.mode == 'native':
            # Se interrumpe el relevo después de seleccionar la nueva versión y antes de tocar el producto.
            with (patch.object(self.handoff, 'resume', side_effect=KeyboardInterrupt) as interrupted,
                  self.assertRaises(KeyboardInterrupt)):
                self.request_install()
            interrupted.assert_called_once()
            self.assertEqual(self.handoff.selection(registry), before)
            self.assertFalse((installer.SYSTEMD / 'modulinkr-upgrade-check.service').exists())
            self.check_preserved(self.old_version)
            self.assertTrue((installer.APP / self.program).read_bytes() == self.program_bytes)
        with patch.object(self.handoff, 'resume', side_effect=self.resume) as resume:
            self.request_install()
        resume.assert_called_once()
        self.assertEqual(self.handoff.selection(registry), dict(current=resume.call_args.args[0].name,
                                                               previous=before['current']))
        if self.component == 'gateway':
            app = self.image if self.host.mode == 'compose' else installer.APP
            self.assertEqual((app / 'service/upgrade-check.json').read_bytes(), b'{"revision":2}')
        elif self.host.mode == 'native':
            unit = 'modulinkr-upgrade-check.service'
            self.assertIn('ExecStart=', (installer.SYSTEMD / unit).read_text())
            self.assertTrue(any(c.args[0] == 'start' and unit in c.args for c in self.native.systemctl.call_args_list))
        else:
            controller = self.operations.controller
            blueprint = controller.state / 'blueprints' / controller.current_blueprint() / 'compose.yml'
            self.assertIn('  upgrade-check:', blueprint.read_text())
            self.assertIn('upgrade-check', self.running)

    def check_path(self, component, mode):
        self.equipment(component, mode)
        with patch.object(self.handoff, 'resume', side_effect=self.resume) as resume:
            self.request_install()
        expected = json.loads(catalog.runtime_manifest(component, ROOT))['engines'][mode]
        installed = self.handoff.fingerprint(self.host.home, catalog.engine_names(component, mode))
        self.assertEqual(resume.call_count, int(installed != expected))
        self.check_next()

    def test_native_server(self):
        self.check_path('server', 'native')

    def test_native_gateway(self):
        self.check_path('gateway', 'native')

    def test_compose_server(self):
        self.check_path('server', 'compose')

    def test_compose_gateway(self):
        self.check_path('gateway', 'compose')
