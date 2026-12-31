"""Contrasta el árbol distribuido, las siete respuestas de acceso y los módulos diferidos."""
import gzip
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ('gateway/pi-web', 'gateway/pi-service', 'tools', 'tools/tests')]
import gui_v2
import release_packages
import update_install
from update_catalog import UpdateError
from verify_viewer_build import LOCALES, ViewerBuildError, validate_viewer_dist, verify_viewer_build
from viewer_fixture import FILES, MESSAGES, write_viewer


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dist = self.root / 'pi-web/frontend/dist'
        write_viewer(self.dist)
        self.responses = {'/' + name: body for name, body in FILES.items() if name.startswith('assets/')}
        self.requests = []

    def connection(self):
        connection = Mock()

        def respond():
            url = connection.request.call_args.args[1]
            self.requests.append(url)
            response = io.BytesIO(self.responses.get(url, b''))
            response.status = 200 if url in self.responses else 404
            return response

        connection.getresponse.side_effect = respond
        return connection

    def test_only_the_seven_localized_documents_are_accepted(self):
        self.assertEqual(set(LOCALES), set(MESSAGES))
        for locale in LOCALES:
            with self.subTest(locale=locale):
                self.requests.clear()
                self.responses['/logout'] = gui_v2.index_response(self.dist / 'index.html', locale).body
                verify_viewer_build(self.dist, connection_factory=self.connection)
                self.assertCountEqual(self.requests, self.responses)
        for locale, suffix in (('fr', b''), ('ca-valencia', b' '), ('en', b'<script></script>')):
            with self.subTest(locale=locale), self.assertRaisesRegex(ViewerBuildError, 'viewer_build_mismatch'):
                self.responses['/logout'] = gui_v2.index_response(self.dist / 'index.html', locale).body + suffix
                verify_viewer_build(self.dist, connection_factory=self.connection)

    def test_localized_access_cannot_hide_a_changed_or_missing_deferred_module(self):
        self.responses['/logout'] = gui_v2.index_response(self.dist / 'index.html', 'eu').body
        url = '/assets/new-hash.js'
        for mutation in (b'old module', b'new module!', None):
            if mutation is None:
                del self.responses[url]
            else:
                self.responses[url] = mutation
            with self.assertRaises(ViewerBuildError):
                verify_viewer_build(self.dist, connection_factory=self.connection)

    def test_wrong_entry_is_rejected_even_without_duplicates(self):
        (self.dist / 'assets/app.js').write_bytes(b'import("./render-old.js")')
        with self.assertRaisesRegex(ValueError, 'viewer_build_entry_invalid'):
            release_packages.viewer_assets(self.dist)

    def test_rejects_mixed_builds_and_mismatched_compression(self):
        for name, data in (('app 2.js.gz', gzip.compress(FILES['assets/app.js'])),
                           ('orphan.js', b'old'), ('app.js.gz', gzip.compress(b'old')),
                           ('portal-entry-old.css', b'old'), ('help-manuals.json', b'{}')):
            with self.subTest(name=name):
                path = self.dist / 'assets' / name
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    release_packages.viewer_assets(self.dist)
                path.unlink()
        write_viewer(self.dist)
        (self.dist / 'assets/app.js.gz').write_bytes(gzip.compress(FILES['assets/app.js']))
        validate_viewer_dist(self.dist)

    def test_missing_nested_module_prevents_native_copy_and_archive_activation(self):
        (self.dist / 'assets/new-hash.js').unlink()
        installer = ROOT / 'gateway/pi-service/installer/lib/install_runtime.py'
        destination = self.root / 'install/pi-service'
        service = self.root / 'pi-service'
        service.mkdir()
        result = subprocess.run([sys.executable, '-IB', str(installer), str(service), str(destination), str(self.dist)],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('viewer_build_incomplete new-hash.js', result.stderr)
        self.assertFalse(destination.exists())
        with self.assertRaises(ValueError):
            release_packages.viewer_assets(self.dist)
        archive = self.root / 'gateway.tar.gz'
        with tarfile.open(archive, 'w:gz') as package:
            for name in ('pi-service/gateway_service.py', 'pi-web/web_service.py'):
                package.addfile(tarfile.TarInfo(name))
            for path in self.dist.rglob('*'):
                if path.is_file():
                    package.add(path, arcname=str(path.relative_to(self.root)))
        with self.assertRaisesRegex(UpdateError, 'update_archive_invalid'):
            update_install.extract('gateway', archive, self.root / 'staging')

    def test_final_comparison_checks_revision_inventory_and_every_byte(self):
        archive = self.root / 'gateway.tar.gz'
        (self.root / release_packages.CATALOG_NAME).write_bytes(b'catalog')
        metadata = dict(asset=archive.name, commit='a' * 40)
        catalog = Mock(data={'packages': {'gateway': metadata}})
        self.enterContext(patch.object(release_packages, 'verify_catalog', return_value=catalog))

        def compare(entries, commit=metadata['commit']):
            with tarfile.open(archive, 'w:gz') as package:
                for name, body in entries:
                    entry = tarfile.TarInfo('pi-web/frontend/dist/' + name)
                    entry.size = len(body)
                    package.addfile(entry, io.BytesIO(body))
            metadata.update(size=archive.stat().st_size, sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
            return release_packages.verify_viewer_package(self.root, self.dist, commit)

        original = list(FILES.items())
        self.assertEqual(compare(original), len(original))
        # La otra revisión también tiene un árbol completo y válido por sí solo.
        alternate = self.root / 'alternate'
        write_viewer(alternate)
        (alternate / 'assets/new-hash.js').write_bytes(b'old module')
        validate_viewer_dist(alternate)
        other = [(name, (alternate / name).read_bytes()) for name in FILES]
        with patch.dict(metadata, commit='b' * 40):
            with self.assertRaisesRegex(ValueError, 'revision_mismatch'):
                compare(other)
            with self.assertRaisesRegex(ValueError, 'file_mismatch'):
                compare(other, 'b' * 40)
            self.assertEqual(release_packages.verify_viewer_package(self.root, alternate, 'b' * 40), len(other))
        with self.assertRaisesRegex(ValueError, 'revision_mismatch'):
            compare(original, 'b' * 40)
        with self.assertRaisesRegex(ValueError, 'file_missing'):
            compare(original[:-1])
        for entries in (original + [original[0]], original + [('assets/other.js', b'old')],
                        list(dict(FILES, **{'assets/new-hash.js': b'old module'}).items())):
            with self.assertRaisesRegex(ValueError, 'file_mismatch'):
                compare(entries)
        archive.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'archive_mismatch'):
            release_packages.verify_viewer_package(self.root, self.dist, metadata['commit'])

    def test_image_and_installer_use_the_prepared_esptool(self):
        for name in ('deploy/gateway/Dockerfile', 'deploy/raspberry-pi/build-image.sh',
                     'gateway/pi-service/installer/lib/gateway.sh', 'gateway/pi-service/install_radio_firmware.sh'):
            with self.subTest(name=name):
                self.assertIn("'esptool==5.6.0'", (ROOT / name).read_text())
