from base64 import b64decode
from contextlib import nullcontext
from datetime import datetime
import fcntl
import gzip
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient

import backup_api
import backup_jobs
from backup_jobs import BackupJobs, EQUIPMENT_PENDING, new_job_access
from backup_schedule import BackupSchedule, DEFAULTS
from backup_store import BackupStore
from node_config_outbox import NodeConfigOutbox
from server_backup_transport import SERVER_MEMBER
from server_recovery_state import COOKIE, ServerRecoveryState
from setup_ssh import InstallAccess
from setup_state import SetupError, SetupState, open_restore_lock
from test_backup_destinations import ExampleFTPS, destination
from test_user_management_api import Manager


class LocalServerRecoveryRoutesTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.store = BackupStore(root / 'backups')
        self.recovery = ServerRecoveryState(root / 'recovery')
        self.code = self.recovery.issue()
        self.origin = 'https://gateway.test'
        self.origin_header = {'Origin': self.origin}
        self.addCleanup(patch.stopall)
        patch.object(backup_api, 'store', return_value=self.store).start()
        patch.object(backup_api, 'recovery_state', return_value=self.recovery).start()
        app = FastAPI()
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=self.origin))
        app.include_router(backup_api.recovery_router(lambda: manager))
        app.include_router(backup_api.admin_router(lambda: None))
        self.client = TestClient(app, base_url=self.origin)
        self.addCleanup(self.client.close)

    def test_addresses_are_returned_only_after_recovery_authorization(self):
        path = '/api/server-recovery/unlock'
        saved = dict(host='service.example.test', address='192.0.2.17', mode='native', source_available=True)
        with patch.object(backup_api, '_server_defaults', return_value=saved) as defaults:
            denied = self.client.post(path, json={'recovery_code': ''}, headers=self.origin_header)
            self.assertGreaterEqual(denied.status_code, 400)
            self.assertNotIn('server', denied.json())
            defaults.assert_not_called()
            response = self.client.post(path, json={'recovery_code': self.code}, headers=self.origin_header)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'authorized': True, 'server': {
            'host': 'service.example.test', 'address': '192.0.2.17'}})
        self.assertIn('no-store', response.headers['cache-control'])

    def test_recovery_can_start_without_saved_addresses(self):
        with patch.object(backup_api, '_server_defaults', return_value=None):
            response = self.client.post('/api/server-recovery/unlock', json={'recovery_code': self.code},
                                        headers=self.origin_header)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'authorized': True, 'server': None})

    def test_existing_destination_import_requires_recovery_session_and_keeps_upload_under_its_owner(self):
        prefix = '/api/server-recovery'
        schedule = BackupSchedule(self.store, 'server')
        target = backup_api.validate_destination(destination('sftp'))
        schedule.configure({**DEFAULTS, 'destination': target})
        name = f"modulinkr-server-{'1' * 32}.tar.gz"
        listing = {'filename': name, 'size_bytes': 3, 'modified_at': None}

        def copy(config, filename, output, *, max_bytes, cancelled):
            self.assertEqual(config, target)
            self.assertEqual(filename, name)
            self.assertGreater(max_bytes, 1024)
            self.assertFalse(cancelled())
            return output.write(gzip.compress(b'archive'))

        with patch.object(backup_api, 'list_backups', return_value=[listing]) as remote_list, \
                patch.object(backup_api, 'download_backup', side_effect=copy) as remote_copy:
            request = {'component': 'server', 'destination': None}
            response = self.client.post(f'{prefix}/destinations/backups', json=request, headers=self.origin_header)
            self.assertEqual(response.status_code, 401)
            remote_list.assert_not_called()
            unlock = self.client.post(f'{prefix}/unlock', json={'recovery_code': self.code},
                                      headers=self.origin_header)
            self.assertEqual(unlock.status_code, 200)
            response = self.client.post(f'{prefix}/destinations/backups', json=request, headers=self.origin_header)
            self.assertEqual(response.json(), {'backups': [listing]})
            remote_list.assert_called_once_with(target, 'server')
            mismatch = self.client.post(f'{prefix}/destinations/import',
                                        json={**request, 'filename': name.replace('server', 'gateway')},
                                        headers=self.origin_header)
            self.assertEqual(mismatch.json()['detail'], 'backup_component_mismatch')
            remote_copy.assert_not_called()
            imported = self.client.post(f'{prefix}/destinations/import', json={**request, 'filename': name},
                                        headers=self.origin_header)
            self.assertEqual(imported.status_code, 200, imported.text)
            upload = imported.json()
            owner = 'recovery:' + unlock.cookies[COOKIE]
            self.assertEqual(self.store.upload_status(owner, upload['upload_id']), upload)
            self.assertEqual(upload['encrypted'], False)
            with self.assertRaisesRegex(ValueError, 'backup_unknown'):
                self.store.upload_status('other-owner', upload['upload_id'])

    def test_equipment_continuation_keeps_suspension_after_an_unverified_registry(self):
        calls = []
        router = APIRouter(prefix='/equipment-test')

        async def owner_for(request):
            return request.headers['x-test-owner']

        def reestablish(method, validate):
            validate()
            calls.append(method)
            if method == 'verify_registry':
                raise SetupError('server_backup_trust_recovery_required')

        remember = backup_api._equipment_routes(router, owner_for)
        app = FastAPI()
        app.include_router(router)
        jobs = BackupJobs(self.store.directory / 'jobs')
        job = jobs.start('owner-a', lambda: EQUIPMENT_PENDING,
                         on_equipment_pending=lambda identifier: remember(identifier, reestablish))
        identifier = job['job_id']
        endpoint = f'/equipment-test/restore/{identifier}/equipment'

        def wait_for(state, attempt=None):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                value = jobs.status(identifier, capability=job['operation_access'])
                if value['state'] == state and value.get('equipment_attempt_id') == attempt:
                    return value
                time.sleep(0.01)
            self.fail(f'Expected {state}, got {value}')

        initial = wait_for(EQUIPMENT_PENDING)
        first = initial['equipment_confirmation_id']
        header = 'X-Modulinkr-Backup-Confirmation'
        with TestClient(app, base_url=self.origin) as client:
            denied = client.post(endpoint, json={'method': 'reenroll'}, headers={'X-Test-Owner': 'owner-b', header: first})
            self.assertEqual(denied.status_code, 404)
            malformed = client.post(endpoint, json={'method': 'reenroll'}, headers={'X-Test-Owner': 'owner-a', header: 'invalid'})
            self.assertEqual(malformed.json()['detail'], 'backup_request_invalid')
            missing = client.post(endpoint, json={'method': 'reenroll'}, headers={'X-Test-Owner': 'owner-a'})
            self.assertEqual(missing.json()['detail'], 'backup_restore_not_pending')
            started = client.post(endpoint, json={'method': 'verify_registry'}, headers={'X-Test-Owner': 'owner-a', header: first})
            self.assertEqual(started.status_code, 200)
            refused = wait_for(EQUIPMENT_PENDING, first)
            self.assertEqual(refused['error'], 'server_backup_trust_recovery_required')
            self.assertEqual(refused['equipment_attempt_method'], 'verify_registry')
            second = refused['equipment_confirmation_id']
            self.assertNotEqual(second, first)
            outdated = client.post(endpoint, json={'method': 'reenroll'}, headers={'X-Test-Owner': 'owner-a', header: first})
            self.assertEqual(outdated.json()['detail'], 'backup_restore_not_pending')
            started = client.post(endpoint, json={'method': 'reenroll'}, headers={'X-Test-Owner': 'owner-a', header: second})
            self.assertEqual(started.status_code, 200)
            complete = wait_for('completed', second)
            self.assertEqual(complete['equipment_attempt_method'], 'reenroll')
            self.assertNotIn('equipment_confirmation_id', complete)
            self.assertNotIn('error', complete)
        self.assertEqual(calls, ['verify_registry', 'reenroll'])

    def test_equipment_verification_uses_only_the_imported_network_source_in_its_session(self):
        prefix = '/api/server-recovery'
        deployment, fingerprint, host = '001122334455', 'b' * 64, 'server.test'
        target = backup_api.validate_destination(destination('ftps', host='Original.Example', path='/backup/'))
        source_identity = {key: value for key, value in target.items() if key != 'credential'}
        schedule = BackupSchedule(self.store, 'server')
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=self.origin))
        snapshot_fixture = b'signed snapshot fixture '

        for scenario in ('protected network', 'protected plaintext', 'raw file', 'ordinary network'):
            with self.subTest(scenario=scenario):
                snapshot_id = sha256(scenario.encode()).hexdigest()
                access = new_job_access()
                remote = SimpleNamespace(host=host, fingerprint='SHA256:' + 'A' * 43)
                source = ExampleFTPS()
                challenge = {'challenge': 'a' * 64}
                activation_challenge = {'challenge': 'b' * 64}
                proof = {'checkpoint': 'YQ==', 'attestation': 'Yg==', 'signature': 'Yw=='}
                provider = Mock(return_value=proof)
                loader = Mock(return_value=provider)
                activation = Mock()
                alarm = Mock()
                alarm.is_alive.return_value = True
                equipment = {'equipment_state': 'suspended'}
                read_receipt = lambda *_args, **_kwargs: equipment.copy()
                failures = ['backup_transfer_interrupted']
                identity = object()

                def recover_gateway(*, validate_session, **_options):
                    validate_session()
                    equipment.update(equipment_state='gateway_reenrolled', device_uid=deployment)
                    return identity

                def recover_registry(_remote, _mode, path, *_args, proof, operation_id, **_options):
                    self.assertEqual(path.read_bytes(), snapshot_fixture + scenario.encode())
                    self.assertEqual(operation_id, access['job_id'])
                    self.assertEqual(proof(), provider.return_value)
                    if failures:
                        raise backup_api.setup_state.SetupError(failures.pop())
                    equipment['registry_state'] = 'activated'
                    return {'gateway_uid': deployment}

                def capture(directory):
                    path = directory / SERVER_MEMBER
                    path.parent.mkdir()
                    path.write_bytes(snapshot_fixture + scenario.encode())
                    return {SERVER_MEMBER: path}, {'server_version': '1.0.0', 'source_fingerprint': fingerprint, 'host': host}

                passphrase = None if scenario == 'protected plaintext' else 'fixture-archive-password'
                record = self.store.create('server', '', backup_api.archive_passphrase(passphrase), capture, metadata={})
                archive, _ = self.store.download(record['backup_id'])
                filename = f"modulinkr-server-{record['backup_id']}.tar.gz"
                source.files[filename] = archive.read_bytes()
                schedule.configure({**DEFAULTS, 'destination': target})

                def restore(_remote, _mode, path, *_args, operation_id, on_inspected, **_kwargs):
                    self.assertEqual(operation_id, access['job_id'])
                    self.assertEqual(path.read_bytes(), snapshot_fixture + scenario.encode())
                    on_inspected(snapshot_id, suspended=True)
                    return {'snapshot_id': snapshot_id, 'equipment_state': 'suspended'}

                app = FastAPI()
                app.include_router(backup_api.recovery_router(lambda: manager, activate_identity=activation,
                    protected_registry_loader=None if scenario == 'ordinary network' else loader))
                with patch('backup_destinations._FTPSClient', return_value=source), \
                        patch.object(backup_api.BackupAccess, 'take_for_restore', return_value=(remote, 'native', access)) as take, \
                        patch.object(backup_api.cloud_runtime, 'deployment_id', return_value=deployment), \
                        patch.object(backup_api, 'restore_server', side_effect=restore) as restore_server, \
                        patch.object(backup_api, 'require_equipment_recovery', side_effect=read_receipt), \
                        patch.object(backup_api, 'request_equipment_registry_challenge',
                                     side_effect=[challenge, activation_challenge] * 2) as request, \
                        patch.object(backup_api, 'verify_equipment_registry') as verify, \
                        patch.object(backup_api, 'activate_equipment_registry', side_effect=recover_registry) as apply_registry, \
                        patch('operating_gateway_recovery.recover_operating_gateway', side_effect=recover_gateway) as reenroll, \
                        patch.object(backup_api, 'Timer', return_value=alarm) as timer, \
                        TestClient(app, base_url=self.origin) as client:
                    unlock = client.post(prefix + '/unlock', json={'recovery_code': self.code}, headers=self.origin_header)
                    self.assertEqual(unlock.status_code, 200)
                    if scenario == 'raw file':
                        upload = client.post(prefix + '/uploads', content=archive.read_bytes(),
                            headers={**self.origin_header, 'Content-Type': 'application/octet-stream'})
                        self.assertEqual(source.events, [])
                    else:
                        upload = client.post(prefix + '/destinations/import', headers=self.origin_header,
                            json={'component': 'server', 'destination': None, 'filename': filename})
                        self.assertIn(('connect', target['host'], target['port']), source.events)
                        self.assertIn(('read', filename), source.events)
                        self.assertEqual(source.events[-1], ('close',))
                    self.assertEqual(upload.status_code, 200, upload.text)
                    upload_id = upload.json()['upload_id']
                    self.assertEqual(set(upload.json()), {'upload_id', 'encrypted'})
                    inspected = client.post(prefix + '/inspect', headers=self.origin_header,
                        json={'component': 'server', 'upload_id': upload_id, 'passphrase': passphrase})
                    self.assertEqual(inspected.status_code, 200, inspected.text)
                    schedule.configure({**DEFAULTS, 'destination': {**target, 'host': 'changed.example'}})

                    launched = client.post(prefix + '/restore', headers=self.origin_header,
                        json={'component': 'server', 'upload_id': upload_id, 'backup_fingerprint': fingerprint,
                              'server_host': host, 'access_id': 'authorized-fixture'})
                    self.assertEqual(launched.status_code, 200, launched.text)
                    endpoint = f"{prefix}/restore/{access['job_id']}"
                    status_headers = {'X-Modulinkr-Backup-Operation': access['operation_access']}

                    def pending(attempt=None):
                        deadline = time.monotonic() + 3
                        while time.monotonic() < deadline:
                            value = client.get(endpoint, headers=status_headers).json()
                            if value.get('state') == EQUIPMENT_PENDING and value.get('equipment_attempt_id') == attempt:
                                return value
                            time.sleep(.01)
                        self.fail(f'Expected equipment suspension, got {value}')

                    initial = pending()
                    confirmation = initial['equipment_confirmation_id']
                    headers = {**self.origin_header, 'X-Modulinkr-Backup-Confirmation': confirmation}
                    body = {'method': 'verify_registry'}
                    request.assert_not_called()
                    loader.assert_not_called()
                    with TestClient(app, base_url=self.origin) as other:
                        denied = other.post(endpoint + '/equipment', json=body, headers={**headers, **status_headers})
                        self.assertEqual(denied.status_code, 401)
                    submitted = client.post(endpoint + '/equipment', json=body, headers=headers)
                    self.assertEqual(submitted.status_code, 200, submitted.text)
                    state = pending(confirmation)
                    self.assertNotEqual(state['equipment_confirmation_id'], confirmation)
                    if scenario == 'protected network':
                        self.assertEqual([item.args for item in loader.call_args_list], [(source_identity,)] * 2)
                        self.assertEqual([item.args for item in provider.call_args_list], [(challenge,), (activation_challenge,)])
                        self.assertEqual(request.call_count, 2)
                        verify.assert_called_once_with(remote, 'native', snapshot_id, deployment,
                                                       operation_id=access['job_id'], proof=proof)
                        self.assertEqual(state.get('error'), 'backup_transfer_interrupted')
                        self.assertEqual(equipment['equipment_state'], 'gateway_reenrolled')
                        activation.assert_not_called()
                        delay, expire = timer.call_args.args
                        self.assertEqual(delay, backup_api.SESSION_LIFETIME)
                        expire(*timer.call_args.kwargs['args'])
                        headers['X-Modulinkr-Backup-Confirmation'] = state['equipment_confirmation_id']
                        expired = client.post(endpoint + '/equipment', json=body, headers=headers)
                        self.assertEqual(expired.status_code, 401)
                        self.assertEqual(expired.json()['detail'], 'backup_session_expired')
                        resumed = new_job_access()
                        take.return_value = (remote, 'native', resumed)
                        launched = client.post(prefix + '/restore', headers=self.origin_header,
                            json={'component': 'server', 'upload_id': upload_id, 'backup_fingerprint': fingerprint,
                                  'server_host': host, 'access_id': 'authorized-fixture'})
                        self.assertEqual(launched.status_code, 200, launched.text)
                        endpoint = f"{prefix}/restore/{resumed['job_id']}"
                        status_headers = {'X-Modulinkr-Backup-Operation': resumed['operation_access']}
                        restart = pending()
                        restore_server.assert_called_once()
                        reenroll.assert_called_once()
                        headers['X-Modulinkr-Backup-Confirmation'] = restart['equipment_confirmation_id']
                        response = client.post(endpoint + '/equipment', json=body, headers=headers)
                        self.assertEqual(response.status_code, 200, response.text)
                        deadline = time.monotonic() + 3
                        while time.monotonic() < deadline:
                            completed = client.get(endpoint, headers=status_headers).json()
                            if completed['state'] == 'completed':
                                break
                            time.sleep(.01)
                        self.assertEqual(completed['state'], 'completed', completed)
                        self.assertEqual([item.args for item in loader.call_args_list], [(source_identity,)] * 4)
                        self.assertEqual((apply_registry.call_count, request.call_count), (2, 4))
                        activation.assert_called_once_with(identity)
                        with TestClient(app, base_url=self.origin) as other:
                            fresh = other.post(prefix + '/unlock', json={'recovery_code': self.code}, headers=self.origin_header)
                            self.assertEqual(fresh.status_code, 200)
                            self.assertNotEqual(fresh.cookies[COOKIE], unlock.cookies[COOKIE])
                            foreign = other.post(endpoint + '/equipment', json=body, headers=headers)
                            self.assertEqual(foreign.status_code, 404)
                    else:
                        self.assertEqual(state['error'], 'server_backup_trust_recovery_required')
                        loader.assert_not_called()
                        request.assert_not_called()
                        verify.assert_not_called()
                        activation.assert_not_called()

    def test_creation_grant_does_not_expose_other_backups_or_restoration(self):
        manager = Manager()
        manager.item.access = {'canManage': False, 'permissions': ['backups.create']}
        manager.item.created_backups = set()
        app = FastAPI()
        app.include_router(backup_api.admin_router(lambda: manager))

        def capture(_):
            def source(directory):
                sample = directory / 'snapshot'
                sample.write_bytes(b'Vega Clara')
                return {'gateway/snapshot': sample}
            return self.store.create('gateway', '1.0.0', None, source, metadata={})

        old = capture(None)['backup_id']
        headers = {**self.origin_header, 'x-modulinkr-csrf': manager.item.csrf}
        with patch.object(backup_api, '_capture_gateway', side_effect=capture), \
                patch.object(backup_api, '_server_defaults', return_value=None), \
                patch.object(backup_api, '_gateway_has_pending_node_configurations', return_value=False), \
                TestClient(app, base_url=self.origin, headers=headers) as client:
            client.cookies.set(backup_api.COOKIE, 'synthetic-session')
            self.assertEqual(client.get('/api/backups').json()['backups'], [])
            self.assertEqual(client.get(f'/api/backups/{old}/download').status_code, 404)
            self.assertEqual(client.get('/api/backups/recovery-code').status_code, 403)
            self.assertEqual(client.post('/api/backups/restore', json={}).status_code, 403)
            request = {'component': 'gateway', 'passphrase': '', 'access_id': None}
            created = client.post('/api/backups/create', json=request)
            self.assertEqual(created.status_code, 200)
            identifier = created.json()['backup_id']
            self.assertEqual(client.get('/api/backups').json()['backups'], [created.json()])
            url = f'/api/backups/{identifier}/download'
            self.assertEqual(client.get(url).status_code, 200)
            manager.item.access['permissions'] = []
            self.assertEqual(client.get(url).status_code, 403)
            manager.item.access['canManage'] = True
            self.assertEqual(len(client.get('/api/backups').json()['backups']), 2)

    def test_retention_retries_after_an_active_range_download(self):
        app = FastAPI()
        manager = Manager()
        manager.item.access = {'canManage': True}
        app.include_router(backup_api.admin_router(lambda: manager))
        schedule = BackupSchedule(self.store, 'gateway')
        schedule.configure({**DEFAULTS, 'enabled': True, 'retention': 1, 'destination': destination('ftps')},
                           datetime.fromisoformat('2030-07-01T02:00:00+00:00'))
        remote = ExampleFTPS()
        unrelated = remote.files.copy()
        saved = []

        def capture(component, passphrase, identifier):
            def source(directory):
                snapshot = directory / 'snapshot'
                snapshot.write_text(identifier)
                return {f'{component}/snapshot': snapshot}

            saved.append(identifier)
            self.store.create(component, '1.0.0', passphrase, source, metadata={}, identifier=identifier)

        def run(day, minute):
            schedule.run_due(capture, datetime.fromisoformat(f'2030-07-{day:02d}T03:{minute:02d}:00+00:00'))

        class FileResponseWithConcurrentRetention(FileResponse):
            async def __call__(self, scope, receive, send):
                run(2, 5)
                return await super().__call__(scope, receive, send)

        with patch('backup_destinations._FTPSClient', return_value=remote), \
                TestClient(app, base_url=self.origin, raise_server_exceptions=False) as client:
            client.cookies.set(backup_api.COOKIE, 'synthetic-session')
            run(1, 5)
            first = saved[0]
            endpoint = f'/api/backups/{first}/download'
            complete = client.get(endpoint)
            self.assertEqual(complete.status_code, 200)
            self.assertEqual(complete.headers['accept-ranges'], 'bytes')
            with patch.object(backup_api, 'FileResponse', FileResponseWithConcurrentRetention):
                response = client.get(endpoint, headers={'Range': 'bytes=3-25'})
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.content, complete.content[3:26])
            self.assertEqual(response.headers['content-range'], f'bytes 3-25/{len(complete.content)}')
            self.assertEqual(len(saved), 2)
            old_name, new_name = (f'modulinkr-gateway-{identifier}.tar.gz' for identifier in saved)
            self.assertEqual(set(remote.files), {*unrelated, old_name, new_name})
            run(2, 6)
            self.assertEqual(len(saved), 2)
            self.assertEqual(set(remote.files), {*unrelated, new_name})
            self.assertEqual({name: remote.files[name] for name in unrelated}, unrelated)
            self.assertEqual(client.get(endpoint).status_code, 404)
            self.assertEqual(client.get(f'/api/backups/{saved[1]}/download').status_code, 200)

    def test_server_backup_recovers_a_published_delivery_if_the_local_export_is_lost(self):
        schedule = BackupSchedule(self.store, 'server')
        host, ssh_fingerprint = 'server.test', 'SHA256:' + 'A' * 43
        passphrase = 'fixture backup passphrase'
        remote = ExampleFTPS()
        original_save = schedule._save

        class Interrupt(BaseException):
            pass

        def capture_source(directory):
            path = directory / SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(b'original server archive')
            return {SERVER_MEMBER: path}, dict(server_version='1.0.0', host=host, source_fingerprint='c' * 64,
                                              sha256=sha256(path.read_bytes()).hexdigest(), ssh_fingerprint=ssh_fingerprint)

        def capture(component, secret, identifier):
            self.store.create(component, '', secret.encode(), capture_source, metadata={}, identifier=identifier)

        def interrupt_after_delivery(state):
            if state['pending'] is None and state['delivered']:
                raise Interrupt()
            original_save(state)

        def run(minute, action):
            schedule.run_due(action, datetime.fromisoformat(f'2030-07-01T03:{minute:02d}:00+00:00'),
                             server_source=(host, ssh_fingerprint))

        schedule.configure({**DEFAULTS, 'enabled': True, 'destination': destination('ftps'),
                            'encrypted': True, 'passphrase': passphrase},
                           datetime.fromisoformat('2030-07-01T02:00:00+00:00'))
        with patch('backup_destinations._FTPSClient', return_value=remote):
            with patch.object(schedule, '_save', side_effect=interrupt_after_delivery):
                with self.assertRaises(Interrupt):
                    run(5, capture)

            pending = schedule._load()['pending']
            identifier = pending['id']
            filename = pending['publication']['filename']
            published = remote.files[filename]
            archive, _ = self.store.download(identifier)
            archive.parent.rename(self.store.directory / 'held-archive')
            unexpected_capture = Mock(side_effect=AssertionError('capture must not start again'))
            run(15, unexpected_capture)
            self.assertEqual(schedule._load()['pending']['id'], identifier)
            self.assertEqual(self.store.list(), [])
            self.store.repair_server_capture(identifier, host, ssh_fingerprint, passphrase.encode(), capture_source)
            self.store.acknowledge_server_captures(host, ssh_fingerprint, Mock(return_value=True))
            self.assertNotEqual(archive.read_bytes(), published)

            run(25, unexpected_capture)

        self.assertIsNone(schedule._load()['pending'])
        self.assertEqual(schedule._load()['delivered'], [dict(id=identifier, filename=filename)])
        self.assertEqual(remote.files[filename], published)
        self.assertEqual(len([event for event in remote.events if event[0] == 'write']), 1)
        unexpected_capture.assert_not_called()

    def test_backup_list_detects_pending_gateway_configurations_only_for_the_current_deployment(self):
        app = FastAPI()
        manager = Manager()
        manager.item.access = {'canManage': True}
        app.include_router(backup_api.admin_router(lambda: manager))
        deployment, other, device = '001122334455', '001122334466', 'aabbccddeeff'
        database = self.store.directory.parent / 'node-backup-queue.sqlite'
        outbox = NodeConfigOutbox(database)
        with TestClient(app, base_url=self.origin) as client, \
                patch.object(backup_api.netstatus, 'DB_PATH', database), \
                patch.object(backup_api.cloud_runtime, 'deployment_id', return_value=deployment):
            client.cookies.set('modulinkr_s', 'synthetic-session')
            self.assertFalse(client.get('/api/backups').json()['gateway_has_pending_node_configurations'])
            outbox.enqueue(other, 1, device, {'node': {'id': 1, 'deployment_id': other}},
                           credentials_complete=False, operation_id='1' * 32)
            self.assertFalse(client.get('/api/backups').json()['gateway_has_pending_node_configurations'])
            outbox.enqueue(deployment, 1, device, {'node': {'id': 1, 'deployment_id': deployment}},
                           credentials_complete=False, operation_id='2' * 32)
            self.assertTrue(client.get('/api/backups').json()['gateway_has_pending_node_configurations'])
            manager.item.access = {'canManage': False}
            self.assertEqual(client.get('/api/backups').status_code, 403)

    def test_setup_retry_can_use_the_same_verified_access_after_contention(self):
        state = SimpleNamespace(session=lambda _token: None)
        app = FastAPI()
        app.include_router(backup_api.setup_router(activate_identity=lambda _identity: None))
        jobs = BackupJobs(self.store.directory / 'jobs')
        remote = SimpleNamespace(fingerprint='SHA256:' + 'A' * 43)
        receipt = new_job_access()
        parameters = {'gateway': '1' * 32, 'server': None, 'access_id': 'verified',
                      'backup_fingerprint': None, 'server_host': 'server.test'}
        staged_gateway = (self.store.directory, {}, '2' * 64)
        prefix = '/api/setup/backups'

        with TestClient(app, base_url=self.origin) as client, \
                patch.object(backup_api.setup_api, 'context', return_value=(state, self.origin, None)), \
                patch.object(self.store, 'verified'), \
                patch.object(self.store, 'using_verified', return_value=nullcontext(staged_gateway)), \
                patch.object(backup_api.BackupAccess, 'take_for_restore', return_value=(remote, 'native', receipt)) as take, \
                patch.object(backup_api, 'recover_installation') as apply:
            client.cookies.set(backup_api.setup_api.COOKIE, 'fixture')
            with open_restore_lock(jobs.directory, fcntl.LOCK_SH, create=True):
                busy = client.post(prefix + '/apply', json=parameters, headers=self.origin_header)
                self.assertEqual(busy.status_code, 409)
                take.assert_not_called()
                apply.assert_not_called()

            started = client.post(prefix + '/apply', json=parameters, headers=self.origin_header)
            self.assertEqual(started.status_code, 200)
            take.assert_called_once_with('setup:fixture', 'verified')
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                status = jobs.status(receipt['job_id'], capability=receipt['operation_access'])
                if status['state'] != 'running':
                    break
                time.sleep(0.01)
            self.assertEqual(status['state'], 'completed')
            apply.assert_called_once()
            self.assertIs(apply.call_args.kwargs['remote'], remote)

    def test_setup_status_recovers_the_committed_result_if_the_final_job_write_is_lost(self):
        root = self.store.directory.parent
        setup = root / 'setup'
        setup.mkdir(mode=0o700)
        identity = root / 'identity.json'
        state = SetupState(setup)
        token = state.redeem(state.issue(), 'es')
        access = new_job_access()
        jobs = BackupJobs(self.store.directory / 'jobs')
        publication_failed = Event()
        content = b'{"client_id":"synthetic"}'
        save_job = backup_jobs._atomic_json

        def finish():
            identity.write_bytes(content)
            identity.chmod(0o600)
            state.finish(token, restore_receipt=(access['job_id'], sha256(content).hexdigest()))

        def interrupt(path, result):
            if result['state'] == 'completed':
                publication_failed.set()
                raise OSError('synthetic status publication failure')
            save_job(path, result)

        app = FastAPI()
        app.include_router(backup_api.setup_router(Mock()))
        endpoint = '/api/setup/backups/restore/' + access['job_id']
        authorized_query = {'X-Modulinkr-Backup-Operation': access['operation_access']}
        with patch.dict(os.environ, {'MODULINKR_SETUP_DIRECTORY': str(setup), 'MODULINKR_IDENTITY_CONFIG': str(identity)}), \
                patch.object(backup_api.setup_api, 'context', return_value=None), \
                patch.object(backup_jobs, '_atomic_json', side_effect=interrupt), \
                TestClient(app, base_url=self.origin) as client:
            jobs.start('setup-fixture', finish, prepare=lambda: access)
            self.assertTrue(publication_failed.wait(3))
            self.assertEqual(client.get(endpoint).status_code, 404)
            wrong = {'X-Modulinkr-Backup-Operation': new_job_access()['operation_access']}
            self.assertEqual(client.get(endpoint, headers=wrong).status_code, 404)
            for _ in range(100):
                response = client.get(endpoint, headers=authorized_query)
                if response.json()['state'] != 'running':
                    break
                time.sleep(0.01)
            self.assertEqual(response.json(), {'job_id': access['job_id'], 'state': 'completed'})
            identity.write_bytes(b'{"client_id":"different"}')
            response = client.get(endpoint, headers=authorized_query)
            self.assertEqual(response.json()['state'], 'uncertain')

    def test_recovery_works_without_a_server_session_and_stays_scoped(self):
        prefix = '/api/server-recovery'
        csrf = self.client.post(prefix + '/unlock', json={'recovery_code': self.code}, headers={'Origin': 'https://unrelated.test'})
        self.assertEqual(csrf.status_code, 403)
        closed = self.client.post(prefix + '/uploads', content=b'', headers={**self.origin_header, 'Content-Type': 'application/octet-stream'})
        self.assertEqual(closed.status_code, 401)
        access = self.client.post(prefix + '/unlock', json={'recovery_code': self.code}, headers=self.origin_header)
        self.assertEqual(access.status_code, 200)
        cookie = access.headers['set-cookie']
        self.assertIn(COOKIE, cookie)
        self.assertIn('Secure', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('Path=/api/server-recovery', cookie)
        self.assertEqual(self.client.get('/api/backups').status_code, 503)

        def capture(directory):
            snapshot = directory / SERVER_MEMBER
            snapshot.parent.mkdir()
            snapshot.write_bytes(b'signed server snapshot fixture')
            return {SERVER_MEMBER: snapshot}, {'server_version': '1.0.0', 'source_fingerprint': 'a' * 64, 'host': 'server.test'}

        saved = self.store.create('server', '', None, capture, metadata={})
        file, _ = self.store.download(saved['backup_id'])
        upload = self.client.post(prefix + '/uploads', content=file.read_bytes(),
                                  headers={**self.origin_header, 'Content-Type': 'application/octet-stream'})
        self.assertEqual(upload.status_code, 200)
        upload_id = upload.json()['upload_id']
        result = self.client.post(prefix + '/inspect', json={'upload_id': upload_id, 'component': 'server', 'passphrase': None},
                                  headers=self.origin_header)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['component'], 'server')
        parameters = {'upload_id': upload_id, 'component': 'server', 'backup_fingerprint': 'a' * 64,
                      'server_host': 'server.test', 'access_id': 'ticket'}
        commit = self.client.post(prefix + '/restore', json=parameters, headers=self.origin_header)
        self.assertEqual(commit.json()['detail'], 'setup_ssh_check_required')

        started, proceed = Event(), Event()

        def apply(_remote, _mode, snapshot, *_args, operation_id, **_kwargs):
            started.set()
            self.assertEqual(operation_id, receipt['job_id'])
            self.assertTrue(proceed.wait(3))
            self.assertEqual(snapshot.read_bytes(), b'signed server snapshot fixture')

        ssh_fingerprint = 'SHA256:' + 'A' * 43

        def verify_destination(access, owner, payload, fingerprint):
            access.token = owner
            access.checked = payload['mode'], SimpleNamespace(
                host=payload['address'], username=payload['sshUser'], fingerprint=fingerprint)

        with patch.object(InstallAccess, 'destination', new=verify_destination):
            checked = self.client.post(prefix + '/access/check', json={
                'address': 'server.test', 'ssh_user': 'operator', 'ssh_fingerprint': ssh_fingerprint,
                'sudo_password': '', 'mode': 'native',
            }, headers=self.origin_header)
        self.assertEqual(checked.status_code, 200)
        authorization = checked.json()
        parameters['access_id'] = authorization['access_id']
        receipt = authorization['restore_status']
        self.assertNotEqual(receipt['job_id'], parameters['access_id'])
        status_endpoint = prefix + '/restore/' + receipt['job_id']
        authorized_query = {'X-Modulinkr-Backup-Operation': receipt['operation_access']}
        self.assertEqual(self.client.get(status_endpoint, headers=authorized_query).status_code, 404)
        with open_restore_lock(self.store.directory / 'jobs', fcntl.LOCK_SH):
            busy = self.client.post(prefix + '/restore', json=parameters, headers=self.origin_header)
            self.assertEqual(busy.status_code, 409)
            self.assertEqual(busy.json()['detail'], 'backup_restore_running')
            self.assertEqual(list((self.store.directory / 'jobs').glob('*.json')), [])

        with patch.object(backup_api, 'restore_server', side_effect=apply) as restore_server:
            commit = self.client.post(prefix + '/restore', json=parameters, headers=self.origin_header)
            self.assertEqual(commit.status_code, 200)
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(self.client.get(status_endpoint, headers=authorized_query).json()['state'], 'running')
                directory = self.store.uploads / upload_id
                os.utime(directory, (1, 1))
                self.store.clean_uploads()
                self.assertTrue(directory.is_dir())
            finally:
                proceed.set()
            for _ in range(100):
                status = self.client.get(status_endpoint, headers=authorized_query).json()['state']
                if status != 'running':
                    break
                time.sleep(0.01)
            self.assertEqual(status, 'completed')
            restore_server.assert_called_once()
            receipt_path = self.store.directory / 'jobs' / (receipt['job_id'] + '.json')
            self.assertNotIn(receipt['operation_access'], receipt_path.read_text())
            wrong_query = {'X-Modulinkr-Backup-Operation': 'x' * 43}
            self.assertEqual(self.client.get(status_endpoint, headers=wrong_query).status_code, 404)
        reused = self.client.post(prefix + '/restore', json=parameters, headers=self.origin_header)
        self.assertEqual(reused.json()['detail'], 'setup_ssh_check_required')

    def test_reentry_after_restart_reuses_the_committed_operation(self):
        self._check_committed_reentry(lost_response=False)

    def test_reentry_after_losing_the_reply_recognizes_the_committed_operation(self):
        self._check_committed_reentry(lost_response=True)

    def test_reentry_after_gateway_confirmation_finishes_without_a_second_confirmation(self):
        self._check_committed_reentry(lost_response=False, confirmed_gateway=True)

    def test_rotated_recovery_code_does_not_claim_an_earlier_operation(self):
        self._check_committed_reentry(lost_response=False, rotate_code=True)

    def test_operating_server_reentry_after_interruption_before_commit(self):
        self._check_committed_reentry(lost_response=True, operating_cut='before_commit')

    def test_operating_server_reentry_after_interruption_after_commit(self):
        self._check_committed_reentry(lost_response=True, operating_cut='after_commit')

    def _check_committed_reentry(self, *, lost_response, rotate_code=False, operating_cut=None, confirmed_gateway=False):
        prefix = '/api/server-recovery'
        snapshot_id = 'c' * 64
        ssh_fingerprint = 'SHA256:' + 'A' * 43
        signed_source = 'b' * 64
        reconnected_identity = object()

        def capture(directory):
            path = directory / SERVER_MEMBER
            path.parent.mkdir()
            path.write_bytes(b'verified server snapshot fixture')
            return {SERVER_MEMBER: path}, {'server_version': '1.0.0', 'source_fingerprint': signed_source,
                                           'host': 'server.test'}

        record = self.store.create('server', '', None, capture, metadata={})
        archive, _ = self.store.download(record['backup_id'])
        database = self.store.directory.parent / 'gateway.sqlite'
        database.touch()

        def verify_destination(access, owner, payload, fingerprint):
            access.token = owner
            access.checked = payload['mode'], SimpleNamespace(
                host=payload['address'], username=payload['sshUser'], fingerprint=fingerprint,
                connect=lambda: nullcontext(None))

        def start_restore(client, *, address='server.test', upload_id=None):
            if upload_id is None:
                response = client.post(prefix + '/unlock', json={'recovery_code': self.code}, headers=self.origin_header)
                self.assertEqual(response.status_code, 200)
                upload = client.post(prefix + '/uploads', content=archive.read_bytes(),
                                     headers={**self.origin_header, 'Content-Type': 'application/octet-stream'})
                self.assertEqual(upload.status_code, 200)
                upload_id = upload.json()['upload_id']
                checked = client.post(prefix + '/inspect', json={
                    'upload_id': upload_id, 'component': 'server', 'passphrase': None,
                }, headers=self.origin_header)
                self.assertEqual(checked.status_code, 200)
            access = client.post(prefix + '/access/check', json={
                'address': address, 'ssh_user': 'operator', 'ssh_fingerprint': ssh_fingerprint,
                'sudo_password': '', 'mode': 'compose',
            }, headers=self.origin_header)
            self.assertEqual(access.status_code, 200)
            response = client.post(prefix + '/restore', json={
                'upload_id': upload_id, 'component': 'server', 'server_host': 'server.test',
                'backup_fingerprint': signed_source, 'access_id': access.json()['access_id'],
            }, headers=self.origin_header)
            self.assertEqual(response.status_code, 200)
            return upload_id, response.json()

        def wait_for_job(client, job):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                response = client.get(prefix + '/restore/' + job['job_id'], headers={
                    'X-Modulinkr-Backup-Operation': job['operation_access'],
                })
                self.assertEqual(response.status_code, 200)
                value = response.json()
                if value['state'] != 'running':
                    return value
                time.sleep(.01)
            self.fail('The restore job did not finish')

        def apply(_remote, _mode, _archive, *_args, on_inspected, **_kwargs):
            on_inspected(snapshot_id, suspended=True)
            stage_catalogs.assert_not_called()
            arm_catalogs.assert_not_called()
            if lost_response:
                raise SetupError('backup_transfer_interrupted')
            return {'snapshot_id': snapshot_id, 'equipment_state': 'suspended'}

        checks = dict.fromkeys(('postgresql', 'keycloak', 'api', 'mqtt'), True)
        source = {'mode': 'compose', 'host': 'server.test', 'source_fingerprint': signed_source,
                  'snapshot_id': snapshot_id}
        requests, applied = [], []

        def request(_run, action, _transfer, **data):
            if action == 'runtime':
                return {'mode': 'compose', 'runner_available': True}
            if action == 'write':
                return {'offset': data['offset'] + len(b64decode(data['block']))}
            if action == 'inspect':
                return source
            if action == 'restore':
                identifier = data['operation_id']
                stage_catalogs.assert_called_with(database, identifier, '001122334455')
                requests.append(identifier)
                if len(requests) == 1:
                    if operating_cut == 'after_commit':
                        applied.append(identifier)
                    raise SetupError('setup_install_status_unknown')
                if not applied:
                    raise SetupError('server_backup_transaction_pending')
                if identifier not in applied:
                    applied.append(identifier)
                return {**source, 'checks': checks}
            if action == 'resume':
                identifier = data['operation_id']
                if identifier != requests[0]:
                    raise SetupError('server_backup_operation_conflict')
                applied.append(identifier)
                return {'state': 'recovered', 'restored_snapshot': snapshot_id,
                        'restored_operation_id': identifier, 'checks': checks}
            return {}

        def reenroll(**values):
            values['validate_session']()
            self.assertEqual(values['operation_id'], original)
            self.assertEqual(values['snapshot_id'], snapshot_id)
            self.assertEqual(values['completed_only'], confirmed_gateway)
            return reconnected_identity

        activate = Mock()
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=self.origin))
        fresh_app = FastAPI()
        fresh_app.include_router(backup_api.recovery_router(lambda: manager, activate_identity=activate))
        with patch.object(InstallAccess, 'destination', new=verify_destination), \
                patch.object(backup_api, 'restore_server', side_effect=backup_api.restore_server if operating_cut else apply) as restore_server, \
                patch('server_backup_transport._request', side_effect=request), \
                patch('server_backup_transport.activate_recovered_backup_access'), \
                patch.object(backup_api, 'require_equipment_recovery', return_value={'equipment_state': 'suspended'}) as proof, \
                patch.object(backup_api.cloud_runtime, 'deployment_id', return_value='001122334455'), \
                patch.object(backup_api.netstatus, 'DB_PATH', str(database)), \
                patch.object(backup_api, 'stage_inplace_catalog_recovery') as stage_catalogs, \
                patch.object(backup_api, 'arm_inplace_catalog_recovery') as arm_catalogs, \
                patch('operating_gateway_recovery.recover_operating_gateway', side_effect=reenroll):
            original_upload, initial = start_restore(self.client)
            original = initial['job_id']
            self.assertEqual(wait_for_job(self.client, initial)['state'], 'failed' if lost_response else EQUIPMENT_PENDING)
            arm_catalogs.assert_not_called()
            intent, = (self.store.directory / 'jobs').glob('server-*.json')
            self.assertEqual(intent.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(self.client.cookies.get(COOKIE).encode(), intent.read_bytes())

            with TestClient(fresh_app, base_url=self.origin) as fresh:
                if operating_cut:
                    uploaded_again, resumed = start_restore(fresh)
                    self.assertNotEqual(uploaded_again, original_upload)
                    self.assertEqual(wait_for_job(fresh, resumed)['state'], 'completed')
                    self.assertEqual(requests, [original, original])
                    self.assertEqual(applied, [original])
                    arm_catalogs.assert_called_once_with(database, original)
                    proof.assert_not_called()
                    activate.assert_not_called()
                    deadline = time.monotonic() + 3
                    while intent.exists() and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertFalse(intent.exists())

                    _, new_job = start_restore(fresh, upload_id=uploaded_again)
                    self.assertEqual(wait_for_job(fresh, new_job)['state'], 'completed')
                    self.assertEqual(applied, [original, new_job['job_id']])
                    return
                if rotate_code:
                    self.code = self.recovery.issue(rotate=True)
                    _, rejected = start_restore(fresh)
                    self.assertEqual(wait_for_job(fresh, rejected)['error'], 'backup_unknown')
                    proof.assert_not_called()
                    restore_server.assert_called_once()
                    activate.assert_not_called()
                    self.assertTrue(intent.is_file())
                    return
                if confirmed_gateway:
                    proof.return_value = {'equipment_state': 'gateway_reenrolled'}
                    uploaded_again, resumed = start_restore(fresh)
                    self.assertNotEqual(uploaded_again, original_upload)
                    self.assertEqual(wait_for_job(fresh, resumed)['state'], 'completed')
                    restore_server.assert_called_once()
                    proof.assert_called_once()
                    activate.assert_called_once_with(reconnected_identity)
                    deadline = time.monotonic() + 3
                    while intent.exists() and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertFalse(intent.exists())
                    return
                _, different_target = start_restore(fresh, address='other.test')
                self.assertEqual(wait_for_job(fresh, different_target)['error'], 'server_backup_destination_mismatch')
                proof.assert_not_called()
                uploaded_again, resumed = start_restore(fresh)
                self.assertNotEqual(uploaded_again, original_upload)
                pending = wait_for_job(fresh, resumed)
                self.assertEqual(pending['state'], EQUIPMENT_PENDING)
                proof.assert_called_once()
                self.assertEqual(proof.call_args.kwargs, {'operation_id': original, 'allow_unconfirmed': lost_response})
                endpoint = prefix + '/restore/' + resumed['job_id'] + '/equipment'
                with TestClient(fresh_app, base_url=self.origin) as read_only:
                    denied = read_only.post(endpoint, json={'method': 'reenroll'}, headers={
                        **self.origin_header, 'X-Modulinkr-Backup-Operation': resumed['operation_access'],
                        'X-Modulinkr-Backup-Confirmation': pending['equipment_confirmation_id'],
                    })
                    self.assertEqual(denied.status_code, 401)
                confirmed = fresh.post(endpoint, json={'method': 'reenroll'}, headers={
                    **self.origin_header, 'X-Modulinkr-Backup-Confirmation': pending['equipment_confirmation_id'],
                })
                self.assertEqual(confirmed.json()['state'], 'running')
                self.assertEqual(wait_for_job(fresh, resumed)['state'], 'completed')
            restore_server.assert_called_once()
            activate.assert_called_once_with(reconnected_identity)
        self.assertFalse(intent.exists())
