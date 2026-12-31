"""Prueba las selecciones BACnet y la calidad de los valores con el buffer real del Gateway."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bacnet_points as points
from buffer import GatewayBuffer
import identity


UID = '123456abcdef'
OTHER = '234567abcdef'
TAG = '0123456789abcdef'


def reading(eid='temp', function=3, address=1, unit='C', typ='int16', **fields):
    return dict(id=eid, name=eid, device=0, slave_id=1, function=function, address=address,
                count=1, type=typ, byte_order=0, scale=1, offset=0, unit=unit) | fields


def action(**fields):
    return dict(id='setpoint', name='Consigna', device=0, device_name='Control', function='write_single_register',
                type='int16', address=1, byte_order='', count=1, scale=1, offset=0, signature=456,
                read_channels=[0], read_signature=123, ui={'kind':'number', 'min':0, 'max':100}, unit='C') | fields


class BacnetPointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.tmp)/'gateway.sqlite'
        self.buffer = GatewayBuffer(str(self.path))
        self.addCleanup(self.buffer.close)
        self.conn = self.buffer.conn
        identity.observe(self.conn, 255, 'ffffffffffff', 1)
        identity.observe(self.conn, 1, UID, 3)
        self.conn.commit()
        self.catalog()
        self.now = 1000

    def catalog(self, reads=None, writes=None, **fields):
        definition = dict(device_uid=UID, boot_id=3, catalog_tag=TAG, node_name='Atom',
            raw_modbus={'devices':[dict(name='Control',slave_id=1)]}, write_capable=True,
            reads=[reading(),reading('relay',1,9,'', 'uint16')] if reads is None else reads,
            writes=[action()] if writes is None else writes) | fields
        self.conn.execute('''INSERT OR REPLACE INTO node_catalog(origin_id,fw_version,node_name,catalog_json,t_updated)
            VALUES(1,'1','Atom',?,500)''', (json.dumps(definition),))
        self.conn.commit()

    def snapshot(self):
        return points.snapshot(self.path, self.now)

    def test_latest_read_skips_history_and_merges_times_before_estimating_freshness(self):
        now = 200000
        data = json.dumps(dict(device_uid=UID, catalog_tag=TAG, v=[16]))
        with self.conn:
            self.conn.executemany('''INSERT INTO buffer(origin_id,device_uid,boot_id,catalog_tag,ts,seq,t_recv,reads_json)
                    VALUES(1,?,3,?,?,0,?,?)''', ((UID, TAG, at, at+2, data) for at in range(now-50, 0, -60)))
            self.conn.execute('INSERT INTO nbiot_last VALUES(1,?,?,?,2)',
                              (now-47, now-42, json.dumps(dict(device_uid=UID, catalog_tag=TAG, v=[31]))))
            self.conn.execute('INSERT INTO nbiot_captures VALUES(1,?)', (now-47,))
        self.conn.set_progress_handler(lambda: 1, 1500)
        try:
            at, payload, stale = points._latest(self.conn, 1, UID, TAG, now)
            self.assertEqual((at, payload['v'], stale), (now-47, [31], False))
            self.assertEqual(points._latest(self.conn, 1, UID, 'new', now), (None, None, True))
        finally:
            self.conn.set_progress_handler(None, 0)

    def save(self, keys, **settings):
        state = self.snapshot()
        s = dict(state['settings'])
        s.update(enabled=True,instance=80,write_peers=['192.0.2.20'])
        return points.save(self.path, dict(revision=state['revision'], settings=s|settings, selected=keys), self.now)

    def selected(self):
        return points.published(self.path, self.now)[2]

    def sample(self, at, values, statuses=None, *, cellular=False, tag=TAG, uid=UID, received=None):
        data = dict(v=values, device_uid=uid, catalog_tag=tag)
        if statuses is not None:
            data['st'] = statuses
        received = at if received is None else received
        if cellular:
            self.conn.execute('INSERT OR REPLACE INTO nbiot_last VALUES(?,?,?,?,?)', (1,at,received,json.dumps(data),1))
        else:
            self.conn.execute('''INSERT INTO buffer(origin_id,device_uid,boot_id,catalog_tag,ts,seq,t_recv,reads_json)
                VALUES(1,?,3,?,?,1,?,?)''', (uid,tag,at,received,json.dumps(data)))
        self.conn.commit()

    def test_read_only_before_configuration_and_bounds_and_concurrency(self):
        state = self.snapshot()
        self.assertEqual((state['revision'], state['runtime']['state']), (0, 'disabled'))
        self.assertEqual(len(state['points']), 3)
        self.assertTrue(all(p['object_instance'] is None and p['device_name']=='Control' for p in state['points']))
        self.assertFalse(points.record_runtime(self.path,0,'disabled',[],None,self.now))
        self.assertFalse(self.conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'bacnet_%'").fetchall())
        key = next(p['key'] for p in state['points'] if p['direction']=='write')
        for changes in ({'write_peers':[]}, {'write_peers':['127.0.0.1','127.0.0.1']}, {'udp_port':80},
                        {'instance':4194303}, {'instance':True}, {'name':'x\ninvalid'},
                        {'write_peers':['192.0.2.1/24']}, {'name':'ModuLinkr-write-1'}):
            with self.subTest(changes=changes), self.assertRaises(points.BacnetError) as exc:
                self.save([key], **changes)
            self.assertEqual(exc.exception.status,422)
        self.assertEqual(self.save([key])['revision'],1)
        self.assertEqual(self.save([key])['revision'],1)
        with self.assertRaises(points.BacnetError) as stale:
            points.save(self.path, dict(revision=0, settings=state['settings'], selected=[]), self.now)
        self.assertEqual(stale.exception.code,'bacnet_revision_conflict')

    def test_selection_follows_definition_through_reorder_and_separates_changed_points(self):
        entries = self.snapshot()['points']
        keys = [p['key'] for p in entries if p['direction']=='write' or p['name']=='temp']
        self.save(keys)
        previous = {p['key']:p['object_instance'] for p in self.selected()}
        self.catalog([reading('relay',1,9,'','uint16'),reading(name='Temperatura')],[action(read_channels=[1])],
                     catalog_tag='1111111111111111')
        self.assertEqual({p['key']:p['object_instance'] for p in self.selected()}, previous)
        self.assertTrue(all(p['state']=='available' for p in self.selected()))
        self.catalog([reading(address=8),reading('relay',1,9,'','uint16')],[action(address=8,signature=457)],
                     catalog_tag='2222222222222222')
        self.assertTrue(all(p['state']=='changed' and p['fault'] for p in self.selected()))
        with self.assertRaises(points.BacnetError):
            points.validate_selected(self.conn, next(p['key'] for p in entries if p['direction']=='write'))
        new = [p['key'] for p in self.snapshot()['points'] if p['state']=='available' and p['name']!='relay']
        self.save(new)
        self.assertFalse(set(previous.values()) & {p['object_instance'] for p in self.selected()})
        self.catalog()
        self.save(keys)
        self.assertEqual({p['key']:p['object_instance'] for p in self.selected()}, previous)

    def test_write_peers_are_restricted_by_default_and_only_open_on_explicit_opt_out(self):
        key = next(p['key'] for p in self.snapshot()['points'] if p['direction'] == 'write')
        configuration = self.save([key])['settings']
        configuration.pop('restrict_write_peers')
        self.conn.execute('UPDATE bacnet_config SET settings=?', (json.dumps(configuration),))
        self.conn.commit()
        settings = self.snapshot()['settings']
        self.assertIs(settings['restrict_write_peers'], True)
        self.assertTrue(points.write_peer_allowed(settings, '192.0.2.20'))
        self.assertFalse(points.write_peer_allowed(settings, '192.0.2.21'))
        with self.assertRaises(points.BacnetError):
            self.save([key], restrict_write_peers='false', write_peers=[])
        settings = self.save([key], restrict_write_peers=False, write_peers=[])['settings']
        self.assertTrue(points.write_peer_allowed(settings, '192.0.2.21'))
        with self.assertRaises(points.BacnetError):
            self.save([key], restrict_write_peers=True, write_peers=[])
        settings = self.save([key], restrict_write_peers=True)['settings']
        self.assertFalse(points.write_peer_allowed(settings, '192.0.2.21'))

    def test_interface_selection_persists_without_widening_earlier_requests(self):
        self.assertIsNone(self.snapshot()['settings']['interfaces'])
        earlier = self.save([])['settings']
        earlier.pop('interfaces')
        self.conn.execute('UPDATE bacnet_config SET settings=?', (json.dumps(earlier),))
        self.conn.commit()
        self.assertIsNone(self.snapshot()['settings']['interfaces'])
        for interfaces in ([], 'eth0', [None], ['eth0', 'eth0'], ['eth 0'], ['../eth0'], ['.'], ['..'], ['lo'],
                           ['x' * 16], [f'eth{i}' for i in range(17)]):
            with self.subTest(interfaces=interfaces), self.assertRaises(points.BacnetError) as invalid:
                self.save([], interfaces=interfaces)
            self.assertEqual(invalid.exception.code, 'bacnet_request_invalid')
        manual = self.save([], interfaces=['wlan0', 'eth0'])
        self.assertEqual(manual['settings']['interfaces'], ['eth0', 'wlan0'])
        earlier['name'] = 'Gateway del laboratorio'
        changed = points.save(self.path, dict(revision=manual['revision'], settings=earlier, selected=[]), self.now)
        self.assertEqual(changed['settings']['interfaces'], ['eth0', 'wlan0'])
        self.assertEqual(changed['settings']['name'], earlier['name'])
        self.assertIsNone(self.save([], interfaces=None)['settings']['interfaces'])

    def test_container_readiness_uses_current_listener_and_inventory(self):
        self.assertFalse(points.host_runtime_ready(self.path, self.now))
        self.assertTrue(points.record_host_network(self.path, [], self.now))
        self.assertTrue(points.host_runtime_ready(self.path, self.now))
        config = self.save([], interfaces=['eth0'])
        self.assertFalse(points.host_runtime_ready(self.path, self.now))
        addresses = [{'interface': 'eth0', 'address': '192.0.2.8'}]
        revision = config['revision']
        points.record_runtime(self.path, revision, 'active', addresses, 'bacnet_bind_failed', self.now)
        self.assertFalse(points.host_runtime_ready(self.path, self.now))
        points.record_runtime(self.path, revision, 'active', addresses, None, self.now)
        self.assertTrue(points.host_runtime_ready(self.path, self.now))
        self.assertFalse(points.host_runtime_ready(self.path, self.now + points.RUNTIME_MAX_AGE + 1))

    def test_atomic_write_guard_checks_selection_uid_boot_and_identity_conflict(self):
        entries=self.snapshot()['points']
        target=next(p for p in entries if p['direction']=='write')
        self.save([target['key']])
        self.conn.execute('BEGIN IMMEDIATE')
        _, valid=points.validate_selected(self.conn,target['key'])
        self.assertEqual((valid['action']['id'],valid['device_uid'],valid['catalog_tag']), ('setpoint',UID,TAG))
        self.assertTrue(self.conn.in_transaction)
        self.conn.execute("UPDATE identity_bindings SET conflict=1 WHERE origin=1")
        with self.assertRaises(points.BacnetError):
            points.validate_selected(self.conn,target['key'])
        self.conn.rollback()
        self.conn.execute("UPDATE identity_bindings SET boot=4 WHERE origin=1");self.conn.commit()
        self.assertEqual(self.selected()[0]['state'],'unavailable')
        self.conn.execute("UPDATE identity_bindings SET uid=?,boot=3 WHERE origin=1",(OTHER,));self.conn.commit()
        with self.assertRaises(points.BacnetError):
            points.validate_selected(self.conn,target['key'])
        self.assertEqual(self.selected()[0]['state'],'unavailable')

    def test_captures_use_uid_catalog_time_status_and_newest_proven_value(self):
        self.save([p['key'] for p in self.snapshot()['points']])
        self.sample(990,[23,1],[0,0])
        self.sample(980,[25,0],[0,0],cellular=True,received=999)
        self.sample(995,[99,0],uid=OTHER)
        self.sample(998,[99,0],tag='ffffffffffffffff')
        actual={p['entry_id']:p for p in self.selected()}
        self.assertEqual((actual['temp']['value'],actual['relay']['value'],actual['setpoint']['value']), (23,True,23))
        self.sample(1000,[24,0],[3,0],cellular=True)
        actual={p['entry_id']:p for p in self.selected()}
        self.assertTrue(actual['temp']['fault'] and actual['setpoint']['fault'])
        self.assertIs(actual['relay']['value'],False)
        self.now=2000
        actual={p['entry_id']:p for p in self.selected()}
        self.assertTrue(all(p['fault'] for p in actual.values()))
        self.assertIsNone(actual['temp']['value'])
        self.assertIsNone(actual['setpoint']['value'])
        self.assertIs(actual['relay']['value'], False)
        self.assertEqual(actual['relay']['observed_at'],1000)

    def test_runtime_is_scoped_to_revision_and_cannot_leak_free_text(self):
        self.assertEqual(self.save([])['runtime']['state'],'starting')
        self.assertEqual(points.snapshot(self.path,self.now+46)['runtime'],
                         dict(state='unavailable',addresses=[],reason='bacnet_runtime_stale'))
        addresses = [dict(interface='eth0',address='192.0.2.8')]
        self.assertTrue(points.record_runtime(self.path,1,'active',addresses,None,self.now))
        self.assertEqual(self.snapshot()['runtime'],dict(state='active',addresses=addresses,reason=None))
        self.assertFalse(points.record_runtime(self.path,0,'unavailable',[],'bacnet_bind_failed',self.now))
        with self.assertRaises(points.BacnetError):
            points.record_runtime(self.path,1,'unavailable',[],'Cannot open secret/path',self.now)
        self.now+=46
        self.assertEqual(self.snapshot()['runtime']['reason'],'bacnet_runtime_stale')
        self.save([],enabled=False)
        self.assertFalse(points.record_runtime(self.path,1,'active',addresses,None,self.now))
        self.assertEqual(self.snapshot()['runtime']['state'],'disabled')

    def test_vector_coils_and_wide_values_are_not_truncated(self):
        self.catalog([reading('coil1',1,1,'','uint16'),reading('coil2',1,2,'','uint16'),
                      reading('wide',3,30,'','uint32',count=2)],
                     [action(id='coils',function='write_multiple_coils',type=None,count=2,
                             read_channels=[0,1],ui={'kind':'switch'}),
                      action(id='writewide',function='write_multiple_registers',type='uint32',count=2,
                             read_channels=[],read_signature=0)])
        self.save([p['key'] for p in self.snapshot()['points']])
        self.sample(990,[1,0,4294967295])
        actual={p['entry_id']:p for p in self.selected()}
        self.assertEqual((actual['coils']['object_type'],actual['coils']['value']),('bitstring-value',[True,False]))
        self.assertEqual((actual['wide']['object_type'],actual['wide']['value']),('large-analog-value',4294967295))
        self.assertEqual((actual['writewide']['object_type'],actual['writewide']['value']),('large-analog-value',None))
        self.assertTrue(actual['writewide']['state']=='available' and actual['writewide']['fault'])
