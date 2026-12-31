"""Prueba la renovación del instalador en una raíz temporal sin privilegios ni servicios."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/tests')]
import install_update_runtime as installer
import release_packages
import update_catalog as catalog
from compose_update import ComposeUpdate
from viewer_fixture import write_viewer


class HostRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(installer, LIBEXEC=self.root / 'usr/local/libexec',
                                        RUN=self.root / 'run', STATE=self.root / 'var/lib',
                                        APP=self.root / 'opt/modulinkr', SYSTEMD=self.root / 'etc/systemd/system',
                                        KEY=self.root / 'etc/modulinkr/update-catalog.pub',
                                        safe_target=self.local, protected_directory=self.local))
        self.systemctl = self.enterContext(patch.object(installer, 'systemctl'))
        self.status = self.enterContext(patch.object(installer, 'worker_status'))
        self.enterContext(patch.object(Path, 'is_socket', lambda path: path.is_file()))
        self.commit = 'a' * 40
        self.release = self.root / 'release'
        self.release.mkdir()
        (self.release / catalog.CATALOG_NAME).write_bytes(b'{}')
        self.packages = {}
        self.verify = self.enterContext(patch.object(installer, 'verify_catalog', return_value=
                                       catalog.VerifiedCatalog(b'', {'packages': self.packages})))

    def local(self, path):
        self.assertTrue(path.resolve().is_relative_to(self.root.resolve()))
        self.assertFalse(path.is_symlink())
        return path

    def prepare(self, component='gateway', mode='native'):
        host = installer.HostRuntime(component, mode)
        host.python = Path(sys.executable)
        host.home.mkdir(parents=True)
        host.state.mkdir(parents=True, exist_ok=True)
        host.version.parent.mkdir(parents=True, exist_ok=True)
        host.version.write_text('0.64.1\n')
        host.key.parent.mkdir(parents=True, exist_ok=True)
        host.key.write_bytes(b'public')
        if host.units:
            host.endpoint.parent.mkdir(parents=True, exist_ok=True)
            host.endpoint.touch()
        for name in host.sources:
            path = catalog.runtime_target(host.home, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'# 0.64.1\n')
            path.chmod(0o755 if name == 'set_lora_port.sh' else 0o644)
        if component == 'gateway':
            web = self.root / 'web'
            write_viewer(web / 'frontend/dist')
            for name in ('web_service.py', 'firmware-attempts.es.json', 'static/rak-onboarding.js'):
                (web / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(release_packages.WEB / name, web / name)
            with patch.object(release_packages, 'WEB', web):
                release_packages.package(self.release, component)
        else:
            release_packages.package(self.release, component)
        self.archive = self.release / (component + '.tar.gz')
        self.package = dict(asset=self.archive.name, commit=self.commit, version='0.64.2',
                            size=self.archive.stat().st_size, sha256=sha256(self.archive.read_bytes()).hexdigest())
        self.packages[component] = self.package
        self.previous = host.snapshot()
        return host

    def check_installed(self, host):
        with patch.object(catalog, 'RUNTIME_DIRECTORY', host.home):
            with tarfile.open(self.archive, 'r:gz') as package:
                marker = package.next()
                self.assertEqual(marker.name, catalog.RUNTIME_MANIFEST)
                (self.release / marker.name).write_bytes(package.extractfile(marker).read())
            catalog.require_runtime(host.component, host.mode, self.release)
            self.assertFalse((self.release / marker.name).exists())

    def exercise(self, component, mode):
        host = self.prepare(component, mode)
        with self.assertRaisesRegex(catalog.UpdateError, 'runtime_mismatch'):
            self.check_installed(host)
        host.change(self.release, self.commit)
        self.verify.assert_called_once_with(b'{}', host.key)
        self.check_installed(host)
        self.assertEqual(host.snapshot(), {name: path.read_bytes() for name, path in host.sources.items()})
        self.assertEqual(stat.S_IMODE(host.backup.stat().st_mode), 0o600)
        self.assertEqual(set(json.loads(host.backup.read_bytes())['files']), set(host.sources))
        if host.units:
            for unit in host.units:
                self.systemctl.assert_any_call('start', unit)
        host.change()
        self.assertEqual(host.snapshot(), self.previous)
        self.assertEqual(host.key.read_bytes(), b'public')
        self.assertFalse(host.backup.exists())

    def test_gateway_native(self):
        self.exercise('gateway', 'native')

    def test_gateway_port_helper_is_native_only_and_restored_in_place(self):
        host = self.prepare()
        name = 'set_lora_port.sh'
        helper = installer.LIBEXEC / 'modulinkr-web' / name
        original = helper.read_bytes()
        for component, mode in [('server', 'native'), ('gateway', 'compose'), ('server', 'compose')]:
            self.assertNotIn(name, catalog.runtime_paths(component, mode, source=ROOT))
        with patch.dict(host.sources, {name: helper}):
            with self.assertRaisesRegex(catalog.UpdateError, 'runtime_mismatch'):
                host.change(self.release, self.commit)
        self.assertFalse(host.backup.exists())
        self.assertEqual(host.snapshot(), self.previous)
        host.change(self.release, self.commit)
        self.check_installed(host)
        self.assertEqual(helper.read_bytes(), (ROOT / 'gateway/pi-service' / name).read_bytes())
        self.assertFalse((host.home / name).exists())
        self.assertEqual(stat.S_IMODE(helper.stat().st_mode), 0o755)
        helper.chmod(0o644)
        with self.assertRaisesRegex(catalog.UpdateError, 'runtime_mismatch'):
            self.check_installed(host)
        helper.chmod(0o755)
        host.change()
        self.assertEqual(helper.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(helper.stat().st_mode), 0o755)
        self.assertEqual(host.snapshot(), self.previous)

    def test_interrupt_after_gateway_port_write_restores_both_directories(self):
        host = self.prepare()
        helper = installer.LIBEXEC / 'modulinkr-web/set_lora_port.sh'

        def interrupt(path, content, mode=0o600):
            catalog.write_bytes(path, content, mode)
            if path == helper:
                raise KeyboardInterrupt

        with patch.object(installer, 'write_bytes', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                host.change(self.release, self.commit)
        self.assertEqual(helper.read_bytes(), host.sources[helper.name].read_bytes())
        self.assertFalse((host.home / 'update_install.py').exists())
        recovery = installer.HostRuntime('gateway', 'native')
        recovery.python = host.python
        recovery.change()
        self.assertEqual(recovery.snapshot(), self.previous)
        self.assertFalse(recovery.backup.exists())

    def test_gateway_probe_failure_restores_previous_port_helper(self):
        host = self.prepare()
        helper = installer.LIBEXEC / 'modulinkr-web/set_lora_port.sh'

        def fail_probe():
            self.assertEqual(helper.read_bytes(), host.sources[helper.name].read_bytes())
            raise ImportError('dependency')

        with patch.object(host, 'probe', side_effect=fail_probe):
            with self.assertRaises(ImportError):
                host.change(self.release, self.commit)
        self.assertEqual(host.snapshot(), self.previous)
        self.assertEqual(stat.S_IMODE(helper.stat().st_mode), 0o755)

    def test_server_native(self):
        self.exercise('server', 'native')

    def test_gateway_compose(self):
        self.exercise('gateway', 'compose')

    def test_server_compose_with_distribution(self):
        installer.SYSTEMD.mkdir(parents=True)
        unit = 'modulinkr-compose-update-distribution.service'
        (installer.SYSTEMD / unit).touch()
        self.exercise('server', 'compose')
        self.systemctl.assert_any_call('start', unit)

    def test_wrong_catalog_revision_version_or_asset_never_stops_the_worker(self):
        host = self.prepare('server')
        with patch.object(installer, 'verify_catalog', catalog.verify_catalog):
            with self.assertRaisesRegex(catalog.UpdateError, 'catalog_untrusted'):
                host.change(self.release, self.commit)
        with self.assertRaisesRegex(catalog.UpdateError, 'revision_mismatch'):
            host.change(self.release, 'b' * 40)
        with patch.dict(self.package, version='0.64.1'):
            with self.assertRaisesRegex(catalog.UpdateError, 'package_older'):
                host.change(self.release, self.commit)
        with patch.dict(self.package, sha256='0' * 64):
            with self.assertRaisesRegex(catalog.UpdateError, 'hash_invalid'):
                host.change(self.release, self.commit)
        with patch.dict(self.package, size=self.package['size'] + 1):
            with self.assertRaisesRegex(catalog.UpdateError, 'size_invalid'):
                host.change(self.release, self.commit)
        with patch.dict(host.sources, {'update_install.py': host.home / 'update_install.py'}):
            with self.assertRaisesRegex(catalog.UpdateError, 'runtime_mismatch'):
                host.change(self.release, self.commit)
        self.assertEqual(host.snapshot(), self.previous)
        self.systemctl.assert_not_called()

    def test_busy_or_unrecovered_host_remains_available(self):
        host = self.prepare('gateway', 'compose')
        self.status.side_effect = catalog.UpdateError('update_operation_busy')
        with self.assertRaisesRegex(catalog.UpdateError, 'operation_busy'):
            host.change(self.release, self.commit)
        self.assertTrue(host.endpoint.exists())
        host.pending.touch()
        with self.assertRaisesRegex(catalog.UpdateError, 'recovery_incomplete'):
            host.change(self.release, self.commit)
        self.systemctl.assert_not_called()
        self.assertEqual(host.snapshot(), self.previous)

    def test_compose_refuses_old_worker_before_creating_an_image(self):
        host = self.prepare('gateway', 'compose')
        docker = Mock()
        controller = ComposeUpdate('gateway', [], host.state, execute=docker)
        with patch.object(catalog, 'RUNTIME_DIRECTORY', host.home):
            with self.assertRaisesRegex(catalog.UpdateError, 'runtime_mismatch'):
                controller.build(self.archive, self.package, 'base', self.root / 'stage')
        docker.assert_not_called()
        self.assertFalse(host.pending.exists())

    def test_failed_import_restores_previous_runtime_without_adding_distribution(self):
        host = self.prepare('server', 'compose')
        self.assertEqual(host.units, ['modulinkr-compose-updates-server.service'])
        with patch.object(host, 'probe', side_effect=ImportError('dependency')):
            with self.assertRaises(ImportError):
                host.change(self.release, self.commit)
        self.assertEqual(host.snapshot(), self.previous)
        self.systemctl.assert_any_call('start', host.units[0])

    def test_interruption_during_stop_can_restore_an_unavailable_worker(self):
        host = self.prepare('server')
        self.systemctl.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            host.change(self.release, self.commit)
        self.assertTrue(host.backup.exists())
        self.systemctl.side_effect = None
        self.status.side_effect = [ConnectionRefusedError(), None]
        host.change()
        self.assertEqual(host.snapshot(), self.previous)
        self.systemctl.assert_any_call('start', host.units[0])

    def test_shared_native_helpers_are_never_partially_replaced(self):
        host = self.prepare()
        (host.home / 'server_update_worker.py').touch()
        with self.assertRaisesRegex(catalog.UpdateError, 'shared_directory'):
            host.change(self.release, self.commit)
        self.assertFalse(host.backup.exists())

    def test_partial_write_rolls_back(self):
        host = self.prepare()
        def fail(path, content, mode=0o600):
            catalog.write_bytes(path, content, mode)
            if path.name == 'verify_viewer_build.py' and content != self.previous[path.name]:
                raise OSError('partial_write')
        with patch.object(installer, 'write_bytes', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'partial_write'):
                host.change(self.release, self.commit)
        self.assertEqual(host.snapshot(), self.previous)

    def test_interruption_restores_from_disk_and_refuses_a_damaged_backup(self):
        host = self.prepare()
        def interrupt(path, content, mode=0o600):
            catalog.write_bytes(path, content, mode)
            if path.name == 'update_catalog.py':
                raise KeyboardInterrupt
        with patch.object(installer, 'write_bytes', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                host.change(self.release, self.commit)
        self.assertFalse((host.home / 'update_install.py').exists())
        backup = host.backup.read_bytes()
        record = json.loads(backup)
        record['digest'] = '0' * 64
        host.backup.write_bytes(catalog.canonical(record))
        with self.assertRaisesRegex(catalog.UpdateError, 'backup_invalid'):
            host.change()
        host.backup.write_bytes(backup)
        host.change()
        self.assertEqual(host.snapshot(), self.previous)

    def test_failed_restart_reinstalls_previous_worker(self):
        host = self.prepare('server')
        self.status.side_effect = [None, catalog.UpdateError('start_failed'), None]
        with self.assertRaisesRegex(catalog.UpdateError, 'start_failed'):
            host.change(self.release, self.commit)
        self.assertEqual(host.snapshot(), self.previous)
        self.assertEqual(self.status.call_count, 3)

    def test_restore_requires_the_original_application_version(self):
        host = self.prepare()
        host.change(self.release, self.commit)
        host.version.write_text('0.64.2')
        with self.assertRaisesRegex(catalog.UpdateError, 'version_changed'):
            host.change()
        self.check_installed(host)
        (host.home / 'update_catalog.py').write_bytes(b'')
        with self.assertRaisesRegex(catalog.UpdateError, 'runtime_mismatch'):
            self.check_installed(host)

    def test_installer_contains_both_runtime_layouts(self):
        from build_install_bundle import contents
        paths = {name for _, name in contents()}
        self.assertIn('tools/install_update_runtime.py', paths)
        for component in ('gateway', 'server'):
            for mode in ('native', 'compose'):
                for path in catalog.runtime_paths(component, mode, source=ROOT).values():
                    self.assertIn(path.relative_to(ROOT).as_posix(), paths)

