from contextlib import nullcontext
from datetime import datetime
import fcntl
import ftplib
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import backup_api
from backup_destinations import BackupDestinationError
from backup_schedule import BackupSchedule, BackupScheduleError, DEFAULTS, _slot
from backup_store import BackupStore, archive_passphrase
from setup_state import SetupError
from shared.backup.archive import BackupArchiveError, extract_archive, inspect_archive
from test_backup_destinations import ExampleFTPS, OTHER, destination


def moment(value):
    return datetime.fromisoformat(value + '+00:00')


DESTINATION = dict(kind='smb', host='storage.test', port=445, path='/backups/test', username='backups',
                   credential='test-credential')
SSH_ORIGIN = 'SHA256:' + 'A' * 43


class Interrupted(BaseException):
    pass


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = BackupStore(self.root / 'backups')
        self.schedule = BackupSchedule(self.store, 'gateway')
        self.settings = {**DEFAULTS, 'enabled': True, 'destination': DESTINATION}
        self.created = []
        self.enterContext(patch('backup_destinations._smb_client'))

    def capture(self, component, passphrase, identifier):
        def source(directory):
            data = directory / 'data'
            data.write_text('snapshot')
            return {f'{component}/snapshot': data}

        self.created.append(identifier)
        return self.store.create(component, '1.0.0', passphrase, source, metadata={}, identifier=identifier)

    def test_schedule_redacts_and_preserves_secrets(self):
        now = moment('2026-03-28T10:00:00')
        values = {**self.settings, 'encrypted': True, 'passphrase': 'test-passphrase'}
        result = self.schedule.configure(values, now)
        self.assertNotIn('credential', result['destination'])
        self.assertTrue(result['credential_saved'])
        self.assertTrue(result['passphrase_saved'])
        self.assertIsNone(result['passphrase'])
        self.assertEqual(self.schedule.path.stat().st_mode & 0o777, 0o600)
        destination = {**DESTINATION, 'credential': None}
        reused = self.schedule.configure({**values, 'passphrase': None, 'destination': destination}, now)
        self.assertTrue(reused['passphrase_saved'])
        with self.assertRaisesRegex(BackupScheduleError, 'backup_destination_credential_required'):
            self.schedule.configure({**values, 'destination': {**destination, 'host': 'different.test'}}, now)

    def test_retry_uses_the_durable_archive_and_keeps_dates_distinct(self):
        before = moment('2026-03-28T02:45:00')
        due = moment('2026-03-28T03:01:00')
        self.schedule.configure(self.settings, before)
        with patch('backup_schedule._date', side_effect=lambda value=None: value or due), \
                patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
            self.schedule.run_due(self.capture, due)
            saved = self.schedule.status(due)
            self.assertIsNotNone(saved['last_created_at'])
            self.assertIsNone(saved['last_delivered_at'])
            self.assertEqual(saved['error'], 'backup_destination_unavailable')
            self.assertEqual(saved['retry_at'], moment('2026-03-28T03:06:00').isoformat())
            self.assertEqual(saved['next_run_at'], moment('2026-03-29T03:00:00').isoformat())

        reopened = BackupSchedule(self.store, 'gateway')
        retry = moment('2026-03-28T03:10:00')
        with patch('backup_schedule.upload_backup') as deliver:
            reopened.run_due(self.capture, retry)
            reopened.run_due(self.capture, retry)
        self.assertEqual(len(self.created), 1)
        deliver.assert_called_once()
        self.assertEqual(reopened.status(retry)['last_created_at'], saved['last_created_at'])
        self.assertIsNotNone(reopened.status(retry)['last_delivered_at'])
        self.assertIsNone(reopened.status(retry)['error'])
        self.assertIsNone(reopened.status(retry)['retry_at'])

    def test_passphrase_rotation_keeps_pending_archive_and_encrypts_next_capture_with_new_key(self):
        before = moment('2030-03-28T02:45:00')
        due = moment('2030-03-28T03:01:00')
        retry = moment('2030-03-28T03:10:00')
        initial = {**self.settings, 'encrypted': True, 'passphrase': 'initial-fixture-passphrase'}
        updated = {**initial, 'passphrase': 'updated-fixture-passphrase'}
        self.schedule.configure(initial, before)

        def capture(component, passphrase, identifier):
            return self.capture(component, archive_passphrase(passphrase), identifier)

        with patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
            self.schedule.run_due(capture, due)
        previous, = self.created
        archive, _ = self.store.download(previous)
        pending_bytes = archive.read_bytes()
        self.schedule.configure(updated, retry)

        with patch('backup_schedule.upload_backup') as deliver:
            self.schedule.run_due(capture, retry)
            self.assertEqual(self.created, [previous])
            deliver.assert_called_once()
            self.assertEqual(deliver.call_args.args[1].read_bytes(), pending_bytes)
            self.assertEqual(deliver.call_args.args[2], f'modulinkr-gateway-{previous}.mlbackup')
            self.schedule.run_due(capture, moment('2030-03-29T03:01:00'))
        self.assertEqual(deliver.call_count, 2)
        _, current = self.created
        new_archive, _ = self.store.download(current)
        self.assertEqual(deliver.call_args.args[1], new_archive)
        inspect_archive(archive, passphrase=archive_passphrase(initial['passphrase']))
        inspect_archive(new_archive, passphrase=archive_passphrase(updated['passphrase']))
        with self.assertRaises(BackupArchiveError):
            inspect_archive(new_archive, passphrase=archive_passphrase(initial['passphrase']))

    def test_enabling_encryption_does_not_deliver_a_pending_plaintext_archive(self):
        self.schedule.configure(self.settings, moment('2030-03-28T02:45:00'))
        with patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
            self.schedule.run_due(self.capture, moment('2030-03-28T03:01:00'))
        previous, = self.created
        retry = moment('2030-03-28T03:10:00')
        self.schedule.configure({**self.settings, 'encrypted': True, 'passphrase': 'test-passphrase'}, retry)
        with patch('backup_schedule.upload_backup') as deliver:
            self.schedule.run_due(self.capture, retry)
        deliver.assert_not_called()
        archive, record = self.store.download(previous)
        self.assertTrue(archive.is_file())
        self.assertFalse(record['encrypted'])

    def test_disabling_server_encryption_waits_for_the_intact_pending_archive(self):
        before = moment('2030-03-28T02:45:00')
        due = moment('2030-03-28T03:01:00')
        change = moment('2030-03-28T03:10:00')
        passphrase = 'fixture-passphrase'
        initial = {**self.settings, 'encrypted': True, 'passphrase': passphrase}
        disabled = {**initial, 'encrypted': False, 'passphrase': None}
        inner = b'fixture signed server capture'

        def source(directory):
            path = directory / backup_api.SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(inner)
            return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host='server.test',
                sha256=sha256(inner).hexdigest(), source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

        for damage in ('missing-archive', 'missing-export', 'different-digest'):
            with self.subTest(damage=damage):
                store = BackupStore(self.root / damage)
                schedule = BackupSchedule(store, 'server')
                schedule.configure(initial, before)

                def capture(component, secret, identifier):
                    return store.create(component, '', archive_passphrase(secret), source, metadata={}, identifier=identifier)

                with patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
                    schedule.run_due(capture, due)
                pending = schedule._load()['pending']
                archive, record = store.download(pending['id'])
                original = archive.read_bytes()
                config = schedule.path.read_bytes()
                marker = archive.parent / 'server-capture.json'
                receipt = marker.read_bytes()
                if damage == 'different-digest':
                    self.corrupt_archive(archive, passphrase=archive_passphrase(passphrase))
                    self.assertEqual(archive.stat().st_size, len(original))
                else:
                    missing = archive if damage == 'missing-archive' else archive.parent
                    stored = missing.rename(self.root / f'held-{damage}')
                    if damage == 'missing-archive':
                        self.assertTrue((archive.parent / 'backup.json').is_file())

                with self.assertRaisesRegex(BackupScheduleError, '^backup_schedule_busy$'):
                    schedule.configure(disabled, change)
                self.assertEqual(schedule.path.read_bytes(), config)
                self.assertEqual(schedule._load()['pending'], pending)
                self.assertEqual(schedule._load()['config']['passphrase'], passphrase)

                if damage == 'different-digest':
                    archive.write_bytes(original)
                else:
                    stored.rename(missing)
                self.assertEqual(marker.read_bytes(), receipt)
                updated = schedule.configure(disabled, change)
                self.assertFalse(updated['encrypted'])
                self.assertFalse(updated['passphrase_saved'])
                self.assertEqual(store.download(pending['id']), (archive, record))
                self.assertEqual(archive.read_bytes(), original)

    def test_disabling_server_encryption_checks_delivered_archives_awaiting_ack_from_active_server(self):
        host, passphrase = 'server.test', 'fixture-passphrase'
        initial = {**self.settings, 'encrypted': True, 'passphrase': passphrase}
        disabled = {**initial, 'encrypted': False, 'passphrase': None}
        before = moment('2030-03-28T02:45:00')
        due = moment('2030-03-28T03:01:00')
        inner = b'fixture signed server capture'
        schedule = BackupSchedule(self.store, 'server')
        schedule.configure(initial, before)

        def source(directory):
            path = directory / backup_api.SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(inner)
            return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host,
                sha256=sha256(inner).hexdigest(), source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

        def capture(component, secret, identifier):
            self.store.create(component, '', archive_passphrase(secret), source, metadata={}, identifier=identifier)

        with patch('backup_schedule.upload_backup') as deliver:
            schedule.run_due(capture, due)
        delivered = schedule._load()
        self.assertIsNone(delivered['pending'])
        delivery, = delivered['delivered']
        archive, _ = self.store.download(delivery['id'])
        deliver.assert_called_once()
        self.assertEqual(deliver.call_args.args[1:3], (archive, delivery['filename']))
        marker = archive.parent / 'server-capture.json'
        receipt = marker.read_bytes()
        self.assertNotIn(b'integrity_blocked', receipt)
        held_archive = archive.rename(self.root / 'held-archive')
        self.assertTrue((archive.parent / 'backup.json').is_file())
        settings_before = schedule.path.read_bytes()

        with patch.object(backup_api, 'store', return_value=self.store), \
                patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url=f'https://{host}')), \
                patch.object(backup_api.scheduled_server_backup, 'source_origin', return_value=SSH_ORIGIN) as origin:
            with self.assertRaisesRegex(BackupScheduleError, '^backup_schedule_busy$'):
                backup_api._configure_schedule('server', disabled)
            self.assertEqual(schedule.path.read_bytes(), settings_before)
            self.assertEqual(schedule._load()['config']['passphrase'], passphrase)
            self.assertEqual(marker.read_bytes(), receipt)

            origin.return_value = 'SHA256:' + 'B' * 43
            updated = backup_api._configure_schedule('server', disabled)
            self.assertFalse(updated['encrypted'])
            self.assertFalse(updated['passphrase_saved'])
            self.assertFalse(archive.exists())
            self.assertEqual(marker.read_bytes(), receipt)

            backup_api._configure_schedule('server', initial)
            origin.return_value = SSH_ORIGIN
            held_archive.rename(archive)
            updated = backup_api._configure_schedule('server', disabled)
            self.assertFalse(updated['encrypted'])
            self.assertFalse(updated['passphrase_saved'])

    def test_paused_server_schedule_keeps_repair_key_when_the_active_origin_cannot_be_confirmed(self):
        host, passphrase = 'server.test', 'fixture-passphrase'
        initial = {**self.settings, 'encrypted': True, 'passphrase': passphrase}
        paused = {**initial, 'enabled': False, 'passphrase': None}
        disabled = {**paused, 'encrypted': False}
        inner = b'fixture signed server capture'
        schedule = BackupSchedule(self.store, 'server')
        schedule.configure(initial, moment('2030-03-28T02:45:00'))

        def capture(component, secret, identifier):
            def source(directory):
                path = directory / backup_api.SERVER_MEMBER
                path.parent.mkdir()
                path.write_bytes(inner)
                return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host,
                    sha256=sha256(inner).hexdigest(), source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

            self.store.create(component, '', archive_passphrase(secret), source, metadata={}, identifier=identifier)

        with patch('backup_schedule.upload_backup'):
            schedule.run_due(capture, moment('2030-03-28T03:01:00'), server_source=(host, SSH_ORIGIN))
        state = schedule._load()
        self.assertIsNone(state['pending'])
        delivery, = state['delivered']
        identifier = delivery['id']
        archive, _ = self.store.download(identifier)
        held = archive.parent.rename(self.root / 'held-export')
        self.assertTrue(self.store.server_receipt_retained(identifier))
        saved = schedule.path.read_bytes()
        cloud = SimpleNamespace(url=f'https://{host}')

        with patch.object(backup_api, 'store', return_value=self.store), \
                patch.object(backup_api.cloud_runtime, 'settings', return_value=cloud), \
                patch.object(backup_api.scheduled_server_backup, 'source_origin', return_value=None):
            for url in (f'https://{host}', ''):
                with self.subTest(url=url):
                    cloud.url = url
                    with self.assertRaisesRegex(BackupScheduleError, '^backup_schedule_busy$'):
                        backup_api._configure_schedule('server', disabled)
                    self.assertEqual(schedule.path.read_bytes(), saved)

            saved_pause = backup_api._configure_schedule('server', paused)
            self.assertFalse(saved_pause['enabled'])
            self.assertTrue(saved_pause['encrypted'])
            self.assertEqual(schedule._load()['config']['passphrase'], passphrase)
            self.assertEqual(self.store.blocked_server_captures(host, None), [])
            self.assertTrue(self.store.server_receipt_retained(identifier))

            held.rename(archive.parent)
            updated = backup_api._configure_schedule('server', disabled)
            self.assertFalse(updated['encrypted'])
            self.assertFalse(updated['passphrase_saved'])

    def test_delivered_server_capture_is_repaired_after_losing_its_local_directory(self):
        host, passphrase = 'server.test', 'fixture-passphrase'
        initial = {**self.settings, 'destination': destination(), 'encrypted': True, 'passphrase': passphrase}
        disabled = {**initial, 'encrypted': False, 'passphrase': None}
        inner = b'fixture signed server capture'
        digest = sha256(inner).hexdigest()
        before = moment('2030-03-28T02:45:00')
        due = moment('2030-03-28T03:01:00')
        schedule = BackupSchedule(self.store, 'server')
        schedule.configure(initial, before)
        external = ExampleFTPS()

        def collect(stage, identifier, public_host, *, limit, original=None, include_recovery_authority=False):
            self.assertEqual(public_host, host)
            self.assertGreater(limit, len(inner))
            self.assertTrue(include_recovery_authority)
            path = stage / backup_api.SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(inner)
            return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host, sha256=digest,
                source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

        with patch.object(backup_api, 'store', side_effect=lambda: BackupStore(self.store.directory)), \
                patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url=f'https://{host}')), \
                patch.object(backup_api.scheduled_server_backup, 'resume_replacement'), \
                patch.object(backup_api.scheduled_server_backup, 'source_origin', return_value=SSH_ORIGIN), \
                patch.object(backup_api.scheduled_server_backup, 'capture', side_effect=collect) as capture, \
                patch.object(backup_api.scheduled_server_backup, 'acknowledge', side_effect=[False, True]) as ack, \
                patch('backup_destinations._FTPSClient', return_value=external), \
                patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}):
            schedule.run_due(backup_api.capture_scheduled, due, server_source=(host, SSH_ORIGIN))
            delivered = schedule._load()
            self.assertIsNone(delivered['pending'])
            delivery, = delivered['delivered']
            identifier = delivery['id']
            archive, original_record = self.store.download(identifier)
            original_manifest = inspect_archive(archive, passphrase=archive_passphrase(passphrase))
            original_bytes = archive.read_bytes()
            original_files = external.files.copy()
            self.assertEqual(original_files, {OTHER: b'other backup', delivery['filename']: original_bytes})
            ack.assert_called_once_with(identifier, digest, host, ssh_fingerprint=SSH_ORIGIN)
            archive.parent.rename(self.root / 'unavailable-export')
            self.assertFalse(archive.parent.exists())
            self.assertTrue(self.store.server_receipt_retained(identifier))

            with self.assertRaisesRegex(BackupScheduleError, '^backup_schedule_busy$'):
                backup_api._configure_schedule('server', disabled)
            self.assertEqual(schedule._load()['config']['passphrase'], passphrase)
            self.assertEqual(backup_api.resume_scheduled_server(), (host, SSH_ORIGIN))
            backup_api.resume_scheduled_server()
            schedule.run_due(backup_api.capture_scheduled, due, server_source=(host, SSH_ORIGIN))

        self.assertEqual([attempt.args[1] for attempt in capture.call_args_list], [identifier, identifier])
        self.assertEqual([attempt.kwargs.get('original') for attempt in capture.call_args_list], [None, (SSH_ORIGIN, digest)])
        self.assertEqual(ack.call_args_list, [call(identifier, digest, host, ssh_fingerprint=SSH_ORIGIN)] * 2)
        rebuilt, record = self.store.download(identifier)
        self.assertEqual(rebuilt, archive)
        self.assertEqual(record['backup_id'], identifier)
        self.assertEqual(record['created_at'], original_record['created_at'])
        self.assertEqual(inspect_archive(rebuilt, passphrase=archive_passphrase(passphrase)), original_manifest)
        self.assertEqual([entry['backup_id'] for entry in self.store.list()], [identifier])
        self.assertEqual(schedule._load(), delivered)
        self.assertEqual(external.files, original_files)
        self.assertEqual(sum(event[0] == 'write' for event in external.events), 1)
        self.assertFalse(self.store.server_receipt_retained(identifier))
        self.assertFalse((rebuilt.parent / 'server-capture.json').exists())

    def test_expired_server_capture_cannot_restart_a_lost_pending_export(self):
        host = 'server.test'
        inner = b'fixture signed server capture'
        digest = sha256(inner).hexdigest()
        schedule = BackupSchedule(self.store, 'server')
        schedule.configure(self.settings, moment('2030-03-28T02:45:00'))
        due = moment('2030-03-28T03:01:00')

        def source(directory):
            path = directory / backup_api.SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(inner)
            return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host, sha256=digest,
                source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

        def capture(component, secret, identifier):
            self.store.create(component, '', archive_passphrase(secret), source, metadata={}, identifier=identifier)

        with patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
            schedule.run_due(capture, due, server_source=(host, SSH_ORIGIN))
        pending = schedule._load()['pending']
        identifier = pending['id']
        archive, _ = self.store.download(identifier)
        archive.parent.rename(self.root / 'unavailable-export')
        self.assertTrue(self.store.server_receipt_retained(identifier))

        expired = backup_api.scheduled_server_backup.ServerCaptureGone('backup_server_failed')
        with patch.object(backup_api, 'store', return_value=self.store), \
                patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url=f'https://{host}')), \
                patch.object(backup_api.scheduled_server_backup, 'resume_replacement'), \
                patch.object(backup_api.scheduled_server_backup, 'source_origin', return_value=SSH_ORIGIN), \
                patch.object(backup_api.scheduled_server_backup, 'capture', side_effect=expired) as collect, \
                patch.object(backup_api.scheduled_server_backup, 'acknowledge') as ack, \
                patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}):
            self.assertEqual(backup_api.resume_scheduled_server(), (host, SSH_ORIGIN))
            backup_api.resume_scheduled_server()
            restart = Mock()
            schedule.run_due(restart, moment('2030-03-28T03:30:00'), server_source=(host, SSH_ORIGIN))
        restart.assert_not_called()
        ack.assert_not_called()
        collect.assert_called_once()
        self.assertEqual(collect.call_args.args[1:], (identifier, host))
        self.assertEqual(collect.call_args.kwargs['original'], (SSH_ORIGIN, digest))
        self.assertFalse(self.store.server_receipt_retained(identifier))
        self.assertFalse(archive.parent.exists())
        current = schedule._load()
        self.assertIsNone(current['pending'])
        self.assertEqual(current['settled'], pending['slot'])
        self.assertEqual(current['delivered'], [])

    def test_receipt_from_replaced_server_does_not_hold_a_lost_pending_export(self):
        host = 'server.test'
        replacement = 'SHA256:' + 'B' * 43
        schedule = BackupSchedule(self.store, 'server')
        schedule.configure(self.settings, moment('2030-03-28T02:45:00'))

        def capture(component, secret, identifier):
            def source(directory):
                path = directory / backup_api.SERVER_MEMBER
                path.parent.mkdir()
                path.write_bytes(b'old server archive')
                return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host,
                    source_fingerprint='c' * 64, sha256=sha256(path.read_bytes()).hexdigest(), ssh_fingerprint=SSH_ORIGIN)

            self.store.create(component, '', archive_passphrase(secret), source, metadata={}, identifier=identifier)

        with patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
            schedule.run_due(capture, moment('2030-03-28T03:01:00'), server_source=(host, SSH_ORIGIN))
        pending = schedule._load()['pending']
        archive, _ = self.store.download(pending['id'])
        archive.parent.rename(self.root / 'old-server-export')
        next_capture = Mock(side_effect=BackupScheduleError('backup_schedule_source_unavailable'))
        schedule.run_due(next_capture, moment('2030-03-28T03:30:00'), server_source=(host, replacement))
        next_capture.assert_not_called()
        self.assertIsNone(schedule._load()['pending'])
        self.assertTrue(self.store.server_receipt_retained(pending['id']))
        schedule.run_due(next_capture, moment('2030-03-29T03:01:00'), server_source=(host, replacement))
        next_capture.assert_called_once()
        self.assertNotEqual(next_capture.call_args.args[2], pending['id'])

    def test_retention_removes_only_the_programmed_records(self):
        before = moment('2026-03-28T02:52:00')
        self.schedule.configure({**self.settings, 'retention': 1}, before)
        manual_id = 'e' * 32
        self.capture('gateway', None, manual_id)
        with patch('backup_schedule.upload_backup'), patch('backup_schedule.remove_backup') as remove:
            self.schedule.run_due(self.capture, moment('2026-03-28T03:05:00'))
            self.schedule.run_due(self.capture, moment('2026-03-29T03:05:00'))
        oldest = self.created[1]
        archive = self.store.exports / oldest / 'archive'
        self.assertEqual(remove.call_args.args, (DESTINATION, f'modulinkr-gateway-{oldest}.tar.gz'))
        self.assertEqual(remove.call_args.kwargs['source'], archive)
        self.assertEqual(len(remove.call_args.kwargs['integrity'][1]), 32)
        self.assertEqual({entry['backup_id'] for entry in self.store.list()}, {manual_id, self.created[2]})

    def test_returning_to_a_destination_resumes_its_retention_after_credential_rotation(self):
        first, second = ExampleFTPS(), ExampleFTPS()
        first_destination = destination('ftps', host='first.test', credential='old-fixture-password')
        second_destination = destination('ftps', host='second.test', credential='second-fixture-password')
        manual_id = 'e' * 32
        self.capture('gateway', None, manual_id)
        settings = {**self.settings, 'retention': 1}
        before = ('2030-03-28T02:45:00', '2030-03-29T02:45:00', '2030-03-30T02:45:00')
        due = ('2030-03-28T03:05:00', '2030-03-29T03:05:00', '2030-03-30T03:05:00')

        with patch('backup_destinations._FTPSClient', side_effect=[first, second, first, first]):
            self.schedule.configure({**settings, 'destination': first_destination}, moment(before[0]))
            self.schedule.run_due(self.capture, moment(due[0]))
            first_status = self.schedule.status()
            old_id = self.created[-1]
            old_name = f'modulinkr-gateway-{old_id}.tar.gz'
            self.assertIn(old_name, first.files)

            configured = self.schedule.configure({**settings, 'destination': second_destination}, moment(before[1]))
            self.assertIsNone(configured['last_delivered_at'])
            self.assertEqual(configured['last_created_at'], first_status['last_created_at'])
            self.schedule.run_due(self.capture, moment(due[1]))
            second_status = self.schedule.status()
            inactive_files = dict(second.files)
            self.assertIn(old_name, first.files)

            reopened = BackupSchedule(self.store, 'gateway')
            updated_destination = {**first_destination, 'host': first_destination['host'].upper(),
                                   'path': first_destination['path'] + '/', 'credential': 'new-fixture-password'}
            configured = reopened.configure({**settings, 'destination': updated_destination}, moment(before[2]))
            self.assertEqual(configured['last_delivered_at'], first_status['last_delivered_at'])
            self.assertEqual(configured['last_created_at'], second_status['last_created_at'])
            self.assertEqual(configured['destination']['host'], first_destination['host'])
            reopened.run_due(self.capture, moment(due[2]))

        self.assertEqual({entry['backup_id'] for entry in self.store.list()}, {manual_id, *self.created[2:]})
        current_name = f'modulinkr-gateway-{self.created[-1]}.tar.gz'
        current_archive, _ = self.store.download(self.created[-1])
        self.assertEqual(first.files, {OTHER: b'other backup', current_name: current_archive.read_bytes()})
        self.assertEqual(second.files, inactive_files)
        self.assertEqual(reopened.status()['last_delivered_at'], moment(due[2]).isoformat())
        self.assertIn(('login', first_destination['username'], 'new-fixture-password'), first.events)
        records = list((self.schedule.directory / 'destinations').glob('*.json'))
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertEqual(record.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b'fixture-password', record.read_bytes())

    def test_interrupted_switch_leaves_active_deliveries_authoritative_until_retry(self):
        first = ExampleFTPS()
        settings = {**self.settings, 'retention': 1}
        first_settings = {**settings, 'destination': destination('ftps', host='first.test')}
        second_settings = {**settings, 'destination': destination('ftps', host='second.test')}
        before = moment('2030-03-28T02:45:00')
        due = moment('2030-03-28T03:05:00')
        switch = moment('2030-03-29T02:45:00')
        following = moment('2030-03-29T03:05:00')
        self.schedule.configure(first_settings, before)
        with patch('backup_destinations._FTPSClient', return_value=first):
            self.schedule.run_due(self.capture, due)
            initial = self.schedule.path.read_bytes()
            with patch.object(self.schedule, '_save', side_effect=Interrupted), self.assertRaises(Interrupted):
                self.schedule.configure(second_settings, switch)
            records = list((self.schedule.directory / 'destinations').glob('*.json'))
            self.assertEqual(len(records), 1)
            self.assertIn(self.created[0].encode(), records[0].read_bytes())
            self.assertEqual(self.schedule.path.read_bytes(), initial)

            reopened = BackupSchedule(self.store, 'gateway')
            reopened.run_due(self.capture, following)
        self.assertEqual(len(self.created), 2)
        retained = f'modulinkr-gateway-{self.created[1]}.tar.gz'
        self.assertEqual(set(first.files), {OTHER, retained})

        reopened.configure(second_settings, moment('2030-03-30T02:45:00'))
        current = reopened.configure(first_settings, moment('2030-03-31T02:45:00'))
        self.assertEqual(current['last_delivered_at'], following.isoformat())
        self.assertEqual(reopened._load()['delivered'], [{'id': self.created[1], 'filename': retained}])

    def test_retention_failure_does_not_block_the_next_scheduled_backup(self):
        self.schedule.configure({**self.settings, 'retention': 1}, moment('2030-03-28T02:52:00'))
        manual_id = 'e' * 32
        self.capture('gateway', None, manual_id)
        with patch('backup_schedule.upload_backup') as deliver, \
                patch('backup_schedule.verify_backup', return_value=True), \
                patch('backup_schedule.remove_backup', side_effect=BackupDestinationError('backup_destination_transfer_failed')):
            for day in (28, 29, 30):
                self.schedule.run_due(self.capture, moment(f'2030-03-{day}T03:05:00'))
            self.assertEqual(deliver.call_count, 3)
        self.assertEqual(self.schedule.status()['error'], 'backup_destination_transfer_failed')

        reopened = BackupSchedule(self.store, 'gateway')
        with patch('backup_schedule.upload_backup') as deliver, patch('backup_schedule.remove_backup') as remove, \
                patch('backup_schedule.verify_backup', return_value=True) as verify:
            reopened.run_due(self.capture, moment('2030-03-30T03:15:00'))
        self.assertEqual(remove.call_count, 2)
        self.assertEqual(verify.call_args.args[1], f'modulinkr-gateway-{self.created[-1]}.tar.gz')
        deliver.assert_not_called()
        self.assertEqual({entry['backup_id'] for entry in self.store.list()}, {manual_id, self.created[-1]})
        self.assertIsNone(reopened.status()['error'])

    def test_incomplete_delivery_preserves_last_good_copy_and_retries_before_pruning(self):
        remote = ExampleFTPS()
        write = remote.storbinary

        def truncate(command, source, **options):
            write(command, source, **options)
            name = command.split(' ', 1)[1]
            remote.files[name] = remote.files[name][:-1]

        self.schedule.configure({**self.settings, 'retention': 1, 'destination': destination()},
                                moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            first = self.created[0]
            first_name = f'modulinkr-gateway-{first}.tar.gz'
            original = remote.files.copy()
            previous_delivery = self.schedule.status()['last_delivered_at']
            with patch.object(remote, 'storbinary', side_effect=truncate):
                self.schedule.run_due(self.capture, moment('2030-03-29T03:05:00'))
            self.assertEqual(remote.files, original)
            self.assertTrue(self.store.download(first)[0].is_file())
            self.assertEqual(self.schedule.status()['last_delivered_at'], previous_delivery)
            self.assertEqual(self.schedule.status()['error'], 'backup_destination_transfer_failed')
            identifier = self.created[1]
            archive, _ = self.store.download(identifier)
            expected = archive.read_bytes()

            reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            reopened.run_due(self.capture, moment('2030-03-29T03:15:00'))

        self.assertEqual(self.created, [first, identifier])
        self.assertEqual(remote.files, {OTHER: original[OTHER], f'modulinkr-gateway-{identifier}.tar.gz': expected})
        self.assertNotIn(first_name, remote.files)
        self.assertEqual([entry['backup_id'] for entry in self.store.list()], [identifier])
        self.assertIsNone(reopened.status()['error'])

    def test_retention_checks_the_copy_it_will_keep_before_removing_the_last_good_copy(self):
        remote = ExampleFTPS()
        values = {**self.settings, 'retention': 2, 'destination': destination()}
        self.schedule.configure(values, moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            self.schedule.run_due(self.capture, moment('2030-03-29T03:05:00'))
            first, latest = self.created
            first_name = f'modulinkr-gateway-{first}.tar.gz'
            latest_name = f'modulinkr-gateway-{latest}.tar.gz'
            first_archive, _ = self.store.download(first)
            original = remote.files[first_name]
            downloaded = remote.files[latest_name]
            altered = downloaded[:-1] + bytes([downloaded[-1] ^ 1])
            remote.files[latest_name] = altered
            when = moment('2030-03-29T03:10:00')
            self.schedule.configure({**values, 'retention': 1}, when)

            self.schedule.run_due(self.capture, when)
            self.assertEqual(remote.files.get(first_name), original)
            self.assertEqual(first_archive.read_bytes(), original)
            self.assertIsNotNone(self.schedule.status(when)['error'])

            self.schedule.run_due(self.capture, moment('2030-03-30T03:05:00'))
            newer = self.created[-1]
            archive, record = self.store.download(newer)
            delivered = remote.files[f'modulinkr-gateway-{newer}.tar.gz']
            self.assertEqual(sha256(delivered).digest(), self.store.archive_integrity(archive, record)[1])
            self.assertEqual(remote.files[latest_name], altered)
            self.assertNotIn(first_name, remote.files)
            self.assertIsNone(self.schedule.status()['error'])

    def test_corrupted_retry_keeps_last_good_copy_and_allows_next_slot(self):
        remote = ExampleFTPS()
        self.schedule.configure({**self.settings, 'retention': 1, 'destination': destination()},
                                moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            good, = self.created
            original = remote.files.copy()
            last_delivery = self.schedule.status()['last_delivered_at']
            with patch.object(remote, 'storbinary', side_effect=ftplib.error_temp('451 temporarily unavailable')):
                self.schedule.run_due(self.capture, moment('2030-03-29T03:05:00'))
            _, damaged = self.created
            archive, record = self.store.download(damaged)
            self.corrupt_archive(archive)
            self.assertEqual(archive.stat().st_size, record['size_bytes'])

            reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            reopened.run_due(self.capture, moment('2030-03-29T03:15:00'))
            self.assertEqual(reopened.status()['error'], 'backup_schedule_failed')
            self.assertEqual(reopened.status()['last_delivered_at'], last_delivery)
            self.assertEqual(remote.files, original)
            self.assertTrue(self.store.download(good)[0].is_file())
            reopened.run_due(self.capture, moment('2030-03-29T03:25:00'))
            self.assertEqual(self.created, [good, damaged])

            # Una copia anterior sin evidencia tampoco se elimina al aplicar la retención.
            (self.store.exports / good / 'archive-integrity.json').unlink()
            reopened.run_due(self.capture, moment('2030-03-30T03:05:00'))
            self.assertEqual(len(self.created), 3)
            self.assertIsNone(reopened.status()['error'])
            self.assertTrue(archive.is_file())
            self.assertTrue(self.store.download(good)[0].is_file())
            self.assertEqual(remote.files.keys(), original.keys() | {f'modulinkr-gateway-{self.created[-1]}.tar.gz'})

    def corrupt_archive(self, archive, *, passphrase=None):
        content = bytearray(archive.read_bytes())
        content[-8] ^= 0x80
        archive.write_bytes(content)
        with self.assertRaises(BackupArchiveError):
            inspect_archive(archive, passphrase=passphrase)

    def test_final_name_collision_retries_the_same_archive_with_a_persisted_name(self):
        remote = ExampleFTPS()
        self.schedule.configure({**self.settings, 'destination': destination()}, moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            with patch.object(remote, 'rename', side_effect=Interrupted), self.assertRaises(Interrupted):
                self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            identifier, = self.created
            previous_name = f'modulinkr-gateway-{identifier}.tar.gz'
            remote.files[previous_name] = b'another backup'
            first = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            first.run_due(self.capture, moment('2030-03-28T03:15:00'))
            self.assertEqual(first.status()['error'], 'backup_destination_already_exists')
            self.assertIsNone(first.status()['last_delivered_at'])

            second = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            second.run_due(self.capture, moment('2030-03-28T03:25:00'))
            self.assertIsNone(second.status()['error'])
            self.assertEqual(self.created, [identifier])
            archive, _ = self.store.download(identifier)
            delivered, = set(remote.files) - {previous_name, OTHER}
            self.assertEqual(remote.files[delivered], archive.read_bytes())
            second.run_due(self.capture, moment('2030-03-29T03:05:00'))

        self.assertEqual(remote.files[previous_name], b'another backup')
        self.assertEqual(len(self.created), 2)

    def test_retention_keeps_a_reused_name_and_the_local_original(self):
        remote = ExampleFTPS()
        self.schedule.configure({**self.settings, 'retention': 1, 'destination': destination()},
                                moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            original, = self.created
            original_name = f'modulinkr-gateway-{original}.tar.gz'
            archive, _ = self.store.download(original)
            original_bytes = archive.read_bytes()
            replacement = b'x' * len(original_bytes)
            delete = remote.delete

            def reuse_retired_name(name):
                delete(name)
                self.assertEqual(name, original_name)
                remote.files[name] = replacement
                raise Interrupted

            with patch.object(remote, 'delete', side_effect=reuse_retired_name), self.assertRaises(Interrupted):
                self.schedule.run_due(self.capture, moment('2030-03-29T03:05:00'))
            reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            reopened.run_due(self.capture, moment('2030-03-29T03:15:00'))
            self.assertIsNone(reopened.status()['error'])
            self.assertEqual(remote.files[original_name], replacement)
            self.assertEqual(archive.read_bytes(), original_bytes)
            reopened.run_due(self.capture, moment('2030-03-30T03:05:00'))

        self.assertEqual(remote.files[original_name], replacement)
        self.assertEqual(set(remote.files), {OTHER, original_name, f'modulinkr-gateway-{self.created[-1]}.tar.gz'})

    def test_interruption_recovers_only_the_owned_remote_stage(self):
        remote = ExampleFTPS()
        write = remote.storbinary
        unrelated = '.modulinkr-upload-' + 'e' * 32 + '.part'
        remote.files[unrelated] = b'another operation'

        def interrupt(command, source, **options):
            write(command, source, **options)
            name = command.split(' ', 1)[1]
            remote.files[name] = remote.files[name][:64]
            raise Interrupted

        self.schedule.configure({**self.settings, 'destination': destination()}, moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            with patch.object(remote, 'storbinary', side_effect=interrupt), self.assertRaises(Interrupted):
                self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            identifier, = self.created
            archive, _ = self.store.download(identifier)
            reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            transfer = reopened._load()['pending']['transfer']
            self.assertTrue(transfer['owned'])
            self.assertEqual(transfer['scope']['sha256'], sha256(archive.read_bytes()).hexdigest())
            self.assertNotIn('credential', transfer['scope']['destination'])
            temporary = f'modulinkr-upload-{transfer["token"]}.part'
            self.assertIn(temporary, remote.files)
            reopened.run_due(self.capture, moment('2030-03-28T03:15:00'))

        self.assertEqual(self.created, [identifier])
        self.assertEqual(remote.files, {
            OTHER: b'other backup', unrelated: b'another operation',
            f'modulinkr-gateway-{identifier}.tar.gz': archive.read_bytes(),
        })

    def test_retry_chooses_another_stage_when_ownership_was_not_confirmed(self):
        remote = ExampleFTPS()
        collisions = []

        def cannot_check_size(name):
            if not collisions:
                collisions.append(name)
                remote.files[name] = b'unrelated file'
            raise ftplib.error_perm('502 SIZE unavailable')

        def list_visible(_command, receive):
            for name in remote.files:
                if not name.startswith('.'):
                    receive(name)

        self.schedule.configure({**self.settings, 'destination': destination()}, moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote), \
                patch.object(remote, 'size', side_effect=cannot_check_size), \
                patch.object(remote, 'retrlines', side_effect=list_visible):
            self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            collision, = collisions
            self.assertEqual(self.schedule.status()['error'], 'backup_destination_already_exists')
            self.assertNotIn('transfer', self.schedule._load()['pending'])
            self.assertEqual(remote.files, {OTHER: b'other backup', collision: b'unrelated file'})

            reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            reopened.run_due(self.capture, moment('2030-03-28T03:15:00'))

        identifier, = self.created
        archive, _ = self.store.download(identifier)
        self.assertEqual(remote.files, {
            OTHER: b'other backup', collision: b'unrelated file',
            f'modulinkr-gateway-{identifier}.tar.gz': archive.read_bytes(),
        })

    def test_publishes_a_complete_stage_after_interruption_without_rewriting(self):
        remote = ExampleFTPS()
        self.schedule.configure({**self.settings, 'destination': destination()}, moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            with patch.object(remote, 'rename', side_effect=Interrupted), self.assertRaises(Interrupted):
                self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            identifier, = self.created
            archive, _ = self.store.download(identifier)
            with patch.object(remote, 'delete', side_effect=ftplib.error_perm('550 Cannot delete')) as remove, \
                    patch.object(remote, 'storbinary', wraps=remote.storbinary) as upload:
                reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
                reopened.run_due(self.capture, moment('2030-03-28T03:15:00'))
                upload.assert_not_called()
                remove.assert_not_called()

        self.assertEqual(self.created, [identifier])
        self.assertEqual(remote.files, {OTHER: b'other backup', f'modulinkr-gateway-{identifier}.tar.gz': archive.read_bytes()})
        self.assertIsNone(reopened.status()['error'])

    def test_interrupted_cleanup_keeps_any_file_that_reuses_the_retired_name(self):
        remote = ExampleFTPS()
        delete = remote.delete

        def replace_removed_stage(name):
            delete(name)
            remote.files[name] = b'new file from another operation'
            raise Interrupted

        self.schedule.configure({**self.settings, 'destination': destination()}, moment('2030-03-28T02:52:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            with patch.object(remote, 'rename', side_effect=Interrupted), self.assertRaises(Interrupted):
                self.schedule.run_due(self.capture, moment('2030-03-28T03:05:00'))
            identifier, = self.created
            old_stage, = set(remote.files) - {OTHER}
            remote.files[old_stage] = remote.files[old_stage][:64]

            reopened = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            with patch.object(remote, 'delete', side_effect=replace_removed_stage), self.assertRaises(Interrupted):
                reopened.run_due(self.capture, moment('2030-03-28T03:15:00'))
            restarted = BackupSchedule(BackupStore(self.store.directory), 'gateway')
            restarted.run_due(self.capture, moment('2030-03-28T03:25:00'))

        self.assertEqual(self.created, [identifier])
        archive, _ = self.store.download(identifier)
        self.assertEqual(remote.files, {
            OTHER: b'other backup', old_stage: b'new file from another operation',
            f'modulinkr-gateway-{identifier}.tar.gz': archive.read_bytes(),
        })

    def test_daylight_saving_and_weekly_slot(self):
        daily = {**self.settings, 'timezone': 'Europe/Madrid', 'time': '02:30'}
        spring, _ = _slot(daily, moment('2026-03-29T02:15:00'))
        self.assertEqual(spring, moment('2026-03-29T01:30:00'))
        autumn, _ = _slot(daily, moment('2026-10-25T02:15:00'))
        self.assertEqual(autumn, moment('2026-10-25T00:30:00'))
        weekly = {**daily, 'frequency': 'weekly', 'weekday': 6}
        _, upcoming = _slot(weekly, moment('2026-10-24T05:30:00'))
        self.assertEqual(upcoming, autumn)

    def test_exhausted_source_allows_the_next_scheduled_backup(self):
        self.schedule.configure(self.settings, moment('2026-03-28T02:50:00'))
        due = moment('2026-03-28T03:01:00')
        following = moment('2026-03-29T03:01:00')
        attempts = []

        def capture(component, passphrase, identifier):
            attempts.append(identifier)
            if len(attempts) == 1:
                raise BackupScheduleError('backup_server_failed', retry=False)
            self.capture(component, passphrase, identifier)

        with patch('backup_schedule.upload_backup') as deliver:
            self.schedule.run_due(capture, due)
            self.schedule.run_due(capture, due)
            self.assertEqual(self.schedule.status(due)['error'], 'backup_server_failed')
            self.schedule.run_due(capture, following)
        self.assertEqual(len(set(attempts)), 2)
        self.assertIsNone(self.schedule.status(following)['error'])
        deliver.assert_called_once()

    def test_server_receipt_survives_lost_ack_and_stays_out_of_list(self):
        digest = 'b' * 64
        identifier = 'a' * 32

        def capture(directory):
            data = directory / 'snapshot.tar.gz'
            data.write_text('snapshot')
            return {'server/snapshot.tar.gz': data}, dict(server_version='1.0.0', host='server.test',
                                                          source_fingerprint='c' * 64, sha256=digest,
                                                          ssh_fingerprint=SSH_ORIGIN)

        record = self.store.create('server', '', None, capture, metadata={}, identifier=identifier)
        self.assertNotIn('sha256', record)
        self.assertNotIn('ssh_fingerprint', record)
        path = self.store.exports / identifier / 'server-capture.json'
        seen = []

        def ack(operation_id, hash_value, host, *, ssh_fingerprint):
            seen.append((operation_id, hash_value, host, ssh_fingerprint))
            return len(seen) == 2

        self.store.acknowledge_server_captures('another-server.test', SSH_ORIGIN, ack)
        self.store.acknowledge_server_captures('server.test', 'SHA256:' + 'B' * 43, ack)
        self.store.acknowledge_server_captures('server.test', SSH_ORIGIN, ack)
        self.assertTrue(path.is_file())
        BackupStore(self.store.directory).acknowledge_server_captures('server.test', SSH_ORIGIN, ack)
        self.assertFalse(path.exists())
        self.assertEqual(seen, [(identifier, digest, 'server.test', SSH_ORIGIN)] * 2)

    def test_server_receipt_keeps_corrupted_or_unverified_local_archives(self):
        host = 'server.test'
        digest = 'b' * 64

        def capture(directory):
            data = directory / 'snapshot.tar.gz'
            data.write_text('snapshot')
            return {'server/snapshot.tar.gz': data}, dict(server_version='1.0.0', host=host,
                                                          source_fingerprint='c' * 64, sha256=digest,
                                                          ssh_fingerprint=SSH_ORIGIN)

        intact, damaged, legacy = ('a' * 32, 'b' * 32, 'c' * 32)
        for identifier in (intact, damaged, legacy):
            self.store.create('server', '', None, capture, metadata={}, identifier=identifier)
        self.corrupt_archive(self.store.download(damaged)[0])
        (self.store.exports / legacy / 'archive-integrity.json').unlink()
        callback = Mock(return_value=True)
        self.store.acknowledge_server_captures(host, SSH_ORIGIN, callback)
        BackupStore(self.store.directory).acknowledge_server_captures(host, SSH_ORIGIN, callback)
        callback.assert_called_once_with(intact, digest, host, ssh_fingerprint=SSH_ORIGIN)
        for identifier in (damaged, legacy):
            self.assertTrue((self.store.exports / identifier / 'server-capture.json').is_file())
            self.assertTrue(self.store.download(identifier)[0].is_file())
        self.assertFalse((self.store.exports / intact / 'server-capture.json').exists())

    def test_scheduled_repair_reuses_an_encrypted_server_capture_after_an_interruption(self):
        host, passphrase = 'server.test', 'fixture-passphrase'
        inner = b'original signed server capture'
        digest = sha256(inner).hexdigest()
        schedule = BackupSchedule(self.store, 'server')
        schedule.configure({**self.settings, 'encrypted': True, 'passphrase': passphrase},
                           moment('2030-03-28T02:52:00'))
        captures = []

        def source(directory):
            path = directory / backup_api.SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(inner)
            return {backup_api.SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host, sha256=digest,
                                                         source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

        def capture(component, secret, identifier):
            captures.append(identifier)
            self.store.create(component, '', secret.encode(), source, metadata={}, identifier=identifier)

        with patch('backup_schedule.upload_backup', side_effect=BackupDestinationError('backup_destination_unavailable')):
            schedule.run_due(capture, moment('2030-03-28T03:05:00'))
        original, = captures
        archive, record = self.store.download(original)
        damaged = bytearray(archive.read_bytes())
        damaged[-8] ^= 0x80
        archive.write_bytes(damaged)
        callback = Mock(return_value=True)
        self.store.acknowledge_server_captures(host, SSH_ORIGIN, callback)
        callback.assert_not_called()
        schedule.run_due(capture, moment('2030-03-28T03:15:00'), server_source=(host, SSH_ORIGIN))
        self.assertEqual(schedule._load()['pending']['id'], original)
        with self.assertRaisesRegex(BackupScheduleError, '^backup_schedule_busy$'):
            schedule.configure(self.settings, moment('2030-03-28T03:16:00'))

        def collect(stage, identifier, public_host, *, limit, include_recovery_authority, original=None):
            self.assertEqual((identifier, public_host, original), (captures[0], host, (SSH_ORIGIN, digest)))
            self.assertIs(include_recovery_authority, True)
            self.assertGreater(limit, len(inner))
            return source(stage)

        replace = backup_api.os.replace

        def interrupt_after_archive_publication(candidate, target):
            replace(candidate, target)
            if Path(target) == archive:
                raise Interrupted

        with patch.object(backup_api, 'store', return_value=self.store), \
                patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url=f'https://{host}')), \
                patch.object(backup_api.scheduled_server_backup, 'resume_replacement'), \
                patch.object(backup_api.scheduled_server_backup, 'source_origin', return_value=SSH_ORIGIN), \
                patch.object(backup_api.scheduled_server_backup, 'capture', side_effect=collect) as remote, \
                patch.object(backup_api.scheduled_server_backup, 'acknowledge', callback), \
                patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}):
            with patch.object(backup_api.os, 'replace', side_effect=interrupt_after_archive_publication):
                with self.assertRaises(Interrupted):
                    backup_api.resume_scheduled_server()
            callback.assert_not_called()
            self.assertTrue((archive.parent / 'server-capture.json').exists())
            self.assertEqual(backup_api.resume_scheduled_server(), (host, SSH_ORIGIN))
        remote.assert_called_once()
        callback.assert_called_once_with(original, digest, host, ssh_fingerprint=SSH_ORIGIN)
        self.assertFalse((archive.parent / 'server-capture.json').exists())
        preserved, = (self.store.directory / 'damaged').iterdir()
        self.assertEqual(preserved.read_bytes(), bytes(damaged))
        repaired, updated = self.store.download(original)
        self.assertEqual(updated['created_at'], record['created_at'])
        extracted = self.root / 'extracted'
        extract_archive(repaired, extracted, passphrase=passphrase.encode())
        self.assertEqual((extracted / backup_api.SERVER_MEMBER).read_bytes(), inner)

        with patch('backup_schedule.upload_backup') as deliver, \
                patch('backup_schedule.verify_backup', return_value=False) as verify:
            schedule.run_due(capture, moment('2030-03-28T03:25:00'), server_source=(host, SSH_ORIGIN))
            self.assertEqual(deliver.call_args.args[1], repaired)
            schedule.run_due(capture, moment('2030-03-29T03:05:00'), server_source=(host, SSH_ORIGIN))
        verify.assert_called_once()
        self.assertEqual(len(set(captures)), 2)

    def test_idle_server_scheduler_retries_receipt_without_creating_a_new_backup(self):
        identifier = 'a' * 32
        fingerprint = 'b' * 64
        digest = 'c' * 64
        host = 'server.test'

        def capture(directory):
            data = directory / 'snapshot.tar.gz'
            data.write_text('snapshot')
            return {'server/snapshot.tar.gz': data}, dict(server_version='1.0.0', host=host,
                                                          source_fingerprint=fingerprint, sha256=digest,
                                                          ssh_fingerprint=SSH_ORIGIN)

        self.store.create('server', '', None, capture, metadata={}, identifier=identifier)
        path = self.store.exports / identifier / 'server-capture.json'
        schedule = BackupSchedule(self.store, 'server')
        self.assertFalse(schedule.status()['enabled'])
        with patch.object(backup_api, 'store', return_value=self.store), \
                patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url=f'https://{host}')), \
                patch.object(backup_api.scheduled_server_backup, 'resume_replacement'), \
                patch.object(backup_api.scheduled_server_backup, 'source_origin', return_value=SSH_ORIGIN), \
                patch.object(backup_api.scheduled_server_backup, 'acknowledge', side_effect=[False, True]) as ack, \
                patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}):
            backup_api.resume_scheduled_server()
            self.assertTrue(path.is_file())
            with backup_api.setup_state.open_restore_lock(backup_api.setup_state.restore_jobs_directory(),
                                                          fcntl.LOCK_EX):
                backup_api.resume_scheduled_server()
                self.assertTrue(path.is_file())
                ack.assert_called_once_with(identifier, digest, host, ssh_fingerprint=SSH_ORIGIN)
            backup_api.resume_scheduled_server()
            self.assertFalse(path.exists())
            backup_api.resume_scheduled_server()

        self.assertEqual([call.args for call in ack.call_args_list], [(identifier, digest, host)] * 2)
        self.assertEqual([call.kwargs for call in ack.call_args_list], [{'ssh_fingerprint': SSH_ORIGIN}] * 2)
        self.assertEqual([entry['backup_id'] for entry in self.store.list()], [identifier])

    def test_manual_source_is_detected_after_ssh_and_cannot_authorize_restore_or_schedule(self):
        origin = 'https://gateway.test'
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=SimpleNamespace(access={'canManage': True})),
                                  verify_csrf=Mock())
        app = FastAPI()
        access = backup_api.BackupAccess()
        with patch.object(backup_api, 'BackupAccess', return_value=access):
            app.include_router(backup_api.admin_router(lambda: manager))
        session = self.enterContext(TestClient(app, base_url=origin, headers={'Origin': origin}))
        session.cookies.set('modulinkr_s', 'test-session')
        url = '/api/backups/access/source'
        form = dict(address='internal.test', ssh_user='operator', ssh_fingerprint=SSH_ORIGIN, sudo_password='')
        run = Mock()
        remote = SimpleNamespace(connect=lambda: nullcontext(run))
        temporary = access._temporary
        authorize = self.enterContext(patch.object(temporary, 'destination'))
        self.enterContext(patch.object(temporary, 'checked_remote', return_value=remote))
        self.enterContext(patch.object(backup_api, 'store', return_value=self.store))
        self.enterContext(patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url=origin)))
        self.enterContext(patch.object(backup_api.scheduled_server_backup, '_active_peer', return_value=None))
        capture = self.enterContext(patch.object(self.store, 'create_server', return_value={'ok': True}))
        self.assertEqual(session.post(url, json=dict(form, mode='native')).status_code, 400)
        authorize.assert_not_called()
        authorize.side_effect = SetupError('setup_ssh_key_denied')
        self.assertEqual(session.post(url, json=form).status_code, 400)
        run.assert_not_called()
        authorize.side_effect = None
        for invalid in (b'{}', b'{"mode":null}', b'{"mode":"unknown"}', b'not-json'):
            run.return_value = invalid
            self.assertEqual(session.post(url, json=form).status_code, 400)
            self.assertIsNone(access._checked)
        for mode in ('native', 'compose'):
            run.reset_mock()
            run.return_value = ('{"mode":"' + mode + '"}').encode()
            result = session.post(url, json=form)
            self.assertEqual(result.status_code, 200, result.text)
            verified = result.json()
            self.assertEqual(verified.keys(), {'verified', 'access_id', 'mode'})
            self.assertEqual(verified['mode'], mode)
            self.assertIn(b"'action': 'runtime'", run.call_args_list[0].args[1])
            self.assertEqual(call('docker', timeout=30) in run.call_args_list, mode == 'compose')
            identifier = verified['access_id']
            with self.assertRaisesRegex(SetupError, 'setup_ssh_check_required'):
                access.take_for_restore(access._checked[0], identifier)
            rejected = session.post('/api/backups/schedule/server', json=self.settings)
            self.assertEqual(rejected.json()['detail'], 'backup_schedule_source_unavailable')
            payload = dict(component='server', access_id=identifier, passphrase=None)
            self.assertEqual(session.post('/api/backups/create', json=payload).status_code, 200)
            capture.assert_called_with(None, remote, mode)
            self.assertEqual(session.post('/api/backups/create', json=payload).status_code, 400)
        self.assertEqual(capture.call_count, 2)
        manager.require_async.return_value.access = {'canManage': False}
        self.assertEqual(session.post(url, json=form).status_code, 403)

    def test_manual_server_backup_reuses_only_enrolled_capture_access(self):
        origin = 'https://gateway.test'
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=SimpleNamespace(access={'canManage': True})),
                                  verify_csrf=Mock())
        app = FastAPI()
        app.include_router(backup_api.admin_router(lambda: manager))
        runtime = backup_api.scheduled_server_backup
        peer = dict(address='internal.test', mode='compose', fingerprint=SSH_ORIGIN, private_key=object())
        payload = dict(component='server', access_id=None, passphrase=None)

        def collect(stage, identifier, host, **kwargs):
            self.assertEqual(host, 'api.test')
            self.assertEqual(len(identifier), 32)
            sample = stage / backup_api.SERVER_MEMBER
            sample.parent.mkdir()
            sample.write_bytes(b'review')
            return {backup_api.SERVER_MEMBER: sample}, dict(server_version='1', host=host,
                sha256=sha256(sample.read_bytes()).hexdigest(), source_fingerprint='c' * 64, ssh_fingerprint=SSH_ORIGIN)

        self.enterContext(patch.object(backup_api, 'store', return_value=self.store))
        self.enterContext(patch.object(backup_api, '_gateway_has_pending_node_configurations', return_value=False))
        self.enterContext(patch.object(backup_api.cloud_runtime, 'settings', return_value=SimpleNamespace(url='https://api.test/v1')))
        self.enterContext(patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}))
        active = self.enterContext(patch.object(runtime, '_active_peer', return_value=peer))
        capture = self.enterContext(patch.object(runtime, 'capture', side_effect=collect))
        self.enterContext(patch.object(runtime, 'acknowledge', return_value=True))
        with TestClient(app, base_url=origin, headers={'Origin': origin}) as client:
            client.cookies.set('modulinkr_s', 'test-session')
            self.assertEqual(client.get('/api/backups').json()['server'],
                             dict(address='internal.test', host='api.test', mode='compose', source_available=True))
            probe = Mock(return_value={'version': runtime.PROTOCOL_VERSION, 'mode': 'compose'})
            with patch.object(runtime, '_connect', return_value=nullcontext(probe)):
                checked = client.get('/api/backups/access/source')
                self.assertEqual(checked.json(), {'host': 'api.test', 'mode': 'compose'})
                probe.assert_called_once_with('probe')
                probe.return_value = {'version': runtime.PROTOCOL_VERSION, 'mode': 'native'}
                self.assertEqual(client.get('/api/backups/access/source').json()['detail'], 'backup_server_mode_conflict')
                probe.return_value = {'mode': 'compose'}
                self.assertEqual(client.get('/api/backups/access/source').json()['detail'], 'backup_transfer_invalid')
            result = client.post('/api/backups/create', json=payload)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()['backup_fingerprint'], 'c' * 64)
            download = client.get('/api/backups/' + result.json()['backup_id'] + '/download')
            self.assertEqual(download.status_code, 200)
            self.assertTrue(download.content)
            self.assertIn('attachment', download.headers['content-disposition'])
            self.assertEqual(self.store.list(), [result.json()])
            manager.verify_csrf.assert_called_once()
            active.return_value = None
            self.assertFalse(client.get('/api/backups').json()['server']['source_available'])
            self.assertEqual(client.post('/api/backups/create', json=payload).json()['detail'], 'setup_ssh_check_required')
            manager.require_async.return_value.access = {'canManage': False}
            active.return_value = peer
            self.assertEqual(client.post('/api/backups/create', json=payload).status_code, 403)
            capture.assert_called_once()

    def test_schedule_routes_require_admin_and_omit_credentials(self):
        origin = 'https://gateway.test'
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=SimpleNamespace(access={'canManage': True})),
                                  verify_csrf=Mock())
        app = FastAPI()
        app.include_router(backup_api.admin_router(lambda: manager))
        with patch.object(backup_api, 'store', return_value=self.store), TestClient(app, base_url=origin) as client:
            client.cookies.set('modulinkr_s', 'test-session')
            path = '/api/backups/schedule/gateway'
            rejected = client.post(path, json=self.settings, headers={'Origin': 'https://other.test'})
            self.assertEqual(rejected.status_code, 403)
            accepted = client.post(path, json=self.settings, headers={'Origin': origin, 'X-Modulinkr-CSRF': 'test-csrf'})
            self.assertEqual(accepted.status_code, 200)
            self.assertNotIn('credential', accepted.json()['destination'])
            self.assertNotIn(DESTINATION['credential'], client.get(path).text)
            manager.verify_csrf.assert_called_once()
            manager.require_async.return_value.access = {'canManage': False}
            self.assertEqual(client.get(path).status_code, 403)

    def test_schedule_routes_preserve_previous_configuration_when_a_transport_is_missing(self):
        origin = 'https://gateway.test'
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=SimpleNamespace(access={'canManage': True})),
                                  verify_csrf=Mock())
        app = FastAPI()
        app.include_router(backup_api.admin_router(lambda: manager))
        headers = {'Origin': origin, 'X-Modulinkr-CSRF': 'test-csrf'}
        path = '/api/backups/schedule/gateway'
        ftps = {**self.settings, 'destination': destination()}
        sftp = {**DESTINATION, 'kind': 'sftp', 'port': 22, 'host_fingerprint': SSH_ORIGIN}
        with patch.object(backup_api, 'store', return_value=self.store), TestClient(app, base_url=origin) as client:
            client.cookies.set('modulinkr_s', 'test-session')
            self.assertEqual(client.post(path, json=ftps, headers=headers).status_code, 200)
            previous = self.schedule.path.read_bytes()
            with (patch.dict(sys.modules, {'paramiko': None}),
                  patch('backup_destinations._smb_client', side_effect=BackupDestinationError('backup_destination_unsupported'))):
                for missing in (sftp, DESTINATION):
                    with self.subTest(kind=missing['kind']):
                        failed = client.post(path, json={**self.settings, 'destination': missing}, headers=headers)
                        self.assertEqual(failed.status_code, 400)
                        self.assertEqual(failed.json()['detail'], 'backup_destination_unsupported')
                        self.assertEqual(self.schedule.path.read_bytes(), previous)
                disabled = client.post(path, json={**ftps, 'enabled': False}, headers=headers)
                self.assertEqual(disabled.status_code, 200)
                self.assertFalse(disabled.json()['enabled'])


if __name__ == '__main__':
    unittest.main()
