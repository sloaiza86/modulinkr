"""Registra un catálogo transportado por supernodo antes de acreditar su ruta."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from buffer import GatewayBuffer
import identity
import node_commands
from test_nbiot_observation import publisher


def catalog(node=1, *, version='0.0.88+test', reads=None, writes=()):
    def string(text):
        raw=text.encode();return bytes([len(raw)])+raw
    reads = ['r'+str(i) for i in range(4)] if reads is None else reads
    blob=string(version)+string('Nodo')+bytes([len(reads)])
    for i, read_id in enumerate(reads):
        blob+=string(read_id)+string(('Lectura '+str(i)).ljust(32))+string('C')
    blob += bytes([len(writes)])
    for _, write_id in writes:
        blob += string(write_id) + string('Escritura') + string('C')
    blob += string('3.3')+b'C'+bytes([0x57,1,len(writes)])
    for index, (device, _) in enumerate(writes):
        blob += struct.pack('<BBBBIff',device,6,0,1,index+1,1,0) + string('Dispositivo')
    blob += bytes([0x55,1,len(writes)])
    for index, _ in enumerate(writes):
        blob += struct.pack('<HBBIH',index+1,0,0,0,0)
    blob += bytes([0x49,node,0x52,1,len(reads)])
    for i in range(len(reads)): blob+=struct.pack('<BBBHBBBff',0,1,4,i+1,1,0,0,.1,0)
    return blob


class CatalogRelayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.buf=GatewayBuffer(str(Path(self.tmp.name)/'buffer.db'));self.addCleanup(self.buf.close)
        for n in (1,2,255): identity.observe(self.buf.conn,n,f'{n:012x}',1)
        self.buf.conn.commit()
        with patch.dict(os.environ,{},clear=True): self.pub=publisher.MqttPublisher(self.buf)

    def message(self,topic,payload,*,retained=False):
        payload=dict(payload,schema_version='4.0',deployment_id=self.pub.deployment)
        self.pub._on_message(None,None,types.SimpleNamespace(topic=self.pub.topic_prefix+topic,
            retain=retained,payload=json.dumps(payload).encode()))
        self.pub.drain_nbiot()

    def register(self,blob,tag=None,*,boot=2):
        tag=tag or hashlib.sha256(blob).hexdigest()[:16]
        total=(len(blob)+159)//160
        for i in list(reversed(range(total)))+[0]:
            self.message('/1/register/'+tag+'/'+str(i),dict(node_id=1,device_uid=f'{1:012x}',boot_id=boot,
                catalog_tag=tag,frag_idx=i,frag_total=total,catalog_fragment=blob[i*160:(i+1)*160].hex(),
                publisher=2,publisher_uid=f'{2:012x}',publisher_boot=1,path=[1,2]))
        return tag

    def fragment(self, tag, index, total, data, *, origin=1, uid='000000000001', boot=2):
        self.message(f'/{origin}/register/{tag}/{index}', dict(node_id=origin,
            device_uid=uid, boot_id=boot, catalog_tag=tag, frag_idx=index, frag_total=total,
            catalog_fragment=data.hex() if isinstance(data, bytes) else data))

    def pending_scopes(self):
        return self.buf.conn.execute('''SELECT origin,uid,boot,tag,count(*) FROM identity_catalog_fragments
            GROUP BY origin,uid,boot,tag ORDER BY origin,uid,boot,tag''').fetchall()

    def test_conflicting_duplicate_clears_only_its_scope_and_retries(self):
        blob = catalog()
        tag = hashlib.sha256(blob).hexdigest()[:16]
        uid = '000000000001'
        other_uid = '000000000022'
        self.fragment(tag, 0, 2, blob[:160])
        self.fragment(tag, 0, 2, blob[:160])
        self.fragment(tag, 0, 2, blob[:160], boot=3)
        self.fragment(tag, 0, 2, blob[:160], uid=other_uid)
        self.fragment(tag, 0, 2, blob[:160], origin=2)
        self.fragment(tag, 0, 2, b'bad')
        self.assertEqual(self.pending_scopes(), [
            (1, uid, 3, tag, 1), (1, other_uid, 2, tag, 1), (2, uid, 2, tag, 1)])
        self.assertEqual(self.buf.conn.execute('SELECT boot,conflict FROM identity_bindings WHERE origin=1').fetchone(), (1, 0))
        self.assertEqual(self.buf.conn.execute('SELECT uid FROM identity_sightings WHERE origin=1').fetchall(), [(uid,)])
        raw, = self.buf.conn.execute('SELECT payload_json FROM identity_quarantine').fetchone()
        evidence = json.loads(raw)
        self.assertEqual(evidence['catalog_error'], 'conflicting_catalog_fragment_data')
        self.assertEqual(evidence['catalog_fragments'][0]['sha256'], hashlib.sha256(blob[:160]).hexdigest())
        self.fragment(tag, 1, 2, blob[160:])
        self.assertIsNone(self.buf.catalog_get(1))
        self.fragment(tag, 0, 2, blob[:160])
        self.assertEqual(self.buf.catalog_get(1)['catalog_tag'], tag)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone(), (1,))
        self.assertEqual(self.buf.conn.execute("SELECT active FROM identity_incidents WHERE kind='catalog_conflict'").fetchone(), (0,))

    def test_wrong_hash_does_not_bind_unknown_origin_and_same_tag_can_retry(self):
        blob = catalog(3)
        tag = hashlib.sha256(blob).hexdigest()[:16]
        uid = '000000000003'
        self.fragment(tag, 0, 2, b'bad', origin=3, uid=uid)
        self.fragment(tag, 1, 2, blob[160:], origin=3, uid=uid)
        self.assertFalse(self.pending_scopes())
        self.assertIsNone(self.buf.conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone())
        self.fragment(tag, 0, 2, blob[:160], origin=3, uid=uid)
        self.fragment(tag, 1, 2, blob[160:], origin=3, uid=uid)
        self.assertEqual(self.buf.catalog_get(3)['catalog_tag'], tag)
        self.assertEqual(self.buf.conn.execute('SELECT uid,boot FROM identity_bindings WHERE origin=3').fetchone(), (uid, 2))

    def test_bad_count_data_or_size_clears_the_round(self):
        for tag, index, total, fragment, error in (
            ('11'*8, 1, 3, b'b', 'conflicting_catalog_fragment_total'),
            ('22'*8, 1, 14, b'b', 'invalid_catalog_fragment_index'),
            ('33'*8, 1, 2, 'zz', 'invalid_catalog_fragment_data'),
            ('44'*8, 1, 2, b'x'*161, 'invalid_catalog_fragment_data'),
            ('55'*8, 1, 2, b'', 'invalid_catalog_fragment_data'),
        ):
            with self.subTest(error=error, tag=tag):
                self.fragment(tag, 0, 2, b'a')
                self.fragment(tag, index, total, fragment)
                self.assertFalse(self.pending_scopes())
                raw, = self.buf.conn.execute('SELECT payload_json FROM identity_quarantine ORDER BY id DESC').fetchone()
                self.assertEqual(json.loads(raw)['catalog_error'], error)
        tag = '66'*8
        for index in range(13):
            self.fragment(tag, index, 13, b'x'*160)
        self.assertFalse(self.pending_scopes())
        raw, = self.buf.conn.execute('SELECT payload_json FROM identity_quarantine ORDER BY id DESC').fetchone()
        self.assertEqual(json.loads(raw)['catalog_error'], 'catalog_too_large')

    def test_round_persists_and_expires_as_a_whole_from_the_first_fragment(self):
        blob = catalog()
        tag = hashlib.sha256(blob).hexdigest()[:16]
        initial = time.time()
        with patch.object(publisher.time, 'time', return_value=initial):
            self.fragment(tag, 0, 2, blob[:160])
            self.fragment('aa'*8, 0, 3, b'a')
        restarted = GatewayBuffer(str(Path(self.tmp.name)/'buffer.db'))
        self.addCleanup(restarted.close)
        with patch.dict(os.environ, {}, clear=True):
            self.pub = publisher.MqttPublisher(restarted)
        self.buf = restarted
        with patch.object(publisher.time, 'time', return_value=initial + 1799):
            self.fragment(tag, 1, 2, blob[160:])
            self.fragment('aa'*8, 1, 3, b'b')
            self.assertEqual(self.buf.catalog_get(1)['catalog_tag'], tag)
            self.assertEqual(len(self.pending_scopes()), 1)
        with patch.object(publisher.time, 'time', return_value=initial + 1800):
            self.pub._catalog_expiry_check = 0
            self.pub.drain_nbiot()
            self.assertFalse(self.pending_scopes())

    def test_parser_rejects_duplicate_reads_and_accepts_zero_reads(self):
        for invalid, reason in (
            (catalog(reads=['r', 'r']), 'duplicate_catalog_read_id'),
            (catalog(reads=['r'], writes=[(0, 'r')]), 'duplicate_catalog_device_entry_id'),
            (catalog(writes=[(0, 'action0'), (0, 'action0')]), 'duplicate_catalog_device_entry_id'),
            (catalog(reads=['r'+str(i) for i in range(9)]), 'catalog_read_limit_exceeded'),
        ):
            with self.subTest(reason=reason):
                self.register(invalid)
                self.assertIsNone(self.buf.catalog_get(1))
                raw, = self.buf.conn.execute('SELECT payload_json FROM identity_quarantine ORDER BY id DESC').fetchone()
                self.assertEqual(json.loads(raw)['catalog_error'], reason)
        tag = self.register(catalog(reads=[], writes=[(device, 'action0') for device in range(4)]))
        self.assertEqual(self.buf.catalog_get(1)['catalog_tag'], tag)
        self.assertEqual(self.buf.catalog_get(1)['reads'], [])
        self.assertEqual([(writing['device'], writing['id']) for writing in self.buf.catalog_get(1)['writes']],
                         [(device, 'action0') for device in range(4)])

    def test_previous_fragment_storage_is_archived_without_replaying_it(self):
        with sqlite3.connect(':memory:') as conn:
            conn.execute('''CREATE TABLE identity_catalog_fragments(
                uid TEXT,tag TEXT,idx INTEGER,total INTEGER,data BLOB,PRIMARY KEY(uid,tag,idx))''')
            old_fragment = ('000000000001', '11'*8, 0, 2, b'old')
            conn.execute('INSERT INTO identity_catalog_fragments VALUES(?,?,?,?,?)', old_fragment)
            identity.init(conn)
            identity.init(conn)
            self.assertEqual(conn.execute('SELECT * FROM identity_catalog_fragments_unscoped').fetchone(), old_fragment)
            self.assertIsNone(conn.execute('SELECT * FROM identity_catalog_fragments').fetchone())

    def sample(self,tag,seq):
        now=int(time.time())
        self.message('/2/telemetry',dict(publisher_uid=f'{2:012x}',publisher_boot=1,samples=[dict(
            origin=1,device_uid=f'{1:012x}',boot_id=2,catalog_tag=tag,ts=now,seq=seq,
            v=[21,22,23,24],st=[0,0,0,0],path=[1,2],path_at=now)]))

    def test_catalog_recovers_route_without_gateway_lora_and_preserves_quarantine(self):
        blob=catalog();self.assertGreater(len(blob),160)
        tag=hashlib.sha256(blob).hexdigest()[:16]
        self.sample(tag,1)
        self.assertIsNone(node_commands.route(self.buf.conn,1,'nbiot',time.time()))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone()[0],1)
        self.register(blob)
        self.assertEqual(self.buf.catalog_get(1)['fw_version'],'0.0.88+test')
        self.assertEqual(self.buf.conn.execute("SELECT count(*) FROM identity_incidents WHERE active=1 AND kind='catalog_missing'").fetchone()[0],0)
        self.sample(tag,2)
        self.assertEqual(node_commands.route(self.buf.conn,1,'nbiot',time.time()),([2,1],2))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone()[0],1)

    def test_another_nodes_catalog_is_not_accepted(self):
        self.register(catalog(2))
        self.assertIsNone(self.buf.catalog_get(1))
        self.assertEqual(self.buf.conn.execute("SELECT count(*) FROM identity_incidents WHERE kind='catalog_conflict' AND active=1").fetchone()[0],1)

    def test_fragment_topic_and_retention_must_match_the_catalog_message(self):
        blob = catalog()
        tag = hashlib.sha256(blob).hexdigest()[:16]
        payload = dict(node_id=1, device_uid='000000000001', boot_id=2,
                       catalog_tag=tag, frag_idx=0, frag_total=(len(blob)+159)//160,
                       catalog_fragment=blob[:160].hex())
        for topic, retained in (('/1/register', False), (f'/1/register/{tag}/1', False),
                                ('/1/register/0011223344556677/0', False),
                                (f'/1/register/{tag}/0', True)):
            with self.subTest(topic=topic, retained=retained):
                self.message(topic, payload, retained=retained)
                self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_catalog_fragments').fetchone(), (0,))
                self.assertEqual(self.buf.conn.execute('SELECT boot FROM identity_bindings WHERE origin=1').fetchone(), (1,))
        self.message(f'/1/register/{tag}/0', payload)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_catalog_fragments').fetchone(), (1,))

    def test_wrong_hash_cannot_enable_a_route(self):
        self.register(catalog(),'00'*8)
        self.assertIsNone(self.buf.catalog_get(1))
        self.assertIsNone(node_commands.route(self.buf.conn,1,'nbiot',time.time()))

    def test_delayed_catalog_is_archived_and_reactivates_only_after_a_new_boot(self):
        first = catalog()
        current_tag = self.register(catalog(version='0.0.89+test'), boot=4)
        historical_tag = self.register(first, boot=2)
        stored = self.buf.catalog_get(1)
        self.assertEqual((stored['catalog_tag'], stored['boot_id']), (current_tag, 4))
        self.assertEqual(self.buf.conn.execute('SELECT boot FROM identity_bindings WHERE origin=1').fetchone(), (4,))
        historical_json, = self.buf.conn.execute('SELECT catalog_json FROM identity_catalogs WHERE origin=1 AND tag=?',
                                                 (historical_tag,)).fetchone()
        self.assertEqual(json.loads(historical_json)['catalog_tag'], historical_tag)
        self.sample(historical_tag, 1)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_quarantine').fetchone(), (0,))
        self.assertEqual(self.buf.catalog_get(1)['catalog_tag'], current_tag)
        self.assertEqual(self.buf.conn.execute('SELECT boot FROM identity_bindings WHERE origin=1').fetchone(), (4,))

        self.register(first, boot=5)
        current = self.buf.catalog_get(1)
        self.assertEqual((current['catalog_tag'], current['boot_id']), (historical_tag, 5))
        self.assertEqual(json.loads(self.pub._register_payload(1, current))['boot_id'], 5)

    def test_register_includes_only_catalog_device_names_and_addresses_for_read_only_devices(self):
        self.register(catalog(), boot=1)
        raw = dict(signature=14, devices=[dict(slave_id=5, name='Sensor', unused=1)])
        current = dict(self.buf.catalog_get(1), raw_modbus=raw, writes=[])
        payload = json.loads(self.pub._register_payload(1, current))
        self.assertEqual(payload['raw_modbus'], dict(signature=14, devices=[dict(slave_id=5, name='Sensor')]))
        self.assertEqual(payload['reads'], current['reads'])

    def test_another_tag_in_the_same_boot_cannot_be_registered(self):
        current_tag = self.register(catalog(), boot=4)
        self.register(catalog(version='0.0.89+test'), boot=4)
        self.assertEqual(self.buf.catalog_get(1)['catalog_tag'], current_tag)
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM identity_catalogs').fetchone(), (1,))


if __name__=='__main__':unittest.main()
