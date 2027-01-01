"""Contrasta el intercambio RAW con SQLite y transportes simulados."""
import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import paho.mqtt.client as mqtt

import test_modbus_commands as legacy
import modbus_raw as wire
import protocol
import raw_commands
from modbus_command import catalog_tail
from mqtt_publisher import MqttPublisher


def frame(data):
    return bytes(data) + struct.pack('<H', wire.crc16(data))


class RawTests(unittest.TestCase):
    def setUp(self):
        self.fixture = legacy.CommandTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture
        self.c = self.f.buf.conn
        for node in (1, 2, 3):
            self.f.buf.catalog_upsert(node, dict(self.f.buf.catalog_get(node), raw_modbus=dict(signature=12, devices=[])))
        self.f.mqtt.deployment = '0000000000ff'
        self.request = frame([1, 3, 0, 0, 0, 2])
        self.body = wire.encode_request(1001, int(self.f.now) + 300, 12, self.request)
        self.c.execute('''INSERT INTO modbus_raw_requests(id,origin,device_uid,node_name,slave_id,signature,body,request_hex,created,expires,updated)
            VALUES(1001,1,'000000000001','Nodo',1,12,?,?,?,?,?)''', (self.body, self.request.hex(), self.f.now, int(self.f.now) + 300, self.f.now))
        self.c.commit()

    def result(self, state=1, response=None, bus=0):
        response = frame([1, 3, 4, 0, 123, 1, 200]) if response is None else response
        return struct.pack('<IIBBIH', 1001, wire.fingerprint(self.body), state, bus, 20, len(response)) + response

    def receive(self, result, **options):
        for part in wire.fragments(1001, result):
            raw_commands.receive(self.f.svc, 1, part, 'lora', path=[1, 2, 255], **options)

    def cellular(self):
        publisher = MqttPublisher(self.f.buf)
        publisher.enabled = publisher.connected = True
        publisher.client = Mock()
        publisher.client.publish.return_value = Mock(rc=mqtt.MQTT_ERR_SUCCESS)
        self.f.svc.ser = None
        self.f.svc.mqtt = publisher
        return publisher

    def delivery(self):
        return self.c.execute('''SELECT state,error,fragment_index,sent_at,modbus_status,duration_ms,response_hex
            FROM modbus_raw_requests WHERE id=1001''').fetchone()

    def test_integrated_frame_types_are_unique_and_match_node(self):
        from pathlib import Path
        import re
        node = (Path(__file__).resolve().parents[3] / 'nodo/src/protocol.h').read_text()
        values = {name: value for name, value in vars(protocol).items()
                  if name.startswith('FRAME_') and isinstance(value, int)}
        self.assertEqual(len(values), len(set(values.values())))
        for name, value in (('kFrameModbusRaw', protocol.FRAME_MODBUS_RAW),
                            ('kFrameModbusRawResult', protocol.FRAME_MODBUS_RAW_RESULT),
                            ('kFrameFwNetworkControl', protocol.FRAME_FW_NETWORK_CONTROL),
                            ('kFrameFwNetworkData', protocol.FRAME_FW_NETWORK_DATA),
                            ('kFrameFwNetworkResult', protocol.FRAME_FW_NETWORK_RESULT)):
            match = re.search(r'\b' + name + r' = (0x[0-9A-Fa-f]+);', node)
            self.assertIsNotNone(match, name)
            self.assertEqual(int(match.group(1), 16), value, name)

    def test_revised_catalog_blocks_pending_request_before_delivery(self):
        catalog = self.f.buf.catalog_get(1)
        self.c.execute('UPDATE modbus_raw_requests SET catalog_revision=?', (wire.catalog_revision(catalog),))
        self.f.buf.catalog_upsert(1, dict(catalog, writes=[dict(address=260)]))
        raw_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.delivery()[:2], ('rejected', 'catalog_changed'))
        self.assertFalse(self.f.sent)

    def test_lora_request_is_sent_only_once(self):
        raw_commands.tick(self.f.svc, self.f.now)
        for delay in (10, 20, 40, 200):
            raw_commands.tick(self.f.svc, self.f.now + delay)
        self.assertEqual(len(self.f.sent), 1)
        parsed = protocol._decode_payload_frame(self.f.sent[0])
        self.assertNotIn('error', parsed)
        self.assertEqual(parsed['frame_type'], protocol.FRAME_MODBUS_RAW)
        self.assertEqual(parsed['payload'][1:4], bytes([255, 2, 1]))
        self.assertEqual(parsed['payload'][4:], wire.fragments(1001, self.body)[0])

    def test_response_is_correlated_and_preserved(self):
        raw_commands.tick(self.f.svc, self.f.now)
        self.receive(self.result())
        row = self.c.execute('SELECT state,response_hex,duration_ms FROM modbus_raw_requests').fetchone()
        self.assertEqual(row, ('completed', frame([1, 3, 4, 0, 123, 1, 200]).hex().upper(), 20))

    def test_wrong_fingerprint_path_and_crc_do_not_complete_the_operation(self):
        raw_commands.tick(self.f.svc, self.f.now)
        invalid = bytearray(self.result()); invalid[4] ^= 1
        self.receive(bytes(invalid))
        broken = bytearray(frame([1, 3, 4, 0, 123, 1, 200])); broken[-1] ^= 1
        self.receive(self.result(response=broken))
        raw_commands.receive(self.f.svc, 1, wire.fragments(1001, self.result())[0], 'lora', path=[1, 3, 255])
        self.assertEqual(self.c.execute('SELECT state FROM modbus_raw_requests').fetchone()[0], 'sent')

    def test_cellular_response_checks_publisher_and_target_physical_identity(self):
        publisher = self.cellular()
        raw_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(json.loads(publisher.client.publish.call_args.args[1])['kind'], 'modbus_raw')
        envelope = dict(device_uid='000000000003', publisher_boot=1, target_uid='000000000001')
        fragment = wire.fragments(1001, self.result())[0]
        raw_commands.receive(self.f.svc, 1, fragment, 'nbiot', 3, {**envelope, 'target_uid': '000000000002'})
        self.assertEqual(self.c.execute('SELECT state FROM modbus_raw_requests').fetchone()[0], 'sent')
        raw_commands.receive(self.f.svc, 1, fragment, 'nbiot', 3, envelope)
        self.assertEqual(self.c.execute('SELECT state FROM modbus_raw_requests').fetchone()[0], 'completed')

    def test_two_raw_destinations_wait_for_puback_on_the_same_supernode(self):
        publisher = self.cellular()
        first = Mock(rc=mqtt.MQTT_ERR_SUCCESS)
        first.is_published.return_value = False
        publisher.client.publish.side_effect = [first, Mock(rc=mqtt.MQTT_ERR_SUCCESS)]
        now = self.f.now
        other_body = wire.encode_request(1002, int(now) + 300, 12, self.request)
        with self.c:
            self.c.execute("""INSERT INTO modbus_raw_requests
                (id,origin,device_uid,node_name,slave_id,signature,body,request_hex,created,expires,updated)
                VALUES(1002,2,'000000000002','Nodo 2',1,12,?,?,?,?,?)""",
                (other_body, self.request.hex(), now, int(now) + 300, now))
            self.c.execute('INSERT INTO delivery_routes VALUES(?,?,?,?,?,?,?,?)',
                           (2, 'nbiot', 3, int(now), 2, now, now, '[2,3]'))
        other_delivery = """SELECT state,error,fragment_index,sent_at,transport,publisher
            FROM modbus_raw_requests WHERE id=1002"""

        raw_commands.tick(self.f.svc, now)
        self.assertEqual(self.delivery()[:4], ('sent', None, 1, now))
        self.assertEqual(self.c.execute(other_delivery).fetchone(), ('queued', None, 0, 0, '', None))
        publisher.client.publish.assert_called_once()
        publisher.poll_publications()
        raw_commands.tick(self.f.svc, now + 2)
        publisher.client.publish.assert_called_once()

        first.is_published.return_value = True
        publisher.poll_publications()
        raw_commands.tick(self.f.svc, now + 3)
        raw_commands.tick(self.f.svc, now + 5)
        self.assertEqual(self.c.execute(other_delivery).fetchone(), ('sent', None, 1, now + 3, 'nbiot', 3))
        calls = publisher.client.publish.call_args_list
        self.assertEqual([call.args[0] for call in calls], [f'{publisher.topic_prefix}/3/cmd'] * 2)
        payloads = [json.loads(call.args[1]) for call in calls]
        self.assertEqual([payload['target_uid'] for payload in payloads], ['000000000001', '000000000002'])
        self.assertEqual([payload['path'] for payload in payloads], [[3, 2, 1], [3, 2]])
        self.assertEqual([bytes.fromhex(payload['fragment']) for payload in payloads],
                         [wire.fragments(1001, self.body)[0], wire.fragments(1002, other_body)[0]])
        self.assertFalse(self.f.sent)

    def test_full_paho_queue_rejects_first_fragment_without_reserving_it(self):
        publisher = self.cellular()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.max_queued_messages_set(1)
        buffered = client.publish('modulinkr/test/in-flight', 'test', qos=1)
        self.assertEqual(buffered.rc, mqtt.MQTT_ERR_NO_CONN)
        publisher.client = client

        raw_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.delivery(), ('rejected', 'delivery_unavailable', 0, 0, None, None, None))
        self.assertEqual(tuple(client._out_messages), (buffered.mid,))

    def test_paho_connection_race_keeps_reservation_and_allows_late_result(self):
        publisher = self.cellular()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        publisher.client = client

        raw_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.delivery(), ('uncertain', 'result_unconfirmed', 1, self.f.now, None, None, None))
        pending = list(client._out_messages.values())
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0].info.rc, mqtt.MQTT_ERR_NO_CONN)
        self.assertEqual(pending[0].topic, f'{publisher.topic_prefix}/3/cmd')
        raw_commands.tick(self.f.svc, self.f.now + 2)
        self.assertEqual(list(client._out_messages.values()), pending)

        envelope = dict(device_uid='000000000003', publisher_boot=1, target_uid='000000000001')
        raw_commands.receive(self.f.svc, 1, wire.fragments(1001, self.result())[0], 'nbiot', 3, envelope)
        self.assertEqual(self.delivery()[0], 'completed')

    def test_second_fragment_waits_for_puback_without_repeating_the_first(self):
        publisher = self.cellular()
        first = Mock(rc=mqtt.MQTT_ERR_SUCCESS)
        first.is_published.return_value = False
        publisher.client.publish.side_effect = [first, Mock(rc=mqtt.MQTT_ERR_SUCCESS)]
        self.body = wire.encode_request(1001, int(self.f.now) + 300, 12, frame([1, 65, *range(130)]))
        with self.c:
            self.c.execute('UPDATE modbus_raw_requests SET body=?', (self.body,))
        raw_commands.tick(self.f.svc, self.f.now)

        raw_commands.tick(self.f.svc, self.f.now + 2)
        self.assertEqual(self.delivery()[:4], ('sending', None, 1, self.f.now))
        publisher.client.publish.assert_called_once()
        first.is_published.return_value = True
        publisher.poll_publications()
        raw_commands.tick(self.f.svc, self.f.now + 4)
        raw_commands.tick(self.f.svc, self.f.now + 6)
        self.assertEqual(self.delivery()[:4], ('sent', None, 2, self.f.now + 4))
        fragments = [bytes.fromhex(json.loads(call.args[1])['fragment'])
                     for call in publisher.client.publish.call_args_list]
        self.assertEqual(fragments, wire.fragments(1001, self.body))

    def test_second_fragment_refusal_preserves_only_the_earlier_reservation(self):
        publisher = self.cellular()
        first = Mock(rc=mqtt.MQTT_ERR_SUCCESS)
        first.is_published.return_value = True
        publisher.client.publish.side_effect = [first, Mock(rc=mqtt.MQTT_ERR_QUEUE_SIZE)]
        self.body = wire.encode_request(1001, int(self.f.now) + 300, 12, frame([1, 65, *range(130)]))
        with self.c:
            self.c.execute('UPDATE modbus_raw_requests SET body=?', (self.body,))
        raw_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.delivery()[:4], ('sending', None, 1, self.f.now))

        publisher.poll_publications()
        raw_commands.tick(self.f.svc, self.f.now + 2)
        self.assertEqual(self.delivery(), ('uncertain', 'result_unconfirmed', 1, self.f.now, None, None, None))
        raw_commands.tick(self.f.svc, self.f.now + 4)
        self.assertEqual(publisher.client.publish.call_count, 2)

    def test_interrupted_publication_preserves_reservation_after_restart(self):
        first = self.cellular()
        first.client.publish.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            raw_commands.tick(self.f.svc, self.f.now)
        self.assertEqual(self.delivery()[:4], ('sent', None, 1, self.f.now))

        self.f.svc = SimpleNamespace(buf=self.f.buf, ser=None)
        restarted = self.cellular()
        raw_commands.tick(self.f.svc, self.f.now + 2)
        raw_commands.tick(self.f.svc, self.f.now + 331)
        self.assertEqual(self.delivery(), ('uncertain', 'result_unconfirmed', 1, self.f.now, None, None, None))
        restarted.client.publish.assert_not_called()

    def test_failed_publication_does_not_overwrite_a_correlated_result(self):
        publisher = self.cellular()
        envelope = dict(device_uid='000000000003', publisher_boot=1, target_uid='000000000001')
        result = wire.fragments(1001, self.result())[0]

        def receive_then_fail(*args, **kwargs):
            raw_commands.receive(self.f.svc, 1, result, 'nbiot', 3, envelope)
            raise OSError('mqtt_socket')

        publisher.client.publish.side_effect = receive_then_fail
        raw_commands.tick(self.f.svc, self.f.now)
        state, error, index, sent, bus, duration, response = self.delivery()
        self.assertEqual((state, error, index, sent, bus, duration), ('completed', None, 1, self.f.now, 0, 20))
        self.assertEqual(response, frame([1, 3, 4, 0, 123, 1, 200]).hex().upper())

    def test_fragmentation_preserves_full_size_and_rejects_corruption(self):
        body = bytes(range(256)) + bytes(16)
        parts = wire.fragments(42, body)
        assembly = wire.Assembly()
        self.assertIsNone(assembly.accept(parts[2]))
        self.assertIsNone(assembly.accept(parts[0]))
        self.assertEqual(assembly.accept(parts[1]), body)
        broken = bytearray(parts[0]); broken[-1] ^= 1
        with self.assertRaises(ValueError): assembly.accept(broken)

    def test_timeout_becomes_uncertain_without_resending(self):
        raw_commands.tick(self.f.svc, self.f.now)
        raw_commands.tick(self.f.svc, self.f.now + 331)
        self.assertEqual(len(self.f.sent), 1)
        self.assertEqual(self.c.execute('SELECT state,error FROM modbus_raw_requests').fetchone(), ('uncertain', 'result_unconfirmed'))
        self.receive(self.result())
        self.assertEqual(self.c.execute('SELECT state FROM modbus_raw_requests').fetchone()[0], 'completed')

    def test_known_function_ranges_and_crc_are_checked(self):
        self.assertFalse(wire.validate_request(self.request, 1))
        for request in (frame([0, 3, 0, 0, 0, 1]), frame([1, 3, 255, 255, 0, 2]), frame([1, 3, 0, 0, 0, 126])):
            with self.assertRaises(ValueError): wire.validate_request(request)
        self.assertTrue(wire.validate_request(frame([1, 65, *([0] * 252)])))

    def test_full_request_is_fragmented_without_repeating_a_sent_part(self):
        self.body = wire.encode_request(1001, int(self.f.now) + 300, 12, frame([1, 65, *([0] * 252)]))
        self.c.execute('UPDATE modbus_raw_requests SET body=?', (self.body,)); self.c.commit()
        raw_commands.tick(self.f.svc, self.f.now)
        for delay in (5.01, 9.99):
            raw_commands.tick(self.f.svc, self.f.now + delay)
            self.assertEqual(len(self.f.sent), 1)
        for delay in (11, 22, 40):
            raw_commands.tick(self.f.svc, self.f.now + delay)
        self.assertEqual(len(self.f.sent), 3)
        assembly = wire.Assembly()
        for packet in self.f.sent:
            parsed = protocol._decode_payload_frame(packet)
            self.assertLessEqual(len(parsed['payload']), 184)
            reconstructed = assembly.accept(parsed['payload'][4:])
        self.assertEqual(reconstructed, self.body)
        self.assertEqual(self.c.execute('SELECT state,fragment_index FROM modbus_raw_requests').fetchone(), ('sent', 3))

    def test_catalog_announces_devices_and_bus_signature(self):
        prefix = b'\x033.7C\x57\x01\x00\x55\x01\x00\x49\x01\x52\x01\x00'
        capability = b'\x58\x01' + struct.pack('<IB', 42, 1) + b'\x05\x04Pump'
        result = catalog_tail(prefix + capability, 0, [], [])
        self.assertEqual(result['raw_modbus'], dict(signature=42, devices=[dict(slave_id=5, name='Pump')]))
        with self.assertRaises(ValueError): catalog_tail(prefix + b'\x58\x01' + struct.pack('<IB', 42, 5), 0, [], [])

    def test_identity_change_after_acceptance_stops_waiting_as_if_the_target_were_current(self):
        raw_commands.tick(self.f.svc, self.f.now)
        self.c.execute("UPDATE modbus_raw_requests SET state='accepted'")
        self.c.execute("UPDATE identity_bindings SET uid='111111111111' WHERE origin=1")
        self.c.commit()
        raw_commands.tick(self.f.svc, self.f.now + 1)
        self.assertEqual(self.c.execute('SELECT state,error FROM modbus_raw_requests').fetchone(), ('uncertain', 'identity_unavailable'))
        self.assertEqual(len(self.f.sent), 1)


class CoordinatedTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        fixture = RawTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.svc, self.buf, self.c = fixture.f.svc, fixture.f.buf, fixture.c
        self.route = fixture.f.route
        self.route('lora', 255, [1, 255])
        self.buf.catalog_upsert(1, dict(self.buf.catalog_get(1), fw_version='0.0.98+0123456789ab', raw_modbus=dict(signature=12, devices=[])))
        self.wall, self.clock = fixture.f.now, 100.0
        self.svc.sf, self.svc.bw_khz, self.svc.baud = 7, 125, 115200
        self.svc.duty = SimpleNamespace(fits=lambda *_: True)
        self.svc._can_transmit_to_node = lambda *_: True
        self.svc._tx = self.transmit
        self.records = []
        self.body = wire.encode_request(1001, int(self.wall) + 300, 12, frame([1, 65, *range(130)]))
        self.c.execute('UPDATE modbus_raw_requests SET body=?', (self.body,))
        self.c.commit()
        clock = patch.object(raw_commands, 'time', SimpleNamespace(time=lambda: self.wall, monotonic=lambda: self.clock))
        clock.start()
        self.addCleanup(clock.stop)

    def transmit(self, packet, *, latest_start=None):
        self.assertTrue(latest_start is None or self.clock < latest_start)
        parsed = protocol._decode_payload_frame(packet, self.svc.sec_key)
        self.assertNotIn('error', parsed)
        self.records.append((parsed['frame_type'], parsed['payload'], latest_start, self.clock))

    def tick(self, elapsed=0):
        self.clock += elapsed
        self.wall += elapsed
        raw_commands.tick(self.svc)

    def query(self):
        self.assertEqual(self.records[-1][0], protocol.FRAME_MODBUS_RAW_QUERY)
        return raw_commands.QUERY.unpack(self.records[-1][1])

    def grant(self, received, *, delay=.25):
        identifier, checksum, _, size, ticket, _, _, _ = self.query()
        raw_commands.ready(self.svc, 1, raw_commands.READY.pack(identifier, checksum, size, ticket, received))
        self.tick(delay)

    def data(self):
        return [entry for entry in self.records if entry[0] == protocol.FRAME_MODBUS_RAW]

    def receive(self, part):
        raw_commands.receive(self.svc, 1, part, 'lora', path=[1, 255])

    def restart(self):
        from types import SimpleNamespace
        self.svc = SimpleNamespace(**{key: value for key, value in vars(self.svc).items() if not key.startswith('_raw_')})

    def result(self, status, bus=0, elapsed=0, response=b''):
        body = struct.pack('<IIBBIH', 1001, wire.fingerprint(self.body), status, bus, elapsed, len(response)) + response
        return wire.fragments(1001, body)

    def test_retry_uses_a_new_grant_and_only_the_reported_missing_fragment(self):
        self.tick()
        self.assertEqual(self.query(), (1001, wire.fingerprint(self.body), int(self.wall) + 300, len(self.body), 1, 0, 0, 0))
        self.grant(0)
        self.tick(4.9)
        self.assertEqual(len(self.records), 2)
        self.tick(.11)
        self.grant(1)
        self.tick(10.01)
        self.grant(1)
        self.tick(10.01)
        self.grant(3)
        payloads = [entry[1] for entry in self.data()]
        fragments = wire.fragments(1001, self.body)
        self.assertEqual(payloads, [bytes((2, 255, 1)) + fragments[i] for i in (0, 1, 1)])
        self.assertTrue(all(entry[2] is not None for entry in self.data()))
        self.assertEqual(self.c.execute('SELECT attempts FROM modbus_raw_delivery').fetchone()[0], bytes((1, 2, 0)))

    def test_new_grant_required_after_wrong_stale_or_replayed_ready(self):
        self.tick()
        identifier, checksum, _, size, ticket, _, _, _ = self.query()
        packet = raw_commands.READY.pack(identifier, checksum, size, ticket, 0)
        for origin, candidate in ((2, packet), (1, packet[:-1]), (1, raw_commands.READY.pack(77, checksum, size, ticket, 0)),
                                  (1, raw_commands.READY.pack(identifier, checksum ^ 1, size, ticket, 0)),
                                  (1, raw_commands.READY.pack(identifier, checksum, size + 1, ticket, 0)),
                                  (1, raw_commands.READY.pack(identifier, checksum, size, ticket + 1, 0)),
                                  (1, raw_commands.READY.pack(identifier, checksum, size, ticket, 4))):
            raw_commands.ready(self.svc, origin, candidate)
            self.tick()
        self.assertFalse(self.data())
        self.tick(1.99)
        raw_commands.ready(self.svc, 1, packet)
        self.tick()
        self.assertFalse(self.data())
        self.tick(1.1)
        self.assertEqual(self.query()[4], 2)
        raw_commands.ready(self.svc, 1, packet)
        self.tick()
        self.assertFalse(self.data())
        self.grant(0)
        raw_commands.ready(self.svc, 1, packet)
        self.tick()
        self.assertEqual(len(self.data()), 1)

    def test_refusal_before_serial_write_releases_only_the_current_attempt(self):
        self.tick()
        self.grant(0)
        self.tick(10.01)
        request = 'SELECT state,fragment_index,sent_at,updated FROM modbus_raw_requests'
        previous = self.c.execute(request).fetchone()
        for _ in range(raw_commands.MAX_DATA_ATTEMPTS):
            self.svc._tx = lambda packet, *, latest_start: False
            self.grant(1)
            self.assertEqual(self.c.execute(request).fetchone(), previous)
            self.assertEqual(self.c.execute('SELECT attempts FROM modbus_raw_delivery').fetchone()[0], bytes((1, 0, 0)))
            self.svc._tx = self.transmit
            self.tick(6)
        self.grant(1)
        self.assertEqual(self.c.execute('SELECT attempts FROM modbus_raw_delivery').fetchone()[0], bytes((1, 1, 0)))
        self.assertEqual(self.c.execute(request).fetchone()[:2], ('sent', 2))
        self.assertEqual(len(self.data()), 2)

    def test_serial_error_with_unknown_outcome_keeps_reservation_across_restart(self):
        self.tick()
        def interrupted(packet, *, latest_start):
            raise OSError('serial write interrupted')
        self.svc._tx = interrupted
        self.grant(0)
        self.svc._tx = self.transmit
        self.restart()
        self.tick()
        self.assertEqual(self.c.execute('SELECT attempts FROM modbus_raw_delivery').fetchone()[0], bytes((1, 0, 0)))
        self.assertEqual(self.c.execute('SELECT state,fragment_index,sent_at FROM modbus_raw_requests').fetchone(),
                         ('sending', 1, self.wall))
        self.tick(4.9)
        self.assertEqual(len(self.records), 1)
        self.tick(.2)
        self.grant(1)
        self.assertEqual(self.c.execute('SELECT attempts FROM modbus_raw_delivery').fetchone()[0], bytes((1, 1, 0)))

    def test_refused_send_preserves_terminal_result_received_after_reservation(self):
        self.tick()
        def refused(packet, *, latest_start):
            self.receive(self.result(8, bus=1, elapsed=501)[0])
            return False
        self.svc._tx = refused
        self.grant(0)
        self.assertEqual(self.c.execute('SELECT attempts FROM modbus_raw_delivery').fetchone()[0], bytes(3))
        self.assertEqual(self.c.execute('SELECT state,modbus_status,duration_ms FROM modbus_raw_requests').fetchone(),
                         ('uncertain', 1, 501))

    def test_duty_window_route_and_firmware_are_checked_at_consumption(self):
        self.tick()
        self.svc.duty.fits = lambda *_: False
        self.grant(0)
        self.svc.duty.fits = lambda *_: True
        self.svc._can_transmit_to_node = lambda *_: False
        self.tick(.05)
        self.svc._can_transmit_to_node = lambda *_: True
        self.svc._firmware_network_busy = True
        self.tick(.05)
        self.svc._firmware_network_busy = False
        self.route('lora', 255, [1, 2, 255])
        self.tick(.05)
        self.route('lora', 255, [1, 255])
        self.svc.sf = 8
        self.tick(.05)
        self.svc.sf = 7
        self.assertFalse(self.data())
        self.tick(.05)
        self.assertEqual(len(self.data()), 1)

    def test_restart_rejects_old_ticket_and_keeps_five_second_gap_despite_clock_step(self):
        self.tick()
        _, checksum, _, size, ticket, _, _, _ = self.query()
        stale = raw_commands.READY.pack(1001, checksum, size, ticket, 0)
        self.restart()
        self.tick(3.1)
        raw_commands.ready(self.svc, 1, stale)
        self.tick()
        self.assertFalse(self.data())
        self.grant(0)
        self.restart()
        self.wall += 40
        self.tick()
        self.tick(4.99)
        self.assertEqual(len(self.records), 3)
        self.tick(.02)
        self.grant(1)
        self.assertGreaterEqual(self.data()[1][3] - self.data()[0][3], 5)

    def test_result_only_survives_restart_and_preserves_partial_result_across_acceptance(self):
        self.tick()
        self.grant(0)
        self.tick(10.01)
        self.grant(1)
        response = frame([1, 65, *range(180)])
        parts = self.result(1, elapsed=41, response=response)
        self.receive(parts[0])
        self.receive(self.result(0)[0])
        self.tick(4)
        self.assertEqual(self.query()[5:], (1, struct.unpack_from('<I', parts[0], 4)[0], 1))
        self.restart()
        self.tick(6)
        self.assertEqual(self.query()[5:], (1, 0, 0))
        self.grant(0)
        self.assertEqual(len(self.data()), 2)
        self.receive(parts[1])
        self.receive(self.result(0)[0])
        self.tick(6)
        self.assertEqual(self.query()[5:], (1, struct.unpack_from('<I', parts[0], 4)[0], 2))
        self.receive(parts[0])
        self.assertEqual(self.c.execute('SELECT state,response_hex,duration_ms FROM modbus_raw_requests').fetchone(),
                         ('completed', response.hex().upper(), 41))

    def test_uncertain_after_reboot_has_no_fictitious_bus_measurement(self):
        self.tick()
        self.grant(0)
        self.receive(self.result(8)[0])
        self.assertEqual(self.c.execute('SELECT state,modbus_status,duration_ms,response_hex FROM modbus_raw_requests').fetchone(),
                         ('uncertain', None, None, None))
        self.receive(self.result(8, bus=1, elapsed=501)[0])
        self.receive(self.result(8)[0])
        self.assertEqual(self.c.execute('SELECT state,modbus_status,duration_ms FROM modbus_raw_requests').fetchone(),
                         ('uncertain', 1, 501))

    def test_damage_to_result_clears_the_mask_for_recovery(self):
        self.tick()
        self.grant(0)
        parts = self.result(1, elapsed=41, response=frame([1, 65, *range(180)]))
        damaged = bytearray(parts[1])
        damaged[-1] ^= 1
        self.receive(parts[0])
        self.receive(damaged)
        self.tick(4)
        self.assertEqual(self.query()[5:], (1, 0, 0))
        for part in parts:
            self.receive(part)
        self.assertEqual(self.c.execute('SELECT state FROM modbus_raw_requests').fetchone()[0], 'completed')

    def test_exhausted_data_and_query_budgets_are_bounded(self):
        self.tick()
        for _ in range(4):
            self.grant(1)
            self.tick(10.01)
        self.assertEqual(len(self.data()), 3)
        self.c.execute('UPDATE modbus_raw_delivery SET ticket=?', (raw_commands.MAX_QUERIES,))
        self.c.commit()
        self.restart()
        count = len(self.records)
        self.tick(20)
        self.tick(20)
        self.assertEqual(len(self.records), count)
        self.tick(400)
        self.assertEqual(self.c.execute('SELECT state,error FROM modbus_raw_requests').fetchone(), ('uncertain', 'result_unconfirmed'))

    def test_absent_radio_reply_expires_without_assuming_data_was_sent(self):
        self.tick()
        self.tick(331)
        self.assertFalse(self.data())
        self.assertEqual(self.c.execute('SELECT state,error FROM modbus_raw_requests').fetchone(), ('rejected', 'request_expired'))

    def test_legacy_transmission_failure_does_not_report_success(self):
        self.svc.sf = 8
        self.svc._tx = lambda packet: False
        with self.assertLogs(raw_commands.LOG, 'INFO') as logs:
            self.tick()
        self.assertTrue(any('raw.fragment_not_sent' in item for item in logs.output))
        self.assertFalse(any('raw.fragment_sent' in item for item in logs.output))
        self.assertEqual(self.c.execute('SELECT state FROM modbus_raw_requests').fetchone()[0], 'uncertain')
