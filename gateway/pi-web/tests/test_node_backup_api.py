"""Comprobación de evidencia USB, comparación y recuperación administrativa."""
from contextlib import closing
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient

import identity
from node_configuration_fixture import encode, example
from test_user_management_api import Manager

from buffer import GatewayBuffer
from cloud_client import CloudError
from node_config_outbox import OutboxDeliveryError
import node_backup_api
import node_replacement_radio
import node_replacement_signing
from server.api.node_replacement_ticket import Claims, Phase, sign

ORIGIN = 'https://gateway.test'
HEADERS = {'origin': ORIGIN, 'x-modulinkr-csrf': 'synthetic-csrf'}
DEPLOYMENT = '001122334455'
DEVICE = 'aabbccddeeff'
OLD_DEVICE = 'aabbccddee88'
OPER = '1' * 32
PATH = '/api/node-backups/3'
CONFIG = {
    'schema_version': '3.8', 'node': {'id': 3, 'name': 'Test sensor', 'type': 'node', 'deployment_id': DEPLOYMENT},
    'transport': {'lora': {'security': {'enabled': True, 'key': 'a5' * 16}}, 'mesh': {}}, 'modbus': {},
}


class NodeBackupApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.db = str(Path(self.directory) / 'buffer.sqlite')
        self.enterContext(patch.object(node_backup_api.netstatus, 'DB_PATH', self.db))
        self.enterContext(patch.object(node_backup_api.cloud_runtime, 'deployment_id', return_value=DEPLOYMENT))
        with closing(GatewayBuffer(self.db)) as buffer, buffer.conn as conn:
            for node_id, uid in [(255, DEPLOYMENT), (3, DEVICE)]:
                conn.execute('INSERT INTO identity_bindings VALUES (?,?,1,1,1,0)', (node_id, uid))
        self.manager = Manager()
        self.manager.item.adapter.claims = {'sub': 'synthetic-operator'}
        self.manager.item.access = {'canManage': False, 'permissions': ['nodes.configure']}
        app = FastAPI()
        app.include_router(node_backup_api.router_for(lambda: self.manager))
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.client.cookies.set('modulinkr_s', 'synthetic-session')
        self.cloud = self.enterContext(patch.object(node_backup_api.cloud_runtime, 'request'))
        self.config_text = json.dumps(CONFIG, ensure_ascii=False, separators=(',', ':'))
        self.public_digest = node_backup_api.payload_json(self.config_text)[2]

    def store_usb_event(self, state, *, text=None, uid=DEVICE, confirmed_hash=None, operation=OPER):
        digest = confirmed_hash or hashlib.sha256((text or self.config_text).encode()).hexdigest()
        code = f'node.config.usb.{state}'
        name = code if state == 'requested' else f'{code}:{state}:3:{uid}:{digest}'
        event = uuid.uuid5(uuid.UUID(hex=operation), name).hex
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('''INSERT INTO operational_events
                (event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                VALUES (?,1,1,3,?,?,'info','operation',?)''',
                         (event, uid, code, json.dumps(dict(operation_id=operation, config_hash=digest,
                                                          state=state, kind='node'))))

    def capture(self, text=None, uid=DEVICE):
        return self.client.post(PATH + '/usb-confirmations', headers=HEADERS,
                                json={'device_uid': uid, 'operation_id': OPER,
                                      'configuration': self.config_text if text is None else text})

    def receipt(self, **changes):
        return dict(dict(node_id=3, revision=2, device_uid=DEVICE, operation_id=OPER, schema_version='3.8',
                         configuration_hash=self.public_digest, credentials_complete=True,
                         created_at='2026-10-11T07:00:00+00:00'), **changes)

    def selected_backup(self, revision=None):
        if revision is None:
            revision = self.receipt()
        return {key: revision[key] for key in ('revision', 'device_uid', 'operation_id', 'configuration_hash')}

    def test_full_size_usb_readback_survives_queue_and_restore(self):
        config = example(3, DEPLOYMENT)
        self.config_text = encode(config, 16384)
        self.public_digest = node_backup_api.payload_json(self.config_text)[2]
        self.store_usb_event('confirmed')
        self.assertEqual(self.capture().status_code, 200)
        self.assertEqual(self.capture(self.config_text + ' ').status_code, 413)

        def send(node_id, body):
            self.assertEqual(node_id, 3)
            self.assertEqual(body['configuration'], config)
            self.cloud.return_value = self.receipt(revision=1, configuration=body['configuration'])
            return self.receipt(revision=1)

        result = node_backup_api.NodeConfigOutbox(self.db).deliver_one(DEPLOYMENT, send)
        self.assertEqual(result['state'], 'synced')
        self.manager.item.access = {'canManage': True}
        restored = self.client.post(PATH + '/revisions/1/restore', headers=HEADERS,
                                    json={'device_uid': DEVICE, 'expected_backup': self.selected_backup(self.receipt(revision=1))})
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json()['configuration'], config)

    def test_late_usb_copy_is_preserved_without_advancing_the_cloud_revision(self):
        import node_remote_backup
        self.store_usb_event('requested')
        self.store_usb_event('confirmed')
        with closing(sqlite3.connect(self.db)) as conn, conn:
            node_remote_backup.ensure_schema(conn)
            job = conn.execute("""INSERT INTO config_push(origin,config,state,created_ts)
                                  VALUES(3,'{}','done',20)""").lastrowid
            conn.execute("""INSERT INTO node_remote_backup_work
                (deployment_id,gateway_uid,node_id,device_uid,device_epoch,gateway_epoch,operation_id,
                 push_id,state,effective_hash) VALUES(?,?,3,?,1,1,?,?,'delivered',?)""",
                 (DEPLOYMENT,DEPLOYMENT,DEVICE,'d'*32,job,b'a'*32))
        for _ in range(2):
            self.assertEqual(self.capture().json(), {'operation_id': OPER, 'state': 'archived'})
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT state,encrypted IS NOT NULL FROM node_config_outbox").fetchall(),
                             [('archived',1)])
        self.assertIsNone(node_backup_api.sync_queue().status(DEPLOYMENT, 3)['pending'])
        self.assertIsNone(node_backup_api.sync_queue().deliver_one(DEPLOYMENT, self.cloud))
        self.cloud.assert_not_called()

    def test_only_exact_confirmed_usb_readback_can_be_queued(self):
        self.store_usb_event('saved')
        initial = self.capture()
        self.assertEqual(initial.status_code, 409)
        self.assertEqual(initial.json()['detail'], 'node_configuration_usb_confirmation_required')

        self.store_usb_event('confirmed')
        self.assertEqual(self.capture(self.config_text + '\n').status_code, 409)
        self.assertEqual(self.capture(uid=OLD_DEVICE).json()['detail'], 'node_configuration_device_mismatch')
        accepted = self.capture()
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(self.capture().json(), {'state': 'queued', 'operation_id': OPER})
        self.assertEqual(accepted.headers['cache-control'], 'no-store')
        self.cloud.assert_not_called()
        self.cloud.side_effect = CloudError('api_unconfigured')
        status = self.client.get(PATH)
        self.assertEqual(status.status_code, 200, status.text)
        self.assertEqual(status.json()['pending']['pending_count'], 1)
        self.assertFalse(status.json()['server_available'])
        self.assertNotIn('a5' * 16, status.text)

    def test_remote_backup_usb_key_is_scoped_to_the_current_node_and_administrator(self):
        path = PATH + '/remote-backup-key'
        value = {'device_uid': DEVICE}
        self.assertEqual(self.client.post(path, headers=HEADERS, json=value).status_code, 403)
        self.manager.item.access = {'canManage': True}
        self.assertEqual(self.client.post(path, json=value).status_code, 403)
        self.assertEqual(self.client.post(path, headers=HEADERS, json={'device_uid': OLD_DEVICE}).status_code, 409)
        response = self.client.post(path, headers=HEADERS, json=value)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        key = response.json()
        self.assertEqual(key['device_uid'], DEVICE)
        self.assertRegex(key['key'], '^[0-9a-f]{64}$')
        self.assertEqual(self.client.post(path, headers=HEADERS, json=value).json(), key)
        confirm = PATH + '/remote-backup-key-confirmation'
        key_sha256 = hashlib.sha256(bytes.fromhex(key['key'])).hexdigest()
        acknowledged = self.client.post(confirm, headers=HEADERS, json=value | {'key_sha256': key_sha256})
        self.assertEqual(acknowledged.status_code, 200, acknowledged.text)
        self.assertEqual(acknowledged.json(), value | {'state': 'confirmed'})
        self.assertNotIn(bytes.fromhex(key['key']), Path(self.db).read_bytes())
        self.cloud.assert_not_called()

    def test_falls_back_to_confirmed_usb_for_remote_snapshot_without_contacting_server(self):
        path = PATH + '/remote-backup-usb'
        digest = hashlib.sha256(self.config_text.encode()).hexdigest()
        value = {'device_uid': DEVICE, 'operation_id': OPER, 'config_hash': digest, 'configuration': self.config_text}
        self.assertEqual(self.client.post(path, headers=HEADERS, json=value).status_code, 409)
        self.store_usb_event('confirmed')
        self.assertEqual(self.client.post(path, headers=HEADERS, json=value | {'config_hash': '5' * 64}).status_code, 409)
        for _attempt in range(2):
            saved = self.client.post(path, headers=HEADERS, json=value)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json(), {'state': 'queued', 'operation_id': OPER})
        self.cloud.assert_not_called()
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute('SELECT operation_id FROM node_config_outbox').fetchall(), [(OPER,)])
        self.assertNotIn(self.config_text.encode(), Path(self.db).read_bytes())

    def test_backup_status_separates_recovery_enrollment_from_revision_delivery(self):
        enrollment = dict(state='enrolled', device_uid=DEVICE)
        for reported, expected in ((None, None), (dict(enrollment, state='pending'), None),
                                   (dict(enrollment, device_uid='invalid'), None),
                                   (dict(enrollment, public_key='private-to-server'), enrollment)):
            with self.subTest(state=reported):
                self.cloud.return_value = dict(revisions=[], recovery_enrollment=reported)
                response = self.client.get(PATH, headers=HEADERS)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()['server_available'])
                self.assertEqual(response.json()['recovery_enrollment'], expected)
                self.assertEqual(response.json()['revisions'], [])

    def test_administrator_compares_without_replacing_local_or_remote_data(self):
        data = {'device_uid': DEVICE, 'configuration': self.config_text}
        self.assertEqual(self.client.post(PATH + '/comparison', headers=HEADERS, json=data).status_code, 403)
        self.cloud.assert_not_called()
        self.manager.item.access = {'canManage': True}
        self.cloud.return_value = {'revisions': [self.receipt(secret='must-omit', credentials_complete=False)]}
        result = self.client.post(PATH + '/comparison', headers=HEADERS, json=data)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['state'], 'match')
        self.assertFalse(result.json()['credentials_verified'])
        self.assertNotIn('must-omit', result.text)
        self.cloud.assert_called_once_with('GET', 'node-configurations/3/revisions',
                                           params={'limit': 1}, bearer='synthetic-human-token')
        self.cloud.reset_mock()
        self.cloud.return_value = {'revisions': [self.receipt()]}
        data['configuration'] = self.config_text.replace('Test sensor', 'Changed sensor')
        comparison = self.client.post(PATH + '/comparison', headers=HEADERS, json=data).json()
        self.assertEqual(comparison['state'], 'different')
        self.assertFalse(comparison['credentials_verified'])
        self.cloud.assert_called_once_with('GET', 'node-configurations/3/revisions',
                                           params={'limit': 1}, bearer='synthetic-human-token')

    def test_comparison_checks_protected_fields_against_the_same_complete_revision(self):
        self.manager.item.access = {'canManage': True}
        for state, config in (('match', self.config_text), ('different', self.config_text.replace('a5' * 16, 'b6' * 16))):
            with self.subTest(state=state):
                self.cloud.reset_mock()
                self.cloud.side_effect = [{'revisions': [self.receipt()]}, self.receipt(configuration=CONFIG)]
                result = self.client.post(PATH + '/comparison', headers=HEADERS,
                                          json={'device_uid': DEVICE, 'configuration': config})
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json(), {'state': state, 'revision': self.receipt(), 'credentials_verified': True})
                self.assertEqual(result.headers['cache-control'], 'no-store')
                self.assertEqual(self.cloud.call_args_list, [
                    call('GET', 'node-configurations/3/revisions', params={'limit': 1}, bearer='synthetic-human-token'),
                    call('POST', 'node-configurations/3/revisions/2/restore', bearer='synthetic-human-token'),
                ])

        self.cloud.side_effect = [{'revisions': [self.receipt()]}, self.receipt(operation_id='2' * 32, configuration=CONFIG)]
        changed = self.client.post(PATH + '/comparison', headers=HEADERS,
                                   json={'device_uid': DEVICE, 'configuration': self.config_text})
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.json(), {'detail': 'node_configuration_revision_conflict'})

    def test_restoration_is_scoped_and_never_returns_secret_to_other_sessions(self):
        data = {'device_uid': DEVICE, 'expected_backup': self.selected_backup()}
        route = PATH + '/revisions/2/restore'
        self.assertEqual(self.client.post(route, headers=HEADERS, json=data).status_code, 403)
        self.manager.item.access = {'canManage': True}
        self.assertEqual(self.client.post(route, json=data).status_code, 403)
        self.assertEqual(self.client.post(route, headers=HEADERS, json=data | {'device_uid': OLD_DEVICE}).status_code, 409)
        self.cloud.assert_not_called()
        self.cloud.return_value = self.receipt(configuration=CONFIG)
        restored = self.client.post(route, headers=HEADERS, json=data)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()['device_uid'], DEVICE)
        self.assertEqual(restored.json()['source_device_uid'], DEVICE)
        self.assertEqual(restored.headers['cache-control'], 'no-store')
        self.cloud.assert_called_once_with('POST', 'node-configurations/3/revisions/2/restore',
                                           bearer='synthetic-human-token')

    def test_restore_rejects_replaced_backup_even_with_same_revision_uid_and_public_hash(self):
        self.manager.item.access = {'canManage': True}
        changed = json.loads(self.config_text.replace('a5' * 16, 'b6' * 16))
        other = self.receipt(operation_id='2' * 32, configuration=changed)
        self.cloud.side_effect = [{'revisions': [self.receipt()]}, self.receipt(configuration=CONFIG), other]
        comparison = self.client.post(PATH + '/comparison', headers=HEADERS,
                                      json={'device_uid': DEVICE, 'configuration': json.dumps(changed)})
        self.assertEqual(comparison.status_code, 200, comparison.text)
        self.assertEqual(comparison.json()['state'], 'different')
        backup = self.selected_backup(comparison.json()['revision'])
        self.assertEqual(backup['configuration_hash'], node_backup_api.payload_json(json.dumps(changed))[2])
        result = self.client.post(PATH + '/revisions/2/restore', headers=HEADERS,
                                  json={'device_uid': DEVICE, 'expected_backup': backup})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json(), {'detail': 'node_configuration_revision_conflict'})

    def test_restore_requires_an_exact_backup_reference_for_the_requested_revision(self):
        self.manager.item.access = {'canManage': True}
        route = PATH + '/revisions/2/restore'
        backup = self.selected_backup()
        invalid = (None, {}, self.receipt(), backup | {'revision': True},
                   backup | {'device_uid': DEVICE.upper()}, backup | {'operation_id': ''},
                   backup | {'configuration_hash': 'invalid'})
        for value in invalid:
            with self.subTest(value=value):
                result = self.client.post(route, headers=HEADERS,
                                          json={'device_uid': DEVICE, 'expected_backup': value})
                self.assertEqual(result.status_code, 422)
        result = self.client.post(route, headers=HEADERS,
                                  json={'device_uid': DEVICE, 'expected_backup': backup | {'revision': 3}})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json(), {'detail': 'node_configuration_revision_conflict'})
        self.cloud.assert_not_called()

    def test_restoration_rejects_configuration_with_a_different_public_digest(self):
        self.manager.item.access = {'canManage': True}
        incorrect = {**CONFIG, 'node': {**CONFIG['node'], 'name': 'Different sensor'}}
        self.cloud.return_value = self.receipt(configuration=incorrect)
        result = self.client.post(PATH + '/revisions/2/restore', headers=HEADERS,
                                  json={'device_uid': DEVICE, 'expected_backup': self.selected_backup()})
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json(), {'detail': 'node_configuration_response_invalid'})

    def test_explicit_adoption_checks_the_server_revision_and_confirmed_replacement(self):
        self.manager.item.access = {'canManage': True}
        self.store_usb_event('confirmed')
        self.cloud.return_value = {'revisions': [self.receipt(device_uid=OLD_DEVICE)]}
        selected = self.selected_backup(self.receipt(device_uid=OLD_DEVICE))
        data = {'device_uid': DEVICE, 'operation_id': OPER, 'configuration': self.config_text,
                'expected_backup': selected | {'revision': 1}}
        route = PATH + '/adopt'
        stale = self.client.post(route, headers=HEADERS, json=data)
        self.assertEqual(stale.json()['detail'], 'node_configuration_revision_conflict')
        data['expected_backup'] = selected
        unknown = self.client.post(route, headers=HEADERS, json=data)
        self.assertEqual(unknown.json()['detail'], 'node_configuration_device_mismatch')
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid) VALUES (3,?,?,1,?)',
                         (DEVICE, 'USB fixture', OLD_DEVICE))
        recorded = self.client.post(route, headers=HEADERS, json=data)
        self.assertEqual(recorded.status_code, 200, recorded.text)
        operation = recorded.json()['operation_id']
        self.assertNotEqual(operation, OPER)
        self.assertEqual(self.client.post(route, headers=HEADERS, json=data).json(), recorded.json())

        def send(node_id, payload):
            self.assertEqual(node_id, 3)
            self.assertEqual(payload['expected_revision'], 2)
            self.assertEqual(payload['expected_backup'], selected)
            self.assertNotIn('source_operation_id', payload)
            self.assertEqual(payload['previous_device_uid'], OLD_DEVICE)
            self.assertEqual(payload['device_uid'], DEVICE)
            return self.receipt(revision=3, operation_id=operation)

        result = node_backup_api.sync_queue().deliver_one(DEPLOYMENT, send)
        self.assertEqual(result['state'], 'synced')

        confirmed = self.receipt(revision=3, operation_id=operation)
        self.cloud.return_value = {'revisions': [confirmed]}
        self.assertEqual(self.client.post(route, headers=HEADERS, json=data).json(), recorded.json())
        changed_secret = data | {'configuration': self.config_text.replace('a5' * 16, 'b6' * 16)}
        refusal = self.client.post(route, headers=HEADERS, json=changed_secret)
        self.assertEqual(refusal.json()['detail'], 'node_configuration_usb_confirmation_required')

        self.cloud.side_effect = lambda _method, _path, *, params, bearer: {'revisions': [
            confirmed if params.get('before') == 4 else self.receipt(revision=4, operation_id='5' * 32)
        ]}
        self.assertEqual(self.client.post(route, headers=HEADERS, json=data).json(), recorded.json())
        self.assertIsNone(node_backup_api.sync_queue().deliver_one(DEPLOYMENT, send))

    def test_confirming_a_new_base_clears_only_the_failed_adoption_for_the_same_receipt(self):
        self.manager.item.access = {'canManage': True}
        self.store_usb_event('confirmed')
        route = PATH + '/adopt'
        data = {'device_uid': DEVICE, 'operation_id': OPER, 'configuration': self.config_text,
                'expected_backup': self.selected_backup()}
        self.cloud.return_value = {'revisions': [self.receipt()]}
        accepted = self.client.post(route, headers=HEADERS, json=data)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        first = accepted.json()['operation_id']

        def revision_changed(_node_id, _payload):
            raise OutboxDeliveryError(409, 'node_configuration_revision_conflict')

        queue = node_backup_api.sync_queue()
        current = self.receipt(operation_id='4' * 32)
        self.cloud.return_value = {'revisions': [current]}
        stale = self.client.post(route, headers=HEADERS, json=data)
        self.assertEqual(stale.json(), {'detail': 'node_configuration_revision_conflict'})
        new_selection = self.selected_backup(current)
        updated = data | {'expected_backup': new_selection}
        interrupted = self.client.post(route, headers=HEADERS, json=updated)
        self.assertEqual(interrupted.json(), {'detail': 'node_configuration_revision_conflict'})
        pending = queue.status(DEPLOYMENT, 3)['pending']
        self.assertEqual((pending['operation_id'], pending['state'], pending['pending_count']), (first, 'pending', 1))
        self.assertEqual(queue.deliver_one(DEPLOYMENT, revision_changed)['state'], 'conflict')
        repeated = self.client.post(route, headers=HEADERS, json=updated)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        second = repeated.json()['operation_id']

        def send(node_id, payload):
            self.assertEqual((node_id, payload['operation_id'], payload['expected_revision']), (3, second, 2))
            self.assertEqual(payload['expected_backup'], new_selection)
            return self.receipt(revision=3, operation_id=second)

        self.assertEqual(queue.deliver_one(DEPLOYMENT, send)['state'], 'synced')
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute('SELECT operation_id,state FROM node_config_outbox ORDER BY id').fetchall(),
                             [(first, 'discarded'), (second, 'synced')])

    def test_successive_replacements_keep_the_last_server_revision_usable(self):
        self.manager.item.access = {'canManage': True}
        self.store_usb_event('confirmed')
        self.cloud.return_value = {'revisions': [self.receipt(device_uid=OLD_DEVICE)]}
        comparison = {'device_uid': DEVICE, 'configuration': self.config_text}
        adoption = {**comparison, 'operation_id': OPER,
                    'expected_backup': self.selected_backup(self.receipt(device_uid=OLD_DEVICE))}
        intermediate = 'aabbccddee99'
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executemany('INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid) VALUES (?,?,?,1,?)',
                             [(3, intermediate, 'USB fixture', OLD_DEVICE), (4, DEVICE, 'Other node', intermediate)])
        self.assertEqual(self.client.post(PATH + '/comparison', headers=HEADERS, json=comparison).json()['state'],
                         'device_mismatch')
        self.assertEqual(self.client.post(PATH + '/adopt', headers=HEADERS, json=adoption).status_code, 409)
        historical_config = {**CONFIG, 'node': {**CONFIG['node'], 'device_uid': OLD_DEVICE}}
        digest = node_backup_api.payload_json(json.dumps(historical_config))[2]
        self.cloud.return_value = self.receipt(configuration=historical_config, device_uid=OLD_DEVICE,
                                              configuration_hash=digest)
        restore_path = PATH + '/revisions/2/restore'
        restore_body = {'device_uid': DEVICE, 'expected_backup': self.selected_backup(
            self.receipt(device_uid=OLD_DEVICE, configuration_hash=digest))}
        denied = self.client.post(restore_path, headers=HEADERS, json=restore_body)
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(denied.json(), {'detail': 'node_configuration_device_mismatch'})

        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executemany('INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid) VALUES (3,?,?,1,?)',
                             [(DEVICE, 'USB fixture', intermediate), (DEVICE, 'Retain binding', None)])
        restored = self.client.post(restore_path, headers=HEADERS, json=restore_body)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()['source_device_uid'], OLD_DEVICE)
        self.assertEqual(restored.json()['configuration']['node']['device_uid'], DEVICE)
        self.cloud.return_value = {'revisions': [self.receipt(device_uid=OLD_DEVICE)]}
        self.assertEqual(self.client.post(PATH + '/comparison', headers=HEADERS, json=comparison).json()['state'], 'different')
        result = self.client.post(PATH + '/adopt', headers=HEADERS, json=adoption)
        self.assertEqual(result.status_code, 200, result.text)

        def send(node_id, payload):
            self.assertEqual((node_id, payload['device_uid'], payload['previous_device_uid']), (3, DEVICE, OLD_DEVICE))
            self.assertEqual(payload['expected_revision'], 2)
            return self.receipt(revision=3, operation_id=result.json()['operation_id'])

        self.assertEqual(node_backup_api.sync_queue().deliver_one(DEPLOYMENT, send)['state'], 'synced')

    def test_an_older_replacement_cannot_bridge_a_gap_in_the_current_chain(self):
        self.manager.item.access = {'canManage': True}
        self.cloud.return_value = {'revisions': [self.receipt(device_uid=OLD_DEVICE)]}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executemany('INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid) VALUES (3,?,?,1,?)',
                             [(DEVICE, 'Older replacement', OLD_DEVICE), ('aabbccddee99', 'Retain binding', None)])
        result = self.client.post(PATH + '/comparison', headers=HEADERS,
                                  json={'device_uid': DEVICE, 'configuration': self.config_text})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['state'], 'device_mismatch')

    def test_another_supernode_can_be_reserved_after_the_server_confirms_the_old_permission_has_expired(self):
        self.manager.item.access = {'canManage': True}
        self.cloud.return_value = {'revisions': []}
        route = PATH + '/replacements'
        first_candidate, second_candidate = 'aabbccddee90', 'aabbccddee91'
        first = self.client.post(route, headers=HEADERS,
                                 json={'device_uid': first_candidate, 'previous_device_uid': DEVICE})
        self.assertEqual(first.status_code, 200, first.text)
        original = first.json()['operation_id']
        digest, generation = '6' * 64, 3
        key = ec.generate_private_key(ec.SECP256R1())
        anchor = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        encoded = sign(key, Claims(Phase.PERMIT, bytes.fromhex(DEPLOYMENT), bytes.fromhex(DEPLOYMENT), 3,
            bytes.fromhex(DEVICE), bytes.fromhex(first_candidate), bytes.fromhex(original), generation, 1, 601,
            bytes.fromhex(digest)))
        with node_backup_api.database(write=True) as conn:
            replacement = identity.node_replacement(conn, original)
            identity.prepare_node_replacement(conn, original, digest, 0, None, 'super_node')
            damaged = encoded[:-1] + bytes([encoded[-1] ^ 1])
            identity.store_node_replacement_permit(conn, replacement, 7, anchor, damaged)
            attempt = node_backup_api.node_replacement_mqtt.Attempt(original, DEPLOYMENT, 'd' * 32, 7,
                                                                  'e' * 16, 'f' * 64, 'a' * 64, 601)
            self.assertTrue(node_backup_api.node_replacement_mqtt.save_attempt(conn, attempt))

        remote_state = 'prepared'
        previous_query = f'node-replacement-tickets/operations/{original}/applied'

        def find(_method, path, **_kwargs):
            if path == previous_query:
                return dict(operation_id=original, node_id=3, device_uid=first_candidate, generation=generation,
                            configuration_hash=digest, state=remote_state, is_current=False, commit_digest=None)
            return {'revisions': []}

        self.cloud.side_effect = find
        replacement_request = {'device_uid': second_candidate, 'previous_device_uid': DEVICE}
        self.cloud.reset_mock()
        self.assertEqual(self.client.post(route, headers=HEADERS, json=replacement_request).status_code, 409)
        self.cloud.assert_not_called()
        with node_backup_api.database(write=True) as conn:
            identity.store_node_replacement_permit(conn, replacement, 7, anchor, encoded)
        self.assertEqual(self.client.post(route, headers=HEADERS, json=replacement_request).status_code, 409)
        self.cloud.assert_called_once_with('GET', previous_query, bearer='synthetic-human-token')
        with node_backup_api.database() as conn:
            self.assertEqual(identity.reserved_node_replacement(conn, 3).operation_id, original)

        remote_state = 'expired'
        resumed = self.client.post(route, headers=HEADERS,
                                   json={'device_uid': first_candidate, 'previous_device_uid': DEVICE})
        self.assertEqual(resumed.json()['operation_id'], original)
        started = self.client.post(route, headers=HEADERS, json=replacement_request)
        self.assertEqual(started.status_code, 200, started.text)
        successor = started.json()['operation_id']
        self.assertNotEqual(successor, original)
        self.assertEqual(self.client.post(route, headers=HEADERS, json=replacement_request).json(), started.json())
        with node_backup_api.database() as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (DEVICE,))
            self.assertEqual(identity.reserved_node_replacement(conn, 3).uid, second_candidate)
            self.assertEqual(conn.execute('SELECT state FROM identity_node_replacements WHERE operation_id=?',
                                          (original,)).fetchone(), ('cancelled',))
            self.assertEqual(node_backup_api.node_replacement_mqtt.attempt(conn, original), attempt)

    def test_reserved_replacement_can_read_the_latest_revision_of_a_previous_holder(self):
        predecessor = 'aabbccddee99'
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=3', (OLD_DEVICE,))
            conn.execute('''INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid)
                VALUES(3,?,'USB fixture',1,?)''', (OLD_DEVICE, predecessor))
        reserve = PATH + '/replacements'
        requested = {'device_uid': DEVICE, 'previous_device_uid': OLD_DEVICE}
        self.assertEqual(self.client.post(reserve, headers=HEADERS, json=requested).status_code, 403)
        self.manager.item.access = {'canManage': True}
        configuration = {**CONFIG, 'node': {**CONFIG['node'], 'device_uid': predecessor}}
        digest = node_backup_api.payload_json(json.dumps(configuration))[2]
        latest = self.receipt(device_uid=predecessor, configuration_hash=digest)

        def find_revision(method, _path, **_kwargs):
            return {'revisions': [latest]} if method == 'GET' else {**latest, 'configuration': configuration}

        self.cloud.side_effect = find_revision
        first = self.client.post(reserve, headers=HEADERS, json=requested)
        self.assertEqual(first.status_code, 200, first.text)
        reserved = first.json()
        self.assertEqual(reserved['revision']['device_uid'], predecessor)
        self.assertEqual(self.client.post(reserve, headers=HEADERS, json=requested).json(), reserved)
        operation = reserve + '/' + reserved['operation_id']
        intent = {'device_uid': DEVICE, 'expected_backup': self.selected_backup(reserved['revision'])}
        self.manager.item.adapter.claims = {'sub': 'other-operator'}
        self.cloud.reset_mock()
        self.assertEqual(self.client.post(operation + '/restore', headers=HEADERS, json=intent).status_code, 409)
        self.cloud.assert_not_called()
        self.manager.item.adapter.claims = {'sub': 'synthetic-operator'}
        changed = latest | {'operation_id': '2' * 32}
        self.cloud.side_effect = [{'revisions': [changed]}]
        rejected = self.client.post(operation + '/restore', headers=HEADERS, json=intent)
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json(), {'detail': 'node_configuration_revision_conflict'})
        self.cloud.side_effect = [{'revisions': [latest]}, {**changed, 'configuration': configuration}]
        rejected = self.client.post(operation + '/restore', headers=HEADERS, json=intent)
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json(), {'detail': 'node_configuration_revision_conflict'})
        self.cloud.side_effect = find_revision
        result = self.client.post(operation + '/restore', headers=HEADERS, json=intent)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['source_device_uid'], predecessor)
        restored = result.json()['configuration']
        self.assertEqual(restored['node']['device_uid'], DEVICE)
        self.assertEqual(configuration['node']['device_uid'], predecessor)

        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (OLD_DEVICE,))
            self.assertIsNone(identity.node_replacement_preparation(conn, reserved['operation_id']))
        preparation = {**intent, 'configuration': json.dumps(restored)}
        self.cloud.side_effect = [{'revisions': [changed]}]
        rejected = self.client.post(operation + '/prepare', headers=HEADERS, json=preparation)
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json(), {'detail': 'node_configuration_revision_conflict'})
        self.cloud.side_effect = find_revision
        prepared = self.client.post(operation + '/prepare', headers=HEADERS, json=preparation)
        self.assertEqual(prepared.status_code, 200, prepared.text)
        self.assertEqual(self.client.post(operation + '/prepare', headers=HEADERS, json=preparation).json(), prepared.json())
        self.cloud.side_effect = [{'revisions': [changed]}]
        repeated = self.client.post(operation + '/prepare', headers=HEADERS,
                                    json=preparation | {'expected_backup': self.selected_backup(changed)})
        self.assertEqual(repeated.status_code, 409)
        self.cloud.side_effect = find_revision
        preparation['configuration'] = preparation['configuration'].replace('Test sensor', 'Changed sensor')
        self.assertEqual(self.client.post(operation + '/prepare', headers=HEADERS, json=preparation).status_code, 409)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            stored = identity.node_replacement_preparation(conn, reserved['operation_id'])
            self.assertEqual(stored.config_hash, hashlib.sha256(prepared.json()['config'].encode()).hexdigest())
            self.assertEqual((stored.revision_operation_id, stored.revision_configuration_hash),
                             (latest['operation_id'], latest['configuration_hash']))
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (OLD_DEVICE,))

            conn.execute('ALTER TABLE identity_node_replacements DROP COLUMN revision_operation_id')
            conn.execute('ALTER TABLE identity_node_replacements DROP COLUMN revision_configuration_hash')
            identity.init(conn)
            migrated = identity.node_replacement_preparation(conn, reserved['operation_id'])
            self.assertEqual(migrated, stored._replace(revision_operation_id=None, revision_configuration_hash=None))
            self.assertIsNotNone(identity.node_replacement(conn, reserved['operation_id']))
            with self.assertRaises(node_backup_api.HTTPException) as incomplete:
                node_backup_api.require_prepared_backup(migrated, latest)
            self.assertEqual(incomplete.exception.detail, 'node_configuration_revision_conflict')

    def test_legacy_usb_and_catalog_confirmation_cannot_change_the_holder(self):
        self.manager.item.access = {'canManage': True}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=3', (OLD_DEVICE,))
        self.cloud.return_value = {'revisions': []}
        reserve = PATH + '/replacements'
        pair = {'device_uid': DEVICE, 'previous_device_uid': OLD_DEVICE}
        reservation = self.client.post(reserve, headers=HEADERS, json=pair).json()
        operation = reservation['operation_id']
        route = f'{reserve}/{operation}'
        self.cloud.return_value = {'revisions': [self.receipt(device_uid=OLD_DEVICE)]}
        rejected = self.client.post(route + '/prepare', headers=HEADERS, json={
            'device_uid': DEVICE, 'configuration': self.config_text, 'expected_backup': None,
        })
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json(), {'detail': 'node_configuration_revision_conflict'})
        self.cloud.return_value = {'revisions': []}
        prepared = self.client.post(route + '/prepare', headers=HEADERS, json={
            'device_uid': DEVICE, 'configuration': self.config_text, 'expected_backup': None,
        })
        self.assertEqual(prepared.status_code, 200, prepared.text)
        config = prepared.json()['config']
        self.store_usb_event('requested', text=config, operation=operation)
        self.store_usb_event('confirmed', text=config, operation=operation)
        self.assertTrue(self.client.post(reserve, headers=HEADERS, json=pair).json()['write_requested'])
        catalog = {'node_id': 3, 'device_uid': DEVICE, 'boot_id': 9, 'catalog_tag': 'a' * 16}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("""UPDATE identity_node_replacements SET candidate_boot=?,candidate_tag=?,candidate_catalog=?
                WHERE operation_id=?""", (9, catalog['catalog_tag'], json.dumps(catalog), operation))
        self.cloud.reset_mock()
        body = {'device_uid': DEVICE, 'configuration': config}
        self.assertEqual(self.client.post(route + '/commit', headers=HEADERS, json=body).status_code, 404)
        denied = self.client.post(route + '/commit-network', headers=HEADERS, json={
            **body, 'boot_id': 9, 'catalog_tag': catalog['catalog_tag'], 'nonce': 'b' * 32,
        })
        self.assertEqual(denied.json()['detail'], 'node_configuration_replacement_network_confirmation_required')
        self.cloud.assert_not_called()
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (OLD_DEVICE,))
            self.assertFalse(conn.execute('SELECT 1 FROM identity_resolutions WHERE origin=3').fetchall())
            self.assertIsNone(identity.applied_node_replacement(conn, operation))
            self.assertIsNone(identity.node_replacement_cutover_intent(conn, 3))

    def test_only_exact_usb_reversal_releases_the_same_candidate_for_a_new_attempt(self):
        self.manager.item.access = {'canManage': True}
        self.cloud.return_value = {'revisions': []}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=3', (OLD_DEVICE,))
        pair = {'device_uid': DEVICE, 'previous_device_uid': OLD_DEVICE}
        route = PATH + '/replacements'
        operation = self.client.post(route, headers=HEADERS, json=pair).json()['operation_id']
        prepared = self.client.post(f'{route}/{operation}/prepare', headers=HEADERS, json={
            'device_uid': DEVICE, 'expected_backup': None, 'configuration': self.config_text,
        })
        self.assertEqual(prepared.status_code, 200, prepared.text)
        config = prepared.json()['config']
        self.store_usb_event('requested', text=config, operation=operation)
        self.store_usb_event('saved', text=config, operation=operation)
        self.store_usb_event('reverted', text=config + '\n', operation=operation)
        self.assertEqual(self.client.post(route, headers=HEADERS, json=pair).json()['operation_id'], operation)
        self.store_usb_event('reverted', text=config, operation=operation)
        reopened = self.client.post(route, headers=HEADERS, json=pair).json()
        self.assertNotEqual(reopened['operation_id'], operation)
        self.assertFalse(reopened['write_requested'])
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (OLD_DEVICE,))
            self.assertEqual(conn.execute('SELECT state FROM identity_node_replacements WHERE operation_id=?',
                                          (operation,)).fetchone(), ('cancelled',))

    def test_trial_authorization_pins_the_signed_scope_and_forbids_an_unverified_cutover(self):
        self.manager.item.access = {'canManage': True}
        self.cloud.return_value = {'revisions': []}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=3', (OLD_DEVICE,))
        path = PATH + '/replacements'
        pair = {'device_uid': DEVICE, 'previous_device_uid': OLD_DEVICE}
        operation = self.client.post(path, headers=HEADERS, json=pair).json()['operation_id']
        path += '/' + operation
        prepared = self.client.post(path + '/prepare', headers=HEADERS, json={
            'device_uid': DEVICE, 'expected_backup': None, 'configuration': self.config_text,
        })
        self.assertEqual(prepared.status_code, 200, prepared.text)
        config = prepared.json()['config']
        body = {'device_uid': DEVICE, 'configuration': config, 'boot_id': 7}
        digest = hashlib.sha256(config.encode()).digest()
        self.cloud.reset_mock()
        response = self.client.post(path + '/network-permit', headers=HEADERS, json={**body, 'configuration': config + '\n'})
        self.assertEqual(response.status_code, 409)
        self.cloud.assert_not_called()
        private_key = ec.generate_private_key(ec.SECP256R1())
        anchor = private_key.public_key().public_bytes(serialization.Encoding.X962,
                                                      serialization.PublicFormat.UncompressedPoint).hex()
        claims = Claims(Phase.PERMIT, bytes.fromhex(DEPLOYMENT), bytes.fromhex(DEPLOYMENT), 3,
                        bytes.fromhex(OLD_DEVICE), bytes.fromhex(DEVICE), bytes.fromhex(operation), 1, 200, 300, digest)
        permit = base64.b64encode(sign(private_key, claims)).decode()
        exported = {'deployment_id': DEPLOYMENT, 'public_key': anchor}
        self.cloud.side_effect = [exported, {'ticket': permit}]
        response = self.client.post(path + '/network-permit', headers=HEADERS, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'operation_id': operation, 'public_key': anchor, 'ticket': permit})
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(identity.node_replacement_permit(conn, operation),
                             (7, bytes.fromhex(anchor), base64.b64decode(permit)))
        self.cloud.side_effect = [exported, {'ticket': permit}]
        response = self.client.post(path + '/network-permit', headers=HEADERS, json={**body, 'boot_id': 6})
        self.assertEqual(response.status_code, 409)
        self.store_usb_event('confirmed', text=config, operation=operation)
        response = self.client.post(path + '/commit-network', headers=HEADERS, json={
            **body, 'catalog_tag': 'a' * 16, 'nonce': 'b' * 32,
        })
        self.assertEqual(response.json()['detail'], 'node_configuration_replacement_network_confirmation_required')
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (OLD_DEVICE,))

    def test_radio_signing_uses_the_permit_digest_attached_to_the_verified_request(self):
        permit_digest = hashlib.sha256(b'synthetic recorded permit').hexdigest()
        ticket = bytes(node_replacement_signing.SIGNED_FRAME_BYTES)
        self.cloud.return_value = {'ticket': base64.b64encode(ticket).decode('ascii')}
        replacement = SimpleNamespace(owner='4' * 64, origin=3)
        for kind, route, relay in (('welcome', 'welcome', None), ('relay_admission', 'relay-admission', OLD_DEVICE)):
            with self.subTest(kind=kind):
                request = node_replacement_radio.SigningRequest(OPER, kind, 7, b'a' * 8, b'b' * 16, relay, permit_digest)
                self.assertEqual(node_replacement_signing._sign_request(request, replacement), ticket)
                self.assertEqual(self.cloud.call_args.args,
                                 ('POST', f'node-replacement-tickets/operations/{OPER}/{route}'))
                self.assertEqual(self.cloud.call_args.kwargs['body']['permit_digest'], permit_digest)

    def test_resume_commit_sends_the_digest_of_the_locally_verified_permit(self):
        lease = SimpleNamespace(permit=b'synthetic verified resume permit')
        recovery = SimpleNamespace(checkpoint=None)
        config_digest = '4' * 64
        data = dict(device_uid=DEVICE, catalog_tag='a' * 16, nonce='b' * 32, permit_digest='c' * 64)
        evidence = (7, bytes.fromhex(data['catalog_tag']), bytes.fromhex(data['nonce']))
        self.cloud.side_effect = CloudError('synthetic_stop_after_request')
        with patch.object(node_backup_api, '_resume_usb_proof', return_value=(lease, None, {})):
            with self.assertRaises(CloudError):
                node_backup_api._commit_network_resume(3, OPER, data, 'test-admin', '5' * 64, self.config_text,
                                                      config_digest, evidence, recovery)
        self.cloud.assert_called_once_with('POST', f'node-replacement-tickets/operations/{OPER}/commit',
                                           bearer='test-admin', body=dict(boot_id=7, catalog_tag=data['catalog_tag'],
                                               nonce=data['nonce'], configuration_hash=config_digest,
                                               permit_digest=hashlib.sha256(lease.permit).hexdigest()))
