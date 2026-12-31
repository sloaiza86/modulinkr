"""Ejecuta la baja y la reactivación con SQLite, el emisor MQTT y un Servidor simulado."""
from contextlib import closing, nullcontext
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'pi-web'), str(ROOT / 'pi-service')]
import backup_snapshot
from buffer import GatewayBuffer
from cloud_client import CloudError
import identity
from mqtt_publisher import MqttPublisher
import node_backup_api as api
import setup_backup_restore as recovery
from test_user_management_api import Manager

PATH = '/api/node-backups/3/activation'
REMOTE = 'node-configurations/3/activation'
HEADERS = {'origin': 'https://gateway.test', 'x-modulinkr-csrf': 'synthetic-csrf'}
SCOPE, UID, OTHER = '001122334455', 'aabbccddeeff', '112233445566'
TAG = 'a' * 16
DISABLE = dict(device_uid=UID, operation_id='1' * 32, active=False)
ENABLE = dict(device_uid=UID, operation_id='2' * 32, active=True)
CATALOG = dict(device_uid=UID, boot_id=1, catalog_tag=TAG, reads=[dict(id='temp', unit='C')])
SAMPLE = dict(identity_verified=True, origin_id=3, device_uid=UID, boot_id=1, catalog_tag=TAG,
              seq=7, ts=1700000000, reads=[19.5], schema_version=4, frame_type=1, hop_src=3, ttl=1)


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'samples.db'
        self.enterContext(patch.object(api.netstatus, 'DB_PATH', str(self.path)))
        self.enterContext(patch.object(api.cloud_runtime, 'deployment_id', return_value=SCOPE))
        self.enterContext(patch.object(api.setup_state, 'runtime_write_access', return_value=nullcontext(True)))
        self.cloud = self.enterContext(patch.object(api.cloud_runtime, 'request'))
        self.cloud.return_value = dict(DISABLE, node_id=3, changed_at=1700000001)
        self.store = self.enterContext(closing(GatewayBuffer(str(self.path))))
        with self.store.conn as conn:
            self.assertTrue(identity.observe(conn, 255, SCOPE, 1))
            self.assertTrue(identity.observe(conn, 3, UID, 1))
        self.assertTrue(self.store.catalog_upsert(3, CATALOG))
        self.assertTrue(self.store.accept(SAMPLE, -50, 8))
        self.manager = Manager()
        self.manager.item.access = dict(canManage=True)
        app = FastAPI()
        app.include_router(api.router_for(lambda: self.manager))
        self.client = self.enterContext(TestClient(app, base_url=HEADERS['origin']))
        self.client.cookies.set('modulinkr_s', 'synthetic-session')

    def change(self, value=DISABLE, expected=200):
        result = self.client.put(PATH, headers=HEADERS, json=value)
        self.assertEqual(result.status_code, expected, result.text)
        return result.json()

    def test_require_admin_origin_csrf_and_strict_input(self):
        self.manager.item.access = dict(canManage=False, permissions=['nodes.configure'])
        self.assertEqual(self.client.get('/api/node-backups/inactive').status_code, 403)
        self.change(expected=403)
        self.assertEqual(self.client.get(PATH).status_code, 403)
        self.manager.item.access = dict(canManage=True)
        self.assertEqual(self.client.put(PATH, json=DISABLE).status_code, 403)
        for invalid in [dict(active=0), dict(active='false'), dict(operation_id='x'), dict(extra=1)]:
            self.change({**DISABLE, **invalid}, 422)
        self.change(dict(DISABLE, device_uid=OTHER), 409)
        self.cloud.assert_not_called()

    def test_deactivation_waits_for_configuration_of_that_node_only(self):
        with self.store.conn as conn:
            conn.execute("INSERT INTO config_push (origin, config, created_ts, state) VALUES (3, '{}', 100, 'committing')")
            conn.execute("INSERT INTO config_read (origin, created_ts, state) VALUES (8, 101, 'reading')")
        self.change(expected=409)
        self.cloud.assert_not_called()
        self.assertIsNone(identity.pending_activation(self.store.conn, 3))
        with self.store.conn as conn:
            conn.execute("UPDATE config_push SET state='done' WHERE origin=3")
            conn.execute("INSERT INTO config_read (origin, created_ts, state) VALUES (3, 102, 'receiving')")
        self.change(expected=409)
        self.cloud.assert_not_called()
        with self.store.conn as conn:
            conn.execute("UPDATE config_read SET state='failed' WHERE origin=3")
        self.change()
        self.cloud.assert_called_once()

    def test_deactivation_preserves_pending_and_fences_old_announcements_until_reactivated(self):
        self.store.status_update(3, 'BEACON', parent_id=255, hop_count=1)
        self.assertEqual(api.netstatus.snapshot()['state']['nodes'][0]['device_uid'], UID)
        receipt = self.change()
        self.assertEqual(api.netstatus.snapshot()['state']['nodes'], [])
        self.assertEqual(receipt, self.cloud.return_value)
        self.cloud.assert_called_once_with('PUT', REMOTE, body=DISABLE, bearer='synthetic-human-token')
        self.assertEqual(self.store.pending_publish(), 1)
        self.assertIsNone(self.store.catalog_get(3))
        self.assertEqual(api.netstatus.last_values(include_cloud=False)['nodes'], [])
        self.assertTrue(identity.operations_blocked(self.store.conn, 3))
        for origin in (3, 4):
            self.assertFalse(identity.observe(self.store.conn, origin, UID, 2))
            with self.assertRaises(ValueError):
                identity.check_assignment(self.store.conn, origin, UID)
        self.assertFalse(self.store.catalog_upsert(3, CATALOG))
        self.assertIsNone(self.store.accept(dict(SAMPLE, seq=8, ts=1700000001), -50, 8))
        self.assertEqual(self.store.pending_publish(), 1)
        self.cloud.return_value = dict(node_id=3, device_uid=None, inactive=[UID])
        self.assertEqual(self.client.get(PATH).json(), self.cloud.return_value)
        self.cloud.return_value = dict(ENABLE, node_id=3, changed_at=1700000005)
        self.change(ENABLE)
        self.assertEqual(self.change(), receipt)
        with self.store.conn as conn:
            self.assertTrue(identity.observe(conn, 3, UID, 3))
        self.assertTrue(self.store.catalog_upsert(3, dict(CATALOG, boot_id=3)))
        self.assertFalse(identity.operations_blocked(self.store.conn, 3))

    def test_new_owner_keeps_its_channels_and_old_identity_drains_after_backup(self):
        self.change()
        stage = self.root / 'stage'
        stage.mkdir()
        backup_snapshot.capture_gateway(stage, database=self.path, preferences=self.root / 'prefs', deployment_id=SCOPE)
        target = self.root / 'new.db'
        with closing(GatewayBuffer(str(target))):
            pass
        backup_snapshot.merge_gateway_database(stage, database=target, deployment_id=SCOPE)
        with closing(GatewayBuffer(str(target))) as store:
            with store.conn as conn:
                self.assertFalse(identity.observe(conn, 3, UID, 2))
                self.assertTrue(identity.observe(conn, 3, OTHER, 1))
                self.assertFalse(identity.observe(conn, 3, UID, 3))
            self.assertTrue(store.catalog_upsert(3, dict(CATALOG, device_uid=OTHER)))
            self.assertTrue(store.accept(dict(SAMPLE, device_uid=OTHER, reads=[72]), -50, 8))
            with patch.object(api.netstatus, 'DB_PATH', str(target)):
                values = api.netstatus.last_values(include_cloud=False)['nodes'][0]['channels'][0]
                self.assertEqual(values['value'], 72)
                self.assertEqual([row[1] for row in values['serie']], [72])
            publisher = MqttPublisher(store)
            with patch.object(publisher, '_publish', return_value=True) as sent:
                publisher._drain_catalogs()
                catalogs = [json.loads(c.args[1]) for c in sent.call_args_list]
                self.assertEqual({row['device_uid'] for row in catalogs}, {UID, OTHER})
                publisher._drain_telemetry()
                samples = json.loads(sent.call_args.args[1])['samples']
                self.assertEqual({s['device_uid']: s['v'] for s in samples}, {UID: [19.5], OTHER: [72]})
                self.assertEqual(store.pending_publish(), 2)
                sent.call_args.kwargs['confirmed']()
                self.assertEqual(store.pending_publish(), 0)

    def test_gateway_backup_before_deactivation_obeys_server_without_erasing_samples(self):
        stage = self.root / 'before'
        stage.mkdir()
        backup_snapshot.capture_gateway(stage, database=self.path, preferences=self.root/'prefs', deployment_id=SCOPE)
        change = self.change()
        target = self.root / 'new.db'
        with closing(GatewayBuffer(str(target))) as replacement:
            with replacement.conn as conn:
                self.assertTrue(identity.observe(conn, 255, '334455667788', 1))
            backup_snapshot.merge_gateway_database(stage, database=target, deployment_id=SCOPE)
            self.assertTrue(identity.observe(conn, 3, UID, 2))
            conn.commit()
            for _ in range(2):
                recovery.reconcile_node_activations(target, SCOPE, [change])
                self.assertFalse(identity.observe(conn, 3, UID, 3))
                self.assertTrue(identity.operations_blocked(conn, 3))
                self.assertIsNone(replacement.catalog_get(3))
                self.assertEqual(replacement.pending_publish(), 1)
            self.assertIsNone(replacement.accept(dict(SAMPLE, seq=8, ts=1700000002), -50, 8))
            self.assertTrue(identity.observe(conn, 3, OTHER, 1))
            self.assertTrue(replacement.catalog_upsert(3, dict(CATALOG, device_uid=OTHER)))
            conn.commit()
            newer = dict(change, operation_id='4'*32, changed_at=change['changed_at'] + 10)
            recovery.reconcile_node_activations(target, SCOPE, [newer])
            self.assertEqual(replacement.catalog_get(3)['device_uid'], OTHER)
            self.assertTrue(identity.observe(conn, 3, OTHER, 1))
            self.assertEqual(replacement.pending_publish(), 1)

    def test_recovery_rejects_malformed_results_and_never_grants_a_stale_binding(self):
        change = dict(DISABLE, node_id=3, changed_at=1700000001)
        for value in (None, [change, change], [change, dict(change, active=1, device_uid=OTHER)],
                      [dict(change, node_id=255)], [dict(change, changed_at=0)]):
            with self.subTest(value=value), self.assertRaises(recovery.SetupError):
                recovery.reconcile_node_activations(self.path, SCOPE, value)
            self.assertFalse(identity.inactive_device(self.store.conn, UID))
        recovery.reconcile_node_activations(self.path, SCOPE, [change])
        active = dict(ENABLE, node_id=3, changed_at=1700000000)
        tied = dict(active, changed_at=change['changed_at'])
        for candidate in (active, tied, dict(tied, previous_operation_id='4' * 32)):
            with self.subTest(candidate=candidate):
                with self.assertRaisesRegex(recovery.SetupError, '^gateway_replacement_verification_failed$'):
                    recovery.reconcile_node_activations(self.path, SCOPE, [candidate])
                self.assertTrue(identity.inactive_device(self.store.conn, UID))
                self.assertEqual(self.store.conn.execute(
                    'SELECT operation_id, active, changed_at FROM identity_node_activations WHERE uid=?',
                    (UID,)).fetchall(), [(change['operation_id'], 0, change['changed_at'])])
        recovery.reconcile_node_activations(self.path, SCOPE, [dict(active, changed_at=1700000008)])
        self.assertFalse(identity.inactive_device(self.store.conn, UID))
        self.assertTrue(identity.operations_blocked(self.store.conn, 3))
        self.assertTrue(identity.observe(self.store.conn, 3, UID, 3))

    def test_no_reactivation_after_number_reuse(self):
        self.change()
        item = dict(node_id=3, device_uid=UID, changed_at=1700000001, name=None, can_reactivate=True)
        self.assertEqual(self.client.get('/api/node-backups/inactive').json(), dict(inactive=[item], pending=[]))
        with self.store.conn as conn:
            self.assertTrue(identity.observe(conn, 3, OTHER, 1))
        item['can_reactivate'] = False
        self.assertEqual(self.client.get('/api/node-backups/inactive').json(), dict(inactive=[item], pending=[]))
        self.change(ENABLE, 409)
        self.change(dict(DISABLE, active=True), 409)
        self.assertEqual(self.cloud.call_count, 1)

    def test_retained_cellular_message_cannot_announce_an_inactive_publisher(self):
        self.change()
        publisher = MqttPublisher(self.store)
        sample = dict(device_uid=UID, boot_id=1, seq=8, catalog_tag=TAG, v=[32])
        values = (3, 1700000002, json.dumps(sample), 8, None, None, sample, UID, 1)
        publisher._nbiot_q.append((3, [values], 1700000003))
        publisher.drain_nbiot()
        self.assertIsNone(self.store.conn.execute('SELECT origin FROM node_status WHERE origin=3').fetchone())
        self.assertIsNone(self.store.conn.execute('SELECT origin FROM nbiot_last WHERE origin=3').fetchone())
        with patch.object(publisher, '_publish', return_value=True) as sent:
            publisher._drain_catalogs()
            sent.assert_called_once()
            self.assertTrue(sent.call_args.args[0].endswith('/register/' + TAG))

    def test_uncertain_reply_survives_restart_and_can_be_retried(self):
        self.cloud.side_effect = CloudError('node_activation_unavailable', 503)
        self.change(expected=503)
        with closing(GatewayBuffer(str(self.path))) as reopened:
            self.assertTrue(identity.operations_blocked(reopened.conn, 3))
            self.assertEqual(reopened.pending_publish(), 1)
        self.cloud.side_effect = None
        self.cloud.return_value = dict(node_id=3, device_uid=None, inactive=[UID])
        self.assertEqual(self.client.get(PATH).json()['pending'], DISABLE)
        self.assertEqual(self.client.get('/api/node-backups/inactive').json()['pending'], [dict(DISABLE, node_id=3)])
        self.cloud.side_effect = CloudError('user_identity_required', 401)
        self.change(expected=401)
        self.cloud.side_effect = None
        self.assertTrue(identity.operations_blocked(self.store.conn, 3))
        self.change(dict(DISABLE, operation_id='3' * 32), 409)
        self.cloud.return_value = dict(DISABLE, node_id=3, changed_at=1700000001)
        self.change()
        self.assertIsNone(self.store.catalog_get(3))

    def test_conflict_releases_reservation_and_bad_response_does_not_change_owner(self):
        self.cloud.side_effect = CloudError('node_activation_conflict', 409)
        self.change(expected=409)
        self.assertFalse(identity.operations_blocked(self.store.conn, 3))
        self.cloud.side_effect = None
        self.cloud.return_value = dict(DISABLE, node_id=3, changed_at=1700000001, device_uid=OTHER)
        self.change(expected=503)
        self.assertEqual(self.store.catalog_get(3)['device_uid'], UID)
        self.assertEqual(self.store.pending_publish(), 1)
