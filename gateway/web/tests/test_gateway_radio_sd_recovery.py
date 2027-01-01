"""Comprueba la continuidad de radio entre dos discos del mismo Gateway."""

import asyncio
import base64
from collections import Counter
from contextlib import closing, nullcontext, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import RLock
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from api import admin
from api.gateway_replacement import activate_replacement
from api.identities import gateway_uid_for_deployment
import backup_radio_profile as radio_profile
from backup_store import BackupStore
from buffer import GatewayBuffer
from cloud_client import CloudError
import gateway_recovery_api as recovery_api
import gateway_recovery_exchange as exchange
import gateway_recovery_link as radio_recovery
import gateway_replacement_access as replacement_access
from gateway_radio_session_runtime import _adopt
from gateway_radio_sessions import RadioSessionLedger, RadioSessionUnavailable
import identity
import protocol
import setup_backup_restore as setup_restore
from setup_state import SetupError, SetupState
# El soporte de PostgreSQL del Servidor añade rutas de pruebas que también contienen test_operational_events.
with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[3] / 'server/api/tests'), *sys.path]):
    from test_gateway_recovery_enrollments import GatewayRecoveryTransitionFixture


class GatewayRadioSdRecoveryTests(GatewayRecoveryTransitionFixture, unittest.TestCase):
    def test_same_uid_renews_a_clean_sd_after_offline_restarts_without_reusing_a_nonce(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        old = directory / 'old'
        old.mkdir()
        replacement = directory / 'replacement'
        replacement.mkdir()
        first_database = old / 'gateway.db'
        clean_database = replacement / 'gateway.db'
        node_key = b'\x48' * 16
        beacon = protocol.build_beacon(1, 1, 4, key=node_key, sec_ts=1)
        with closing(sqlite3.connect(first_database)) as old_db, closing(sqlite3.connect(clean_database)) as new_db, \
                patch.object(identity, 'host_uid', return_value=self.deployment):
            legacy = identity.WireIdentity(old_db)
            legacy_frame = protocol.identity_frame(beacon, legacy, node_key)
            ledger = RadioSessionLedger(first_database)
            request = ledger.prepare_request(self.deployment)
            grant = self.client.post('/api/v1/devices/gateway-radio-sessions/reserve', headers=self.gateway, json=request)
            self.assertEqual(grant.status_code, 200, grant.text)
            initial = grant.json()
            _adopt(ledger, initial, request, self.deployment, self.deployment)

            first = protocol.identity_frame(beacon, legacy, node_key)
            self.assertEqual(legacy.boot, initial['first_boot'])
            wire = identity.WireIdentity(old_db)
            second = protocol.identity_frame(beacon, wire, node_key)
            self.assertEqual(wire.boot, initial['first_boot'] + 1)

            fresh = identity.WireIdentity(new_db)
            clean_ledger = RadioSessionLedger(clean_database)
            request = clean_ledger.prepare_request(self.deployment, restore=True, restoration_id='d' * 32)
            with self.assertRaises(RadioSessionUnavailable):
                protocol.identity_frame(beacon, fresh, node_key)

            body = {**request, 'mode': 'restore', 'deployment_id': self.deployment, 'device_uid': self.deployment}
            result = StringIO()
            with patch.object(admin.Settings, 'from_environment', return_value=self.settings), \
                    patch.object(admin.sys, 'stdin', SimpleNamespace(buffer=BytesIO(json.dumps(body).encode()))), \
                    redirect_stdout(result):
                self.assertEqual(admin.main(['reserve-gateway-radio-sessions']), 0)
            restored = json.loads(result.getvalue())
            _adopt(clean_ledger, restored, request, self.deployment, self.deployment)
            self.assertEqual(restored['first_boot'], initial['last_boot'] + 1)

            self.assertTrue(fresh.refresh_reservation())
            third = protocol.identity_frame(beacon, fresh, node_key)
            self.assertEqual(fresh.boot, restored['first_boot'])
            nonce = [frame[35:48] for frame in (legacy_frame, first, second, third)]
            self.assertEqual(len(set(nonce)), 4)
            for frame in (legacy_frame, first, second, third):
                self.assertEqual(protocol.parse_frame(frame, node_key)['device_uid'], self.deployment)


class GatewayRadioTransitionSdTests(GatewayRecoveryTransitionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.original = self.disk('original')
        self.clean = self.disk('clean')
        self.store = BackupStore(self.directory / 'backups')
        self.previous_key = b'\x48' * 16
        self.authority_key = bytes.fromhex(self.authority())
        self.assertEqual(self.enroll().status_code, 200)
        self.headers_after_replacement, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        manager = radio_recovery.RadioRecovery(self.original)
        with closing(sqlite3.connect(self.original)) as conn, patch.object(identity, 'host_uid', return_value=self.target):
            sender = identity.WireIdentity(conn)
            ledger = RadioSessionLedger(self.original)
            request = ledger.prepare_request(self.target)
            grant = self.client.post('/api/v1/devices/gateway-radio-sessions/reserve',
                                     headers=self.headers_after_replacement, json=request)
            self.assertEqual(grant.status_code, 200, grant.text)
            self.original_grant = grant.json()
            _adopt(ledger, self.original_grant, request, self.deployment, self.target)
            invite = self.invite(self.headers_after_replacement)
            self.assertEqual(invite.status_code, 200, invite.text)
            self.radio_key = manager.stage(base64.b64decode(invite.json()['invitation']), self.authority_key,
                                           self.previous_key, deployment=self.deployment, gateway=self.target)
            self.assertTrue(manager.operational_key_ready(conn, self.target, self.radio_key))
            self.original_frame = self.beacon(sender)
        settings = {**radio_profile.DEFAULTS, 'security_enabled': True}
        self.profiles = {self.original: radio_profile.LoRaProfile(settings, self.radio_key.hex()),
                         self.clean: radio_profile.LoRaProfile(dict(radio_profile.DEFAULTS))}
        self.events = []
        self.enterContext(patch.object(radio_profile, '_current_profile',
                          side_effect=lambda database, *_: self.profiles[Path(database)]))
        self.enterContext(patch.object(radio_profile, '_native_restore', side_effect=self.apply_profile))
        self.enterContext(patch.object(radio_profile, 'is_compose', return_value=False))

    def commit_generation(self):
        ticket = self.transition(self.headers_after_replacement, radio_key=self.radio_key.hex())
        self.assertEqual(ticket.status_code, 200, ticket.text)
        self.assertEqual(ticket.json()['generation'], 1)

    def disk(self, name):
        path = self.directory / name / 'gateway.db'
        path.parent.mkdir(mode=0o700)
        GatewayBuffer(path).close()
        return path

    def beacon(self, sender):
        packet = protocol.build_beacon(1, 1, 4, key=self.radio_key, sec_ts=1)
        return protocol.identity_frame(packet, sender, self.radio_key)

    def apply_profile(self, profile, database, *, timeout):
        self.events.append(('profile', profile.key))
        self.profiles[Path(database)] = profile

    def backup(self, *, encrypted):
        passphrase = b'local SD test' if encrypted else None
        record = self.store.create_gateway('0.50.3', passphrase, database=self.original,
                                           preferences=self.directory / 'preferences.json',
                                           deployment_id=self.deployment, gateway_uid=self.target)
        self.assertIs(record['encrypted'], encrypted)
        archive, _ = self.store.download(record['backup_id'])
        with self.store.receive('setup:test') as (upload, output):
            output.write(archive.read_bytes())
        self.store.inspect('setup:test', upload, 'gateway', passphrase)
        stage, metadata = self.store.verified('setup:test', upload, 'gateway')
        context = radio_recovery.load_radio_recovery_backup(stage)
        public_evidence = (stage / 'gateway/radio-recovery.json').read_text()
        self.assertNotIn(self.previous_key.hex(), public_evidence)
        self.assertNotIn(self.radio_key.hex(), public_evidence)
        self.assertEqual((stage / 'gateway/radio-recovery.keys').is_file(), encrypted)
        self.assertEqual(context.invitation.operation, self.operation)
        self.assertEqual((context.previous_key, context.radio_key),
                         (self.previous_key, self.radio_key) if encrypted else (None, None))
        return stage, metadata

    def remote(self, _command, mode, action, values):
        self.assertEqual(mode, 'native')
        if action == 'profile':
            with self.registry.connection() as conn:
                return {'device_uid': gateway_uid_for_deployment(conn, self.deployment)}
        self.assertIn(action, ('inspect-gateway-radio-recovery', 'reserve-gateway-radio-sessions'))
        reply = StringIO()
        with patch.object(admin.Settings, 'from_environment', return_value=self.settings), \
                patch.object(admin.sys, 'stdin', SimpleNamespace(buffer=BytesIO(json.dumps(values).encode()))), \
                redirect_stdout(reply):
            code = admin.main([action])
        result = json.loads(reply.getvalue())
        if code:
            raise SetupError(result['error']['code'])
        self.events.append((action, result))
        return result

    def setup_disk(self, stage, metadata, *, uid, activations=None):
        directory = self.clean.parent / 'setup'
        directory.mkdir(mode=0o700)
        state = SetupState(directory)
        token = state.redeem(state.issue(), 'es')
        radio_profile._write_json(directory / 'radio-hardware.json', {'band': 'HF'})
        origin = 'https://gateway.test'
        local_identity = self.clean.parent / 'identity.json'
        settings = SimpleNamespace(issuer='https://server.test/realms/modulinkr', public_origin=origin)
        remote = SimpleNamespace(fingerprint='SHA256:' + 'A' * 43, connect=lambda: nullcontext(None))

        def rekey(_directory, operation, *, previous, deployment, uid, **_kwargs):
            self.assertEqual(deployment, self.deployment)
            self.headers_after_replacement, proof = self.prepare_target(previous, uid, operation)
            activate_replacement(self.registry, self.settings, proof)
            changes = activations(self.headers_after_replacement) if activations else []
            return {'identity_path': local_identity, 'operation_id': operation, 'node_activations': changes}

        self.enterContext(patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(local_identity),
                                                   'MODULINKR_SETUP_DIRECTORY': str(directory)}))
        self.enterContext(patch.object(setup_restore.netstatus, 'DB_PATH', self.clean))
        self.enterContext(patch.object(setup_restore.netstatus, 'gateway_link_state',
                                      return_value={'lora_link': True, 'mqtt_connected': True}))
        self.enterContext(patch.object(setup_restore, '_destination_paths', return_value=({}, {}, self.clean.parent / 'mqtt.json')))
        with patch.object(setup_restore, '_observe_gateway', return_value=uid), \
                patch.object(setup_restore, '_install'), \
                patch.object(setup_restore, '_recover_gateway', side_effect=rekey), \
                patch.object(setup_restore.IdentitySettings, 'load', return_value=settings), \
                patch.object(setup_restore.settingsapi, 'load_raw', return_value={}), \
                patch.object(setup_restore.settingsapi, '_save_settings'), \
                patch('scheduled_server_backup.prepare_replacement_material'), \
                patch('scheduled_server_backup.replace_access'), \
                patch.object(replacement_access, '_remote', side_effect=self.remote):
            setup_restore.recover_installation(remote=remote, mode='native', origin=origin, state=state, token=token,
                gateway_stage=stage, gateway_metadata=metadata, server_stage=None, server_host='server.test',
                fingerprint=None, operation='d' * 32, activate_identity=lambda _: None,
                recovery_key=self.radio_key.hex(), restore_job_id='e' * 32)
        self.assertTrue(state.completed())

    def sign_in(self, *, operator=True):
        def request(method, path, *, body=None, bearer=None, timeout=None):
            headers = dict(self.headers_after_replacement)
            if bearer:
                headers['authorization'] = 'Bearer ' + bearer
            response = self.client.request(method, '/api/v1/' + path, headers=headers,
                                           **({'json': body} if body is not None else {}))
            if not response.is_success:
                raise CloudError(response.json()['error']['code'], response.status_code)
            return response.json()

        settings = SimpleNamespace(deployment_id=self.deployment)
        session = SimpleNamespace(access={'canManage': operator}, lock=RLock(),
                                  adapter=SimpleNamespace(tokens={'access_token': 'operator-token'}))
        manager = Mock(find=Mock(return_value=session), require_async=AsyncMock(return_value=session), is_current=Mock(return_value=True),
                       run_identity=AsyncMock(side_effect=asyncio.to_thread))
        with patch.object(recovery_api.cloud_runtime, 'settings', return_value=settings), \
                patch.object(recovery_api.cloud_runtime, 'gateway_uid', return_value=self.target), \
                patch.object(recovery_api.cloud_runtime, 'connection_id', return_value='local'), \
                patch.object(recovery_api.cloud_runtime, 'lease', return_value=nullcontext(SimpleNamespace(request=request))):
            identity_manager = lambda: manager
            resumer = recovery_api.RestoreInvitationResume(identity_manager)
            asyncio.run(resumer.signed_in(identity_manager, manager, 'session'))
        return manager

    def test_encrypted_restore_keeps_b_for_operation_and_a_for_recovery_after_admin_sign_in(self):
        self.commit_generation()
        self.profiles[self.clean] = self.profiles[self.original]
        self.setup_disk(*self.backup(encrypted=True), uid=self.target)
        events = [name for name, _ in self.events]
        self.assertLess(events.index('inspect-gateway-radio-recovery'), events.index('profile'))
        self.assertLess(events.index('reserve-gateway-radio-sessions'), events.index('profile'))
        report = dict(self.events)['inspect-gateway-radio-recovery']
        self.assertEqual(report['committed_radio_key_sha256'], sha256(self.radio_key).hexdigest())
        now = [int(time())]
        manager = radio_recovery.RadioRecovery(self.clean, clock=lambda: now[0])
        intent = manager.restore_intent()
        self.assertTrue(intent.resume_only)
        self.assertEqual((intent.gateway, intent.operation_id, intent.previous_gateway),
                         (self.target, self.operation, self.deployment))
        self.assertEqual(self.profiles[self.clean].key, self.radio_key.hex())

        with closing(sqlite3.connect(self.clean)) as conn, patch.object(identity, 'host_uid', return_value=self.target):
            sender = identity.WireIdentity(conn)
            self.assertTrue(manager.operational_key_ready(conn, self.target, self.radio_key))
            packet = self.beacon(sender)
            self.assertGreater(sender.boot, self.original_grant['last_boot'])
            self.assertNotEqual(packet[35:48], self.original_frame[35:48])
            self.assertNotIn('error', protocol.parse_frame(packet, self.radio_key))
            self.assertIn('error', protocol.parse_frame(packet, self.previous_key))
            self.assertIsNone(manager.next_transmission(conn, self.target, self.radio_key))
            self.sign_in(operator=False).run_identity.assert_not_called()
            self.assertIsNone(manager.next_transmission(conn, self.target, self.radio_key))
            self.sign_in().run_identity.assert_awaited_once()
            now[0] = int(time())
            nonces = {self.original_frame[35:48], packet[35:48]}
            for expected, other in ((self.radio_key, self.previous_key), (self.previous_key, self.radio_key)):
                invitation = manager.next_transmission(conn, self.target, self.radio_key)
                self.assertEqual(invitation.operation, self.operation)
                self.assertEqual(invitation.phase, exchange.Phase.INVITATION)
                self.assertEqual(invitation.key, expected)
                recovery = exchange.build_downlink(sender, 1, 2, 4, invitation.phase, invitation.operation,
                                                  invitation.body, invitation.key, now[0])
                self.assertNotIn('error', protocol.parse_frame(recovery, expected))
                self.assertIn('error', protocol.parse_frame(recovery, other))
                nonces.add(recovery[35:48])
                manager.note_sent(conn, invitation)
                now[0] += radio_recovery.INVITE_INTERVAL
            self.assertEqual(len(nonces), 4)
        self.assertEqual(self.profiles[self.clean].key, self.radio_key.hex())

    def test_encrypted_restore_from_a_keeps_the_radio_paused_until_it_resumes_b(self):
        self.commit_generation()
        self.profiles[self.original] = radio_profile.LoRaProfile(self.profiles[self.original].values,
                                                                  self.previous_key.hex())
        self.setup_disk(*self.backup(encrypted=True), uid=self.target)
        manager = radio_recovery.RadioRecovery(self.clean)
        self.assertEqual(self.profiles[self.clean].key, self.previous_key.hex())
        with closing(sqlite3.connect(self.clean)) as conn, patch.object(identity, 'host_uid', return_value=self.target):
            identity.WireIdentity(conn)
            self.assertFalse(manager.operational_key_ready(conn, self.target, self.previous_key))
            self.assertIsNone(manager.next_transmission(conn, self.target, self.previous_key))
        self.sign_in()
        self.assertEqual(self.profiles[self.clean].key, self.radio_key.hex())
        self.assertEqual(manager.restore_intent().operation_id, self.operation)

    def test_plain_restore_keeps_the_operation_without_the_previous_key(self):
        self.commit_generation()
        self.assert_plain_restore_without_rearming()

    def test_plain_restore_before_first_ticket_cannot_generate_another_key(self):
        self.assert_plain_restore_without_rearming()
        report = dict(self.events)['inspect-gateway-radio-recovery']
        self.assertIsNone(report['committed_radio_key_sha256'])

    def assert_plain_restore_without_rearming(self):
        self.setup_disk(*self.backup(encrypted=False), uid=self.target)
        manager = radio_recovery.RadioRecovery(self.clean)
        intent = manager.restore_intent()
        self.assertTrue(intent.resume_only)
        self.assertEqual(intent.operation_id, self.operation)
        with closing(sqlite3.connect(self.clean)) as conn, patch.object(identity, 'host_uid', return_value=self.target):
            identity.WireIdentity(conn)
        with patch.object(radio_recovery.RadioRecovery, 'stage', autospec=True,
                          side_effect=radio_recovery.RadioRecovery.stage) as stage:
            self.sign_in()
        stage.assert_called_once()
        self.assertIs(stage.call_args.kwargs['resume_only'], True)
        self.assertEqual(manager.restore_intent().operation_id, self.operation)
        self.assertEqual(self.profiles[self.clean].key, self.radio_key.hex())
        with closing(sqlite3.connect(self.clean)) as conn:
            self.assertTrue(manager.operational_key_ready(conn, self.target, self.radio_key))
            self.assertIsNone(manager.next_transmission(conn, self.target, self.radio_key))

    def test_plain_restore_rejects_a_when_the_server_has_committed_b(self):
        self.commit_generation()
        self.profiles[self.original] = radio_profile.LoRaProfile(self.profiles[self.original].values,
                                                                  self.previous_key.hex())
        with self.assertRaisesRegex(SetupError, 'gateway_recovery_profile_invalid'):
            self.setup_disk(*self.backup(encrypted=False), uid=self.target)
        self.assertNotIn('profile', [name for name, _ in self.events])
        self.assertIsNone(radio_recovery.RadioRecovery(self.clean).restore_intent())

    @unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),
                         'PostgreSQL temporal no configurado')
    def test_restoring_an_older_disk_on_another_gateway_keeps_the_server_deactivation(self):
        from test_postgres_queries import PostgresAdapter, PostgresProcess, identity_ingest

        self.commit_generation()
        node, device, tag = 8, '102030405061', '0011223344556677'
        catalog = dict(schema_version='4.0', deployment_id=self.deployment, node_id=node, device_uid=device,
                       catalog_tag=tag, boot_id=1, name='Sensor', reads=[dict(id='temp', name='Temperatura', unit='C', scale=1)])
        sample = dict(identity_verified=True, origin_id=node, device_uid=device, boot_id=1, catalog_tag=tag,
                      seq=1, ts=1700000000, reads=[24.5], schema_version=4, frame_type=1, hop_src=node, ttl=1)
        with closing(GatewayBuffer(self.original)) as source:
            with source.conn as conn:
                self.assertTrue(identity.observe(conn, node, device, 1))
            self.assertTrue(source.catalog_upsert(node, catalog))
            self.assertTrue(source.accept(sample, -50, 8))
        stage, metadata = self.backup(encrypted=True)
        database = PostgresProcess()
        self.addCleanup(database.close)
        identity_ingest.register(database, node, catalog, Counter())
        database.query('SET SESSION AUTHORIZATION postgres')
        database.execute_script((Path(__file__).resolve().parents[3] / 'server/api/database_role.sql').read_text())
        database.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        adapter = PostgresAdapter(database)
        with patch.object(self.database, 'connection', side_effect=adapter.connection), \
                patch.object(self.management, 'actor', return_value={'user': {'id': 'operator'}}):
            receipt = self.client.put(f'/api/v1/node-configurations/{node}/activation',
                headers={**self.headers_after_replacement, 'authorization': 'Bearer operator-token'},
                json=dict(operation_id='f' * 32, device_uid=device, active=False))
        self.assertEqual(receipt.status_code, 200, receipt.text)

        def activations(headers):
            with patch.object(self.database, 'connection', side_effect=adapter.connection):
                result = self.client.get('/api/v1/node-configurations/activations', headers=headers)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json(), dict(deployment_id=self.deployment, changes=[receipt.json()]))
            return result.json()['changes']

        self.setup_disk(stage, metadata, uid='102030405068', activations=activations)
        self.assertEqual(adapter.active, 0)
        with closing(GatewayBuffer(self.clean)) as restored:
            self.assertTrue(identity.inactive_device(restored.conn, device))
            self.assertFalse(identity.observe(restored.conn, node, device, 2))
            self.assertIsNone(restored.catalog_get(node))
            self.assertIsNone(restored.accept(dict(sample, seq=2, ts=receipt.json()['changed_at'] + 1), -50, 8))
            self.assertEqual(restored.pending_publish(), 1)

    def test_different_gateway_does_not_import_the_pair_for_the_previous_operation(self):
        self.commit_generation()
        different = '102030405068'
        with patch.object(radio_recovery.RadioRecovery, 'restore_backup', autospec=True) as import_pair:
            self.setup_disk(*self.backup(encrypted=True), uid=different)
        import_pair.assert_not_called()
        intent = radio_recovery.RadioRecovery(self.clean).restore_intent()
        self.assertFalse(intent.resume_only)
        self.assertNotEqual(intent.operation_id, self.operation)
        self.assertEqual((intent.previous_gateway, intent.gateway), (self.target, different))
