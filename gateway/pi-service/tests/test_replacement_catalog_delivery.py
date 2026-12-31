import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import identity
import node_replacement_mqtt
from buffer import GatewayBuffer
from mqtt_publisher import MqttPublisher


DEPLOYMENT = '010203040506'
OLD = 'aabbccddee01'
MIDDLE = 'aabbccddee02'
CURRENT = 'aabbccddee03'
OTHER = 'aabbccddee04'
REPLACEMENT = 'aabbccddee05'
DIGEST = 'aa' * 32


class ReplacementCatalogDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'gateway.db'
        self.buffer = GatewayBuffer(str(self.path))
        self.addCleanup(lambda: self.buffer.close())
        with self.buffer.conn:
            identity.observe(self.buffer.conn, 255, DEPLOYMENT, 1)
            for origin, uid in ((1, OLD), (2, OTHER)):
                self.assertTrue(identity.observe(self.buffer.conn, origin, uid, 1))
                self.buffer.catalog_upsert(origin, self.catalog(origin, uid, 1, '01' * 8))

    @staticmethod
    def catalog(origin, uid, boot, tag):
        return dict(node_id=origin, device_uid=uid, boot_id=boot, catalog_tag=tag,
                    node_name='Temperatura', fw_version='0.0.96',
                    reads=[{'id': 'temp', 'name': 'Temperatura', 'unit': '°C'}])

    def apply(self, origin, previous, uid, boot, tag):
        conn = self.buffer.conn
        conn.execute('BEGIN IMMEDIATE')
        with conn:
            replacement = identity.reserve_node_replacement(conn, deployment_id=DEPLOYMENT, origin=origin,
                                                            previous_uid=previous, uid=uid, owner='fixture')
            identity.prepare_node_replacement(conn, replacement.operation_id, DIGEST, 0, None, 'node')
            identity.store_node_replacement_permit(conn, replacement, boot, b'authority', b'permit')
            identity.record_node_replacement_cutover(conn, replacement, 'fixture')
            identity.set_verified_replacement_catalog(conn, replacement, self.catalog(origin, uid, boot, tag))
            identity.activate_node_replacement(conn, replacement, identity.REPLACEMENT_RESOLUTION)
            identity.finish_node_replacement_cutover(conn, replacement, 'fixture')
        return replacement.operation_id

    def publisher(self):
        publisher = MqttPublisher(self.buffer)
        publisher.authentication = 'client_certificate'
        publisher.enabled = publisher.connected = True
        publisher.client = Mock()
        publisher.client.publish.return_value = SimpleNamespace(rc=0, is_published=lambda: True)
        return publisher

    @staticmethod
    def publications(publisher, path):
        return [call for call in publisher.client.publish.call_args_list if path in call.args[0]]

    def receipt(self, publisher, operation, payload, *, digest=None, retain=False, qos=1,
                deployment=DEPLOYMENT):
        content = dict(schema_version='4.0', deployment_id=deployment, operation_id=operation,
                       digest=digest or hashlib.sha256(payload.encode('utf-8')).hexdigest())
        topic = f'{publisher.topic_prefix}/255/replacement-catalog-receipt/{operation}'
        publisher._on_message(None, None, SimpleNamespace(topic=topic, retain=retain, qos=qos,
                                                           payload=json.dumps(content).encode('utf-8')))
        publisher.drain_nbiot()

    def journal(self):
        return self.buffer.conn.execute('''SELECT operation_id,resolution_id,catalog_receipt_digest
            FROM identity_node_replacements ORDER BY resolution_id''').fetchall()

    def test_exact_receipt_drains_successive_replacements_independently_and_survives_restart(self):
        first = self.apply(1, OLD, MIDDLE, 7, 'bb' * 8)
        last = self.apply(1, MIDDLE, CURRENT, 3, 'cc' * 8)
        unrelated = self.apply(2, OTHER, REPLACEMENT, 5, 'dd' * 8)
        publisher = self.publisher()
        self.buffer.conn.execute('UPDATE identity_bindings SET conflict=1 WHERE origin=2')
        self.buffer.conn.commit()
        publisher._drain_catalogs()
        notices = self.publications(publisher, '/255/replacement-catalog/')
        self.assertEqual([call.args[0].split('/')[-1] for call in notices], [first, unrelated])
        first_topic, first_payload = notices[0].args[:2]
        self.assertEqual(notices[0].kwargs, {'qos': 1, 'retain': False})
        first_contract = json.loads(first_payload)
        self.assertEqual((first_contract['operation_id'], first_contract['device_uid'], first_contract['replaces_uid'],
                          first_contract['boot_id']), (first, MIDDLE, OLD, 7))
        self.assertEqual(first_contract['identity_resolution'], identity.REPLACEMENT_RESOLUTION)
        self.assertNotIn(f'{publisher.topic_prefix}/1/register',
                         [call.args[0] for call in publisher.client.publish.call_args_list])
        publisher.poll_publications()
        self.assertEqual(self.journal(), [(first, 1, None), (last, 2, None), (unrelated, 3, None)])

        conn = self.buffer.conn
        with self.assertRaisesRegex(ValueError, 'node_replacement_conflict'):
            identity.prepare_address_change(conn, 'a1' * 16, CURRENT, 1, 4, DIGEST, False)
        row = conn.execute('''SELECT operation_id,deployment_id,origin,previous_uid,uid,candidate_boot,
            candidate_tag,candidate_catalog FROM identity_node_replacements WHERE operation_id=?''', (last,)).fetchone()
        last_payload = identity.replacement_catalog_payload(identity.ReplacementCatalog(*row))
        self.receipt(publisher, last, last_payload)
        self.receipt(publisher, first, first_payload, digest='ff' * 32)
        self.receipt(publisher, first, first_payload, deployment='1234567890ab')
        self.receipt(publisher, first, first_payload, qos=0)
        self.receipt(publisher, first, first_payload, retain=True)
        self.assertEqual(self.journal(), [(first, 1, None), (last, 2, None), (unrelated, 3, None)])

        self.buffer.close()
        self.buffer = GatewayBuffer(str(self.path))
        publisher = self.publisher()
        publisher._drain_catalogs()
        self.assertEqual(self.publications(publisher, '/255/replacement-catalog/')[0].args,
                         (first_topic, first_payload))
        self.receipt(publisher, first, first_payload)
        self.receipt(publisher, first, first_payload)
        publisher.client.reset_mock()
        publisher._drain_catalogs()
        self.assertEqual([call.args[0].split('/')[-1]
                          for call in self.publications(publisher, '/255/replacement-catalog/')], [last])
        self.assertNotIn(f'{publisher.topic_prefix}/1/register',
                         [call.args[0] for call in publisher.client.publish.call_args_list])
        self.receipt(publisher, last, last_payload)
        self.assertEqual([entry[2] is not None for entry in self.journal()], [True, True, False])
        publisher.client.reset_mock()
        publisher._drain_catalogs()
        active = next(call for call in publisher.client.publish.call_args_list
                      if call.args[0] == f'{publisher.topic_prefix}/1/register')
        active_payload = json.loads(active.args[1])
        self.assertEqual(active_payload['device_uid'], CURRENT)
        self.assertNotIn('identity_resolution', active_payload)
        self.assertNotIn('replaces_uid', active_payload)
        with self.buffer.conn:
            identity.prepare_address_change(self.buffer.conn, 'a1' * 16, CURRENT, 1, 4, DIGEST, False)

    def test_upgrade_enqueues_only_verified_applied_rows(self):
        first = self.apply(1, OLD, MIDDLE, 7, 'bb' * 8)
        last = self.apply(1, MIDDLE, CURRENT, 3, 'cc' * 8)
        without_proof = self.apply(2, OTHER, REPLACEMENT, 5, 'dd' * 8)
        conn = self.buffer.conn
        conn.execute('BEGIN IMMEDIATE')
        with conn:
            reserved = identity.reserve_node_replacement(conn, deployment_id=DEPLOYMENT, origin=2,
                                                         previous_uid=REPLACEMENT, uid='aabbccddee06', owner='fixture')
            self.assertTrue(node_replacement_mqtt.save_commit(conn, first, b'\x01\x02fixture'))
            self.assertTrue(node_replacement_mqtt.save_commit(conn, last, b'\x01\x02fixture'))
            conn.execute('DELETE FROM identity_node_replacement_permits WHERE operation_id=?', (without_proof,))
            conn.execute('DROP INDEX identity_node_replacements_resolution')
            conn.execute('DROP INDEX identity_node_replacements_catalog_pending')
            conn.execute('ALTER TABLE identity_node_replacements DROP COLUMN resolution_id')
            conn.execute('ALTER TABLE identity_node_replacements DROP COLUMN catalog_receipt_digest')
            conn.execute('UPDATE identity_node_replacements SET candidate_tag=? WHERE operation_id=?',
                         ('00' * 8, last))
        self.buffer.close()
        self.buffer = GatewayBuffer(str(self.path))
        rows = {op: (order, receipt) for op, order, receipt in self.journal()}
        self.assertEqual(rows, {first: (1, None), last: (None, None), without_proof: (None, None),
                                reserved.operation_id: (None, None)})
        self.assertEqual([row.operation_id for row in identity.pending_replacement_catalogs(self.buffer.conn, DEPLOYMENT)],
                         [first])


if __name__ == '__main__':
    unittest.main()
