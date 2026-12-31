"""Ubicaciones mediante ingesta y API autenticada sobre PostgreSQL temporal."""
import copy
import hashlib
import json
import os
import shutil
import struct
import unittest

import test_postgres_queries as fixture
import identity_ingest


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PostgreSQL temporal no configurado')
class LocationApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.factory = fixture.CertificateFactory()

    def setUp(self):
        fixture.QueryTests.setUp(self)
        self.catalog = dict(schema_version='4.0', deployment_id=self.deployment, node_id=2,
            device_uid='223344556677', catalog_tag='1122334455667788', name='GPS',
            location=dict(initial=dict(latitude=40, longitude=-3), source='modbus', modbus=dict(
                slave_id=1, latitude_read_id='gps_lat', longitude_read_id='gps_lon',
                fix_read_id='gps_fix', valid_fix_values=[1], max_age_s=60)),
            reads=[dict(id=key,name=key,slave_id=1,function=4) for key in ('gps_lat','gps_lon','gps_fix')])
        self.register()

    def tearDown(self):
        fixture.QueryTests.tearDown(self)

    def register(self, catalog=None):
        identity_ingest.register(self.process, 2, catalog or self.catalog, self.stats)

    def send(self, ts=1000, values=None, tag=None, seq=1, statuses=None, publisher=255):
        sample = dict(origin=2,device_uid=self.catalog['device_uid'],catalog_tag=tag or self.catalog['catalog_tag'],
                      boot_id=1,seq=seq,ts=ts,v=values if values is not None else [41,-4,1])
        if statuses is not None:
            sample['st'] = statuses
        identity_ingest.telemetry(self.process, publisher, dict(deployment_id=self.deployment,samples=[sample]), self.stats)

    def current(self):
        result = self.client.get('/api/v1/locations', headers=self.headers)
        self.assertEqual(result.status_code,200,result.text)
        return next(item for item in result.json()['nodes'] if item['node_id'] == 2)

    def test_initial_gps_stale_and_delayed_delivery(self):
        self.assertEqual(self.current()['status'],'initial')
        self.send()
        self.assertEqual(self.current()['status'],'last_known')
        self.send(900,[42,-5,1])
        self.send(1010,[42,-5,0])
        self.send(1011,[42,None,1])
        self.send(1012,[42,-5,1],statuses=[0,2,0])
        self.assertEqual(self.current()['latitude'],41)
        self.assertEqual(self.current()['captured_at'],1000)

    def test_old_catalog_values_remain_interpreted_by_their_original_definition(self):
        self.catalog['boot_id'] = 1
        self.register()
        updated = copy.deepcopy(self.catalog)
        updated['catalog_tag']='8899aabbccddeeff'
        updated['boot_id'] = 2
        updated['reads'].reverse()
        self.register(updated)
        self.send()
        self.assertEqual(self.current()['latitude'],41)
        self.send(1010,[1,-5,42],tag=updated['catalog_tag'])
        self.assertEqual(self.current()['latitude'],42)
        self.register(self.catalog)
        current = self.process.query('SELECT catalog_tag FROM node_location_configs WHERE origin=2')['rows']
        self.assertEqual(current,[[updated['catalog_tag']]])

    def test_conflicting_catalog_keeps_the_verified_location(self):
        self.send()
        modified=copy.deepcopy(self.catalog)
        modified['location']['initial']['latitude']=10
        self.register(modified)
        item = self.current()
        self.assertEqual((item['status'], item['latitude']), ('last_known', 41))
        self.assertEqual(self.process.query("SELECT kind FROM identity_incidents WHERE origin=2")['rows'], [['catalog_conflict']])

    def test_sample_conflict_and_a_second_device_keep_attributed_gps(self):
        self.send()
        self.send(values=[42,-5,1])
        item = self.current()
        self.assertEqual((item['status'], item['latitude']), ('last_known', 41))
        self.assertEqual(self.process.query("SELECT kind FROM identity_incidents WHERE origin=2")['rows'], [['sample_conflict']])
        self.register(dict(self.catalog, device_uid='112233445566'))
        item = self.current()
        self.assertEqual((item['status'], item['latitude'], item['identity_conflict']), ('last_known', 41, True))
        self.assertEqual(item['device_uid'], self.catalog['device_uid'])

    def test_disputed_location_without_an_attributable_position_is_hidden(self):
        fixed = dict(self.catalog, device_uid='112233445566', catalog_tag='bbccddeeff001122',
                     location=dict(source='fixed', initial=dict(latitude=12, longitude=0)))
        self.register(dict(self.catalog, catalog_tag='aabbccddeeff0011', location=None))
        self.register(fixed)
        item = self.current()
        self.assertEqual((item['status'], item['latitude'], item['identity_conflict']),
                         ('identity_conflict', None, True))

    def test_missing_current_catalog_uses_only_attributable_prior_gps(self):
        self.send()
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('DELETE FROM node_location_configs WHERE origin=2')
        self.assertEqual((self.current()['status'], self.current()['latitude']), ('last_known', 41))
        self.process.query("UPDATE node_locations SET catalog_tag='ffffffffffffffff' WHERE origin=2")
        self.assertEqual((self.current()['status'], self.current()['latitude']), ('unconfigured', None))

    def test_renumbered_pin_uses_original_gps_without_following_reused_number(self):
        self.send()
        uid = self.catalog['device_uid']
        assignment = dict(self.catalog, node_id=7, previous_origin=2, boot_id=2,
                          catalog_tag='9900112233445566', operation_id='1' * 32,
                          fw_version='test', writes=[])
        self.assertTrue(identity_ingest.apply_assignment(self.process, uid, assignment, self.stats))

        def pins():
            response = self.client.get('/api/v1/locations', headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            rows = [row for row in response.json()['nodes'] if row['node_id'] in (2, 7)]
            return [(row['node_id'], row['device_uid'], row['status'], row['latitude'])
                    for row in rows]

        self.assertEqual(pins(), [(7, uid, 'last_known', 41)])
        other_uid = '334455667788'
        self.register(dict(self.catalog, device_uid=other_uid,
                           location=dict(source='fixed', initial=dict(latitude=12, longitude=0))))
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.query('DELETE FROM node_location_configs WHERE device_uid=$1', (uid,))
        self.assertEqual(pins(), [(2, other_uid, 'fixed', 12), (7, uid, 'last_known', 41)])
        self.assertEqual(self.process.query('SELECT origin,catalog_tag FROM samples WHERE device_uid=$1', (uid,))['rows'],
                         [[2, self.catalog['catalog_tag']]])

    def test_dispute_freezes_fixed_location_until_explicit_resolution(self):
        fixed = dict(self.catalog, location=dict(source='fixed', initial=dict(latitude=40, longitude=-3)), boot_id=1,
                     catalog_tag='aabbccddeeff0011')
        self.register(fixed)
        self.register(dict(fixed, device_uid='112233445566'))
        moved = dict(fixed, location=dict(source='fixed', initial=dict(latitude=42, longitude=0)), boot_id=2,
                     catalog_tag='bbccddeeff001122')
        self.register(moved)
        item = self.current()
        self.assertEqual((item['status'], item['latitude'], item['identity_conflict']), ('fixed', 40, True))
        self.register(dict(moved, identity_resolution='Se comprobó el equipo.'))
        self.assertEqual((self.current()['status'], self.current()['latitude']), ('fixed', 42))
        self.assertNotIn('identity_conflict', self.current())

    def test_missing_location_and_unknown_read_reference_are_not_positions(self):
        self.assertEqual(self.client.get('/api/v1/locations').status_code,401)
        invalid=copy.deepcopy(self.catalog)
        invalid['catalog_tag']='aabbccddeeff0011'
        invalid['location']['modbus']['latitude_read_id']='missing'
        before=self.stats['reg_bad']
        self.register(invalid)
        self.assertEqual(self.stats['reg_bad'],before+1)
        self.assertEqual(self.current()['status'],'initial')

    def test_fixed_location_and_cellular_samples(self):
        self.send(publisher=2)
        self.assertEqual(self.current()['latitude'],41)
        fixed=copy.deepcopy(self.catalog)
        fixed['catalog_tag']='aabbccddeeff0011'
        fixed['location']=dict(source='fixed',initial=dict(latitude=0,longitude=0))
        self.register(fixed)
        item=self.current()
        self.assertEqual((item['status'],item['latitude'],item['longitude']),('fixed',0,0))

    def test_quarantine_retains_statuses_until_catalog_arrives(self):
        tag='aabbccddeeff0011'
        self.send(1000,[41,-4,1],tag=tag,statuses=[0,2,0])
        self.register(dict(self.catalog,catalog_tag=tag))
        self.assertEqual(self.current()['status'],'initial')
        self.assertEqual(self.process.query('SELECT count(*) FROM samples WHERE origin=2')['rows'],[[1]])
        self.send(1010,[42,-5,1],tag=tag,statuses=[0,0,0])
        self.assertEqual(self.current()['latitude'],42)

    def test_location_tables_are_read_only_for_the_api_role(self):
        self.process.query('SET SESSION AUTHORIZATION postgres')
        self.process.execute_script((fixture.ROOT/'server/api/database_role.sql').read_text())
        self.process.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertEqual(self.current()['status'],'initial')
        with self.assertRaises(RuntimeError):
            self.process.query('DELETE FROM ml_010203040506.node_locations')

    def test_fragmented_cellular_catalog_materializes_location_with_its_verified_hash(self):
        def string(value):
            raw=value.encode()
            return bytes([len(raw)])+raw
        reads=self.catalog['reads']
        blob=string('test-build')+string('GPS')+bytes([len(reads)])
        for reading in reads:
            blob+=string(reading['id'])+string(reading['name'])+string('deg' if reading['id']!='gps_fix' else '')
        blob+=bytes([0])+string('3.7')+b'C'+bytes([0x57,1,0,0x55,1,0,0x49,2,0x52,1,3])
        for index in range(3):
            blob+=struct.pack('<BBBHBBBff',0,1,4,index*2,2,4,1,1,0)
        content=json.dumps(self.catalog['location'],separators=(',',':')).encode()
        blob+=content+struct.pack('<H',len(content))+b'L\x01'
        tag=hashlib.sha256(blob).hexdigest()[:16]
        self.send(tag=tag,statuses=[0,0,0])
        chunks=[blob[offset:offset+160] for offset in range(0,len(blob),160)]
        for index,chunk in enumerate(chunks):
            self.register(dict(self.catalog,boot_id=1,catalog_tag=tag,catalog_fragment=chunk.hex(),frag_idx=index,frag_total=len(chunks)))
        self.assertEqual(self.current()['latitude'],41)
        self.assertEqual(self.current()['catalog_tag'],tag)
