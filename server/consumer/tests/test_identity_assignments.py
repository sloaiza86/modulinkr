"""Renumeración e historial por UID en PostgreSQL temporal."""
import hashlib
import json
import os
import shutil
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from test_physical_ingest import Database, binary_catalog, identity_ingest


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),
                     'Se requiere PostgreSQL temporal.')
class IdentityAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.addCleanup(self.db.close)
        self.uid = 'aabbccddee01'
        self.deployment = '010203040506'
        self.stats = dict.fromkeys(('reg_ok', 'reg_synced', 'reg_bad', 'inserted', 'dup',
                                   'quarantined', 'materialized', 'msg_bad'), 0)
        self.original = self.definition(1, 1)
        self.new = self.definition(7, 2)

    def definition(self, origin, boot):
        blob = binary_catalog(origin)
        tag = hashlib.sha256(blob).hexdigest()[:16]
        envelope = dict(schema_version='4.0', deployment_id=self.deployment,
                        device_uid=self.uid, node_id=origin, boot_id=boot, catalog_tag=tag)
        parsed = identity_ingest.parse_binary_catalog(blob, envelope)
        return {key: parsed[key] for key in identity_ingest.ASSIGNMENT_CATALOG_FIELDS}

    def rows(self, sql, *params):
        return self.db.query(sql, params)['rows']

    def assigned(self):
        return self.rows('SELECT node_id,device_uid FROM nodes WHERE device_uid IS NOT NULL ORDER BY node_id')

    def register(self, catalog, *, historical=False):
        identity_ingest.register(self.db, catalog['node_id'], catalog, self.stats, historical=historical)

    def assign(self, catalog, previous, operation='1'*32):
        return identity_ingest.apply_assignment(self.db, self.uid,
            self.message(catalog, previous, operation), self.stats)

    def message(self, catalog, previous, operation='1'*32):
        return dict(catalog, previous_origin=previous, operation_id=operation)

    def sample(self, catalog, ts, value, *, publisher=7, seq=1):
        sample = dict(origin=catalog['node_id'], device_uid=catalog['device_uid'],
                      boot_id=catalog['boot_id'], catalog_tag=catalog['catalog_tag'],
                      seq=seq, ts=ts, v=value)
        return identity_ingest.telemetry(self.db, publisher,
            dict(deployment_id=self.deployment, samples=[sample]), self.stats)

    def test_raw_provisional_catalog_delivers_receipt_without_activation(self):
        self.register(self.original)
        self.assertEqual(self.sample(self.original, 1000, [20], publisher=1), 1)
        fragment = dict(self.new, frag_idx=0, frag_total=1, catalog_fragment=binary_catalog(7).hex())
        self.register(fragment)
        self.assertEqual(self.sample(self.new, 1100, [22]), 1)
        self.assertEqual(self.assigned(), [[1, self.uid]])
        self.assertEqual(self.rows('SELECT node_id FROM channels WHERE active_to IS NULL'), [[1]])

        self.assertTrue(self.assign(self.new, previous=1))
        self.assertEqual(self.assigned(), [[7, self.uid]])
        self.assertEqual(self.rows('SELECT node_id,device_uid FROM nodes ORDER BY node_id'), [[1, None], [7, self.uid]])
        self.assertEqual(self.rows('SELECT node_id FROM channels WHERE active_to IS NULL'), [[7]])
        self.assertEqual(self.rows('SELECT count(DISTINCT channel_id) FROM sample_values'), [[1]])
        self.assertEqual(self.rows('SELECT origin FROM samples ORDER BY ts'), [[1], [7]])
        self.assertEqual(self.sample(self.new, 1100, [22]), 1)
        self.assertEqual(self.rows('SELECT count(*) FROM samples'), [[2]])

    def test_no_retained_catalog_can_restore_old_number_or_mix_reused_number(self):
        self.register(self.original)
        self.assertTrue(self.assign(self.new, 1))
        self.register(dict(self.original, boot_id=5))
        self.assertEqual(self.assigned(), [[7, self.uid]])
        other = dict(self.original, device_uid='aabbccddee02')
        self.register(other)
        self.register(dict(self.original, boot_id=6))
        self.assertEqual(self.assigned(), [[1, other['device_uid']], [7, self.uid]])
        self.assertEqual(self.rows("SELECT count(*) FROM identity_incidents WHERE kind='node_conflict'"), [[0]])
        self.assertEqual(self.sample(self.original, 1000, [20], publisher=255), 0)
        self.assertEqual(self.sample(other, 1000, [80], publisher=255), 0)
        self.assertEqual(self.rows('''SELECT s.origin,s.device_uid,c.node_id,v.value
            FROM samples s JOIN sample_values v USING(sample_id) JOIN channels c USING(channel_id)
            ORDER BY s.device_uid'''), [[1, self.uid, 7, 20], [1, other['device_uid'], 1, 80]])

    def test_move_is_idempotent_monotonic_and_requires_the_previous_free_destination(self):
        self.register(self.original)
        self.register(dict(self.new, device_uid='aabbccddee02'))
        self.assertFalse(self.assign(self.new, 1))
        self.assertFalse(self.assign(self.definition(8, 2), 2))
        self.assertFalse(self.assign(self.definition(8, 1), 1))
        moved = self.definition(8, 2)
        self.assertTrue(self.assign(moved, 1))
        self.assertTrue(self.assign(moved, 1))
        self.assertFalse(self.assign(dict(moved, name='Otro'), 1))
        returned = self.definition(1, 3)
        self.assertTrue(self.assign(returned, 8, '2'*32))
        self.assertTrue(self.assign(moved, 1))
        self.assertFalse(self.assign(dict(moved, boot_id=3), 1, '3'*32))
        self.assertEqual(self.assigned(), [[1, self.uid], [7, 'aabbccddee02']])
        self.assertEqual(self.rows('SELECT previous_origin,origin FROM identity_assignment_changes ORDER BY boot_id'),
                         [[1, 8], [8, 1]])
        self.assertEqual(self.rows('SELECT node_id FROM channels WHERE active_to IS NULL ORDER BY node_id'),
                         [[1], [7]])

    def test_provisional_sample_at_an_occupied_destination_has_no_receipt(self):
        self.register(self.original)
        other = dict(self.new, device_uid='aabbccddee02')
        self.register(other)
        self.register(dict(self.new, frag_idx=0, frag_total=1, catalog_fragment=binary_catalog(7).hex()))
        self.assertEqual(self.sample(self.new, 1100, [22]), 0)
        self.assertEqual(self.rows('SELECT reason FROM quarantine'), [['assignment_destination_occupied']])
        self.assertEqual(self.rows('SELECT count(*) FROM samples'), [[0]])
        self.assertEqual(self.assigned(), [[1, self.uid], [7, other['device_uid']]])
        self.assertFalse(self.assign(self.new, 1))

    def test_last_gps_follows_same_uid_and_changed_read_gets_new_channel(self):
        location = dict(source='modbus', initial=dict(latitude=40, longitude=-3),
                        modbus=dict(slave_id=1, latitude_read_id='lat', longitude_read_id='lon',
                                    fix_read_id='fix', valid_fix_values=[1], max_age_s=60))
        reads = [dict(id=key, name=key, slave_id=1, function=4, address=number)
                 for number, key in enumerate(('lat', 'lon', 'fix'))]
        old = dict(self.original, location=location, reads=reads)
        new = dict(self.new, location=location,
                   reads=[reads[0], reads[1], dict(reads[2], address=12)])
        self.register(old)
        now = int(time.time())
        self.sample(old, now - 5, [41, -4, 1], publisher=1)
        self.register(new)
        self.assertEqual(self.sample(new, now - 2, [42, -5, 1]), 1)
        self.assertEqual(self.rows('SELECT origin,latitude,longitude FROM node_locations'), [[1, 41, -4]])
        self.assertTrue(self.assign(new, 1))
        self.assertEqual(self.rows('SELECT origin,latitude,longitude FROM node_locations'), [[7, 41, -4]])
        old_ids, new_ids = [row[0] for row in self.rows('SELECT channel_ids FROM identity_catalogs ORDER BY origin')]
        self.assertEqual(old_ids[:2], new_ids[:2])
        self.assertNotEqual(old_ids[2], new_ids[2])
        self.sample(old, now - 1, [50, -8, 1], publisher=255, seq=2)
        self.assertEqual(self.rows('SELECT origin,latitude,longitude FROM node_locations'), [[7, 41, -4]])
        self.sample(new, now, [42, -5, 1], seq=2)
        self.assertEqual(self.rows('SELECT origin,latitude,longitude FROM node_locations'), [[7, 42, -5]])

    def test_provisional_values_follow_reused_matching_channel(self):
        self.register(self.new, historical=True)
        self.sample(self.new, 1100, [22])
        self.register(self.original)
        self.sample(self.original, 1000, [20], publisher=1)
        self.assertEqual(self.rows('SELECT count(DISTINCT channel_id) FROM sample_values'), [[2]])
        self.assertTrue(self.assign(self.new, 1))
        self.assertEqual(self.rows('SELECT count(DISTINCT channel_id) FROM sample_values'), [[1]])
        self.assertEqual(self.sample(self.new, 1100, [22]), 1)

    def test_consumer_only_activates_from_authorized_assignment_topic(self):
        import consumer_service

        self.register({field: value for field, value in self.original.items() if field != 'boot_id'})
        consumer = consumer_service.Consumer.__new__(consumer_service.Consumer)
        consumer.db = self.db
        consumer.deployment = self.deployment
        consumer.authentication = 'client_certificate'
        consumer.stats = dict.fromkeys(consumer_service.STATS_KEYS, 0)
        consumer.status = Mock()
        client = Mock()
        assignments_at_receipt = []

        def publish(*args, **kwargs):
            assignments_at_receipt.append(self.assigned())
            return SimpleNamespace(rc=0)

        client.publish.side_effect = publish
        prefix = f'modulinkr/v2/{self.deployment}'
        payload = self.message(self.new, 1)
        for topic, qos, authentication in (
                (f'{prefix}/7/assignment/{self.uid}', 1, 'client_certificate'),
                (f'{prefix}/255/assignment/aabbccddee02', 1, 'client_certificate'),
                (f'{prefix}/255/assignment/{self.uid}', 0, 'client_certificate'),
                (f'{prefix}/255/assignment/{self.uid}', 1, 'password'),
                (f'{prefix}/7/register', 1, 'client_certificate')):
            consumer.authentication = authentication
            message = SimpleNamespace(topic=topic, payload=json.dumps(payload).encode(), qos=qos, mid=7)
            consumer._on_message(client, None, message)
            self.assertEqual(self.assigned(), [[1, self.uid]])
        client.publish.assert_not_called()
        consumer.authentication = 'client_certificate'
        topic = f'{prefix}/255/assignment/{self.uid}'
        message = SimpleNamespace(topic=topic, payload=json.dumps(payload).encode(), qos=1, mid=8)
        consumer._on_message(client, None, message)
        self.assertEqual(self.assigned(), [[7, self.uid]])
        client.ack.assert_called_with(8, 1)
        consumer._on_message(client, None, message)
        self.assertEqual(client.publish.call_count, 2)
        self.assertEqual(assignments_at_receipt, [[[7, self.uid]], [[7, self.uid]]])
        for call in client.publish.call_args_list:
            receipt_topic, receipt = call.args
            self.assertEqual(receipt_topic, f'{prefix}/255/assignment-receipt/{self.uid}')
            self.assertEqual(json.loads(receipt), dict(schema_version='4.0',
                operation_id=payload['operation_id'], device_uid=self.uid,
                boot_id=self.new['boot_id'], catalog_tag=self.new['catalog_tag']))
            self.assertEqual(call.kwargs, dict(qos=1, retain=False))
        message.payload = json.dumps(dict(payload, name='Different catalog')).encode()
        consumer._on_message(client, None, message)
        self.assertEqual(client.publish.call_count, 2)
        client.disconnect.assert_not_called()

    def test_failed_commit_preserves_previous_assignment_and_requests_redelivery(self):
        import consumer_service

        self.register(self.original)
        self.db.query('CREATE TEMP TABLE assignment_failure (v int UNIQUE DEFERRABLE INITIALLY DEFERRED)')
        self.db.query('BEGIN')
        self.db.query('INSERT INTO assignment_failure VALUES (1), (1)')
        consumer = consumer_service.Consumer.__new__(consumer_service.Consumer)
        consumer.db = self.db
        consumer.deployment = self.deployment
        consumer.authentication = 'client_certificate'
        consumer.stats = dict.fromkeys(consumer_service.STATS_KEYS, 0)
        consumer.status = Mock()
        client = Mock()
        client.publish.return_value = SimpleNamespace(rc=0)
        message = SimpleNamespace(topic=f'modulinkr/v2/{self.deployment}/255/assignment/{self.uid}',
                                  payload=json.dumps(self.message(self.new, 1)).encode(), qos=1, mid=10)
        with self.assertLogs(consumer_service.LOG, level='ERROR'):
            consumer._on_message(client, None, message)
        self.assertEqual(self.assigned(), [[1, self.uid]])
        self.assertEqual(self.rows('SELECT count(*) FROM identity_assignment_changes'), [[0]])
        self.assertEqual(self.rows('SELECT node_id FROM channels WHERE active_to IS NULL'), [[1]])
        client.ack.assert_not_called()
        client.publish.assert_not_called()
        client.disconnect.assert_called_once()
        consumer._on_message(client, None, message)
        self.assertEqual(self.assigned(), [[7, self.uid]])
        client.ack.assert_called_once_with(10, 1)
        client.publish.assert_called_once()
