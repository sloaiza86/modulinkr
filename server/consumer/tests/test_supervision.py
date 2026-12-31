"""Verifica confirmación tras guardado y supervisión independiente de MQTT."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, MagicMock, patch
import paho.mqtt.client as mqtt

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import consumer_service
import monitor_service
import service_diagnostics
from consumer_status import ConsumerStatus
from monitor_service import collect, publish


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.status=ConsumerStatus(Path(self.tmp.name)/'status.json')
        with patch.object(consumer_service,'ConsumerStatus',return_value=self.status), \
                patch.object(consumer_service,'client_context',return_value=(__import__('ssl').create_default_context(), '010203040506')):
            self.consumer=consumer_service.Consumer()
        self.client=Mock()
        self.client.subscribe.return_value=(0,23)
        self.message=types.SimpleNamespace(topic='modulinkr/v2/010203040506/255/telemetry',mid=17,qos=1,
                                          payload=b'{"schema_version":"4.0","deployment_id":"010203040506","samples":[{}]}')

    def test_diagnostics_do_not_include_payloads_or_database_errors(self):
        private_value = 'private-measurement'
        self.message.payload = json.dumps(dict(json.loads(self.message.payload), samples=[{'value': private_value}])).encode()
        self.consumer.db = Mock()
        with patch.dict(os.environ, MODULINKR_DIAGNOSTIC_DIRECTORY=self.tmp.name), \
                patch.object(consumer_service.identity_ingest, 'telemetry', side_effect=[0, 0, ValueError(private_value)]):
            service_diagnostics.change('consumer', True)
            with self.assertLogs(consumer_service.LOG, 'DEBUG') as logs:
                self.consumer._on_message(self.client, None, self.message)
                service_diagnostics.change('consumer', False)
                self.consumer._on_message(self.client, None, self.message)
                self.consumer._on_message(self.client, None, self.message)
        output = '\n'.join(logs.output)
        self.assertEqual(output.count('event=diagnostic.message'), 1)
        self.assertIn('kind=telemetry', output)
        self.assertIn('event=message.processing_failed', output)
        self.assertNotIn(private_value, output)
        self.assertEqual(self.client.ack.call_count, 2)

    def test_monitor_detail_records_outcome_without_resource_values(self):
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        payload = dict(resources={'cpu': 73.1234}, services={'database': 'up'})
        with patch.dict(os.environ, MODULINKR_DIAGNOSTIC_DIRECTORY=self.tmp.name, MODULINKR_DATA_VOLUME=self.tmp.name), \
                patch.object(monitor_service.threading, 'Event', return_value=stop), \
                patch.object(monitor_service.signal, 'signal'), patch.object(monitor_service, 'HostResources'), \
                patch.object(monitor_service, 'Db'), patch.object(monitor_service, 'measure', return_value=payload):
            service_diagnostics.change('monitor', True)
            with self.assertLogs(monitor_service.LOG, 'DEBUG') as logs:
                self.assertEqual(monitor_service.main(), 0)
        self.assertIn('event=diagnostic.monitor_cycle', logs.output[0])
        self.assertIn('sampled=True published=True', logs.output[0])
        self.assertNotIn('73.1234', logs.output[0])

    def test_commit_failure_is_not_acknowledged(self):
        self.message.topic = 'modulinkr/v2/010203040506/2/telemetry'
        conn = MagicMock()
        conn.commit.side_effect = OSError('full')
        with patch.object(consumer_service.identity_ingest, 'scoped', return_value=conn), \
                patch.object(consumer_service.identity_ingest, 'store', return_value=True):
            self.consumer._on_message(self.client,None,self.message)
        conn.commit.assert_called_once_with()
        self.client.publish.assert_not_called()
        self.client.ack.assert_not_called()
        self.client.disconnect.assert_called_once()
        self.assertTrue(self.status.values['write_error'])
        self.assertGreater(self.consumer._retry_at,0)

    def test_cellular_receipt_uses_original_bytes_after_commit(self):
        self.message.topic = 'modulinkr/v2/010203040506/2/telemetry'
        self.message.payload = b' { "samples": [{},{},{}], "deployment_id":"010203040506", "schema_version":"4.0" }\n'
        conn = MagicMock()
        order = []
        conn.commit.side_effect = lambda: order.append('commit')
        def publish(*args, **kwargs):
            order.append('publish')
            return types.SimpleNamespace(rc=0)
        self.client.publish.side_effect = publish
        with patch.object(consumer_service.identity_ingest, 'scoped', return_value=conn), \
                patch.object(consumer_service.identity_ingest, 'store', side_effect=[True, False, True]):
            self.consumer._on_message(self.client, None, self.message)
        self.assertEqual(order, ['commit', 'publish'])
        (topic, receipt), options = self.client.publish.call_args
        self.assertEqual(topic, self.message.topic + '/receipt')
        self.assertEqual(options, dict(qos=1, retain=False))
        self.assertEqual(json.loads(receipt), dict(schema_version='4.0', stored_mask=5,
                                                  digest=hashlib.sha256(self.message.payload).hexdigest()))
        self.client.ack.assert_called_once_with(17, 1)

    def test_receipt_publish_failure_does_not_undo_commit_or_block_replay(self):
        self.message.topic = 'modulinkr/v2/010203040506/2/telemetry'
        self.consumer.db = Mock()
        self.client.publish.side_effect = [types.SimpleNamespace(rc=4), OSError('offline'),
                                           types.SimpleNamespace(rc=0)]
        def ingest(db, publisher, payload, stats):
            stats['dup' if stats['inserted'] else 'inserted'] += 1
            return 1
        with patch.object(consumer_service.identity_ingest, 'telemetry', side_effect=ingest):
            with self.assertLogs(consumer_service.LOG, level='WARNING') as log:
                self.consumer._on_message(self.client, None, self.message)
                self.consumer._on_message(self.client, None, self.message)
            self.consumer._on_message(self.client, None, self.message)
        self.assertTrue(all('event=telemetry.receipt_publish_failed' in entry for entry in log.output))
        self.assertEqual(self.client.publish.call_count, 3)
        self.assertTrue(all(attempt == self.client.publish.call_args for attempt in self.client.publish.call_args_list))
        self.assertEqual(self.client.ack.call_count, 3)
        self.assertEqual((self.consumer.stats['inserted'], self.consumer.stats['dup']), (1, 2))
        self.consumer.db.rollback.assert_not_called()
        self.client.disconnect.assert_not_called()

    def test_confirmed_commit_clears_error_before_ack(self):
        self.status.failed()
        def ingest(db,publisher,payload,stats): stats['inserted']+=1
        with patch.object(consumer_service.identity_ingest,'telemetry',side_effect=ingest):
            self.consumer._on_message(self.client,None,self.message)
        self.client.ack.assert_called_once_with(17,1)
        self.assertFalse(self.status.values['write_error'])
        self.assertIsNotNone(self.status.values['last_saved'])

    def test_bad_payload_does_not_block_persistent_session(self):
        self.message.payload=b'bad json'
        self.consumer._on_message(self.client,None,self.message)
        self.client.ack.assert_called_once_with(17,1)
        self.client.disconnect.assert_not_called()

    def test_wrong_deployment_does_not_enter_retry_loop(self):
        self.message.topic='modulinkr/v2/010203040506/255/telemetry'
        self.message.payload=b'{"schema_version":"4.0","deployment_id":"102030405060","samples":[]}'
        with patch.object(consumer_service.identity_ingest,'telemetry') as ingest:
            self.consumer._on_message(self.client,None,self.message)
        ingest.assert_not_called()
        self.client.ack.assert_called_once_with(17,1)
        self.client.disconnect.assert_not_called()

    def test_health_origin_mismatch_is_rejected_before_storage(self):
        from health import process_health
        stats={'hlt_bad':0}
        db=Mock()
        process_health(db,1,{'schema_version':'4.0','node_id':2},stats)
        self.assertEqual(stats['hlt_bad'],1)
        db.conn.assert_not_called()

    def test_rejected_health_does_not_open_database(self):
        self.message.topic = 'modulinkr/v2/010203040506/1/health'
        self.consumer.db = Mock()
        payload = dict(schema_version='4.0', deployment_id='010203040506', node_id=1,
                       device_uid='112233445566', boot_id=1)
        malformed = ({'device_uid': None}, {'boot_id': False}, {'assignment_id': 'invalid'},
                     {'node_id': 2}, {'recoveries': []}, {'radio': ['ready']},
                     {'boots': 1 << 31}, {'fault': ['desconocido']})
        for fields in malformed:
            with self.subTest(fields=fields):
                self.client.reset_mock()
                self.message.payload = json.dumps(dict(payload, **fields)).encode()
                self.consumer._on_message(self.client, None, self.message)
                self.client.ack.assert_called_once_with(17, 1)
                self.client.disconnect.assert_not_called()
        self.consumer.db.conn.assert_not_called()
        self.consumer.db.rollback.assert_not_called()
        self.assertEqual(self.consumer.stats['hlt_bad'], len(malformed))
        self.assertFalse(self.status.values['write_error'])

    def test_valid_health_opens_scope_and_commits_before_ack(self):
        self.message.topic = 'modulinkr/v2/010203040506/1/health'
        self.message.payload = json.dumps(dict(
            schema_version='4.0', deployment_id='010203040506', node_id=1,
            device_uid='112233445566', boot_id=1,
            fault='receptor mudo', reset_reason=8, boots=3, recoveries=None,
            radio={'tx_psend': 0xffffffff, 'tx_done': 14, 'rx_valid': 23},
        )).encode()
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.rowcount = 1
        order = []
        conn.commit.side_effect = lambda: order.append('commit')
        self.client.ack.side_effect = lambda *_: order.append('ack')
        with patch.object(consumer_service.identity_ingest, 'scoped', return_value=conn) as scoped:
            self.consumer._on_message(self.client, None, self.message)
        scoped.assert_called_once_with(self.consumer.db, '010203040506')
        self.assertEqual(cursor.execute.call_args.args[1],
                         (1, 'receptor mudo', 8, 3, 0, 0, 0, 0, 0xffffffff, 14, 23, '112233445566', 1, None))
        self.assertEqual(order, ['commit', 'ack'])
        self.assertEqual(self.consumer.stats['hlt_ok'], 1)

    def test_rejected_metrics_do_not_open_database(self):
        self.message.topic = 'modulinkr/v2/010203040506/255/metrics'
        self.consumer.db = Mock()
        payload = dict(schema_version='4.0', deployment_id='010203040506')
        row = dict(id=1, ts=1790000000, duty_pct=10,
                   online_lora=2, online_nbiot=1, online_total=2)
        malformed = ([], dict(row, id=1 << 63), dict(row, duty_pct=float('nan')))
        for value in malformed:
            with self.subTest(value=value):
                self.client.reset_mock()
                self.message.payload = json.dumps(dict(payload, gateway_metrics=[value])).encode()
                self.consumer._on_message(self.client, None, self.message)
                self.client.ack.assert_called_once_with(17, 1)
                self.client.disconnect.assert_not_called()
        self.consumer.db.conn.assert_not_called()
        self.assertEqual(self.consumer.stats['msg_bad'], len(malformed))
        self.assertFalse(self.status.values['write_error'])

    def connected(self, session_present=False, code=0):
        reason = mqtt.ReasonCode(mqtt.PacketTypes.CONNACK, identifier=code)
        self.consumer.client.on_connect(self.client, None, mqtt.ConnectFlags(session_present), reason, None)

    def disconnected(self, code=0):
        reason = mqtt.ReasonCode(mqtt.PacketTypes.DISCONNECT, identifier=code)
        self.consumer.client.on_disconnect(self.client, None, mqtt.DisconnectFlags(False), reason, None)

    def granted(self, mid, levels):
        codes = [mqtt.ReasonCode(mqtt.PacketTypes.SUBACK, identifier=level) for level in levels]
        self.consumer.client.on_subscribe(self.client, None, mid, codes, None)

    def test_failed_connection_does_not_confirm_or_resubscribe(self):
        self.assertEqual(self.consumer.client.callback_api_version, mqtt.CallbackAPIVersion.VERSION2)
        self.connected()
        self.granted(23, [1] * 6)
        self.assertTrue(self.status.values['mqtt_connected'])
        self.disconnected(128)
        self.assertFalse(self.status.values['mqtt_connected'])
        self.connected(code=135)
        self.client.subscribe.assert_called_once()
        self.assertFalse(self.status.values['mqtt_connected'])

    def test_subscription_includes_versioned_and_fragmented_catalogs(self):
        self.connected()
        topics=dict(self.client.subscribe.call_args.args[0])
        self.assertEqual(topics['modulinkr/v2/010203040506/+/register/#'],1)
        self.assertEqual(topics['modulinkr/v2/010203040506/255/assignment/+'],1)
        self.assertEqual(topics['modulinkr/v2/010203040506/255/replacement-catalog/+'],1)
        for suffix in ('0011223344556677','0011223344556677/0'):
            self.assertIsNotNone(consumer_service.TOPIC_RE.match('modulinkr/v2/010203040506/1/register/'+suffix))

    def test_catalog_route_matches_the_type_tag_and_fragment_index(self):
        root = 'modulinkr/v2/010203040506/1/register'
        tag = '0011223344556677'
        complete = dict(schema_version='4.0', deployment_id='010203040506',
                        node_id=1, device_uid='112233445566', catalog_tag=tag)
        fragment = dict(complete, catalog_fragment='ff', frag_idx=0, frag_total=1)
        with patch.object(consumer_service.identity_ingest, 'register') as ingest:
            for topic, payload in ((root, fragment), (f'{root}/{tag}', fragment),
                                   (f'{root}/{tag}/0', complete), (f'{root}/{tag}/1', fragment),
                                   (f'{root}/8899aabbccddeeff/0', fragment)):
                with self.subTest(topic=topic):
                    self.client.reset_mock()
                    self.message.topic = topic
                    self.message.payload = json.dumps(payload).encode()
                    self.consumer._on_message(self.client, None, self.message)
                    ingest.assert_not_called()
                    self.client.ack.assert_called_once_with(17, 1)
                    self.client.disconnect.assert_not_called()
            for topic, payload, historical in ((root, complete, False),
                                               (f'{root}/{tag}', complete, True),
                                               (f'{root}/{tag}/0', fragment, False)):
                with self.subTest(topic=topic):
                    ingest.reset_mock()
                    self.message.topic = topic
                    self.message.payload = json.dumps(payload).encode()
                    self.consumer._on_message(self.client, None, self.message)
                    ingest.assert_called_once_with(self.consumer.db, 1, payload, self.consumer.stats,
                                                   historical=historical)

    def test_invalid_catalog_fields_do_not_open_database(self):
        self.consumer.db = Mock()
        root = 'modulinkr/v2/010203040506/1/register'
        tag = '0011223344556677'
        payload = dict(schema_version='4.0', deployment_id='010203040506',
                       node_id=1, device_uid='112233445566', catalog_tag=tag)
        for suffix, fields in (('', {'reads': [{'id': {'name': 'id'}, 'name': 'Temperature'}]}),
                               (f'/{tag}/0', {'catalog_fragment': [2], 'frag_idx': 0, 'frag_total': 1})):
            with self.subTest(fields=fields):
                self.client.reset_mock()
                self.message.topic = root + suffix
                self.message.payload = json.dumps(dict(payload, **fields)).encode()
                self.consumer._on_message(self.client, None, self.message)
                self.client.ack.assert_called_once_with(17, 1)
                self.client.disconnect.assert_not_called()
        self.consumer.db.conn.assert_not_called()
        self.assertEqual(self.consumer.stats['reg_bad'], 2)

    def test_resumed_session_reuses_confirmed_subscription(self):
        self.connected()
        self.granted(23, [1] * 6)
        self.disconnected()
        self.connected(session_present=True)
        self.client.subscribe.assert_called_once()

        self.disconnected()
        self.connected()
        self.assertEqual(self.client.subscribe.call_count,2)

    def test_partial_subscription_is_not_healthy_and_recovery_restores_readiness(self):
        self.connected()
        self.granted(23, [1, 1, 1, 128, 1, 1])
        self.consumer.report_stats()
        self.assertFalse(self.status.values['mqtt_connected'])
        self.assertGreater(self.consumer._retry_at, 0)
        self.disconnected()
        self.connected(session_present=True)
        self.granted(23, [1] * 6)
        self.assertTrue(self.status.values['mqtt_connected'])
        self.assertEqual(self.client.subscribe.call_count, 2)

    def test_connect_alone_does_not_confirm_mqtt_ingestion(self):
        self.connected()
        self.consumer.report_stats()
        self.assertFalse(self.status.values['mqtt_connected'])
        self.granted(23, [1] * 6)
        self.assertTrue(self.status.values['mqtt_connected'])

    def test_existing_session_without_matching_suback_subscribes(self):
        self.connected(session_present=True)
        self.granted(99, [1] * 6)
        self.granted(23, [1, 0, 1, 1, 1, 1])
        self.disconnected()
        self.connected(session_present=True)
        self.assertEqual(self.client.subscribe.call_count,2)

    def test_resumed_session_subscribes_if_filters_changed(self):
        self.connected()
        self.granted(23, [1] * 6)
        self.disconnected()
        self.consumer.deployment='102030405060'
        self.connected(session_present=True)
        self.assertEqual(self.client.subscribe.call_count,2)
        self.assertIn(('modulinkr/v2/102030405060/+/register/#',1),
                      self.client.subscribe.call_args.args[0])

    def test_unsupported_topics_are_acknowledged_without_ingestion(self):
        topics=('modulinkr/v1/1/telemetry',
                'modulinkr/v2/000000000000/255/telemetry',
                'modulinkr/v2/010203040506/0/telemetry',
                'modulinkr/v2/010203040506/256/telemetry',
                'modulinkr/v2/010203040506/255/health',
                'modulinkr/v2/010203040506/255/telemetry/0011223344556677')
        for topic in topics:
            with self.subTest(topic=topic), patch.object(consumer_service.identity_ingest,'telemetry') as ingest:
                self.client.reset_mock()
                self.message.topic=topic
                self.consumer._on_message(self.client,None,self.message)
                ingest.assert_not_called()
                self.client.ack.assert_called_once_with(17,1)
                self.client.disconnect.assert_not_called()

    def test_restart_preserves_last_commit_and_unresolved_failure(self):
        self.status.update(last_saved=100)
        self.status.failed()
        restored=ConsumerStatus(self.status.path)
        self.assertEqual(restored.values['last_saved'],100)
        self.assertTrue(restored.values['write_error'])
        self.assertEqual(restored.values['errors'],0)

    def test_future_commit_timestamp_is_not_presented_as_evidence(self):
        self.status.update(last_saved=10**15)
        restored=ConsumerStatus(self.status.path)
        self.assertIsNone(restored.values['last_saved'])

    def test_monitor_rejects_stale_consumer_status(self):
        with patch('consumer_status.time.time',return_value=100):self.status.update(last_saved=99)
        current=collect(self.tmp.name,self.status.path,150)
        self.assertEqual(current['consumer']['last_saved'],99)
        self.assertIsNone(collect(self.tmp.name,self.status.path,200)['consumer'])
        self.assertGreater(current['disk']['total'],0)

    def test_monitor_commits_measurement_without_mqtt(self):
        db=MagicMock();publish(db,dict(disk=dict(free=100),consumer=None))
        db.conn.return_value.commit.assert_called_once()
        self.assertIn('system_health',db.conn.return_value.cursor.return_value.__enter__.return_value.execute.call_args.args[0])


if __name__=='__main__':unittest.main()
