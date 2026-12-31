"""Comprueba integridad, límites de extracción y conservación de destinos."""
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from keycloak import artifacts


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.release = artifacts.pinned_release()

    def archive(self, extra=(), files=None):
        path = self.root / 'distribution.tar.gz'
        if files is None:
            files = {'bin/kc.sh': b'#!/bin/sh\n', 'LICENSE.txt': b'license\n'}
        with tarfile.open(path, 'w:gz') as archive:
            for name, data in files.items():
                info = tarfile.TarInfo(self.release.directory + '/' + name)
                info.size = len(data)
                info.mode = 0o6755 if name.endswith('.sh') else 0o666
                archive.addfile(info, io.BytesIO(data))
            for info in extra:
                archive.addfile(info, io.BytesIO(b'x' * info.size))
        release = replace(self.release, size=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        return path, release

    def test_prepares_runtime_and_keeps_license_without_privileged_modes(self):
        path, release = self.archive()
        output = self.root / 'prepared'
        manifest = artifacts.prepare_runtime(path, output, release)
        self.assertEqual(manifest['state'], 'runtime_prepared')
        self.assertEqual((output / 'LICENSE.txt').read_bytes(), b'license\n')
        self.assertEqual((output / 'bin/kc.sh').stat().st_mode & 0o7777, 0o755)
        self.assertEqual((output / 'LICENSE.txt').stat().st_mode & 0o7777, 0o644)
        self.assertEqual(json.loads((output / 'modulinkr-release.json').read_text()), manifest)

    def test_rejects_size_and_digest_changes_before_creating_output(self):
        path, release = self.archive()
        for altered, code in (
            (replace(release, size=release.size + 1), 'size_mismatch'),
            (replace(release, sha256='0' * 64), 'digest_mismatch'),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                artifacts.prepare_runtime(path, self.root / 'output', altered)
            self.assertFalse((self.root / 'output').exists())

    def test_rejects_path_traversal_absolute_paths_and_wrong_root(self):
        for name in (self.release.directory + '/../outside', '/tmp/outside', 'other/bin/kc.sh'):
            info = tarfile.TarInfo(name)
            info.size = 1
            path, release = self.archive([info])
            with self.subTest(name=name), self.assertRaises(ValueError):
                artifacts.prepare_runtime(path, self.root / 'output', release)
            self.assertFalse((self.root / 'outside').exists())
            self.assertFalse((self.root / 'output').exists())
            self.assertEqual(list(self.root.glob('.keycloak-prepare-*')), [])

    def test_rejects_links_and_special_files(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE):
            info = tarfile.TarInfo(self.release.directory + '/untrusted')
            info.type = kind
            info.linkname = '/tmp/outside'
            path, release = self.archive([info])
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'special_file'):
                artifacts.prepare_runtime(path, self.root / 'output', release)

    def test_rejects_duplicate_entries(self):
        info = tarfile.TarInfo(self.release.directory + '/LICENSE.txt')
        path, release = self.archive([info])
        with self.assertRaisesRegex(ValueError, 'layout_invalid'):
            artifacts.prepare_runtime(path, self.root / 'output', release)

    def test_rejects_missing_runtime_and_decompression_limit(self):
        path, release = self.archive(files={'LICENSE.txt': b'license'})
        with self.assertRaisesRegex(ValueError, 'required_file_missing'):
            artifacts.prepare_runtime(path, self.root / 'output', release)
        path, release = self.archive()
        with patch.object(artifacts, 'MAX_EXTRACTED_BYTES', 1):
            with self.assertRaisesRegex(ValueError, 'expanded_size_exceeded'):
                artifacts.prepare_runtime(path, self.root / 'output', release)

    def test_existing_output_is_preserved(self):
        path, release = self.archive()
        output = self.root / 'existing'
        output.mkdir()
        (output / 'keep').write_text('existing')
        with self.assertRaisesRegex(ValueError, 'already_exists'):
            artifacts.prepare_runtime(path, output, release)
        self.assertEqual((output / 'keep').read_text(), 'existing')

    def test_artifacts_cannot_be_written_inside_repository_even_through_symlink(self):
        with self.assertRaisesRegex(ValueError, 'inside_repository'):
            artifacts.external_destination(artifacts.REPOSITORY / 'generated-keycloak')
        link = self.root / 'repository-link'
        link.symlink_to(artifacts.REPOSITORY, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'inside_repository'):
            artifacts.external_destination(link / 'generated-keycloak')

    def test_archive_and_output_symlinks_are_rejected(self):
        path, release = self.archive()
        link = self.root / 'archive-link'
        link.symlink_to(path)
        with self.assertRaisesRegex(ValueError, 'regular_file'):
            artifacts.verify_archive(link, release)
        output = self.root / 'output-link'
        output.symlink_to(self.root / 'absent')
        with self.assertRaisesRegex(ValueError, 'symlink_rejected'):
            artifacts.prepare_runtime(path, output, release)

    def test_download_reuses_verified_archive_without_network(self):
        path, release = self.archive()
        with patch.object(artifacts, 'build_opener', side_effect=AssertionError('network_used')):
            self.assertEqual(artifacts.download_archive(path, release), path)

    def test_rejects_archive_changed_after_initial_verification(self):
        path, release = self.archive()
        original_verify = artifacts.verify_archive

        def verify_then_replace(candidate, expected):
            original_verify(candidate, expected)
            if Path(candidate) == path:
                data = path.read_bytes()
                path.write_bytes(bytes([data[0] ^ 1]) + data[1:])

        with patch.object(artifacts, 'verify_archive', side_effect=verify_then_replace):
            with self.assertRaisesRegex(ValueError, 'digest_mismatch'):
                artifacts.prepare_runtime(path, self.root / 'output', release)
        self.assertFalse((self.root / 'output').exists())
        self.assertEqual(list(self.root.glob('.keycloak-prepare-*')), [])

    def test_failed_download_does_not_publish_or_keep_partial_files(self):
        response = io.BytesIO(b'truncated')
        with patch.object(artifacts, 'build_opener') as opener:
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(ValueError, 'size_mismatch'):
                artifacts.download_archive(self.root / 'download.tar.gz', self.release)
        self.assertFalse((self.root / 'download.tar.gz').exists())
        self.assertEqual(list(self.root.glob('.keycloak-download-*')), [])

    def test_rejects_https_downgrade(self):
        with self.assertRaisesRegex(ValueError, 'insecure_redirect'):
            artifacts.SecureRedirect().redirect_request(None, None, 302, '', {}, 'http://example.com/archive')


if __name__ == '__main__':
    unittest.main()
