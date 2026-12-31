from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from backup_radio_profile import DEFAULTS, RADIO_KEY_MEMBER, report_profile, validate_profile
from backup_jobs import BackupJobs
import backup_store
from backup_store import UPLOAD_LIFETIME, BackupStore, BackupStoreError
from backup_snapshot import GATEWAY_MEMBERS, NODE_CONFIG_KEY_MEMBER, GatewaySnapshotError
from buffer import GatewayBuffer
from gateway_recovery_link import (RADIO_RECOVERY_KEYS_MEMBER, RADIO_RECOVERY_MEMBER, RadioRecovery,
                                   load_radio_recovery_backup)
import identity
from server.api.gateway_recovery_ticket import sign_invitation
from setup_backup_restore import operation_id


class BackupStorageTest(unittest.TestCase):
    server_host = 'server.test'
    ssh_fingerprint = 'SHA256:' + 'a' * 43
    server_fingerprint = 'b' * 64

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.backups = BackupStore(Path(temporary.name) / 'state')

    @staticmethod
    def _capture(stage):
        result = {}
        for name in GATEWAY_MEMBERS:
            path = stage / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(name.encode())
            result[name] = path
        return result

    def _capture_server(self, stage):
        path = stage / backup_store.SERVER_MEMBER
        path.parent.mkdir(mode=0o700)
        content = b'fixture snapshot'
        path.write_bytes(content)
        path.chmod(0o600)
        return {backup_store.SERVER_MEMBER: path}, {
            'server_version': '1.0.0', 'host': self.server_host, 'sha256': sha256(content).hexdigest(),
            'source_fingerprint': self.server_fingerprint, 'ssh_fingerprint': self.ssh_fingerprint,
        }

    def _inspect_server(self, archive, secret):
        owner = 'setup:fixture'
        with self.backups.receive(owner) as (identifier, output):
            output.write(archive.read_bytes())
        details = self.backups.inspect(owner, identifier, 'server', secret)
        with self.backups.using_verified(owner, identifier, 'server') as (stage, metadata, digest):
            return details['created_at'], digest, metadata, (stage / backup_store.SERVER_MEMBER).read_bytes()

    def test_manual_server_copy_requests_recovery_authority_only_with_an_encrypted_archive(self):
        remote = object()

        def capture(_remote, _mode, stage, *, include_recovery_authority):
            self.assertIs(_remote, remote)
            self.assertEqual(_mode, 'native')
            files, metadata = self._capture_server(stage)
            if include_recovery_authority:
                files[backup_store.SERVER_MEMBER].write_bytes(b'protected authority fixture')
            return files, metadata

        with patch.object(backup_store, 'capture_server', side_effect=capture) as capture_server:
            for passphrase, expected in ((None, b'fixture snapshot'), (b'fixture archive password', b'protected authority fixture')):
                with self.subTest(encrypted=passphrase is not None):
                    result = self.backups.create_server(passphrase, remote, 'native')
                    archive, _ = self.backups.download(result['backup_id'])
                    self.assertEqual(self._inspect_server(archive, passphrase)[3], expected)
        self.assertEqual([attempt.kwargs['include_recovery_authority'] for attempt in capture_server.call_args_list],
                         [False, True])

    def _gateway_handover(self):
        root = self.backups.directory.parent
        database = root / 'gateway.db'
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        scope = {'deployment_id': '111213141516', 'gateway_uid': '212223242526'}
        with patch.object(identity, 'host_uid', return_value=scope['gateway_uid']):
            identity.WireIdentity(buffer.conn)
        authority = ec.generate_private_key(ec.SECP256R1())
        public = authority.public_key().public_bytes(serialization.Encoding.X962,
                                                      serialization.PublicFormat.UncompressedPoint)
        operation = secrets.token_bytes(16)
        now = int(time.time())
        wire = sign_invitation(authority, deployment_uid=bytes.fromhex(scope['deployment_id']),
                               previous_uid=bytes.fromhex('010203040506'),
                               replacement_uid=bytes.fromhex(scope['gateway_uid']), operation_id=operation,
                               generation=3, issued_at=now, expires_at=now + 600)
        previous = secrets.token_bytes(16)
        current = RadioRecovery(database).stage(wire, public, previous, deployment=scope['deployment_id'],
                                                gateway=scope['gateway_uid'])
        profile = validate_profile({**DEFAULTS, 'security_enabled': True}, current.hex())
        report_profile(database, profile, scope['gateway_uid'], secrets.token_hex(16), True)
        return {'database': database, 'preferences': root / 'preferences.json', **scope}, (wire, previous, current)

    def _upload_gateway(self, archive, passphrase):
        owner = 'setup:fixture'
        with self.backups.receive(owner) as (identifier, output):
            output.write(archive.read_bytes())
        self.backups.inspect(owner, identifier, 'gateway', passphrase)
        return self.backups.verified(owner, identifier, 'gateway')[0]

    def test_encrypted_copy_and_preflight_are_bound_to_owner_and_component(self):
        secret = b'backup storage test fixture'
        record = self.backups.create('gateway', '1.0.0', secret, self._capture, metadata={'gateway_uid': '0123456789ab'})
        self.assertEqual(self.backups.list(), [record])
        archive, info = self.backups.download(record['backup_id'])
        self.assertEqual(info['size_bytes'], archive.stat().st_size)
        with self.backups.receive('operator') as (identifier, output):
            output.write(archive.read_bytes())
        self.assertTrue(self.backups.upload_status('operator', identifier)['encrypted'])
        with self.assertRaisesRegex(BackupStoreError, 'backup_unknown'):
            self.backups.upload_status('other', identifier)
        with self.assertRaisesRegex(BackupStoreError, 'backup_passphrase_required'):
            self.backups.inspect('operator', identifier, 'gateway', None)
        with self.assertRaisesRegex(BackupStoreError, 'backup_passphrase_invalid'):
            self.backups.inspect('operator', identifier, 'gateway', b'incorrect')
        with self.assertRaisesRegex(BackupStoreError, 'backup_component_mismatch'):
            self.backups.inspect('operator', identifier, 'server', secret)
        details = self.backups.inspect('operator', identifier, 'gateway', secret)
        self.assertEqual(details['version'], '1.0.0')
        with self.assertRaisesRegex(BackupStoreError, 'backup_component_mismatch'):
            self.backups.verified('operator', identifier, 'server')

    def test_gateway_capture_preserves_only_the_configured_dns_origin_in_the_manifest(self):
        import backup_api

        identity_path = self.backups.directory.parent / 'identity.json'
        scope = {'gateway_uid': '212223242526', 'deployment_id': '111213141516'}
        with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(identity_path)}), \
                patch.object(backup_api, 'store', return_value=self.backups), \
                patch.object(backup_api, 'gateway_version', return_value='1.0.0'), \
                patch.object(backup_api.cloud_runtime, 'gateway_uid', return_value=scope['gateway_uid']), \
                patch.object(backup_api.cloud_runtime, 'deployment_id', return_value=scope['deployment_id']), \
                patch.object(backup_store, 'capture_gateway', side_effect=lambda stage, **kw: self._capture(stage)):
            for origin, expected, scheduled in (
                    ('https://Gateway.Example.test:8443', 'https://gateway.example.test:8443', False),
                    ('https://gateway.test:443', 'https://gateway.test', True),
                    ('https://192.0.2.10', None, False)):
                with self.subTest(origin=origin):
                    identity_path.write_text(json.dumps(dict(issuer='https://server.test/realms/modulinkr',
                                                             client_id='gateway-' + scope['deployment_id'],
                                                             client_secret='synthetic', public_origin=origin)))
                    identity_path.chmod(0o600)
                    passphrase = None
                    if scheduled:
                        backup_id = secrets.token_hex(16)
                        passphrase = secrets.token_hex(16).encode()
                        backup_api.capture_scheduled('gateway', passphrase.decode(), backup_id)
                    else:
                        backup_id = backup_api._capture_gateway(None)['backup_id']
                    archive, record = self.backups.download(backup_id)
                    with self.backups.receive('operator') as (identifier, output):
                        output.write(archive.read_bytes())
                    self.backups.inspect('operator', identifier, 'gateway', passphrase)
                    _, metadata = self.backups.verified('operator', identifier, 'gateway')
                    self.assertEqual(metadata, dict(scope, public_origin=expected) if expected else scope)
                    self.assertNotIn('public_origin', record)

    def test_gateway_handover_exports_pair_only_to_an_encrypted_copy_of_its_scope(self):
        args, (wire, old, current) = self._gateway_handover()
        secret = secrets.token_bytes(24)
        with patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container'}):
            for passphrase in (secret, None):
                with self.subTest(encrypted=passphrase is not None):
                    record = self.backups.create_gateway('1.0.0', passphrase, **args)
                    archive, _ = self.backups.download(record['backup_id'])
                    stage = self._upload_gateway(archive, passphrase)
                    context = load_radio_recovery_backup(stage)
                    self.assertEqual(context.wire, wire)
                    self.assertEqual((stage / RADIO_KEY_MEMBER).read_bytes(), current.hex().encode())
                    if passphrase is None:
                        self.assertFalse((stage / RADIO_RECOVERY_KEYS_MEMBER).exists())
                        self.assertIsNone(context.previous_key)
                        self.assertIsNone(context.radio_key)
                    else:
                        self.assertEqual((context.previous_key, context.radio_key), (old, current))

            for field in ('gateway_uid', 'deployment_id'):
                with self.subTest(different_scope=field):
                    different = {**args, field: '414243444546'}
                    record = self.backups.create_gateway('1.0.0', secret, **different)
                    archive, _ = self.backups.download(record['backup_id'])
                    stage = self._upload_gateway(archive, secret)
                    self.assertIsNone(load_radio_recovery_backup(stage))

            report_profile(args['database'], validate_profile(DEFAULTS), args['gateway_uid'], secrets.token_hex(16), True)
            with self.assertRaisesRegex(GatewaySnapshotError, '^gateway_recovery_backup_invalid$'):
                self.backups.create_gateway('1.0.0', secret, **args)

    def test_gateway_handover_refuses_incomplete_or_mismatched_archives(self):
        args, (_, _, current) = self._gateway_handover()
        secret = secrets.token_bytes(24)
        with patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container'}):
            record = self.backups.create_gateway('1.0.0', secret, **args)
        archive, _ = self.backups.download(record['backup_id'])
        stage = self._upload_gateway(archive, secret)
        original = {str(path.relative_to(stage)): path for path in (stage / 'gateway').iterdir()}
        metadata = {field: args[field] for field in ('deployment_id', 'gateway_uid')}
        invalid_key = self.backups.directory.parent / 'other.key'
        invalid_key.write_bytes(secrets.token_hex(16).encode())
        invalid_key.chmod(0o600)
        self.assertNotEqual(invalid_key.read_bytes(), current.hex().encode())
        empty_key = self.backups.directory.parent / 'empty.key'
        empty_key.write_bytes(bytes(16).hex().encode())
        empty_key.chmod(0o600)
        without_proof = {key: path for key, path in original.items() if key != RADIO_RECOVERY_MEMBER}
        without_pair = {key: path for key, path in original.items() if key != RADIO_RECOVERY_KEYS_MEMBER}
        cases = (
            ('missing proof', secret, without_proof, metadata, secret),
            ('missing pair', secret, without_pair, metadata, secret),
            ('foreign scope', secret, original, {**metadata, 'deployment_id': '313233343536'}, secret),
            ('foreign profile', secret, {**original, RADIO_KEY_MEMBER: invalid_key}, metadata, secret),
            ('plain pair', None, original, metadata, secret),
            ('empty profile key', None, {**without_pair, RADIO_KEY_MEMBER: empty_key}, metadata, None),
        )
        for case, passphrase, files, scope, supplied in cases:
            with self.subTest(case=case):
                crafted = self.backups.directory.parent / 'invalid-archive'
                crafted.unlink(missing_ok=True)
                backup_store.create_archive(crafted, files, components={'gateway': '1.0.0'},
                                            passphrase=passphrase, metadata=scope)
                with self.assertRaisesRegex(BackupStoreError, '^backup_archive_invalid$'):
                    self._upload_gateway(crafted, supplied)

    def test_reupload_keeps_the_operation_after_the_first_session_expires(self):
        secret = b'backup storage test fixture'
        record = self.backups.create('gateway', '1.0.0', secret, self._capture, metadata={})
        archive, _ = self.backups.download(record['backup_id'])
        content = archive.read_bytes()

        def upload(owner):
            with self.backups.receive(owner) as (identifier, output):
                output.write(content)
            inspected = self.backups.inspect(owner, identifier, 'gateway', secret)
            self.assertNotIn('manifest_digest', inspected)
            return identifier

        first = upload('setup:first')
        with self.backups.using_verified('setup:first', first, 'gateway') as (_, _, first_digest):
            self.assertRegex(first_digest, r'^[0-9a-f]{64}$')
        later = time.time() + UPLOAD_LIFETIME + 1
        with patch('backup_store.time.time', return_value=later):
            with self.assertRaisesRegex(BackupStoreError, 'backup_session_expired'):
                with self.backups.using_verified('setup:first', first, 'gateway'):
                    self.fail('La carga de la sesión caducada sigue accesible.')
            with self.assertRaisesRegex(BackupStoreError, 'backup_unknown'):
                with self.backups.using_verified('setup:second', first, 'gateway'):
                    self.fail('Otra sesión pudo abrir la primera carga.')
            second = upload('setup:second')
            with self.backups.using_verified('setup:second', second, 'gateway') as (_, _, second_digest):
                self.assertEqual(second_digest, first_digest)
        self.assertNotEqual(second, first)
        destination = dict(mode='native', ssh_fingerprint='SHA256:' + 'a' * 43, backup_fingerprint=None)
        self.assertEqual(operation_id(first_digest, None, hostname='Server.Test', **destination),
                         operation_id(second_digest, None, hostname='server.test', **destination))

    def test_interrupted_server_archive_repair_preserves_the_manifest_and_restore_operation(self):
        identifier = '1' * 32
        secret = b'backup storage test fixture'
        created_at = datetime.fromisoformat('2026-03-08T12:09:10.123456+00:00')
        create_archive = backup_store.create_archive

        def create_original(*args, **kwargs):
            return create_archive(*args, **kwargs, created_at=created_at)

        with patch.object(backup_store, 'create_archive', side_effect=create_original):
            record = self.backups.create('server', '', secret, self._capture_server, metadata={}, identifier=identifier)
        archive, _ = self.backups.download(identifier)
        original = self._inspect_server(archive, secret)
        self.assertEqual(original[0], created_at.isoformat())
        self.assertNotEqual(original[0], record['created_at'])
        original_bytes = archive.read_bytes()
        damaged = original_bytes[:-1] + bytes([original_bytes[-1] ^ 1])
        archive.write_bytes(damaged)
        replace = os.replace

        def interrupt_publication(source, destination):
            replace(source, destination)
            if Path(destination) == archive:
                raise InterruptedError()

        self.backups.acknowledge_server_captures(self.server_host, self.ssh_fingerprint, self.fail)
        with patch.object(backup_store.os, 'replace', side_effect=interrupt_publication):
            with self.assertRaises(InterruptedError):
                self.backups.repair_server_capture(identifier, self.server_host, self.ssh_fingerprint,
                                                   secret, self._capture_server)
        repaired = self.backups.repair_server_capture(identifier, self.server_host, self.ssh_fingerprint,
                                                      secret, self.fail)
        self.assertEqual(repaired['created_at'], record['created_at'])
        integrity = json.loads((archive.parent / 'archive-integrity.json').read_bytes())
        self.assertEqual(integrity, {'sha256': sha256(archive.read_bytes()).hexdigest()})
        repaired_manifest = self._inspect_server(archive, secret)
        self.assertEqual(repaired_manifest, original)
        destination = dict(hostname=self.server_host, mode='native', ssh_fingerprint=self.ssh_fingerprint,
                           backup_fingerprint=self.server_fingerprint)
        self.assertEqual(operation_id('c' * 64, original[1], **destination),
                         operation_id('c' * 64, repaired_manifest[1], **destination))
        preserved, = (self.backups.directory / 'damaged').iterdir()
        self.assertEqual(preserved.read_bytes(), damaged)

    def test_server_repair_checks_the_pinned_manifest_and_accepts_a_legacy_receipt(self):
        identifier = '2' * 32
        record = self.backups.create('server', '', None, self._capture_server, metadata={}, identifier=identifier)
        archive, _ = self.backups.download(identifier)
        archive.write_bytes(b'damaged')
        self.backups.acknowledge_server_captures(self.server_host, self.ssh_fingerprint, self.fail)
        path = archive.parent / 'server-capture.json'
        receipt = json.loads(path.read_bytes())
        backup_store._atomic_json(path, {**receipt, 'manifest_created_at': '2026-03-01T10:00:00+00:00'})
        with self.assertRaises(backup_store.BackupIntegrityError):
            self.backups.repair_server_capture(identifier, self.server_host, self.ssh_fingerprint,
                                               None, self._capture_server)
        self.assertEqual(archive.read_bytes(), b'damaged')
        del receipt['manifest_created_at'], receipt['manifest_digest']
        backup_store._atomic_json(path, receipt)
        self.backups.repair_server_capture(identifier, self.server_host, self.ssh_fingerprint,
                                           None, self._capture_server)
        self.assertEqual(self._inspect_server(archive, None)[0], record['created_at'])

    def test_missing_server_archive_is_published_atomically_and_requires_acknowledgment(self):
        identifier = '3' * 32
        secret = b'backup storage test fixture'
        record = self.backups.create('server', '', secret, self._capture_server, metadata={}, identifier=identifier)
        archive, _ = self.backups.download(identifier)
        original = self._inspect_server(archive, secret)
        self.assertTrue(self.backups.retain_server_receipt(identifier, record))
        archive.parent.rename(self.backups.directory / 'held-archive')
        self.assertEqual(self.backups.blocked_server_captures(self.server_host, 'SHA256:' + 'z' * 43), [])
        rename = os.rename

        def interrupt_publication(source, destination):
            if Path(destination) == archive.parent:
                raise InterruptedError()
            rename(source, destination)

        with patch.object(backup_store.os, 'rename', side_effect=interrupt_publication):
            with self.assertRaises(InterruptedError):
                self.backups.repair_server_capture(identifier, self.server_host, self.ssh_fingerprint,
                                                   secret, self._capture_server)
        self.assertEqual(self.backups.list(), [])
        self.assertTrue(self.backups.server_receipt_retained(identifier))

        reopened = BackupStore(self.backups.directory)
        repaired = reopened.repair_server_capture(identifier, self.server_host, self.ssh_fingerprint,
                                                  secret, self._capture_server)
        self.assertEqual(repaired['created_at'], record['created_at'])
        self.assertEqual(self._inspect_server(archive, secret), original)
        acknowledgment = Mock(side_effect=(False, True))
        reopened.acknowledge_server_captures(self.server_host, self.ssh_fingerprint, acknowledgment)
        self.assertTrue(reopened.server_receipt_retained(identifier))
        reopened = BackupStore(self.backups.directory)
        reopened.acknowledge_server_captures(self.server_host, self.ssh_fingerprint, acknowledgment)
        self.assertFalse(reopened.server_receipt_retained(identifier))
        self.assertEqual(acknowledgment.call_count, 2)
        self.assertEqual(acknowledgment.call_args_list[0], acknowledgment.call_args_list[1])

    def test_node_configuration_key_requires_an_encrypted_gateway_archive(self):
        secret = b'backup storage test fixture'
        key_bytes = secrets.token_bytes(32)

        def capture(stage):
            files = self._capture(stage)
            key = stage / NODE_CONFIG_KEY_MEMBER
            key.write_bytes(key_bytes)
            files[NODE_CONFIG_KEY_MEMBER] = key
            return files

        with self.assertRaisesRegex(BackupStoreError, 'backup_passphrase_required'):
            self.backups.create('gateway', '1.0.0', None, capture, metadata={})
        record = self.backups.create('gateway', '1.0.0', secret, capture, metadata={})
        archive, _ = self.backups.download(record['backup_id'])
        with self.backups.receive('operator') as (identifier, output):
            output.write(archive.read_bytes())
        self.backups.inspect('operator', identifier, 'gateway', secret)
        with self.backups.using_verified('operator', identifier, 'gateway') as (stage, _, _):
            self.assertEqual((stage / NODE_CONFIG_KEY_MEMBER).read_bytes(), key_bytes)

        with tempfile.TemporaryDirectory() as external:
            location = Path(external)
            plain = location / 'malformed-gateway.tar.gz'
            backup_store.create_archive(plain, capture(location), components={'gateway': '1.0.0'})
            with self.backups.receive('operator') as (identifier, output):
                output.write(plain.read_bytes())
        with self.assertRaisesRegex(BackupStoreError, 'backup_archive_invalid'):
            self.backups.inspect('operator', identifier, 'gateway', None)

    def test_rechecking_a_copy_retires_the_previous_extraction(self):
        secret = b'backup storage test fixture'
        record = self.backups.create('gateway', '1.0.0', secret, self._capture, metadata={})
        archive, _ = self.backups.download(record['backup_id'])
        with self.backups.receive('operator') as (identifier, output):
            output.write(archive.read_bytes())

        self.backups.inspect('operator', identifier, 'gateway', secret)
        first, _ = self.backups.verified('operator', identifier, 'gateway')
        with self.assertRaisesRegex(BackupStoreError, 'backup_passphrase_invalid'):
            self.backups.inspect('operator', identifier, 'gateway', b'incorrect')
        self.assertTrue(first.is_dir())

        self.backups.inspect('operator', identifier, 'gateway', secret)
        current, _ = self.backups.verified('operator', identifier, 'gateway')
        self.assertTrue(current.is_dir())
        self.assertFalse(first.exists())
        self.assertEqual(list(current.parent.parent.glob('.verify-*')), [current.parent])

    def test_cleanup_skips_inputs_in_use(self):
        record = self.backups.create('gateway', '1.0.0', None, self._capture, metadata={})
        archive, _ = self.backups.download(record['backup_id'])
        with self.backups.receive('operator') as (identifier, output):
            output.write(archive.read_bytes())
            upload = self.backups.uploads / identifier
            os.utime(upload, (1, 1))
            self.backups.clean_uploads()
            self.assertTrue(upload.is_dir())

        self.backups.inspect('operator', identifier, 'gateway', None)
        os.utime(upload, (1, 1))
        with self.backups.using_verified('operator', identifier, 'gateway') as (stage, _, _):
            self.backups.clean_uploads()
            self.assertTrue(stage.is_dir())
            with self.assertRaisesRegex(BackupStoreError, 'backup_restore_running'):
                self.backups.inspect('operator', identifier, 'gateway', None)

        self.backups.clean_uploads()
        self.assertFalse(upload.exists())

    def test_reopening_store_discards_only_private_captures_abandoned_after_process_exit(self):
        published = self.backups.create('gateway', '1.0.0', None, self._capture, metadata={})
        unrelated = self.backups.exports / '.capture-manual-folder'
        unrelated.mkdir(mode=0o700)
        script = '''
import os
from pathlib import Path
import sys
from backup_store import BackupStore

def interrupt(stage):
    (stage / 'synthetic-snapshot').write_bytes(b'test fixture')
    os._exit(71)

BackupStore(Path(sys.argv[1])).create('gateway', '1.0.0', b'fixture', interrupt, metadata={})
'''
        result = subprocess.run([sys.executable, '-c', script, str(self.backups.directory)],
                                env={**os.environ, 'PYTHONPATH': os.pathsep.join(sys.path)},
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 71, result.stderr)
        self.assertEqual(len(list(self.backups.directory.glob('.snapshot-*'))), 1)
        abandoned = next(path for path in self.backups.exports.glob('.capture-*') if path != unrelated)

        reopened = BackupStore(self.backups.directory)
        self.assertFalse(list(reopened.directory.glob('.snapshot-*')))
        self.assertFalse(abandoned.exists())
        self.assertTrue(unrelated.is_dir())
        self.assertEqual(reopened.list(), [published])

    def test_opening_another_store_does_not_remove_an_active_capture(self):
        def capture(stage):
            data = self._capture(stage)
            BackupStore(self.backups.directory)
            self.assertTrue(all(path.is_file() for path in data.values()))
            self.assertEqual(len(list(self.backups.exports.glob('.capture-*'))), 1)
            return data

        entry = self.backups.create('gateway', '1.0.0', b'fixture', capture, metadata={})
        self.assertEqual(self.backups.list(), [entry])

    def test_export_syncs_both_receipts_before_publishing_the_complete_backup(self):
        calls = []
        sync_directory = backup_store.sync_directory
        rename = os.rename

        def record_directory(path):
            calls.append(path)
            sync_directory(path)

        def record_rename(source, destination):
            self.assertTrue((source / 'backup.json').is_file())
            integrity = source / 'archive-integrity.json'
            self.assertEqual(integrity.stat().st_mode & 0o777, 0o600)
            digest = sha256((source / 'archive').read_bytes()).hexdigest()
            self.assertEqual(json.loads(integrity.read_text()), {'sha256': digest})
            calls.append('rename')
            rename(source, destination)

        with patch('backup_store.sync_directory', side_effect=record_directory), \
                patch('backup_store.os.rename', side_effect=record_rename):
            self.backups.create('gateway', '1.0.0', None, self._capture, metadata={})

        staging, receipt_sync, publication, exports = calls
        self.assertTrue(staging.name.startswith('.capture-'))
        self.assertEqual(staging.parent, self.backups.exports)
        self.assertEqual(receipt_sync, staging)
        self.assertEqual(publication, 'rename')
        self.assertEqual(exports, self.backups.exports)

    def test_upload_syncs_the_archive_before_the_receipt(self):
        record = self.backups.create('gateway', '1.0.0', None, self._capture, metadata={})
        archive, _ = self.backups.download(record['backup_id'])
        calls = []
        sync = os.fsync

        def record_sync(descriptor):
            calls.append(os.fstat(descriptor).st_ino)
            sync(descriptor)

        with patch('backup_store.os.fsync', side_effect=record_sync):
            with self.backups.receive('operator') as (identifier, output):
                output.write(archive.read_bytes())

        upload = self.backups.uploads / identifier
        self.assertEqual(calls, [path.stat().st_ino for path in
                                 (self.backups.uploads, upload / 'archive', upload / 'upload.json', upload)])

    def test_failed_directory_sync_after_inspection_leaves_the_referenced_extraction_available(self):
        record = self.backups.create('gateway', '1.0.0', None, self._capture, metadata={})
        archive, _ = self.backups.download(record['backup_id'])
        with self.backups.receive('operator') as (identifier, output):
            output.write(archive.read_bytes())

        with patch('backup_store.sync_directory', side_effect=OSError('directory sync failed')):
            with self.assertRaises(OSError):
                self.backups.inspect('operator', identifier, 'gateway', None)

        stage, _ = self.backups.verified('operator', identifier, 'gateway')
        self.assertEqual({name: (stage / name).read_bytes() for name in GATEWAY_MEMBERS},
                         {name: name.encode() for name in GATEWAY_MEMBERS})

    def test_restore_progress_is_only_visible_to_owner_or_operation_capability(self):
        jobs = BackupJobs(self.backups.directory / 'jobs')
        finish = Event()
        try:
            started = jobs.start('operator', lambda: finish.wait(3))
            self.assertEqual(jobs.status(started['job_id'], owner='operator')['state'], 'running')
            with self.assertRaisesRegex(BackupStoreError, 'backup_restore_running'):
                jobs.start('operator', lambda: None)
            with self.assertRaisesRegex(BackupStoreError, 'backup_unknown'):
                jobs.status(started['job_id'], owner='another operator', capability=secrets.token_urlsafe(32))
            status = jobs.status(started['job_id'], capability=started['operation_access'])
            self.assertNotIn('operation_access', status)
        finally:
            finish.set()
        for _ in range(100):
            if jobs.status(started['job_id'], owner='operator')['state'] == 'completed':
                break
            time.sleep(0.01)
        else:
            self.fail('Restore did not retain its completion state')

    def test_restore_status_reports_uncertainty_when_the_final_receipt_cannot_be_saved(self):
        jobs = BackupJobs(self.backups.directory / 'jobs')
        save_failed, cleaned = Event(), Event()

        def persist(path, value):
            if value['state'] == 'completed':
                save_failed.set()
                raise OSError('fixture write failure')
            backup_store._atomic_json(path, value)

        with patch('backup_jobs._atomic_json', side_effect=persist):
            started = jobs.start('operator', lambda: None, on_completed=cleaned.set)
            self.assertTrue(save_failed.wait(3))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                status = jobs.status(started['job_id'], capability=started['operation_access'])
                if status['state'] != 'running':
                    break
                time.sleep(0.01)
        self.assertEqual(status['state'], 'uncertain')
        self.assertEqual(status['error'], 'backup_restore_status_unknown')
        self.assertFalse(cleaned.is_set())
