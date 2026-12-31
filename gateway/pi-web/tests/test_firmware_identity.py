"""Identidad de distribución y estados de actualización con SQLite temporal."""
import importlib.util
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))
import firmwaremeta
import firmware_release
from buffer import GatewayBuffer
from firmware_release_fixture import PUBLIC_KEY, sign_image
from test_lora_availability import api

VERSION = '0.0.58-difusion-red+010203040506'


def app_bytes():
    app = bytearray(512)
    app[0] = 0xE9
    struct.pack_into('<I', app, 32, 0xABCD5432)
    app[176:208] = bytes(range(1, 33))
    app[300:300 + 23] = b'MLFW:0.0.58-difusion-red\0'
    return bytes(app)


class IdentityTests(unittest.TestCase):
    def test_same_application_has_same_identity_in_usb_and_lora(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / 'nodo-app.bin'
            usb = Path(directory) / 'nodo.bin'
            app.write_bytes(app_bytes())
            usb.write_bytes(bytes(65536) + app_bytes())
            self.assertEqual(firmwaremeta.image_version(app), VERSION)
            self.assertEqual(firmwaremeta.image_version(usb), VERSION)

    def test_replacing_same_size_image_with_unchanged_timestamps_refreshes_identity(self):
        import radio_firmware

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'lora-radio.bin'
            original = bytes(65536) + app_bytes()
            path.write_bytes(original)
            changed = bytearray(original)
            changed[65536 + 176] = 99
            with patch.object(Path, 'stat', return_value=path.stat()):
                for reader in (firmwaremeta.image_version, lambda p: radio_firmware.image_metadata(p)['version']):
                    with self.subTest(reader=reader):
                        path.write_bytes(original)
                        self.assertEqual(reader(path), VERSION)
                        path.write_bytes(changed)
                        self.assertEqual(reader(path), '0.0.58-difusion-red+630203040506')
                        path.write_bytes(original)
                        self.assertEqual(reader(path), VERSION)

    def test_legacy_or_invalid_binary_does_not_invent_a_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nodo-app.bin'
            for data in (b'', b'0.0.58-difusion-red', app_bytes().replace(b'MLFW:', b'xxxxx')):
                path.write_bytes(data)
                self.assertIsNone(firmwaremeta.image_version(path))

    def test_identity_comparison(self):
        for old, new, expected in [
            (VERSION, VERSION, 'current'),
            (VERSION, VERSION[:-1] + '7', 'current'),
            ('0.0.58-difusion-red', VERSION, 'current'),
            (None, VERSION, 'unknown'),
            ('0.0.59+010203040506', VERSION, 'older'),
            (VERSION, None, 'unavailable'),
            ('0.0.58-difusion-red', '0.0.59+abcdef123456', 'different'),
            ('0.0.9', '0.0.10', 'different'),
            ('0.0.59invalid', VERSION, 'unknown'),
        ]:
            self.assertEqual(firmwaremeta.comparison(old, new), expected)

    def test_packaging_rejects_stale_build_and_reused_release(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            binary, source, old = base/'firmware.bin', base/'main.cpp', base/'nodo.bin'
            binary.write_bytes(app_bytes())
            source.write_text('#define MODULINKR_FIRMWARE_VERSION "0.0.59"')
            with self.assertRaisesRegex(ValueError, 'no corresponde'):
                firmwaremeta.distribution_version(binary, source, old)
            source.write_text('#define MODULINKR_FIRMWARE_VERSION "0.0.58-difusion-red"')
            self.assertEqual(firmwaremeta.distribution_version(binary, source, old), VERSION)
            changed = bytearray(app_bytes()); changed[176] = 99
            old.write_bytes(bytes(65536) + changed)
            with self.assertRaisesRegex(ValueError, 'otro firmware'):
                firmwaremeta.distribution_version(binary, source, old)
            old.write_bytes(bytes(65536) + app_bytes())
            self.assertEqual(firmwaremeta.distribution_version(binary, source, old), VERSION)


IDENTITY_VERSION = '0.0.82-difusion-red+010203040506'


class FirmwareStateTests(unittest.TestCase):
    def test_legacy_image_is_rejected_before_radio_operations(self):
        response=api._firmware_guard(1,VERSION)
        self.assertEqual(response.status_code,409)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / 'state.db')
        self.buf = GatewayBuffer(self.db)
        self.addCleanup(self.buf.close)
        import identity
        identity.observe(self.buf.conn,255,"ffffffffffff",1)
        for origin in (1,2): identity.observe(self.buf.conn,origin,f"{origin:012x}",1)
        self.buf.conn.commit()
        self.app = Path(self.tmp.name) / 'nodo-app.bin'
        self.app.write_bytes(sign_image(app_bytes().replace(b'0.0.58-difusion-red', b'0.0.82-difusion-red')))
        self.nodes = [{'origin': 1, 'name': 'Sensor', 'fw_version': '0.0.57',
                       'online': True, 'parent_id': 255, 'hop_count': 1}]
        trust = patch.object(firmware_release, 'public_key_pem', return_value=PUBLIC_KEY)
        trust.start()
        self.addCleanup(trust.stop)
        for obj, attr, value in [(api, 'DB_PATH', self.db), (api, 'APP_BIN', self.app)]:
            p = patch.object(obj, attr, value); p.start(); self.addCleanup(p.stop)
        for attr, value in [('network_state', {'nodes': self.nodes}),
                            ('gateway_link_state', {'service_online': True, 'lora_link': True})]:
            p = patch.object(api.netstatus, attr, return_value=value); p.start(); self.addCleanup(p.stop)

    def test_same_and_older_images_explain_why_sending_is_disabled(self):
        for version, expected in [('0.0.82', 'ya tiene'), ('0.0.90', 'anterior a la instalada')]:
            self.nodes[0]['fw_version'] = version
            row = api.firmware_difusion()['nodos'][0]
            self.assertFalse(row['can_send'])
            self.assertIn(expected, row['blocked_reason'])

    def operation(self, age=0, state='ready', target=None):
        now = time.time() - age
        cur = self.buf.conn.execute("""INSERT INTO fw_bcast
            (xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts,target)
            VALUES (1,'image',?,212,?,128,10,?,?,?,?)""", (IDENTITY_VERSION, '00'*32, state, now, now, target))
        self.buf.conn.commit()
        return cur.lastrowid

    def verified(self, bid, origin=1):
        xfer,sha = self.buf.conn.execute('SELECT xfer,sha256 FROM fw_bcast WHERE id=?',(bid,)).fetchone()
        self.buf.conn.execute('INSERT OR REPLACE INTO fw_report VALUES(?,?,?,?,2,15,0,0,?)',(origin,bid,xfer,sha,time.time()))
        self.buf.conn.commit()

    def test_radio_preparation_rejection_explains_preserved_image(self):
        bid=self.operation(state='failed',target=1)
        self.buf.bcast_map_set(bid,1,b'\x01',0)
        self.buf.conn.execute("INSERT INTO fw_report VALUES(1,9,1,?,3,18,0,0,?)",('00'*32,time.time()))
        self.buf.conn.commit()
        row=api.firmware_difusion()['nodos'][0]
        self.assertIn('radio no confirmó',row['report_text'])
        self.assertIn('se conserva',row['report_text'])
        self.assertTrue(row['received'])

    def test_old_operation_remains_identifiable_without_active_progress(self):
        self.operation(age=34*86400)
        data = api.firmware_difusion()
        self.assertIsNotNone(data['nodos'][0]['operation'])
        self.assertIsNone(data['elapsed_s'])
        self.assertEqual(len(data['nodos']), 1)
        self.assertTrue(data['can_start'])

    def test_current_nodes_do_not_enable_another_send(self):
        self.nodes[0]['fw_version'] = IDENTITY_VERSION
        self.assertFalse(api.firmware_difusion()['can_start'])

    def test_transfer_installation_and_block_reason_are_independent(self):
        def first_node():
            return api.firmware_difusion()['nodos'][0]

        idle = first_node()
        self.assertEqual(idle['summary_code'], 'available')
        self.assertIsNone(idle['blocked_reason_code'])
        self.assertIsNone(idle['operation'])
        self.operation(state='failed', target=1)
        row = first_node()
        self.assertEqual(row['summary_code'], 'interrupted')
        self.assertEqual(row['operation']['installation_code'], 'install_unconfirmed')
        self.assertIn('Operación detenida', row['summary'])
        self.assertIn('Sin confirmación', row['operation']['installation'])
        with patch.object(api, '_radio_error', return_value='offline'):
            offline = first_node()
        self.assertEqual(offline['blocked_reason_code'], 'radio_unavailable')
        self.assertEqual(offline['summary_code'], row['summary_code'])
        self.assertFalse(offline['can_send'])
        self.buf.conn.execute('UPDATE identity_bindings SET conflict=1 WHERE origin=1')
        self.buf.conn.commit()
        conflict = first_node()
        self.assertEqual(conflict['blocked_reason_code'], 'identity_conflict')
        self.assertEqual(conflict['summary_code'], 'identity_conflict')
        self.assertEqual(conflict['blocked_reason'], conflict['summary'])
        self.assertFalse(conflict['can_install'])

    def test_received_does_not_mean_installed(self):
        bid = self.operation()
        self.verified(bid)
        self.buf.bcast_map_set(bid, 1, b'\x01', 0)
        row = api.firmware_difusion()['nodos'][0]
        self.assertTrue(row['received'])
        self.assertEqual(row['summary_code'], 'ready')
        self.assertEqual(row['operation']['installation_code'], 'not_requested')
        self.assertIsNone(row['operation_state'])
        self.assertTrue(row['can_install'])

    def test_legacy_ready_with_missing_fragments_can_retry_but_not_install(self):
        bid = self.operation(target=1)
        self.buf.bcast_map_set(bid, 1, b'\x00', 5)
        row = api.firmware_difusion()['nodos'][0]
        self.assertFalse(row['received'])
        self.assertFalse(row['can_install'])
        self.assertTrue(row['can_send'])
        self.assertEqual(row['operation_state'], 'failed')
        self.assertEqual(row['missing'], 5)

    def test_verification_failure_is_visible_and_blocks_installation(self):
        self.selection_setup()
        bid=self.operation(target=1)
        self.buf.bcast_map_set(bid,1,b'\x01',0)
        self.buf.conn.execute("INSERT INTO fw_report VALUES(1,9,1,?,2,2,0,0,?)",('00'*32,time.time()))
        self.buf.conn.commit()
        row=api.firmware_difusion()['nodos'][0]
        self.assertIn('no coincide',row['report_text'])
        self.assertFalse(row['can_install'])
        self.assertTrue(row['can_send'])
        self.assertEqual(api.firmware_instalar({'id':bid}).status_code,409)
        self.buf.conn.execute('UPDATE fw_report SET cause=15');self.buf.conn.commit()
        self.assertTrue(api.firmware_difusion()['nodos'][0]['can_install'])

    def test_ready_without_map_is_unconfirmed(self):
        self.operation(target=1)
        row = api.firmware_difusion()['nodos'][0]
        self.assertFalse(row['received'])
        self.assertFalse(row['can_install'])
        self.assertTrue(row['can_send'])
        self.assertEqual(row['operation_state'], 'failed')

    def test_directed_install_endpoint_requires_complete_map(self):
        self.selection_setup()
        for missing in (None, 5, 0):
            bid = self.operation(target=1)
            if missing is not None:
                self.buf.bcast_map_set(bid, 1, b'\x00' if missing else b'\x01', missing)
            self.verified(bid)
            result = api.firmware_instalar({'id': bid})
            if missing == 0:
                self.assertEqual(result['state'], 'install_req')
            else:
                self.assertEqual(result.status_code, 409)
                self.assertEqual(self.buf.conn.execute('SELECT state FROM fw_bcast WHERE id=?', (bid,)).fetchone()[0], 'ready')

    def test_partial_broadcast_allows_only_complete_node(self):
        self.nodes.append(dict(self.nodes[0], origin=2))
        bid = self.operation()
        self.verified(bid)
        self.buf.bcast_map_set(bid, 1, b'\x01', 0)
        self.buf.bcast_map_set(bid, 2, b'\x00', 1)
        rows = api.firmware_difusion()['nodos']
        self.assertTrue(rows[0]['can_install'])
        self.assertFalse(rows[1]['can_install'])
        self.assertTrue(rows[1]['can_send'])
        self.assertEqual(rows[1]['operation_state'], 'failed')

    def test_active_install_stays_visible_even_when_transfer_is_old(self):
        bid = self.operation(age=34*86400)
        self.buf.conn.execute("INSERT INTO fw_bcast_install(bcast_id,origin,created_ts,state) VALUES (?,1,?,'pending')", (bid, time.time()))
        self.buf.conn.commit()
        data = api.firmware_difusion()
        self.assertEqual(data['id'], bid)
        self.assertFalse(data['can_start'])
        self.assertFalse(data['nodos'][0]['can_install'])

    def test_backend_rejects_installed_image(self):
        self.buf.conn.execute("INSERT INTO node_catalog(origin_id,fw_version,catalog_json,t_updated) VALUES(1,?,'{}',?)", (IDENTITY_VERSION,time.time()))
        self.buf.conn.commit()
        response = api._firmware_guard(1, IDENTITY_VERSION)
        self.assertEqual(response.status_code, 409)

    def selection_setup(self):
        import hashlib
        sha = Path(self.tmp.name)/'nodo-app.bin.sha256'
        sha.write_text(hashlib.sha256(self.app.read_bytes()).hexdigest())
        patcher = patch.object(api, 'APP_SHA', sha); patcher.start(); self.addCleanup(patcher.stop)
        self.nodes.extend([dict(self.nodes[0], origin=2, name='Segundo'), dict(self.nodes[0],origin=3,name='Sin seleccionar')])
        for n in self.nodes:
            self.buf.conn.execute("INSERT INTO node_catalog(origin_id,fw_version,catalog_json,t_updated) VALUES(?,?,'{}',?)", (n['origin'],n['fw_version'],time.time()))
        self.buf.conn.commit()

    def test_broadcast_refuses_a_mixed_network_after_an_external_update(self):
        self.selection_setup()
        with self.buf.conn as conn:
            conn.execute("UPDATE node_catalog SET fw_version='0.0.100' WHERE origin_id=1")
        response = api.firmware_difundir({})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.content['error'], 'downgrade_blocked')
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM fw_bcast').fetchone()[0], 0)
        self.assertIsInstance(api.firmware_seleccion({'expected_version': IDENTITY_VERSION, 'origins': [2]}), dict)

    def test_running_image_releases_other_node_without_confirming_boot(self):
        self.selection_setup()
        bid = self.operation(state='installing', target=1)
        self.buf.conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=? WHERE origin_id=1', (IDENTITY_VERSION,time.time()+1))
        self.buf.conn.commit()
        self.nodes[0]['fw_version'] = IDENTITY_VERSION
        data = api.firmware_difusion()
        self.assertTrue(data['nodos'][0]['boot_pending'])
        self.assertEqual(data['nodos'][0]['operation_state'],'installing')
        self.assertTrue(data['nodos'][1]['can_send'])
        result = api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2]})
        self.assertIsInstance(result,dict)
        self.assertEqual(self.buf.conn.execute('SELECT state FROM fw_bcast WHERE id=?',(bid,)).fetchone()[0],'installing')

    def test_old_catalog_wrong_build_or_unsent_order_does_not_release_network(self):
        self.selection_setup()
        bid = self.operation(state='installing',target=1)
        requested = self.buf.conn.execute('SELECT updated_ts FROM fw_bcast WHERE id=?',(bid,)).fetchone()[0]
        for version, stamp, state in [(IDENTITY_VERSION,requested-1,'installing'),
                (IDENTITY_VERSION[:-1]+'7',requested+1,'installing'),(IDENTITY_VERSION,requested+1,'install_req')]:
            self.buf.conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=? WHERE origin_id=1',(version,stamp))
            self.buf.conn.execute('UPDATE fw_bcast SET state=? WHERE id=?',(state,bid))
            self.buf.conn.commit()
            self.assertFalse(api.firmware_difusion()['nodos'][1]['can_send'])
            self.assertEqual(api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2]}).status_code,409)

    def test_broadcast_install_uses_same_pending_boot_rule(self):
        self.selection_setup()
        bid = self.operation()
        self.buf.conn.execute("INSERT INTO fw_bcast_install(bcast_id,origin,created_ts,updated_ts,state) VALUES (?,1,?,?,'installing')",(bid,time.time(),time.time()))
        self.buf.conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=? WHERE origin_id=1',(IDENTITY_VERSION,time.time()+1))
        self.buf.conn.commit()
        self.nodes[0]['fw_version'] = IDENTITY_VERSION
        data = api.firmware_difusion()
        self.assertTrue(data['nodos'][0]['boot_pending'])
        self.assertTrue(data['nodos'][1]['can_send'])
        self.assertIsInstance(api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2]}),dict)

    def test_failed_complete_transfer_requires_explicit_check_before_install(self):
        self.selection_setup()
        bid = self.operation(state='failed',target=1)
        self.verified(bid)
        self.buf.bcast_map_set(bid,1,b'\x01',0)
        row = api.firmware_difusion()['nodos'][0]
        self.assertFalse(row['can_install'])
        self.assertEqual(row['primary_action'],'check')
        self.assertTrue(row['can_send'])
        self.assertEqual(api.firmware_comprobar({'id':bid,'origin':1}),{'ok':True})
        self.assertEqual(api.firmware_comprobar({'id':bid,'origin':1}).status_code,409)
        self.buf.conn.execute("UPDATE fw_check SET state='done',result='complete',updated_ts=?",(time.time(),))
        self.buf.conn.commit()
        self.assertEqual(api.firmware_instalar({'id':bid})['state'],'install_req')
        self.assertEqual(api.firmware_instalar({'id':bid}).status_code,409)


    def test_failed_incomplete_or_invalid_image_cannot_reinstall(self):
        self.selection_setup()
        bid = self.operation(state='failed',target=1)
        self.buf.bcast_map_set(bid,1,b'\x00',1)
        self.assertFalse(api.firmware_difusion()['nodos'][0]['can_install'])
        self.assertEqual(api.firmware_instalar({'id':bid}).status_code,409)
        self.buf.bcast_map_set(bid,1,b'\x01',0)
        self.buf.conn.execute("INSERT INTO fw_report VALUES(1,9,1,?,2,2,0,0,?)",('00'*32,time.time()))
        self.buf.conn.commit()
        self.assertFalse(api.firmware_difusion()['nodos'][0]['can_install'])
        self.assertEqual(api.firmware_instalar({'id':bid}).status_code,409)
        self.assertTrue(api.firmware_difusion()['nodos'][0]['can_send'])

    def test_selection_only_queues_selected_nodes_in_order(self):
        self.selection_setup()
        result = api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2,1]})
        self.assertEqual(result['origins'], [2,1])
        self.assertEqual(self.buf.bcast_active()['target'], 2)
        rows = api.firmware_difusion()['nodos']
        self.assertEqual(rows[0]['operation_state'], 'queued')
        self.assertEqual(rows[1]['operation_state'], 'offering')
        self.assertIsNone(rows[2]['job_id'])
        self.verified(result['ids'][0],2)
        self.buf.bcast_state(result['ids'][0], 'ready')
        self.buf.bcast_map_set(result['ids'][0], 2, b'\x07', 0)
        self.assertEqual(self.buf.bcast_active()['target'], 1)
        self.assertFalse(api.firmware_difusion()['nodos'][1]['can_install'])
        self.buf.bcast_state(result['ids'][1], 'ready')
        self.assertTrue(api.firmware_difusion()['nodos'][1]['can_install'])

    def test_selection_rejects_unknown_equal_offline_and_duplicate(self):
        self.selection_setup()
        for value, online in [(None,True),(IDENTITY_VERSION,True),('0.0.57',False)]:
            self.nodes[0].update(fw_version=value, online=online)
            result = api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[1]})
            self.assertEqual(result.status_code,409)
        self.assertEqual(api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2,2]}).status_code,400)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM fw_bcast').fetchone()[0],0)

    def test_selection_is_atomic_and_rejects_concurrent_transfer(self):
        self.selection_setup()
        self.buf.conn.execute("UPDATE node_catalog SET fw_version=? WHERE origin_id=1",(IDENTITY_VERSION,)); self.buf.conn.commit()
        self.assertEqual(api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2,1]}).status_code,409)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM fw_bcast').fetchone()[0],0)
        api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[2]})
        self.assertEqual(api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[3]}).status_code,409)

    def test_confirmed_target_is_not_offered_for_install_again(self):
        self.selection_setup()
        result = api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[1]})
        self.buf.bcast_state(result['ids'][0], 'done')
        row = api.firmware_difusion()['nodos'][0]
        self.assertEqual(row['operation_state'],'done')
        self.assertFalse(row['can_install'])

    def test_cancel_clears_queue_but_preserves_ready_images(self):
        self.selection_setup()
        result = api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[1,2,3]})
        self.buf.bcast_state(result['ids'][0], 'ready')
        self.assertTrue(api.firmware_difusion_cancelar()['ok'])
        self.assertIsNone(self.buf.bcast_active())
        self.assertEqual(self.buf.conn.execute('SELECT state FROM fw_bcast WHERE id=?',(result['ids'][0],)).fetchone()[0],'ready')


    def test_inventory_version_is_independent_of_operation(self):
        self.selection_setup()
        bid=self.operation(target=1,state='failed')
        old='0.0.56+abcdef123456'
        self.buf.conn.execute('UPDATE fw_bcast SET version=? WHERE id=?',(old,bid)); self.buf.conn.commit()
        node=api.firmware_difusion()['nodos'][0]
        self.assertEqual(node['available_version'],IDENTITY_VERSION)
        self.assertEqual(node['operation']['version'],old)

    def test_auto_is_opt_in_persisted_and_can_be_disabled(self):
        self.selection_setup()
        self.assertEqual(api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[1],'auto_install':'yes'}).status_code,400)
        result=api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[1,2],'auto_install':True})
        self.assertEqual(self.buf.conn.execute('SELECT sum(auto_install) FROM fw_bcast').fetchone()[0],2)
        self.assertEqual(api.firmware_auto_desactivar({'id':result['ids'][0],'origin':1}),{'ok':True})
        self.assertEqual(self.buf.conn.execute('SELECT sum(auto_install) FROM fw_bcast').fetchone()[0],1)
        self.buf.bcast_state(result['ids'][1],'install_req')
        self.assertEqual(api.firmware_auto_desactivar({'id':result['ids'][1],'origin':2}).status_code,409)

    def test_cancel_one_operation_preserves_other_queued_node(self):
        self.selection_setup()
        result=api.firmware_seleccion({'expected_version':IDENTITY_VERSION,'origins':[1,2]})
        self.assertEqual(self.buf.conn.execute('SELECT sum(auto_install) FROM fw_bcast').fetchone()[0],0)
        api.firmware_difusion_cancelar({'id':result['ids'][0],'origin':1})
        self.assertEqual(self.buf.conn.execute('SELECT state FROM fw_bcast ORDER BY id').fetchall(),[('cancelled',),('offering',)])

    def test_check_failure_does_not_invent_missing_fragments(self):
        bid=self.operation(target=1,state='failed'); self.verified(bid)
        self.buf.bcast_map_set(bid,1,b'\x01',0)
        self.buf.conn.execute("INSERT INTO fw_check(bcast_id,origin,state,result,created_ts) VALUES(?,1,'failed','no_response',?)",(bid,time.time()))
        self.buf.conn.commit()
        node=api.firmware_difusion()['nodos'][0]
        self.assertEqual(node['missing'],0)
        self.assertIn('falta respuesta',node['summary'])
        self.assertEqual(node['summary_code'], 'no_response')
        self.assertFalse(node['can_install'])
        self.assertEqual(node['primary_action'],'check')

    def test_old_report_is_not_shown_as_current_operation_result(self):
        bid=self.operation(target=1); self.verified(bid)
        self.buf.conn.execute("UPDATE fw_report SET sha256=?",('ff'*32,));self.buf.conn.commit()
        node=api.firmware_difusion()['nodos'][0]
        self.assertIsNone(node['report_text'])
        self.assertFalse(node['operation']['verified'])


