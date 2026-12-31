"""Comprueba la selección de la imagen de radio después de compilar en Actions."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import radio_package
import release_packages


class RadioPackageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.radio = self.root / 'gateway/lora-radio'
        self.image = self.root / 'gateway/pi-service/lora-radio.bin'
        self.image.parent.mkdir(parents=True)
        for name in radio_package.inputs(ROOT):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.record = self.radio / 'distribution.json'
        self.original = (ROOT / 'gateway/pi-service/lora-radio.bin').read_bytes()
        self.image.write_bytes(self.original)
        self.application = self.root / 'firmware.bin'
        self.application.write_bytes(self.original[0x10000:])
        self.version = radio_package.image_version(self.image).split('+')[0]
        self.source = self.radio / 'src/main.cpp'
        self.source.write_text(f'#define MODULINKR_FIRMWARE_VERSION "{self.version}"\n')
        self.record.write_text(json.dumps(radio_package.manifest(self.root, self.image)))

    def stage_profile_radio(self):
        version = '0.5.12'
        self.source.write_text(f'#define MODULINKR_FIRMWARE_VERSION "{version}"\n')
        self.image.write_bytes(self.original.replace(b'MLFW:' + self.version.encode() + b'\0',
                                                     b'MLFW:' + version.encode() + b'\0'))
        self.record.write_text(json.dumps(radio_package.manifest(self.root, self.image)))

    def test_existing_radio_uses_the_signed_release_image_and_unchanged_sources(self):
        destination = self.root / 'install'
        destination.mkdir()
        package = {'tag': 'v1.0.0', 'asset': self.image.name, 'commit': 'b' * 40,
                   'size': len(self.original), 'sha256': hashlib.sha256(self.original).hexdigest(),
                   'version': radio_package.image_version(self.image)}
        image = destination / self.image.name

        def download(command, *, check):
            self.assertTrue(check)
            self.assertEqual(command[:4], ['gh', 'release', 'download', package['tag']])
            self.assertEqual(command[-1], str(image))
            image.write_bytes(self.original)

        with patch.object(release_packages, 'ROOT', self.root), \
                patch.object(subprocess, 'check_output', return_value='') as diff, \
                patch.object(subprocess, 'run', side_effect=download) as fetch:
            with self.assertRaisesRegex(ValueError, 'origin_mismatch'):
                release_packages.reuse_radio(destination, 'v1.0.1', package)
            diff.return_value = 'M\tshared/firmware_identity.h\n'
            with self.assertRaisesRegex(ValueError, 'sources_changed'):
                release_packages.reuse_radio(destination, package['tag'], package)
            fetch.assert_not_called()
            diff.return_value = 'D\tgateway/lora-radio/src/oled_symbol.h\n'
            release_packages.reuse_radio(destination, package['tag'], package)
            self.assertEqual(radio_package.verify_distribution(self.root, image), package['version'])
            self.assertEqual(image.read_bytes(), self.original)
            diff.return_value = ''
            with self.assertRaisesRegex(ValueError, 'image_mismatch'):
                release_packages.reuse_radio(destination, package['tag'], dict(package, sha256='a' * 64))
            with self.assertRaisesRegex(ValueError, 'version_mismatch'):
                release_packages.reuse_radio(destination, package['tag'], dict(package, version='0.0.1'))

    def test_radio_package_and_external_record_are_rechecked_before_use(self):
        self.stage_profile_radio()
        destination = self.root / 'build'
        with patch.multiple(release_packages, ROOT=self.root, SERVICE=self.image.parent):
            release_packages.package(destination, 'radio')
        image, record = destination / 'lora-radio.bin', destination / 'radio-distribution.json'
        self.assertEqual(image.read_bytes(), self.image.read_bytes())
        self.assertEqual(record.read_bytes(), self.record.read_bytes())
        version = radio_package.image_version(image)
        self.record.unlink()
        self.assertEqual(radio_package.verify_distribution(self.root, image, record), version)
        self.assertEqual(radio_package.verify_distribution(self.root, image), version)
        image.write_bytes(image.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, 'radio_distribution_mismatch'):
            radio_package.verify_distribution(self.root, image, record)
        image.write_bytes(self.image.read_bytes())
        self.source.write_text(self.source.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'radio_distribution_mismatch'):
            radio_package.verify_distribution(self.root, image)

    def test_old_protocol_and_relabelled_source_are_rejected_before_copy(self):
        self.stage_profile_radio()
        destination = self.root / 'build'
        for declared in ('0.5.11', '0.5.12'):
            self.source.write_text(f'#define MODULINKR_FIRMWARE_VERSION "{declared}"\n')
            self.image.write_bytes(self.image.read_bytes().replace(b'MLFW:0.5.12\0', b'MLFW:0.5.11\0'))
            self.record.write_text(json.dumps(radio_package.manifest(self.root, self.image)))
            with self.subTest(declared=declared), patch.multiple(
                    release_packages, ROOT=self.root, SERVICE=self.image.parent), self.assertRaises(ValueError):
                release_packages.package(destination, 'radio')
            self.assertFalse((destination / 'lora-radio.bin').exists())

    def test_record_must_match_the_compilation_even_when_version_matches(self):
        self.stage_profile_radio()
        self.source.write_text(self.source.read_text() + '\n')
        with patch.multiple(release_packages, ROOT=self.root, SERVICE=self.image.parent), self.assertRaises(ValueError):
            release_packages.package(self.root / 'build', 'radio')
        self.assertFalse((self.root / 'build/lora-radio.bin').exists())

    def test_explicit_record_never_falls_back_to_a_different_file(self):
        self.stage_profile_radio()
        stale = self.root / 'radio-distribution.json'
        stale.write_text('{}')
        with self.assertRaises(ValueError):
            radio_package.verify_distribution(self.root, self.image, stale)
        stale.unlink()
        with self.assertRaises((ValueError, FileNotFoundError)):
            radio_package.verify_distribution(self.root, self.image, stale)

    def test_isolated_verification_on_the_copied_image_and_external_record(self):
        self.stage_profile_radio()
        for name in ('tools/radio_package.py', 'gateway/pi-web/firmwaremeta.py'):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        image = self.root / 'installed/lora-radio.bin'
        image.parent.mkdir()
        shutil.copyfile(self.image, image)
        command = [sys.executable, '-IB', self.root / 'tools/radio_package.py', 'verify', image]
        verified = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(verified.stdout.strip(), radio_package.image_version(image))
        record = self.root / 'radio-distribution.json'
        self.record.replace(record)
        subprocess.run([*command, record], capture_output=True, check=True)
        image.write_bytes(image.read_bytes()[:-1])
        failed = subprocess.run([*command, record], capture_output=True, text=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('radio_distribution_mismatch', failed.stderr)

    def test_catalog_checks_the_selected_record_before_signing(self):
        metadata = self.root / 'metadata.json'
        metadata.write_text('{"radio": {}}')
        placeholder = self.root / 'placeholder'
        placeholder.touch(mode=0o600)
        arguments = ['release_packages.py', 'sign', str(self.root), 'v1.0.0', 'a' * 40,
                     str(metadata), str(placeholder), str(placeholder)]
        key = Mock(spec=release_packages.Ed25519PrivateKey)
        for extra, record in (([], 'radio-distribution.json'), (['--radio-record', 'other.json'], 'other.json')):
            expected = Path(record) if extra else self.root / record
            with self.subTest(extra=extra), patch.object(sys, 'argv', [*arguments, *extra]), \
                    patch.object(release_packages, 'load_pem_private_key', return_value=key), \
                    patch.object(release_packages, 'previous_release', return_value=None), \
                    patch.object(radio_package, 'verify_distribution', side_effect=ValueError('bad_record')) as check:
                with self.assertRaisesRegex(ValueError, 'bad_record'):
                    release_packages.main()
                check.assert_called_once_with(ROOT, self.root / 'lora-radio.bin', expected)
                key.sign.assert_not_called()

    def test_first_build_creates_and_verifies_both_files_once(self):
        def merge(command, *, check):
            self.assertTrue(check)
            self.assertEqual(list(map(str, command)), ['bash', str(self.radio / 'make_dist.sh')])
            self.image.write_bytes(self.original)
            self.record.write_text(json.dumps(radio_package.manifest(self.root, self.image)))

        self.image.unlink()
        self.record.unlink()
        with patch.object(subprocess, 'run', side_effect=merge) as build:
            radio_package.prepare(self.root, self.application)
            radio_package.prepare(self.root, self.application)
        build.assert_called_once()
        self.image.unlink()
        with patch.object(subprocess, 'run') as build:
            with self.assertRaises((ValueError, FileNotFoundError)):
                radio_package.prepare(self.root, self.application)
            build.assert_not_called()

    def test_independent_build_reuses_the_exact_checked_in_image(self):
        other = bytearray(self.application.read_bytes())
        other[176] ^= 1
        self.application.write_bytes(other)
        with patch.object(subprocess, 'run') as merge:
            radio_package.prepare(self.root, self.application)
        merge.assert_not_called()
        self.assertEqual(self.image.read_bytes(), self.original)

    def test_same_version_cannot_cover_different_inputs_or_image(self):
        for name in ['gateway/lora-radio/platformio.ini', 'gateway/lora-radio/src/main.cpp',
                     'gateway/lora-radio/src/extra.h', 'shared/firmware_identity.h',
                     'gateway/pi-service/lora-radio.bin']:
            with self.subTest(name=name), patch.object(subprocess, 'run') as merge:
                path = self.root / name
                original = path.read_bytes() if path.exists() else None
                path.write_bytes((original or b'') + b'\n')
                with self.assertRaisesRegex(ValueError, 'radio_distribution_mismatch'):
                    radio_package.prepare(self.root, self.application)
                merge.assert_not_called()
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)

    def test_invalid_build_or_missing_record_never_reuses_image(self):
        self.application.write_bytes(b'bad image')
        with self.assertRaises(ValueError):
            radio_package.prepare(self.root, self.application)
        self.application.write_bytes(self.original[0x10000:])
        self.record.unlink()
        with self.assertRaises((ValueError, FileNotFoundError)):
            radio_package.prepare(self.root, self.application)

    def test_bad_merge_or_modified_sources_leave_the_record_and_image_intact(self):
        merged = self.root / 'lora-radio.bin'
        saved = self.record.read_bytes()
        merged.write_bytes(self.original[:-1])
        with self.assertRaisesRegex(ValueError, 'radio_merged_application_mismatch'):
            radio_package.record(self.root, self.application, merged)
        merged.write_bytes(self.original)
        self.source.write_text(self.source.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'radio_distribution_mismatch'):
            radio_package.record(self.root, self.application, merged)
        self.assertEqual(self.image.read_bytes(), self.original)
        self.assertEqual(self.record.read_bytes(), saved)

    def test_new_version_uses_the_distribution_script_and_updates_the_record(self):
        old = self.version
        base, patch_number = old.rsplit('.', 1)
        new = f'{base}.{int(patch_number) + 1}'
        self.source.write_text(f'#define MODULINKR_FIRMWARE_VERSION "{new}"\n')
        revised = self.original.replace(b'MLFW:' + old.encode() + b'\0', b'MLFW:' + new.encode() + b'\0')
        self.application.write_bytes(revised[0x10000:])

        def merge(command, *, check):
            self.assertTrue(check)
            self.assertEqual(list(map(str, command)), ['bash', str(self.radio / 'make_dist.sh')])
            merged = self.root / 'lora-radio.bin'
            merged.write_bytes(revised)
            radio_package.record(self.root, self.application, merged)

        with patch.object(subprocess, 'run', side_effect=merge) as build:
            radio_package.prepare(self.root, self.application)
            radio_package.prepare(self.root, self.application)
        build.assert_called_once()
        self.assertEqual(json.loads(self.record.read_text())['version'].split('+')[0], new)
