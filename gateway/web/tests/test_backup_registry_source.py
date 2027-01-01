import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backup_destinations import BackupDestinationError, validate_destination
from backup_registry_source import BackupRegistrySources, PROTECTED_SOURCE_FIELDS, configured_registry_reader
from backup_store import UPLOAD_LIFETIME, BackupStoreError


class BackupRegistrySourceTest(unittest.TestCase):
    owner = 'setup:fixture'
    upload = '1' * 32

    def setUp(self):
        self.clock = Mock(return_value=100)
        self.destination = {'kind': 'sftp', 'host': 'Store.Example', 'path': '/backups/', 'username': 'fixture',
                            'credential': 'synthetic fixture', 'host_fingerprint': 'SHA256:' + 'A' * 43}
        self.target = validate_destination(self.destination)
        del self.target['credential']

    def test_owner_and_upload_resolve_the_exact_destination_without_shared_mutation(self):
        sources = BackupRegistrySources(clock=self.clock)
        sources.associate(self.owner, self.upload, self.destination)
        self.destination['host'] = 'another.example'
        found = sources.resolve(self.owner, self.upload)
        self.assertEqual(found, self.target)
        found['host'] = 'different.fixture'
        self.assertEqual(sources.resolve(self.owner, self.upload), self.target)
        self.assertIsNone(sources.resolve('setup:another', self.upload))
        self.assertIsNone(sources.resolve(self.owner, '2' * 32))
        self.assertIsNone(BackupRegistrySources(clock=self.clock).resolve(self.owner, self.upload))

    def test_grant_follows_the_upload_expiry_and_cannot_be_replaced_or_extended(self):
        sources = BackupRegistrySources(clock=self.clock)
        sources.associate(self.owner, self.upload, self.destination, expires_at=105)
        with self.assertRaisesRegex(BackupStoreError, '^backup_destination_invalid$'):
            sources.associate(self.owner, self.upload, {**self.destination, 'host': 'another.example'})
        sources.associate(self.owner, self.upload, self.destination, expires_at=200)
        self.clock.return_value = 104
        self.assertEqual(sources.resolve(self.owner, self.upload), self.target)
        self.clock.return_value = 105
        self.assertIsNone(sources.resolve(self.owner, self.upload))
        with self.assertRaisesRegex(BackupStoreError, '^backup_session_expired$'):
            sources.associate(self.owner, self.upload, self.destination, expires_at=105)

    def test_bounded_grants_remove_the_oldest_and_clamp_default_lifetime(self):
        sources = BackupRegistrySources(clock=self.clock, capacity=2)
        second, third = '2' * 32, '3' * 32
        for upload in (self.upload, second, third):
            sources.associate(self.owner, upload, self.destination, expires_at=100 + 2 * UPLOAD_LIFETIME)
        self.assertIsNone(sources.resolve(self.owner, self.upload))
        self.assertEqual(sources.resolve(self.owner, second), self.target)
        self.clock.return_value = 100 + UPLOAD_LIFETIME - 1
        self.assertEqual(sources.resolve(self.owner, third), self.target)
        self.clock.return_value += 1
        self.assertIsNone(sources.resolve(self.owner, second))
        self.assertIsNone(sources.resolve(self.owner, third))

    def test_only_the_protected_loader_can_confirm_a_valid_source(self):
        capability = Mock(return_value=object())
        loader = Mock(return_value=capability)
        sources = BackupRegistrySources(clock=self.clock, protected_loader=loader)
        sources.associate(self.owner, self.upload, self.destination)
        self.assertIsNone(sources.resolve_protected('setup:another', self.upload))
        loader.assert_not_called()
        request = {'challenge': 'synthetic'}
        self.assertIs(sources.resolve_protected(self.owner, self.upload)(request), capability.return_value)
        loader.assert_called_once_with(self.target)
        capability.assert_called_once_with(request)
        ordinary = BackupRegistrySources(clock=self.clock)
        ordinary.associate(self.owner, self.upload, self.destination)
        self.assertIsNone(ordinary.resolve_protected(self.owner, self.upload))

    def test_protected_loader_cannot_outlive_its_grant(self):
        def delayed_loader(_target):
            self.clock.return_value = 101
            return Mock()

        sources = BackupRegistrySources(clock=self.clock, protected_loader=delayed_loader)
        sources.associate(self.owner, self.upload, self.destination, expires_at=101)
        self.assertIsNone(sources.resolve_protected(self.owner, self.upload))

    def test_response_is_discarded_if_the_upload_expires_while_awaiting_proof(self):
        def attest(_request):
            self.clock.return_value = 101
            return object()

        sources = BackupRegistrySources(clock=self.clock, protected_loader=lambda _target: attest)
        sources.associate(self.owner, self.upload, self.destination, expires_at=101)
        attest = sources.resolve_protected(self.owner, self.upload)
        with self.assertRaisesRegex(BackupStoreError, '^backup_session_expired$'):
            attest({'challenge': 'synthetic'})

    def test_rejects_malformed_associations_before_they_can_create_a_grant(self):
        sources = BackupRegistrySources(clock=self.clock)
        with self.assertRaisesRegex(BackupStoreError, '^backup_request_invalid$'):
            sources.associate(self.owner, 'invalid', self.destination)
        with self.assertRaisesRegex(BackupDestinationError, '^backup_destination_invalid$'):
            sources.associate(self.owner, self.upload, {**self.destination, 'host_fingerprint': 'invalid'})
        with self.assertRaisesRegex(BackupStoreError, '^backup_request_invalid$'):
            sources.associate(self.owner, self.upload, self.destination, expires_at=float('nan'))
        self.assertIsNone(sources.resolve(self.owner, self.upload))

    def test_configured_reader_uses_only_the_matching_private_local_configuration(self):
        root = Path(self.enterContext(TemporaryDirectory())) / 'protected'
        options = dict(directory=root, owner=os.geteuid())
        self.assertIsNone(configured_registry_reader(self.target, **options))
        root.mkdir(mode=0o750)
        config, key = root / 'peer.json', root / 'reader.key'
        config.write_text(json.dumps({'destination': {name: self.target[name] for name in PROTECTED_SOURCE_FIELDS},
                                      'username': 'readonly'}))
        config.chmod(0o640)
        key.write_text('fixture key')
        key.chmod(0o440)
        with patch('backup_registry_ssh.create_sftp_registry_reader') as reader:
            self.assertIsNone(configured_registry_reader({**self.target, 'path': '/elsewhere'}, **options))
            self.assertIsNone(configured_registry_reader({**self.target, 'kind': 'ftps'}, **options))
            reader.assert_not_called()
            self.assertIs(configured_registry_reader(self.target, **options), reader.return_value)
            reader.assert_called_once_with(self.target, username='readonly', private_key='fixture key')
            key.chmod(0o444)
            with self.assertRaisesRegex(BackupStoreError, '^server_backup_trust_recovery_required$'):
                configured_registry_reader(self.target, **options)
