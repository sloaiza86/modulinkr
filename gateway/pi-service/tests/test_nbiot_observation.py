"""Comprueba la recepción celular sin conexiones reales al broker."""
from contextlib import closing
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, call, patch

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from buffer import GatewayBuffer, arm_inplace_catalog_recovery, stage_catalog_recovery, stage_inplace_catalog_recovery
from backup_snapshot import DATABASE_MEMBER, capture_gateway
import identity
import operational_events
from setup_state import open_restore_lock
paho = types.ModuleType("paho")
paho.mqtt = types.ModuleType("paho.mqtt")
paho.mqtt.client = types.ModuleType("paho.mqtt.client")
spec = importlib.util.spec_from_file_location("observation_mqtt", SERVICE / "mqtt_publisher.py")
publisher = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"paho":paho, "paho.mqtt":paho.mqtt, "paho.mqtt.client":paho.mqtt.client}):
    spec.loader.exec_module(publisher)

class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.jobs = root / 'backups/jobs'
        self.jobs.mkdir(mode=0o700, parents=True)
        self.jobs.parent.chmod(0o700)
        environment = patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(root / 'identity.json')})
        environment.start()
        self.addCleanup(environment.stop)
        self.buf = GatewayBuffer(str(root / "buffer.db"))
        self.addCleanup(self.buf.close)
        for origin in (1,2,3,255): identity.observe(self.buf.conn,origin,f'{origin:012x}',1)
        self.buf.catalog_upsert(2,dict(device_uid='000000000002',catalog_tag='0011223344556677',reads=[dict(id='temp',name='Temperatura',unit='C')]))
        self.buf.conn.execute('UPDATE node_catalog SET published=1');self.buf.conn.execute('UPDATE identity_catalogs SET published=1')
        self.buf.conn.commit()
        with patch.dict(os.environ, {}, clear=True):
            self.pub = publisher.MqttPublisher(self.buf)

    def connect_fake(self):
        self.pub.enabled = self.pub.connected = True
        publisher.mqtt.MQTT_ERR_SUCCESS = 0
        self.info = Mock(rc=0)
        self.info.is_published.return_value = False
        self.info.wait_for_publish.side_effect = AssertionError("No debe esperar al broker")
        self.pub.client = Mock()
        self.pub.client.publish.return_value = self.info

    def test_mqtt_exceptions_do_not_expose_message_data(self):
        self.connect_fake()
        self.pub.client.subscribe.side_effect = ValueError('private-detail')
        self.pub.client.publish.side_effect = ValueError('private-detail')
        with patch.object(self.pub, '_record_trust_observation'), \
                self.assertLogs('modulinkr.mqtt', level='WARNING') as logs:
            self.pub._on_connect(self.pub.client, None, None, 0)
            self.assertFalse(self.pub._publish('telemetry', 'private-payload', 1, False))
        self.assertNotIn('private-', ' '.join(logs.output))
        self.assertIn('event=mqtt.subscribe_failed type=ValueError', logs.output[0])
        self.assertIn('event=mqtt.publish_failed type=ValueError', logs.output[1])

    def test_gateway_preserves_disconnect_and_resubscription_without_callback_version_enum(self):
        self.connect_fake()
        self.assertFalse(hasattr(publisher.mqtt, 'CallbackAPIVersion'))
        self.pub._on_disconnect(self.pub.client, None, 0)
        self.assertFalse(self.pub.connected)
        with patch.object(self.pub, '_record_trust_observation'):
            self.pub._on_connect(self.pub.client, None, {}, 0)
        self.assertTrue(self.pub.connected)
        self.pub.client.subscribe.assert_any_call(f'{self.pub.topic_prefix}/+/telemetry', qos=1)

    def sample(self, seq):
        self.buf.accept({"origin_id":2,"device_uid":"000000000002","boot_id":1,"catalog_tag":"0011223344556677","ts":1000+seq,"seq":seq,"reads":[21.0],
                         "payload":b"", "frame_type":1, "schema_version":3, "hop_src":2, "ttl":6}, -50, 12)

    def health(self, seq, *, origin=2, uid='000000000002', boot=1, probes=0, fault=0):
        from gateway_service import GatewayService

        if not hasattr(self, 'service'):
            self.service = GatewayService()
        self.service.buf = self.buf
        self.service.mqtt = self.pub
        self.service._handle_node_health(dict(
            dest_id=255, dest_uid=self.pub.gateway_uid, origin_id=origin, seq=seq,
            device_uid=uid, boot_id=boot, hl_fault=fault, hl_fault_name=publisher.protocol.HEALTH_FAULT_NAMES[fault],
            hl_reset_reason=1, hl_boots=1, hl_probes=probes, hl_reinits=0, hl_resets=0, hl_reboots=0,
            hl_counters_since=1000, hl_tx_psend=1, hl_tx_done=1, hl_rx_valid=2, hl_mb_debug=0, hl_mb_debug_name='off'))

    def restart(self):
        path = self.buf.db_path
        self.buf.close()
        self.buf = GatewayBuffer(path)
        self.addCleanup(self.buf.close)
        with patch.dict(os.environ, {}, clear=True):
            self.pub = publisher.MqttPublisher(self.buf)

    def drain_health(self, rounds):
        self.info.is_published.return_value = True
        for _ in range(rounds):
            self.pub.drain_health()
            self.pub.poll_publications()
        return [json.loads(c.args[1]) for c in self.pub.client.publish.call_args_list]

    def test_health_publication_carries_physical_identity(self):
        self.connect_fake()
        self.health(1)
        topic, raw = self.pub.client.publish.call_args.args
        self.assertTrue(topic.endswith('/2/health'))
        self.assertEqual(json.loads(raw).get('device_uid'), '000000000002')

    def test_health_queue_preserves_both_devices_and_assignment_during_outage(self):
        self.health(1)
        self.health(2)
        with self.buf.conn:
            self.buf.conn.execute("""INSERT INTO identity_address_assignments
                (operation_id,uid,previous_origin,origin,previous_boot,expires,config_hash,supernode,state,candidate_boot)
                VALUES(?, '000000000003', 3, 2, 1, 200, ?, 0, 'confirmed', 2)""", ('a'*32, 'b'*64))
            self.buf.conn.execute('DELETE FROM identity_bindings WHERE origin=3')
            self.buf.conn.execute("UPDATE identity_bindings SET uid='000000000003', boot=2 WHERE origin=2")
        self.health(1, uid='000000000003', boot=2)
        self.restart()
        self.connect_fake()
        events = self.drain_health(3)
        self.assertEqual([(e['device_uid'], e['boot_id'], e['assignment_id']) for e in events],
                         [('000000000002', 1, None), ('000000000003', 2, 'a'*32)])

    def test_health_survives_restart_before_puback_and_stays_deleted_after_puback(self):
        self.connect_fake()
        self.health(1, probes=1)
        raw = self.pub.client.publish.call_args.args[1]
        self.health(2, probes=2)
        self.restart()
        self.connect_fake()
        events = self.drain_health(3)
        self.assertEqual(self.pub.client.publish.call_args_list[0].args[1], raw)
        self.assertEqual([e['recoveries']['probe'] for e in events], [1, 2])
        self.restart()
        self.connect_fake()
        self.assertEqual(self.drain_health(1), [])

    def test_displaced_health_puback_never_deletes_the_replacement_or_other_node(self):
        self.connect_fake()
        self.health(1, probes=1)
        self.pub.connected = False
        for seq in range(2, 129):
            self.health(seq, probes=seq)
        self.health(1, origin=3, uid='000000000003')
        with self.assertLogs(level='WARNING') as logs:
            self.health(129, probes=129)
            self.health(130, probes=1)
        self.assertIn('queue=health', ' '.join(logs.output))
        self.info.is_published.return_value = True
        self.pub.poll_publications()
        self.restart()
        self.connect_fake()
        events = self.drain_health(130)
        self.assertEqual([e['recoveries']['probe'] for e in events if e['node_id'] == 2],
                         [*range(3, 130), 1])
        self.assertEqual([e['node_id'] for e in events].count(3), 1)

    def test_health_never_crosses_deployments_or_gateways(self):
        self.health(1)
        original = self.pub.deployment
        self.restart()
        self.connect_fake()
        self.pub.deployment = 'ff1234567890'
        self.pub.topic_prefix = 'modulinkr/v2/' + self.pub.deployment
        self.assertEqual(self.drain_health(1), [])
        self.health(2, probes=2)
        self.assertEqual([e['deployment_id'] for e in self.drain_health(2)], [self.pub.deployment])
        self.restart()
        self.connect_fake()
        self.pub.gateway_uid = 'ff1234567891'
        self.assertEqual(self.drain_health(1), [])
        self.restart()
        self.connect_fake()
        self.assertEqual([e['deployment_id'] for e in self.drain_health(2)], [original])

    def test_health_status_and_notification_rollback_together(self):
        self.buf.conn.execute("""CREATE TEMP TRIGGER fail_queue BEFORE INSERT ON mqtt_health_outbox
            BEGIN SELECT RAISE(ABORT,'storage_unavailable'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'storage_unavailable'):
            self.health(1)
        self.assertIsNone(self.buf.conn.execute('SELECT hl_boot_id FROM node_status WHERE origin=2').fetchone())
        self.assertIsNone(self.buf.conn.execute(
            "SELECT 1 FROM operational_events WHERE code='node.health.reported'").fetchone())
        self.buf.conn.execute('DROP TRIGGER fail_queue')
        self.health(1)
        self.connect_fake()
        self.assertEqual(len(self.drain_health(2)), 1)

    def test_health_uses_configured_deployment_even_before_broker_is_available(self):
        deployment = 'ff1234567890'
        with patch.object(self.pub, '_credentials', return_value=(False, None)), \
                patch('mqtt_identity_service.api_configuration',
                      return_value=types.SimpleNamespace(deployment_id=deployment)):
            self.pub.start()
        self.assertFalse(self.pub.connected)
        self.health(1)
        self.restart()
        self.connect_fake()
        self.assertEqual(self.drain_health(1), [])
        self.pub.deployment = deployment
        self.pub.topic_prefix = f'modulinkr/v2/{deployment}'
        self.assertEqual([e['deployment_id'] for e in self.drain_health(2)], [deployment])
        self.assertEqual(self.pub.client.publish.call_args.args[0], f'modulinkr/v2/{deployment}/2/health')

    def test_health_requires_puback_from_the_current_client(self):
        self.connect_fake()
        self.health(1)
        old_info = self.info
        self.connect_fake()
        old_info.is_published.return_value = True
        self.pub.poll_publications()
        self.assertEqual(self.pub.n_pub_hlt, 0)
        self.assertEqual(len(self.drain_health(2)), 1)
        self.assertEqual(self.pub.n_pub_hlt, 1)

    def test_regular_drain_retries_the_exact_health_message_after_publish_error(self):
        self.connect_fake()
        self.pub.client.publish.side_effect = ValueError('link_unavailable')
        with self.assertLogs(publisher.LOG, level='WARNING'):
            self.health(1, probes=7)
        first = self.pub.client.publish.call_args
        self.pub.client.publish.side_effect = None
        self.pub.drain()
        self.info.is_published.return_value = True
        self.pub.drain()
        self.pub.drain()
        reports = [item for item in self.pub.client.publish.call_args_list if item.args[0].endswith('/health')]
        self.assertEqual(reports, [first, first])
        self.assertEqual(self.pub.n_pub_hlt, 1)

    def test_health_rejected_by_the_identity_check_never_enters_the_queue(self):
        self.health(1, uid='000000000003')
        self.health(2, boot=2)
        self.restart()
        self.connect_fake()
        self.assertEqual(self.drain_health(1), [])
        self.health(3, probes=3)
        self.health(2, probes=2)
        self.assertEqual([e['recoveries']['probe'] for e in self.drain_health(2)], [3])

    def test_pending_sample_survives_eviction_when_newer_sample_has_puback(self):
        self.buf.max_entries = 2
        self.sample(1)
        self.sample(2)
        row = self.buf.fetch_pending(2, ready_for_mqtt=True)[1]
        self.assertEqual(self.buf.mark_published([(2, row['ts'], 2, row['device_uid'],
                                                  row['boot_id'], row['mqtt_recovery_generation'])]), 1)
        self.sample(3)
        self.assertEqual([r['seq'] for r in self.buf.fetch_pending()], [1, 3])
        self.assertEqual(self.buf.conn.execute('SELECT dropped FROM buffer_runtime').fetchone()[0], 0)

    def test_capacity_limit_counts_only_lost_pending_samples(self):
        self.buf.max_entries = 2
        for seq in range(1, 5):
            self.sample(seq)
        self.assertEqual([r['seq'] for r in self.buf.fetch_pending()], [3, 4])
        self.assertEqual(self.buf.conn.execute('SELECT dropped FROM buffer_runtime').fetchone()[0], 2)

    def test_event_batches_fit_broker_in_utf8_and_drain_without_skips(self):
        self.connect_fake()
        conn = self.buf.conn
        conn.execute('UPDATE operational_events SET stored=1')
        expected = [operational_events.append(conn, 'write.verified', origin=2,
                    data=dict(operation_id=i, name='á'*180, node_name='n'*100, device='d'*80))
                    for i in range(100)]
        conn.commit()
        self.info.is_published.return_value = True
        delivered = []
        for _ in range(len(expected)):
            self.pub.client.publish.reset_mock()
            operational_events.publish(self.pub)
            if not self.pub.client.publish.called:
                break
            topic, raw = self.pub.client.publish.call_args.args
            self.assertTrue(topic.endswith('/255/metrics'))
            self.assertLessEqual(len(raw.encode('utf-8')), 65536)
            delivered.extend(item['event_id'] for item in json.loads(raw)['operational_events'])
            self.pub.poll_publications()
            if len(delivered) >= len(expected):
                break
        self.assertEqual(delivered, expected)
        self.assertEqual(conn.execute('SELECT count(*) FROM operational_events WHERE stored=0 AND published=1').fetchone()[0], 100)

    def queue_events(self, count):
        with self.buf.conn as conn:
            return [operational_events.append(conn, 'write.verified', origin=2) for _ in range(count)]

    def event_batch_at(self, now):
        self.pub.client.publish.reset_mock()
        with patch.object(operational_events.time, 'time', return_value=now):
            operational_events.publish(self.pub)
            self.pub.poll_publications()
        if not self.pub.client.publish.called:
            return []
        self.pub.client.publish.assert_called_once()
        raw = self.pub.client.publish.call_args.args[1]
        self.assertLessEqual(len(raw.encode('utf-8')), 65536)
        return [event['event_id'] for event in json.loads(raw)['operational_events']]

    def test_new_events_precede_retries_and_share_the_message_limit(self):
        self.connect_fake()
        self.info.is_published.return_value = True
        with self.buf.conn as conn:
            conn.execute('UPDATE operational_events SET stored=1')
        old = self.queue_events(70)
        self.assertEqual(self.event_batch_at(900), old)
        new = self.queue_events(175)
        self.assertEqual(self.event_batch_at(1000), new[:99] + old[:1])
        self.assertEqual(self.event_batch_at(1002), new[99:] + old[1:25])
        self.assertEqual(self.event_batch_at(1004), old[25:57])
        self.assertEqual(self.event_batch_at(1006), old[57:])
        self.assertEqual(self.event_batch_at(1008), [])

    def test_retries_rotate_even_when_the_previous_batch_is_due_again(self):
        self.connect_fake()
        self.info.is_published.return_value = True
        with self.buf.conn as conn:
            conn.execute('UPDATE operational_events SET stored=1')
        ids = self.queue_events(65)
        self.assertEqual(self.event_batch_at(900), ids)
        self.assertEqual(self.event_batch_at(1000), ids[:32])
        self.assertEqual(self.event_batch_at(1030), ids[32:64])
        self.assertEqual(self.event_batch_at(1060), ids[64:] + ids[:31])
        self.assertEqual(self.event_batch_at(1090), ids[31:63])

    def test_retry_window_starts_at_puback_and_stored_events_leave_the_queue(self):
        self.connect_fake()
        with self.buf.conn as conn:
            conn.execute('UPDATE operational_events SET stored=1')
        ids = self.queue_events(3)
        self.assertEqual(self.event_batch_at(900), ids)
        self.info.is_published.return_value = True
        with patch.object(operational_events.time, 'time', return_value=950):
            self.pub.poll_publications()
        request = Mock(return_value={'ids': [ids[1]]})
        self.assertEqual(operational_events.confirm_from_cloud(request, self.buf.db_path), 1)
        self.assertEqual(self.event_batch_at(979.999), [])
        self.assertEqual(self.event_batch_at(980), [ids[0], ids[2]])

    def test_full_messages_advance_both_queues_and_release_the_reserved_slot(self):
        self.connect_fake()
        self.info.is_published.return_value = True
        with self.buf.conn as conn:
            conn.execute('UPDATE operational_events SET stored=1')
        old = self.queue_events(4)
        self.assertEqual(self.event_batch_at(900), old)
        waiting = []
        for turn, retry in enumerate(old):
            waiting.extend(self.queue_events(100))
            self.assertEqual(self.event_batch_at(1000 + 2 * turn), waiting[:99] + [retry])
            waiting = waiting[99:]
        waiting.extend(self.queue_events(96))
        self.assertEqual(self.event_batch_at(1008), waiting)
        self.assertEqual(self.event_batch_at(1010), [])

    def test_mixed_messages_reserve_bytes_for_the_oldest_retry(self):
        self.connect_fake()
        self.info.is_published.return_value = True
        with self.buf.conn as conn:
            conn.execute('UPDATE operational_events SET stored=1')
            old = [operational_events.append(conn, 'write.verified', data={'name': 'á' * 8000})
                   for _ in range(2)]
        self.assertEqual(self.event_batch_at(900), old)
        with conn:
            new = [operational_events.append(conn, 'write.verified', data={'name': 'á' * 7000})
                   for _ in range(6)]
        self.assertEqual(self.event_batch_at(1000), new[:3] + old[:1])
        self.assertEqual(self.event_batch_at(1002), new[3:] + old[1:])
        self.assertEqual(self.event_batch_at(1004), [])

    def test_queue_reads_use_the_existing_index_without_sorting(self):
        self.connect_fake()
        self.info.is_published.return_value = True
        with self.buf.conn as conn:
            conn.execute('UPDATE operational_events SET stored=1')
        old = self.queue_events(1)
        self.assertEqual(self.event_batch_at(900), old)
        new = self.queue_events(1)
        statements = []
        conn.set_trace_callback(statements.append)
        try:
            batch = self.event_batch_at(1000)
        finally:
            conn.set_trace_callback(None)
        reads = [sql for sql in statements if sql.startswith('SELECT') and 'FROM operational_events' in sql]
        self.assertTrue(reads)
        for sql in reads:
            plan = [row[3] for row in conn.execute('EXPLAIN QUERY PLAN ' + sql)]
            self.assertTrue(any('operational_events_queue' in step for step in plan), plan)
            self.assertFalse(any('TEMP B-TREE' in step for step in plan), plan)
        self.assertEqual(batch, new + old)

    def test_event_puback_follows_id_when_rowids_move_or_are_reused(self):
        self.connect_fake()
        conn = self.buf.conn
        with conn:
            conn.execute('UPDATE operational_events SET stored=1')
            ids = [operational_events.append(conn, 'write.verified', origin=2) for _ in range(3)]
        operational_events.publish(self.pub)
        batch = json.loads(self.pub.client.publish.call_args.args[1])['operational_events']
        self.assertEqual([item['event_id'] for item in batch], ids)
        self.assertTrue(all('rowid' not in item for item in batch))
        with closing(sqlite3.connect(self.buf.db_path)) as writer, writer:
            rows = dict(writer.execute('SELECT event_id,rowid FROM operational_events WHERE stored=0'))
            writer.execute('DELETE FROM operational_events WHERE event_id=?', (ids[1],))
            writer.execute('UPDATE operational_events SET rowid=? WHERE event_id=?', (rows[ids[1]], ids[0]))
            other = operational_events.append(writer, 'write.verified', origin=2)
            writer.execute('UPDATE operational_events SET rowid=? WHERE event_id=?', (rows[ids[0]], other))
        self.pub.poll_publications()
        self.assertEqual(conn.execute('SELECT sum(published) FROM operational_events WHERE stored=0').fetchone(), (0,))
        self.info.is_published.return_value = True
        self.pub.poll_publications()
        actual = dict(conn.execute('SELECT event_id,published FROM operational_events WHERE stored=0'))
        self.assertEqual(actual, {ids[0]: 1, ids[2]: 1, other: 0})
        self.assertEqual(conn.execute('SELECT last_published FROM operational_events WHERE event_id=?',
                                      (other,)).fetchone(), (0,))
        self.pub.client.publish.assert_called_once()

    def test_event_puback_rolls_back_whole_batch_and_retries_without_republishing(self):
        self.connect_fake()
        conn = self.buf.conn
        with conn:
            conn.execute('UPDATE operational_events SET stored=1')
            for _ in range(3):
                operational_events.append(conn, 'write.verified', origin=2)
        operational_events.publish(self.pub)
        self.info.is_published.return_value = True
        conn.execute("""CREATE TEMP TRIGGER fail_last BEFORE UPDATE OF published ON operational_events
            WHEN OLD.rowid=(SELECT max(rowid) FROM operational_events)
            BEGIN SELECT RAISE(ABORT, 'confirmation failed'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.pub.poll_publications()
        self.assertFalse(conn.in_transaction)
        status = 'SELECT published,last_published FROM operational_events WHERE stored=0'
        self.assertEqual(conn.execute(status).fetchall(), [(0, 0)] * 3)
        conn.execute('DROP TRIGGER fail_last')
        self.pub.poll_publications()
        confirmed = conn.execute(status).fetchall()
        self.assertEqual(len(confirmed), 3)
        self.assertTrue(all(published == 1 and stamp > 0 for published, stamp in confirmed))
        self.pub.client.publish.assert_called_once()

    def test_puback_stall_keeps_exact_batch_and_never_blocks_radio_loop(self):
        self.connect_fake()
        self.sample(1)
        self.pub.drain()
        self.sample(2)
        for _ in range(20):
            self.pub.drain_nbiot()
            self.pub.drain()
        telemetry = [call for call in self.pub.client.publish.call_args_list if call.args[0].endswith('/telemetry')]
        self.assertEqual(len(telemetry), 1)
        self.assertEqual(len(json.loads(telemetry[0].args[1])['samples']), 1)
        self.assertEqual(len(self.buf.fetch_pending(10)), 2)
        self.info.wait_for_publish.assert_not_called()
        self.info.is_published.return_value = True
        self.pub.drain_nbiot()
        self.assertEqual([r["seq"] for r in self.buf.fetch_pending(10)], [2])
        self.assertEqual(self.pub.n_pub_tel, 1)

    def test_timeout_and_disconnect_do_not_drop_unconfirmed_custody(self):
        self.connect_fake()
        self.sample(1)
        self.pub.drain()
        self.pub.connected = False
        with patch.object(publisher.time, "monotonic", return_value=10**12):
            self.pub.drain_nbiot()
        self.assertEqual(len(self.buf.fetch_pending(10)),1)
        self.pub.connected = True
        self.info.is_published.return_value = True
        self.pub.drain_nbiot()
        self.assertEqual(len(self.buf.fetch_pending(10)),0)

    @patch('gateway_metrics.publish')
    def test_fresh_broker_catalog_recovery_waits_for_the_target_tls_client(self, _publish_metrics):
        self.connect_fake()
        self.sample(1)
        self.pub.drain()
        old_client, old_ack = self.pub.client, self.info
        self.sample(2)
        old_ack.is_published.return_value = True
        operation, fingerprint = '1' * 32, 'f' * 64
        target = fingerprint, 'new.example.test', 8883
        arguments = (Path(self.tmp.name) / 'buffer.db', operation, self.pub.deployment, *target)
        stage_catalog_recovery(*arguments)
        self.pub._catalog_recovery_tls = (old_client, 'a' * 64, *target[1:])
        self.pub.drain_nbiot()
        self.pub.drain()
        old_client.publish.assert_called_once()
        self.assertEqual([row['seq'] for row in self.buf.fetch_pending()], [1, 2])
        self.assertEqual(self.buf.pending_catalog_recovery(self.pub.deployment), (operation, *target))

        self.connect_fake()
        self.pub._catalog_recovery_tls = (old_client, *target)
        self.pub.drain()
        self.pub.client.publish.assert_not_called()
        self.pub._catalog_recovery_tls = (self.pub.client, fingerprint, 'old.example.test', 8883)
        self.pub.drain()
        self.pub.client.publish.assert_not_called()

        self.pub._catalog_recovery_tls = (self.pub.client, *target)
        self.pub.drain()
        self.assertIsNone(self.buf.pending_catalog_recovery(self.pub.deployment))
        sent = self.pub.client.publish.call_args_list
        self.assertEqual([item.args[0].split('/', 4)[-1] for item in sent],
                         ['register/0011223344556677', 'telemetry'])
        self.assertEqual([sample['seq'] for sample in json.loads(sent[1].args[1])['samples']], [1, 2])
        self.info.is_published.return_value = True
        self.pub.drain_nbiot()
        self.assertEqual(self.buf.fetch_pending(), [])
        self.assertEqual(self.buf.conn.execute('SELECT published FROM identity_catalogs').fetchone()[0], 1)

        self.sample(3)
        stage_catalog_recovery(*arguments)
        self.pub.drain()
        self.assertIsNone(self.buf.pending_catalog_recovery(self.pub.deployment))
        self.assertEqual(self.buf.conn.execute('SELECT published FROM identity_catalogs').fetchone()[0], 1)
        self.assertEqual(self.pub.client.publish.call_count, 3)
        self.assertTrue(self.pub.client.publish.call_args.args[0].endswith('/telemetry'))

    def test_catalog_recovery_can_be_replaced_and_rearm_rolls_back_atomically(self):
        self.sample(1)
        database = Path(self.tmp.name) / 'buffer.db'
        first = '1' * 32, self.pub.deployment, 'a' * 64, 'old.example.test', 8883
        second = '2' * 32, self.pub.deployment, 'f' * 64, 'new.example.test', 8883
        stage_catalog_recovery(database, *first)
        stage_catalog_recovery(database, *second)
        with self.assertRaisesRegex(ValueError, 'catalog_recovery_operation_conflict'):
            stage_catalog_recovery(database, *first)
        self.assertFalse(self.buf.consume_catalog_recovery(*first))
        self.assertEqual(self.buf.pending_catalog_recovery(self.pub.deployment), (second[0], *second[2:]))
        self.buf.conn.execute('''CREATE TRIGGER reject_catalog_reset BEFORE UPDATE OF published ON identity_catalogs
            BEGIN SELECT RAISE(ABORT,'interrupted'); END''')
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'interrupted'):
            self.buf.consume_catalog_recovery(*second)
        self.assertEqual(self.buf.pending_catalog_recovery(self.pub.deployment), (second[0], *second[2:]))
        self.buf.conn.execute('DROP TRIGGER reject_catalog_reset')
        self.assertTrue(self.buf.consume_catalog_recovery(*second))
        self.assertFalse(self.buf.consume_catalog_recovery(*second))

    @patch('gateway_metrics.publish')
    def test_new_broker_releases_old_local_restore_hold_after_exact_catalog_ack(self, _publish_metrics):
        self.connect_fake()
        self.sample(1)
        database = Path(self.tmp.name) / 'buffer.db'
        db = self.buf.conn
        with db:
            db.execute('''INSERT INTO mqtt_inplace_catalog_recoveries(operation_id,origin,uid,tag)
                VALUES(?,2,'000000000002','0011223344556677')''', ('9' * 32,))
        preferences = database.with_name('preferences.json')
        preferences.write_text('{}')
        captured = capture_gateway(database.parent, database=database, preferences=preferences)
        with closing(sqlite3.connect(captured[DATABASE_MEMBER])) as portable:
            self.assertIsNone(portable.execute("SELECT 1 FROM sqlite_schema WHERE name='mqtt_inplace_catalog_recoveries'").fetchone())
            self.assertEqual(portable.execute('SELECT published FROM buffer').fetchall(), [(0,)])

        target = 'f' * 64, 'new.example.test', 8883
        stage_catalog_recovery(database, '1' * 32, self.pub.deployment, *target)
        self.pub._catalog_recovery_tls = (self.pub.client, 'a' * 64, *target[1:])
        self.pub.drain()
        self.pub.client.publish.assert_not_called()
        self.assertEqual(db.execute('SELECT state FROM mqtt_inplace_catalog_recoveries').fetchall(), [('pending',)])
        self.pub._catalog_recovery_tls = (self.pub.client, *target)
        self.pub.drain()
        self.assertEqual(db.execute('SELECT state FROM mqtt_inplace_catalog_recoveries').fetchall(), [('armed',)])
        self.pub.client.publish.assert_called_once()
        self.assertTrue(self.pub.client.publish.call_args.args[0].endswith('/register/0011223344556677'))
        self.info.is_published.return_value = True
        self.pub.drain()
        self.assertEqual(db.execute('SELECT state FROM mqtt_inplace_catalog_recoveries').fetchall(), [('consumed',)])
        self.assertEqual(self.pub.client.publish.call_count, 2)
        self.assertTrue(self.pub.client.publish.call_args.args[0].endswith('/telemetry'))
        self.pub.drain_nbiot()
        self.assertEqual(self.buf.fetch_pending(), [])

    @patch('gateway_metrics.publish')
    def test_inplace_restore_waits_for_each_colliding_historical_catalog_separately(self, _publish_metrics):
        self.connect_fake()
        origin, tag = 2, '0011223344556677'
        first, second, current = '000000000002', 'aabbccddee01', 'aabbccddee02'
        unrelated, other_tag = '000000000003', '1122334455667788'
        readings = [dict(id='temp', name='Temperatura', unit='C')]
        db = self.buf.conn

        def capture(node, uid, catalog_tag, seq):
            self.assertTrue(self.buf.accept(dict(origin_id=node, device_uid=uid, catalog_tag=catalog_tag,
                                                 boot_id=1, identity_verified=True, seq=seq, ts=1000 + seq,
                                                 reads=[21.0], frame_type=1, schema_version=4, hop_src=node, ttl=6),
                                            -50, 12))

        capture(origin, first, tag, 1)
        capture(origin, first, tag, 4)
        self.buf.mark_published([(origin, 1004, 4, first, 1)])
        for index, (retired, replacement) in enumerate(((first, second), (second, current)), start=1):
            with db:
                db.execute('UPDATE identity_bindings SET uid=? WHERE origin=?', (replacement, origin))
                db.execute('''INSERT INTO identity_node_replacements
                    (operation_id,deployment_id,origin,previous_uid,uid,owner,state,resolution_id,catalog_receipt_digest)
                    VALUES(?,?,?,?,?,?,'applied',?,?)''',
                           (f'{index:032x}', self.pub.deployment, origin, retired, replacement, 'test', index, 'a' * 64))
            self.assertTrue(self.buf.catalog_upsert(origin, dict(device_uid=replacement, catalog_tag=tag, boot_id=1,
                                                                 reads=readings)))
            if replacement == second:
                capture(origin, second, tag, 2)
        self.assertTrue(self.buf.catalog_upsert(3, dict(device_uid=unrelated, catalog_tag=other_tag, boot_id=1, reads=readings)))
        capture(3, unrelated, other_tag, 3)
        capture(origin, current, tag, 6)
        with db:
            db.execute('UPDATE identity_catalogs SET published=1')
            db.execute('UPDATE node_catalog SET published=1')
        sent = []

        def publish(topic, raw, **kwargs):
            acknowledgement = Mock(rc=0)
            acknowledgement.is_published.return_value = False
            sent.append((topic, json.loads(raw), acknowledgement))
            return acknowledgement

        self.pub.client.publish.side_effect = publish
        self.pub.drain()
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][0].endswith('/telemetry'))
        self.assertEqual([sample['seq'] for sample in sent[0][1]['samples']], [1, 2, 6, 3])
        restore = (Path(self.tmp.name) / 'buffer.db', 'b' * 32, self.pub.deployment)
        stage_inplace_catalog_recovery(*restore)
        self.assertEqual(db.execute('SELECT uid FROM identity_catalogs WHERE published=0').fetchall(), [])
        sent[0][2].is_published.return_value = True
        self.pub.drain_nbiot()
        self.assertEqual([row['seq'] for row in self.buf.fetch_pending()], [1, 2])
        capture(3, unrelated, other_tag, 5)
        self.pub.drain()
        unrelated_batch, = sent[1:]
        self.assertEqual([sample['seq'] for sample in unrelated_batch[1]['samples']], [5])
        stage_inplace_catalog_recovery(*restore)
        arm_inplace_catalog_recovery(*restore[:2])
        self.assertEqual(db.execute('SELECT uid FROM identity_catalogs WHERE published=0 ORDER BY uid').fetchall(),
                         [(first,), (second,)])
        self.pub.drain()
        first_catalog = sent[2]
        self.assertTrue(first_catalog[0].endswith('/register/' + tag))
        self.assertEqual(len(sent), 3)
        self.pub.drain()
        self.assertEqual(len(sent), 3)

        first_catalog[2].is_published.return_value = True
        unrelated_batch[2].is_published.return_value = True
        self.pub.drain()
        second_catalog, first_batch = sent[3:]
        self.assertEqual(second_catalog[0], first_catalog[0])
        seq_by_uid = {first: 1, second: 2}
        self.assertEqual([sample['seq'] for sample in first_batch[1]['samples']],
                         [seq_by_uid[first_catalog[1]['device_uid']]])
        first_uid = first_catalog[1]['device_uid']
        first_seq = seq_by_uid[first_uid]
        self.assertEqual(self.buf.mark_published([(origin, 1000 + first_seq, first_seq, first_uid, 1, 0)]), 0)
        stage_inplace_catalog_recovery(*restore)
        arm_inplace_catalog_recovery(*restore[:2])
        first_batch[2].is_published.return_value = True
        self.pub.drain()
        self.assertEqual(len(sent), 5)
        self.assertEqual([row['seq'] for row in self.buf.fetch_pending()],
                         [seq_by_uid[second_catalog[1]['device_uid']]])
        second_catalog[2].is_published.return_value = True
        self.pub.drain()
        self.assertEqual([sample['seq'] for sample in sent[5][1]['samples']],
                         [seq_by_uid[second_catalog[1]['device_uid']]])
        sent[5][2].is_published.return_value = True
        self.pub.drain_nbiot()
        stage_inplace_catalog_recovery(*restore)
        arm_inplace_catalog_recovery(*restore[:2])
        self.pub.drain()
        self.assertEqual(len(sent), 6)
        self.assertEqual(self.buf.fetch_pending(), [])
        self.assertEqual(db.execute('SELECT DISTINCT state FROM mqtt_inplace_catalog_recoveries').fetchall(), [('consumed',)])

    @patch('gateway_metrics.publish')
    def test_restore_lock_defers_publications_and_all_incoming_observations(self, publish_metrics):
        self.connect_fake()
        self.sample(1)
        self.pub.drain()
        self.sample(2)
        catalog = dict(schema_version='4.0', deployment_id=self.pub.deployment, node_id=2,
                       device_uid='000000000002', boot_id=1, catalog_tag='a' * 16,
                       frag_idx=0, frag_total=2, catalog_fragment='ff')
        message = types.SimpleNamespace(topic=f'{self.pub.topic_prefix}/2/register/{catalog["catalog_tag"]}/0',
                                        retain=False, payload=json.dumps(catalog).encode())
        with open_restore_lock(self.jobs, fcntl.LOCK_EX, create=True):
            self.pub._on_message(None, None, message)
            self.pub._on_message(None, None, self.message())
            self.info.is_published.return_value = True
            self.pub.drain()
            self.pub.drain_nbiot()
            self.assertEqual(self.pub.client.publish.call_count, 1)
            publish_metrics.assert_called_once_with(self.pub)
            self.assertEqual(self.pub.n_pub_tel, 0)
            self.assertEqual([row['seq'] for row in self.buf.fetch_pending()], [1, 2])
            self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM nbiot_last').fetchone()[0], 0)
            self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM identity_catalog_fragments').fetchone()[0], 0)

        self.pub.drain_nbiot()
        self.assertEqual(self.pub.n_pub_tel, 1)
        self.assertEqual([row['seq'] for row in self.buf.fetch_pending()], [2])
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM nbiot_last').fetchone()[0], 1)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM identity_catalog_fragments').fetchone()[0], 1)
        self.pub.drain()
        self.assertEqual(self.pub.client.publish.call_count, 2)
        self.assertEqual([sample['seq'] for sample in json.loads(self.pub.client.publish.call_args.args[1])['samples']], [2])

    @patch('gateway_metrics.publish')
    def test_restore_reconnect_preserves_confirmations_and_retries_only_unconfirmed_publications(self, _publish_metrics):
        self.connect_fake()
        old_client, new_client = self.pub.client, Mock()
        pending_catalog = Mock(rc=0)
        pending_catalog.is_published.return_value = False
        old_client.publish.side_effect = lambda topic, *_args, **_kwargs: (
            self.info if topic.endswith('/telemetry') else pending_catalog)
        new_client.publish.return_value = Mock(rc=0)
        new_client.publish.return_value.is_published.return_value = False

        def reconnect():
            self.pub.client = new_client
            self.pub.connected = True
            self.pub._credential_signature = ('new',)

        self.sample(1)
        with self.buf.conn:
            self.buf.conn.execute('UPDATE identity_catalogs SET published=0')
        self.pub.drain()
        self.assertEqual(old_client.publish.call_count, 2)
        self.pub._has_started = True
        self.pub._credential_signature = ('old',)
        with patch.object(self.pub, 'start', side_effect=reconnect) as start, \
                patch.object(self.pub, '_credentials', side_effect=(OSError(), ('new',), ('new',))) as credentials, \
                patch.object(publisher.time, 'monotonic', return_value=100) as clock:
            with open_restore_lock(self.jobs, fcntl.LOCK_EX, create=True):
                self.info.is_published.return_value = True
                self.pub.drain()
                self.pub.drain()
                start.assert_not_called()
                self.assertEqual(credentials.call_count, 1)
                old_client.disconnect.assert_not_called()
                clock.return_value = 106
                self.pub.drain()
                start.assert_called_once()
                self.assertEqual(old_client.mock_calls[-2:], [call.disconnect(), call.loop_stop()])
                self.pub.drain_nbiot()
                self.assertEqual(self.pub.n_pub_tel, 0)
                self.assertEqual(len(self.pub._publishing), 2)
                new_client.publish.assert_not_called()

            self.pub.drain_nbiot()
            self.assertEqual(self.pub.n_pub_tel, 1)
            self.assertEqual(self.buf.fetch_pending(), [])
            self.assertEqual(self.buf.conn.execute('SELECT published FROM identity_catalogs').fetchone()[0], 0)
            self.assertFalse(self.pub._publishing)
            self.pub.drain()
            clock.return_value = 112
            self.pub.drain()
            start.assert_called_once()
            new_client.publish.assert_called_once()
            self.assertTrue(new_client.publish.call_args.args[0].endswith('/register/0011223344556677'))

    @patch('gateway_metrics.publish')
    def test_restore_retries_tls_if_credential_files_change_during_start(self, _publish_metrics):
        self.sample(1)
        for fail_loading in (True, False):
            with self.subTest(fail_loading=fail_loading), tempfile.TemporaryDirectory(dir=self.tmp.name) as directory:
                root = Path(directory)
                certificate, key, authority = (root / name for name in ('client.pem', 'client.key', 'broker-ca.pem'))
                for path in (certificate, key, authority):
                    path.write_bytes(b'old')
                self.pub = publisher.MqttPublisher(self.buf)
                self.pub.certfile, self.pub.keyfile, self.pub.cafile = str(certificate), str(key), ''
                self.pub.authentication = 'client_certificate'
                self.pub._identity_service = Mock()
                self.connect_fake()
                self.pub.drain()
                self.pub._has_started = True
                self.pub._credential_signature = ('previous',)
                old_client, new_client, context = self.pub.client, Mock(), Mock()
                new_client.loop_start.return_value = publisher.mqtt.MQTT_ERR_SUCCESS

                def promote(path):
                    temporary = root / 'promoted'
                    temporary.write_bytes(b'complete')
                    temporary.replace(path)

                def load_chain(*_paths):
                    if fail_loading and certificate.read_bytes() == b'old':
                        promote(certificate)
                        raise publisher.ssl.SSLError('fixture_mixed_credentials')

                def prepare_network(*_args, **_kwargs):
                    if not fail_loading and authority.read_bytes() == b'old':
                        promote(authority)

                context.load_cert_chain.side_effect = load_chain
                new_client.connect_async.side_effect = prepare_network
                with patch.object(publisher.mqtt, 'Client', return_value=new_client, create=True), \
                        patch.object(publisher.mqtt, 'MQTTv311', 4, create=True), \
                        patch.object(publisher.ssl, 'create_default_context', return_value=context), \
                        patch.object(self.pub, '_connection', return_value=('gateway.example.test', 8883)), \
                        patch('cloud_client.certificate_identity',
                              return_value={'device_uid': self.pub.gateway_uid, 'fingerprint': 'f' * 64}), \
                        patch('mqtt_identity_service.api_configuration',
                              return_value=types.SimpleNamespace(deployment_id=self.pub.deployment)), \
                        patch.object(publisher.time, 'monotonic', return_value=100) as clock, \
                        open_restore_lock(self.jobs, fcntl.LOCK_EX, create=True):
                    self.pub.drain()
                    self.assertIsNone(self.pub.client)
                    self.assertIsNone(self.pub._credential_signature)
                    new_client.loop_start.assert_not_called()
                    old_client.disconnect.assert_called_once()
                    self.pub.drain()
                    context.load_cert_chain.assert_called_once()
                    clock.return_value = 106
                    self.pub.drain()
                    self.assertIs(self.pub.client, new_client)
                    self.assertEqual(self.pub._credential_signature, self.pub._credentials())
                    self.assertEqual(context.load_cert_chain.call_count, 2)
                    new_client.loop_start.assert_called_once()
                    new_client.publish.assert_not_called()

                self.pub.drain_nbiot()
                self.assertEqual([row['seq'] for row in self.buf.fetch_pending()], [1])

    def test_health_puback_confirms_only_the_message_in_flight(self):
        self.connect_fake()
        self.health(1, fault=2)
        self.health(2, probes=1)
        self.assertEqual(self.pub.client.publish.call_count, 1)
        self.info.is_published.return_value = True
        self.pub.poll_publications()
        self.assertEqual(self.pub.n_pub_hlt, 1)
        events = self.drain_health(2)
        self.assertEqual([e['fault'] for e in events], ['receptor mudo', 'ninguno'])
        self.assertEqual(self.pub.n_pub_hlt, 2)

    def test_old_catalog_puback_does_not_confirm_a_new_registration(self):
        self.connect_fake()
        self.buf.catalog_upsert(2,{"device_uid":"000000000002","catalog_tag":"0011223344556677","fw_version":"0.0.73","node_name":"Supernodo"})
        self.pub.drain()
        self.buf.catalog_upsert(2,{"device_uid":"000000000002","catalog_tag":"0011223344556677","fw_version":"0.0.74","node_name":"Supernodo"})
        self.info.is_published.return_value = True
        self.pub.poll_publications()
        self.assertEqual(len(self.buf.fetch_pending_catalogs()),1)
        self.pub.drain()
        self.pub.poll_publications()
        self.assertEqual(len(self.buf.fetch_pending_catalogs()),0)

    def message(self, retain=False, origin=2, source=1, samples=True):
        return types.SimpleNamespace(topic=f"{self.pub.topic_prefix}/{source}/telemetry", retain=retain,
            payload=json.dumps({"schema_version":"4.0","deployment_id":self.pub.deployment,"publisher_uid":"000000000001","publisher_boot":1,"samples":[{"origin":origin,"device_uid":f"{origin:012x}","boot_id":1,"catalog_tag":"0011223344556677","ts":990,"seq":0,"v":[21]}] if samples else []}).encode())

    def test_queue_overflow_is_reported_without_message_contents(self):
        response = types.SimpleNamespace(topic=f'{self.pub.topic_prefix}/1/cmd/response', retain=False,
            payload=json.dumps(dict(schema_version='4.0', deployment_id=self.pub.deployment,
                                    origin=2, detail='private-response')).encode())
        for queue, message in ((self.pub._command_q, response), (self.pub._nbiot_q, self.message())):
            with self.subTest(capacity=queue.maxlen):
                for _ in range(queue.maxlen):
                    self.pub._on_message(None, None, message)
                self.assertEqual(len(queue), queue.maxlen)
                with self.assertLogs(publisher.LOG, level='WARNING') as logs:
                    self.pub._on_message(None, None, message)
                self.assertEqual(len(queue), queue.maxlen)
                self.assertIn('event=', logs.output[0])
                self.assertNotIn('private-response', logs.output[0])

    def test_queue_delay_does_not_rejuvenate_observation(self):
        with patch.object(publisher.time, "time", return_value=1000):
            self.pub._on_message(None, None, self.message())
        with patch.object(publisher.time, "time", return_value=1030):
            self.pub.drain_nbiot()
        self.assertEqual(self.buf.conn.execute("SELECT recv_ts FROM nbiot_last").fetchone()[0], 1000)
        self.assertEqual(self.buf.conn.execute("SELECT mqtt_seen FROM node_status WHERE origin=1").fetchone()[0], 1000)

    def test_retained_empty_echo_and_invalid_publisher_do_not_confirm_activity(self):
        for args in ({"retain":True}, {"samples":False}, {"source":255}, {"source":0}):
            self.pub._on_message(None, None, self.message(**args))
        self.pub.drain_nbiot()
        self.assertEqual(self.buf.conn.execute("SELECT COUNT(*) FROM node_status").fetchone()[0], 0)

    def cellular_sample(self, ts, seq, values, **fields):
        message = self.message()
        body = json.loads(message.payload)
        sample = body['samples'][0]
        sample.update(ts=ts, seq=seq, v=values, path=[2, 1], path_at=ts, **fields)
        message.payload = json.dumps(body).encode()
        self.pub._on_message(None, None, message)
        self.pub.drain_nbiot()

    def lora_sample(self, ts, seq, values, **fields):
        sample = dict(origin_id=2, device_uid='000000000002', boot_id=1,
            catalog_tag='0011223344556677', ts=ts, seq=seq, reads=values, st=[0],
            frame_type=1, schema_version=0x40, hop_src=2, ttl=6, path=[2, 255],
            identity_verified=True)
        sample.update(fields)
        return self.buf.accept(sample, -50, 12)

    def test_matching_cellular_first_still_gives_gateway_lora_custody(self):
        value = struct.unpack('<f', struct.pack('<f', 21.234567))[0]
        decimal_value = float(f'{value:.9g}')
        self.assertNotEqual(decimal_value, value)
        self.cellular_sample(990, 5, [decimal_value])
        self.assertTrue(self.lora_sample(990, 5, [value]))
        self.assertFalse(self.lora_sample(990, 5, [value], hop_src=1, path=[2, 1, 255]))
        self.assertEqual(self.buf.fetch_pending(1)[0]['v'], [value])
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM sample_identity_conflicts').fetchone()[0], 0)
        routes = dict(self.buf.conn.execute('SELECT source, path_json FROM delivery_routes'))
        self.assertEqual(json.loads(routes['lora']), [2, 1, 255])
        self.assertEqual(json.loads(routes['nbiot']), [2, 1])

    def test_cellular_first_retains_original_and_rejects_conflicting_lora(self):
        self.cellular_sample(990, 5, [21.0], st=[0])
        self.assertIsNone(self.lora_sample(990, 5, [22.0]))
        self.assertEqual(self.buf.count(), 0)
        self.assertIsNone(self.buf.conn.execute("SELECT 1 FROM delivery_routes WHERE source='lora'").fetchone())
        self.assertEqual(json.loads(self.buf.conn.execute('SELECT reads_json FROM nbiot_last').fetchone()[0])['v'], [21.0])
        self.assertEqual(self.buf.conn.execute('SELECT origin,device_uid,boot_id,ts,seq FROM sample_identity_conflicts').fetchall(),
                         [(2, '000000000002', 1, 990, 5)])
        self.assertTrue(self.lora_sample(990, 5, [21.0]))
        self.assertEqual(self.buf.fetch_pending(1)[0]['v'], [21.0])

    def test_lora_first_rejects_cellular_changes_in_values_statuses_and_catalog(self):
        self.assertTrue(self.lora_sample(990, 5, [21.0]))
        tag = '8899aabbccddeeff'
        self.buf.catalog_upsert(2, dict(self.buf.catalog_get(2), catalog_tag=tag))
        for values, fields in (([22.0], {}), ([21.0], {'st': [0x31]}),
                               ([21.0], {'catalog_tag': tag}), ([21.0], {'catalog_tag': '0101010101010101'})):
            with self.subTest(values=values, fields=fields):
                self.cellular_sample(990, 5, values, **fields)
                self.assertIsNone(self.buf.conn.execute('SELECT 1 FROM nbiot_last').fetchone())
                self.assertIsNone(self.buf.conn.execute("SELECT 1 FROM delivery_routes WHERE source='nbiot'").fetchone())
        self.assertEqual(self.buf.conn.execute("SELECT COUNT(*) FROM identity_quarantine WHERE reason='sample_conflict'").fetchone()[0], 4)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM sample_identity_conflicts').fetchone()[0], 1)
        self.assertEqual(self.buf.fetch_pending(1)[0]['v'], [21.0])
        self.cellular_sample(990, 5, [21.0], st=[])
        self.assertEqual(json.loads(self.buf.conn.execute('SELECT reads_json FROM nbiot_last').fetchone()[0])['v'], [21.0])

    def test_cellular_evidence_survives_newer_sample_and_is_bounded(self):
        self.buf.max_entries = 2
        self.cellular_sample(990, 5, [21.0])
        self.cellular_sample(991, 6, [23.0])
        self.assertIsNone(self.lora_sample(990, 5, [22.0]))
        self.cellular_sample(992, 7, [24.0])
        self.assertEqual(self.buf.conn.execute('SELECT ts FROM nbiot_sample_evidence ORDER BY ts').fetchall(), [(991,), (992,)])
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM sample_identity_conflicts').fetchone()[0], 0)

    def test_legacy_last_cellular_record_can_detect_a_conflicting_lora_arrival(self):
        data = dict(device_uid='000000000002', boot_id=1, catalog_tag='0011223344556677',
                    v=[21], seq=5)
        self.buf.conn.execute('INSERT INTO nbiot_last VALUES (2,990,1000,?,1)', (json.dumps(data),))
        self.buf.conn.commit()
        self.assertIsNone(self.lora_sample(990, 5, [22.0]))
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM sample_identity_conflicts').fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
