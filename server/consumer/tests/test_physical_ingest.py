"""Ingesta real en PostgreSQL aislado mediante el motor temporal PGlite."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import identity_ingest
from health import process_health


def binary_catalog(node=1, raw=False, reading=True):
    def string(value):
        encoded=value.encode()
        return bytes([len(encoded)])+encoded
    blob=b''.join(map(string,('0.0.96','Sensor')))+bytes([reading])
    if reading:
        blob+=b''.join(map(string,('temp','Temperatura','C')))
    blob+=bytes([0])+string('3.8')+b'C'+bytes([0x57,1,0,0x55,1,0,0x49,node,0x52,1,reading])
    if reading:
        blob+=struct.pack('<BBBHBBBff',0,1,3,0,1,0,0,1.0,0.0)
    if raw:
        blob+=bytes([0x58,1])+struct.pack('<IB',12345,1)+bytes([1])+string('Sensor')
    location=b'null'
    return blob+location+struct.pack('<H',len(location))+b'L\x01'


class Cursor:
    def __init__(self,db): self.db=db; self.rows=[]
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def execute(self,sql,params=()):
        count=0
        def replace(_):
            nonlocal count
            count+=1; return '$'+str(count)
        import re
        sql=re.sub('%s',replace,sql)
        result=self.db.query(sql,params)
        self.rowcount = result.get('affectedRows', 0)
        self.rows=result.get('rows',[])
        for row in self.rows:
            for i,field in enumerate(result.get('fields',[])):
                if row[i] is not None and field['dataTypeID'] in (20,21,23): row[i]=int(row[i])
                if row[i] is not None and field['dataTypeID']==17: row[i]=bytes.fromhex(row[i]['bytes'])
                if row[i] is not None and field['dataTypeID']==1016: row[i]=list(map(int,row[i]))
    def fetchone(self): return self.rows.pop(0) if self.rows else None
    def fetchall(self): result=self.rows; self.rows=[]; return result


class Database:
    def __init__(self, migrations=None):
        env=os.environ.copy()
        self.process=subprocess.Popen([shutil.which('node'),str(ROOT/'tests/identity_pg_bridge.mjs'),str(migrations or ROOT.parent/'db/migrations')],
                                      stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
        first=self.process.stdout.readline()
        if not first: raise RuntimeError(self.process.stderr.read())
        if not json.loads(first).get('ready'): raise RuntimeError(first)
    def query(self,sql,params=()):
        self.process.stdin.write(json.dumps(dict(sql=sql,params=[{'bytes':v.hex()} if isinstance(v,(bytes,bytearray)) else v for v in params]))+'\n'); self.process.stdin.flush()
        line=self.process.stdout.readline()
        if not line: raise RuntimeError(self.process.stderr.read())
        result=json.loads(line)
        if result.get('error'): raise RuntimeError(result['error'])
        return result
    def execute_script(self,sql):
        self.process.stdin.write(json.dumps(dict(script=True,sql=sql))+'\n');self.process.stdin.flush()
        result=json.loads(self.process.stdout.readline())
        if result.get('error'):raise RuntimeError(result['error'])
        return result
    def conn(self): return self
    def cursor(self): return Cursor(self)
    def commit(self): self.query('COMMIT')
    def rollback(self): self.query('ROLLBACK')
    def close(self):
        self.process.stdin.write('{"close":true}\n'); self.process.stdin.flush()
        self.process.stdin.close()
        self.process.wait(timeout=15)
        for stream in (self.process.stdin,self.process.stdout,self.process.stderr): stream.close()


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),'Se requiere el motor PostgreSQL temporal indicado en MODULINKR_TEST_PGLITE.')
class PhysicalIngestTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(); self.addCleanup(self.db.close)
        self.stats={k:0 for k in ('reg_bad','reg_ok','reg_synced','materialized','inserted','dup','quarantined','msg_bad')}
        self.catalog=dict(schema_version='4.0',deployment_id='010203040506',node_id=1,device_uid='aabbccddee01',catalog_tag='0011223344556677',
                          name='Sensor',reads=[dict(id='temp',name='Temperatura',unit='C',scale=1)])
        self.sample=dict(origin=1,device_uid=self.catalog['device_uid'],catalog_tag=self.catalog['catalog_tag'],boot_id=1,seq=1,ts=1000,v=[20.0])
    def register(self,**values): identity_ingest.register(self.db,1,dict(self.catalog,**values),self.stats)
    def replacement(self, number, retired, uid, tag, **values):
        return dict(self.catalog, device_uid=uid, catalog_tag=tag, boot_id=1, fw_version='0.0.97',
                    writes=[], location=None, replaces_uid=retired, operation_id=f'{number:032x}',
                    identity_resolution='usb_configuration_replacement', **values)
    def apply_replacement(self, payload):
        raw = json.dumps(payload, separators=(',', ':')).encode()
        return identity_ingest.apply_replacement_catalog(
            self.db, payload['operation_id'], payload, hashlib.sha256(raw).hexdigest(), self.stats)
    def fragment(self, tag, data, index=0, total=1, boot=1):
        self.register(catalog_tag=tag, boot_id=boot, catalog_fragment=data.hex(), frag_idx=index, frag_total=total)
    def send(self,**values):
        identity_ingest.telemetry(self.db,255,dict(schema_version='4.0',deployment_id=self.catalog['deployment_id'],samples=[dict(self.sample,**values)]),self.stats)
    def count(self,table): return int(self.db.query('SELECT count(*) FROM '+table)['rows'][0][0])

    def test_two_deployments_with_same_node_id_remain_separate(self):
        self.register(); self.send()
        self.catalog['deployment_id']='102030405060'
        self.register(); self.send(v=[99.0])
        self.assertEqual(self.count('samples'),1)
        self.db.query("SET search_path='ml_010203040506'")
        self.assertEqual(self.db.query('SELECT value FROM sample_values')['rows'][0][0],20.0)

    def test_session_reset_and_multipath_have_different_outcomes(self):
        self.register(); self.send(); self.send(); self.send(boot_id=2,v=[21.0])
        self.assertEqual(self.count('samples'),2)
        self.assertEqual(self.stats['dup'],1)

    def test_jsonb_integer_notation_preserves_catalog_read_identity(self):
        scale = struct.unpack('<f', struct.pack('<f', 3e38))[0]
        reading = dict(self.catalog['reads'][0], scale=scale, offset=-scale)
        self.register(reads=[reading])
        serialized, = self.db.query('SELECT catalog_json::text FROM identity_catalogs')['rows'][0]
        stored = json.loads(serialized)['reads'][0]
        self.assertIsInstance(stored['scale'], int)
        self.assertNotEqual(stored, reading)
        self.assertTrue(identity_ingest.same_catalog_read(stored, reading))
        self.assertFalse(identity_ingest.same_catalog_read(stored, dict(reading, scale=2e38)))
        self.assertFalse(identity_ingest.same_catalog_read(stored, dict(reading, offset='0')))

    def test_verified_existing_catalog_recovers_samples_held_during_conflict(self):
        self.register(boot_id=1)
        self.db.query("INSERT INTO identity_incidents(kind,origin,detail) VALUES('catalog_conflict',1,'Catalog conflict')")
        self.db.query('''INSERT INTO quarantine(origin,ts,seq,source,v,reason,device_uid,boot_id,catalog_tag,read_statuses)
            VALUES(1,to_timestamp(1000),1,'lora','[null]','identity_conflict',$1,1,$2,'[7]')''',
            (self.sample['device_uid'], self.sample['catalog_tag']))
        self.send(seq=2)
        self.assertEqual(self.count('quarantine'), 1)
        self.assertEqual(self.count('samples'), 1)
        self.register(boot_id=2, identity_resolution='verified_usb')
        self.assertEqual(self.count('quarantine'), 0)
        self.assertEqual(self.count('samples'), 2)
        self.assertEqual(self.db.query('SELECT read_statuses FROM samples WHERE seq=1')['rows'], [[[7]]])

    def test_cellular_receipt_marks_only_stored_or_matching_samples_by_position(self):
        self.register()
        self.send()
        samples = [self.sample, dict(self.sample, v=[99]), dict(self.sample, origin=3),
                   None, dict(self.sample, seq=-1)] + [None] * 10 + [dict(self.sample, seq=2, v=[None])]
        payload = dict(self.catalog, samples=samples)
        for attempt in range(2):
            with self.subTest(attempt=attempt):
                mask = identity_ingest.telemetry(self.db, 2, payload, self.stats)
                self.assertEqual(mask, (1 << 15) | 1)
        self.assertEqual(self.count('samples'), 2)
        self.assertEqual(self.count('quarantine'), 1)
        self.assertEqual(self.stats['quarantined'], 2)
        self.assertEqual(self.count('identity_incidents'), 1)
        self.assertEqual(self.stats['msg_bad'], 24)
        self.assertEqual(self.db.query('SELECT seq,source FROM samples ORDER BY seq')['rows'],
                         [[1, 'lora'], [2, 'nbiot']])

    def test_no_receipt_for_gateway_empty_or_oversized_batch(self):
        self.register()
        for publisher, length in ((255, 1), (1, 0), (1, 17)):
            with self.subTest(publisher=publisher, length=length):
                payload = dict(self.catalog, samples=[dict(self.sample, seq=i) for i in range(length)])
                self.assertEqual(identity_ingest.telemetry(self.db, publisher, payload, self.stats), 0)
        self.assertEqual(self.count('samples'), 17)

    def test_cellular_receipt_requires_equal_values_at_database_precision(self):
        self.register()
        def send(values):
            samples = [dict(self.sample, seq=i, v=[v]) for i, v in enumerate(values)]
            return identity_ingest.telemetry(self.db, 2, dict(self.catalog, samples=samples), self.stats)
        self.assertEqual(send([1e-8, 0.1, None, -0.0, 1.0]), 31)
        self.assertEqual(send([9e-8, 0.10000000149011612, 0, 0, 1.0000001192092896]), 10)
        self.assertEqual(send([1e39, 1e-100, 10**400, None]), 0)
        self.assertEqual(self.stats['msg_bad'], 3)
        self.assertEqual(self.count('samples'), 5)

    def test_both_transports_agree_on_float32_and_default_statuses(self):
        self.register()
        for seq, first, second in ((1, 255, 2), (2, 2, 255)):
            with self.subTest(first=first):
                sample = dict(self.sample, seq=seq, v=[0.1], path=[1, first])
                payload = dict(self.catalog, samples=[sample])
                self.assertEqual(identity_ingest.telemetry(self.db, first, payload, self.stats), int(first == 2))
                payload['samples'] = [dict(sample, v=[0.10000000149011612], st=[0], path=[1, second])]
                self.assertEqual(identity_ingest.telemetry(self.db, second, payload, self.stats), int(second == 2))
        self.assertEqual(self.count('samples'), 2)
        self.assertEqual(self.count('identity_incidents'), 0)
        self.assertEqual(self.db.query('SELECT read_statuses FROM samples ORDER BY seq')['rows'], [[[0]], [[0]]])

    def test_lora_duplicate_uses_the_same_float32_precision_as_cellular(self):
        self.register()
        self.send(v=[1.0])
        self.send(v=[1.0000001192092896])
        self.assertEqual(self.count('samples'), 1)
        self.assertEqual(self.db.query('SELECT value FROM sample_values')['rows'], [[1]])
        self.assertEqual(self.db.query('SELECT kind FROM identity_incidents')['rows'], [['sample_conflict']])

    def test_modbus_exception_code_is_part_of_duplicate_confirmation(self):
        self.register()
        self.send(v=[None], st=[0x16])

        def send(status):
            payload = dict(self.catalog, samples=[dict(self.sample, v=[None], st=[status])])
            return identity_ingest.telemetry(self.db, 2, payload, self.stats)

        self.assertEqual(send(0x26), 0)
        self.assertEqual(send(0x16), 1)
        self.assertEqual(self.count('samples'), 1)
        self.assertEqual(self.db.query('SELECT read_statuses FROM samples')['rows'], [[[0x16]]])
        self.assertEqual(self.db.query('SELECT kind FROM identity_incidents')['rows'], [['sample_conflict']])

    def test_migration_preserves_unrecorded_statuses_and_pending_cellular_receipts(self):
        self.register()
        self.send(v=[None], st=[0x16])
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.execute_script('ALTER TABLE public.samples DROP COLUMN read_statuses; '
                               'ALTER TABLE ml_010203040506.samples DROP COLUMN read_statuses')
        migration = ROOT.parent / 'db/migrations/011_sample_read_statuses.sql'
        self.db.execute_script(migration.read_text())
        self.db.query('SET SESSION AUTHORIZATION modulinkr')

        payload = dict(self.catalog, samples=[dict(self.sample, v=[None], st=[0x16])])
        self.assertEqual(identity_ingest.telemetry(self.db, 2, payload, self.stats), 1)
        self.assertEqual(self.db.query('SELECT read_statuses FROM samples')['rows'], [[None]])
        self.assertEqual(self.count('identity_incidents'), 0)
        self.assertEqual(self.count('samples'), 1)

    def test_malformed_modbus_statuses_do_not_store_or_confirm_samples(self):
        self.register()
        for status in ([], [0, 0], [True], [-1], [256], '0'):
            with self.subTest(status=status):
                payload = dict(self.catalog, samples=[dict(self.sample, st=status)])
                self.assertEqual(identity_ingest.telemetry(self.db, 2, payload, self.stats), 0)
        self.assertEqual(self.stats['msg_bad'], 6)
        self.assertEqual(self.count('samples'), 0)

    def test_quarantine_preserves_changed_evidence_and_materializes_after_retry(self):
        payload = dict(self.catalog, samples=[self.sample])
        def send(sample, publisher=2):
            return identity_ingest.telemetry(self.db, publisher, dict(payload, samples=[sample]), self.stats)
        for sample in (self.sample, dict(self.sample, st=[0]), dict(self.sample, v=[21.0])):
            self.assertEqual(send(sample), 0)
            self.assertEqual(send(sample), 0)
        self.assertEqual(self.count('quarantine'), 3)
        self.assertEqual(send(self.sample, publisher=255), 0)
        self.assertEqual(send(self.sample, publisher=255), 0)
        self.assertEqual(self.count('quarantine'), 4)
        self.db.query("UPDATE quarantine SET reason='length_mismatch' WHERE source='nbiot'")
        self.assertEqual(send(self.sample), 0)
        self.assertEqual(self.count('quarantine'), 5)
        next_sample = dict(self.sample, seq=2)
        self.assertEqual(send(next_sample), 0)
        self.register()
        self.assertEqual(self.count('samples'), 2)
        self.assertEqual(send(next_sample), 1)

    def test_failed_database_commit_cannot_emit_a_receipt(self):
        import consumer_service
        self.register()
        self.db.query('CREATE TEMP TABLE receipt_failure (v int UNIQUE DEFERRABLE INITIALLY DEFERRED)')
        self.db.query('BEGIN')
        self.db.query('INSERT INTO receipt_failure VALUES (1), (1)')
        consumer = consumer_service.Consumer.__new__(consumer_service.Consumer)
        consumer.db = self.db
        consumer.deployment = self.catalog['deployment_id']
        consumer.stats = dict.fromkeys(consumer_service.STATS_KEYS, 0)
        consumer.status = Mock()
        client = Mock()
        message = SimpleNamespace(topic=f'modulinkr/v2/{consumer.deployment}/2/telemetry', mid=1, qos=1,
                                  payload=json.dumps(dict(self.catalog, samples=[self.sample])).encode())
        with self.assertLogs(consumer_service.LOG, level='ERROR'):
            consumer._on_message(client, None, message)
        self.assertEqual(consumer.stats['infra_err'], 1)
        self.assertEqual(consumer.stats['inserted'], 0)
        self.assertEqual(self.count('samples'), 0)
        client.publish.assert_not_called()
        client.ack.assert_not_called()
        client.disconnect.assert_called_once_with()

    def test_old_catalog_decodes_backlog_after_new_catalog(self):
        self.register(); self.register(catalog_tag='8899aabbccddeeff',reads=[dict(id='temp',name='Temperatura',unit='F',scale=2)])
        self.send()
        rows=self.db.query('SELECT c.unit,v.value FROM sample_values v JOIN channels c USING(channel_id)')['rows']
        self.assertEqual(rows,[['C',20.0]])

    def test_catalog_reorder_preserves_unchanged_channels_and_old_sample_positions(self):
        first_tag = self.catalog['catalog_tag']
        second_tag = '8899aabbccddeeff'
        temperature = dict(id='temp', name='Temperatura', unit='C', address=10, scale=1)
        humidity = dict(id='rh', name='Humedad', unit='%RH', address=12, scale=1)
        self.register(boot_id=1, reads=[temperature, humidity])
        self.register(boot_id=2, catalog_tag=second_tag, reads=[humidity, dict(temperature, address=17)])
        self.send(catalog_tag=second_tag, boot_id=2, ts=1100, v=[52, 22])
        self.send(ts=1000, v=[19, 50])
        mapping = self.db.query('SELECT tag,channel_ids FROM identity_catalogs ORDER BY tag')['rows']
        self.assertEqual([row[0] for row in mapping], [first_tag, second_tag])
        previous, current = ([int(value) for value in row[1]] for row in mapping)
        self.assertEqual(previous[1], current[0])
        self.assertNotEqual(previous[0], current[1])
        rows = self.db.query('''SELECT s.catalog_tag,c.read_id,v.value FROM sample_values v
            JOIN samples s USING(sample_id) JOIN channels c USING(channel_id)
            ORDER BY s.ts,c.read_id''')['rows']
        self.assertEqual(rows, [[first_tag, 'rh', 50], [first_tag, 'temp', 19],
                                [second_tag, 'rh', 52], [second_tag, 'temp', 22]])

    def test_archived_catalog_cannot_displace_current_and_later_boot_can_restore_it(self):
        archived = self.catalog['catalog_tag']
        current = '8899aabbccddeeff'
        fahrenheit = [dict(id='temp', name='Temperatura', unit='F', scale=2)]

        def active_units():
            return self.db.query('SELECT unit FROM channels WHERE active_to IS NULL')['rows']

        self.register(catalog_tag=current, boot_id=2, reads=fahrenheit)
        identity_ingest.register(self.db, 1, dict(self.catalog, boot_id=1), self.stats, historical=True)
        self.assertEqual(active_units(), [['F']])
        self.send()
        self.assertEqual(self.count('samples'), 1)
        self.register(boot_id=1)
        self.register(boot_id=2)
        self.assertEqual(active_units(), [['F']])
        self.register(boot_id=3)
        self.assertEqual(active_units(), [['C']])
        self.register(catalog_tag=current, boot_id=2, reads=fahrenheit)
        self.assertEqual(active_units(), [['C']])
        self.assertEqual(self.db.query('SELECT catalog_tag FROM node_location_configs')['rows'], [[archived]])

    def test_retained_mqtt_catalog_archives_and_current_topic_are_distinct(self):
        import consumer_service

        consumer = consumer_service.Consumer.__new__(consumer_service.Consumer)
        consumer.db = self.db
        consumer.deployment = self.catalog['deployment_id']
        consumer.stats = dict.fromkeys(consumer_service.STATS_KEYS, 0)
        consumer.status = Mock()
        client = Mock()
        prefix = f'modulinkr/v2/{consumer.deployment}/1/register'
        tag = self.catalog['catalog_tag']

        def register(topic, catalog, mid):
            message = SimpleNamespace(topic=topic, mid=mid, qos=1, payload=json.dumps(catalog).encode())
            consumer._on_message(client, None, message)
            client.ack.assert_called_with(mid, 1)

        register(f'{prefix}/{tag}', dict(self.catalog, boot_id=1), 1)
        self.assertEqual(self.count('identity_catalogs'), 1)
        self.assertEqual(self.db.query('SELECT unit FROM channels WHERE active_to IS NULL')['rows'], [])
        self.send()
        self.assertEqual(self.count('samples'), 1)
        register(prefix, dict(self.catalog, boot_id=1), 2)
        self.assertEqual(self.db.query('SELECT unit FROM channels WHERE active_to IS NULL')['rows'], [['C']])
        with self.assertLogs(consumer_service.LOG, level='WARNING'):
            register(f'{prefix}/8899aabbccddeeff', self.catalog, 3)
        self.assertEqual(consumer.stats['reg_bad'], 1)
        self.assertEqual(consumer.stats['infra_err'], 0)
        client.disconnect.assert_not_called()

    def test_matching_catalog_can_supply_missing_device_names_but_cannot_replace_them(self):
        self.register(boot_id=1)
        raw = dict(signature=12, devices=[dict(slave_id=2, name='Sensor')])
        self.register(boot_id=1, raw_modbus=raw)
        self.register(boot_id=2, raw_modbus=dict(signature=12, devices=[dict(slave_id=2, name='Other')]))
        stored = self.db.query("SELECT catalog_json FROM identity_catalogs")['rows'][0][0]
        self.assertEqual(stored['raw_modbus'], raw)
        self.assertEqual(stored['boot_id'], 2)
        self.assertEqual(self.count('channels'), 1)

    def test_retained_catalog_can_fill_missing_write_metadata_without_blocking_samples(self):
        self.register(boot_id=1, writes=[])
        identity_ingest.register(self.db, 1, dict(self.catalog, boot_id=1,
            writes=[dict(id='setpoint', unit='C', address=40)]), self.stats, historical=True)
        self.assertEqual(self.count('identity_incidents'), 0)
        self.send()
        self.assertEqual(self.count('samples'), 1)

    def test_catalog_change_with_removed_renamed_and_new_reads_preserves_original_labels(self):
        old = dict(id='temp', name='Temperatura', unit='C', address=10, scale=1)
        removed = dict(id='rh', name='Humedad', unit='%RH', address=12, scale=1)
        changed = dict(old, name='Temperatura exterior', unit='F', scale=2)
        added = dict(id='pressure', name='Presión', unit='kPa', address=13, scale=1)
        tag = '8899aabbccddeeff'
        self.register(boot_id=1, reads=[old, removed])
        self.register(catalog_tag=tag, boot_id=2, reads=[added, changed])
        self.send(v=[19, 50])
        self.send(catalog_tag=tag, boot_id=2, ts=1100, v=[100, 66])
        rows = self.db.query('''SELECT c.name,c.unit,v.value,c.active_to IS NULL FROM sample_values v
            JOIN samples s USING(sample_id) JOIN channels c USING(channel_id)
            ORDER BY s.ts, c.read_id''')['rows']
        self.assertEqual(rows, [['Humedad', '%RH', 50, False], ['Temperatura', 'C', 19, False],
                                ['Presión', 'kPa', 100, True], ['Temperatura exterior', 'F', 66, True]])

    def test_sample_waits_for_its_specific_catalog(self):
        self.send(); self.assertEqual(self.count('quarantine'),1)
        self.register()
        self.assertEqual(self.count('samples'),1); self.assertEqual(self.count('quarantine'),0)

    def test_materialized_sample_preserves_original_received_at_after_retry(self):
        received_at = '2025-01-01 00:17:36.123456+00'
        payload = dict(self.catalog, samples=[dict(self.sample, st=[3])])
        self.assertEqual(identity_ingest.telemetry(self.db, 2, payload, self.stats), 0)
        receipt = self.db.query('UPDATE quarantine SET received_at=$1::timestamptz RETURNING received_at::text',
                                (received_at,))['rows']
        self.assertEqual(receipt, [[received_at]])

        self.register()
        self.register()
        self.assertEqual(identity_ingest.telemetry(self.db, 2, payload, self.stats), 1)

        recovered = self.db.query("""SELECT received_at::text, extract(epoch FROM ts)::integer, source, read_statuses, value
            FROM samples JOIN sample_values USING(sample_id)""")['rows']
        self.assertEqual(recovered, [[received_at, self.sample['ts'], 'nbiot', [3], 20.0]])
        self.assertEqual(self.count('quarantine'), 0)
        self.assertEqual(self.stats['materialized'], 1)

    def test_duplicate_id_does_not_replace_the_registered_hardware(self):
        self.register(); self.register(device_uid='aabbccddee02')
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes')['rows'][0][0],self.catalog['device_uid'])
        self.assertEqual(self.count('identity_incidents'),1)

    def test_radio_health_repetitions_do_not_hide_a_replacement_with_same_counters(self):
        self.register(boot_id=1)
        first = self.catalog['device_uid']
        replacement = self.replacement(1, first, 'aabbccddee02', '8899aabbccddeeff')
        counts = dict(hlt_ok=0, hlt_bad=0, hlt_dup=0)

        def repeat_report(uid, fault):
            payload = dict(schema_version='4.0', deployment_id=self.catalog['deployment_id'],
                           node_id=1, device_uid=uid, boot_id=1, boots=1, reset_reason=1, fault=fault)
            for _ in range(3):
                process_health(self.db, 1, payload, counts)

        repeat_report(first, 'ninguno')
        self.assertEqual(counts, dict(hlt_ok=1, hlt_bad=0, hlt_dup=2))
        self.assertTrue(self.apply_replacement(replacement))
        repeat_report(replacement['device_uid'], 'receptor mudo')
        self.assertEqual(counts, dict(hlt_ok=2, hlt_bad=0, hlt_dup=4))
        self.assertEqual(self.db.query('SELECT device_uid,fault FROM node_health ORDER BY health_id')['rows'],
                         [[first, 'ninguno'], [replacement['device_uid'], 'receptor mudo']])

    def test_health_redelivery_after_commit_and_consumer_restart_is_idempotent(self):
        import consumer_service

        deployment = self.catalog['deployment_id']
        payload = dict(schema_version='4.0', deployment_id=deployment, node_id=1,
                       device_uid=self.catalog['device_uid'], boot_id=1, boots=1, fault='ninguno')
        message = SimpleNamespace(topic=f'modulinkr/v2/{deployment}/1/health', mid=42, qos=1,
                                  payload=json.dumps(payload).encode())

        def start_consumer():
            consumer = consumer_service.Consumer.__new__(consumer_service.Consumer)
            consumer.db = self.db
            consumer.deployment = deployment
            consumer.stats = dict.fromkeys(consumer_service.STATS_KEYS, 0)
            consumer.status = Mock()
            return consumer

        client = Mock()
        client.ack.side_effect = OSError('connection_lost')
        with self.assertLogs(consumer_service.LOG, level='ERROR'):
            start_consumer()._on_message(client, None, message)
        client.disconnect.assert_called_once_with()
        self.assertEqual(self.count('node_health'), 1)

        consumer = start_consumer()
        client = Mock()
        message.dup = True
        consumer._on_message(client, None, message)
        client.ack.assert_called_once_with(42, 1)
        self.assertEqual(consumer.stats['hlt_dup'], 1)
        message.payload = json.dumps(dict(payload, boot_id=2)).encode()
        message.mid, message.dup = 43, False
        consumer._on_message(client, None, message)
        self.assertEqual(consumer.stats['hlt_ok'], 1)
        self.assertEqual(self.db.query('SELECT boot_id::int FROM node_health ORDER BY health_id')['rows'],
                         [[1], [2]])

    def test_health_migration_preserves_unattributed_history_and_separates_assignments(self):
        self.register(boot_id=1)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.execute_script('''ALTER TABLE ml_010203040506.node_health
            DROP COLUMN device_uid, DROP COLUMN boot_id, DROP COLUMN assignment_id;
            CREATE UNIQUE INDEX previous_health ON ml_010203040506.node_health
                (node_id,boots,probes,reinits,resets,reboots);
            INSERT INTO ml_010203040506.node_health
                (node_id,fault,reset_reason,boots,probes,reinits,resets,reboots,tx_psend,tx_done,rx_valid)
                VALUES(1,'ninguno',1,1,0,0,0,0,0,0,0)''')
        migration = (ROOT.parent / 'db/migrations/020_node_health_identity.sql').read_text()
        self.db.execute_script(migration)
        self.db.execute_script(migration)
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        counts = dict(hlt_ok=0, hlt_bad=0, hlt_dup=0)
        for assignment in ['a'*32, 'b'*32, 'a'*32]:
            process_health(self.db, 1, dict(self.catalog, boot_id=1, boots=1, fault='ninguno',
                                            assignment_id=assignment), counts)
        self.assertEqual(counts, dict(hlt_ok=2, hlt_bad=0, hlt_dup=1))
        uid = self.catalog['device_uid']
        self.assertEqual(self.db.query('''SELECT device_uid,boot_id::int,assignment_id
            FROM node_health ORDER BY health_id''')['rows'], [[None, None, None], [uid, 1, 'a'*32], [uid, 1, 'b'*32]])

    def test_replace_accepts_late_history_and_existing_receipts_but_rejects_new_retired_samples(self):
        retired = self.catalog['device_uid']
        replacement = self.replacement(1, retired, 'aabbccddee02', '8899aabbccddeeff')

        def clock_seconds():
            return int(self.db.query('SELECT floor(extract(epoch FROM clock_timestamp()))')['rows'][0][0])

        def telemetry(publisher, uid, tag, ts, seq, value):
            sample = dict(self.sample, device_uid=uid, catalog_tag=tag, ts=ts, seq=seq, v=[value])
            return identity_ingest.telemetry(self.db, publisher,
                dict(deployment_id=self.catalog['deployment_id'], samples=[sample]), self.stats)

        self.register(boot_id=1)
        old_tag = self.catalog['catalog_tag']
        before = clock_seconds()
        already_stored = before + 120
        self.assertEqual(telemetry(1, retired, old_tag, already_stored, 9, 29), 1)
        archive = {key: replacement[key] for key in identity_ingest.ASSIGNMENT_CATALOG_FIELDS}
        identity_ingest.register(self.db, 1, archive, self.stats, historical=True)
        self.assertEqual(self.count('identity_node_replacements'), 0)
        self.assertFalse(self.apply_replacement(dict(replacement, replaces_uid='aabbccddee09')))
        self.assertEqual(self.count('identity_node_replacements'), 0)
        self.assertTrue(self.apply_replacement(replacement))
        self.assertTrue(self.apply_replacement(replacement))
        rows = self.db.query('''SELECT origin,retired_uid,replacement_uid,floor(extract(epoch FROM cutoff_at))::bigint
            FROM identity_node_replacements''')['rows']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:3], [1, retired, replacement['device_uid']])
        cutoff = int(rows[0][3])
        self.assertLessEqual(before, cutoff)
        self.assertLessEqual(cutoff, clock_seconds())
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'],
                         [[replacement['device_uid']]])

        self.assertEqual(telemetry(1, replacement['device_uid'], replacement['catalog_tag'], cutoff + 2, 1, 21), 1)
        self.assertEqual(telemetry(255, retired, old_tag, cutoff - 2, 2, 22), 0)
        self.assertEqual(telemetry(1, retired, old_tag, cutoff - 2, 2, 22), 1)
        self.assertEqual(telemetry(1, retired, old_tag, already_stored, 9, 29), 1)
        self.assertEqual(telemetry(1, retired, old_tag, cutoff + 3, 3, 23), 0)
        self.assertEqual(telemetry(255, retired, old_tag, cutoff + 4, 4, 24), 0)
        self.assertEqual(self.stats['dup'], 2)
        self.assertEqual(self.count('quarantine'), 0)
        self.assertEqual(self.db.query('''SELECT device_uid, seq, source, value FROM samples
            JOIN sample_values USING(sample_id) ORDER BY ts, seq''')['rows'],
            [[retired, 2, 'lora', 22], [replacement['device_uid'], 1, 'nbiot', 21], [retired, 9, 'nbiot', 29]])

    def test_reauthorization_preserves_closed_intervals_for_both_physical_devices(self):
        first = self.catalog['device_uid']
        second, third = 'aabbccddee02', 'aabbccddee03'
        tags = {first: self.catalog['catalog_tag'], second: '8899aabbccddeeff', third: 'fedcba9876543210'}
        self.register(boot_id=1)
        for number, (retired, replacement) in enumerate(((first, second), (second, third), (third, first)), 1):
            self.assertTrue(self.apply_replacement(self.replacement(number, retired, replacement, tags[replacement])))
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[first]])
        self.assertEqual(self.db.query('''SELECT retired_uid,replacement_uid FROM identity_node_replacements
            ORDER BY replacement_id''')['rows'], [[first, second], [second, third], [third, first]])

        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query('UPDATE ml_010203040506.identity_node_replacements SET cutoff_at=to_timestamp(replacement_id * 1000)')
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        outcomes = [(first, 999, 1), (first, 1000, 0), (second, 1250, 1), (second, 2000, 0),
                    (third, 2250, 1), (first, 2750, 0), (third, 3000, 0), (first, 3000, 1)]
        for sequence, (uid, captured, expected) in enumerate(outcomes, 1):
            with self.subTest(uid=uid, captured=captured):
                sample = dict(self.sample, device_uid=uid, catalog_tag=tags[uid], ts=captured, seq=sequence)
                self.assertEqual(identity_ingest.telemetry(self.db, 1,
                    dict(deployment_id=self.catalog['deployment_id'], samples=[sample]), self.stats), expected)
        self.assertEqual(self.db.query('SELECT device_uid,seq FROM samples ORDER BY ts,seq')['rows'],
                         [[first, 1], [second, 3], [third, 5], [first, 8]])

    def test_archived_catalog_only_materializes_retired_quarantine_before_the_cutoff(self):
        uid, archive_tag = self.catalog['device_uid'], '0102030405060708'
        self.register(boot_id=1)
        now = int(self.db.query('SELECT floor(extract(epoch FROM clock_timestamp()))')['rows'][0][0])
        self.send(catalog_tag=archive_tag, ts=now - 2, seq=2)
        self.send(catalog_tag=archive_tag, ts=now + 120, seq=3)
        self.assertEqual(self.count('quarantine'), 2)
        self.assertTrue(self.apply_replacement(self.replacement(1, uid, 'aabbccddee02', '8899aabbccddeeff')))
        identity_ingest.register(self.db, 1, dict(self.catalog, catalog_tag=archive_tag, boot_id=1),
                                 self.stats, historical=True)
        self.assertEqual(self.db.query('SELECT seq FROM samples')['rows'], [[2]])
        self.assertEqual(self.db.query('SELECT seq FROM quarantine')['rows'], [[3]])
        self.assertEqual(self.stats['materialized'], 1)

    def test_failed_catalog_commit_retains_the_original_uid_and_discards_the_cutoff(self):
        self.register(boot_id=1)
        self.db.query('CREATE TEMP TABLE replacement_failure (id int UNIQUE DEFERRABLE INITIALLY DEFERRED)')
        self.db.query('BEGIN')
        self.db.query('INSERT INTO replacement_failure VALUES (1), (1)')
        with self.assertRaisesRegex(RuntimeError, 'duplicate key'):
            self.apply_replacement(self.replacement(1, self.catalog['device_uid'], 'aabbccddee02', '8899aabbccddeeff'))
        self.db.rollback()
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'],
                         [[self.catalog['device_uid']]])
        self.assertEqual(self.count('identity_node_replacements'), 0)

    def test_orders_two_replacements_and_archives_retired_registrations_without_a_dispute(self):
        first, second, third = self.catalog['device_uid'], 'aabbccddee02', 'aabbccddee03'
        from_first = self.replacement(1, first, second, '8899aabbccddeeff')
        from_second = self.replacement(2, second, third, 'ffeeddccbbaa9988')
        self.register(boot_id=1)
        for payload in (from_first, from_second):
            archive = {key: payload[key] for key in identity_ingest.ASSIGNMENT_CATALOG_FIELDS}
            identity_ingest.register(self.db, 1, archive, self.stats, historical=True)
        self.assertFalse(self.apply_replacement(from_second))
        self.assertEqual(self.count('identity_incidents'), 0)
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[first]])
        self.assertTrue(self.apply_replacement(from_first))
        self.register(boot_id=1)
        self.assertEqual(self.count('identity_incidents'), 0)
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[second]])
        self.assertTrue(self.apply_replacement(from_second))
        self.assertTrue(self.apply_replacement(from_first))
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[third]])
        rows = self.db.query('''SELECT retired_uid,replacement_uid,operation_id,catalog_digest
            FROM identity_node_replacements ORDER BY replacement_id''')['rows']
        self.assertEqual(rows, [[p['replaces_uid'], p['device_uid'], p['operation_id'],
            hashlib.sha256(json.dumps(p, separators=(',', ':')).encode()).hexdigest()]
            for p in (from_first, from_second)])

    def test_unbound_retired_catalog_and_the_old_register_cannot_authorize_a_replacement(self):
        first, second = self.catalog['device_uid'], 'aabbccddee02'
        payload = self.replacement(1, first, second, '8899aabbccddeeff')
        identity_ingest.register(self.db, 1, self.catalog, self.stats, historical=True)
        self.assertFalse(self.apply_replacement(payload))
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[None]])
        self.register(boot_id=1)
        self.register(device_uid=second, catalog_tag=payload['catalog_tag'], boot_id=1,
                      replaces_uid=first, identity_resolution='verified_usb')
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[first]])
        self.assertEqual(self.count('identity_node_replacements'), 0)
        archive = {key: payload[key] for key in identity_ingest.ASSIGNMENT_CATALOG_FIELDS}
        archive.update(replaces_uid=first, identity_resolution=payload['identity_resolution'])
        identity_ingest.register(self.db, 1, archive, self.stats, historical=True)
        archived = self.db.query("""SELECT c.channel_ids, c.catalog_json ? 'replaces_uid',
            c.catalog_json ? 'identity_resolution', h.active_to IS NOT NULL FROM identity_catalogs c
            JOIN channels h ON h.channel_id=ANY(c.channel_ids) WHERE c.device_uid=$1""", (second,))['rows']
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0][1:], [False, False, True])
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[first]])
        self.assertEqual(self.count('identity_node_replacements'), 0)
        self.assertTrue(self.apply_replacement(payload))
        self.assertEqual(self.db.query('''SELECT c.channel_ids, h.active_to IS NULL FROM identity_catalogs c
            JOIN channels h ON h.channel_id=ANY(c.channel_ids) WHERE c.device_uid=$1''', (second,))['rows'],
            [[archived[0][0], True]])

    def test_adopts_unambiguous_legacy_cutoff_after_a_later_replacement(self):
        first, second, third = self.catalog['device_uid'], 'aabbccddee02', 'aabbccddee03'
        from_first = self.replacement(1, first, second, '8899aabbccddeeff')
        self.register(boot_id=1)
        self.assertTrue(self.apply_replacement(from_first))
        self.db.query('''UPDATE identity_node_replacements SET operation_id=NULL,catalog_digest=NULL
            WHERE operation_id=$1''', (from_first['operation_id'],))
        cutoff = self.db.query('SELECT cutoff_at FROM identity_node_replacements')['rows']
        self.assertTrue(self.apply_replacement(self.replacement(2, second, third, 'ffeeddccbbaa9988')))
        self.assertFalse(self.apply_replacement(dict(from_first, name='Different catalog')))
        self.assertTrue(self.apply_replacement(from_first))
        self.assertEqual(self.db.query('SELECT cutoff_at FROM identity_node_replacements WHERE operation_id=$1',
                                      (from_first['operation_id'],))['rows'], cutoff)
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[third]])
        self.assertEqual(self.count('identity_node_replacements'), 2)

    def test_rejects_an_ambiguous_legacy_pair_without_attaching_a_receipt(self):
        first, second = self.catalog['device_uid'], 'aabbccddee02'
        payload = self.replacement(1, first, second, '8899aabbccddeeff')
        self.register(boot_id=1)
        self.assertTrue(self.apply_replacement(payload))
        self.db.query('UPDATE identity_node_replacements SET operation_id=NULL,catalog_digest=NULL')
        self.db.query('''INSERT INTO identity_node_replacements(origin,retired_uid,replacement_uid)
            VALUES(1,$1,$2),(1,$2,$1)''', (second, first))
        self.assertFalse(self.apply_replacement(payload))
        self.assertEqual(self.db.query('SELECT operation_id FROM identity_node_replacements ORDER BY replacement_id')['rows'],
                         [[None], [None], [None]])

    def test_receipt_requires_scoped_mtls_qos_one_and_the_exact_original_bytes(self):
        import consumer_service

        payload = self.replacement(1, self.catalog['device_uid'], 'aabbccddee02', '8899aabbccddeeff')
        self.register(boot_id=1)
        base = f"modulinkr/v2/{payload['deployment_id']}"
        topic = f"{base}/255/replacement-catalog/{payload['operation_id']}"
        raw = json.dumps(payload, ensure_ascii=False).encode()
        consumer = consumer_service.Consumer.__new__(consumer_service.Consumer)
        consumer.authentication = 'client_certificate'
        consumer.deployment = payload['deployment_id']
        consumer.status = Mock()
        consumer.db = self.db
        consumer.stats = dict.fromkeys(consumer_service.STATS_KEYS, 0)
        client = Mock()
        client.publish.return_value.rc = 0
        msg = dict(topic=topic, retain=False, qos=1, payload=raw, mid=19)
        for change in ({'retain': True}, {'qos': 0},
                       {'topic': topic.replace('/255/', '/1/')},
                       {'topic': topic.removesuffix(payload['operation_id']) + 'f' * 32}):
            consumer._on_message(client, None, SimpleNamespace(**(msg | change)))
        consumer.authentication = 'password'
        consumer._on_message(client, None, SimpleNamespace(**msg))
        client.publish.assert_not_called()
        self.assertEqual(self.count('identity_node_replacements'), 0)

        consumer.authentication = 'client_certificate'
        for byte_string in (raw, raw + b' ', raw):
            consumer._on_message(client, None, SimpleNamespace(**(msg | {'payload': byte_string})))
        self.assertEqual(client.publish.call_count, 2)
        first_call, replay_call = client.publish.call_args_list
        self.assertEqual(first_call, replay_call)
        self.assertEqual(first_call.args[0], f"{base}/255/replacement-catalog-receipt/{payload['operation_id']}")
        self.assertEqual(first_call.kwargs, {'qos': 1, 'retain': False})
        self.assertEqual(json.loads(first_call.args[1]), dict(schema_version='4.0',
            deployment_id=payload['deployment_id'], operation_id=payload['operation_id'],
            digest=hashlib.sha256(raw).hexdigest()))
        self.assertEqual(self.count('identity_node_replacements'), 1)

    def test_cutoff_migration_provisions_existing_and_new_deployments_with_append_only_access(self):
        self.register(boot_id=1)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.execute_script('''DROP TABLE public.identity_node_replacements,
            ml_010203040506.identity_node_replacements''')
        migration = ROOT.parent / 'db/migrations/016_identity_node_replacements.sql'
        self.db.execute_script(migration.read_text())
        self.assertEqual(self.db.query('''SELECT to_regclass(
            'ml_010203040506.identity_node_replacements') IS NOT NULL''')['rows'], [[True]])
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        self.register(boot_id=1)
        self.register(deployment_id='102030405060', boot_id=1)
        for scope in ('ml_010203040506', 'ml_102030405060'):
            self.assertEqual(self.db.query('''SELECT has_table_privilege($1,'SELECT'),
                has_table_privilege($1,'INSERT'),has_table_privilege($1,'UPDATE,DELETE,TRUNCATE')''',
                (scope + '.identity_node_replacements',))['rows'], [[True, True, False]])

    def test_receipt_migration_preserves_existing_cutoff_and_grants_only_receipt_updates(self):
        first, second = self.catalog['device_uid'], 'aabbccddee02'
        self.register(boot_id=1)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.execute_script('''ALTER TABLE public.identity_node_replacements
            DROP COLUMN operation_id CASCADE, DROP COLUMN catalog_digest CASCADE;
            ALTER TABLE ml_010203040506.identity_node_replacements
            DROP COLUMN operation_id CASCADE, DROP COLUMN catalog_digest CASCADE;
            INSERT INTO ml_010203040506.identity_node_replacements(origin,retired_uid,replacement_uid,cutoff_at)
            VALUES(1,'aabbccddee01','aabbccddee02','2026-01-01T00:00:00Z');''')
        migration = ROOT.parent / 'db/migrations/018_replacement_catalog_receipts.sql'
        self.db.execute_script(migration.read_text())
        self.db.execute_script(migration.read_text())
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        self.register(boot_id=1)
        self.register(deployment_id='102030405060', boot_id=1)
        for scope in ('ml_010203040506', 'ml_102030405060'):
            table = scope + '.identity_node_replacements'
            self.assertEqual(self.db.query('''SELECT has_table_privilege($1,'SELECT,INSERT'),
                has_table_privilege($1,'UPDATE,DELETE,TRUNCATE'),
                has_column_privilege($1,'operation_id','UPDATE'),has_column_privilege($1,'catalog_digest','UPDATE'),
                has_column_privilege($1,'cutoff_at','UPDATE')''', (table,))['rows'], [[True, False, True, True, False]])
        self.assertEqual(self.db.query('''SELECT retired_uid,replacement_uid,operation_id,catalog_digest,
            cutoff_at=to_timestamp(1767225600) FROM ml_010203040506.identity_node_replacements''')['rows'],
            [[first, second, None, None, True]])

    def test_conflict_blocks_both_devices_until_explicit_resolution(self):
        self.register()
        self.send(st=[1])
        self.send(seq=9, v=[29])
        self.db.query('UPDATE samples SET read_statuses=NULL WHERE seq=9')
        self.register(device_uid='aabbccddee02')

        def cellular(**changes):
            return identity_ingest.telemetry(self.db, 2, dict(self.catalog, samples=[dict(self.sample, **changes)]), self.stats)

        self.assertEqual(cellular(st=[1]), 1)
        self.assertEqual(cellular(st=[2]), 0)
        self.assertEqual(cellular(seq=9, v=[29]), 0)
        self.assertEqual(cellular(seq=2, v=[21]), 0)
        self.assertEqual(cellular(seq=2, v=[22]), 0)
        self.assertEqual(cellular(seq=3, v=[23, 24]), 0)
        self.assertEqual(cellular(seq=4, device_uid='aabbccddee02'), 0)
        self.assertEqual(self.count('samples'), 2)
        self.register(identity_resolution=True)
        self.assertEqual(cellular(seq=2, v=[21]), 1)
        self.assertEqual(cellular(seq=9, v=[29]), 1)
        self.assertEqual(self.count('samples'), 3)
        self.assertEqual(self.count('quarantine'), 3)
        self.assertEqual(self.db.query('SELECT value FROM sample_values ORDER BY sample_id')['rows'], [[20], [29], [21]])
        self.assertEqual(self.db.query('SELECT read_statuses FROM samples WHERE seq=1')['rows'], [[[1]]])

    def test_binary_cellular_catalog_is_verified_before_materializing(self):
        blob=binary_catalog()
        tag=hashlib.sha256(blob).hexdigest()[:16]
        self.send(catalog_tag=tag)
        self.fragment(tag, blob)
        self.assertEqual(self.count('samples'),1)
        self.assertEqual(self.count('quarantine'),0)

    def test_raw_modbus_catalog_matches_gateway_after_fragment_reassembly(self):
        import protocol
        blob=binary_catalog(raw=True)
        decoded=protocol.parse_catalog(blob)
        self.assertNotIn('error',decoded)
        tag=hashlib.sha256(blob).hexdigest()[:16]
        self.register(catalog_tag=tag,reads=decoded['reads'],location=decoded['location'])
        fragments=[blob[i:i+40] for i in range(0,len(blob),40)]
        for index in reversed(range(len(fragments))):
            self.fragment(tag, fragments[index], index, len(fragments))
        self.send(catalog_tag=tag)
        self.assertEqual(self.count('identity_incidents'),0)
        self.assertEqual(self.count('quarantine'),0)
        self.assertEqual(self.count('samples'),1)
        self.assertEqual(self.stats['reg_bad'],0)

    def test_binary_catalog_with_other_node_identity_is_rejected(self):
        blob=binary_catalog(node=2,raw=True)
        tag=hashlib.sha256(blob).hexdigest()[:16]
        self.send(catalog_tag=tag)
        self.fragment(tag, blob)
        self.assertEqual(self.count('identity_incidents'),0)
        self.assertEqual(self.db.query('SELECT reason FROM identity_catalog_rejections')['rows'], [['invalid_catalog_descriptor']])
        self.assertEqual(self.count('samples'),0)
        self.assertEqual(self.count('quarantine'),1)

    def test_truncated_raw_modbus_catalog_is_rejected(self):
        blob=binary_catalog(raw=True)
        blob=blob[:-10]+blob[-8:]
        tag=hashlib.sha256(blob).hexdigest()[:16]
        self.fragment(tag, blob)
        self.assertEqual(self.count('identity_catalog_rejections'),1)
        self.assertEqual(self.count('identity_catalogs'),0)

    def test_conflicting_fragment_only_restarts_its_own_session(self):
        self.register(boot_id=1)
        blob = binary_catalog(raw=True)
        tag = hashlib.sha256(blob).hexdigest()[:16]
        first, second = blob[:40], blob[40:]
        self.fragment(tag, b'invalid', 0, 2, boot=2)
        self.fragment(tag, second, 1, 2, boot=3)
        self.send(seq=2)
        self.assertEqual(self.count('samples'), 1)
        self.assertEqual(self.count('identity_catalogs'), 1)
        self.assertEqual(self.count('identity_catalog_assembly_parts'), 2)
        self.fragment(tag, first, 0, 2, boot=2)
        self.fragment(tag, first, 0, 2, boot=2)
        self.register(catalog_tag=tag, boot_id=2, catalog_fragment=None, frag_idx=1, frag_total=2)
        self.fragment(tag, second, 1, 2, boot=2)
        self.assertEqual(self.count('identity_catalogs'), 2)
        self.assertEqual(self.db.query('SELECT boot_id::text,idx FROM identity_catalog_assembly_parts')['rows'], [['3', 1]])
        self.fragment(tag, first, 0, 2, boot=3)
        self.send(seq=3, catalog_tag=tag, boot_id=3)
        self.assertEqual(self.count('samples'), 2)
        self.assertEqual(self.count('identity_catalog_assembly_parts'), 0)
        self.assertEqual(self.db.query('SELECT reason FROM identity_catalog_rejections ORDER BY reason')['rows'],
                         [['catalog_fragment_conflict'], ['invalid_catalog_fragment_type']])

    def test_catalog_read_ids_are_global_and_write_ids_are_unique_per_device(self):
        tag = self.catalog['catalog_tag']
        read = dict(self.catalog['reads'][0], device=0)
        writes = [dict(id='setpoint', device=0), dict(id='setpoint', device=1)]
        self.register(boot_id=1, reads=[read], writes=writes)
        self.register(boot_id=2, reads=[read, dict(read, device=1)], writes=writes)
        self.register(boot_id=2, reads=[read], writes=[*writes, writes[0]])
        self.register(boot_id=2, reads=[read], writes=[dict(id=read['id'], device=0)])
        self.assertEqual(self.count('identity_catalogs'), 1)
        self.assertEqual(self.db.query('SELECT catalog_json->>\'boot_id\' FROM identity_catalogs WHERE tag=$1',
                                       (tag,))['rows'], [['1']])
        self.assertEqual(self.stats['reg_bad'], 3)

    def test_hash_failure_and_expired_assembly_can_retry(self):
        self.register(boot_id=1)
        blob = binary_catalog(raw=True)
        tag = hashlib.sha256(blob).hexdigest()[:16]
        first, second = blob[:40], blob[40:]
        self.fragment(tag, second, 1, 2, boot=2)
        self.fragment(tag, b'invalid', 0, 2, boot=2)
        self.assertEqual(self.count('identity_catalog_assembly_parts'), 0)
        self.send(seq=2)
        self.assertEqual(self.count('samples'), 1)
        self.fragment(tag, first, 0, 2, boot=2)
        self.db.query("UPDATE identity_catalog_assembly_parts SET received_at=now() - interval '1801 seconds'")
        self.fragment(tag, second, 1, 2, boot=2)
        self.assertEqual(self.count('identity_catalogs'), 1)
        self.fragment(tag, first, 0, 2, boot=2)
        self.send(seq=3, catalog_tag=tag, boot_id=2)
        self.assertEqual(self.count('samples'), 2)
        rejected = self.db.query('SELECT reason FROM identity_catalog_rejections ORDER BY reason')['rows']
        self.assertEqual(rejected, [['catalog_assembly_expired'], ['catalog_hash_mismatch']])

    def test_catalog_without_readings_keeps_identity_without_empty_samples(self):
        blob = binary_catalog(raw=True, reading=False)
        tag = hashlib.sha256(blob).hexdigest()[:16]
        self.fragment(tag, b'')
        self.fragment(tag, blob)
        self.send(catalog_tag=tag, v=[])
        self.assertEqual(self.count('identity_catalogs'), 1)
        self.assertEqual(self.count('samples'), 0)
        self.assertEqual(self.count('quarantine'), 0)
        self.assertEqual(self.stats['msg_bad'], 1)
        self.assertEqual(self.db.query('SELECT reason FROM identity_catalog_rejections')['rows'], [['invalid_catalog_fragment_size']])

    def test_assembly_migration_preserves_catalogs_and_legacy_fragment_evidence(self):
        self.register()
        self.send()
        self.db.query('INSERT INTO identity_catalog_fragments VALUES($1,$2,0,2,$3)',
                      (self.sample['device_uid'], self.sample['catalog_tag'], b'old incomplete round'))
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.execute_script('''DROP TABLE public.identity_catalog_assembly_parts,public.identity_catalog_rejections,
            ml_010203040506.identity_catalog_assembly_parts,ml_010203040506.identity_catalog_rejections''')
        migration = ROOT.parent / 'db/migrations/012_catalog_assembly.sql'
        self.db.execute_script(migration.read_text())
        self.db.query('SET SESSION AUTHORIZATION modulinkr')

        self.fragment(self.sample['catalog_tag'], b'current incomplete round', total=2)
        self.assertEqual(self.count('identity_catalog_fragments'), 1)
        self.assertEqual(self.count('identity_catalog_assembly_parts'), 1)
        self.assertEqual(self.count('identity_catalogs'), 1)
        self.assertEqual(self.count('samples'), 1)

    def test_changed_payload_with_same_identity_creates_incident(self):
        self.register(); self.send(); self.send(v=[99.0])
        self.assertEqual(self.count('samples'),1)
        self.assertEqual(self.db.query('SELECT value FROM sample_values')['rows'][0][0],20.0)
        self.assertEqual(self.count('identity_incidents'),1)

    def test_lora_values_out_of_real_range_do_not_prevent_later_storage(self):
        self.register()
        self.send(v=[1e40])
        self.send(v=[1e-50])
        self.assertEqual(self.count('samples'), 0)
        self.assertEqual(self.stats['msg_bad'], 2)
        self.send(v=[20.0])
        self.assertEqual(self.count('samples'), 1)
        self.assertEqual(self.db.query('SELECT value FROM sample_values')['rows'][0][0], 20.0)

    def test_scope_creation_does_not_touch_legacy_tables(self):
        self.register(); self.send()
        self.assertEqual(self.count('public.samples'),0)
        self.assertEqual(self.count('public.nodes'),0)


if __name__=='__main__': unittest.main()
