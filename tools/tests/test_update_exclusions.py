"""Señuelos de inventario y respaldo en las entradas de distribución."""
from fnmatch import fnmatchcase
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/tests')]
import build_install_bundle as bundle
import radio_package
import release_packages as release
from update_catalog import runtime_paths
from viewer_fixture import write_viewer

CRITIQUE = '.impeccable/critique/example.md'
INVENTORY = 'server/integration-files-2026-11-01.txt'
ORIGINAL = 'server/consumer/identity_ingest.py.orig'
PROVIDERS = 'server/keycloak/embedded/resources/META-INF/services/'
DECOYS = (CRITIQUE, INVENTORY, ORIGINAL, 'server/consumer/identity_ingest.py.bak',
          'server/consumer/identity_ingest.py~', 'server/api/app.py.rej',
          'server/db/migrations/001_schema.sql.old', 'server/api/requirements.txt.save',
          PROVIDERS + 'org.keycloak.email.EmailTemplateProviderFactory.orig',
          'deploy/server/archive.bak/old.py', 'gateway/service/systemd/test.bak.service',
          'gateway/web/frontend/src/' + CRITIQUE, 'gateway/web/static/report.js.swp',
          'docs/help/screens/es/viewer.png.backup', 'nodo/src/main.cpp.orig',
          'gateway/lora-radio/src/main.cpp.bak', 'server/consumer/identity_ingest.orig.py')


def context_includes(rules, name):
    """Simula las reglas del proyecto por segmento, incluidas las que afectan a directorios."""
    def matches(pattern, parts):
        if not pattern:
            return not parts
        if pattern[0] == '**':
            return any(matches(pattern[1:], parts[i:]) for i in range(len(parts) + 1))
        return bool(parts and fnmatchcase(parts[0], pattern[0]) and matches(pattern[1:], parts[1:]))

    parts = Path(name).parts
    for rule in reversed(rules):
        if not rule or rule.startswith('#'):
            continue
        pattern = rule.lstrip('!').strip('/').split('/')
        if any(matches(pattern, parts[:i]) for i in range(1, len(parts) + 1)):
            return rule.startswith('!')
    return True


class PackageExclusionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.temp / 'source'
        self.destination = self.temp / 'output'

    def seed(self, names):
        for name in names:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            self.assertFalse(path.exists(), name)
            path.write_bytes(b'local-only-decoy')

    def test_installer_matches_clean_bundle_with_all_decoys_present(self):
        expected = {name: path.read_bytes() for path, name in bundle.contents()}
        self.assertNotIn(INVENTORY, expected)
        for name in ('server/api/requirements.txt', 'server/requirements-mcp.txt', 'server/keycloak/release.json',
                     'server/api/user-profile-labels.es.json', 'server/consumer/identity_ingest.py',
                     PROVIDERS + 'org.keycloak.email.EmailTemplateProviderFactory',
                     PROVIDERS + 'org.keycloak.forms.login.LoginFormsProviderFactory'):
            self.assertIn(name, expected)
        for name in expected:
            target = self.source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.seed((*DECOYS, 'server/integration-files-2099-12-31.txt', 'server/api/inventory.txt',
                   'server/api/.impeccable/notes.py', PROVIDERS + 'unexpected-provider'))
        archive = self.temp / 'server-install.tar.gz'
        with patch.object(bundle, 'ROOT', self.source):
            bundle.build(archive, '0.0.0')
        with tarfile.open(archive) as package:
            self.assertCountEqual(package.getnames(), [*expected, 'modulinkr-installation.json', 'VERSION'])
            self.assertEqual(package.extractfile('VERSION').read(), b'0.0.0\n')
            for name, data in expected.items():
                self.assertEqual(package.extractfile(name).read(), data, name)

    def test_both_compose_contexts_exclude_local_files_and_retain_build_inputs(self):
        self.seed(DECOYS)
        for component in ('server', 'gateway'):
            self.assertIn('context: ../..', (ROOT / 'deploy' / component / 'compose.yml').read_text())
        rules = (ROOT / '.dockerignore').read_text().splitlines()
        for path in self.source.rglob('*'):
            if path.is_file():
                self.assertFalse(context_includes(rules, str(path.relative_to(self.source))), path)
        for name in ('LICENSE', 'LICENSING.md', 'THIRD_PARTY_NOTICES.md', 'licensing/frontend-notices.txt',
                     'gateway/web/frontend/public/easyui-LICENSE.txt', 'gateway/web/frontend/public/mapcn-LICENSE.txt',
                     'gateway/web/frontend/public/assets/notification-notices.txt',
                     'server/consumer/identity_ingest.py', 'server/requirements-mcp.txt', 'server/api/requirements.txt',
                     'server/api/user-profile-labels.es.json', 'gateway/service/update-catalog.pub',
                     'gateway/service/rak_policy.json', 'shared/backup/archive.py',
                     PROVIDERS + 'org.keycloak.email.EmailTemplateProviderFactory'):
            self.assertTrue((ROOT / name).is_file(), name)
            self.assertTrue(context_includes(rules, name), name)

    def test_updates_skip_sidecars_and_reject_a_backup_with_a_valid_extension(self):
        self.seed((CRITIQUE, INVENTORY, ORIGINAL, 'server/api/app.py~', 'gateway/web/viewer.py.bak'))
        web = self.source / 'gateway/web'
        write_viewer(web / 'frontend/dist')
        with patch.object(release, 'viewer_assets', return_value=[]):
            for component in ('gateway', 'server'):
                paths = {path for path, _ in release.release_paths(component)}
                for mode in ('native', 'compose'):
                    paths.update(runtime_paths(component, mode, source=ROOT).values())
                for path in paths:
                    target = self.source / path.relative_to(ROOT)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
        with patch.multiple(release, ROOT=self.source, WEB=web, SERVICE=self.source / 'gateway/service'):
            for component in ('gateway', 'server'):
                release.package(self.destination, component)
                with tarfile.open(self.destination / (component + '.tar.gz')) as package:
                    for member in package:
                        self.assertNotEqual(package.extractfile(member).read(), b'local-only-decoy', member.name)
            self.seed(('gateway/web/static/locales/supervision.bak.json',
                       'server/consumer/identity_ingest.orig.py'))
            rejected = self.temp / 'rejected'
            for component in ('gateway', 'server'):
                with self.assertRaisesRegex(ValueError, 'update_path_invalid'):
                    release.package(rejected, component)
                self.assertFalse((rejected / (component + '.tar.gz')).exists())

    def test_pi_staging_excludes_backup_names_inside_selected_directories(self):
        web = self.source / 'gateway/web'
        write_viewer(web / 'frontend/dist')
        required = ('service/installer/install.sh', 'service/rak_policy.json',
                    'web/firmware-attempts.es.json', 'web/static/rak-onboarding.js',
                    'web/static/locales/supervision.es.json', 'web/frontend/dist/mapcn-LICENSE.txt')
        for name in required:
            target = self.source / 'gateway' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'required')
        self.seed(('gateway/service/worker.orig.py', 'gateway/web/static/locales/notice.bak.json',
                   'gateway/web/frontend/dist/assets/test.js~', 'gateway/web/frontend/dist/' + CRITIQUE))
        output = self.destination / 'gateway'
        output.mkdir(parents=True)
        script = (ROOT / 'deploy/raspberry-pi/build-image.sh').read_text()
        start = script.index('(\n    cd "$source/gateway"')
        end = script.index('\ninstall -m 0644 "$radio"', start)
        subprocess.run(['bash', '-euo', 'pipefail', '-c', script[start:end]], check=True,
                       env={'source': str(self.source), 'destination': str(self.destination)})
        for name in required:
            self.assertEqual((output / name).read_bytes(), b'required')
        self.assertFalse(any(path.read_bytes() == b'local-only-decoy' for path in output.rglob('*') if path.is_file()))

    def test_radio_cannot_record_local_names_in_the_distributed_manifest(self):
        for name in ('src/main.cpp.orig', 'lib/' + CRITIQUE, 'include/header.h.bak'):
            path = radio_package.RADIO / name
            self.seed((path,))
            with self.assertRaisesRegex(ValueError, 'radio_input_invalid'):
                radio_package.inputs(self.source)
            (self.source / path).unlink()
        self.assertIn(radio_package.RADIO / 'src/main.cpp', radio_package.inputs(ROOT))

