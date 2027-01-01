"""Comprueba la publicación y descarga con firmas y servicios controlados."""

import base64
import copy
import fcntl
from contextlib import nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / path) for path in ('gateway/web', 'gateway/service', 'server')]
from api import configure_proxy, update_distribution, update_routes
import update_catalog
import update_gateway
import installer_server
import update_install
import update_space
import verify_viewer_build
sys.path[:0] = [str(ROOT / 'tools/tests'), str(ROOT / 'tools')]
import release_packages
from viewer_fixture import FILES
from user_permissions import required_permissions


def asset(name, content, *, version='1.2.3', requires=None):
    filename, _, target = update_catalog.COMPONENTS[name]
    package = {'version': version, 'target': target, 'tag': 'v1.2.3-test', 'commit': 'a' * 40,
            'asset': filename, 'size': len(content), 'sha256': hashlib.sha256(content).hexdigest(),
            'requires': requires or {}, 'notes': []}
    if name == 'nodes':
        package['application_sha256'] = hashlib.sha256(b'application').hexdigest()
    return package


class GatewayStartupTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / 'heartbeat.db'
        self.enterContext(patch.object(update_install, 'GATEWAY_BUFFER', path))
        self.db = sqlite3.connect(path)
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE gateway_status(id INTEGER PRIMARY KEY, t_updated REAL)')
        self.db.execute('INSERT INTO gateway_status VALUES(1, 99)')
        self.db.commit()
        self.clock = self.enterContext(patch.object(update_install, 'time'))
        self.clock.time.return_value = 120
        self.clock.monotonic.return_value = 0
        self.pid = '19'
        self.enterContext(patch.object(update_install, 'systemctl', side_effect=self.service))

    def service(self, command, *args):
        return 'active' if command == 'is-active' else self.pid

    def test_waits_until_cold_start_produces_a_new_heartbeat(self):
        def advance(seconds):
            self.clock.monotonic.return_value += seconds
            if self.clock.monotonic.return_value == 16:
                self.db.execute('UPDATE gateway_status SET t_updated=116')
                self.db.commit()

        self.clock.sleep.side_effect = advance
        update_install.healthy(update_install.GATEWAY_UNITS, 100)
        self.assertEqual(self.clock.sleep.call_count, 8)

    def test_stale_heartbeat_times_out(self):
        self.clock.monotonic.side_effect = [0, 6, 60]
        with self.assertRaisesRegex(update_catalog.UpdateError, 'update_gateway_heartbeat_missing'):
            update_install.healthy(update_install.GATEWAY_UNITS, 100)

    def test_restarting_during_wait_fails_immediately(self):
        def restart(seconds):
            if self.clock.sleep.call_count == 4:
                self.pid = '20'

        self.clock.sleep.side_effect = restart
        self.clock.monotonic.side_effect = [0, 6, 60]
        with self.assertRaisesRegex(update_catalog.UpdateError, 'update_health_check_failed'):
            update_install.healthy(update_install.GATEWAY_UNITS, 100)


