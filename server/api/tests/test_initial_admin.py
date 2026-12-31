import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from api import initial_admin as provision
from api import install_native_update


class InitialAdminTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(provision, 'ROOT', root))
        self.enterContext(patch.object(provision, 'ROOT_UID', os.geteuid()))
        for name in ('CONFIG', 'REALM', 'RECOVERY', 'RUNTIME'):
            path = root / getattr(provision, name).relative_to('/')
            path.parent.mkdir(parents=True, exist_ok=True)
            self.enterContext(patch.object(provision, name, path))
        self.install = provision.REALM.with_name('install.json')
        self.account = SimpleNamespace(pw_uid=os.geteuid(), pw_gid=os.getegid())
        self.enterContext(patch.object(provision.pwd, 'getpwnam', return_value=self.account))
        self.admin = 'd0628036-4692-4c8f-984a-f42fe6d76cc4'
        self.config = dict(issuer='https://server.example/realms/modulinkr', client_id='modulinkr-management',
                           local_url='http://127.0.0.1:9080', client_secret='synthetic',
                           gateway_clients={'gateway-a': dict(deployment_id='a' * 12, origin='https://a.example'),
                                            'gateway-b': dict(deployment_id='b' * 12, origin='https://b.example')})
        self.files = {
            provision.CONFIG: self.config,
            provision.REALM: dict(state='ready', realm='modulinkr', schema_version=1, installation_id='a' * 32,
                                  admin_username='first', admin_user_id=self.admin, realm_id='realm-one'),
            provision.RECOVERY: dict(client_id='modulinkr-recovery', realm='modulinkr',
                                     installation_id='a' * 32, secret='b' * 64),
            self.install: dict(state='runtime_installed', hostname='server.example', http_port=9080),
        }
        for path, data in self.files.items():
            self.write(path, data)

    @staticmethod
    def write(path, data):
        path.write_text(json.dumps(data, indent=2) + '\n')
        path.chmod(0o600)

    def verify(self, expected):
        before = {p: (p.read_bytes(), p.stat()) for p in self.files if p.is_file()}
        provision.prepare()
        result = provision.RUNTIME
        self.assertEqual(list(result.parent.iterdir()), [result])
        self.assertEqual(json.loads(result.read_bytes()), expected)
        self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o600)
        self.assertEqual(result.stat().st_uid, self.account.pw_uid)
        self.assertEqual(result.stat().st_gid, self.account.pw_gid)
        for path, (content, info) in before.items():
            self.assertEqual(path.read_bytes(), content)
            current = path.stat()
            self.assertEqual((current.st_ino, current.st_uid, current.st_gid, current.st_mode, current.st_mtime_ns),
                             (info.st_ino, info.st_uid, info.st_gid, info.st_mode, info.st_mtime_ns))

    def test_existing_installation_and_new_configuration(self):
        expected = dict(self.config, initial_admin_id=self.admin)
        self.verify(expected)
        self.verify(expected)
        self.write(provision.CONFIG, expected)
        self.verify(expected)

    def test_restore_replaces_identity_only_for_consistent_installation(self):
        self.verify(dict(self.config, initial_admin_id=self.admin))
        self.write(provision.REALM, dict(self.files[provision.REALM], installation_id='f' * 32,
                                         admin_user_id='restored', realm_id='realm-two'))
        self.verify(self.config)
        self.write(provision.RECOVERY, dict(self.files[provision.RECOVERY], installation_id='f' * 32))
        self.verify(dict(self.config, initial_admin_id='restored'))
        self.write(provision.CONFIG, dict(self.config, initial_admin_id=self.admin))
        self.verify(self.config)

    def test_conflict_and_unusable_identifiers_keep_other_settings(self):
        for value in (None, '', ['id'], 23, 'another-account', 'a/b'):
            with self.subTest(value=value):
                self.write(provision.CONFIG, dict(self.config, initial_admin_id=value))
                self.verify(self.config)

    def test_duplicate_admin_is_ambiguous(self):
        provision.CONFIG.write_text(json.dumps(self.config)[:-1] +
                                   ', "initial_admin_id": "other", "initial_admin_id": "' + self.admin + '"}')
        self.verify(self.config)

    def test_untrusted_or_missing_evidence_removes_even_preconfigured_id(self):
        self.write(provision.CONFIG, dict(self.config, initial_admin_id=self.admin))
        for path, changes in (
            (provision.REALM, dict(state='preparing', schema_version=True, realm='other', realm_id='',
                                   admin_user_id='invalid/id', admin_username='service-account-test',
                                   installation_id='c' * 32)),
            (provision.RECOVERY, dict(client_id='other', realm='other', installation_id='c' * 32, secret=None)),
            (self.install, dict(hostname='another.example', http_port=9081, state='preparing')),
        ):
            for key, value in changes.items():
                with self.subTest(path=path.name, key=key):
                    self.write(path, dict(self.files[path], **{key: value}))
                    self.verify(self.config)
            path.unlink()
            self.verify(self.config)
            path.write_text('{"state":"ready","state":"preparing"}')
            self.verify(self.config)
            self.write(path, self.files[path])
            path.chmod(0o644)
            self.verify(self.config)
            path.chmod(0o600)

    def test_wrong_client_or_endpoint(self):
        for key, value in dict(client_id='another', issuer='https://another.example/realms/modulinkr',
                               local_url='http://127.0.0.1:9090').items():
            changed = dict(self.config, **{key: value})
            self.write(provision.CONFIG, changed)
            self.verify(changed)

    def test_unsafe_ancestors_links_and_owner(self):
        path = provision.REALM
        path.parent.chmod(0o770)
        self.verify(self.config)
        path.parent.chmod(0o750)
        original = path.rename(path.with_suffix('.original'))
        path.symlink_to(original)
        self.verify(self.config)
        path.unlink()
        path.hardlink_to(original)
        self.verify(self.config)
        original.unlink()
        with self.assertRaisesRegex(ValueError, 'unsafe_identity_file'):
            provision._read(path, os.geteuid() + 1)

    def test_missing_admin_and_malformed_state_keep_other_settings(self):
        for state in ({k: v for k, v in self.files[provision.REALM].items() if k != 'admin_user_id'},
                      dict(self.files[provision.REALM], admin_user_id=None), []):
            self.write(provision.REALM, state)
            self.verify(self.config)
        provision.REALM.write_bytes(b'{')
        self.verify(self.config)

    def test_no_stale_runtime_after_source_disappears_or_is_untrusted(self):
        self.verify(dict(self.config, initial_admin_id=self.admin))
        provision.CONFIG.unlink()
        provision.prepare()
        self.assertFalse(provision.RUNTIME.exists())
        self.write(provision.CONFIG, self.config)
        provision.CONFIG.chmod(0o640)
        provision.prepare()
        self.assertFalse(provision.RUNTIME.exists())

    def test_native_service_and_updater_include_preparation(self):
        unit = (Path(__file__).resolve().parents[1] / install_native_update.API_PACKAGE).read_text()
        self.assertIn('User=modulinkr-api\n', unit)
        self.assertIn('Environment=MODULINKR_USER_MANAGEMENT_CONFIG=/run/modulinkr-management/user-management.json', unit)
        self.assertIn('ExecStartPre=!/usr/bin/python3 -I -B -S /opt/modulinkr/api/initial_admin.py', unit)
        required = {'api/initial_admin.py', 'api/user_provider.py', 'api/user_management.py', 'api/user_routes.py',
                    'api/user_history.py', 'api/user_store.py', install_native_update.API_PACKAGE}
        self.assertTrue(required <= install_native_update.TARGETS)