class RadioIdentityTests(unittest.TestCase):
    def test_only_fresh_identity_from_current_connected_port_is_used(self):
        import ast
        source = ast.parse((WEB / 'radioapi.py').read_text())
        methods = [n for n in source.body if isinstance(n, ast.FunctionDef)
                   and n.name in ('installed_version', '_firmware_status')]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'radio.db'
            app = Path(directory) / 'nodo-app.bin'
            app.write_bytes(app_bytes())
            with sqlite3.connect(path) as conn:
                conn.execute('CREATE TABLE radio_identity(id INTEGER,version TEXT,port TEXT,ts REAL)')
            for age, port, connected, expected in [
                (5, '/dev/ttyUSB0', True, IDENTITY_VERSION),
                (61, '/dev/ttyUSB0', True, None),
                (5, '/dev/ttyUSB1', True, None),
                (5, '/dev/ttyUSB0', False, None),
            ]:
                with sqlite3.connect(path) as conn:
                    conn.execute('DELETE FROM radio_identity')
                    conn.execute('INSERT INTO radio_identity VALUES(1,?,?,?)', (IDENTITY_VERSION,port,time.time()-age))
                ns = {'netstatus': types.SimpleNamespace(_conn=lambda: sqlite3.connect(path),
                        gateway_link_state=lambda: {'lora_link': connected}),
                      'configapi': types.SimpleNamespace(GATEWAY_PORT='/dev/ttyUSB0'),
                      'firmwaremeta': firmwaremeta, 'available_image': lambda: app, 'sqlite3':sqlite3, 'time':time,
                      'radio_firmware': types.SimpleNamespace(image_metadata=lambda _: {'version':firmwaremeta.image_version(app),'image_id':'a'*64},ready=lambda:True),
                      'firmware_update_active':lambda:False}
                exec(compile(ast.Module(body=methods,type_ignores=[]),'radioapi.py','exec'),ns)
                self.assertEqual(ns['_firmware_status']()['installed_version'],expected)


if __name__ == '__main__':
    unittest.main()
