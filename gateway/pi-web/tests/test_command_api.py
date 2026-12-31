"""Comprueba catálogo, confirmación y exclusión de escrituras sobre SQLite real."""
import ast
import contextlib
import json
import math
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch
from pathlib import Path

WEB=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(WEB.parent/'pi-service'))
sys.path.insert(0, str(WEB))
import modbus_queue
import protocol
from buffer import GatewayBuffer
from sqlite_contention import gateway_connect
import identity
from types import SimpleNamespace

def identity_require(c,origin):
    reason=identity.blocked(c,origin)
    if reason: raise HttpError(409,reason)
from modbus_command import ACTIVE, encode_request, validate_value

class HttpError(Exception):
    def __init__(self,status_code,detail):self.status_code=status_code;self.detail=detail

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'buffer.db');self.buf=GatewayBuffer(self.path);self.addCleanup(self.buf.close)
        identity.observe(self.buf.conn,255,"ffffffffffff",1)
        self.uid='010101010101'
        self.tag='0011223344556677'
        identity.observe(self.buf.conn,1,self.uid,1)
        self.buf.conn.commit()
        self.action=dict(id='setpoint',name='Consigna',device=0,device_name='Motor',signature=123,
                         function='write_single_register',type='uint16',count=1,scale=1,offset=0)
        self.store_catalog()
        self.state=dict(service_online=True,nodes=[dict(origin=1,delivery_online=True)])
        tree=ast.parse((WEB/'commandapi.py').read_text());functions=[]
        for node in tree.body:
            if isinstance(node,ast.FunctionDef):node.decorator_list=[];functions.append(node)
        self.ns=dict(closing=contextlib.closing,modbus_queue=modbus_queue, identityapi=SimpleNamespace(require=identity_require),math=math,json=json,sqlite3=sqlite3,time=time,HTTPException=HttpError,Request=object,ACTIVE=ACTIVE,
            encode_request=encode_request,validate_value=validate_value,gateway_connect=gateway_connect,
            netstatus=types.SimpleNamespace(DB_PATH=self.path,_conn=lambda:contextlib.nullcontext(self.buf.conn),network_state=lambda:self.state),
            maintenanceapi=types.SimpleNamespace(check_operations=lambda **kw:None))
        exec(compile(ast.Module(body=functions,type_ignores=[]),str(WEB/'commandapi.py'),'exec'),self.ns)
        self.request=types.SimpleNamespace(headers={'x-modulinkr-command':'1'})

    def store_catalog(self, **changes):
        catalog=dict(device_uid=self.uid,catalog_tag=self.tag,write_capable=True,writes=[self.action],reads=[])
        catalog.update(changes)
        self.buf.catalog_upsert(1,catalog)

    def send(self,**updates):
        body=dict(device=0,action='setpoint',value=15);body.update(updates)
        return self.ns['write_action'](1,body,self.request)

    def test_pending_command_expires_at_grace_boundary(self):
        self.send()
        self.buf.conn.execute("UPDATE modbus_commands SET state='accepted', expires=1000")
        self.buf.conn.commit()
        self.assertTrue(modbus_queue.has_pending_command(self.buf.conn, 1, 1029.99))
        self.assertFalse(modbus_queue.has_pending_command(self.buf.conn, 2, 1029.99))
        self.assertFalse(modbus_queue.has_pending_command(self.buf.conn, 1, 1030))

    def test_confirmed_request_only_enqueues(self):
        response=self.send();self.assertEqual(response['state'],'queued')
        status=self.ns['node_control'](1);self.assertEqual(status['operations'][0]['value'],15)
        self.assertEqual(status['operations'][0]['transport'],'')
        self.assertEqual(status['operations'][0]['device_uid'],self.uid)

    def test_availability_reason_preserves_blocking_and_existing_message(self):
        self.assertIsNone(self.ns['node_control'](1)['unavailable_reason'])
        self.state['nodes'][0]['delivery_online']=False
        status=self.ns['node_control'](1)
        self.assertEqual(status['unavailable_reason'],'delivery')
        self.assertEqual(status['unavailable'],'No hay una vía de entrega disponible para este nodo.')
        with self.assertRaises(HttpError) as caught:
            self.send()
        self.assertEqual(caught.exception.status_code,409)
        self.state['service_online']=False
        self.assertEqual(self.ns['node_control'](1)['unavailable_reason'],'service')
        self.store_catalog(write_capable=False,writes=[])
        self.assertEqual(self.ns['node_control'](1)['unavailable_reason'],'catalog')
        with patch.object(identity,'blocked',return_value='Identidad pendiente de resolver'):
            status=self.ns['node_control'](1)
            self.assertEqual(status['unavailable_reason'],'identity')
            self.assertEqual(status['unavailable'],'Identidad pendiente de resolver')

    def test_history_preserves_the_action_definition(self):
        self.send()
        changed=dict(self.action,name='Otro nombre',device_name='Otro dispositivo')
        self.store_catalog(writes=[changed])
        operation=self.ns['node_control'](1)['operations'][0]
        self.assertEqual(operation['action_info']['name'],'Consigna')
        self.assertEqual(operation['action_info']['device_name'],'Motor')

    def test_catalog_without_the_bound_uid_cannot_enqueue(self):
        for uid in (None,'020202020202'):
            with self.subTest(uid=uid):
                self.store_catalog(device_uid=uid)
                with self.assertRaises(HttpError) as error:
                    self.send()
                self.assertEqual(error.exception.status_code,409)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0],0)

    def test_reassignment_between_control_and_enqueue_requires_a_new_request(self):
        def replace_node(**_):
            self.uid='020202020202'
            self.buf.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=1',(self.uid,))
            self.store_catalog()
            self.buf.conn.commit()
        self.ns['maintenanceapi'].check_operations=replace_node
        with self.assertRaises(HttpError) as error:
            self.send()
        self.assertEqual(error.exception.status_code,409)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0],0)

    def test_no_confirmation_no_order(self):
        self.request.headers={}
        with self.assertRaises(HttpError) as err:self.send()
        self.assertEqual(err.exception.status_code,403)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0],0)

    def test_unknown_and_invalid_values_are_rejected(self):
        for body in ({'action':'arbitrary'},{'device':True},{'value':True},{'value':70000},{'value':0.5},{'value':float('inf')}):
            with self.assertRaises(HttpError):self.send(**body)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0],0)

    def test_only_one_active_order_per_node(self):
        self.send()
        with self.assertRaises(HttpError) as err:self.send(value=20)
        self.assertEqual(err.exception.status_code,409)

    def test_new_order_after_result_has_new_id(self):
        a=self.send();self.buf.conn.execute("UPDATE modbus_commands SET state='confirmed'");self.buf.conn.commit()
        b=self.send(value=20);self.assertGreater(b['id'],a['id'])

    def test_legacy_catalog_is_not_a_write_capability(self):
        self.buf.catalog_upsert(1,dict(writes=[self.action],reads=[]))
        with self.assertRaises(HttpError) as err:self.send()
        self.assertEqual(err.exception.status_code,409)

    def test_transport_is_not_a_user_option(self):
        with self.assertRaises(HttpError) as err:self.send(transport='nbiot')
        self.assertEqual(err.exception.status_code,400)

    def test_expired_pending_order_is_unconfirmed(self):
        self.send();self.buf.conn.execute('UPDATE modbus_commands SET expires=?',(time.time()-31,));self.buf.conn.commit()
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['state'],'unconfirmed')

    def readback_setup(self, **changes):
        self.now=10000
        self.ns['time']=types.SimpleNamespace(time=lambda:self.now)
        self.action.update(read_channels=[0],ui={})
        self.action.update(changes)
        self.store_catalog(reads=[dict(id='value')])

    def sample(self, captured, values, statuses=None, uid=None):
        payload=values if statuses is None else dict(v=values,st=statuses)
        self.buf.conn.execute('INSERT INTO buffer(origin_id,device_uid,catalog_tag,ts,seq,t_recv,reads_json) VALUES(1,?,?,?,?,?,?)',
                              (self.uid if uid is None else uid,self.tag,captured,captured,self.now,json.dumps(payload)))
        self.buf.conn.commit()

    def confirm(self):
        self.buf.conn.execute("UPDATE modbus_commands SET state='confirmed',updated=10001")
        self.buf.conn.commit()
        self.now=10010

    def test_readback_requires_capture_after_acknowledgement(self):
        self.readback_setup();self.send();self.confirm()
        for captured in (9999, 10001):
            self.sample(captured,[15])
            self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'pending')
        self.sample(10002,[15])
        status=self.ns['node_control'](1)
        self.assertEqual(status['operations'][0]['verification'],'verified')
        self.assertEqual(status['actions'][0]['observed']['value'],15)

    def test_failed_read_never_verifies_or_becomes_a_current_value(self):
        self.readback_setup();self.send();self.confirm();self.sample(10002,[15],[1])
        status=self.ns['node_control'](1)
        self.assertIsNone(status['actions'][0]['observed']['value'])
        self.assertEqual(status['operations'][0]['verification'],'pending')

    def test_conflicting_capture_cannot_verify_the_write(self):
        self.readback_setup();self.send();self.confirm();self.sample(10002,[15])
        self.buf.conn.execute('INSERT INTO sample_identity_conflicts VALUES (1,?,0,10002,10002,?)',(self.uid,self.now))
        self.buf.conn.commit()
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'pending')
        self.sample(10003,[15])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'verified')

    def test_conflicting_copy_invalidates_only_the_referenced_verification(self):
        self.readback_setup();self.send();self.confirm();self.sample(10002,[15])
        key = (1,self.uid,0,10002,10002)
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'verified')
        self.assertFalse(self.buf._sample_matches(key, b'changed', (self.tag,'[15]'), None, {}))
        self.sample(10003,[15])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'sample_conflict')

    def test_newer_cellular_read_can_verify_and_late_lora_cannot_replace_it(self):
        self.readback_setup();self.send();self.confirm();self.sample(10000,[0])
        payload=json.dumps(dict(v=[15],device_uid=self.uid,catalog_tag=self.tag))
        self.buf.nbiot_last_update(1,10002,payload,1,received_at=10003)
        self.sample(10001,[0])
        status=self.ns['node_control'](1)
        self.assertEqual(status['actions'][0]['observed']['captured'],10002)
        self.assertEqual(status['operations'][0]['verification'],'verified')

    def test_verified_history_survives_later_value_changes(self):
        self.readback_setup();self.send();self.confirm();self.sample(10002,[15])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'verified')
        self.sample(10003,[20])
        status=self.ns['node_control'](1)
        self.assertEqual(status['actions'][0]['observed']['value'],20)
        self.assertEqual(status['operations'][0]['verification'],'verified')
        self.assertEqual(status['operations'][0]['observed'],15)

    def test_only_samples_from_the_bound_device_can_verify(self):
        self.readback_setup();self.send();self.confirm()
        for captured,uid in ((10002,''),(10003,'020202020202')):
            self.sample(captured,[15],uid=uid)
        payload=json.dumps(dict(v=[15],device_uid='020202020202',catalog_tag=self.tag))
        self.buf.nbiot_last_update(1,10004,payload,1,received_at=10005)
        result=self.ns['node_control'](1)
        self.assertIsNone(result['actions'][0]['observed']['value'])
        self.assertEqual(result['operations'][0]['verification'],'pending')
        self.sample(10002,[15])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'verified')

    def test_malformed_cellular_record_does_not_hide_a_valid_lora_read(self):
        self.readback_setup();self.send();self.confirm();self.sample(10002,[15])
        self.buf.conn.execute('INSERT INTO nbiot_last(origin,captured_ts,recv_ts,reads_json) VALUES(1,10003,10004,?)',
                              ('{',))
        self.buf.conn.commit()
        result=self.ns['node_control'](1)
        self.assertEqual(result['actions'][0]['observed']['captured'],10002)
        self.assertEqual(result['operations'][0]['verification'],'verified')

    def test_reused_alias_does_not_verify_prior_or_unbound_history(self):
        self.readback_setup()
        first=self.send()['id'];self.confirm();self.sample(10002,[15])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'verified')
        self.buf.conn.execute('DELETE FROM buffer');self.buf.conn.commit()
        second=self.send()['id'];self.confirm()
        third=self.send()['id'];self.confirm()
        self.buf.conn.execute('UPDATE modbus_commands SET device_uid=NULL WHERE id=?',(third,))
        self.uid='020202020202'
        self.buf.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=1',(self.uid,))
        self.store_catalog(reads=[dict(id='value')])
        self.sample(10005,[15])
        history={item['id']:item for item in self.ns['node_control'](1)['operations']}
        self.assertEqual(history[first]['verification'],'verified')
        self.assertEqual(history[first]['observed_at'],10002)
        for request_id in (second,third):
            self.assertEqual(history[request_id]['verification'],'unavailable')
            self.assertIsNone(history[request_id]['verified_ts'])

    def test_changed_catalog_cannot_verify_old_operation(self):
        self.readback_setup();self.send();self.confirm();self.sample(10002,[15])
        self.action['signature']=456
        self.store_catalog(reads=[dict(id='value')])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'catalog_changed')

    def test_changed_read_definition_cannot_verify_even_with_the_same_channel(self):
        self.readback_setup(read_signature=123);self.send();self.confirm();self.sample(10002,[15])
        self.action['read_signature']=456
        self.store_catalog(reads=[dict(id='value')])
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'catalog_changed')

    def test_second_operation_prevents_attributing_its_read_to_the_first(self):
        self.readback_setup();self.send();self.confirm();self.send(value=20)
        self.now=10020;self.sample(10012,[15])
        status=self.ns['node_control'](1)
        self.assertEqual(status['operations'][1]['verification'],'superseded')

    def test_confirmed_without_readback_is_not_verified(self):
        self.send();self.confirm()
        self.assertEqual(self.ns['node_control'](1)['operations'][0]['verification'],'unavailable')

    def test_grouped_coils_keep_individual_observed_values(self):
        self.readback_setup(function='write_multiple_coils',type=None,count=3,read_channels=[0,1,2])
        self.send(value=[True,False,True]);self.confirm();self.sample(10002,[1,0,1])
        status=self.ns['node_control'](1)
        self.assertEqual(status['actions'][0]['observed']['value'],[True,False,True])
        self.assertEqual(status['operations'][0]['verification'],'verified')

    def test_ui_range_step_options_and_fixed_action_are_enforced(self):
        self.readback_setup(ui=dict(min=0,max=100,step=5))
        for value in (-5,105,7):
            with self.assertRaises(HttpError):self.send(value=value)
        self.readback_setup(ui=dict(kind='select',options=[dict(value=0,label='Auto'),dict(value=1,label='Manual')]))
        with self.assertRaises(HttpError):self.send(value=2)
        self.readback_setup(ui=dict(kind='action',value=0))
        with self.assertRaises(HttpError):self.send(value=1)

    def confirmed_period(self, interval=7000, **updates):
        now=time.time()
        self.buf.conn.execute('UPDATE identity_bindings SET first_seen=? WHERE origin=1',(now-100,))
        config=dict(node=dict(id=1,deployment_id='ffffffffffff'),transport=dict(lora=dict(send_interval_ms=interval)),unused='not-exposed')
        config.update(updates)
        self.buf.conn.execute("INSERT INTO config_read(origin,created_ts,state,config,updated_ts) VALUES(1,?,'done',?,?)",(now-10,json.dumps(config),now-9))
        self.buf.conn.commit()
        return now

    def test_period_only_exposes_confirmed_timing_and_never_the_configuration(self):
        self.confirmed_period()
        result=self.ns['node_control'](1)
        self.assertEqual(result['reading_period']['interval_ms'],7000)
        self.assertEqual(set(result['reading_period']),{'interval_ms','confirmed_at','source'})
        self.assertNotIn('not-exposed',json.dumps(result))
        self.assertIn('generated_at',result)

    def test_missing_or_invalid_period_is_not_five_seconds(self):
        self.assertIsNone(self.ns['node_control'](1)['reading_period'])
        for interval in (True,0,99,'7000',float('inf')):
            self.buf.conn.execute('DELETE FROM config_read');self.buf.conn.commit()
            self.confirmed_period(interval)
            self.assertIsNone(self.ns['node_control'](1)['reading_period'])

    def test_a_later_configuration_send_invalidates_the_cached_reading_period(self):
        now=self.confirmed_period()
        self.buf.conn.execute("INSERT INTO config_push(origin,config,created_ts,state) VALUES(1,'{}',?,'done')",(now-1,));self.buf.conn.commit()
        self.assertIsNone(self.ns['node_control'](1)['reading_period'])

    def test_period_from_other_identity_or_deployment_is_not_used(self):
        now=self.confirmed_period(node=dict(id=1,deployment_id='aaaaaaaaaaaa'))
        self.assertIsNone(self.ns['node_control'](1)['reading_period'])
        self.buf.conn.execute('DELETE FROM config_read');self.buf.conn.commit()
        self.confirmed_period()
        self.buf.conn.execute("INSERT INTO identity_resolutions(origin,uid,reason,created) VALUES(1,'010101010101','Prueba',?)",(now,));self.buf.conn.commit()
        self.assertIsNone(self.ns['node_control'](1)['reading_period'])

    def test_optional_catalog_headers_reject_a_stale_editor_without_changing_v1(self):
        for header in ('x-modulinkr-action-signature','x-modulinkr-read-signature','x-modulinkr-device-uid','x-modulinkr-catalog-tag'):
            self.request.headers={'x-modulinkr-command':'1',header:'different'}
            with self.assertRaises(HttpError) as err:self.send()
            self.assertEqual(err.exception.status_code,409)
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0],0)
        self.request.headers={'x-modulinkr-command':'1','x-modulinkr-action-signature':'123','x-modulinkr-read-signature':'0'}
        self.assertEqual(self.send()['state'],'queued')

if __name__=='__main__':unittest.main()
