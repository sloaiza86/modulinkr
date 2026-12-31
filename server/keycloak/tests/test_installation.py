"""Comprueba preparación y repetición del instalador sin modificar el sistema real."""
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from keycloak.artifacts import pinned_release
from keycloak.installation import (
    CACHE_DIR, CONFIG_DIR, DATABASE, Installer, RUNTIME_DIR, SERVICE_USER, STATE_DIR,
    System, UNIT_FILE, hostname, runtime_configuration, select_cluster, service_unit,
)


class FakeSystem(System):
    def __init__(self, root):
        super().__init__(root)
        self.calls = []
        self.role = None
        self.database = None
        self.password = None
        self.user = False
        self.active = False
        self.enabled = False
        self.build_failure = False
        self.preflight_failure = False
        self.memberships = '0'
        self.postgresql_port = 5432
        self.service_uid = os.geteuid() or 10001
        self.service_gid = os.getegid() if os.geteuid() else 10001
        self.path(UNIT_FILE.parent).mkdir(parents=True)

    def require_root(self):
        pass

    def facts(self):
        if self.preflight_failure:
            raise ValueError('identity_memory_below_installation_budget')
        return {'ubuntu': '24.04', 'available_memory_bytes': 3_000_000_000,
                'free_storage_bytes': 10_000_000_000, 'postgresql_port': self.postgresql_port}

    def free_port(self, port):
        return port != 9080

    def run(self, arguments, *, data=None, environment=None, visible=False, check=True):
        self.calls.append((arguments, data, environment))
        output, code = '', 0
        if arguments[:2] == ['systemctl', 'is-active']:
            code = 0 if self.active else 3
        elif arguments[:2] == ['systemctl', 'is-enabled']:
            code = 0 if self.enabled else 1
        elif arguments[:2] == ['getent', 'passwd']:
            output = f'{SERVICE_USER}:x:{self.service_uid}:{self.service_gid}::{STATE_DIR}/data:/usr/sbin/nologin\n'
            code = 0 if self.user else 2
        elif arguments[0] == 'useradd':
            self.user = True
        elif arguments[:2] == ['id', '-u']:
            output = str(self.service_uid)
        elif arguments[:2] == ['id', '-g']:
            output = str(self.service_gid)
        elif arguments[0] == 'dpkg-query':
            output = '/usr/lib/jvm/java-21-openjdk-amd64/bin/java\n'
        elif 'build' in arguments:
            if self.build_failure:
                raise ValueError('identity_command_failed:runuser')
        elif data is not None and 'psql' in arguments:
            if data.startswith('SELECT row_to_json'):
                output = json.dumps(self.role) if self.role is not None else ''
            elif data.startswith('SELECT json_build_object'):
                output = json.dumps(self.database) if self.database is not None else ''
            elif data.startswith('SELECT count'):
                output = self.memberships
            elif data.startswith('CREATE ROLE'):
                self.password = data.split("PASSWORD '", 1)[1].split("'", 1)[0]
                self.role = dict(rolsuper=False, rolcreatedb=False, rolcreaterole=False,
                                 rolreplication=False, rolbypassrls=False, rolcanlogin=True)
            elif data.startswith('CREATE DATABASE'):
                self.database = {'owner': DATABASE}
        elif arguments[0] == 'psql':
            if environment.get('PGPASSWORD') != self.password:
                raise ValueError('identity_command_failed:psql')
            output = '1\n'
        elif arguments[0] not in ('apt-get', 'systemctl'):
            raise AssertionError(arguments)
        if check and code:
            raise ValueError('identity_command_failed:' + arguments[0])
        return SimpleNamespace(returncode=code, stdout=output)


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.system = FakeSystem(self.root)
        self.archive = self.root / 'distribution.tar.gz'
        release = pinned_release()
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name, body in {'bin/kc.sh': b'#!/bin/sh\n', 'LICENSE.txt': b'license\n'}.items():
                info = tarfile.TarInfo(release.directory + '/' + name)
                info.mode = 0o755 if name.endswith('.sh') else 0o644
                info.size = len(body)
                archive.addfile(info, io.BytesIO(body))
        self.release = replace(release, size=self.archive.stat().st_size,
                               sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest())
        self.installer = Installer(self.system, self.release)

    def install(self, host='identity.example.com'):
        return self.installer.install(host, self.archive)

    def test_installs_private_runtime_without_enabling_starting_or_publishing(self):
        result = self.install()
        self.assertEqual(result['state'], 'runtime_installed')
        self.assertEqual(result['activation'], 'pending')
        self.assertEqual(result['http_port'], 9081)
        config = self.system.path(CONFIG_DIR / 'keycloak.conf').read_text()
        self.assertIn('http-host=127.0.0.1', config)
        self.assertIn('http-management-host=127.0.0.1', config)
        self.assertNotIn(self.system.password, config)
        secret = self.system.path(CONFIG_DIR / 'runtime.env')
        self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
        unit = self.system.path(UNIT_FILE).read_text()
        self.assertNotIn(self.system.password, unit)
        self.assertIn('MemoryMax=640M', unit)
        self.assertIn('MemorySwapMax=768M', unit)
        for args, data, environment in self.system.calls:
            self.assertNotIn(self.system.password, ' '.join(args))
            self.assertFalse(args[0] == 'systemctl' and any(item in args for item in ('start', 'enable', 'restart')))
            self.assertFalse(args[0] == 'nginx')
        runtime = self.system.path(RUNTIME_DIR / 'current')
        self.assertTrue(runtime.is_symlink())
        self.assertEqual((runtime / 'data').resolve(), self.system.path(STATE_DIR / 'data').resolve())
        self.assertFalse(self.system.path('/etc/nginx').exists())

    def test_repeat_preserves_password_database_data_and_runtime(self):
        first = self.install()
        secret = self.system.path(CONFIG_DIR / 'runtime.env').read_bytes()
        data = self.system.path(STATE_DIR / 'data/keep')
        data.write_text('persistent')
        calls_before = len([args for args, _, _ in self.system.calls if 'build' in args])
        second = self.install()
        self.assertEqual(first, second)
        self.assertEqual(self.system.path(CONFIG_DIR / 'runtime.env').read_bytes(), secret)
        self.assertEqual(data.read_text(), 'persistent')
        self.assertEqual(len([args for args, _, _ in self.system.calls if 'build' in args]), calls_before)
        self.assertEqual(sum(bool(sql and sql.startswith('CREATE ROLE')) for _, sql, _ in self.system.calls), 1)
        self.assertEqual(sum(bool(sql and sql.startswith('CREATE DATABASE')) for _, sql, _ in self.system.calls), 1)

    def test_failed_build_keeps_retry_state_and_does_not_publish_unit(self):
        self.system.build_failure = True
        with self.assertRaisesRegex(ValueError, 'command_failed'):
            self.install()
        secret = self.system.path(CONFIG_DIR / 'runtime.env').read_bytes()
        marker = json.loads(self.system.path(STATE_DIR / 'install.json').read_text())
        self.assertEqual(marker['state'], 'preparing')
        self.assertFalse(self.system.path(UNIT_FILE).exists())
        self.assertEqual(list(self.system.path(RUNTIME_DIR).glob('.identity-build-*')), [])
        self.system.build_failure = False
        self.assertEqual(self.install()['state'], 'runtime_installed')
        self.assertEqual(self.system.path(CONFIG_DIR / 'runtime.env').read_bytes(), secret)

    def test_resource_failure_occurs_before_changes(self):
        self.system.preflight_failure = True
        with self.assertRaisesRegex(ValueError, 'memory_below'):
            self.install()
        self.assertFalse(self.system.path(STATE_DIR).exists())
        self.assertEqual(self.system.calls, [])

    def test_active_or_enabled_service_is_left_untouched(self):
        for attribute in ('active', 'enabled'):
            setattr(self.system, attribute, True)
            with self.subTest(attribute=attribute), self.assertRaisesRegex(ValueError, 'upgrade_procedure'):
                self.install()
            self.assertFalse(self.system.path(STATE_DIR).exists())
            setattr(self.system, attribute, False)

    def test_unmanaged_account_or_database_is_not_adopted(self):
        self.system.user = True
        with self.assertRaisesRegex(ValueError, 'unmanaged_installation'):
            self.install()
        self.assertFalse(self.system.path(CONFIG_DIR).exists())
        self.assertFalse(any(args[0] == 'apt-get' for args, _, _ in self.system.calls))

    def test_privileged_existing_role_and_memberships_are_rejected(self):
        self.install()
        self.system.role['rolsuper'] = True
        with self.assertRaisesRegex(ValueError, 'role_privileged'):
            self.install()
        self.system.role['rolsuper'] = False
        self.system.memberships = '1'
        with self.assertRaisesRegex(ValueError, 'role_has_memberships'):
            self.install()

    def test_missing_or_symlinked_secret_does_not_reset_database_password(self):
        self.install()
        password = self.system.password
        secret = self.system.path(CONFIG_DIR / 'runtime.env')
        secret.unlink()
        with self.assertRaisesRegex(ValueError, 'secret_missing'):
            self.install()
        self.assertEqual(self.system.password, password)
        secret.symlink_to(self.archive)
        with self.assertRaises(OSError):
            self.install()
        self.assertTrue(secret.is_symlink())

    def test_hostname_cluster_and_version_changes_require_review(self):
        self.install()
        for host in ('different.example.com', 'name;command'):
            with self.subTest(host=host), self.assertRaises(ValueError):
                self.install(host)
        self.system.postgresql_port = 5433
        with self.assertRaisesRegex(ValueError, 'cluster_changed'):
            self.install()
        self.system.postgresql_port = 5432
        installer = Installer(self.system, replace(self.release, version='99.0.0'))
        with self.assertRaisesRegex(ValueError, 'upgrade_requires_backup'):
            installer.install('identity.example.com', self.archive)

    def test_existing_configuration_is_not_overwritten(self):
        self.install()
        config = self.system.path(CONFIG_DIR / 'keycloak.conf')
        config.write_text('custom=preserved\n')
        with self.assertRaisesRegex(ValueError, 'existing_configuration_differs'):
            self.install()
        self.assertEqual(config.read_text(), 'custom=preserved\n')

    def test_database_schema_and_grants_only_target_identity_database(self):
        self.install()
        statements = [sql for _, sql, _ in self.system.calls if sql]
        self.assertTrue(any(sql == f'ALTER SCHEMA public OWNER TO {DATABASE};' for sql in statements))
        self.assertFalse(any('ml_' in sql or 'telemetry' in sql for sql in statements))
        self.assertTrue(any(sql == f'REVOKE ALL ON DATABASE {DATABASE} FROM PUBLIC;' for sql in statements))


