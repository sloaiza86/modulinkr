"""Contrasta el contenido distribuido y los cambios que activan su compilación."""

import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import node_package
import release_packages as release
import update_catalog
import update_install
sys.path.insert(0, str(release.ROOT / 'tools/tests'))
from viewer_fixture import write_viewer


class UpdateInputsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dist = Path(directory.name) / 'frontend/dist'
        self.dist.mkdir(parents=True)
        (self.dist / 'index.html').write_text('<html></html>')

    def test_linux_bootstrap_uses_the_catalog_public_key(self):
        installer = (release.ROOT / 'deploy/gateway/bootstrap.sh').read_text()
        public = (release.ROOT / 'gateway/service/update-catalog.pub').read_text().strip()
        self.assertIn("<<'KEY'\n" + public + "\nKEY\n", installer)

    def test_gateway_images_exclude_leftovers_from_the_classic_viewer(self):
        source = self.dist.parent.parent
        destination = source / 'payload'
        (destination / 'gateway').mkdir(parents=True)
        expected = {'rak-onboarding.js', 'locales/supervision.es.json'}
        for name in expected | {'index.html', 'vendor/echarts.min.js', 'vendor/esptool-bundle.js'}:
            asset = source / 'gateway/web/static' / name
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_text('fixture')
        (source / 'gateway/web/frontend/dist').mkdir(parents=True)
        (source / 'gateway/web/firmware-attempts.es.json').write_text('{}')
        (source / 'gateway/service/installer').mkdir(parents=True)
        (source / 'gateway/service/installer/install.sh').touch()
        script = (release.ROOT / 'deploy/raspberry-pi/build-image.sh').read_text()
        start = script.index('(\n    cd "$source/gateway"')
        end = script.index('\ninstall -m 0644 "$radio"', start)
        subprocess.run(['bash', '-euo', 'pipefail', '-c', script[start:end]],
                       env={'source': str(source), 'destination': str(destination)}, check=True)
        static = destination / 'gateway/web/static'
        self.assertEqual({p.relative_to(static).as_posix() for p in static.rglob('*') if p.is_file()}, expected)
        self.assertIn('/bin/bash get_vendor.sh --runtime-only', script)
        dockerfile = (release.ROOT / 'deploy/gateway/Dockerfile').read_text()
        self.assertNotIn('COPY --from=interface /build/gateway/web/static/ ', dockerfile)
        for name in ('rak-onboarding.js', 'locales/*.json', 'vendor/esptool-bundle.js'):
            self.assertIn(f'COPY --from=interface /build/gateway/web/static/{name} ', dockerfile)

    def test_candidate_workflow_covers_package_sources(self):
        flow = (release.ROOT / '.github/workflows/ci.yml').read_text()
        triggers = flow.split('permissions:', 1)[0]
        self.assertIn('  push:', triggers)
        self.assertIn('  pull_request:', triggers)
        self.assertNotIn('paths:', triggers)
        self.assertNotIn('paths-ignore:', triggers)
        rules = {name: re.compile(pattern) for pattern, name in re.findall(
            r"""if grep -Eq '([^']+)' [^\n]+; then\s+components\+=\((\w+)\)""", flow)}
        def check(component, source, target=None):
            relative = source.relative_to(release.ROOT).as_posix()
            with self.subTest(component=component, source=relative, target=target):
                self.assertRegex(relative, rules[component])

        for name in node_package.inputs(release.ROOT):
            check('nodes', release.ROOT / name)
        # La ayuda y los avisos se incorporan al compilar el visor y pierden su ruta original.
        for pattern in ('docs/help/installation/*.md', 'docs/help/figures/installation/*.svg',
                        'docs/help/setup/*.md', 'docs/help/manual/*.md', 'docs/help/figures/setup/*.svg',
                        'docs/help/figures/manual/*.svg', 'docs/help/screens/*/*.png', 'LICENSE', 'LICENSING.md',
                        'THIRD_PARTY_NOTICES.md', 'licensing/*-notices.txt', 'licensing/translations/*/*.md',
                        'gateway/web/get_vendor.sh', 'gateway/service/rak_policy.json'):
            sources = list(release.ROOT.glob(pattern))
            self.assertTrue(sources, pattern)
            for source in sources:
                check('gateway', source)
        for component in ('gateway', 'server'):
            for mode in ('native', 'compose'):
                for source in update_catalog.runtime_paths(component, mode, source=release.ROOT).values():
                    check(component, source)
            with patch.object(release, 'viewer_assets', return_value=[]):
                sources = release.release_paths(component)
            for source, target in sources:
                check(component, source, target)

    def test_history_queries_are_installed_only_on_server(self):
        names = ('availability_history.py', 'resource_history.py', 'history_gaps.py')
        targets = runpy.run_path(str(release.ROOT / 'server/api/install_native_update.py'))['TARGETS']
        with patch.object(release, 'viewer_assets', return_value=[]):
            gateway = {path for _, path in release.release_paths('gateway')}
            server = {path for _, path in release.release_paths('server')}
        for name in names:
            with self.subTest(module=name):
                self.assertIn('api/' + name, server)
                self.assertIn('api/' + name, targets)
                self.assertNotIn('web/' + name, gateway)

    def test_server_address_modules_reach_the_installed_api(self):
        installer = runpy.run_path(str(release.ROOT / 'server/api/install_native_update.py'))
        targets = installer['TARGETS']
        packaged = {path for _, path in release.release_paths('server')}
        for path in ('api/server_address.py', 'api/server_address_config.py', 'api/server_address_worker.py',
                     'api/certificate_operation_worker.py', 'keycloak/https.py', 'keycloak/mcp_registration.py',
                     'server-tls/renew_certificate.py'):
            with self.subTest(path=path):
                self.assertIn(installer['package_path'](path), packaged)
                self.assertIn(path, targets)

    def test_gateway_package_loads_its_own_rak_policy(self):
        write_viewer(self.dist)
        web = self.dist.parents[1]
        for name in ('web_service.py', 'firmware-attempts.es.json', 'static/rak-onboarding.js'):
            (web / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(release.WEB / name, web / name)
        with patch.object(release, 'WEB', web):
            release.package(web, 'gateway')
        target = web / 'extracted'
        files = update_install.extract('gateway', web / 'gateway.tar.gz', target)
        self.assertIn('service/rak_policy.json', files)
        module = runpy.run_path(str(target / 'service/rak_firmware.py'))
        self.assertEqual(module['load_policy'](), json.loads((release.SERVICE / 'rak_policy.json').read_bytes()))

    def test_viewer_rejects_numbered_copies_before_packaging(self):
        (self.dist / 'chart.js').write_text('chart')
        (self.dist / 'chart 2.js').write_text('chart')
        with self.assertRaisesRegex(ValueError, 'update_viewer_copy_detected'):
            release.viewer_assets(self.dist)

    def test_uninstallable_names_are_rejected_even_without_an_original(self):
        write_viewer(self.dist)
        (self.dist / 'Room 2.svg').write_text('<svg/>')
        (self.dist / 'chart.js.map').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'viewer_build_invalid|viewer_build_unexpected'):
            release.viewer_assets(self.dist)

    def test_viewer_rejects_an_uninstallable_path_before_creating_the_package(self):
        web = self.dist.parents[1]
        source = self.dist / 'Room 2.svg'
        source.write_text('<svg/>')
        paths = [(source, 'web/frontend/dist/Room 2.svg')]
        with patch.object(release, 'release_paths', return_value=paths), self.assertRaisesRegex(
                ValueError, 'update_path_invalid .*Room 2.svg'):
            release.package(web, 'gateway')
        self.assertFalse((web / 'gateway.tar.gz').exists())

    def test_local_node_package_rejects_stale_input_before_writing(self):
        with patch.object(node_package, 'verify_distribution', side_effect=ValueError('stale')):
            with self.assertRaisesRegex(ValueError, 'stale'):
                release.package(self.dist, 'nodes')
        self.assertFalse((self.dist / 'nodes.tar.gz').exists())

    def test_empty_viewer_prevents_packaging(self):
        with self.assertRaisesRegex(ValueError, 'update_viewer_build_missing'):
            release.viewer_assets(self.dist / 'missing')

    def test_installers_record_the_version_used_by_the_viewer_and_server(self):
        root = release.ROOT
        version = (root / 'VERSION').read_text().strip()
        self.assertRegex(version, r'^\d+\.\d+\.\d+$')
        viewer = root / 'gateway/web/frontend'
        self.assertEqual(json.loads((viewer / 'package.json').read_text())['version'], version)
        lock = json.loads((viewer / 'package-lock.json').read_text())
        self.assertEqual({lock['version'], lock['packages']['']['version']}, {version})
        for component in ('server', 'gateway'):
            docker = (root / 'deploy' / component / 'Dockerfile').read_text()
            self.assertIn('VERSION /opt/modulinkr/update-versions/' + component, docker)
        self.assertIn('!VERSION', (root / '.dockerignore').read_text().splitlines())
        self.assertIn('install -m 0644 "$source/VERSION" "$rootfs/opt/modulinkr/update-versions/gateway"',
                      (root / 'deploy/raspberry-pi/build-image.sh').read_text())
        help_root = root / 'docs/help'
        cover = help_root / 'README.md'
        self.assertEqual(cover.read_text(encoding='utf-8').splitlines()[0], f'# Ayuda de ModuLinkr {version}', cover)
        indexes = sorted((help_root / 'index').glob('*.md'))
        self.assertEqual({page.stem for page in indexes}, {'ca', 'ca-valencia', 'en', 'es', 'eu', 'gl', 'oc-aranes'})
        for page in indexes:
            with self.subTest(index=page.name):
                lines = page.read_text(encoding='utf-8').splitlines()
                self.assertEqual(lines[2], f'ModuLinkr {version}', page)

    def test_image_verifies_node_before_mounting_and_after_copying(self):
        script = (release.ROOT / 'deploy/raspberry-pi/build-image.sh').read_text()
        self.assertLess(script.index('verify_distribution(source)'), script.index('losetup --find'))
        self.assertLess(script.index('tar --directory'), script.index('verify_distribution(source,'))
        self.assertIn('modulinkr-firmware-release.pem', script)

    def test_offline_image_builds_and_checks_esptool(self):
        script = (release.ROOT / 'deploy/raspberry-pi/build-image.sh').read_text()
        prepare = script.split("<<'PREPARE'\n", 1)[1].split('\nPREPARE', 1)[0].replace('\\\n', ' ')
        self.assertRegex(prepare, r'pip wheel .*esptool==5\.6\.0')
        self.assertRegex(prepare, r'pip install --no-index .*esptool')
        self.assertIn('-m esptool version', prepare)

    def test_complete_images_require_the_copied_radio_and_its_sources(self):
        script = (release.ROOT / 'deploy/raspberry-pi/build-image.sh').read_text()
        self.assertLess(script.index('verify_radio(source, image)'), script.index('losetup --find'))
        self.assertLess(script.index('install -m 0644 "$radio"'), script.index('verify_radio(source, destination'))
        docker = (release.ROOT / 'deploy/gateway/Dockerfile').read_text()
        check = '/source/tools/radio_package.py verify /opt/modulinkr/service/lora-radio.bin'
        self.assertLess(docker.index('COPY gateway/service/'), docker.index(check))
        self.assertLess(docker.index(check), docker.index('USER 10001:10001'))
        rules = (release.ROOT / '.dockerignore').read_text().splitlines()
        for path in ('gateway/lora-radio/src/**', 'gateway/lora-radio/distribution.json',
                     'gateway/lora-radio/platformio.ini', 'tools/radio_package.py'):
            self.assertIn('!' + path, rules)
