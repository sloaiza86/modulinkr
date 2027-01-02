"""Comprueba el traspaso y la activación de datos en una recuperación."""

import base64
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tarfile
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import backup_server_installation as baseline
from backup_radio_profile import DEFAULTS as RADIO_DEFAULTS, LoRaProfile, radio_profile_commitment
from buffer import GatewayBuffer
from gateway_radio_sessions import RadioSessionUnavailable
from node_config_outbox import KEY_RELATIVE_PATH
import server_backup_transport as transport
import setup_backup_restore as recovery
from setup_state import SetupError, SetupState, management_origins
import viewer_identity as viewer


class RecoveryTests(unittest.TestCase):
    def prepare_gateway_database(self):
        database = self.root / 'recovery.db'
        GatewayBuffer(str(database)).close()
        self.enterContext(patch.object(recovery.netstatus, 'DB_PATH', str(database)))

    def test_recovery_requires_consistent_confirmed_activations(self):
        database = self.root / 'activation.db'
        gateway = GatewayBuffer(str(database))
        self.addCleanup(gateway.close)
        deployment, uid = '010203040506', '112233445566'
        stopped = dict(operation_id='1' * 32, node_id=1, device_uid=uid, active=False, changed_at=100)
        resumed = dict(stopped, operation_id='2' * 32, active=True, previous_operation_id=stopped['operation_id'])
        apply = recovery.reconcile_node_activations
        apply(database, deployment, [stopped])
        for changes in ([], [dict(resumed, previous_operation_id='4' * 32)],
                        [dict(stopped, operation_id='3' * 32, changed_at=90)]):
            with self.assertRaises(SetupError):
                apply(database, deployment, changes)
        apply(database, deployment, [resumed])
        apply(database, deployment, [resumed])
        with self.assertRaises(SetupError):
            apply(database, deployment, [stopped])
        self.assertEqual(gateway.conn.execute("""SELECT active,changed_at
            FROM identity_node_activations ORDER BY id""").fetchall(), [(0, 100), (1, 100)])

    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.target_api = self.root / 'active-api'
        self.target_mqtt = self.root / 'active-mqtt'
        self.intent = self.root / 'promotion.json'
        self.private = self.root / 'prepared'
        self.private.mkdir(mode=0o700)
        self.api, self.mqtt = self.private / 'api', self.private / 'mqtt'
        self.api.mkdir(mode=0o700)
        self.mqtt.mkdir(mode=0o700)
        self.connection = self.private / 'mqtt-connection.json'
        self.endpoints = {'api_directory': self.api, 'mqtt_directory': self.mqtt, 'node_activations': [],
                          'connection_path': self.connection}
        self.fixtures()

    @staticmethod
    def write(path, content):
        path.write_bytes(content)
        path.chmod(0o600)

    def fixtures(self):
        for path, names in ((self.api, recovery.API_FILES), (self.mqtt, recovery.MQTT_FILES)):
            for name in names:
                self.write(path / name, (path.name + '/' + name).encode())
        self.write(self.connection, b'{"host":"server.test","port":8883}')

    @contextmanager
    def destination(self):
        with patch.object(recovery, 'IDENTITY_DIRECTORY', self.target_api):
            with patch.object(recovery.mqtt_identity, 'MQTT_DIRECTORY', self.target_mqtt):
                yield

    @contextmanager
    def setup_viewer(self):
        directory = self.root / 'tls'
        live = directory / 'live'
        with self.destination(), patch.object(viewer, 'DIRECTORY', directory), patch.dict(os.environ, {
                'MODULINKR_WEB_CERT': str(live / viewer.CERTIFICATE),
                'MODULINKR_WEB_KEY': str(live / viewer.PRIVATE_KEY),
                'MODULINKR_SETUP_ORIGIN': 'https://192.0.2.10',
                'MODULINKR_MANAGEMENT_IPV4': '192.0.2.20'}):
            viewer._local_pair(directory, '192.0.2.10', ('192.0.2.20', 'alias.local', '127.0.0.1'))
            yield live

    def test_promotes_mqtt_connection_to_product_path_last_and_is_idempotent(self):
        writes = []
        atomic = recovery.cloud_identity.write_atomic

        def record(path, content, mode):
            writes.append(path)
            atomic(path, content, mode=mode)

        with self.destination(), patch.object(recovery.cloud_identity, 'write_atomic', side_effect=record):
            recovery._install(self.endpoints, self.intent)
            expected = self.target_mqtt / 'connection.json'
            self.assertEqual(writes[-1], expected)
            self.assertEqual(expected.read_bytes(), self.connection.read_bytes())
            self.assertFalse((self.target_mqtt / self.connection.name).exists())
            count = len(writes)
            recovery._install(self.endpoints, self.intent)
            self.assertEqual(len(writes), count)

    def test_fresh_server_stages_catalog_recovery_before_promoting_credentials(self):
        database = self.root / 'gateway.sqlite'
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        operation, deployment, fingerprint = 'a' * 32, '02a003000001', 'b' * 64
        target = operation, fingerprint, 'server.test', 8883
        arguments = {'catalog_recovery': (database, operation, deployment)}
        with self.destination(), \
                patch.object(recovery.x509, 'load_pem_x509_certificate') as certificate:
            certificate.return_value.fingerprint.return_value = bytes.fromhex(fingerprint)
            with patch.object(recovery.cloud_identity, 'write_atomic', side_effect=OSError('interrupted')):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    recovery._install(self.endpoints, self.intent, **arguments)
            self.assertFalse(self.target_mqtt.exists())
            self.assertEqual(buffer.pending_catalog_recovery(deployment), target)
            recovery._install(self.endpoints, self.intent, **arguments)
            self.assertTrue(buffer.consume_catalog_recovery(operation, deployment, *target[1:]))
            recovery._install(self.endpoints, self.intent, **arguments)
            self.assertIsNone(buffer.pending_catalog_recovery(deployment))

    def test_hardlinked_stage_or_foreign_target_stops_before_writing(self):
        with self.destination():
            os.link(self.api / 'client.key', self.root / 'hardlink')
            with self.assertRaisesRegex(SetupError, 'credentials_invalid'):
                recovery._install(self.endpoints, self.intent)
            self.assertFalse(self.target_api.exists())
            (self.root / 'hardlink').unlink()
            self.target_api.mkdir(mode=0o700)
            unknown = self.target_api / 'client.key'
            self.write(unknown, b'foreign')
            with self.assertRaisesRegex(SetupError, 'destination_conflict'):
                recovery._install(self.endpoints, self.intent)
            self.assertEqual(unknown.read_bytes(), b'foreign')
            self.assertFalse(self.target_mqtt.exists())

    def test_preflight_refuses_a_different_node_configuration_key_in_the_real_destination(self):
        database = self.root / 'gateway.sqlite'
        self.write(database, b'fixture database')
        live_key = database.parent / KEY_RELATIVE_PATH
        live_key.parent.mkdir(mode=0o700)
        self.write(live_key, b'a' * 32)
        backed_up_key = self.private / recovery.NODE_CONFIG_KEY_MEMBER
        backed_up_key.parent.mkdir(mode=0o700)
        self.write(backed_up_key, b'b' * 32)
        with patch.object(recovery, 'merge_gateway_database') as merge:
            with self.assertRaisesRegex(recovery.GatewaySnapshotError, 'node_configuration_queue_key_conflict'):
                recovery._check_merge(self.private, database, self.private, '1' * 32, '001122334455')
            merge.assert_not_called()
        self.assertEqual(live_key.read_bytes(), b'a' * 32)

    def test_native_preinstallation_request_is_replaced_together_with_its_key(self):
        uid = '02a003000001'
        with self.destination():
            recovery.cloud_identity.create_request(self.target_api, uid)
            api, _, _ = recovery._destination_paths()
            placeholders = recovery._preinstalled_request(api, uid)
            self.assertEqual(set(placeholders), {str(api['client.key']), str(api['request.csr'])})
            recovery._install(self.endpoints, self.intent, placeholders)
            self.assertEqual(api['request.csr'].read_bytes(), (self.api / 'request.csr').read_bytes())
            self.assertEqual(api['client.key'].read_bytes(), (self.api / 'client.key').read_bytes())

    def test_identity_publication_cannot_overwrite_an_existing_installation(self):
        identity = self.root / 'identity.json'
        self.write(identity, b'existing')
        with self.assertRaisesRegex(SetupError, 'setup_closed'):
            recovery._publish_identity(identity, b'recovered')
        self.assertEqual(identity.read_bytes(), b'existing')
        identity.unlink()
        recovery._publish_identity(identity, b'new')
        self.assertEqual(identity.read_bytes(), b'new')
        self.assertEqual(identity.stat().st_nlink, 1)

    def test_identity_publication_can_retry_after_directory_sync_failure(self):
        identity = self.root / 'identity.json'
        with patch.object(recovery, '_sync', side_effect=OSError('directory sync interrupted')) as sync:
            with self.assertRaisesRegex(OSError, 'directory sync interrupted'):
                recovery._publish_identity(identity, b'new')
            self.assertEqual(sync.call_count, 2)
        self.assertFalse(identity.exists())
        inode = recovery._publish_identity(identity, b'new')
        self.assertEqual(identity.lstat().st_ino, inode)
        self.assertEqual(identity.stat().st_nlink, 1)
        self.assertEqual(identity.read_bytes(), b'new')

    def test_same_backup_uses_distinct_operations_and_keeps_each_predecessor_after_a_cut(self):
        operation = '1' * 32
        original, first, second = '02a003000001', '02a003000002', '02a003000003'
        directories = (self.root / 'first', self.root / 'second', self.root / 'reinstalled')
        for directory in directories:
            directory.mkdir(mode=0o700)
        values = {'remote': Mock(fingerprint='SHA256:' + 'b' * 43), 'mode': 'native',
                  'origin': 'https://gateway.test', 'server_host': 'server.test', 'backup_uid': original,
                  'deployment': original}
        with patch('gateway_replacement_access.current_gateway_for_backup',
                   side_effect=(original, first, first)) as lookup:
            first_operation, predecessor = recovery._existing_gateway_target(
                directories[0], operation, uid=first, **values)
            self.assertEqual(predecessor, original)
            self.assertNotEqual(first_operation, operation)
            second_operation, predecessor = recovery._existing_gateway_target(
                directories[1], operation, uid=second, **values)
            self.assertEqual(predecessor, first)
            self.assertNotEqual(first_operation, second_operation)
            self.assertEqual(recovery._existing_gateway_target(directories[0], operation, uid=first, **values),
                             (first_operation, original))
            self.assertEqual(recovery._existing_gateway_target(directories[1], operation, uid=second, **values),
                             (second_operation, first))
            with self.assertRaisesRegex(SetupError, 'gateway_replacement_operation_conflict'):
                recovery._existing_gateway_target(directories[0], operation, uid=second, **values)
            reinstalled_operation, predecessor = recovery._existing_gateway_target(
                directories[2], operation, uid=first, **values)
            self.assertEqual(predecessor, first)
            self.assertNotIn(reinstalled_operation, (first_operation, second_operation))
            self.assertEqual(lookup.call_count, 3)

    def replace_in_recovery(self, state):
        return recovery._recover_gateway(
            self.root, '1' * 32, remote=Mock(fingerprint='SHA256:' + 'b' * 43), mode='native',
            origin='https://gateway.test', state=state, token='fixture-session', server_host='server.test',
            previous='02a003000001', deployment='02a003000002', uid='02a003000003',
        )

    def test_expired_reservation_is_persisted_before_ssh_and_reused_after_interruption(self):
        state = Mock()
        journal = self.root / 'gateway-reservation.json'
        receipts = (self.root / 'server-restored', self.root / 'database-restored')
        for path in receipts:
            self.write(path, b'1\n')
        original_sync = recovery._sync
        calls = []

        def reserve(*_args, stage, operation_id, **_kwargs):
            calls.append((stage, operation_id))
            if operation_id == '1' * 32:
                self.assertFalse(journal.exists())
                raise SetupError('gateway_replacement_expired')
            self.assertEqual(json.loads(journal.read_text())['operation_id'], '2' * 32)
            self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
            sync.assert_called()
            if len(calls) == 2:
                raise SetupError('setup_server_unreachable')
            return {'state': 'completed'}

        with patch.object(recovery, '_sync', wraps=original_sync) as sync, \
                patch.object(recovery, '_observe_gateway', return_value='02a003000003'), \
                patch.object(recovery, 'token_hex', return_value='2' * 32) as generate, \
                patch('gateway_replacement_access.replace_gateway', side_effect=reserve):
            with self.assertRaisesRegex(SetupError, 'setup_server_unreachable'):
                self.replace_in_recovery(state)
            self.assertEqual(self.replace_in_recovery(state), {'state': 'completed'})
            generate.assert_called_once_with(16)
            self.assertEqual(sync.call_count, 2)
        new_stage = self.root / ('gateway-' + '2' * 32)
        self.assertEqual(calls, [(self.root / 'gateway', '1' * 32), (new_stage, '2' * 32), (new_stage, '2' * 32)])
        self.assertEqual([path.read_bytes() for path in receipts], [b'1\n', b'1\n'])

    def test_gateway_reservation_only_renews_once_and_requires_a_current_session(self):
        journal = self.root / 'gateway-reservation.json'
        with patch.object(recovery, '_observe_gateway', return_value='02a003000003'), \
                patch.object(recovery, 'token_hex', return_value='2' * 32) as generate, \
                patch('gateway_replacement_access.replace_gateway') as replace:
            for code in ('setup_server_unreachable', 'gateway_replacement_identity_changed',
                         'gateway_replacement_credentials_expired', 'gateway_replacement_operation_conflict',
                         'gateway_replacement_response_invalid'):
                with self.subTest(code=code):
                    replace.side_effect = SetupError(code)
                    with self.assertRaisesRegex(SetupError, code):
                        self.replace_in_recovery(Mock())
                    self.assertFalse(journal.exists())
            replace.side_effect = SetupError('gateway_replacement_expired')
            expired_session = Mock()
            expired_session.session.side_effect = ['es', SetupError('setup_session_required')]
            with self.assertRaisesRegex(SetupError, 'setup_session_required'):
                self.replace_in_recovery(expired_session)
            self.assertFalse(journal.exists())
            generate.assert_not_called()
            replace.reset_mock()
            with self.assertRaisesRegex(SetupError, 'gateway_replacement_expired'):
                self.replace_in_recovery(Mock())
            self.assertTrue(journal.is_file())
            self.assertEqual(replace.call_count, 2)
            generate.assert_called_once_with(16)

    @staticmethod
    def installation_bundle():
        bundle_bytes = io.BytesIO()
        with tarfile.open(fileobj=bundle_bytes, mode='w:gz') as package:
            content = b'{"schema":1,"version":"0.50.0","architectures":["arm64"]}'
            member = tarfile.TarInfo('modulinkr-installation.json')
            member.size = len(content)
            package.addfile(member, io.BytesIO(content))
        return bundle_bytes.getvalue()

    def test_verified_baseline_uses_complete_tls_choice_and_standard_postgres(self):
        package = self.installation_bundle()
        with patch.object(baseline, 'remote_program', return_value=b'program') as build:
            run = Mock(return_value=b'{"api":"https://server.test:8444/api/v1"}')
            expected = {'server_version': '0.50.0', 'mode': 'native', 'host': 'server.test',
                        'extensions': {'modulinkr': {}}}
            install = baseline.temporary_server_installer(package, 'native', 'server.test', 'https://gateway.test:443',
                                                          source=expected)
            install(run)
            configuration = build.call_args.args[1]
            self.assertEqual(configuration['gateway_origin'], 'https://gateway.test')
            self.assertEqual(baseline.setup_tls.choice(configuration['server_certificate'], 'server.test'),
                             configuration['server_certificate'])
            self.assertEqual(run.call_args.args[1], b'program')
            with self.assertRaisesRegex(SetupError, 'server_backup_version_mismatch'):
                baseline.temporary_server_installer(package, 'native', 'server.test', 'https://gateway.test:443',
                                                    source={**expected, 'host': 'other.test'})
            run.assert_called_once()

    def test_incompatible_bundle_leaves_empty_target_available_for_compatible_copy(self):
        incompatible, compatible = self.root / 'incompatible.tar.gz', self.root / 'compatible.tar.gz'
        self.write(incompatible, b'previous version')
        self.write(compatible, b'matching version')
        bundle = self.installation_bundle()
        for mode in ('native', 'compose'):
            with self.subTest(mode=mode):
                fingerprint = 'a' * 64
                host = 'server.test'
                remote = Mock(fingerprint='SHA256:' + 'b' * 43)
                run = Mock(return_value=b'{"api":"https://server.test:8444/api/v1"}')

                @contextmanager
                def connect():
                    yield run

                remote.connect.side_effect = connect
                reserved_snapshot = None
                snapshots = {
                    sha256(incompatible.read_bytes()).hexdigest(): ('c' * 64, '0.49.0'),
                    sha256(compatible.read_bytes()).hexdigest(): ('d' * 64, '0.50.0'),
                }

                def request(_run, action, _transfer, **data):
                    nonlocal reserved_snapshot
                    if action == 'runtime':
                        return {'mode': None, 'runner_available': True, 'prepared_snapshot': reserved_snapshot,
                                'equipment_snapshot': reserved_snapshot}
                    if action == 'write':
                        return {'offset': data['offset'] + len(base64.b64decode(data['block']))}
                    if action == 'inspect':
                        snapshot, version = snapshots[data['sha256']]
                        return dict(mode=mode, host=host, source_fingerprint=fingerprint,
                                    snapshot_id=snapshot, server_version=version)
                    if action == 'prepare-target':
                        reserved_snapshot, _ = snapshots[data['sha256']]
                        return {'snapshot_id': reserved_snapshot, 'equipment_state': 'suspended'}
                    if action == 'restore':
                        return {'snapshot_id': reserved_snapshot, 'equipment_state': 'suspended'}
                    return {}

                def prepare_install(source):
                    return baseline.temporary_server_installer(bundle, mode, host, 'https://gateway.test', source=source)

                inspected = Mock()
                bundle_material = Mock(return_value=bundle)
                options = dict(prepare_install=prepare_install, bundle=bundle_material, on_inspected=inspected)
                with (patch.object(transport, '_request', side_effect=request),
                      patch.object(baseline, 'remote_program', return_value=b'program'),
                      patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / f'identity-{mode}.json')})):
                    with self.assertRaisesRegex(SetupError, 'server_backup_version_mismatch'):
                        transport.restore_server(remote, mode, incompatible, fingerprint, host, **options)
                    self.assertIsNone(reserved_snapshot)
                    inspected.assert_not_called()
                    run.assert_not_called()

                    result = transport.restore_server(remote, mode, compatible, fingerprint, host, **options)
                    self.assertEqual(reserved_snapshot, 'd' * 64)
                    self.assertEqual(result['snapshot_id'], reserved_snapshot)
                    inspected.assert_called_once_with(reserved_snapshot, suspended=True)
                    run.assert_called_once()

    def test_baseline_material_survives_until_remote_preparation_is_acknowledged(self):
        source = {'snapshot_id': 'a' * 64, 'target_fingerprint': 'SHA256:' + 'b' * 43}
        with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}):
            with baseline._workspace(source, 'compose', 'server.test', 'https://gateway.test') as (first, seed, _):
                self.assertEqual(len(seed), 32)
                self.assertEqual((first / 'seed').stat().st_mode & 0o777, 0o600)
            with baseline._workspace(source, 'compose', 'server.test', 'https://gateway.test') as (second, used, discard):
                self.assertEqual((first, seed), (second, used))
            discard()
            self.assertFalse(second.exists())

    def test_operation_identity_is_scoped_to_manifests_and_verified_destination(self):
        gateway, server = 'a' * 64, 'b' * 64
        destination = dict(hostname='Server.Test', mode='native', ssh_fingerprint='SHA256:' + 'a' * 43,
                           backup_fingerprint='c' * 64)
        original = recovery.operation_id(gateway, server, **destination)
        self.assertRegex(original, r'^[0-9a-f]{32}$')
        equivalent = {**destination, 'hostname': 'server.test'}
        self.assertEqual(recovery.operation_id(gateway, server, **equivalent), original)
        for changes in ({'hostname': 'other.test'}, {'mode': 'compose'},
                        {'ssh_fingerprint': 'SHA256:' + 'b' * 43}, {'backup_fingerprint': 'd' * 64}):
            with self.subTest(changes=changes):
                self.assertNotEqual(recovery.operation_id(gateway, server, **{**destination, **changes}), original)
        self.assertNotEqual(recovery.operation_id('e' * 64, server, **destination), original)
        self.assertNotEqual(recovery.operation_id(gateway, 'e' * 64, **destination), original)
        self.assertNotEqual(recovery.operation_id(gateway, None, **destination), original)

    def test_transfer_rejects_hardlink_and_mismatched_summary_before_restore(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'archive')
        remote = Mock()
        fake_run = Mock()
        remote.connect.return_value = contextmanager(lambda: (yield fake_run))()
        os.link(source, self.root / 'alias')
        with self.assertRaisesRegex(SetupError, 'backup_request_invalid'):
            transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test')
        remote.connect.assert_not_called()
        (self.root / 'alias').unlink()

        def request(run, action, _transfer, **data):
            if action == 'runtime':
                return {'mode': 'compose', 'runner_available': True}
            if action == 'write':
                return {'offset': len(b'archive')}
            if action == 'inspect':
                self.assertEqual(data['sha256'], sha256(b'archive').hexdigest())
                return {'mode': 'compose', 'host': 'other.test', 'source_fingerprint': 'a' * 64,
                        'snapshot_id': 'b' * 64}
            self.assertIn(action, ('start', 'cleanup'))
            return {}

        with patch.object(transport, '_request', side_effect=request):
            with self.assertRaisesRegex(SetupError, 'backup_server_destination_mismatch'):
                transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test')

    def test_previous_address_requires_a_confirmed_destination_before_local_preparation(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'archive')
        snapshot, fingerprint = 'b' * 64, 'a' * 64
        checks = dict(postgresql=True, keycloak=True, api=True, mqtt=True)
        for mode in ('native', 'compose'):
            current = {'mode': mode, 'runner_available': True}
            old = dict(mode=mode, host='old.test', source_fingerprint=fingerprint, snapshot_id=snapshot)
            confirmed = {**old, 'target_host': 'current.test'}
            cases = (
                (current, confirmed, True),
                (current, {**old, 'host': 'current.test'}, True),
                (current, old, False),
                (current, {**old, 'target_host': 'other.test'}, False),
                (current, {**confirmed, 'source_fingerprint': 'c' * 64}, False),
                (current, {**confirmed, 'host': None}, False),
                ({**current, 'mode': None}, confirmed, False),
                ({**current, 'equipment_snapshot': snapshot, 'prepared_snapshot': snapshot}, confirmed, False),
            )
            for facts, summary, allowed in cases:
                remote, prepare, checkpoint = Mock(), Mock(), Mock()
                remote.connect.return_value = contextmanager(lambda: (yield Mock()))()
                actions = []

                def request(_run, action, _transfer, **data):
                    actions.append(action)
                    if action in ('inspect', 'restore'):
                        self.assertEqual(data['host'], 'current.test')
                        self.assertEqual(data['fingerprint'], fingerprint)
                    return {'runtime': facts, 'write': {'offset': 7}, 'inspect': summary,
                            'restore': {**summary, 'checks': checks}}.get(action, {})

                with self.subTest(facts=facts, summary=summary), patch.object(transport, '_request', side_effect=request), \
                        patch.object(transport, 'activate_recovered_backup_access') as activate:
                    options = dict(prepare_install=prepare, bundle=Mock(), operation_id='d' * 32,
                                   on_inspected=checkpoint)
                    if allowed:
                        result = transport.restore_server(remote, mode, source, fingerprint, 'current.test', **options)
                        self.assertEqual(result['host'], summary['host'])
                        checkpoint.assert_called_once_with(snapshot, suspended=False)
                        activate.assert_called_once_with(remote, 'current.test')
                    else:
                        with self.assertRaisesRegex(SetupError, 'backup_server_destination_mismatch'):
                            transport.restore_server(remote, mode, source, fingerprint, 'current.test', **options)
                        checkpoint.assert_not_called()
                        activate.assert_not_called()
                        self.assertNotIn('restore', actions)
                    self.assertEqual(actions[-1], 'cleanup')
                    prepare.assert_not_called()

    def test_prepared_target_retries_installation_and_resumes_interrupted_restore(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'archive')
        remote = Mock()
        remote.fingerprint = 'SHA256:' + 'a' * 43
        remote.connect.return_value = contextmanager(lambda: (yield Mock()))()
        actions = []
        discard = Mock()
        installer = Mock(return_value=discard)
        prepare_install = Mock(return_value=installer)

        def request(_run, action, _transfer, **data):
            actions.append(action)
            if action == 'runtime':
                return {'mode': 'compose', 'runner_available': True,
                        'prepared_snapshot': 'b' * 64, 'baseline_ready': None, 'equipment_snapshot': 'b' * 64}
            if action == 'write':
                return {'offset': len(b'archive')}
            if action == 'inspect':
                return {'mode': 'compose', 'host': 'server.test', 'source_fingerprint': 'a' * 64,
                        'snapshot_id': 'b' * 64}
            if action == 'prepare-target':
                return {'snapshot_id': 'b' * 64, 'equipment_state': 'suspended'}
            if action == 'restore' and actions.count('restore') == 1:
                raise SetupError('server_backup_transaction_pending')
            if action == 'restore':
                return {'checks': {'postgresql': True}, 'equipment_state': 'suspended'}
            return {}

        with patch.object(transport, '_request', side_effect=request):
            result = transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test',
                                              prepare_install=prepare_install)
        self.assertTrue(result['checks']['postgresql'])
        self.assertEqual(result['equipment_state'], 'suspended')
        self.assertEqual(actions, ['runtime', 'start', 'write', 'inspect', 'prepare-target', 'baseline-ready',
                                   'restore', 'resume', 'restore', 'cleanup'])
        installer.assert_called_once()
        self.assertEqual(prepare_install.call_args.args[0]['target_fingerprint'], remote.fingerprint)
        discard.assert_called_once()

    def test_empty_destination_requires_suspension_before_running_the_installer(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'archive')
        remote = Mock()
        remote.connect.return_value = contextmanager(lambda: (yield Mock()))()
        installer = Mock()
        prepare_install = Mock(return_value=installer)
        snapshot = {'mode': 'compose', 'host': 'server.test', 'source_fingerprint': 'a' * 64, 'snapshot_id': 'b' * 64}
        response = {
            'runtime': {'mode': None, 'runner_available': True},
            'write': {'offset': len(b'archive')},
            'inspect': snapshot,
            'prepare-target': snapshot,
        }
        with patch.object(transport, '_request', side_effect=lambda _, action, *_args, **_kw: response.get(action, {})) as request:
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test',
                                         prepare_install=prepare_install, bundle=Mock())
        installer.assert_not_called()
        self.assertNotIn('restore', [call.args[1] for call in request.call_args_list])

    def test_equipment_status_requires_the_same_snapshot_after_a_lost_reply(self):
        remote = Mock()
        remote.connect.side_effect = lambda: contextmanager(lambda: (yield Mock()))()
        reply = {'equipment_state': 'gateway_reenrolled', 'mode': 'compose', 'snapshot_id': 'b' * 64}
        with patch.object(transport, '_request', return_value=reply) as request:
            transport.require_equipment_recovery(remote, 'compose', 'b' * 64)
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                transport.require_equipment_recovery(remote, 'compose', 'c' * 64)
        self.assertEqual([call.args[1] for call in request.call_args_list], ['equipment-status', 'equipment-status'])

    def test_retry_accepts_a_verified_resume_only_for_the_same_snapshot(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'snapshot')
        checks = dict(postgresql=True, keycloak=True, api=True, mqtt=True)
        summary = {'mode': 'compose', 'host': 'server.test', 'source_fingerprint': 'a' * 64,
                   'snapshot_id': 'b' * 64}
        for proof, repeated in (
                ({'restored_snapshot': 'b' * 64, 'checks': checks}, False),
                ({'restored_snapshot': 'c' * 64, 'checks': checks}, True),
                ({'restored_snapshot': 'b' * 64, 'checks': {**checks, 'mqtt': False}}, True),
                ({}, True)):
            with self.subTest(proof=proof):
                remote = Mock()
                remote.connect.return_value = contextmanager(lambda: (yield Mock()))()
                actions = []

                def request(_run, action, _transfer, **_data):
                    actions.append(action)
                    if action == 'runtime':
                        return {'mode': 'compose', 'runner_available': True}
                    if action == 'write':
                        return {'offset': len(b'snapshot')}
                    if action == 'inspect':
                        return summary
                    if action == 'resume':
                        return {'state': 'recovered', **proof}
                    if action == 'restore':
                        if actions.count('restore') == 1:
                            raise SetupError('server_backup_transaction_pending')
                        return {**summary, 'checks': checks}
                    return {}

                with patch.object(transport, '_request', side_effect=request):
                    result = transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test')
                self.assertEqual(result, {**summary, 'checks': checks})
                self.assertEqual(actions.count('restore'), 2 if repeated else 1)
                self.assertEqual(actions[-1], 'cleanup')

    def test_server_restore_operation_is_saved_before_contact_and_reused_after_a_cut(self):
        operation = 'a' * 32
        path = self.root / 'server-restore-operation'
        with patch.object(recovery, 'token_hex', return_value=operation), \
                patch.object(recovery, '_sync', side_effect=OSError('directory sync interrupted')):
            with self.assertRaisesRegex(OSError, 'directory sync interrupted'):
                recovery._server_restore_operation(self.root)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with patch.object(recovery, 'token_hex') as new_id:
            self.assertEqual(recovery._server_restore_operation(self.root), operation)
            new_id.assert_not_called()
        self.write(path, b'invalid')
        with self.assertRaisesRegex(SetupError, 'backup_request_invalid'):
            recovery._server_restore_operation(self.root)

    def test_setup_reenrollment_always_uses_the_committed_server_operation(self):
        self.prepare_gateway_database()
        operation, server_operation, snapshot = '1' * 32, '2' * 32, 'b' * 64
        deployment, uid = '02a003000001', '02a003000002'
        directory = self.root / ('recovery-' + operation)
        directory.mkdir(mode=0o700)
        self.write(directory / 'server-restored', (snapshot + '\n').encode())
        self.write(directory / 'database-restored', b'1\n')
        operation_file = directory / 'server-restore-operation'
        self.write(operation_file, (server_operation + '\n').encode())
        origin = 'https://gateway.test'
        remote = Mock()
        remote.connect.side_effect = lambda: contextmanager(lambda: (yield Mock()))()
        state = Mock(directory=self.root)
        state.session.return_value = 'es'
        receipt = dict(restored_operation_id='3' * 32, snapshot_id=snapshot, mode='compose', data_restored=True,
                       checks=dict(postgresql=True, keycloak=True, api=True, mqtt=True), equipment_state='suspended')
        arguments = dict(remote=remote, mode='compose', origin=origin, state=state, token='owner',
                         gateway_stage=self.private, gateway_metadata=dict(gateway_uid=deployment,
                                                                         deployment_id=deployment),
                         server_stage=self.private, server_host='server.test', fingerprint='a' * 64,
                         operation=operation, activate_identity=Mock(), equipment_action='reenroll')
        profile = {**self.endpoints, 'identity_path': self.root / 'profile.json'}
        with self.destination(), \
                patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}), \
                patch.object(recovery, '_observe_gateway', return_value=uid) as observe, \
                patch.object(recovery, 'restore_preferences', return_value={}), \
                patch.object(recovery, 'load_radio_profile',
                             side_effect=recovery.RadioBackupError('gateway_backup_radio_key_required')) as load_radio, \
                patch.object(recovery, 'restore_radio_profile') as apply_radio, \
                patch.object(recovery, 'restore_server') as apply_server, \
                patch.object(recovery, '_merge_gateway', wraps=recovery._merge_gateway) as merge_gateway, \
                patch.object(transport, '_request', return_value=receipt) as request, \
                patch.object(recovery, '_recover_gateway', return_value=profile) as reenroll, \
                patch.object(recovery.IdentitySettings, 'load', return_value=Mock(public_origin=origin)), \
                patch.object(recovery.settingsapi, 'load_raw', return_value={}), \
                patch.object(recovery.settingsapi, '_save_settings'), patch.object(recovery, '_install'), \
                patch.object(recovery.netstatus, 'gateway_link_state', return_value={'mqtt_connected': True}), \
                patch.object(recovery.x509, 'load_pem_x509_certificate') as certificate:
            certificate.return_value.fingerprint.return_value = b'\xbb' * 32
            waiting = {**arguments, 'equipment_action': None}
            self.target_api.mkdir(mode=0o700, exist_ok=True)
            stale = self.target_api / recovery.server_endpoint.FILE
            self.write(stale, b'{}')
            with self.assertRaisesRegex(SetupError, 'backup_gateway_destination_conflict'):
                recovery.recover_installation(**waiting)
            request.assert_not_called()
            self.assertEqual(stale.read_bytes(), b'{}')
            stale.unlink()
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**waiting)
            merge_gateway.assert_not_called()
            self.assertEqual(request.call_args.args[1], 'equipment-status')
            self.assertEqual(request.call_args.kwargs['operation_id'], server_operation)
            self.assertEqual(request.call_args.kwargs['snapshot_id'], snapshot)

            trusted_receipt = {**receipt, 'restored_operation_id': server_operation}
            request.return_value = trusted_receipt
            self.assertEqual(recovery.recover_installation(**waiting), 'equipment_pending')
            merge_gateway.assert_called_once()
            load_radio.assert_not_called()
            apply_radio.assert_not_called()

            request.return_value = receipt
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments)
            reenroll.assert_not_called()
            apply_radio.assert_not_called()
            self.assertEqual(request.call_args.kwargs['operation_id'], server_operation)

            request.side_effect = (trusted_receipt,
                                   SetupError('server_backup_trust_recovery_required'))
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments)
            load_radio.assert_not_called()
            apply_radio.assert_not_called()
            reenroll.assert_called_once()
            self.assertEqual(request.call_args.args[1], 'confirm-equipment')
            self.assertEqual(request.call_args.kwargs['operation_id'], server_operation)
            self.assertEqual(request.call_args.kwargs['snapshot_id'], snapshot)
            state.finish.assert_not_called()

            request.reset_mock(side_effect=True)
            request.return_value = {**receipt, 'restored_operation_id': server_operation}
            state.session.side_effect = ('es', 'es', SetupError('setup_session_required'))
            with self.assertRaisesRegex(SetupError, 'setup_session_required'):
                recovery.recover_installation(**arguments)
            self.assertEqual([call.args[1] for call in request.call_args_list], ['equipment-status'])

            request.reset_mock()
            state.session.side_effect = None
            observe.side_effect = (uid, uid, '02a003000003')
            with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
                recovery.recover_installation(**arguments)
            self.assertEqual([call.args[1] for call in request.call_args_list], ['equipment-status'])
            observe.side_effect = None

            operation_file.unlink()
            request.reset_mock()
            with self.assertRaisesRegex(SetupError, 'backup_request_invalid'):
                recovery.recover_installation(**arguments)
            self.assertFalse(operation_file.exists())
            request.assert_not_called()
            apply_server.assert_not_called()

    def test_setup_resumes_the_confirmed_gateway_without_repeating_equipment_confirmation(self):
        self.prepare_gateway_database()
        operation, server_operation, snapshot = '1' * 32, '2' * 32, 'b' * 64
        deployment, uid = '02a003000001', '02a003000002'
        directory = self.root / ('recovery-' + operation)
        directory.mkdir(mode=0o700)
        self.write(directory / 'server-restored', (snapshot + '\n').encode())
        self.write(directory / 'database-restored', b'1\n')
        self.write(directory / 'server-restore-operation', (server_operation + '\n').encode())
        state = SetupState(self.root)
        token = state.redeem(state.issue(), 'es')
        published = self.root / 'identity.json'
        profile = {**self.endpoints, 'identity_path': self.root / 'profile.json'}
        origin = 'https://gateway.test'
        identity = recovery.IdentitySettings(issuer='https://server.test/realms/modulinkr',
                                             client_id='gateway-' + deployment, client_secret='synthetic', public_origin=origin)
        receipt = dict(restored_operation_id=server_operation, snapshot_id=snapshot, mode='compose', data_restored=True,
                       checks=dict(postgresql=True, keycloak=True, api=True, mqtt=True), equipment_state='gateway_reenrolled',
                       deployment_id=deployment, device_uid=uid, api_fingerprint='c' * 64, mqtt_fingerprint='d' * 64)
        activate = Mock()
        restore_job = '6' * 32
        arguments = dict(remote=Mock(), mode='compose', origin=origin, state=state, token=token,
                         gateway_stage=self.private, gateway_metadata=dict(gateway_uid=deployment, deployment_id=deployment),
                         server_stage=self.private, server_host='server.test', fingerprint='a' * 64,
                         operation=operation, activate_identity=activate, restore_job_id=restore_job)
        with self.destination(), \
                patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(published)}), \
                patch.object(recovery, '_observe_gateway', return_value=uid), \
                patch.object(recovery, 'restore_preferences', return_value={}), \
                patch.object(recovery, '_recover_gateway', return_value=profile) as reenroll, \
                patch.object(recovery.IdentitySettings, 'load', return_value=identity), \
                patch.object(recovery.settingsapi, 'load_raw', return_value={}), \
                patch.object(recovery.settingsapi, '_save_settings'), \
                patch.object(recovery.netstatus, 'gateway_link_state', return_value={'mqtt_connected': True}), \
                patch.object(recovery, 'require_equipment_recovery') as remote_status, \
                patch.object(recovery, 'confirm_equipment') as confirm, \
                patch.object(recovery, 'activate_recovered_backup_access') as backup_access, \
                patch.object(recovery.x509, 'load_pem_x509_certificate') as certificate:
            certificate.side_effect = lambda content: Mock(fingerprint=lambda _: (
                bytes.fromhex(receipt['api_fingerprint'] if content == b'api/client.pem' else receipt['mqtt_fingerprint'])))
            recovery._install(profile, directory / 'credentials-promoting.json')

            remote_status.return_value = {**receipt, 'equipment_state': 'suspended'}
            self.assertEqual(recovery.recover_installation(**arguments), 'equipment_pending')
            reenroll.assert_not_called()

            remote_status.return_value = {**receipt, 'device_uid': '02a003000003'}
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments)
            reenroll.assert_not_called()
            self.assertFalse(published.exists())

            remote_status.side_effect = (receipt, {**receipt, 'api_fingerprint': 'e' * 64})
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments)
            self.assertFalse(published.exists())
            self.assertFalse(state.completed())

            activated = {**receipt, 'registry_state': 'activated'}
            for first, last, error in (
                    (activated, receipt, 'server_backup_trust_recovery_required'),
                    (receipt, activated, 'gateway_recovery_profile_invalid'),
                    (activated, activated, 'gateway_recovery_profile_invalid')):
                with self.subTest(first=first.get('registry_state'), last=last.get('registry_state')):
                    remote_status.side_effect = (first, last)
                    with self.assertRaisesRegex(SetupError, error):
                        recovery.recover_installation(**arguments)
                    remote_status.side_effect = (receipt,)
                    self.assertEqual(recovery.recover_installation(**arguments), 'equipment_pending')
                    backup_access.assert_not_called()
                    activate.assert_not_called()
                    self.assertFalse(published.exists())
                    self.assertFalse(state.completed())
                    (directory / 'equipment-registry-intent.json').unlink()

            remote_status.side_effect = None
            remote_status.return_value = receipt
            self.assertIsNone(recovery.recover_installation(**arguments))
            self.assertTrue(published.is_file())
            self.assertTrue(state.completed())
            self.assertTrue(state.restore_completed(restore_job, sha256(published.read_bytes()).hexdigest()))
            self.assertEqual(remote_status.call_args.kwargs['operation_id'], server_operation)
            confirm.assert_not_called()
            backup_access.assert_called_once()
            activate.assert_called_once_with(identity)

    def test_setup_registry_intent_survives_gateway_confirmation_and_requires_a_persisted_activation(self):
        operation, server_operation, snapshot = '1' * 32, '2' * 32, 'b' * 64
        deployment, uid = '02a003000001', '02a003000002'
        directory = self.root / ('recovery-' + operation)
        directory.mkdir(mode=0o700)
        self.write(directory / 'server-restored', (snapshot + '\n').encode())
        self.write(directory / 'database-restored', b'1\n')
        self.write(directory / 'server-restore-operation', (server_operation + '\n').encode())
        intent = directory / 'equipment-registry-intent.json'
        published = self.root / 'identity.json'
        database = self.root / 'gateway.db'
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        state = SetupState(self.root)
        token = state.redeem(state.issue(), 'es')
        profile = {**self.endpoints, 'identity_path': self.root / 'profile.json'}
        origin = 'https://gateway.test'
        identity = recovery.IdentitySettings(issuer='https://server.test/realms/modulinkr',
                                             client_id='gateway-' + deployment, client_secret='synthetic', public_origin=origin)
        receipt = dict(restored_operation_id=server_operation, snapshot_id=snapshot, mode='compose', data_restored=True,
                       checks=dict(postgresql=True, keycloak=True, api=True, mqtt=True), equipment_state='gateway_reenrolled',
                       deployment_id=deployment, device_uid=uid, api_fingerprint='c' * 64, mqtt_fingerprint='d' * 64)
        expected_scope = dict(snapshot_id=snapshot, deployment_id=deployment, operation_id=server_operation, gateway_uid=uid)
        events = []
        publish = Mock()
        remote = Mock()
        restore_job = '6' * 32
        verify_registry = Mock(side_effect=lambda *_: events.append('verify'))
        activate_registry = Mock()
        arguments = dict(remote=remote, mode='compose', origin=origin, state=state, token=token,
                         gateway_stage=self.private, gateway_metadata=dict(gateway_uid=deployment, deployment_id=deployment),
                         server_stage=self.private, server_host='server.test', fingerprint='a' * 64, operation=operation,
                         activate_identity=publish, restore_job_id=restore_job,
                         verify_registry=verify_registry, activate_registry=activate_registry)

        def candidate_gateway(*_args, **_kwargs):
            self.assertEqual(json.loads(intent.read_bytes()), expected_scope)
            self.assertEqual(intent.stat().st_mode & 0o777, 0o600)
            events.append('credentials')
            return profile

        with self.destination(), \
                patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(published)}), \
                patch.object(recovery, '_observe_gateway', return_value=uid), \
                patch.object(recovery, 'restore_preferences', return_value={}), \
                patch.object(recovery, '_recover_gateway', side_effect=candidate_gateway), \
                patch.object(recovery.IdentitySettings, 'load', return_value=identity), \
                patch.object(recovery.settingsapi, 'load_raw', return_value={}), \
                patch.object(recovery.settingsapi, '_save_settings'), \
                patch.object(recovery.netstatus, 'DB_PATH', str(database)), \
                patch.object(recovery.netstatus, 'gateway_link_state', return_value={'mqtt_connected': True}), \
                patch.object(recovery, 'require_equipment_recovery') as remote_status, \
                patch.object(recovery, 'confirm_equipment') as confirm, \
                patch.object(recovery, 'activate_recovered_backup_access') as backup_access, \
                patch.object(recovery.x509, 'load_pem_x509_certificate') as certificate:
            certificate.side_effect = lambda content: Mock(fingerprint=lambda _: (
                bytes.fromhex(receipt['api_fingerprint'] if content == b'api/client.pem' else receipt['mqtt_fingerprint'])))
            remote_status.return_value = {**receipt, 'equipment_state': 'suspended'}
            verify_registry.side_effect = SetupError('server_backup_trust_recovery_required')
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments, equipment_action='verify_registry')
            self.assertFalse(intent.exists())
            self.assertFalse(self.target_api.exists())
            confirm.assert_not_called()

            def confirm_then_interrupt(*_args, **_kwargs):
                self.assertEqual(events, ['verify', 'credentials'])
                self.assertTrue((self.target_api / 'client.pem').is_file())
                events.append('confirm')
                remote_status.return_value = receipt
                raise InterruptedError('lost confirmation response')

            verify_registry.side_effect = lambda *_: events.append('verify')
            confirm.side_effect = confirm_then_interrupt
            with self.assertRaisesRegex(InterruptedError, 'lost confirmation response'):
                recovery.recover_installation(**arguments, equipment_action='verify_registry')
            confirm.assert_called_once_with(remote, 'compose', snapshot, deployment, uid, 'c' * 64, 'd' * 64,
                                               operation_id=server_operation)
            activate_registry.assert_not_called()
            self.assertFalse(published.exists())
            self.assertFalse(state.completed())

            self.assertEqual(recovery.recover_installation(**arguments), 'equipment_pending')
            self.assertEqual(events, ['verify', 'credentials', 'confirm'])
            self.assertFalse(published.exists())
            self.assertFalse(state.completed())

            self.write(intent, json.dumps({**expected_scope, 'snapshot_id': 'a' * 64}).encode())
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments)
            self.write(intent, json.dumps(expected_scope).encode())

            def activate_without_receipt(*_args):
                events.append('activate')
                self.assertFalse(published.exists())
                self.assertFalse(state.completed())
                return {'state': 'activated'}

            activate_registry.side_effect = activate_without_receipt
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                recovery.recover_installation(**arguments, equipment_action='verify_registry')
            verify_registry.assert_called_with(snapshot, deployment, server_operation)
            activate_registry.assert_called_once_with(snapshot, deployment, server_operation, uid)
            confirm.assert_called_once()
            backup_access.assert_not_called()
            publish.assert_not_called()
            self.assertFalse(state.completed())

            remote_status.return_value = {**receipt, 'registry_state': 'activated', 'registry_radio': None}
            with self.assertRaisesRegex(SetupError, 'gateway_recovery_profile_invalid'):
                recovery.recover_installation(**arguments, equipment_action='verify_registry')
            self.assertFalse(published.exists())
            self.assertFalse(state.completed())
            backup_access.assert_not_called()
            publish.assert_not_called()
            remote_status.return_value = receipt

            with patch.object(recovery, '_publish_identity', side_effect=InterruptedError('fallback before publish')):
                with self.assertRaisesRegex(InterruptedError, 'fallback before publish'):
                    recovery.recover_installation(**arguments, equipment_action='reenroll')
            confirm.assert_called_once()
            activate_registry.assert_called_once()
            self.assertEqual(verify_registry.call_count, 3)
            self.assertFalse(state.completed())

            registry_radio = {'previous_gateway_uid': deployment, 'radio_generation': 1, 'radio_profile_sha256': 'e' * 64,
                              'anchor_operation': '9' * 32, 'gateway_uid_is_new': True}
            remote_status.return_value = {**receipt, 'registry_state': 'activated', 'registry_radio': registry_radio}
            with patch.object(recovery, '_restore_protected_registry_radio') as handoff:
                self.assertIsNone(recovery.recover_installation(**arguments))
            handoff.assert_called_once()
            self.assertEqual(handoff.call_args.args, (registry_radio,))
            self.assertEqual(handoff.call_args.kwargs['restore_job_id'], restore_job)
            self.assertEqual(handoff.call_args.kwargs['archive_uid'], deployment)
            self.assertEqual(events, ['verify', 'credentials', 'confirm', 'verify', 'credentials', 'activate',
                                      'credentials', 'credentials', 'credentials'])
            activate_registry.assert_called_once()
            self.assertTrue(state.restore_completed(restore_job, sha256(published.read_bytes()).hexdigest()))
            self.assertEqual(backup_access.call_count, 2)
            publish.assert_called_once_with(identity)

    def test_protected_radio_only_applies_matching_profile_with_a_persisted_transmission_gate(self):
        previous, uid = '02a003000001', '02a003000002'
        deployment, anchor, job = '02a003000003', 'a' * 32, 'b' * 32
        profile = LoRaProfile({**RADIO_DEFAULTS, 'security_enabled': True}, 'c' * 32)
        commitment = radio_profile_commitment(profile)
        radio = dict(previous_gateway_uid=previous, radio_generation=2, radio_profile_sha256=commitment,
                     anchor_operation=anchor, gateway_uid_is_new=True)
        database = self.root / 'gateway.db'
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        manager = recovery.RadioRecovery(database)
        expected = recovery.RestoreIntent(job, anchor, deployment, uid, previous, expected_generation=2,
                                          profile_sha256=commitment)
        args = dict(gateway_stage=self.private, archive_uid=previous, recovery_key=None,
                    database=database, remote=Mock(), mode='native', deployment=deployment, uid=uid,
                    restore_job_id=job, validate=Mock())

        def verify_gate(*_args, **_kwargs):
            self.assertEqual(manager.restore_intent(), expected)
            self.assertFalse(manager.operational_key_ready(buffer.conn, uid, bytes.fromhex(profile.key)))

        with patch.object(recovery, 'load_radio_profile', return_value=profile) as load, \
                patch.object(recovery, 'restore_radio_profile', side_effect=verify_gate) as restore, \
                patch.object(recovery, 'reserve_for_restore') as reserve:
            for record, changes, error in (
                (radio, {'archive_uid': '02a003000009'}, 'gateway_recovery_profile_invalid'),
                ({**radio, 'radio_profile_sha256': 'd' * 64}, {}, 'gateway_recovery_profile_invalid'),
                ({**radio, 'radio_generation': 0}, {}, 'gateway_recovery_profile_invalid'),
                ({**radio, 'gateway_uid_is_new': False}, {}, 'gateway_backup_radio_nonce_continuity_required'),
            ):
                with self.subTest(error=error, changes=changes):
                    with self.assertRaisesRegex(SetupError, f'^{error}$'):
                        recovery._restore_protected_registry_radio(record, **{**args, **changes})
                    restore.assert_not_called()
                    self.assertIsNone(manager.restore_intent())
            reserve.assert_not_called()
            load.return_value = None
            with self.assertRaisesRegex(SetupError, 'gateway_recovery_profile_invalid'):
                recovery._restore_protected_registry_radio(radio, **args)
            restore.assert_not_called()

            load.return_value = profile
            recovery._restore_protected_registry_radio(radio, **args)
            restore.assert_called_once_with(profile, database=database, previous_uid=previous, device_uid=uid)
            manager.mark_restore_started(expected)
            recovery._restore_protected_registry_radio(radio, **{**args, 'restore_job_id': 'f' * 32})
            self.assertTrue(manager.restore_intent().started)
            self.assertEqual(manager.restore_intent().job_id, 'f' * 32)
            restore.assert_called_once()

    def test_same_gateway_total_loss_reuses_its_key_only_with_a_durable_new_session_range(self):
        uid, deployment, anchor = '02a003000002', '02a003000001', 'a' * 32
        profile = LoRaProfile({**RADIO_DEFAULTS, 'security_enabled': True}, 'c' * 32)
        radio = dict(previous_gateway_uid=uid, radio_generation=0, radio_profile_sha256=radio_profile_commitment(profile),
                     anchor_operation=anchor, gateway_uid_is_new=False)
        database = self.root / 'gateway.db'
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        ledger = recovery.RadioSessionLedger(database)
        remote = Mock()
        options = dict(gateway_stage=self.private, archive_uid=uid, recovery_key=None, database=database,
                       remote=remote, mode='native', deployment=deployment, uid=uid, restore_job_id='b' * 32,
                       validate=Mock())
        old_floor = 4096

        def reserve(_remote, _mode, _deployment, _uid, request):
            self.assertEqual((_remote, _mode, _deployment, _uid), (remote, 'native', deployment, uid))
            return dict(deployment_id=deployment, device_uid=uid, installation_id=request['installation_id'],
                        request_id=request['request_id'], first_boot=old_floor + 1, last_boot=old_floor + 256)

        def apply(*_args, **_kwargs):
            self.assertTrue(ledger.has_reservation(uid))
            self.assertFalse(ledger.session_in_reservation(uid, old_floor))
            self.assertTrue(ledger.session_in_reservation(uid, old_floor + 1))
            self.assertEqual(ledger.claim(uid).boot, old_floor + 1)
            self.assertIsNone(recovery.RadioRecovery(database).restore_intent())

        with patch.object(recovery, 'load_radio_profile', return_value=profile), \
                patch.object(recovery, 'restore_radio_profile', side_effect=apply) as restore, \
                patch('gateway_radio_session_runtime.reserve_restored_gateway_sessions') as request:
            with self.assertRaisesRegex(SetupError, 'gateway_recovery_profile_invalid'):
                recovery._restore_protected_registry_radio({**radio, 'radio_profile_sha256': 'd' * 64}, **options)
            request.assert_not_called()
            request.side_effect = SetupError('gateway_radio_sessions_continuity_required')
            with self.assertRaisesRegex(SetupError, 'gateway_radio_sessions_continuity_required'):
                recovery._restore_protected_registry_radio(radio, **options)
            self.assertFalse(ledger.has_reservation(uid))
            with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
                ledger.claim(uid)
            restore.assert_not_called()
            original_request = request.call_args.args[-1]

            request.side_effect = reserve
            recovery._restore_protected_registry_radio(radio, **options)
            self.assertEqual(request.call_args.args[-1], original_request)
            restore.assert_called_once_with(profile, database=database, previous_uid=uid, device_uid=uid,
                                             radio_sessions_reserved=True)
            self.assertIsNone(recovery.RadioRecovery(database).restore_intent())

    def test_recovery_selects_the_origin_before_contacting_the_server(self):
        uid = '02a003000001'
        boot = 'https://192.0.2.10:8443'
        dns = 'https://gateway.test:8443'
        state = Mock(directory=self.root)
        arguments = dict(remote=Mock(), mode='native', origin=boot, state=state, token='owner',
                         gateway_stage=self.private, server_host='server.test', fingerprint='a' * 64,
                         operation='1' * 32, activate_identity=Mock())
        scope = dict(gateway_uid=uid, deployment_id=uid)
        with self.setup_viewer() as live, \
                patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}), \
                patch.object(recovery, '_observe_gateway', return_value=uid), \
                patch.object(recovery, 'restore_preferences', return_value={}), \
                patch.object(recovery, '_check_merge'), patch.object(recovery, 'bundle_material'), \
                patch.object(recovery, 'temporary_server_installer', side_effect=SetupError('installer_called')) as install, \
                patch.object(recovery, 'restore_server', side_effect=lambda *a, **kw: kw['prepare_install']({})) as restore, \
                patch.object(recovery, '_existing_gateway_target', side_effect=SetupError('target_called')) as target:
            for value in (None, 'https://192.0.2.2:8443', 'http://gateway.test:8443', 'https://gateway.test',
                          'https://gateway.test:8443/path', 'https://gateway.test:8443?invalid'):
                with self.subTest(invalid=value), self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
                    recovery.recover_installation(**arguments, gateway_metadata=dict(scope, public_origin=value),
                                                  server_stage=self.private)
            restore.assert_not_called()
            for metadata, expected in ((scope, boot), (dict(scope, public_origin=dns), dns)):
                with self.subTest(origin=expected):
                    with self.assertRaisesRegex(SetupError, 'target_called'):
                        recovery.recover_installation(**arguments, gateway_metadata=metadata, server_stage=None)
                    self.assertEqual(target.call_args.kwargs['origin'], expected)
                    with self.assertRaisesRegex(SetupError, 'installer_called'):
                        recovery.recover_installation(**arguments, gateway_metadata=metadata, server_stage=self.private)
                    self.assertEqual(install.call_args.args[3], expected)
            (live / 'mode').write_text('organization')
            target.reset_mock()
            with self.assertRaisesRegex(SetupError, 'setup_gateway_certificate_unavailable'):
                recovery.recover_installation(**arguments, gateway_metadata=dict(scope, public_origin=dns),
                                              server_stage=None)
            target.assert_not_called()
            self.assertEqual((live / 'mode').read_text(), 'organization')

    def test_gateway_only_recovery_rechecks_the_session_and_uid_before_rotating_backup_access(self):
        self.prepare_gateway_database()
        operation = '1' * 32
        previous, uid = '02a003000001', '02a003000002'
        directory = self.root / ('recovery-' + operation)
        directory.mkdir(mode=0o700)
        self.write(directory / 'database-restored', b'1\n')
        origin = 'https://gateway.test'
        state = Mock(directory=self.root)
        state.session.return_value = 'es'
        arguments = dict(remote=Mock(), mode='native', origin='https://192.0.2.10', state=state, token='owner',
                         gateway_stage=self.private, gateway_metadata=dict(gateway_uid=previous,
                                                                         deployment_id=previous, public_origin=origin),
                         server_stage=None, server_host='server.test', fingerprint=None, operation=operation,
                         activate_identity=Mock())
        profile = {**self.endpoints, 'identity_path': self.root / 'profile.json', 'operation_id': '2' * 32}
        restored_identity = recovery.IdentitySettings(issuer='https://server.test/realms/modulinkr',
                                                     client_id='gateway-' + previous,
                                                     client_secret='synthetic', public_origin=origin)
        with self.setup_viewer() as live, \
                patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json')}), \
                patch.object(recovery, '_observe_gateway', return_value=uid) as observe, \
                patch.object(recovery, 'restore_preferences', return_value={}), \
                patch.object(recovery, 'load_radio_profile') as from_backup, patch.object(recovery, 'check_radio_restore') as check_radio, \
                patch.object(recovery, 'restore_radio_profile') as restore_radio, \
                patch.object(recovery, '_existing_gateway_target', return_value=(profile['operation_id'], previous)), \
                patch.object(recovery, '_recover_gateway', return_value=profile) as recover_gateway, \
                patch.object(recovery.IdentitySettings, 'load', return_value=restored_identity), \
                patch.object(recovery.settingsapi, 'load_raw', return_value={}), \
                patch.object(recovery.settingsapi, '_save_settings'), patch.object(recovery, '_install'), \
                patch.object(recovery.netstatus, 'gateway_link_state', return_value={'mqtt_connected': True}), \
                patch('scheduled_server_backup.prepare_replacement_material', return_value=None) as material, \
                patch('scheduled_server_backup.replace_access') as replace_access, \
                patch.object(recovery.RadioRecovery, 'remember_restore') as remember:
            from_backup.return_value = Mock(key='01' * 16)
            for error in ('setup_artifact_unavailable', 'setup_backup_access_failed'):
                with self.subTest(error=error):
                    material.side_effect = SetupError(error)
                    with self.assertRaisesRegex(SetupError, error):
                        recovery.recover_installation(**arguments)
                    restore_radio.assert_not_called()
                    recover_gateway.assert_not_called()
                    replace_access.assert_not_called()

            material.side_effect = None
            state.session.side_effect = ('es', 'es', SetupError('setup_session_required'))
            with self.assertRaisesRegex(SetupError, 'setup_session_required'):
                recovery.recover_installation(**arguments)
            replace_access.assert_not_called()

            state.session.side_effect = None
            observe.side_effect = (uid, uid, '02a003000003')
            with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
                recovery.recover_installation(**arguments)
            replace_access.assert_not_called()
            state.finish.assert_not_called()
            remember.assert_not_called()

            observe.side_effect = None
            restore_job_id = 'c' * 32
            with patch.object(recovery.IdentitySettings, 'load', return_value=Mock(public_origin=arguments['origin'])):
                with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
                    recovery.recover_installation(**arguments, restore_job_id=restore_job_id)
            replace_access.assert_not_called()
            certificate = live / viewer.CERTIFICATE
            previous_certificate = certificate.read_bytes()
            state.finish.side_effect = SetupError('setup_session_required')
            with self.assertRaisesRegex(SetupError, 'setup_session_required'):
                recovery.recover_installation(**arguments, restore_job_id=restore_job_id)
            self.assertFalse((self.root / 'identity.json').exists())
            self.assertEqual(certificate.read_bytes(), previous_certificate)
            arguments['activate_identity'].assert_not_called()
            state.finish.reset_mock(side_effect=True)
            remember.reset_mock()
            self.assertIsNone(recovery.recover_installation(**arguments, restore_job_id=restore_job_id))
            self.assertEqual(recover_gateway.call_args.kwargs['origin'], origin)
            published = json.loads((self.root / 'identity.json').read_text())
            self.assertEqual(published['public_origin'], origin)
            restored_certificate = certificate.read_bytes()
            self.assertTrue(viewer.certificate_alias(certificate, 'alias.local', 'gateway.test'))
            for name in ('192.0.2.10', '192.0.2.20', '127.0.0.1', 'gateway.test'):
                viewer.validate_material(name, 'local', restored_certificate, (live / viewer.PRIVATE_KEY).read_bytes())
            with patch.dict(os.environ, {'MODULINKR_SETUP_ORIGIN': arguments['origin'], 'MODULINKR_MANAGEMENT_IPV4': ''}):
                self.assertIn(arguments['origin'], management_origins(published['public_origin']))
            remember.assert_called_once_with(recovery.RestoreIntent(restore_job_id, profile['operation_id'],
                                                                     previous, uid, previous))
            state.finish.assert_called_once()

            remember.reset_mock()
            from_backup.reset_mock()
            restore_radio.reset_mock()
            active_profile = Mock()
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'same-identity.json')}), \
                    patch.object(recovery, 'read_radio_profile', return_value=active_profile), \
                    patch.object(recovery, '_existing_gateway_target', return_value=(profile['operation_id'], uid)):
                self.assertIsNone(recovery.recover_installation(**arguments, restore_job_id='d' * 32))
            self.assertEqual(certificate.read_bytes(), restored_certificate)
            remember.assert_not_called()
            from_backup.assert_not_called()
            restore_radio.assert_called_once_with(active_profile, database=Path(recovery.netstatus.DB_PATH),
                                                  previous_uid=uid, device_uid=uid)

            restore_radio.reset_mock()
            recover_gateway.reset_mock()
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'stale-identity.json')}), \
                    patch.object(recovery, '_existing_gateway_target', return_value=(profile['operation_id'],
                                                                                     '02a003000003')):
                with self.assertRaisesRegex(SetupError, 'gateway_backup_radio_profile_invalid'):
                    recovery.recover_installation(**arguments, restore_job_id='e' * 32)
            remember.assert_not_called()
            from_backup.assert_not_called()
            restore_radio.assert_not_called()
            recover_gateway.assert_not_called()

            from_backup.return_value = Mock(key='')
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'no-radio-key.json')}):
                self.assertIsNone(recovery.recover_installation(**arguments, restore_job_id='f' * 32))
            remember.assert_not_called()
            from_backup.return_value = None
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'no-radio-profile.json')}):
                self.assertIsNone(recovery.recover_installation(**arguments, restore_job_id='9' * 32))
            remember.assert_not_called()

            old_profile = from_backup.return_value = Mock(key='01' * 16)
            restore_radio.reset_mock()
            recover_gateway.reset_mock()
            continuity_error = recovery.RadioBackupError('gateway_backup_radio_nonce_continuity_required')
            restored_gateway = {**arguments, 'gateway_metadata': dict(arguments['gateway_metadata'], gateway_uid=uid)}
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.root / 'new-sd.json')}), \
                    patch.object(recovery, '_existing_gateway_target', return_value=(profile['operation_id'], uid)), \
                    patch.object(recovery, 'reserve_for_restore') as reserve:
                reserve.side_effect = SetupError('gateway_radio_sessions_continuity_required')
                check_radio.side_effect = continuity_error
                with self.assertRaisesRegex(SetupError, 'gateway_radio_sessions_continuity_required'):
                    recovery.recover_installation(**restored_gateway, restore_job_id='8' * 32)
                restore_radio.assert_not_called()
                recover_gateway.assert_not_called()
                reserve.reset_mock()
                reserve.side_effect = lambda *args, validate, **kwargs: validate()
                check_radio.side_effect = [continuity_error, None]
                self.assertIsNone(recovery.recover_installation(**restored_gateway, restore_job_id='8' * 32))
            self.assertEqual(reserve.call_args.kwargs['operation'], profile['operation_id'])
            self.assertEqual(reserve.call_args.kwargs['gateway'], uid)
            restore_radio.assert_called_once_with(old_profile, database=Path(recovery.netstatus.DB_PATH),
                                                  previous_uid=uid, device_uid=uid, radio_sessions_reserved=True)
            remember.assert_not_called()

    def test_named_restore_never_reuses_another_operations_resume_proof(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'snapshot')
        checks = dict(postgresql=True, keycloak=True, api=True, mqtt=True)
        operation = '1' * 32
        summary = {'mode': 'compose', 'host': 'server.test', 'source_fingerprint': 'a' * 64,
                   'snapshot_id': 'b' * 64}

        for resumed_operation, return_valid in ((operation, True), ('2' * 32, True), (None, False)):
            with self.subTest(resumed_operation=resumed_operation):
                remote = Mock()
                remote.connect.return_value = contextmanager(lambda: (yield Mock()))()
                restores = []

                def request(_run, action, _transfer, **data):
                    if action == 'runtime':
                        return {'mode': 'compose', 'runner_available': True}
                    if action == 'write':
                        return {'offset': len(b'snapshot')}
                    if action == 'inspect':
                        return summary
                    if action == 'resume':
                        self.assertEqual(data['operation_id'], operation)
                        return {'state': 'recovered', 'restored_snapshot': summary['snapshot_id'],
                                'restored_operation_id': resumed_operation, 'checks': checks}
                    if action == 'restore':
                        restores.append(data['operation_id'])
                        if len(restores) == 1:
                            raise SetupError('server_backup_transaction_pending')
                        result_checks = checks if return_valid else {**checks, 'mqtt': False}
                        return {**summary, 'checks': result_checks}
                    return {}

                with patch.object(transport, '_request', side_effect=request):
                    kwargs = {'operation_id': operation}
                    if return_valid:
                        result = transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test', **kwargs)
                        self.assertEqual(result, {**summary, 'checks': checks})
                    else:
                        with self.assertRaisesRegex(SetupError, 'backup_server_destination_mismatch'):
                            transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test', **kwargs)
                self.assertEqual(restores, [operation] if resumed_operation == operation else [operation, operation])

    def test_equipment_reentry_requires_the_original_committed_receipt(self):
        operation, snapshot = '1' * 32, 'b' * 64
        remote = Mock()
        remote.connect.side_effect = lambda: contextmanager(lambda: (yield Mock()))()
        receipt = dict(restored_operation_id=operation, snapshot_id=snapshot, mode='compose', data_restored=True,
                       checks=dict(postgresql=True, keycloak=True, api=True, mqtt=True), equipment_state='suspended')
        with patch.object(transport, '_request', return_value=receipt) as request:
            self.assertEqual(transport.require_equipment_recovery(remote, 'compose', snapshot, operation_id=operation),
                             receipt)
            self.assertEqual(request.call_args.kwargs, {
                'timeout': 30, 'operation_id': operation, 'snapshot_id': snapshot, 'mode': 'compose',
            })
            for wrong in ({'restored_operation_id': '2' * 32}, {'data_restored': False},
                          {'checks': {**receipt['checks'], 'mqtt': False}}):
                with self.subTest(wrong=wrong):
                    request.return_value = {**receipt, **wrong}
                    with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                        transport.require_equipment_recovery(remote, 'compose', snapshot, operation_id=operation,
                                                             allow_unconfirmed=True)
            request.side_effect = SetupError('server_backup_trust_recovery_required')
            self.assertIsNone(transport.require_equipment_recovery(remote, 'compose', snapshot, operation_id=operation,
                                                                 allow_unconfirmed=True))
            with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                transport.require_equipment_recovery(remote, 'compose', snapshot, operation_id=operation)

    def test_installed_server_without_runner_provisions_before_capture(self):
        content = b'snapshot'
        run = Mock()
        remote = Mock()
        remote.connect.return_value = contextmanager(lambda: (yield run))()
        actions = []

        def request(_run, action, _transfer, **data):
            actions.append(action)
            if action == 'runtime':
                return {'mode': 'compose', 'runner_available': False}
            if action == 'capture':
                self.assertEqual(actions, ['runtime', 'provision', 'capture'])
                return {'size': len(content), 'sha256': sha256(content).hexdigest()}
            if action == 'read':
                return {'block': 'c25hcHNob3Q='}
            return {}

        def provision(_run, material):
            self.assertIs(_run, run)
            self.assertEqual(material, b'signed material')
            actions.append('provision')

        with (patch.object(transport, '_request', side_effect=request),
              patch.object(transport, 'bundle_material', return_value=b'signed material') as bundle,
              patch.object(transport, 'provision_runner', side_effect=provision)):
            files, metadata = transport.capture_server(remote, 'compose', self.root)
        bundle.assert_called_once_with()
        self.assertEqual(files[transport.SERVER_MEMBER].read_bytes(), content)
        self.assertEqual(metadata['size'], len(content))
        self.assertEqual(actions[-1], 'cleanup')

    def test_installed_server_without_runner_provisions_before_restore(self):
        source = self.root / 'server.tar.gz'
        self.write(source, b'snapshot')
        run = Mock()
        remote = Mock()
        remote.connect.return_value = contextmanager(lambda: (yield run))()
        actions = []

        def request(_run, action, _transfer, **data):
            actions.append(action)
            if action == 'runtime':
                return {'mode': 'compose', 'runner_available': False}
            if action == 'write':
                return {'offset': len(b'snapshot')}
            if action == 'inspect':
                return {'mode': 'compose', 'host': 'server.test', 'source_fingerprint': 'a' * 64,
                        'snapshot_id': 'b' * 64}
            if action == 'restore':
                return {'checks': {'postgresql': True}}
            return {}

        prepare_install = Mock()
        bundle = Mock(return_value=b'signed material')
        with (patch.object(transport, '_request', side_effect=request),
              patch.object(transport, 'provision_runner') as provision):
            result = transport.restore_server(remote, 'compose', source, 'a' * 64, 'server.test',
                                              prepare_install=prepare_install, bundle=bundle)
        self.assertTrue(result['checks']['postgresql'])
        bundle.assert_called_once_with()
        provision.assert_called_once_with(run, b'signed material')
        prepare_install.assert_not_called()
        self.assertEqual(actions, ['runtime', 'start', 'write', 'inspect', 'restore', 'cleanup'])

    def test_provision_preserves_established_runner_and_rejects_an_unexpected_path(self):
        directory = self.root / 'opt' / 'modulinkr' / 'server-backup'
        destination = directory / 'backup_restore.py'
        module = b'print("fixture runner")\n'
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode='w:gz') as bundle:
            member = tarfile.TarInfo('deploy/server/backup_restore.py')
            member.size = len(module)
            bundle.addfile(member, io.BytesIO(module))

        def provision():
            run = Mock()
            transport.provision_runner(run, archive.getvalue())
            program = run.call_args.args[1].decode().replace("'/opt/modulinkr/server-backup'", repr(str(directory)))
            program = program.replace('info.st_uid != 0', 'info.st_uid != os.geteuid()')
            return subprocess.run([sys.executable, '-I', '-B', '-c', program], capture_output=True, check=False)

        self.assertEqual(provision().returncode, 0)
        self.assertEqual(destination.read_bytes(), module)
        original_inode = destination.stat().st_ino
        self.assertEqual(provision().returncode, 0)
        self.assertEqual(destination.stat().st_ino, original_inode)
        destination.unlink()
        outsider = self.root / 'unrelated'
        self.write(outsider, b'unchanged')
        destination.symlink_to(outsider)
        rejected = provision()
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(b'backup_server_runner_unavailable', rejected.stderr)
        self.assertTrue(destination.is_symlink())
        self.assertEqual(outsider.read_bytes(), b'unchanged')

    def test_remote_cleanup_preserves_a_locked_transfer(self):
        transfer = '1' * 32
        storage = self.root / 'backup-runtime' / 'transport'
        storage.parent.mkdir(mode=0o700)
        storage.mkdir(mode=0o700)
        directory = storage / transfer
        directory.mkdir(mode=0o700)
        self.write(directory / 'snapshot.tar.gz', b'protected')
        self.write(directory / 'lock', b'')
        script = transport.REMOTE.replace("Path('/var/lib/modulinkr-backup/transport')", f'Path({str(storage)!r})')
        script = script.replace('info.st_uid != 0', 'info.st_uid != os.geteuid()')
        code = f"payload = {{'action': 'cleanup', 'transfer': '{transfer}'}}\n" + script
        with (directory / 'lock').open('rb') as locked:
            fcntl.flock(locked, fcntl.LOCK_EX)
            still_running = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, check=False)
            self.assertEqual(still_running.stderr.strip(), b'backup_transfer_busy')
            self.assertEqual((directory / 'snapshot.tar.gz').read_bytes(), b'protected')
        subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, check=True)
        self.assertFalse(directory.exists())


if __name__ == '__main__':
    unittest.main()