class GatewayRuntimeTests(unittest.TestCase):
    def test_runtime_directory_is_readable_under_the_installer_umask(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = root / 'assets'
        original = update_install.protected_directory
        lstat = Path.lstat

        def verify(path, *, create=False):
            if path != root:
                original(path, create=create)

        def metadata(path):
            values = list(lstat(path))
            values[stat.ST_UID] = 0
            return os.stat_result(values)

        previous = os.umask(0o077)
        try:
            with patch.object(update_install, 'protected_directory', verify), patch.object(Path, 'lstat', metadata):
                update_install.protected_directory(directory, create=True)
                self.assertEqual(directory.stat().st_mode & 0o777, 0o755)
                directory.chmod(0o700)
                update_install.protected_directory(directory, create=True)
                self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        finally:
            os.umask(previous)

    def test_mqtt_loads_proxy_configuration_without_web_dependencies(self):
        program = """
import os
from pathlib import Path
import sys
import tempfile

class CommunicationsDependencies:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in {'fastapi', 'pydantic', 'pydantic_core'}:
            raise ModuleNotFoundError(f'No module named {name!r}', name=name)

sys.meta_path.insert(0, CommunicationsDependencies())
sys.path.insert(0, sys.argv[1])
with tempfile.TemporaryDirectory() as directory:
    settings_file = Path(directory) / 'proxy.json'
    os.environ['MODULINKR_PROXY_SETTINGS_FILE'] = str(settings_file)
    from mqtt_publisher import MqttPublisher
    from mqtt_identity_service import MqttIdentityService
    import proxy_settings

    assert proxy_settings.load().mode == 'direct'
    settings_file.write_text('{"revision":1,"mode":"manual","host":"proxy.local","port":3128,'
                             '"username":"fixture","password":"synthetic","bypass":["vm.local"]}')
    settings_file.chmod(0o600)
    profile = proxy_settings.load()
    assert profile.credentials() == ('fixture', 'synthetic')
    assert profile.httpx_proxy('https://vm.local') is None
    assert profile.httpx_proxy('https://93.184.216.34') is not None
"""
        result = subprocess.run([sys.executable, '-I', '-B', '-c', program, str(ROOT / 'gateway/service')],
                                capture_output=True, text=True, check=False, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.key = Ed25519PrivateKey.generate()
        self.public = self.directory / 'catalog.pub'
        self.public.write_bytes(self.key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
        self.now = int(time.time())
        self.catalog = {'schema': 1, 'repository': update_catalog.REPOSITORY, 'tag': 'v1.2.3-test',
                        'sequence': 10, 'published_at': self.now, 'expires_at': self.now + 100,
                        'packages': {'gateway': asset('gateway', b'abc'),
                                     'nodes': asset('nodes', b'abc', requires={'gateway': '1.2.3'})}}

    def envelope(self, data):
        payload = update_catalog.canonical(data)
        return update_catalog.canonical({'payload': base64.b64encode(payload).decode(),
                                         'signature': base64.b64encode(self.key.sign(payload)).decode()})

    def verify(self, data=None, **kwargs):
        return update_catalog.verify_catalog(self.envelope(data or self.catalog), self.public, **kwargs)

    def test_stable_and_descriptive_tags_share_the_signed_catalog(self):
        current = copy.deepcopy(self.catalog)
        current['tag'] = 'v1.0.0'
        current['packages']['gateway'].update(tag='v1.0.0', version='1.0.0')
        current['packages']['nodes'].update(tag='v0.65.14-radio-2', version='0.65.14', requires={'gateway': '1.0.0'})
        self.assertEqual(self.verify(current).data, current)
        for tag in ('1.0.0', 'v01.0.0', 'v1.00.0', 'v1.0.00', 'v1.0', 'v1.0.0-', 'v1.0.0-a--b',
                    'v1.0.0-RC', 'v1.0.0+build', 'v1.0.0/other'):
            with self.subTest(tag=tag):
                with self.assertRaisesRegex(update_catalog.UpdateError, 'catalog_invalid'):
                    self.verify(dict(current, tag=tag))
                invalid = copy.deepcopy(current)
                invalid['packages']['gateway']['tag'] = tag
                with self.assertRaisesRegex(update_catalog.UpdateError, 'package_invalid'):
                    self.verify(invalid)
        for field, value in (('version', '1.0'), ('target', 'ubuntu'), ('asset', 'server.tar.gz')):
            invalid = copy.deepcopy(current)
            invalid['packages']['gateway'][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(update_catalog.UpdateError, 'package_invalid'):
                self.verify(invalid)
        with self.assertRaisesRegex(update_catalog.UpdateError, 'catalog_invalid'):
            self.verify(dict(current, repository='sloaiza86/other'))

    def test_gateway_sizes_are_signed_and_preserve_other_component_limits(self):
        catalog = copy.deepcopy(self.catalog)
        catalog['schema'] = 2
        package = catalog['packages']['gateway']
        package.update(size=129 * 1024**2, unpacked_size=257 * 1024**2, file_count=256)
        self.verify(catalog)
        for field in ('size', 'unpacked_size', 'file_count'):
            for value in (True, 0, -1, 2**53, '1', None):
                with self.subTest(field=field, value=value), self.assertRaisesRegex(update_catalog.UpdateError, 'package_invalid'):
                    self.verify(dict(catalog, packages={'gateway': dict(package, **{field: value})}))
        with self.assertRaisesRegex(update_catalog.UpdateError, 'package_invalid'):
            self.verify(dict(catalog, schema=1))
        with self.assertRaisesRegex(update_catalog.UpdateError, 'package_invalid'):
            self.verify(dict(catalog, packages={'gateway': asset('gateway', b'x')}))
        for name in ('server', 'nodes', 'radio'):
            other = asset(name, b'x')
            other['size'] = update_catalog.COMPONENTS[name][1] + 1
            with self.subTest(component=name), self.assertRaisesRegex(update_catalog.UpdateError, 'package_invalid'):
                self.verify(dict(catalog, packages={name: other}))

    def test_release_tool_reads_stable_predecessor_and_checks_its_tag(self):
        release = dict(draft=False, prerelease=False, tag_name='v1.0.0', assets=[dict(name=update_catalog.CATALOG_NAME)])
        catalog = dict(self.catalog, tag='v1.0.0')

        def previous(command, **kwargs):
            if command[1] == 'api':
                self.assertEqual(command[2], '/repos/sloaiza86/modulinkr/releases?per_page=100')
                return Mock(stdout=json.dumps([dict(release, draft=True), dict(release, prerelease=True), release]))
            self.assertEqual(command[1:6], ['release', 'download', 'v1.0.0', '--repo', 'sloaiza86/modulinkr'])
            Path(command[-1]).write_bytes(self.envelope(catalog))

        with patch.object(release_packages.subprocess, 'run', side_effect=previous):
            self.assertEqual(release_packages.previous_release(self.public), catalog)
            catalog['tag'] = 'v1.0.0-different'
            with self.assertRaisesRegex(ValueError, 'tag_mismatch'):
                release_packages.previous_release(self.public)
        with self.assertRaisesRegex(ValueError, 'release_tag_invalid'):
            release_packages.sign(self.directory, 'v1.0.0-', '', {}, self.public, None)

    def test_stable_release_preserves_component_versions_and_advances_sequence(self):
        placeholder = self.directory / 'placeholder'
        placeholder.touch(mode=0o600)
        key = Mock(spec=Ed25519PrivateKey)
        key.sign.side_effect = RuntimeError('stop_before_signing')
        previous = dict(self.catalog, sequence=self.now + 30, packages={
            'gateway': asset('gateway', b'old', version='0.65.14'),
            'radio': asset('radio', b'radio', version='0.5.13')})
        with tarfile.open(self.directory / 'gateway.tar.gz', 'w:gz') as archive:
            for name, body in (('update-runtime.json', b'{}'), ('web/web_service.py', b'new')):
                info = tarfile.TarInfo(name)
                info.size = len(body)
                archive.addfile(info, io.BytesIO(body))
        metadata = {'gateway': {'requires': {}, 'notes': []}}
        with (patch.object(release_packages, 'load_pem_private_key', return_value=key),
              patch.object(release_packages, 'previous_release', return_value=previous)):
            for version in ('0.65.14', '0.65.13'):
                metadata['gateway']['version'] = version
                with self.assertRaisesRegex(ValueError, 'version_invalid'):
                    release_packages.sign(self.directory, 'v1.0.0', 'a' * 40, metadata, self.public, placeholder)
            key.sign.assert_not_called()
            del metadata['gateway']['version']
            with self.assertRaisesRegex(RuntimeError, 'stop_before_signing'):
                release_packages.sign(self.directory, 'v1.0.0', 'a' * 40, metadata, self.public, placeholder)
        candidate = json.loads(key.sign.call_args.args[0])
        self.assertEqual(candidate['schema'], 2)
        self.assertEqual(candidate['packages']['gateway']['unpacked_size'], 5)
        self.assertEqual(candidate['packages']['gateway']['file_count'], 2)
        self.assertEqual(candidate['sequence'], previous['sequence'] + 1)
        self.assertEqual(candidate['packages']['gateway']['version'], '1.0.0')
        self.assertEqual(candidate['packages']['gateway']['tag'], 'v1.0.0')
        self.assertEqual(candidate['packages']['radio'], previous['packages']['radio'])
        self.assertFalse((self.directory / update_catalog.CATALOG_NAME).exists())

    def test_public_release_verifies_package_and_rechecks_cached_files(self):
        package = dict(asset('gateway', b'abc', version='1.0.0'), tag='v1.0.0')
        catalog = dict(self.catalog, tag='v1.0.0', packages={'gateway': package})
        envelope = self.envelope(catalog)
        release = dict(tag_name=catalog['tag'], draft=False, prerelease=False, assets=[
            dict(name=update_catalog.CATALOG_NAME, state='uploaded', id=3, size=len(envelope)),
            dict(name=package['asset'], state='uploaded', id=4, size=3)])
        requests = []

        def respond(request):
            self.assertEqual(request.method, 'GET')
            self.assertNotIn('authorization', request.headers)
            self.assertEqual(request.url.host, 'api.github.com')
            prefix = '/repos/sloaiza86/modulinkr/releases'
            self.assertTrue(request.url.path.startswith(prefix))
            path = request.url.path.removeprefix(prefix)
            requests.append(path)
            if path == '':
                return httpx.Response(200, json=[dict(release, draft=True), dict(release, prerelease=True), release])
            if path == '/assets/3':
                return httpx.Response(200, content=envelope)
            if path == '/tags/v1.0.0':
                return httpx.Response(200, json=release)
            self.assertEqual(path, '/assets/4')
            return httpx.Response(200, content=content)

        with (httpx.Client(transport=httpx.MockTransport(respond)) as http,
              patch.object(update_catalog, 'PUBLIC_KEY', self.public)):
            server = update_distribution.Distribution(update_distribution.GitHubReleases(http), self.directory)
            verified, checked = server.check()
            self.assertEqual(verified.data, catalog)
            self.assertEqual(server.check(), (verified, checked))
            self.assertEqual(requests, ['', '/assets/3'])
            digest = package['sha256']
            with self.assertRaisesRegex(update_catalog.UpdateError, 'package_changed'):
                server.package('gateway', '0' * 64)
            for content, reason in ((b'ab', 'size_invalid'), (b'abcd', 'size_invalid'), (b'bad', 'hash_invalid')):
                with self.subTest(content=content), self.assertRaisesRegex(update_catalog.UpdateError, reason):
                    server.package('gateway', digest)
                self.assertFalse((self.directory / digest).exists())
            content = b'abc'
            path = server.package('gateway', digest)
            self.assertEqual(path.read_bytes(), content)
            count = len(requests)
            self.assertEqual(server.package('gateway', digest), path)
            self.assertEqual(len(requests), count)
            path.write_bytes(b'bad')
            self.assertEqual(server.package('gateway', digest).read_bytes(), content)
            self.assertEqual(requests[count:], ['/tags/v1.0.0', '/assets/4'])
            with patch.object(update_catalog.time, 'time', return_value=catalog['expires_at']):
                with self.assertRaisesRegex(update_catalog.UpdateError, 'expired'):
                    server.check()
                with self.assertRaisesRegex(update_catalog.UpdateError, 'expired'):
                    server.package('gateway', digest)

    def test_unavailable_or_mismatched_release_preserves_the_signed_catalog(self):
        raw = self.envelope(self.catalog)
        with patch.object(update_catalog, 'PUBLIC_KEY', self.public):
            for incoming, reason in ((self.envelope(dict(self.catalog, tag='v1.0.0')), 'tag_invalid'),
                                     (b'x' * (update_catalog.CATALOG_LIMIT + 1), 'catalog_invalid'),
                                     (None, 'unavailable')):
                server = self.distribution(incoming)
                server.catalog_path.write_bytes(raw)
                if incoming is None:
                    server.github.json.return_value = []
                with self.subTest(reason=reason), self.assertRaisesRegex(update_catalog.UpdateError, reason):
                    server.check()
                self.assertEqual(server.catalog_path.read_bytes(), raw)
                self.assertEqual(server.checked_at, 0)

    def test_signature_expires_and_rejects_changes(self):
        self.assertEqual(self.verify().data, self.catalog)
        with self.assertRaisesRegex(update_catalog.UpdateError, 'expired'):
            self.verify(now=self.now + 100)
        self.assertEqual(self.verify(now=self.now + 100, allow_expired=True).data['sequence'], 10)
        with self.assertRaisesRegex(update_catalog.UpdateError, 'untrusted'):
            update_catalog.verify_catalog(self.envelope(self.catalog).replace(b'payload', b'payloax'), self.public)

    def test_replayed_catalog_and_conflict_fail(self):
        previous = self.verify()
        update_catalog.require_newer_catalog(previous, previous)
        for sequence in (9, 10):
            older = copy.deepcopy(self.catalog)
            older['sequence'] = sequence
            older['packages']['gateway']['notes'] = ['Otra publicación']
            with self.assertRaisesRegex(update_catalog.UpdateError, 'older'):
                update_catalog.require_newer_catalog(self.verify(older), previous)

    def stored_catalog(self):
        stored = copy.deepcopy(self.catalog)
        stored['sequence'] -= 1
        stored['packages']['radio'] = dict(asset('radio', b'radio'), asset='another.bin', target='another-board')
        return stored

    def distribution(self, incoming):
        github = Mock()
        github.json.return_value = [dict(tag_name=self.catalog['tag'], draft=False, prerelease=False, assets=[
            dict(name=update_catalog.CATALOG_NAME, state='uploaded', id=3)])]
        github.asset.return_value = nullcontext([incoming])
        return update_distribution.Distribution(github, self.directory)

    def test_server_and_gateway_can_refresh_after_the_radio_package_changes(self):
        old = self.envelope(self.stored_catalog())
        new = self.envelope(self.catalog)
        server = self.distribution(new)
        gateway = self.directory / 'gateway'
        gateway.mkdir()
        local = gateway / update_catalog.CATALOG_NAME
        local.write_bytes(old)
        server.catalog_path.write_bytes(old)
        with (patch.object(update_catalog, 'PUBLIC_KEY', self.public),
              patch.object(update_gateway, 'STATE', gateway),
              patch.object(update_gateway.cloud_runtime, 'request') as request):
            for read in (server.catalog, update_gateway.current_catalog):
                with self.assertRaisesRegex(update_catalog.UpdateError, 'update_package_invalid'):
                    read()
            candidate, when = server.check()
            self.assertEqual(candidate.raw, new)
            self.assertEqual(server.catalog_path.read_bytes(), new)
            request.return_value = dict(checked_at=when, catalog=json.loads(candidate.raw))
            update_gateway.check()
            self.assertEqual(local.read_bytes(), new)
            self.assertEqual(update_gateway.current_catalog().data, self.catalog)
            self.assertEqual(server.catalog().data, self.catalog)
            server.github.asset.assert_called_once_with(3)

    def test_refresh_never_accepts_an_invalid_or_older_catalog(self):
        stored = self.stored_catalog()
        bad_header = dict(stored, repository='another/project')
        tampered = json.loads(self.envelope(stored))
        tampered['payload'] = json.loads(self.envelope(self.catalog))['payload']
        tampered = update_catalog.canonical(tampered)
        old, new = self.envelope(stored), self.envelope(self.catalog)
        scenarios = [
            (old, self.envelope(dict(self.catalog, sequence=8)), 'older'),
            (old, self.envelope(dict(self.catalog, sequence=9)), 'older'),
            (old, self.envelope(dict(stored, sequence=11)), 'package_invalid'),
            (old, self.envelope(dict(self.catalog, published_at=self.now-60, expires_at=self.now-1)), 'expired'),
            (old, tampered, 'untrusted'),
            (tampered, new, 'untrusted'),
            (self.envelope(bad_header), new, 'invalid'),
        ]
        with (patch.object(update_catalog, 'PUBLIC_KEY', self.public),
              patch.object(update_gateway, 'STATE', self.directory),
              patch.object(update_gateway.cloud_runtime, 'request') as request):
            for previous, incoming, reason in scenarios:
                with self.subTest(reason=reason):
                    server = self.distribution(incoming)
                    server.catalog_path.write_bytes(previous)
                    with self.assertRaisesRegex(update_catalog.UpdateError, reason):
                        server.check()
                    self.assertEqual(server.catalog_path.read_bytes(), previous)
                    request.return_value = dict(checked_at=self.now, catalog=json.loads(incoming))
                    with self.assertRaisesRegex(update_catalog.UpdateError, 'update_check_failed'):
                        update_gateway.check()
                    self.assertEqual(server.catalog_path.read_bytes(), previous)

    def test_dependency_must_be_published_and_installed(self):
        package = self.verify().data['packages']['nodes']
        self.assertEqual(update_catalog.unsatisfied(package, {'gateway': '1.2.3+abcdef'}), [])
        self.assertEqual(update_catalog.unsatisfied(package, {'gateway': '1.2.2'}), ['gateway'])
        self.assertEqual(update_catalog.unsatisfied(package, {'gateway': None}), ['gateway'])
        del self.catalog['packages']['gateway']
        with self.assertRaisesRegex(update_catalog.UpdateError, 'dependency_unavailable'):
            self.verify()

    def test_download_promotes_only_verified_complete_data(self):
        path = self.directory / 'asset'
        path.write_bytes(b'previous')
        package = self.catalog['packages']['gateway']
        for response in ([b'ab'], [b'abcd'], [b'xyz']):
            with self.assertRaises(update_catalog.UpdateError):
                update_catalog.download_verified(response, package, path)
            self.assertEqual(path.read_bytes(), b'previous')
        measured = []
        update_catalog.download_verified([b'a', b'bc'], package, path, progress=lambda *value: measured.append(value))
        self.assertEqual(measured, [(1, 3), (3, 3)])
        self.assertTrue(update_catalog.package_matches(path, package))

    def test_archive_rejects_paths_symlinks_and_duplicate_files(self):
        for name, symlink, duplicate in (
            ('../unexpected.py', False, False), ('service/file.py', True, False),
            ('service/file.py', False, True), ('service/.venv/bin/python', False, False),
        ):
            with self.subTest(name=name, symlink=symlink, duplicate=duplicate):
                package = self.directory / 'package.tgz'
                with tarfile.open(package, 'w:gz') as output:
                    entry = tarfile.TarInfo(name)
                    entry.type = tarfile.SYMTYPE if symlink else tarfile.REGTYPE
                    entry.size = 0 if symlink else 3
                    for _ in range(2 if duplicate else 1):
                        output.addfile(entry, io.BytesIO(b'x=1'))
                with self.assertRaisesRegex(update_catalog.UpdateError, 'archive_invalid'):
                    update_install.extract('gateway', package, self.directory / 'unpacked')

    def test_gateway_permissions_distinguish_check_and_install(self):
        self.assertEqual(required_permissions('POST', '/api/updates/check'), ('readings.view',))
        self.assertEqual(required_permissions('POST', '/api/updates/preferences'), ('gateway.configure',))
        for target in ('nodes', 'radio'):
            self.assertEqual(required_permissions('POST', f'/api/updates/prepare/{target}'), ('firmware.install',))
        for target in ('gateway', 'server'):
            for action in ('prepare', 'install'):
                self.assertEqual(required_permissions('POST', f'/api/updates/{action}/{target}'), ('updates.install',))
        self.assertEqual(required_permissions('POST', '/api/updates/schedules'), ('updates.install',))

    def test_gateway_prepares_exact_package_before_launching_installer(self):
        catalog = self.verify()
        package = catalog.data['packages']['gateway']
        digest = package['sha256']
        installer = self.directory / 'start-update'
        installer.touch()
        versions = {'gateway': '1.2.2', 'server': None, 'radio': None}
        client = Mock()
        client.update_package.return_value = nullcontext(iter((b'a', b'bc')))
        operations = Mock()
        with (patch.object(update_gateway, 'STATE', self.directory),
              patch.object(update_gateway, 'RUNTIME', self.directory / 'runtime'),
              patch.object(update_gateway, 'INSTALLER', installer),
              patch.object(update_gateway, 'GATEWAY_UPDATE_SOCKET', None),
              patch.object(update_gateway, 'current_catalog', return_value=catalog),
              patch.object(update_gateway, 'installed_versions', return_value=versions),
              patch.object(update_gateway.cloud_runtime, 'lease', return_value=nullcontext(client)),
              patch.object(update_gateway.subprocess, 'run') as launch,
              patch.dict(sys.modules, maintenanceapi=operations)):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_package_not_downloaded'):
                update_gateway.install_gateway(digest)
            update_gateway.prepare('gateway', digest)
            launch.assert_not_called()
            self.assertTrue(update_gateway.prepared_package('gateway', package))
            with patch.object(update_gateway.time, 'time', return_value=catalog.data['expires_at']):
                self.assertFalse(update_gateway.prepared_package('gateway', package))
            client.update_package.assert_called_once_with('gateway', digest)
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_package_changed'):
                update_gateway.install_gateway('0' * 64)
            update_gateway.install_gateway(digest)
            launch.assert_called_once()
            client.update_package.assert_called_once()
            operations.check_operations.assert_called_once()

    def test_server_install_requires_receipt_and_uses_cached_signed_bytes(self):
        self.catalog['packages']['server'] = asset('server', b'xyz')
        digest = self.catalog['packages']['server']['sha256']
        catalog = self.verify()
        artifact = self.directory / digest
        response = Mock()

        def fetch(path):
            self.assertEqual(path, f'/packages/server/{digest}')
            artifact.write_bytes(b'xyz')
            return response

        client = Mock()
        client.get.side_effect = fetch
        actual_verify = update_catalog.verify_catalog
        with (patch.object(update_install, 'STATE', self.directory),
              patch.object(update_install, 'DISTRIBUTION', self.directory),
              patch.object(update_install, 'server_catalog', return_value=catalog) as fetch_catalog,
              patch.object(update_install, 'verify_catalog', lambda raw: actual_verify(raw, self.public)),
              patch.object(update_install.httpx, 'Client', return_value=nullcontext(client))):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_package_not_downloaded'):
                update_install.server_input(digest)
            transaction = update_install.Transaction('server', action='download', digest=digest)
            update_install.prepare_server(digest, transaction)
            self.assertEqual(update_install.server_input(digest), (catalog, artifact))
            fetch_catalog.assert_called_once()
            client.get.assert_called_once()
            artifact.write_bytes(b'abc')
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_package_not_downloaded'):
                update_install.server_input(digest)
            client.get.assert_called_once()

    def test_gateway_archive_only_accepts_current_viewer_files(self):
        for name in ('web/frontend/dist/index.html', 'web/frontend/dist/assets/app-hash.js',
                     'web/static/rak-onboarding.js', 'web/static/locales/firmware-incidents.es.json'):
            self.assertTrue(update_install.permitted_file('gateway', name), name)
        for name in ('web/frontend/dist/bench-bar.js', 'web/static/index.html',
                     'web/static/mdi/manifest.json', 'web/static/vendor/echarts.min.js'):
            self.assertFalse(update_install.permitted_file('gateway', name), name)

    def test_only_a_verified_automatic_check_emits_available_versions(self):
        envelope = json.loads(self.envelope(self.catalog))
        notify = Mock()
        with (patch.object(update_gateway, 'STATE', self.directory),
              patch.object(update_catalog, 'PUBLIC_KEY', self.public),
              patch.object(update_gateway, 'installed_versions', return_value={'gateway': '1.2.2', 'server': None, 'radio': None}),
              patch.object(update_gateway.netstatus, 'network_state', return_value={'nodes': []}),
              patch.object(update_gateway.cloud_runtime, 'request', return_value={
                  'checked_at': self.now, 'catalog': envelope}) as request):
            update_gateway.check()
            notify.assert_not_called()
            update_gateway.check(notify)
            updates = {row['component']: row for row in notify.call_args.args[0]}
            self.assertTrue(updates['gateway']['newer'])
            self.assertEqual(updates['nodes']['blocked_by'], ['gateway'])
            self.assertFalse(updates['server']['newer'])
            request.return_value['catalog'] = {**envelope, 'signature': 'invalid'}
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_check_failed'):
                update_gateway.check(notify)
            notify.assert_called_once()


class GitHubDistributionTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def client(self, mock):
        http = self.enterContext(httpx.Client(transport=httpx.MockTransport(mock), follow_redirects=True))
        return update_distribution.GitHubReleases(http)

    def test_public_asset_follows_only_one_https_redirect_without_credentials(self):
        def respond(request):
            self.assertNotIn('authorization', request.headers)
            self.assertEqual(request.method, 'GET')
            if request.url.host == 'api.github.com':
                self.assertEqual(request.url.path, '/repos/sloaiza86/modulinkr/releases/assets/1')
                self.assertEqual(request.headers['accept'], 'application/octet-stream')
                return httpx.Response(302, headers={'Location': 'https://release-assets.githubusercontent.com/file'})
            self.assertEqual(request.url.host, 'release-assets.githubusercontent.com')
            return httpx.Response(200, content=b'firmware')

        github = self.client(respond)
        with github.asset(1) as chunks:
            self.assertEqual(b''.join(chunks), b'firmware')

    def test_unexpected_cdn_host_is_rejected(self):
        for url in ('https://other.example/file', 'http://objects.githubusercontent.com/file',
                    'https://user@objects.githubusercontent.com/file', 'https://objects.githubusercontent.com:443/x'):
            mock = Mock(return_value=httpx.Response(302, headers={'Location': url}))
            with self.subTest(url=url), self.assertRaisesRegex(update_catalog.UpdateError, 'redirect_invalid'):
                with self.client(mock).asset(1):
                    self.fail('Se aceptó un destino de descarga no registrado.')
            mock.assert_called_once()

    def test_empty_repository_is_cached_and_refreshed(self):
        mock = Mock(side_effect=lambda request: httpx.Response(200, json=[]))
        server = update_distribution.Distribution(self.client(mock), self.directory)
        with patch.object(update_distribution.time, 'monotonic', return_value=100) as clock:
            first = server.check()
            self.assertIsNone(first[0])
            self.assertFalse(server.catalog_path.exists())
            self.assertEqual(server.check(), first)
            mock.assert_called_once()
            clock.return_value += update_distribution.CHECK_INTERVAL
            self.assertIsNone(server.check()[0])
            self.assertEqual(mock.call_count, 2)

    def test_release_scan_is_bounded_and_skips_drafts(self):
        release = dict(draft=True, prerelease=False, tag_name='v1.0.0', assets=[])
        mock = Mock(side_effect=lambda request: httpx.Response(200, json=[release] * 50))
        server = update_distribution.Distribution(self.client(mock), self.directory)
        self.assertIsNone(server.check()[0])
        self.assertEqual([str(call.args[0].url) for call in mock.call_args_list],
                         [f'https://api.github.com/repos/sloaiza86/modulinkr/releases?per_page=50&page={page}'
                          for page in (1, 2)])

    def test_invalid_asset_id_or_excessive_catalog_size_prevents_download(self):
        mock = Mock()
        server = update_distribution.Distribution(self.client(mock), self.directory)
        for entry in ({'id': True}, {'id': 0}, {'id': 1, 'size': update_catalog.CATALOG_LIMIT + 1}):
            with self.subTest(entry=entry), self.assertRaises(update_catalog.UpdateError):
                server.accept('v1.0.0', entry, None)
        mock.assert_not_called()

    def test_rate_limit_and_timeout_do_not_trigger_a_retry_storm(self):
        for error, delay in ((httpx.Response(429, headers={'Retry-After': '150'}), 150),
                             (httpx.Response(403, headers={'X-RateLimit-Reset': '1220'}), 220),
                             (httpx.Response(503, headers={'Retry-After': 'bad'}), 60),
                             (httpx.ConnectTimeout('timeout'), 60)):
            mock = Mock(side_effect=[error, httpx.Response(200, json=[])])
            server = update_distribution.Distribution(self.client(mock), self.directory)
            with (self.subTest(error=error), patch.object(update_distribution, 'time') as clock):
                clock.time.return_value = 1000
                for stamp in (10, 10 + delay - 1):
                    clock.monotonic.return_value = stamp
                    with self.assertRaisesRegex(update_catalog.UpdateError, 'github_unavailable'):
                        server.check()
                mock.assert_called_once()
                self.assertEqual(server.checked_at, 0)
                clock.monotonic.return_value += 1
                self.assertEqual(server.check(), (None, 1000))

    def test_successful_request_can_exhaust_shared_quota(self):
        mock = Mock(side_effect=[httpx.Response(200, json=[], headers={'X-RateLimit-Remaining': '0',
                                                                     'X-RateLimit-Reset': '1500'}),
                                 httpx.Response(200, content=b'abc')])
        github = self.client(mock)
        with patch.object(update_distribution, 'time') as clock:
            clock.time.return_value = 1000
            clock.monotonic.return_value = 20
            self.assertEqual(github.json('/releases'), [])
            clock.monotonic.return_value += 499
            with self.assertRaisesRegex(update_catalog.UpdateError, 'github_unavailable'), github.asset(2):
                self.fail()
            mock.assert_called_once()
            clock.monotonic.return_value += 1
            with github.asset(2) as chunks:
                self.assertEqual(b''.join(chunks), b'abc')

    def test_hourly_budget_includes_asset_queries(self):
        mock = Mock(side_effect=lambda request: httpx.Response(200, content=b'[]'))
        github = self.client(mock)
        with (patch.object(update_distribution.time, 'monotonic', return_value=3) as clock,
              patch.object(update_distribution, 'API_HOURLY_LIMIT', 2)):
            github.json('/releases')
            with github.asset(1) as chunks:
                self.assertEqual(b''.join(chunks), b'[]')
            with self.assertRaisesRegex(update_catalog.UpdateError, 'github_unavailable'):
                github.json('/releases')
            self.assertEqual(mock.call_count, 2)
            clock.return_value += 3600
            self.assertEqual(github.json('/releases'), [])

    def test_invalid_or_redirected_metadata_is_not_an_empty_repository(self):
        for response in (httpx.Response(301, headers={'Location': 'https://api.github.com/other'}),
                         httpx.Response(404), httpx.Response(200, json={}), httpx.Response(200, json=[None]),
                         httpx.Response(200, content=b'['), httpx.Response(200, content=b' ' * 65 + b'[]')):
            mock = Mock(return_value=response)
            server = update_distribution.Distribution(self.client(mock), self.directory)
            with (self.subTest(response=response), patch.object(update_distribution, 'RELEASES_LIMIT', 64),
                  self.assertRaises(update_catalog.UpdateError)):
                server.check()
            mock.assert_called_once()
            self.assertEqual(server.checked_at, 0)

    def test_github_errors_return_service_unavailable_without_credentials(self):
        github = self.client(Mock(return_value=httpx.Response(404)))
        distribution = update_distribution.Distribution(github, self.directory)
        with (patch.dict(os.environ, {}, clear=True), patch.object(update_distribution, 'GitHubReleases', return_value=github),
              patch.object(update_distribution, 'Distribution', return_value=distribution)):
            app = update_distribution.create_app()
        catalog = next(route.endpoint for route in app.routes if route.path == '/catalog')
        with self.assertRaises(update_distribution.HTTPException) as raised:
            catalog()
        self.assertEqual(raised.exception.status_code, 503)

    def test_public_source_keeps_gateway_permission_checks(self):
        with (patch.object(update_routes, 'principal') as principal,
              patch.object(update_routes, 'local_distribution') as local):
            principal.return_value.require.side_effect = update_routes.ApiError(403, 'permission_denied')
            for endpoint, arguments in ((update_routes.update_catalog, ()),
                                        (update_routes.update_package, ('gateway', 'a' * 64))):
                with self.assertRaises(update_routes.ApiError) as raised:
                    endpoint(*arguments)
                self.assertEqual(raised.exception.status_code, 403)
                principal.return_value.require.assert_called_with('data.read')
            local.assert_not_called()

    def test_native_install_uses_the_package_verifier_and_a_separate_user(self):
        script = (ROOT / 'server/install_update_distribution.sh').read_text()
        unit = (ROOT / 'server/api/systemd/modulinkr-update-distribution.service').read_text()
        self.assertIn("SERVER / 'install_update_distribution.sh'", (ROOT / 'deploy/server/bootstrap.py').read_text())
        self.assertIn('install_package_updates.sh" server "$public_key"', script)
        self.assertIn('update-catalog.pub', script)
        self.assertIn('User=modulinkr-updates', unit)
        self.assertIn('Group=modulinkr-api', unit)
        self.assertIn('--uds /run/modulinkr-updates/api.sock', unit)
        self.assertNotIn('LoadCredential', unit)
        self.assertNotIn('EnvironmentFile', unit)
        self.assertNotIn('UPDATE_GITHUB_', script)


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.runtime = directory / 'runtime'
        self.state = directory / 'state'
        self.runtime.mkdir()
        self.state.mkdir()
        self.unrelated = self.runtime / 'modulinkr_buffer.db'
        self.unrelated.write_bytes(b'measurements')
        self.app = self.runtime / 'web' / 'web_service.py'
        self.app.parent.mkdir()
        self.app.write_text('version = 1\n')
        self.served_build = {('/logout' if name == 'index.html' else '/' + name): body
                             for name, body in FILES.items()}
        helpers = directory / 'libexec'
        helpers.mkdir()
        for name, path in update_catalog.runtime_paths('server', 'native', source=ROOT).items():
            (helpers / name).write_bytes(path.read_bytes())
        (helpers / 'installer_gateway.py').write_bytes((ROOT / 'gateway/service/installer_gateway.py').read_bytes())
        self.enterContext(patch.object(update_catalog, 'RUNTIME_DIRECTORY', helpers))
        self.port_helper = directory / 'modulinkr-web/set_lora_port.sh'
        self.port_helper.parent.mkdir()
        self.port_helper.write_bytes((ROOT / 'gateway/service/set_lora_port.sh').read_bytes())
        self.port_helper.chmod(0o755)
        build_files = {'web/frontend/dist/index.html': self.served_build['/logout'],
                       update_catalog.RUNTIME_MANIFEST: update_catalog.runtime_manifest('gateway', ROOT)}
        build_files.update({f'web/frontend/dist{url}': body for url, body in self.served_build.items()
                            if url.startswith('/assets/')})
        self.published = directory / 'gateway.tar.gz'
        with tarfile.open(self.published, 'w:gz') as output:
            for name, content in ((update_catalog.RUNTIME_MANIFEST, build_files.pop(update_catalog.RUNTIME_MANIFEST)),
                                  ('service/gateway_service.py', b'version = 2\n'),
                                  ('web/web_service.py', b'version = 2\n'),
                                  *build_files.items()):
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                output.addfile(entry, io.BytesIO(content))
        package = asset('gateway', self.published.read_bytes())
        self.catalog = update_catalog.VerifiedCatalog(b'', {'packages': {'gateway': package}})
        self.digest = package['sha256']
        self.commands = []
        self.bacnet_active = False
        self.diagnostics_active = False
        self.enterContext(patch.object(update_install, 'ROOT', self.runtime))
        self.enterContext(patch.object(update_install, 'STATE', self.state))
        self.backup_control = directory / 'backup-control'
        self.enterContext(patch.multiple(update_install, BACKUP_CONTROL=self.backup_control,
                                         protected_directory=lambda path: self.assertEqual(path, directory)))
        self.enterContext(patch.object(update_install, 'safe_target', side_effect=self.local_target))
        self.enterContext(patch.object(update_install, 'systemctl', side_effect=self.systemctl))

    @staticmethod
    def local_target(path, *, create_parent=False):
        if create_parent:
            path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def systemctl(self, command, *arguments):
        self.commands.append((command, *arguments))
        if command == 'show':
            if '--property=LoadState' in arguments:
                return 'not-found'
            if '--property=ActiveState' in arguments:
                if arguments[0] == 'modulinkr-diagnostics.service':
                    return 'active' if self.diagnostics_active else 'inactive'
                return 'active' if self.bacnet_active else 'inactive'
            directory = 'web' if arguments[0] == update_install.GATEWAY_UNITS[1] else 'service'
            return str(self.runtime / directory)
        if command == 'is-active':
            return 'active'

    def viewer_connection(self):
        connection = Mock()

        def getresponse():
            method, path = connection.request.call_args.args
            self.assertEqual(method, 'GET')
            response = io.BytesIO(self.served_build.get(path, b''))
            response.status = 200 if path in self.served_build else 404
            return response

        connection.getresponse.side_effect = getresponse
        return connection

    def test_previous_port_helper_blocks_activation_before_stopping_gateway(self):
        self.port_helper.write_bytes(b'# 0.64.1\n')
        with self.assertRaisesRegex(update_catalog.UpdateError, 'runtime_mismatch'):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')

    def test_old_verifier_is_rejected_before_stopping_gateway(self):
        (update_catalog.RUNTIME_DIRECTORY / 'verify_viewer_build.py').write_bytes(b'# 0.64.1\n')
        with self.assertRaisesRegex(update_catalog.UpdateError, 'runtime_invalid'):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')

    def test_signed_extraction_rejects_excess_before_writing_and_incomplete_total(self):
        with tarfile.open(self.published) as archive:
            total = sum(entry.size for entry in archive)
        staging = self.state / 'short'
        with self.assertRaisesRegex(update_catalog.UpdateError, 'archive_invalid'):
            update_install.extract('gateway', self.published, staging, unpacked_size=1)
        self.assertFalse(staging.exists())
        with self.assertRaisesRegex(update_catalog.UpdateError, 'archive_incomplete'):
            update_install.extract('gateway', self.published, self.state / 'long', unpacked_size=total + 1)
        with self.assertRaisesRegex(update_catalog.UpdateError, 'archive_invalid'):
            update_install.extract('gateway', self.published, self.state / 'count', unpacked_size=total, file_count=1)

    def test_space_loss_after_backup_keeps_services_active(self):
        item = self.catalog.data['packages']['gateway']
        with tarfile.open(self.published) as archive:
            item['unpacked_size'] = sum(entry.size for entry in archive)
            item['file_count'] = len(archive.getmembers())
        with (patch.object(update_install, 'check_activation', side_effect=update_space.SpaceRequired('/opt', 411)),
              self.assertRaises(update_space.SpaceRequired) as caught):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(caught.exception.space, {'volume': '/opt', 'missing_bytes': 411})
        self.assertFalse(any('stop' in cmd for cmd in self.commands))
        self.assertFalse((self.state / 'pending-gateway').exists())
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')

    def test_success_keeps_previous_files_and_preserves_buffer(self):
        with tarfile.open(self.published) as archive:
            self.catalog.data['packages']['gateway']['unpacked_size'] = sum(entry.size for entry in archive)
            self.catalog.data['packages']['gateway']['file_count'] = len(archive.getmembers())
        with (patch.object(update_install, 'healthy') as health,
              patch.object(verify_viewer_build, 'viewer_connection', side_effect=self.viewer_connection)):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(health.call_count, 1)
        self.assertEqual(self.app.read_text(), 'version = 2\n')
        self.assertEqual(update_install.version('gateway'), '1.2.3')
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')
        previous = self.state / 'previous-gateway'
        self.assertEqual((previous / 'backup' / 'web/web_service.py').read_text(), 'version = 1\n')
        self.assertEqual(json.loads((self.state / 'status.json').read_bytes())['phase'], 'completed')

    def test_server_transition_undoes_only_the_permission_migration(self):
        tx = update_install.Transaction('server')
        tx.directory.mkdir()
        db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE management_state(id INTEGER PRIMARY KEY, revision INTEGER, profiles TEXT);
            INSERT INTO management_state VALUES(1,8,'old');
            CREATE TABLE user_metadata(subject TEXT PRIMARY KEY, overrides TEXT);
            INSERT INTO user_metadata VALUES('original','deny');
        """)
        with patch.object(update_install, 'permission_store', side_effect=lambda: nullcontext(db)):
            update_install.save_permissions(tx)
            db.executescript("""
                CREATE TABLE permission_catalog(id INTEGER PRIMARY KEY);
                CREATE TABLE gateway_install_grants(subject TEXT PRIMARY KEY);
                INSERT INTO permission_catalog VALUES(1);
                UPDATE management_state SET revision=9, profiles='new';
                UPDATE user_metadata SET overrides='changed';
                INSERT INTO user_metadata VALUES('additional','keep');
            """)
            with self.assertRaisesRegex(update_catalog.UpdateError, 'database_review_required'):
                update_install.restore_permissions(tx)
            self.assertEqual(db.execute('SELECT count(*) FROM user_metadata').fetchone()[0], 2)
            db.execute("DELETE FROM user_metadata WHERE subject='additional'")
            update_install.restore_permissions(tx)
            self.assertEqual(db.execute('SELECT * FROM management_state').fetchone(), (1, 8, 'old'))
            self.assertEqual(db.execute('SELECT * FROM user_metadata').fetchone(), ('original', 'deny'))
            update_install.save_permissions(tx)

    def test_gateway_transition_restores_paths_and_interpreters_if_start_fails(self):
        units = self.runtime / 'units'
        units.mkdir()
        (self.runtime / 'update-versions').mkdir()
        (self.runtime / 'update-versions/gateway').write_text('0.65.23')
        self.catalog.data['packages']['gateway']['version'] = '1.1.0'
        names = update_install.GATEWAY_FOLDERS
        old = [self.runtime / update_install.legacy_folder(name) for name in names]
        self.app.parent.rename(old[1])
        for source in old:
            binary = source / '.venv/bin/python'
            binary.parent.mkdir(parents=True)
            binary.touch()
            (source / '.venv/bin/tool').write_text(f'#!{binary}\n')
        for name, folder in zip(update_install.GATEWAY_UNITS, old):
            (units / name).write_text(f'[Service]\nWorkingDirectory={folder}\n')
        for unit in ('modulinkr-package-update.service', update_install.RECOVERY_UNIT):
            suffix = ' --recover' if unit == update_install.RECOVERY_UNIT else ''
            (units / unit).write_text(f'[Service]\nExecStart={old[1]}/.venv/bin/python -B '
                                      f'/usr/local/libexec/modulinkr-updates/update_install.py gateway{suffix}\n')
        before = {path: path.read_bytes() for path in units.iterdir()}
        env = self.runtime / 'modulinkr/web.env'
        env.parent.mkdir()
        initial = f'MODULINKR_GUI_V2_DIST={old[1]}/frontend/dist\n'
        env.write_text(initial)
        env.chmod(0o600)
        observations = []

        def health(*_):
            observations.append(self.app.parent.exists())
            if len(observations) == 1:
                self.assertEqual(self.app.read_text(), 'version = 2\n')
                self.assertTrue(all(not path.exists() for path in old))
                self.assertNotIn(str(old[1]), env.read_text())
                self.assertIn(str(self.app.parent), (self.app.parent / '.venv/bin/tool').read_text())
                raise update_catalog.UpdateError('update_health_check_failed')

        def control(command, *args):
            if command == 'show' and '--property=WorkingDirectory' in args and old[1].exists():
                return str(old[update_install.GATEWAY_UNITS.index(args[0])])
            return self.systemctl(command, *args)

        with (patch.multiple(update_install, SYSTEMD_DIRECTORY=units, ETC=self.runtime, protected_directory=lambda p: None,
                             systemctl=control, healthy=health),
              patch.object(update_install.os, 'fchown'),
              patch.object(update_install, 'host_target', side_effect=lambda component, path: self.runtime / path),
              self.assertRaisesRegex(update_catalog.UpdateError, 'health_check_failed')):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(observations, [True, False])
        self.assertEqual({path: path.read_bytes() for path in units.iterdir()}, before)
        self.assertEqual(env.read_text(), initial)
        self.assertEqual((old[1] / 'web_service.py').read_text(), 'version = 1\n')
        self.assertEqual(update_install.version('gateway'), '0.65.23')
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')
        for name, source in zip(names, old):
            self.assertFalse((self.runtime / name).exists())
            self.assertEqual((source / '.venv/bin/tool').read_text(), f'#!{source}/.venv/bin/python\n')

    def test_transition_requires_recent_confirmation_from_the_upgraded_server(self):
        candidate = dict(self.catalog.data['packages']['gateway'], version='1.1.0', requires={'server': '1.1.0'},
                         tag='v1.1.0', commit='a' * 40)
        self.catalog.data.update(tag='v1.1.0', schema=2, sequence=2, packages={'gateway': candidate})
        (self.runtime / 'update-versions').mkdir()
        (self.runtime / 'update-versions/gateway').write_text('0.65.23')
        (self.runtime / update_catalog.CATALOG_NAME).write_bytes(b'{}')
        for version, age, accepted in (('0.65.23', 1, False), ('1.1.0', 310, False), ('1.1.0', 1, True)):
            info = dict(checked_at=int(time.time()) - 3600, attempted_at=int(time.time()) - age, server_version=version)
            (self.runtime / 'observation.json').write_text(json.dumps(info))
            with (self.subTest(version=version, age=age), patch.object(update_install, 'INBOX', self.runtime),
                  patch.object(update_install, 'verify_catalog', return_value=self.catalog)):
                if accepted:
                    result = update_install.direct_input('gateway', self.runtime, 'a' * 40)
                    self.assertEqual(result[2], self.digest)
                else:
                    with self.assertRaisesRegex(update_catalog.UpdateError, 'dependency_required'):
                        update_install.direct_input('gateway', self.runtime, 'a' * 40)

    def test_gateway_update_corrects_boot_order_and_restores_original_units(self):
        directory = self.runtime / 'systemd'
        directory.mkdir()
        original = {}
        for name, script in zip(update_install.GATEWAY_UNITS, ('gateway.sh', 'web.sh')):
            source = (ROOT / 'gateway/service/installer/lib' / script).read_bytes()
            unit = b'[Unit]\n' + source.split(b'[Unit]\n', 1)[1].split(b'\nEOF', 1)[0] + b'\n'
            path = directory / name
            original[path] = unit.replace(b'After=network-online.target\n', b'After=multi-user.target\n')
            path.write_bytes(original[path])
            path.chmod(0o600)
        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', directory),
              patch.object(update_install, 'healthy'),
              patch.object(verify_viewer_build, 'viewer_connection', side_effect=self.viewer_connection)):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
            self.assertEqual(update_install.version('gateway'), '1.2.3')
            for path, content in original.items():
                self.assertEqual(path.read_bytes(), content.replace(b'After=multi-user.target\n',
                                                                    b'After=network-online.target\n'))
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertLess(self.commands.index(('daemon-reload',)),
                            self.commands.index(('start', *update_install.GATEWAY_UNITS)))
            self.assertFalse(update_install.gateway_boot_migration())
            transaction = update_install.Transaction('gateway')
            (self.state / 'previous-gateway').rename(transaction.directory)
            transaction.restore(boot=True)
            self.assertIsNone(update_install.version('gateway'))
            for path, content in original.items():
                self.assertEqual(path.read_bytes(), content)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_gateway_update_leaves_custom_boot_order_alone(self):
        directory = self.runtime / 'systemd'
        directory.mkdir()
        path = directory / update_install.GATEWAY_UNITS[0]
        path.write_text('[Unit]\nAfter=multi-user.target\nWants=network-online.target\n')
        with patch.object(update_install, 'SYSTEMD_DIRECTORY', directory):
            self.assertFalse(update_install.gateway_boot_migration())

    def test_legacy_viewer_unit_migration_is_reverted_with_the_package(self):
        unit_directory = self.runtime / 'systemd'
        override = unit_directory / update_install.GATEWAY_VIEWER_DROP_IN
        extraction = update_install.extract
        viewer = self.runtime / 'web/.venv/bin'
        legacy_override = override.with_name('zz-signed-update-runtime.conf')
        legacy_contents = (f'[Service]\nExecStart=\n'
                           f'ExecStart={viewer}/uvicorn web_service:app --host 0.0.0.0 --port 8443\n')
        legacy_override.parent.mkdir(parents=True)
        legacy_override.write_text(legacy_contents)

        def archive_with_runner(component, artifact, staging, **sizes):
            files = extraction(component, artifact, staging, **sizes)
            (staging / 'web/container_viewer.py').write_text('version = 2\n')
            return files | {'web/container_viewer.py'}

        def systemctl(command, *arguments):
            if '--property=ExecStart' in arguments:
                active_override = max(override.parent.glob('*.conf'))
                exec_start = active_override.read_text().splitlines()[-1].removeprefix('ExecStart=')
                binary = exec_start.split(maxsplit=1)[0]
                return f'{{ path={binary} ; argv[]={exec_start} ; }}'
            return self.systemctl(command, *arguments)

        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', unit_directory),
              patch.object(update_install, 'systemctl', side_effect=systemctl),
              patch.object(update_install, 'extract', side_effect=archive_with_runner),
              patch.object(update_install, 'healthy', side_effect=[update_catalog.UpdateError('health'), None]) as health):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'health'):
                update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(health.call_count, 2)
        self.assertEqual(self.commands.count(('daemon-reload',)), 2)
        self.assertFalse(override.exists())
        self.assertEqual(legacy_override.read_text(), legacy_contents)
        self.assertFalse((self.runtime / 'web/container_viewer.py').exists())
        self.assertEqual(self.app.read_text(), 'version = 1\n')

    def test_failed_health_restores_files_and_preserves_buffer(self):
        with patch.object(update_install, 'healthy', side_effect=[update_catalog.UpdateError('health'), None]):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'health'):
                update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertIsNone(update_install.version('gateway'))
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')
        self.assertFalse((self.runtime / 'web/frontend/dist/index.html').exists())
        self.assertEqual(json.loads((self.state / 'status.json').read_bytes())['phase'], 'rolled_back')

    def test_running_diagnostics_are_restored_with_the_gateway(self):
        self.diagnostics_active = True
        units = (*update_install.GATEWAY_UNITS, 'modulinkr-diagnostics.service')
        with patch.object(update_install, 'healthy', side_effect=[update_catalog.UpdateError('health'), None]) as health:
            with self.assertRaisesRegex(update_catalog.UpdateError, 'health'):
                update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual([tuple(call.args[0]) for call in health.call_args_list], [units, units])
        self.assertEqual(self.commands.count(('stop', *units)), 2)
        self.assertEqual(self.commands.count(('start', *units)), 2)
        self.assertEqual(self.unrelated.read_bytes(), b'measurements')

    def test_running_bacnet_is_included_in_update_and_recovery(self):
        self.bacnet_active = True
        units = (*update_install.GATEWAY_UNITS, update_install.BACNET_UNIT)
        with patch.object(update_install, 'healthy', side_effect=[update_catalog.UpdateError('health'), None]) as health:
            with self.assertRaisesRegex(update_catalog.UpdateError, 'health'):
                update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual([tuple(call.args[0]) for call in health.call_args_list], [units, units])
        self.assertEqual(self.commands.count(('stop', *units)), 2)
        self.assertEqual(self.commands.count(('start', *units)), 2)
        self.assertEqual(json.loads((self.state / 'status.json').read_text())['phase'], 'rolled_back')

    def test_healthy_service_serving_wrong_build_rolls_back(self):
        with (patch.object(update_install, 'healthy') as health,
              patch.object(verify_viewer_build, 'viewer_connection', side_effect=self.viewer_connection)):
            for url, body in (('/logout', b'previous index'), ('/assets/app.css', b'previous style'),
                              ('/assets/app.js', None), ('/assets/new-hash.js', b'previous module')):
                with self.subTest(url=url):
                    previous = self.served_build.pop(url)
                    if body is not None:
                        self.served_build[url] = body
                    with self.assertRaisesRegex(update_catalog.UpdateError, 'update_health_check_failed'):
                        update_install.apply('gateway', self.catalog, self.published, self.digest)
                    self.served_build[url] = previous
                    self.assertEqual(self.app.read_text(), 'version = 1\n')
                    self.assertIsNone(update_install.version('gateway'))
                    self.assertEqual(self.unrelated.read_bytes(), b'measurements')
                    self.assertEqual(json.loads((self.state / 'status.json').read_bytes())['phase'], 'rolled_back')
        self.assertEqual(health.call_count, 8)

    def test_boot_recovery_restores_prepared_journal_without_starting_units(self):
        transaction = update_install.Transaction('gateway', digest=self.digest)
        transaction.directory.mkdir()
        transaction.backup({'web/web_service.py'}, update_install.GATEWAY_UNITS, '2.0.0')
        self.app.write_text('version = 2\n')
        update_install.Transaction('gateway').restore(boot=True)
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertEqual(self.commands, [])
        self.assertFalse(transaction.journal.exists())
        self.assertEqual(json.loads(transaction.status_path.read_text())['sha256'], self.digest)

    def test_native_gateway_honors_the_scheduled_minute_after_a_delayed_start(self):
        self.enterContext(patch.object(update_catalog, 'clock_synchronized', return_value=True))
        due = 1900000020
        request = dict(sha256=self.digest, requested_at=due + 59, scheduled_at=due)
        cache = self.state / 'packages' / self.digest
        cache.mkdir(parents=True)
        (cache / update_catalog.CATALOG_NAME).write_bytes(b'catalog')
        with (patch.object(update_install, 'INBOX', self.state),
              patch.object(update_install, 'verify_catalog', return_value=self.catalog),
              patch.object(update_install.time, 'time', return_value=due + 59) as clock):
            path = self.state / 'gateway-request.json'
            path.write_text(json.dumps(request))
            transaction = update_install.Transaction('gateway')
            self.assertEqual(update_install.gateway_input(transaction)[2], self.digest)
            self.assertEqual(transaction.scheduled_at, due)
            clock.return_value = due + 60
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_schedule_missed'):
                update_install.gateway_input()
            del request['scheduled_at']
            path.write_text(json.dumps(request))
            self.assertEqual(update_install.gateway_input()[2], self.digest)

    def test_pending_database_review_stops_a_second_server_install_after_interruption(self):
        transaction = update_install.Transaction('server', digest='f' * 64)
        transaction.directory.mkdir()
        transaction.backup({'web/web_service.py'}, update_install.SERVER_UNITS, '1.2.2')
        (transaction.directory / 'database-backup').write_text('database-to-review')
        self.app.write_text('version = 2\n')
        catalog, source, digest = self.server_package()
        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', self.runtime / 'units'),
              patch.object(update_install, 'migrate') as migrate, patch.object(update_install, 'healthy')):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_database_review_required'):
                update_install.apply('server', catalog, source, digest)
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertEqual((self.state / update_install.DATABASE_REVIEW).read_text(), 'database-to-review')
        self.assertNotIn('start', [action for action, *_ in self.commands])
        migrate.assert_not_called()

    def test_server_recovery_preserves_backup_and_keeps_services_stopped(self):
        transaction = update_install.Transaction('server')
        transaction.directory.mkdir()
        transaction.backup({'web/web_service.py'}, update_install.SERVER_UNITS, '2.0.0')
        dump = self.state / 'postgres.dump'
        dump.write_bytes(b'dump fixture')
        (transaction.directory / 'database-backup').write_text(str(dump))
        self.app.write_text('version = 2\n')
        transaction.restore()
        self.assertEqual(self.commands, [('stop', *update_install.SERVER_UNITS)])
        self.assertEqual(self.app.read_text(), 'version = 1\n')
        self.assertEqual(dump.read_bytes(), b'dump fixture')
        self.assertEqual((self.state / update_install.DATABASE_REVIEW).read_text(), str(dump))
        self.assertEqual(json.loads((self.state / 'server-status.json').read_bytes())['phase'], 'recovery_required')

    restore_migrations = {
        'db/migrations/017_replacement_history_readers.sql': b'-- Updated reader permissions\n',
        'db/migrations/018_replacement_catalog_receipts.sql': b'-- Updated catalog receipts\n',
        'db/migrations/019_server_availability.sql': b'-- Server availability\n',
        'db/migrations/020_node_health_identity.sql': b'-- Node health identity\n',
        'db/migrations/021_node_activation.sql': b'-- Node activation\n',
    }

    def server_package(self, *, capture=None, optional=False):
        expected = {update_catalog.RUNTIME_MANIFEST: update_catalog.runtime_manifest('server', ROOT),
                    'api/app.py': b'version = 2\n', 'consumer/consumer_service.py': b'version = 2\n',
                    'db/apply_migrations.sh': b'#!/bin/bash\n', 'renew_certificate.py': b'provider = 2\n',
                    'setup_tls.py': b'helpers = 2\n', 'certificate_root_transition.py': b'root_transition = 2\n',
                    update_install.SERVER_TLS_PACKAGE: b'[Service]\nNewUnit=yes\n',
                    update_install.SERVER_ALARM_PACKAGE: b'[Service]\nRuntimeDirectory=modulinkr-alarms\n',
                    'systemd/modulinkr-api.service': b'[Service]\nRuntimeDirectory=modulinkr-diagnostics\n',
                    **self.restore_migrations}
        if optional:
            for name in (*installer_server.REGISTRATION_FILES, 'api/mcp_connect.py', 'api/mcp_registration.py',
                         'api/viewer_address.py',
                         'api/native_external.py', 'api/mcp_service.py', 'api/mcp_install.py', 'api/external_mqtt_service.py',
                         'api/external_mqtt_worker.py', 'api/query_access.py', 'api/external_database.py',
                         'api/configure_proxy.py', 'api/configuration.py'):
                expected[name] = (ROOT / 'server' / name).read_bytes()
            expected['consumer/modbus_command.py'] = (ROOT / 'gateway/service/modbus_command.py').read_bytes()
            expected['api/query_access.sql'] = (ROOT / 'server/api/query_access.sql').read_bytes()
            expected['api/mcp_access.sql'] = b'BEGIN; COMMIT;'
            expected.update(dict.fromkeys(installer_server.SERVER_OPTIONAL_PACKAGES, b'[Service]\nNewUnit=yes\n'))
        if capture is not None:
            expected[update_install.SERVER_BACKUP_CAPTURE] = capture
        source = self.state / 'server.tar.gz'
        with tarfile.open(source, 'w:gz') as output:
            for name, data in expected.items():
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                output.addfile(entry, io.BytesIO(data))
        package = asset('server', source.read_bytes())
        return update_catalog.VerifiedCatalog(b'', {'packages': {'server': package}}), source, package['sha256']

    def network_fixture(self):
        etc = self.state / 'etc'
        rule = etc / update_install.NETWORK_RULE
        rule.parent.mkdir(parents=True)
        actions = 'inspect profile prepare activate confirm status time-status time-save'.split()

        def policy(directory, commands):
            return ''.join(f'web-user ALL=(root) NOPASSWD: /usr/bin/python3 -I {directory}/network_config.py {op}\n'
                           for op in commands).encode()

        original = policy('/usr/local/lib/modulinkr', actions[:6])
        rule.write_bytes(original)
        rule.chmod(0o440)
        expected = policy(self.runtime / 'service', actions)
        self.enterContext(patch.object(update_install, 'ETC', etc))
        self.enterContext(patch.object(update_install.os, 'fchown'))
        self.enterContext(patch.object(update_install, 'host_target', side_effect=lambda component, name: etc / name))
        self.enterContext(patch.object(update_install.pwd, 'getpwnam', return_value=Mock(pw_uid=1001)))
        self.enterContext(patch.object(update_install, 'systemctl', side_effect=lambda *cmd:
            'web-user' if '--property=User' in cmd else self.systemctl(*cmd)))
        extract = update_install.extract

        def with_network(component, source, staging, **sizes):
            files = extract(component, source, staging, **sizes)
            for name in update_install.NETWORK_MODULES:
                (staging / name).write_bytes((ROOT / 'gateway' / name).read_bytes())
            return files | update_install.NETWORK_MODULES

        self.enterContext(patch.object(update_install, 'extract', side_effect=with_network))
        self.enterContext(patch.object(update_install, 'healthy'))
        self.enterContext(patch.object(verify_viewer_build, 'verify_viewer_build'))
        run = self.enterContext(patch.object(update_install, 'run'))
        return rule, original, expected, run

    def test_gateway_installs_eight_exact_commands_and_reverts_the_six_previous_ones(self):
        rule, original, expected, run = self.network_fixture()
        update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(rule.read_bytes(), expected)
        self.assertEqual(stat.S_IMODE(rule.stat().st_mode), 0o440)
        self.assertEqual(run.call_args.args[:2], ('/usr/sbin/visudo', '-cf'))
        transaction = update_install.Transaction('gateway')
        (self.state / 'previous-gateway').rename(transaction.directory)
        transaction.restore(boot=True)
        self.assertEqual(rule.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(rule.stat().st_mode), 0o440)

    def test_gateway_never_overwrites_custom_rules_or_installs_invalid_sudoers(self):
        rule, original, _, run = self.network_fixture()
        rule.chmod(0o600)
        rule.write_bytes(b'custom')
        with self.assertRaisesRegex(update_install.UpdateError, 'network_policy_unknown'):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(rule.read_bytes(), b'custom')
        rule.write_bytes(original)
        run.side_effect = [None, subprocess.CalledProcessError(1, 'visudo')]
        with self.assertRaises(subprocess.CalledProcessError):
            update_install.apply('gateway', self.catalog, self.published, self.digest)
        self.assertEqual(rule.read_bytes(), original)
        self.assertNotIn(('stop', *update_install.GATEWAY_UNITS), self.commands)

    def test_gateway_fails_closed_for_root_and_partial_network_module_sets(self):
        _, _, _, run = self.network_fixture()
        with self.assertRaisesRegex(update_install.UpdateError, 'archive_incomplete'):
            update_install.gateway_network_policy({'service/network_config.py'}, self.state)
        with patch.object(update_install.pwd, 'getpwnam', return_value=Mock(pw_uid=0)):
            with self.assertRaisesRegex(update_install.UpdateError, 'layout_unsupported'):
                update_install.gateway_network_policy(update_install.NETWORK_MODULES, self.state)
        run.assert_not_called()

    def private_api_fixture(self, etc, *, prepared=False):
        self.private_proxy = etc / update_install.API_PROXY
        self.private_proxy.parent.mkdir(parents=True, exist_ok=True)
        self.rules = configure_proxy.MANAGEMENT_LOCATIONS
        current = configure_proxy.proxy_configuration('api.example.test', '/tls/server.pem', '/tls/server.key', 'a' * 64)
        self.custom = '    location = /local-health { return 204; }\n'
        current = current.replace('    location /api/v1/ {', self.custom + '    location /api/v1/ {')
        if not prepared:
            for rule in self.rules:
                current = current.replace(rule, '')
        self.previous_api = current.encode()
        self.private_proxy.write_bytes(self.previous_api)
        self.private_proxy.chmod(0o600)
        self.enterContext(patch.object(update_install, 'ETC', etc))
        self.enterContext(patch.object(update_install, 'host_target', side_effect=lambda component, name: etc / name))
        self.enterContext(patch.object(update_install.os, 'fchown'))
        self.enterContext(patch.object(update_install, 'QUERY_STATE', self.state / 'query-state'))
        self.enterContext(patch.object(update_install, 'protected_directory'))
        self.enterContext(patch.object(update_install.pwd, 'getpwnam', return_value=Mock(pw_uid=os.getuid(),
                                                                                      pw_gid=self.state.stat().st_gid)))
        self.enterContext(patch.object(update_install.os, 'chown'))
        self.enterContext(patch.object(update_install, 'service_account', return_value=os.getuid()))
        self.run_host = self.enterContext(patch.object(update_install, 'run',
            return_value=Mock(stdout=json.dumps(self.rules).encode())))

    def external_fixture(self):
        systemd = self.runtime / 'units'
        etc = self.state / 'etc'
        proxy = etc / update_install.IDENTITY_PROXY
        proxy.parent.mkdir(parents=True)
        proxy.write_bytes(b'previous')
        (etc / 'modulinkr').mkdir()
        owner = self.state / 'installation.json'
        owner.write_text('{"uid":"010203040506","host":"server.example.test"}')
        for path in ('modulinkr/mqtt-mtls.enabled', 'modulinkr/mqtt-endpoint.json',
                     'modulinkr-bootstrap/tls-ca.pem', 'modulinkr/api.env'):
            (etc / path).parent.mkdir(exist_ok=True)
            (etc / path).touch()
        self.enterContext(patch.multiple(update_install, SYSTEMD_DIRECTORY=systemd, ETC=etc, BOOTSTRAP_OWNER=owner))
        self.private_api_fixture(etc)
        self.enterContext(patch.object(update_install.os, 'access', return_value=True))
        self.enterContext(patch.object(update_install.grp, 'getgrnam'))
        self.enterContext(patch.object(update_install, 'database_name', return_value='modulinkr'))
        self.enterContext(patch.object(update_install, 'require_mqtt_disabled'))
        self.enterContext(patch.object(update_install, 'systemctl', side_effect=lambda *cmd:
            'active' if cmd[:2] == ('show', 'nginx.service') else self.systemctl(*cmd)))
        self.enterContext(patch.object(update_install, 'migrate'))
        self.enterContext(patch.object(update_install, 'healthy'))
        database = self.enterContext(patch.object(update_install, 'service_database',
            side_effect=['f', 'f', '', 'modulinkr-query', '', '010203040506|f', 't']))
        probe = self.enterContext(patch.object(update_install, 'external_command', side_effect=[
            b'{"policies":{}}', b'{"proxy":"managed","sql":"provision"}', b'', b'']))
        return systemd, proxy, database, probe

    def test_new_service_account_rollback_never_removes_an_existing_or_reassigned_account(self):
        transaction = update_install.Transaction('server')
        transaction.directory.mkdir()
        with (patch.object(update_install, 'service_account', side_effect=[100, None, 101, 102, 101]),
              patch.object(update_install, 'run') as command):
            update_install.ensure_accounts((update_install.MQTT_UNIT, update_install.MCP_UNIT), transaction)
            self.assertEqual(command.call_args.args[-1], 'modulinkr-mcp')
            self.assertNotIn('--groups', command.call_args.args)
            with self.assertRaisesRegex(update_install.UpdateError, 'account_changed'):
                update_install.remove_new_accounts(transaction)
            command.assert_called_once()
            update_install.remove_new_accounts(transaction)
            self.assertEqual(command.call_args.args, ('/usr/sbin/userdel', 'modulinkr-mcp'))
            self.assertEqual(command.call_count, 2)

    def test_external_mqtt_never_reactivates_an_enabled_store(self):
        path = self.state / 'external-mqtt.sqlite'
        with patch.object(update_install, 'MQTT_STORE', path):
            update_install.require_mqtt_disabled()
            self.assertFalse(path.exists())
            db = sqlite3.connect(path)
            self.addCleanup(db.close)
            db.executescript('CREATE TABLE deployments(enabled INTEGER); INSERT INTO deployments VALUES(0);')
            update_install.require_mqtt_disabled()
            db.executescript('UPDATE deployments SET enabled=1;')
            with self.assertRaisesRegex(update_install.UpdateError, 'already_enabled'):
                update_install.require_mqtt_disabled()
            self.assertEqual(db.execute('SELECT enabled FROM deployments').fetchone(), (1,))

    def test_external_plan_never_overwrites_existing_mcp_configuration(self):
        systemd, proxy, _, _ = self.external_fixture()
        env = update_install.ETC / update_install.MCP_ENV
        env.write_bytes(b'previous')
        with self.assertRaisesRegex(update_install.UpdateError, 'mcp_unprepared'):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual(env.read_bytes(), b'previous')
        self.assertEqual(proxy.read_bytes(), b'previous')
        self.assertFalse(systemd.exists())

    def test_server_installs_missing_supervisors_with_recovery_and_disabled_binding(self):
        systemd, proxy, database, probe = self.external_fixture()
        update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual(proxy.read_text(), 'managed')
        env = update_install.ETC / update_install.MCP_ENV
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        self.assertEqual(env.read_text().splitlines(), ['MODULINKR_API_DB_NAME=modulinkr', 'MODULINKR_MCP_PORT=8082',
                                                        'MODULINKR_MCP_DEPLOYMENT=010203040506'])
        database.assert_any_call('postgres', (ROOT / 'server/api/query_access.sql').read_text())
        database.assert_any_call('postgres', 'provision')
        database.assert_any_call('modulinkr-mcp', 'SELECT deployment,enabled FROM modulinkr_mcp.service')
        self.assertEqual(database.call_args.args[0], 'modulinkr-api')
        self.assertIn('NOT EXISTS', database.call_args.args[1])
        self.assertEqual(stat.S_IMODE(update_install.QUERY_STATE.stat().st_mode), 0o711)
        self.assertEqual(stat.S_IMODE(self.private_proxy.stat().st_mode), 0o600)
        current = self.private_proxy.read_text()
        for rule in self.rules:
            self.assertEqual(current.count(rule), 1)
            current = current.replace(rule, '')
        self.assertEqual(current.encode(), self.previous_api)
        self.assertEqual(self.commands.count(('reload', 'nginx.service')), 1)
        self.assertEqual([call.args[1] for call in probe.call_args_list], ['plan', 'plan', 'check', 'check'])
        for unit in (*update_install.EXTERNAL_ACCOUNTS, installer_server.REGISTRATION_UNIT):
            self.assertTrue((systemd / unit).is_file())
            self.assertIn(b'postgres-review', (systemd / (unit + '.d/package-recovery.conf')).read_bytes())
            for action in ('enable', 'start'):
                self.assertTrue(any(cmd[0] == action and unit in cmd for cmd in self.commands))
        self.assertFalse((systemd / 'modulinkr-monitor.service').exists())

    def test_private_api_adds_only_missing_locations_and_refuses_conflicts(self):
        self.private_api_fixture(self.state / 'etc')
        partial = self.previous_api.replace(self.custom.encode(), self.rules[1].encode() + self.custom.encode())
        merged = update_install.merge_api_locations(partial, self.rules)
        self.assertEqual(update_install.merge_api_locations(merged, self.rules), merged)
        for rule in self.rules:
            self.assertEqual(merged.count(rule.encode()), 1)
        for conflict in (partial.replace(b'GET PUT', b'GET'), partial.replace(b'ssl_verify_client on;', b''),
                         partial.replace(b'    location /api/v1/ {', b'    location /custom/ {')):
            with self.assertRaisesRegex(update_install.UpdateError, 'api_proxy'):
                update_install.merge_api_locations(conflict, self.rules)

    def test_missing_query_service_with_clients_is_not_implicitly_enabled(self):
        systemd, proxy, database, _ = self.external_fixture()
        database.side_effect = ['f', 't', 't']
        with self.assertRaisesRegex(update_install.UpdateError, 'clients_require_review'):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual(proxy.read_bytes(), b'previous')
        self.assertEqual(self.private_proxy.read_bytes(), self.previous_api)
        self.assertFalse((systemd / update_install.QUERY_UNIT).exists())
        self.assertFalse(update_install.QUERY_STATE.exists())

    def test_invalid_nginx_candidate_reverts_before_migration(self):
        systemd, _, _, _ = self.external_fixture()
        def execute(*args, **kwargs):
            if args[0] == '/usr/sbin/nginx' and self.private_proxy.read_bytes() != self.previous_api:
                raise subprocess.CalledProcessError(1, args)
            return Mock(stdout=json.dumps(self.rules).encode())
        self.run_host.side_effect = execute
        with self.assertRaises(subprocess.CalledProcessError):
            update_install.apply('server', *self.server_package(optional=True))
        update_install.migrate.assert_not_called()
        self.assertEqual(self.private_proxy.read_bytes(), self.previous_api)
        self.assertEqual(stat.S_IMODE(self.private_proxy.stat().st_mode), 0o600)
        self.assertFalse(update_install.QUERY_STATE.exists())
        self.assertFalse((systemd / update_install.QUERY_UNIT).exists())

    def test_query_without_fresh_heartbeat_keeps_database_review_and_restores_files(self):
        systemd, proxy, database, _ = self.external_fixture()
        def migrate(staging, transaction, digest):
            (transaction.directory / 'database-backup').write_bytes(b'retained')
        update_install.migrate.side_effect = migrate
        database.side_effect = ['f', 'f', '', 'modulinkr-query', '', '010203040506|f'] + ['f'] * 10
        with patch.object(update_install.time, 'sleep'), self.assertRaisesRegex(update_install.UpdateError, 'query_not_ready'):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual((self.state / update_install.DATABASE_REVIEW).read_bytes(), b'retained')
        self.assertFalse((systemd / update_install.QUERY_UNIT).exists())
        self.assertFalse((systemd / update_install.QUERY_RECOVERY).exists())
        self.assertEqual(self.private_proxy.read_bytes(), self.previous_api)
        self.assertEqual(proxy.read_bytes(), b'previous')
        self.assertIn(('disable', update_install.QUERY_UNIT), self.commands)
        self.assertNotIn(('start', *update_install.SERVER_UNITS), self.commands)

    def test_query_state_rejects_symbolic_link(self):
        self.external_fixture()
        update_install.QUERY_STATE.symlink_to(self.runtime)
        with self.assertRaisesRegex(update_install.UpdateError, 'state_untrusted'):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertFalse(any(cmd[0] == 'stop' for cmd in self.commands))

    def test_api_repair_runs_without_provisioning_existing_active_services(self):
        systemd, proxy, database, probe = self.external_fixture()
        systemd.mkdir(exist_ok=True)
        for unit in update_install.EXTERNAL_ACCOUNTS:
            (systemd / unit).write_text('previous')
        update_install.QUERY_STATE.mkdir()
        update_install.QUERY_STATE.chmod(0o711)
        key = update_install.QUERY_STATE / 'host-key'
        key.write_bytes(b'preserved')
        key.chmod(0o600)
        database.side_effect = ['010203040506|https://server.example.test/realms/modulinkr', 't', 'modulinkr-query', 't']
        probe.side_effect = [b'{"proxy":"managed","sql":"unused"}']
        def active(command, *args):
            if command == 'show' and '--property=ActiveState' in args and (
                    args[0] in update_install.EXTERNAL_ACCOUNTS or args[0] == 'nginx.service'):
                return 'active'
            return self.systemctl(command, *args)
        with patch.object(update_install, 'systemctl', side_effect=active):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual(proxy.read_bytes(), b'managed')
        self.assertEqual(key.read_bytes(), b'preserved')
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(probe.call_args.args[1:], ('plan', update_install.MCP_UNIT, ('010203040506', 'server.example.test')))
        self.assertIn(installer_server.REGISTRATION_UNIT, update_install.healthy.call_args.args[0])
        self.assertFalse(any(cmd[0] == 'enable' and set(cmd[1:]) & set(update_install.EXTERNAL_ACCOUNTS)
                             for cmd in self.commands))
        self.assertIn(update_install.QUERY_UNIT, update_install.healthy.call_args.args[0])
        self.assertNotIn('NOT EXISTS', database.call_args.args[1])
        self.assertEqual(self.commands.count(('reload', 'nginx.service')), 1)
        for rule in self.rules:
            self.assertEqual(self.private_proxy.read_text().count(rule), 1)

    def test_query_dependencies_are_checked_before_stopping_services(self):
        _, _, database, _ = self.external_fixture()
        self.run_host.side_effect = subprocess.CalledProcessError(1, 'python')
        with self.assertRaisesRegex(update_install.UpdateError, 'query_dependencies_missing'):
            update_install.apply('server', *self.server_package(optional=True))
        database.assert_not_called()
        self.assertFalse(any(cmd[0] == 'stop' for cmd in self.commands))

    def test_server_preflight_refuses_missing_dependencies_before_stopping(self):
        systemd, proxy, _, probe = self.external_fixture()
        probe.side_effect = update_install.UpdateError('update_external_mcp_unprepared')
        with self.assertRaisesRegex(update_install.UpdateError, 'mcp_unprepared'):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual(proxy.read_bytes(), b'previous')
        self.assertFalse(any(cmd[0] == 'stop' for cmd in self.commands))
        self.assertFalse(systemd.exists())

    def test_server_failure_restores_proxy_and_removes_only_new_units(self):
        systemd, proxy, _, probe = self.external_fixture()
        probe.side_effect = [b'{"policies":{}}', b'{"proxy":"managed","sql":"provision"}',
                             update_install.UpdateError('update_external_mqtt_not_ready')]
        with self.assertRaisesRegex(update_install.UpdateError, 'mqtt_not_ready'):
            update_install.apply('server', *self.server_package(optional=True))
        self.assertEqual(proxy.read_bytes(), b'previous')
        self.assertFalse((update_install.ETC / update_install.MCP_ENV).exists())
        self.assertEqual(self.private_proxy.read_bytes(), self.previous_api)
        self.assertFalse(update_install.QUERY_STATE.exists())
        for unit in (*update_install.EXTERNAL_ACCOUNTS, installer_server.REGISTRATION_UNIT):
            self.assertFalse((systemd / unit).exists())
            self.assertFalse((systemd / (unit + '.d/package-recovery.conf')).exists())
            self.assertIn(('disable', unit), self.commands)
        self.assertEqual(self.commands.count(('reload', 'nginx.service')), 1)

    def test_server_refresh_keeps_optional_installed_units_and_their_activation(self):
        catalog, source, digest = self.server_package(optional=True)
        systemd = self.runtime / 'systemd-files'
        systemd.mkdir()
        self.private_api_fixture(self.state / 'etc', prepared=True)
        update_install.QUERY_STATE.mkdir()
        update_install.QUERY_STATE.chmod(0o711)
        identity = update_install.QUERY_STATE / 'host-key'
        identity.write_bytes(b'unchanged')
        identity.chmod(0o600)
        database = self.enterContext(patch.object(update_install, 'service_database',
            side_effect=['010203040506|https://server.example.test/realms/modulinkr', 't', 'modulinkr-query']))
        (update_install.ETC / update_install.IDENTITY_PROXY).write_bytes(b'managed')
        self.enterContext(patch.object(update_install, 'external_command', return_value=b'{"proxy":"managed"}'))
        active, inactive, absent, mcp, registration = installer_server.SERVER_OPTIONAL_UNITS
        self.assertEqual(mcp, 'modulinkr-external-mcp.service')
        for unit in (active, inactive, mcp, registration):
            (systemd / unit).write_text('previous')
        def control(command, *args):
            if command == 'show' and args[0] in (active, mcp):
                return 'active'
            return self.systemctl(command, *args)
        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', systemd), patch.object(update_install, 'migrate'),
              patch.object(update_install, 'systemctl', side_effect=control), patch.object(update_install, 'healthy') as health):
            update_install.apply('server', catalog, source, digest)
        for unit in (active, inactive, mcp, registration):
            self.assertIn('NewUnit=yes', (systemd / unit).read_text())
        self.assertFalse((systemd / absent).exists())
        self.assertNotIn(('reload', 'nginx.service'), self.commands)
        self.assertEqual(self.private_proxy.read_bytes(), self.previous_api)
        self.assertEqual(identity.read_bytes(), b'unchanged')
        self.assertIn(b'postgres-review', (systemd / update_install.QUERY_RECOVERY).read_bytes())
        self.assertEqual(database.call_count, 3)
        self.assertFalse(any(inactive in cmd or registration in cmd for cmd in self.commands if cmd[0] in ('enable', 'start', 'stop')))
        self.assertEqual(health.call_args.args[0], (*update_install.SERVER_UNITS, active, mcp, update_install.SERVER_TLS_UNIT))
        self.assertEqual((self.runtime / 'api/query_access.sql').read_bytes(),
                         (ROOT / 'server/api/query_access.sql').read_bytes())
        self.assertEqual((self.runtime / 'api/mcp_access.sql').read_text(), 'BEGIN; COMMIT;')
        self.assertFalse((self.runtime / 'systemd').exists())

    def test_server_update_installs_and_enables_the_certificate_worker(self):
        catalog, source, digest = self.server_package()
        systemd = self.runtime / 'systemd-files'
        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', systemd), patch.object(update_install, 'migrate'),
              patch.object(update_install, 'healthy') as health):
            update_install.apply('server', catalog, source, digest)
        tls_unit = update_install.SERVER_TLS_UNIT
        self.assertEqual((self.runtime / 'server-tls/renew_certificate.py').read_bytes(), b'provider = 2\n')
        self.assertEqual((self.runtime / 'server-tls/setup_tls.py').stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.runtime / 'server-tls/certificate_root_transition.py').read_bytes(), b'root_transition = 2\n')
        self.assertEqual((systemd / tls_unit).read_bytes(), b'[Service]\nNewUnit=yes\n')
        self.assertIn('RuntimeDirectory=modulinkr-alarms', (systemd / update_install.SERVER_ALARM_UNIT).read_text())
        self.assertIn('RuntimeDirectory=modulinkr-diagnostics', (systemd / 'modulinkr-api.service').read_text())
        self.assertIn(b'ExecCondition=', (systemd / update_install.SERVER_TLS_DROP_IN).read_bytes())
        self.assertIn(('enable', tls_unit), self.commands)
        self.assertIn(('start', *update_install.SERVER_UNITS, tls_unit), self.commands)
        self.assertEqual(health.call_args.args[0], (*update_install.SERVER_UNITS, tls_unit))
        for name, contents in self.restore_migrations.items():
            self.assertEqual((self.runtime / name).read_bytes(), contents)
        self.assertFalse((self.runtime / 'db/apply_migrations.sh').exists())

    def test_server_update_rolls_back_the_enrolled_capture_executable(self):
        candidate = b'def check_ssh_configuration():\n    pass\n'
        catalog, source, digest = self.server_package(capture=candidate)
        previous = self.runtime / update_install.SERVER_BACKUP_CAPTURE
        previous.parent.mkdir()
        previous.write_bytes(b'# previous executable\n')
        previous.chmod(0o755)
        config = self.runtime / 'ssh.conf'
        config.write_bytes(b'current restriction\n')
        config.chmod(0o644)
        key = self.runtime / 'authorized.keys'
        key.write_bytes(b'current authorization\n')

        def verify_candidate(*_):
            if health.call_count > 1:
                return
            self.assertEqual(previous.read_bytes(), candidate)
            self.assertEqual(previous.stat().st_mode & 0o777, 0o755)
            raise update_catalog.UpdateError('update_health_check_failed')

        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', self.runtime / 'units'),
              patch.object(update_install, 'SERVER_BACKUP_SSH', config), patch.object(update_install, 'migrate'),
              patch.object(update_install, 'healthy', side_effect=verify_candidate) as health):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_health_check_failed'):
                update_install.apply('server', catalog, source, digest)
        self.assertEqual(previous.read_bytes(), b'# previous executable\n')
        self.assertEqual(previous.stat().st_mode & 0o777, 0o755)
        self.assertEqual(config.read_bytes(), b'current restriction\n')
        self.assertEqual(key.read_bytes(), b'current authorization\n')

    def test_server_update_does_not_provision_capture_without_an_existing_grant(self):
        catalog, source, digest = self.server_package(capture=b'def check_ssh_configuration():\n    pass\n')
        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', self.runtime / 'units'),
              patch.object(update_install, 'SERVER_BACKUP_SSH', self.runtime / 'missing-ssh.conf'),
              patch.object(update_install, 'migrate'), patch.object(update_install, 'healthy')):
            update_install.apply('server', catalog, source, digest)
        self.assertFalse((self.runtime / update_install.SERVER_BACKUP_CAPTURE).exists())

    def test_server_update_rejects_unprepared_ssh_before_migration(self):
        catalog, source, digest = self.server_package(capture=b'def check_ssh_configuration():\n    raise ValueError\n')
        previous = self.runtime / update_install.SERVER_BACKUP_CAPTURE
        previous.parent.mkdir()
        previous.write_bytes(b'# previous executable\n')
        previous.chmod(0o755)
        config = self.runtime / 'ssh.conf'
        config.write_bytes(b'configuration without required authentication info\n')
        config.chmod(0o644)
        with (patch.object(update_install, 'SERVER_BACKUP_SSH', config), patch.object(update_install, 'migrate') as migrate):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_backup_access_unprepared'):
                update_install.apply('server', catalog, source, digest)
        migrate.assert_not_called()
        self.assertEqual(self.commands, [])
        self.assertEqual(previous.read_bytes(), b'# previous executable\n')

    def test_server_update_rejects_active_or_interrupted_backup_before_mutation(self):
        catalog, source, digest = self.server_package()
        self.backup_control.mkdir(mode=0o700)
        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', self.runtime / 'units'),
              patch.object(update_install, 'migrate') as migrate,
              patch.object(update_install, 'healthy')):
            with (self.backup_control / 'lock').open('xb') as lock:
                (self.backup_control / 'lock').chmod(0o600)
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(update_catalog.UpdateError, 'update_operation_busy'):
                    update_install.apply('server', catalog, source, digest)
            for name in ('resume.json', 'transaction', 'transaction-committed'):
                with self.subTest(name=name):
                    receipt = self.backup_control / name
                    receipt.touch(mode=0o600)
                    try:
                        with self.assertRaisesRegex(update_catalog.UpdateError, 'update_operation_busy'):
                            update_install.apply('server', catalog, source, digest)
                    finally:
                        receipt.unlink()
            self.assertEqual(self.commands, [])
            self.assertFalse((self.runtime / 'api/app.py').exists())
            self.assertFalse(update_install.Transaction('server').journal.exists())
            migrate.assert_not_called()

            def verify_lock(_staging, _transaction, _digest):
                with (self.backup_control / 'lock').open('rb') as lock:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

            migrate.side_effect = verify_lock
            update_install.apply('server', catalog, source, digest)
            migrate.assert_called_once()
            self.assertTrue((self.runtime / 'api/app.py').is_file())

    def test_server_boot_recovery_requires_backup_lock_only_with_journal(self):
        transaction = update_install.Transaction('server')
        argv = ['update_install.py', 'server', '--recover']
        with (patch.object(update_install, 'protected_directory'),
              patch.object(update_install.os, 'geteuid', return_value=0),
              patch.object(sys, 'argv', argv),
              patch.object(update_install.Transaction, 'restore') as restore,
              patch.object(update_install, 'locked_server_backup',
                           side_effect=update_catalog.UpdateError('update_operation_busy')) as guard):
            update_install.main()
            restore.assert_called_once_with(boot=True)
            guard.assert_not_called()
            transaction.directory.mkdir()
            transaction.journal.write_text('{}')
            restore.reset_mock()
            with self.assertRaisesRegex(update_catalog.UpdateError, 'update_operation_busy'):
                update_install.main()
            guard.assert_called_once()
            restore.assert_not_called()

    def test_server_update_undoes_certificate_worker_enable_on_failure(self):
        catalog, source, digest = self.server_package()
        previous, *added = (self.runtime / name for name in self.restore_migrations)
        previous.parent.mkdir(parents=True)
        previous.write_bytes(b'-- Previous reader permissions\n')
        systemd = self.runtime / 'systemd-files'
        unit = update_install.SERVER_TLS_UNIT
        def control(command, *args):
            if (command, *args) == ('show', unit, '--property=ActiveState', '--value'):
                self.commands.append((command, *args))
                return 'active' if ('start', *update_install.SERVER_UNITS, unit) in self.commands else 'inactive'
            return self.systemctl(command, *args)

        with (patch.object(update_install, 'SYSTEMD_DIRECTORY', systemd), patch.object(update_install, 'migrate'),
              patch.object(update_install, 'systemctl', side_effect=control),
              patch.object(update_install, 'healthy', side_effect=[update_catalog.UpdateError('worker_unavailable'), None])):
            with self.assertRaisesRegex(update_catalog.UpdateError, 'worker_unavailable'):
                update_install.apply('server', catalog, source, digest)
        self.assertIn(('stop', unit), self.commands)
        self.assertIn(('disable', unit), self.commands)
        self.assertEqual(self.commands.count(('daemon-reload',)), 2)
        self.assertFalse((systemd / unit).exists())
        self.assertFalse((systemd / update_install.SERVER_TLS_DROP_IN).exists())
        self.assertFalse((self.runtime / 'server-tls/setup_tls.py').exists())
        self.assertFalse((self.runtime / 'server-tls/certificate_root_transition.py').exists())
        self.assertEqual(previous.read_bytes(), b'-- Previous reader permissions\n')
        for migration in added:
            self.assertFalse(migration.exists())
        self.assertIsNone(update_install.version('server'))
        self.assertEqual(json.loads((self.state / 'server-status.json').read_text())['phase'], 'rolled_back')


if __name__ == '__main__':
    unittest.main()
