"""Ubicación fija, posiciones GPS y persistencia local con muestras sintéticas."""
import copy
import json
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import identity
import node_locations as location
from buffer import GatewayBuffer


def catalog():
    return dict(device_uid='010101010101', catalog_tag='0011223344556677', node_name='Equipo móvil',
        location=dict(initial=dict(latitude=40.4, longitude=-3.7), source='modbus', modbus=dict(
            slave_id=1, latitude_read_id='gps_lat', longitude_read_id='gps_lon',
            fix_read_id='gps_fix', valid_fix_values=[1], max_age_s=60)),
        reads=[dict(id=key, name=key, slave_id=1, function=4, scale=1, offset=0) for key in ('gps_lat','gps_lon','gps_fix')])


class LocationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = str(Path(self.directory.name) / 'buffer.sqlite')
        self.buffer = GatewayBuffer(self.path)
        self.addCleanup(self.buffer.close)
        self.catalog = catalog()
        identity.observe(self.buffer.conn, 1, self.catalog['device_uid'], 1)
        self.buffer.catalog_upsert(1, self.catalog)

    def position(self, captured=1000, values=None, seq=1, tag=None, statuses=None):
        location.store_sqlite(self.buffer.conn, 1, self.catalog['device_uid'], tag or self.catalog['catalog_tag'],
            1, seq, captured, values if values is not None else [41, -4, 1], statuses, 2000)
        self.buffer.conn.commit()

    def current(self, now=1010):
        return location.locations_sqlite(self.buffer.conn, now)['nodes'][0]

    def test_initial_gps_expiry_and_persistence_survive_buffer_eviction(self):
        self.assertEqual(self.current()['status'], 'initial')
        self.position()
        self.assertEqual(self.current()['status'], 'gps')
        self.assertEqual(self.current(1061)['status'], 'last_known')
        self.buffer.conn.execute('DELETE FROM buffer')
        self.buffer.conn.commit()
        with sqlite3.connect(self.path) as other:
            item = location.locations_sqlite(other, 1061)['nodes'][0]
        self.assertEqual((item['latitude'], item['longitude'], item['captured_at']), (41, -4, 1000))

    def test_invalid_partial_fix_status_and_future_samples_do_not_replace_position(self):
        self.position()
        for values in ([42, -5, 0], [None, -5, 1], [91, -5, 1], [42, float('nan'), 1], [True, -5, 1], [42, -5]):
            self.position(1010, values)
        self.position(1010, [42, -5, 1], statuses=[0, 2, 0])
        self.position(2010)
        self.assertEqual(self.current()['captured_at'], 1000)

    def test_delayed_samples_and_sequence_wrap_do_not_regress_the_marker(self):
        self.position(seq=65535)
        self.position(captured=999, values=[42, -5, 1])
        self.position(seq=0, values=[43, -6, 1])
        self.position(seq=65534, values=[44, -7, 1])
        self.assertEqual(self.current()['latitude'], 43)

    def test_a_new_catalog_does_not_reinterpret_old_measurement_slots(self):
        updated = copy.deepcopy(self.catalog)
        updated['catalog_tag'] = '8899aabbccddeeff'
        updated['reads'].reverse()
        self.buffer.catalog_upsert(1, updated)
        self.position()
        self.assertEqual(self.current()['latitude'], 41)
        self.assertEqual(self.current()['catalog_tag'], self.catalog['catalog_tag'])
        self.position(1010, [1, -5, 42], tag=updated['catalog_tag'])
        self.assertEqual(self.current()['latitude'], 42)

    def test_fixed_location_wins_and_zero_coordinates_are_valid(self):
        self.position()
        self.catalog['location'] = dict(source='fixed', initial=dict(latitude=0, longitude=0))
        self.buffer.catalog_upsert(1, self.catalog)
        item = self.current()
        self.assertEqual((item['status'], item['latitude'], item['longitude']), ('fixed', 0, 0))

    def test_unconfigured_and_identity_conflict_do_not_fabricate_a_location(self):
        self.catalog.pop('location')
        self.buffer.catalog_upsert(1, self.catalog)
        self.assertEqual(self.current()['status'], 'unconfigured')
        self.assertIsNone(self.current()['latitude'])
        identity.observe(self.buffer.conn, 1, '020202020202', 1)
        self.assertEqual(self.current()['status'], 'identity_conflict')

    def test_data_incidents_keep_the_last_verified_position(self):
        self.position()
        for kind in ('sample_conflict', 'catalog_conflict'):
            identity.incident(self.buffer.conn, kind, 1, 'Datos rechazados')
        item = self.current()
        self.assertEqual((item['status'], item['latitude']), ('gps', 41))
        identity.observe(self.buffer.conn, 1, '020202020202', 1)
        item = self.current()
        self.assertEqual((item['status'], item['latitude'], item['identity_conflict']), ('gps', 41, True))
        self.assertTrue(identity.operations_blocked(self.buffer.conn, 1))
        self.assertFalse(identity.observe(self.buffer.conn, 1, '020202020202', 2))
        self.assertEqual(self.current()['device_uid'], self.catalog['device_uid'])

    def test_fixed_coordinates_remain_attributable_during_identity_dispute(self):
        self.position()
        self.catalog['location'] = dict(source='fixed', initial=dict(latitude=40, longitude=-3))
        self.buffer.catalog_upsert(1, self.catalog)
        identity.observe(self.buffer.conn, 1, '020202020202', 1)
        item = self.current()
        self.assertEqual((item['status'], item['latitude'], item['identity_conflict']), ('fixed', 40, True))
        self.assertTrue(identity.operations_blocked(self.buffer.conn, 1))

    def test_foreign_catalog_can_only_fall_back_to_gps_from_the_assigned_device(self):
        self.position()
        other = dict(self.catalog, device_uid='020202020202', node_name='Otro equipo',
                     location=dict(source='fixed', initial=dict(latitude=15, longitude=0)))
        self.buffer.conn.execute('UPDATE node_catalog SET node_name=?, catalog_json=? WHERE origin_id=1',
                                 (other['node_name'], json.dumps(other)))
        self.assertEqual((self.current()['name'], self.current()['status'], self.current()['latitude']),
                         (self.catalog['node_name'], 'last_known', 41))
        self.buffer.conn.execute('UPDATE node_locations SET catalog_tag=?', ('ff'*8,))
        self.assertIsNone(self.current()['latitude'])
        self.assertNotEqual(self.current()['name'], other['node_name'])

    def test_catalog_of_another_physical_device_cannot_supply_coordinates(self):
        self.buffer.conn.execute('UPDATE node_catalog SET catalog_json=? WHERE origin_id=1',
                                 (json.dumps(dict(self.catalog, device_uid='020202020202')),))
        item = self.current()
        self.assertEqual((item['status'], item['latitude']), ('identity_conflict', None))

    def test_confirmed_renumber_keeps_physical_gps_at_the_new_address(self):
        self.position()
        conn = self.buffer.conn
        uid = self.catalog['device_uid']
        operation, digest, tag = 'ab' * 16, 'cd' * 32, 'ef' * 8
        candidate = dict(self.catalog, boot_id=2, catalog_tag=tag)
        with conn:
            identity.observe(conn, 255, '030303030303', 1)
            identity.prepare_address_change(conn, operation, uid, 1, 7, digest, False)
            self.assertTrue(identity.record_candidate_catalog(conn, 7, uid, 2, tag, candidate))
        self.assertEqual(self.current()['node_id'], 1)
        with conn:
            identity.record_address_receipt(conn, operation, uid, 7, digest, 'confirmed')
        item = self.current()
        self.assertEqual((item['node_id'], item['device_uid'], item['latitude'], item['captured_at']),
                         (7, uid, 41, 1000))
        self.assertEqual(conn.execute('SELECT origin,catalog_tag FROM node_locations WHERE device_uid=?', (uid,)).fetchone(),
                         (1, self.catalog['catalog_tag']))

        other_uid = '020202020202'
        with conn:
            conn.execute('UPDATE identity_address_assignments SET published=1 WHERE operation_id=?', (operation,))
            self.assertTrue(identity.observe(conn, 1, other_uid, 1))
            self.buffer.catalog_upsert(1, dict(self.catalog, device_uid=other_uid))
        items = {item['node_id']: item for item in location.locations_sqlite(conn, 1010)['nodes']}
        self.assertEqual((items[1]['device_uid'], items[1]['status'], items[1]['latitude']),
                         (other_uid, 'initial', 40.4))
        self.assertEqual((items[7]['device_uid'], items[7]['status'], items[7]['latitude']), (uid, 'gps', 41))

        with conn:
            conn.execute('DELETE FROM identity_catalogs WHERE origin=1 AND uid=?', (uid,))
        items = {item['node_id']: item for item in location.locations_sqlite(conn, 1010)['nodes']}
        self.assertEqual((items[7]['status'], items[7]['latitude']), ('initial', 40.4))

    def test_restored_binding_without_confirmed_renumber_does_not_carry_old_gps(self):
        self.position()
        conn = self.buffer.conn
        with conn:
            conn.execute('UPDATE identity_bindings SET origin=7,boot=2 WHERE origin=1')
            self.buffer.catalog_upsert(7, dict(self.catalog, boot_id=2, catalog_tag='ef' * 8))
        item = self.current()
        self.assertEqual((item['node_id'], item['status'], item['latitude']), (7, 'initial', 40.4))

    def test_mapping_requires_unique_readings_on_the_selected_device(self):
        for key, value in [('latitude_read_id','missing'), ('longitude_read_id','gps_lat'),
                           ('slave_id',2), ('max_age_s',True), ('valid_fix_values',[True])]:
            broken = copy.deepcopy(self.catalog)
            broken['location']['modbus'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                location.validate_location(broken['location'], broken['reads'])
        self.catalog['reads'].append(self.catalog['reads'][0])
        with self.assertRaises(ValueError):
            location.validate_location(self.catalog['location'], self.catalog['reads'])

    def test_footer_rejects_truncated_or_invalid_json(self):
        body = json.dumps(self.catalog['location']).encode()
        blob = b'prefix' + body + struct.pack('<H',len(body)) + b'L\x01'
        prefix, decoded = location.split_catalog_location(blob)
        self.assertEqual(prefix, b'prefix')
        self.assertEqual(decoded, self.catalog['location'])
        for value in (b'L\x01', b'{}\xff\xffL\x01', b'bad\x03\x00L\x01'):
            with self.assertRaises(ValueError):
                location.split_catalog_location(value)

    def test_cellular_update_uses_the_same_position_rules(self):
        data = dict(v=[41,-4,1], st=[0,0,0], seq=1, boot_id=1,
                    device_uid=self.catalog['device_uid'], catalog_tag=self.catalog['catalog_tag'])
        self.buffer.nbiot_last_update(1, 1000, json.dumps(data), 2, 1010)
        self.assertEqual(self.current()['latitude'], 41)
        data['v'] = [42,-5,0]
        self.buffer.nbiot_last_update(1, 1010, json.dumps(data), 2, 1020)
        self.assertEqual(self.current()['latitude'], 41)

    def test_sample_before_its_catalog_keeps_the_read_statuses(self):
        tag='8899aabbccddeeff'
        pending=dict(origin=1,device_uid=self.catalog['device_uid'],catalog_tag=tag,boot_id=1,seq=1,ts=1000,
                     reads=[41,-4,1],st=[0,0,0])
        identity.quarantine(self.buffer.conn,pending,'catalog_missing')
        self.buffer.catalog_upsert(1,dict(self.catalog,catalog_tag=tag))
        self.assertEqual(self.current()['latitude'],41)
        pending.update(ts=1010,seq=2,st=[0,2,0])
        identity.quarantine(self.buffer.conn,pending,'catalog_missing')
        self.buffer.catalog_upsert(1,dict(self.catalog,catalog_tag=tag))
        self.assertEqual(self.current()['captured_at'],1000)


if __name__ == '__main__':
    unittest.main()