class ConfigurationTests(unittest.TestCase):
    def test_rejects_hostname_and_configuration_injection(self):
        for value in ('https://example.com', 'example.com:443', 'x\nhttp-host=0.0.0.0', 'x;echo', 'x/other'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                hostname(value)
        self.assertEqual(hostname('Identity.Example.com.'), 'identity.example.com')
        with self.assertRaises(ValueError):
            service_unit('/tmp/java\nExecStart=/bin/sh')

    def test_rejects_port_conflicts(self):
        for ports in ((5432, 9180, 5432), (True, 9180, 5432), (80, 9180, 5432)):
            with self.subTest(ports=ports), self.assertRaises(ValueError):
                runtime_configuration('identity.example.com', *ports)

    def test_cluster_selection_rejects_missing_unsupported_and_multiple_clusters(self):
        good = '16 main 5432 online postgres /var/lib/postgresql/16/main /var/log/postgresql/main.log'
        self.assertEqual(select_cluster(good), 5432)
        for text in ('', good + '\n' + good.replace('main', 'other'), good.replace('16 ', '13 ', 1), good.replace('online', 'down')):
            with self.subTest(text=text), self.assertRaises(ValueError):
                select_cluster(text)


class HostFactsTests(unittest.TestCase):
    def test_inspects_ubuntu_resources_and_postgresql_without_mutating_commands(self):
        with tempfile.TemporaryDirectory() as temporary:
            system = System(Path(temporary))
            for path in ('/etc', '/opt', '/var', '/proc', '/run/systemd/system'):
                system.path(path).mkdir(parents=True, exist_ok=True)
            system.path('/etc/os-release').write_text('ID=ubuntu\nVERSION_ID="24.04"\n')
            memory = system.path('/proc/meminfo')
            memory.write_text('MemTotal: 5000000 kB\nMemAvailable: 4000000 kB\n')
            cluster = SimpleNamespace(stdout='16 main 5432 online postgres /data /log')
            disk = SimpleNamespace(free=10_000_000_000)
            with patch.object(system, 'run', return_value=cluster) as run, patch('keycloak.installation.shutil.disk_usage', return_value=disk):
                facts = system.facts()
                self.assertEqual(facts['postgresql_port'], 5432)
                self.assertEqual(facts['available_memory_bytes'], 4_096_000_000)
                run.assert_called_once_with(['pg_lsclusters', '-h'])
                memory.write_text('MemTotal: 5000000 kB\nMemAvailable: 100000 kB\n')
                with self.assertRaisesRegex(ValueError, 'memory_below'):
                    system.facts()
                memory.write_text('MemTotal: 5000000 kB\nMemAvailable: 4000000 kB\n')
                disk.free = 1
                with self.assertRaisesRegex(ValueError, 'storage_below'):
                    system.facts()
            disk.free = 10_000_000_000
            memory.write_text('MemTotal: 856200 kB\nMemAvailable: 350000 kB\nSwapFree: 3000000 kB\n')
            with patch.object(system, 'run', return_value=cluster), patch('keycloak.installation.shutil.disk_usage', return_value=disk):
                self.assertEqual(system.facts()['total_memory_bytes'], 876748800)
                memory.write_text('MemTotal: 856200 kB\nMemAvailable: 350000 kB\nSwapFree: 100000 kB\n')
                with self.assertRaisesRegex(ValueError, 'free_swap_below'):
                    system.facts()
            system.path('/etc/os-release').write_text('ID=other\n')
            with self.assertRaisesRegex(ValueError, 'ubuntu_systemd_required'):
                system.facts()


if __name__ == '__main__':
    unittest.main()
