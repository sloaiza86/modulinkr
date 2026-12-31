"""Comprueba escrituras, respaldo automático y resultados sin dispositivos físicos."""
import json
import struct
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

SERVICE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SERVICE))
import protocol
import node_commands
from mqtt_publisher import PublicationOutcome
from buffer import GatewayBuffer
import identity
from operational_events import install_operation_triggers
from modbus_command import encode_request, fingerprint, validate_ui

TARGET_UID = '000000000001'
PUBLISHER_UID = '000000000003'


def action(**values):
    return {**dict(id='setpoint',device=0,signature=123,function='write_multiple_registers',
                   type='uint32',count=2,scale=1.0,offset=0.0,unit='V',address=10,byte_order='ABCD'), **values}


class CommandTests(unittest.TestCase):
    def test_description_survives_catalog_validation_without_changing_the_request(self):
        definition=action()
        expected=encode_request(1000,2000,definition,4)
        for description in ('Selecciona el filtro.', '', 'á'*100, None):
            ui=dict(description=description)
            self.assertEqual(validate_ui(definition,ui),ui)
            self.assertEqual(encode_request(1000,2000,{**definition,'ui':ui},4),expected)
        for description in (False,3,[],{}):
            with self.assertRaises(ValueError):validate_ui(definition,dict(description=description))

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.buf=GatewayBuffer(str(Path(self.tmp.name)/'buffer.db'));self.addCleanup(self.buf.close)
        self.now=time.time();self.sent=[];self.cell=[]
        self.mqtt=types.SimpleNamespace(connected=True,publish_command_outcome=lambda pub,body:self.cell.append((pub,json.loads(body))) or PublicationOutcome.QUEUED)
        self.svc=types.SimpleNamespace(buf=self.buf,ser=object(),mqtt=self.mqtt,radio_tx_available_at=0,net_id=1,max_ttl=15,sec_key=None,
            _next_gw_seq=lambda:1,_gw_sec_ts=lambda:1000,_tx=self.record_transmission,migration_radio_profile='nuevo',mig=None,bcast=None,quiet=None)
        for n in (1,2,3,255): identity.observe(self.buf.conn,n,f"{n:012x}",1)
        self.buf.conn.commit()
        for n in (1,2,3):
            self.buf.catalog_upsert(n, dict(write_capable=True, writes=[action()], reads=[], class_='C',
                                           fw_version='0.0.113', device_uid=f'{n:012x}', boot_id=1))
        self.body=encode_request(1000,int(self.now)+300,action(),4294967295)
        self.buf.conn.execute('INSERT INTO modbus_commands(id,origin,device,device_uid,action,action_json,value_json,body,created,expires,updated) VALUES(1000,1,0,?,?,?,?,?,?,?,?)',
                              (TARGET_UID,'setpoint',json.dumps(action()),'4294967295',self.body,self.now,int(self.now)+300,self.now));self.buf.conn.commit()
        self.route('lora',255,[1,2,255]);self.route('nbiot',3,[1,2,3])

    def record_transmission(self, frame, *, expected_destination_uid=None):
        if frame[protocol.OFF_FRAME_TYPE] == protocol.FRAME_MODBUS_WRITE:
            self.assertEqual(expected_destination_uid, TARGET_UID)
        self.sent.append(frame)

    def result(self, **fields):
        result = dict(id=1000, fingerprint=fingerprint(self.body), status=1,
                      modbus_status=0, exception=0, target_uid=TARGET_UID,
                      device_uid=PUBLISHER_UID, publisher_boot=1)
        return {**result, **fields}

    def route(self,source,publisher,path):
        if source == 'lora':
            self.route_counter = getattr(self, 'route_counter', 0) + 1
            hop = path[-2]
            boot, = self.buf.conn.execute('SELECT boot FROM identity_bindings WHERE origin=1').fetchone()
            self.buf.learn_lora_return_route(dict(
                identity_verified=True, origin_id=1, hop_src=hop, hop_dst=255, dest_id=255,
                device_uid=TARGET_UID, boot_id=boot, tx_uid=f'{hop:012x}', tx_boot=boot if hop == 1 else 1,
                tx_counter=self.route_counter, path=path), self.now)
            return
        self.buf.conn.execute('INSERT OR REPLACE INTO delivery_routes VALUES(?,?,?,?,?,?,?,?)',(1,source,publisher,int(self.now),1,self.now,self.now,json.dumps(path)))
        self.buf.conn.commit()

    def state(self):
        return self.buf.conn.execute('SELECT state,transport,attempts FROM modbus_commands').fetchone()

    def test_lora_is_primary_and_uses_inverse_observed_path(self):
        node_commands.tick(self.svc,self.now)
        self.assertEqual(self.state(),('sent','lora',1));self.assertFalse(self.cell)
        parsed=protocol._decode_payload_frame(self.sent[0]);self.assertNotIn('error',parsed)
        self.assertEqual(parsed['frame_type'],protocol.FRAME_MODBUS_WRITE)
        self.assertEqual(parsed['hop_dst'],2);self.assertEqual(parsed['payload'][1:4],bytes([255,2,1]))
        self.assertEqual(parsed['payload'][4:],self.body)

    def test_no_radio_uses_cellular_with_the_same_request(self):
        self.svc.ser=None;node_commands.tick(self.svc,self.now)
        self.assertEqual(self.state(),('sent','nbiot',1));self.assertFalse(self.sent)
        self.assertEqual(self.cell[0][0],3);self.assertEqual(self.cell[0][1]['path'],[3,2,1])
        self.assertEqual(bytes.fromhex(self.cell[0][1]['body']),self.body)
        self.assertEqual(self.cell[0][1]['target_uid'],TARGET_UID)
        self.assertEqual(self.cell[0][1]['destination_uid'],PUBLISHER_UID)

    def test_lora_exhaustion_changes_transport_without_new_id(self):
        for step in range(4):node_commands.tick(self.svc,self.now+step*11)
        self.assertEqual(len(self.sent),3);self.assertEqual(len(self.cell),1)
        self.assertEqual(self.state(),('sent','nbiot',4));self.assertEqual(bytes.fromhex(self.cell[0][1]['body']),self.body)

    def test_cellular_requires_a_publisher_that_can_identify_the_executor(self):
        self.svc.ser = None
        for node in (1, 3):
            self.buf.catalog_upsert(node, {**self.buf.catalog_get(node), 'fw_version': '0.0.112'})
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('queued', '', 0))
        self.assertFalse(self.cell)
        self.buf.catalog_upsert(3, {**self.buf.catalog_get(3), 'fw_version': '0.0.113+0123456789ab'})
        identity.observe(self.buf.conn, 3, PUBLISHER_UID, 2)
        self.buf.conn.commit()
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('queued', '', 0))
        self.assertFalse(self.cell)
        self.buf.catalog_upsert(3, {**self.buf.catalog_get(3), 'boot_id': 2})
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('sent', 'nbiot', 1))

    def test_mqtt_delivery_is_not_execution_confirmation(self):
        self.svc.ser=None;node_commands.tick(self.svc,self.now)
        result=self.result(status=0)
        node_commands.receive(self.svc,1,result,'nbiot',3);self.assertEqual(self.state()[0],'accepted')
        result['status']=1;node_commands.receive(self.svc,1,result,'nbiot',3);self.assertEqual(self.state()[0],'confirmed')
        result['status']=0;node_commands.receive(self.svc,1,result,'nbiot',3);self.assertEqual(self.state()[0],'confirmed')

    def test_wrong_origin_fingerprint_and_publisher_are_ignored(self):
        self.svc.ser=None;node_commands.tick(self.svc,self.now)
        result=self.result()
        node_commands.receive(self.svc,2,result,'nbiot',3);self.assertEqual(self.state()[0],'sent')
        node_commands.receive(self.svc,1,result,'nbiot',2);self.assertEqual(self.state()[0],'sent')
        result['fingerprint']^=1;node_commands.receive(self.svc,1,result,'nbiot',3);self.assertEqual(self.state()[0],'sent')

    def test_cellular_result_requires_both_uids_and_the_verified_publisher_boot(self):
        self.svc.ser = None
        node_commands.tick(self.svc, self.now)
        for fields in ({'target_uid': None}, {'target_uid': PUBLISHER_UID},
                       {'device_uid': TARGET_UID}, {'publisher_boot': 2},
                       {'publisher_boot': True}, {'publisher_boot': '1'}):
            with self.subTest(fields=fields):
                node_commands.receive(self.svc, 1, self.result(**fields), 'nbiot', 3)
                self.assertEqual(self.state()[0], 'sent')
        identity.observe(self.buf.conn, 3, PUBLISHER_UID, 2)
        self.buf.conn.commit()
        node_commands.receive(self.svc, 1, self.result(), 'nbiot', 3)
        self.assertEqual(self.state()[0], 'sent')
        node_commands.receive(self.svc, 1, self.result(publisher_boot=2), 'nbiot', 3)
        self.assertEqual(self.state()[0], 'confirmed')

    def test_reassigned_publisher_cannot_confirm_an_attempt_addressed_to_its_predecessor(self):
        self.svc.ser = None
        node_commands.tick(self.svc, self.now)
        replacement = '000000000030'
        self.buf.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=3', (replacement,))
        self.buf.conn.commit()
        node_commands.receive(self.svc, 1, self.result(device_uid=replacement), 'nbiot', 3)
        self.assertEqual(self.state()[0], 'sent')

    def test_reassigned_target_is_neither_resent_nor_confirmed(self):
        install_operation_triggers(self.buf.conn)
        self.buf.conn.commit()
        node_commands.tick(self.svc, self.now)
        replacement = '000000000010'
        self.buf.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=1', (replacement,))
        self.buf.conn.commit()
        node_commands.receive(self.svc, 1, self.result(), 'lora', target_uid=replacement)
        self.assertEqual(self.state()[0], 'sent')
        node_commands.tick(self.svc, self.now + 11)
        self.assertEqual(self.state(), ('unconfirmed', 'lora', 1))
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(self.cell)
        history = self.buf.conn.execute("SELECT DISTINCT device_uid FROM operational_events WHERE code LIKE 'write.%'").fetchall()
        self.assertEqual(history, [(TARGET_UID,)])

    def test_legacy_active_order_is_not_bound_to_the_current_node(self):
        self.buf.conn.execute('UPDATE modbus_commands SET device_uid=NULL')
        self.buf.conn.commit()
        node_commands.tick(self.svc, self.now)
        node_commands.receive(self.svc, 1, self.result(), 'lora', target_uid=TARGET_UID)
        self.assertEqual(self.state(), ('unconfirmed', '', 0))
        self.assertFalse(self.sent or self.cell)

    def test_late_lora_result_is_accepted_even_after_cellular_fallback(self):
        for step in range(4):
            node_commands.tick(self.svc, self.now + step * 11)
        self.assertEqual(self.state(), ('sent', 'nbiot', 4))
        node_commands.receive(self.svc, 1, self.result(), 'lora', target_uid=TARGET_UID)
        self.assertEqual(self.state()[0], 'confirmed')

    def test_accepted_command_only_queries_the_original_result(self):
        node_commands.tick(self.svc, self.now)
        node_commands.receive(self.svc, 1, self.result(status=0), 'lora', target_uid=TARGET_UID)
        node_commands.tick(self.svc, self.now + 11)
        query = protocol._decode_payload_frame(self.sent[1])['payload'][4:]
        self.assertEqual(struct.unpack('<4sIII', query), (b'MLQ1', 1000, int(self.now)+41, fingerprint(self.body)))
        self.assertEqual(self.state(), ('accepted', 'lora', 1))
        self.assertEqual(self.buf.conn.execute('SELECT body FROM modbus_commands').fetchone()[0], self.body)
        node_commands.receive(self.svc, 1, self.result(), 'lora', target_uid=TARGET_UID)
        node_commands.tick(self.svc, self.now + 22)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.state()[0], 'confirmed')

    def test_cellular_reconnect_after_expiry_asks_once_without_reopening_order(self):
        self.svc.ser = None
        node_commands.tick(self.svc, self.now)
        self.mqtt.connected = False
        node_commands.tick(self.svc, self.now+340)
        self.assertEqual(self.state(), ('unconfirmed', 'nbiot', 1))
        self.now += 600
        self.route('nbiot', 3, [1,2,3])
        self.mqtt.connected = True
        node_commands.tick(self.svc, self.now)
        node_commands.tick(self.svc, self.now+11)
        self.assertEqual(len(self.cell), 2)
        message = self.cell[-1][1]
        self.assertEqual(message['target_uid'], TARGET_UID)
        self.assertEqual(struct.unpack('<4sIII', bytes.fromhex(message['body'])),
                         (b'MLQ1', 1000, int(self.now)+30, fingerprint(self.body)))
        self.assertEqual(self.state(), ('unconfirmed', 'nbiot', 1))
        node_commands.receive(self.svc, 1, self.result(fingerprint=42), 'nbiot', 3)
        self.assertEqual(self.state()[0], 'unconfirmed')
        node_commands.receive(self.svc, 1, self.result(), 'nbiot', 3)
        self.assertEqual(self.state()[0], 'confirmed')

    def test_status_query_keeps_publisher_if_lora_returns(self):
        radio = self.svc.ser
        self.svc.ser = None
        node_commands.tick(self.svc, self.now)
        node_commands.receive(self.svc, 1, self.result(status=0), 'nbiot', 3)
        self.svc.ser = radio
        node_commands.tick(self.svc, self.now + 11)
        self.assertFalse(self.sent)
        self.assertEqual(bytes.fromhex(self.cell[-1][1]['body'])[:4], b'MLQ1')
        node_commands.receive(self.svc, 1, self.result(), 'nbiot', 3)
        self.assertEqual(self.state(), ('confirmed', 'nbiot', 1))

    def test_expired_in_flight_never_resends_the_value(self):
        node_commands.tick(self.svc, self.now)
        self.now += 305
        self.route('lora', 255, [1,2,255])
        node_commands.tick(self.svc, self.now)
        query = protocol._decode_payload_frame(self.sent[-1])['payload'][4:]
        self.assertEqual(query[:4], b'MLQ1')
        node_commands.tick(self.svc, self.now+31)
        self.assertEqual(self.state(), ('unconfirmed', 'lora', 1))

    def test_expiry_and_late_confirmed_result(self):
        node_commands.tick(self.svc,self.now+340);self.assertEqual(self.state()[0],'unconfirmed');self.assertFalse(self.sent)
        node_commands.receive(self.svc,1,self.result(),'lora',target_uid=TARGET_UID)
        self.assertEqual(self.state()[0],'confirmed')

    def test_stale_routes_are_not_available(self):
        self.svc.ser=None;node_commands.tick(self.svc,self.now+150);self.assertFalse(self.cell)

    def test_old_relay_blocks_this_protocol(self):
        self.buf.catalog_upsert(2,dict(writes=[],reads=[]));node_commands.tick(self.svc,self.now)
        self.assertFalse(self.sent);self.assertFalse(self.cell)

    def test_ota_pauses_writes_without_consuming_attempts(self):
        self.svc.bcast={'active':True};node_commands.tick(self.svc,self.now)
        self.assertEqual(self.state(),('queued','',0));self.assertFalse(self.sent)

    def test_new_operation_returns_to_lora_after_recovery(self):
        self.svc.ser=None;node_commands.tick(self.svc,self.now)
        node_commands.receive(self.svc,1,self.result(),'nbiot',3)
        body=encode_request(1001,int(self.now)+300,action(),15)
        self.buf.conn.execute('INSERT INTO modbus_commands(id,origin,device,device_uid,action,action_json,value_json,body,created,expires,updated) VALUES(1001,1,0,?,?,?,?,?,?,?,?)',
                              (TARGET_UID,'setpoint',json.dumps(action()),'15',body,self.now,int(self.now)+300,self.now));self.buf.conn.commit()
        self.svc.ser=object();node_commands.tick(self.svc,self.now)
        self.assertEqual(len(self.sent),1)

    def test_changed_action_is_rejected_before_any_transport(self):
        for writes in ([], [action(id='setpt2')], [action(device=1)], [action(unit='mV')],
                       [action(address=20)], [action(scale=2.0)], [action(signature=456)],
                       [action(ui={'max': 10})]):
            with self.subTest(writes=writes):
                self.buf.conn.execute("UPDATE modbus_commands SET state='queued'")
                self.buf.catalog_upsert(1, {**self.buf.catalog_get(1), 'writes': writes})
                node_commands.tick(self.svc, self.now)
                self.assertEqual(self.state(), ('rejected', '', 0))
        self.assertFalse(self.sent or self.cell)
        self.assertEqual(self.buf.conn.execute('SELECT body FROM modbus_commands').fetchone()[0], self.body)

    def test_retains_order_after_catalog_reorder_and_display_rename(self):
        self.buf.catalog_upsert(1, {**self.buf.catalog_get(1), 'writes': [
            action(id='reset', signature=456), action(name='Tensión de consigna', device_name='Equipo renombrado', read_channels=[2]),
        ]})
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('sent', 'lora', 1))
        self.assertEqual(protocol._decode_payload_frame(self.sent[0])['payload'][4:], self.body)

    def test_waits_for_verified_catalog_of_new_boot_before_sending(self):
        identity.observe(self.buf.conn, 1, TARGET_UID, 2)
        self.buf.conn.commit()
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('queued', '', 0))
        self.assertFalse(self.sent or self.cell)
        self.buf.catalog_upsert(1, {**self.buf.catalog_get(1), 'boot_id': 2})
        self.svc.mqtt = None
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('queued', '', 0))
        self.route('lora', 255, [1, 2, 255])
        node_commands.tick(self.svc, self.now)
        self.assertEqual(self.state(), ('sent', 'lora', 1))

    def test_stops_retry_on_catalog_change_and_reconciles_late_result(self):
        node_commands.tick(self.svc, self.now)
        node_commands.receive(self.svc, 1, self.result(status=0), 'lora', target_uid=TARGET_UID)
        self.assertEqual(self.state(), ('accepted', 'lora', 1))
        self.buf.catalog_upsert(1, {**self.buf.catalog_get(1), 'writes': [action(unit='mV')]})
        node_commands.tick(self.svc, self.now + 11)
        self.assertEqual(self.state(), ('unconfirmed', 'lora', 1))
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(self.cell)
        node_commands.receive(self.svc, 1, self.result(status=0), 'lora', target_uid=TARGET_UID)
        self.assertEqual(self.state(), ('unconfirmed', 'lora', 1))
        node_commands.receive(self.svc, 1, self.result(), 'lora', target_uid=TARGET_UID)
        self.assertEqual(self.state(), ('confirmed', 'lora', 1))

    def test_boolean_pack_and_numeric_precision(self):
        coil=dict(id='relay',device=0,signature=44,function='write_multiple_coils',type=None,count=9)
        raw=encode_request(1,1000,coil,[True,False,True,True,False,False,False,True,True])
        self.assertEqual(raw[23:],bytes((141,1)))
        self.assertEqual(struct.unpack('<d',self.body[23:])[0],4294967295)
        for bad in (True,4294967296,1.5,float('nan'),float('inf')):
            with self.assertRaises(ValueError):encode_request(1,1000,action(),bad)

    def test_current_catalog_and_truncated_development_catalog_are_distinguished(self):
        def string(s):return bytes([len(s)])+s.encode()
        prefix=string('0.0.79')+string('Nodo')+b'\0\1'+string('setpoint')+string('Consigna')+string('V')+string('3.3')+b'C'
        extended=prefix+bytes([0x57,1,1])+struct.pack('<BBBBIff',0,16,2,2,123,1,0)+string('Motor')
        extended+=bytes((0x55,1,1))+struct.pack('<HBBIH',0,1,0,0,0)+bytes((0x49,1,0x52,1,0))
        cat=protocol.parse_catalog(extended);self.assertTrue(cat['write_capable']);self.assertEqual(cat['writes'][0]['device_name'],'Motor')
        self.assertIn('error',protocol.parse_catalog(prefix))
        self.assertIn('error',protocol.parse_catalog(extended[:-1]))

    def test_wire_catalog_reads_require_scalar_width_and_stay_within_address_space(self):
        prefix = (b'\x060.0.79\x04Nodo\x01\x02rd\x06Medida\x00\x00'
                  b'\x033.8C\x57\x01\x00\x55\x01\x00\x49\x01\x52\x01\x01')

        def catalog(function, address, quantity, value_type, order):
            descriptor = struct.pack('<BBBHBBBff', 0, 1, function, address, quantity, value_type, order, 1, 0)
            return protocol.parse_catalog(prefix + descriptor + b'null\x04\x00L\x01')

        for function, address, quantity, value_type, order in (
                (1, 65535, 1, 0, 0), (2, 65535, 1, 0, 0),
                (3, 65535, 1, 1, 0), (4, 65534, 2, 4, 1)):
            with self.subTest(valid=True, function=function):
                result = catalog(function, address, quantity, value_type, order)
                self.assertNotIn('error', result)
                reading, = result['reads']
                self.assertEqual((reading['function'], reading['address'], reading['count']),
                                 (function, address, quantity))

        for function, address, quantity, value_type, order in (
                (1, 0, 0, 0, 0), (1, 0, 2, 0, 0), (2, 0, 2, 0, 0),
                (3, 0, 2, 1, 0), (4, 0, 1, 4, 1), (4, 65535, 2, 4, 1),
                (6, 0, 1, 0, 0)):
            with self.subTest(valid=False, function=function, address=address, quantity=quantity):
                self.assertIn('error', catalog(function, address, quantity, value_type, order))

    def test_real_mqtt_publisher_enqueues_and_correlates_response(self):
        from test_nbiot_observation import publisher
        from unittest.mock import Mock
        pub=publisher.MqttPublisher(self.buf)
        pub.enabled=pub.connected=True;publisher.mqtt.MQTT_ERR_SUCCESS=0
        pub.client=Mock();info=Mock(rc=0);info.is_published.return_value=False
        pub.client.publish.return_value=info
        self.svc.mqtt=pub;self.svc.ser=None
        node_commands.tick(self.svc,self.now)
        self.assertEqual(self.state()[0],'sent')
        self.assertEqual(pub.client.publish.call_args.args[0],f'{pub.topic_prefix}/3/cmd')
        self.assertEqual(pub.client.publish.call_args.kwargs,dict(qos=1,retain=False))
        result=self.result(schema_version='4.0',deployment_id=pub.deployment,origin=1)
        msg=types.SimpleNamespace(topic=f'{pub.topic_prefix}/3/cmd/response',payload=json.dumps(result).encode(),retain=False)
        pub._on_message(None,None,msg)
        self.assertEqual(self.state()[0],'sent')
        pub.drain_commands(self.svc);self.assertEqual(self.state()[0],'confirmed')

    def test_mqtt_reconnect_subscribes_to_responses(self):
        from test_nbiot_observation import publisher
        from unittest.mock import Mock
        pub=publisher.MqttPublisher(self.buf);client=Mock()
        pub._on_connect(client,None,None,0)
        client.subscribe.assert_any_call(f'{pub.topic_prefix}/+/cmd/response',qos=1)
        result=dict(schema_version='4.0',deployment_id=pub.deployment,origin=1,id=1000,fingerprint=fingerprint(self.body),status=1,modbus_status=0,exception=0)
        pub._on_message(None,None,types.SimpleNamespace(topic=f'{pub.topic_prefix}/3/cmd/response',payload=json.dumps(result).encode(),retain=True))
        self.assertFalse(pub._command_q)

    def test_result_frame_checks_the_return_path(self):
        payload=bytes((3,1,2,255))+struct.pack('<IIBBB',1000,fingerprint(self.body),1,0,0)
        frame=bytearray(protocol.HEADER_BYTES+len(payload))
        frame[:11]=bytes([protocol.SCHEMA_VERSION,1,2,255,1,255,1,0,protocol.FRAME_MODBUS_WRITE_RESULT,4,len(payload)])
        frame[11:]=payload
        parsed=protocol._decode_payload_frame(protocol._finalize(frame))
        self.assertEqual(parsed['write_result']['status'],1)
        frame[2]=3
        self.assertIn('error',protocol._decode_payload_frame(protocol._finalize(frame)))

    def test_encrypted_request_rejects_tampering(self):
        key=bytes(range(16));raw=protocol.build_modbus_write(1,[255,2,1],self.body,1,1,15,key,1000)
        self.assertNotIn('error',protocol._decode_payload_frame(raw,key))
        damaged=bytearray(raw);damaged[25]^=1
        struct.pack_into('<H',damaged,len(damaged)-2,protocol.crc16_modbus(damaged[:-2]))
        self.assertIn('error',protocol._decode_payload_frame(bytes(damaged),key))

if __name__=='__main__':unittest.main()
