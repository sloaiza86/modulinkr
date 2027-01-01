from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backup_radio_profile import DEFAULTS, LoRaProfile, radio_profile_commitment
from buffer import GatewayBuffer
from cloud_client import CloudError, CloudSettings
import equipment_registry_radio as custody
import netapi


class EquipmentRegistryRadioTest(TestCase):
    gateway = '010203040506'
    deployment = '111213141516'

    def setUp(self):
        area = self.enterContext(TemporaryDirectory())
        self.database = Path(area) / 'gateway.db'
        self.buffer = GatewayBuffer(str(self.database))
        self.addCleanup(self.buffer.close)
        self.client = TestClient(FastAPI())
        self.client.app.include_router(netapi.router)
        self.addCleanup(self.client.close)
        self.now = 1800000000
        self.old = LoRaProfile({**DEFAULTS, 'security_enabled': True, 'network_id': 7}, 'a' * 32)
        self.new = LoRaProfile({**self.old.values, 'network_id': 8}, 'b' * 32)
        self.old_digest = radio_profile_commitment(self.old)
        self.new_digest = radio_profile_commitment(self.new)
        self.registered_digest = self.old_digest
        self.body = {**self.new.values, 'security_key': self.new.key}
        self.events = []
        self.commit_fails = False
        self.reserve_fails = False
        self.enabled = True
        self.generation = 4
        self.send = Mock(side_effect=self.request)
        self.sudo = Mock(side_effect=self.set_network)
        self.current = Mock(return_value=self.old)
        self.uid = Mock(return_value=self.gateway)
        for owner, name, value in (
            (netapi, 'DB_PATH', str(self.database)), (netapi, '_sudo_stdin', self.sudo),
            (netapi, 'runtime_write_access', lambda **_: nullcontext(True)),
            (netapi, '_native_profile', self.current), (netapi, 'read_radio_profile', self.current),
            (netapi, '_current_network_profile', lambda: (self.old.service_profile(), None)),
            (custody, 'read_radio_profile', self.current),
            (custody.cloud_runtime, 'settings', lambda: CloudSettings('https://server.example', '', '',
                                                                    deployment_id=self.deployment)),
            (custody.cloud_runtime, 'gateway_uid', self.uid), (custody.cloud_runtime, 'request', self.send),
            (custody.time, 'time', lambda: self.now),
        ):
            self.enterContext(patch.object(owner, name, value))

    def request(self, method, path, *, body, **_kwargs):
        self.assertEqual((method, path), ('POST', custody.PATH))
        self.assertNotIn(self.old.key, json.dumps(body))
        self.assertNotIn(self.new.key, json.dumps(body))
        action = body['action']
        self.events.append(action)
        if action == 'status':
            if not self.enabled:
                return {'enabled': False}
            return dict(enabled=True, deployment_id=self.deployment, gateway_uid=self.gateway,
                        generation=self.generation, radio_profile_sha256=self.registered_digest)
        current = custody.pending(self.database)
        self.assertEqual(body['operation_id'], current.operation_id)
        if action == 'reserve' and self.reserve_fails or action == 'commit' and self.commit_fails:
            raise CloudError('api_unavailable')
        return dict(state='reserved' if action == 'reserve' else 'committed', deployment_id=self.deployment,
                    gateway_uid=self.gateway, operation_id=current.operation_id, radio_profile_sha256=body['radio_profile_sha256'])

    def set_network(self, _script, _stdin, *, timeout_s):
        self.events.append('write profile')
        if self.enabled:
            self.assertIsNotNone(custody.pending(self.database))
        return True, 'Network configuration updated'

    def heartbeat(self, age=0, *, ready=True):
        with self.buffer.conn:
            self.buffer.conn.execute('INSERT OR REPLACE INTO gateway_status VALUES(1,?,?,0,0)', (self.now - age, int(ready)))

    def test_wrong_band_is_rejected_before_registration_or_write(self):
        hardware = LoRaProfile({**self.old.values, 'band': 'HF', 'tx_power_dbm': 14}, self.old.key)
        with patch.object(netapi, 'read_radio_profile', return_value=hardware):
            response = self.client.post('/api/net/guardar', json={
                **self.body, 'region': 'CN470', 'frequency_hz': 490000000})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn('setup_radio_band_mismatch', response.text)
        self.assertEqual(self.events, [])
        self.assertIsNone(custody.pending(self.database))

    def test_channel_outside_region_is_rejected_before_registration_or_write(self):
        response = self.client.post('/api/net/guardar', json={
            **self.body, 'region': 'EU868', 'frequency_hz': 870000000})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.events, [])

    def test_disabled_writer_preserves_the_direct_save(self):
        self.enabled = False
        response = self.client.post('/api/net/guardar', json=self.body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.events, ['status', 'write profile'])
        self.assertIsNone(custody.pending(self.database))

    def test_worker_publishes_the_existing_profile_without_changing_the_radio(self):
        self.registered_digest = None
        netapi._resume_registry_radio(check_initial=True)
        self.assertEqual(self.events, [])
        self.heartbeat()
        self.reserve_fails = True
        netapi._resume_registry_radio(check_initial=True)
        first = custody.pending(self.database)
        self.assertTrue(first.initial)
        self.assertIsNone(first.confirmed_after)

        self.reserve_fails = False
        netapi._resume_registry_radio()
        self.assertEqual(custody.pending(self.database).operation_id, first.operation_id)
        netapi._resume_registry_radio()
        self.assertEqual(self.events, ['status', 'reserve', 'reserve'])
        self.now += 1
        self.heartbeat()
        netapi._resume_registry_radio()
        self.assertEqual(self.events, ['status', 'reserve', 'reserve', 'commit'])
        self.assertEqual(self.send.call_args.kwargs['body']['radio_profile_sha256'], self.old_digest)
        self.sudo.assert_not_called()
        self.assertIsNone(custody.pending(self.database))

        self.registered_digest = self.old_digest
        self.current.return_value = self.new
        netapi._resume_registry_radio(check_initial=True)
        self.assertEqual(self.events[-1], 'status')
        self.assertIsNone(custody.pending(self.database))

    def test_worker_does_not_publish_a_profile_during_gateway_recovery(self):
        self.registered_digest = None
        self.heartbeat()
        with patch.object(custody.RadioRecovery, 'restore_intent', return_value=object()):
            netapi._resume_registry_radio(check_initial=True)
        self.send.assert_not_called()
        self.assertIsNone(custody.pending(self.database))

    def test_worker_publishes_the_replacement_profile_only_after_confirmed_node_traffic(self):
        self.registered_digest = None
        self.current.return_value = self.new
        self.heartbeat()
        with patch.object(custody.RadioRecovery, 'restore_intent', return_value=object()), \
                patch.object(custody.RadioRecovery, 'confirmed_operational_profile', return_value=False) as proof:
            netapi._resume_registry_radio(check_initial=True)
            self.send.assert_not_called()
            self.assertIsNone(custody.pending(self.database))

            proof.return_value = True
            netapi._resume_registry_radio(check_initial=True)
            self.assertEqual(self.events, ['status', 'reserve'])
            self.assertEqual(custody.pending(self.database).radio_profile_sha256, self.new_digest)

            self.now += 1
            self.heartbeat()
            proof.return_value = False
            netapi._resume_registry_radio()
            self.assertEqual(self.events, ['status', 'reserve'])
            self.assertIsNotNone(custody.pending(self.database))

            proof.return_value = True
            netapi._resume_registry_radio()
            self.assertEqual(self.events, ['status', 'reserve', 'commit'])
            self.assertEqual(self.send.call_args.kwargs['body']['radio_profile_sha256'], self.new_digest)
            proof.assert_called_with(self.deployment, self.gateway, bytes.fromhex(self.new.key),
                                     profile_values=self.new.values)
            self.sudo.assert_not_called()

    def test_direct_save_reuses_uncertain_reservation_and_commits_only_a_fresh_matching_heartbeat(self):
        self.reserve_fails = True
        rejected = self.client.post('/api/net/guardar', json=self.body)
        self.assertEqual(rejected.status_code, 503, rejected.text)
        self.assertEqual(self.events, ['status', 'reserve'])
        reserved = custody.pending(self.database)
        self.assertIsNotNone(reserved)
        self.assertNotIn(self.new.key, json.dumps(reserved.__dict__))

        self.reserve_fails = False
        saved = self.client.post('/api/net/guardar', json=self.body)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.events, ['status', 'reserve', 'reserve', 'write profile'])
        self.assertEqual(custody.pending(self.database).operation_id, reserved.operation_id)

        self.current.return_value = self.new
        self.heartbeat()
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertNotIn('commit', self.events)
        self.now += 1
        self.heartbeat()
        self.current.return_value = self.old
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertNotIn('commit', self.events)
        self.current.return_value = self.new
        self.uid.return_value = '010203040507'
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 409)
        self.assertNotIn('commit', self.events)
        self.uid.return_value = self.gateway
        self.commit_fails = True
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 503)
        self.assertEqual(custody.pending(self.database).operation_id, reserved.operation_id)
        self.commit_fails = False
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertIsNone(custody.pending(self.database))
        self.assertEqual(self.send.call_args.kwargs['body'], dict(action='commit', operation_id=reserved.operation_id,
            radio_profile_sha256=self.new_digest, outcome='applied'))

    def test_migration_abort_commits_the_previous_live_profile_after_the_worker_observes_the_abort(self):
        created = self.client.post('/api/net/migracion', json=self.body)
        self.assertEqual(created.status_code, 200, created.text)
        change = custody.pending(self.database)
        self.assertEqual(change.migration_id, created.json()['id'])
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertEqual(self.events, ['status', 'reserve'])
        aborted = self.client.post('/api/net/migracion/cerrar', json={'abortar': True})
        self.assertEqual(aborted.status_code, 200, aborted.text)
        self.now += 1
        self.heartbeat()
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertEqual(self.events, ['status', 'reserve', 'commit'])
        self.assertEqual(self.send.call_args.kwargs['body'], dict(action='commit', operation_id=change.operation_id,
            radio_profile_sha256=self.old_digest, outcome='unchanged'))
        self.assertIsNone(custody.pending(self.database))

    def test_elapsed_migration_persists_the_profile_before_confirming_it(self):
        created = self.client.post('/api/net/migracion', json=self.body)
        self.assertEqual(created.status_code, 200, created.text)
        with self.buffer.conn:
            self.buffer.conn.execute("UPDATE net_migration SET state='cerrada' WHERE id=?", (created.json()['id'],))
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertEqual(self.events, ['status', 'reserve', 'write profile'])
        self.now += 1
        self.heartbeat()
        self.current.return_value = self.new
        self.assertEqual(self.client.get('/api/net/migracion').status_code, 200)
        self.assertEqual(self.events, ['status', 'reserve', 'write profile', 'commit'])
        self.assertEqual(self.send.call_args.kwargs['body']['radio_profile_sha256'], self.new_digest)
        self.assertIsNone(custody.pending(self.database))
