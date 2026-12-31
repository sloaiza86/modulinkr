"""Pruebas del formato de copia y sus límites de lectura."""

from datetime import datetime, timezone
import gzip
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from shared.backup.archive import (
    BackupArchiveError,
    CHUNK_SIZE,
    ENCRYPTED_MAGIC,
    MANIFEST_NAME,
    create_archive,
    extract_archive,
    inspect_archive,
)


class BackupArchiveTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.work = Path(temporary)
        self.source = self.work / 'source'
        self.source.write_bytes(b'original values')
        self.archive = self.work / 'modulinkr.backup'
        self.restore = self.work / 'restored'
        self.name = 'gateway/config.json'
        self.components = {'gateway': '0.47.0'}

    def create(self, passphrase=None, *, name=None):
        return create_archive(
            self.archive, {name or self.name: self.source},
            components=self.components, passphrase=passphrase,
            created_at=datetime(2026, 11, 29, 12, tzinfo=timezone.utc),
        )

    def rewrite(self, manifest, member, content):
        with tarfile.open(self.archive, 'w:gz', format=tarfile.PAX_FORMAT) as archive:
            data = json.dumps(manifest).encode()
            info = tarfile.TarInfo(MANIFEST_NAME)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
            archive.addfile(member, io.BytesIO(content))

    def test_plain_archive_remains_a_readable_tar_and_refuses_an_existing_destination(self):
        manifest = self.create()
        with tarfile.open(self.archive, 'r:gz') as archive:
            self.assertEqual(archive.getnames(), [MANIFEST_NAME, self.name])
        self.assertEqual(inspect_archive(self.archive), manifest)
        self.assertEqual(extract_archive(self.archive, self.restore), manifest)
        restored = self.restore / self.name
        self.assertEqual(restored.read_bytes(), self.source.read_bytes())
        self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.restore.stat().st_mode & 0o777, 0o700)
        with self.assertRaises(FileExistsError):
            extract_archive(self.archive, self.restore)
        with self.assertRaises(FileExistsError):
            self.create()
        self.assertEqual(inspect_archive(self.archive), manifest)

    def test_archive_syncs_file_before_link_and_directory_after_link(self):
        calls = []
        sync = os.fsync
        link = os.link

        def record_sync(descriptor):
            calls.append(os.fstat(descriptor).st_ino)
            sync(descriptor)

        def record_link(source, destination):
            calls.append('link')
            link(source, destination)

        with patch('shared.backup.archive.os.fsync', side_effect=record_sync), \
                patch('shared.backup.archive.os.link', side_effect=record_link):
            self.create()

        self.assertEqual(calls, [self.archive.stat().st_ino, 'link', self.work.stat().st_ino])

    def test_extraction_syncs_validated_files_before_their_parent_directories(self):
        name = 'gateway/directory/config.json'
        self.create(name=name)
        calls = []
        sync = os.fsync

        def record_sync(descriptor):
            calls.append(os.fstat(descriptor).st_ino)
            sync(descriptor)

        with patch('shared.backup.archive.os.fsync', side_effect=record_sync):
            extract_archive(self.archive, self.restore)

        output = self.restore / name
        self.assertEqual(calls, [path.stat().st_ino for path in
                                 (output, output.parent, output.parent.parent, self.restore, self.work)])

    def test_encrypted_roundtrip_spans_multiple_authenticated_chunks(self):
        content = os.urandom(CHUNK_SIZE * 2 + 513)
        self.source.write_bytes(content)
        phrase = b'archive fixture phrase'
        manifest = self.create(phrase)
        self.assertTrue(self.archive.read_bytes().startswith(ENCRYPTED_MAGIC))
        with self.assertRaisesRegex(BackupArchiveError, '^backup_passphrase_required$'):
            inspect_archive(self.archive)
        with self.assertRaisesRegex(BackupArchiveError, '^backup_authentication_failed$'):
            inspect_archive(self.archive, passphrase=b'wrong fixture phrase')
        self.assertEqual(extract_archive(self.archive, self.restore, passphrase=phrase), manifest)
        self.assertEqual((self.restore / self.name).read_bytes(), content)

    def test_roundtrip_when_tar_end_markers_cross_a_record_boundary(self):
        self.source.write_bytes(b'a' * 8192)
        name = 'server/snapshot.tar.gz'
        for variant, passphrase in (('plain', None), ('encrypted', b'fixture')):
            with self.subTest(variant=variant):
                archive = self.work / (variant + '.backup')
                destination = self.work / variant
                manifest = create_archive(archive, {name: self.source}, components={'server': '0.50.0'},
                                          passphrase=passphrase)
                if passphrase is None:
                    with tarfile.open(archive, 'r:gz') as raw:
                        member = raw.getmember(name)
                    tail = len(gzip.decompress(archive.read_bytes())) - member.offset_data - member.size
                    self.assertEqual(tail, tarfile.RECORDSIZE + tarfile.BLOCKSIZE)
                self.assertEqual(inspect_archive(archive, passphrase=passphrase, expected_component='server'), manifest)
                self.assertEqual(extract_archive(archive, destination, passphrase=passphrase), manifest)
                self.assertEqual((destination / name).read_bytes(), self.source.read_bytes())

    def test_extra_or_nonzero_tar_ending_is_rejected_at_a_record_boundary(self):
        self.source.write_bytes(b'a' * 8192)
        self.create()
        plain = gzip.decompress(self.archive.read_bytes())
        for data in (plain + b'\0', plain[:-1] + b'x', plain[:-tarfile.BLOCKSIZE]):
            with self.subTest(size=len(data), last=data[-1]):
                self.archive.write_bytes(gzip.compress(data))
                with self.assertRaisesRegex(BackupArchiveError, '^backup_invalid$'):
                    extract_archive(self.archive, self.restore)
                self.assertFalse(self.restore.exists())

    def test_truncated_or_modified_encrypted_ending_never_leaves_extracted_files(self):
        phrase = b'archive fixture phrase'
        self.create(phrase)
        original = self.archive.read_bytes()
        self.archive.write_bytes(original[:-1])
        with self.assertRaises(BackupArchiveError):
            extract_archive(self.archive, self.restore, passphrase=phrase)
        self.assertFalse(self.restore.exists())
        self.archive.write_bytes(original[:-1] + bytes((original[-1] ^ 1,)))
        with self.assertRaisesRegex(BackupArchiveError, '^backup_authentication_failed$'):
            extract_archive(self.archive, self.restore, passphrase=phrase)
        self.assertFalse(self.restore.exists())

    def test_altered_plain_entry_fails_the_manifest_checksum(self):
        manifest = self.create()
        info = tarfile.TarInfo(self.name)
        info.size = self.source.stat().st_size
        self.rewrite(manifest, info, b'changed! values')
        with self.assertRaisesRegex(BackupArchiveError, '^backup_checksum_mismatch$'):
            inspect_archive(self.archive)
        with self.assertRaises(BackupArchiveError):
            extract_archive(self.archive, self.restore)
        self.assertFalse(self.restore.exists())

    def test_member_allowlist_and_regular_file_rules_apply_to_untrusted_archives(self):
        manifest = self.create()
        with self.assertRaisesRegex(BackupArchiveError, '^backup_unexpected_member$'):
            extract_archive(self.archive, self.restore, allowed_members={'gateway/elsewhere.json'})
        self.assertFalse(self.restore.exists())
        link = tarfile.TarInfo(self.name)
        link.type = tarfile.SYMTYPE
        link.linkname = str(self.source)
        self.rewrite(manifest, link, b'')
        with self.assertRaises(BackupArchiveError):
            extract_archive(self.archive, self.restore)
        self.assertFalse(self.restore.exists())
        info = tarfile.TarInfo('gateway/../../outside.json')
        content = self.source.read_bytes()
        info.size = len(content)
        manifest['members'][info.name] = manifest['members'].pop(self.name)
        self.rewrite(manifest, info, content)
        with self.assertRaises(BackupArchiveError):
            extract_archive(self.archive, self.restore)
        self.assertFalse((self.work / 'outside.json').exists())

    def test_long_paths_use_bounded_pax_metadata(self):
        long_name = f'gateway/{"a" * 65}/{"b" * 75}.json'
        manifest = self.create(name=long_name)
        self.assertEqual(extract_archive(self.archive, self.restore), manifest)
        self.assertEqual((self.restore / long_name).read_bytes(), self.source.read_bytes())

    def test_inconsistent_member_names_and_extra_plain_data_are_rejected(self):
        with self.assertRaises(BackupArchiveError):
            create_archive(self.archive, {self.name: self.source, f'{self.name}/nested': self.source},
                           components=self.components)
        manifest = self.create()
        with self.archive.open('ab') as target:
            target.write(gzip.compress(b'extra content', mtime=0))
        with self.assertRaises(BackupArchiveError):
            inspect_archive(self.archive)
        self.assertIn(self.name, manifest['members'])

    def test_signed_archive_requires_an_independent_public_key_and_detects_manifest_changes(self):
        owner = Ed25519PrivateKey.generate()
        trusted = owner.public_key()
        manifest = create_archive(self.archive, {self.name: self.source}, components=self.components,
                                  metadata={'site': 'former site'}, signing_key=owner)
        self.assertEqual(inspect_archive(self.archive, verification_key=trusted), manifest)
        with self.assertRaisesRegex(BackupArchiveError, '^backup_verification_key_required$'):
            inspect_archive(self.archive)
        with self.assertRaisesRegex(BackupArchiveError, '^backup_signature_invalid$'):
            inspect_archive(self.archive, verification_key=Ed25519PrivateKey.generate().public_key())
        manifest['metadata']['site'] = 'different site'
        info = tarfile.TarInfo(self.name)
        content = self.source.read_bytes()
        info.size = len(content)
        self.rewrite(manifest, info, content)
        with self.assertRaisesRegex(BackupArchiveError, '^backup_signature_invalid$'):
            extract_archive(self.archive, self.restore, verification_key=trusted)
        self.assertFalse(self.restore.exists())
        manifest.pop('signature')
        self.rewrite(manifest, info, content)
        with self.assertRaisesRegex(BackupArchiveError, '^backup_signature_required$'):
            inspect_archive(self.archive, verification_key=trusted)

    def test_manifest_signature_also_applies_to_encrypted_archives(self):
        owner = Ed25519PrivateKey.generate()
        phrase = b'archive fixture phrase'
        manifest = create_archive(self.archive, {self.name: self.source}, components=self.components,
                                  passphrase=phrase, signing_key=owner)
        self.assertEqual(extract_archive(self.archive, self.restore, passphrase=phrase,
                                         verification_key=owner.public_key()), manifest)


if __name__ == '__main__':
    unittest.main()
