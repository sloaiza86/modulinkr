"""Comprueba la baja sin perder las muestras, el catálogo ni los permisos de consulta."""
from collections import Counter
from contextlib import closing
import csv
import io
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from api import external_mqtt
from api.alarm_sources import AlarmSources
from consumer import identity_ingest
from test_external_mcp import admin_api
from test_postgres_queries import PostgresAdapter, PostgresProcess
from backup_snapshot import capture_gateway, merge_gateway_database
from buffer import GatewayBuffer
import identity


SERVER = Path(__file__).resolve().parents[2]
DEPLOYMENT = '010203040506'
UID = '112233445566'
OTHER = '112233445567'
BASE = '/api/v1/node-configurations/1/activation'
RECOVERY = '/api/v1/node-configurations/activations'
TEMP = dict(id='temp', name='Temperatura', unit='C', device=0, slave_id=1, function=3,
            address=4, count=1, type='uint16', byte_order=0, scale=1, offset=0)
RH = dict(TEMP, id='rh', name='Humedad', unit='%', address=6)


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PGlite required')
class NodeActivationTests(unittest.TestCase):
    def setUp(self):
        self.db = PostgresProcess()
        self.addCleanup(self.db.close)
        self.stats = Counter()
        self.definition = dict(schema_version='4.0', deployment_id=DEPLOYMENT, node_id=1, device_uid=UID,
                               catalog_tag='0011223344556677', boot_id=1, name='Sensor', reads=[TEMP, RH],
                               writes=[], location=None, fw_version='0.1.0')
        self.register(self.definition)
        self.sample(self.definition, 1000, [21, 60], [0, 4])
        self.db.query('SET SESSION AUTHORIZATION postgres')
        for policy in ('database_role.sql', 'query_access.sql'):
            self.db.execute_script((SERVER / 'api' / policy).read_text())
        self.db.query("SELECT modulinkr_queries.refresh_views($1)", [DEPLOYMENT])
        self.db.execute_script("""CREATE ROLE report_reader;
            GRANT USAGE ON SCHEMA query_010203040506 TO report_reader;
            GRANT SELECT ON query_010203040506.catalog, query_010203040506.measurements TO report_reader;""")
        self.database = PostgresAdapter(self.db)
        admin_api(self, self.database)
        self.auth = self.headers[0]
        self.admin.headers.pop('authorization')

    def tearDown(self):
        self.assertEqual(self.database.active, 0)

    def register(self, record):
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        identity_ingest.register(self.db, 1, record, self.stats)

    def sample(self, record, timestamp, values, statuses):
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        sample = dict(origin=1, device_uid=record['device_uid'], catalog_tag=record['catalog_tag'],
                      boot_id=record['boot_id'], ts=timestamp, seq=1, v=values, st=statuses)
        return identity_ingest.telemetry(self.db, 1, dict(deployment_id=DEPLOYMENT, samples=[sample]), self.stats)

    def query(self, statement):
        self.db.query('SET SESSION AUTHORIZATION report_reader')
        return self.db.query(statement)['rows']

    def change(self, active, operation, status=200, uid=UID):
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        payload = dict(active=active, operation_id=f'{operation:032x}', device_uid=uid)
        response = self.admin.put(BASE, headers=self.auth, json=payload)
        self.assertEqual(response.status_code, status, response.text)
        result = response.json()
        if status == 200:
            self.assertEqual(result, dict(payload, node_id=1, changed_at=result['changed_at']))
        return result

    def test_recovery_returns_only_latest_changes_to_the_current_gateway_without_a_session(self):
        self.admin.headers.clear()
        credential = {key: value for key, value in self.auth.items() if key != 'authorization'}
        self.assertEqual(self.admin.get(RECOVERY).status_code, 401)
        self.assertEqual(self.admin.get(RECOVERY, headers=self.headers[1]).status_code, 403)
        self.assertEqual(self.admin.put(BASE, headers=self.headers[1],
            json=dict(active=False, device_uid=UID, operation_id='d'*32)).status_code, 403)
        self.change(False, 1)
        self.change(True, 2)
        receipt = self.change(False, 3)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query("""INSERT INTO modulinkr_configuration.node_activation_changes
            (deployment_id, operation_id, node_id, device_uid, active, changed_at)
            VALUES('111213141516',$1,1,$2,false,1000)""", ['f'*32, OTHER])
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.management.actor.reset_mock()
        response = self.admin.get(RECOVERY, headers=credential)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(response.json(), dict(deployment_id=DEPLOYMENT, changes=[receipt]))
        self.management.actor.assert_not_called()

    def test_recovery_confirms_equal_seconds_only_with_the_matching_previous_deactivation(self):
        stopped = self.change(False, 1)
        resumed = self.change(True, 2)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query("""UPDATE modulinkr_configuration.node_activation_changes SET changed_at=$1
            WHERE deployment_id=$2 AND device_uid=$3""", [stopped['changed_at'], DEPLOYMENT, UID])
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        credential = {key: value for key, value in self.auth.items() if key != 'authorization'}
        response = self.admin.get(RECOVERY, headers=credential)
        self.assertEqual(response.status_code, 200, response.text)
        receipt = dict(resumed, changed_at=stopped['changed_at'], previous_operation_id=stopped['operation_id'])
        self.assertEqual(response.json(), dict(deployment_id=DEPLOYMENT, changes=[receipt]))
        root = Path(self.enterContext(TemporaryDirectory()))
        original, replacement, stage = root / 'source.db', root / 'target.db', root / 'stage'
        stage.mkdir()
        with closing(GatewayBuffer(str(original))) as gateway:
            with gateway.conn as conn:
                self.assertTrue(identity.observe(conn, 255, DEPLOYMENT, 1))
                self.assertTrue(identity.observe(conn, 1, UID, 1))
                identity.reserve_activation(conn, DEPLOYMENT, 1, UID, False, stopped['operation_id'])
                identity.confirm_activation(conn, 1, UID, False, stopped['operation_id'], stopped['changed_at'])
            capture_gateway(stage, database=original, preferences=root/'prefs', deployment_id=DEPLOYMENT)
        with closing(GatewayBuffer(str(replacement))) as gateway, gateway.conn as conn:
            self.assertTrue(identity.observe(conn, 255, '334455667788', 1))
            conn.commit()
            merge_gateway_database(stage, database=replacement, deployment_id=DEPLOYMENT)
            for invalid in (dict(receipt, previous_operation_id=None), dict(receipt, active=False),
                            dict(receipt, previous_operation_id=receipt['operation_id'])):
                with self.assertRaises(ValueError):
                    identity.reconcile_activation(conn, DEPLOYMENT, invalid)
            self.assertTrue(identity.inactive_device(conn, UID))
            for candidate in (dict(resumed, changed_at=stopped['changed_at']),
                              dict(receipt, previous_operation_id='f'*32),
                              dict(receipt, node_id=2),
                              dict(receipt, changed_at=stopped['changed_at']-1)):
                identity.reconcile_activation(conn, DEPLOYMENT, candidate)
                self.assertTrue(identity.inactive_device(conn, UID))
                self.assertFalse(identity.observe(conn, 1, UID, 2))
            for _ in range(2):
                identity.reconcile_activation(conn, DEPLOYMENT, receipt)
                self.assertFalse(identity.inactive_device(conn, UID))
                self.assertTrue(identity.operations_blocked(conn, 1))
            self.assertTrue(identity.observe(conn, 1, UID, 2))
            newer = dict(stopped, operation_id='3'*32)
            identity.reconcile_activation(conn, DEPLOYMENT, newer)
            identity.reconcile_activation(conn, DEPLOYMENT, receipt)
            self.assertTrue(identity.inactive_device(conn, UID))

    def test_recovery_keeps_the_usual_receipt_when_reactivation_was_later(self):
        stopped = self.change(False, 1)
        resumed = self.change(True, 2)
        self.db.query('SET SESSION AUTHORIZATION postgres')
        self.db.query("""UPDATE modulinkr_configuration.node_activation_changes SET changed_at=$1
            WHERE deployment_id=$2 AND operation_id=$3""",
            [resumed['changed_at']-1, DEPLOYMENT, stopped['operation_id']])
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        credential = {key: value for key, value in self.auth.items() if key != 'authorization'}
        response = self.admin.get(RECOVERY, headers=credential)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), dict(deployment_id=DEPLOYMENT, changes=[resumed]))

    def test_inactive_catalog_and_delayed_samples_survive_reuse_without_transferring_the_grant(self):
        previous = set(external_mqtt.catalog(self.database, DEPLOYMENT))
        self.assertTrue(previous)
        receipt = self.change(False, 1)
        self.assertEqual(self.change(False, 1), receipt)
        self.change(True, 1, status=409)
        self.assertEqual(self.admin.get(BASE, headers=self.auth).json(),
                         dict(node_id=1, device_uid=None, inactive=[UID]))
        self.assertEqual(external_mqtt.catalog(self.database, DEPLOYMENT), {})
        cutoff = receipt['changed_at']
        self.assertEqual(self.sample(self.definition, cutoff, [20, 70], [0, 0]), 0)
        delayed = dict(self.definition, catalog_tag='aabbccddeeff1122', boot_id=2)
        self.assertEqual(self.sample(delayed, cutoff - 1, [23, 71], [0, 0]), 0)
        self.register(delayed)
        self.assertEqual(self.sample(delayed, cutoff - 1, [23, 71], [0, 0]), 1)
        other = dict(self.definition, device_uid=OTHER, name='Otro')
        self.register(other)
        self.register(self.definition)
        self.assertEqual(self.sample(other, 1030, [80, 90], [0, 0]), 1)
        self.assertEqual(self.sample(self.definition, 1020, [22, 70], [0, 0]), 1)
        self.assertEqual(self.sample(self.definition, 1000, [21, 60], [0, 4]), 1)
        self.assertEqual(self.change(True, 2, status=409)['error']['code'], 'node_activation_conflict')
        current = set(external_mqtt.catalog(self.database, DEPLOYMENT))
        self.assertTrue(current and current.isdisjoint(previous))
        graph = self.admin.get('/api/v1/measurements/series', headers=self.auth, params=dict(
            channels='1,5', start='1970-01-01T00:10:00Z', end='1970-01-01T01:10:00Z', unify=True))
        self.assertEqual(graph.status_code, 200, graph.text)
        self.assertEqual([[p[1] for p in s['points'] if p[1] is not None] for s in graph.json()['series']],
                         [[21, 22], [80]])
        self.assertEqual(self.query("""SELECT m.device_uid,c.node_name,m.value,c.active_to IS NULL
            FROM query_010203040506.measurements m JOIN query_010203040506.catalog c
            USING(device_uid,catalog_tag,channel_id) WHERE c.read_id='temp' ORDER BY measured_at"""),
            [[UID, 'Sensor', 21, False], [UID, 'Sensor', 22, False], [OTHER, 'Otro', 80, True],
             [UID, 'Sensor', 23, False]])

        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        for unify in (False, True):
            catalog = self.admin.get('/api/v1/catalog/nodes', headers=self.auth,
                                     params=dict(include_previous=True, unify=unify))
            self.assertEqual(catalog.status_code, 200, catalog.text)
            owners = {item['name']: item for item in catalog.json() if item['node_id'] == 1}
            self.assertEqual(set(owners), {'Sensor', 'Otro'})
            self.assertTrue(owners['Sensor']['previous'])
            self.assertFalse(owners['Otro']['previous'])
            self.assertEqual({c['channel_id'] for c in owners['Otro']['channels']}, {5, 6})
            self.assertIn(1, [cid for c in owners['Sensor']['channels']
                              for cid in c.get('channel_ids', [c['channel_id']])])
        exported = self.admin.get('/api/v1/measurements/export', headers=self.auth, params=dict(
            channels='1,5', start='1970-01-01T00:10:00Z', end='1970-01-01T01:10:00Z', unify=True))
        self.assertEqual([(r['node'], float(r['value'])) for r in csv.DictReader(io.StringIO(exported.text))],
                         [('Sensor', 21), ('Sensor', 22), ('Otro', 80)])

    def test_existing_query_policy_is_updated_without_reissuing_access(self):
        self.db.execute_script("""INSERT INTO modulinkr_queries.clients
            SELECT 'mlq_'||repeat('a',24), 'report_reader'::regrole::oid, '010203040506', 'Test',
                   'SHA256:'||repeat('a',43), 1;""")
        self.db.execute_script((SERVER / 'api/query_access.sql').read_text())
        self.db.execute_script((SERVER / 'db/migrations/021_node_activation.sql').read_text())
        self.assertEqual(self.query('SELECT count(*) FROM query_010203040506.measurements'), [[2]])
        self.assertEqual(self.query("""SELECT has_schema_privilege(current_user,
            'modulinkr_configuration', 'USAGE')"""), [[False]])

    def test_reactivation_requires_explicit_admin_without_conflicts(self):
        missing = {key: value for key, value in self.auth.items() if key.lower() != 'authorization'}
        self.assertIn(self.admin.get(BASE, headers=missing).status_code, (401, 403))
        self.change(False, 1)
        self.register(self.definition)
        self.assertEqual(self.db.query('SELECT device_uid FROM nodes WHERE node_id=1')['rows'], [[None]])
        self.db.query("INSERT INTO identity_incidents(kind,origin,detail) VALUES('node_conflict',1,'test')")
        self.change(True, 2, status=409)
        self.db.query('SET SESSION AUTHORIZATION modulinkr')
        self.db.query('DELETE FROM identity_incidents')
        self.change(True, 3)
        self.assertEqual(self.admin.get(BASE, headers=self.auth).json(), dict(node_id=1, device_uid=UID, inactive=[]))
        self.assertEqual(self.query('SELECT count(*) FROM query_010203040506.catalog WHERE active_to IS NULL'), [[2]])
        self.assertEqual(self.query('SELECT count(*) FROM query_010203040506.measurements'), [[2]])

    def test_offline_alarm_requires_continuous_observations_from_the_current_activation(self):
        source = AlarmSources(self.database, None, None)
        rule = dict(condition=dict(kind='node_offline', device_uid=UID, after_seconds=60))

        def beat(at, available):
            self.db.query('SET SESSION AUTHORIZATION modulinkr')
            self.db.query("""INSERT INTO node_availability_observations
                VALUES ($1,to_timestamp($2),to_timestamp($3),$4::jsonb,1,1,$5)""",
                [f'{at:032x}', at, at+35, json.dumps([dict(origin=1, device_uid=UID, available=available)]),
                 int(available)])

        def offline(at):
            self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
            return source.observe(DEPLOYMENT, rule, at, False).matched

        now = int(self.db.query('SELECT floor(extract(epoch FROM clock_timestamp()))')['rows'][0][0])
        for timestamp in (now-90, now-60, now-30, now-1):
            beat(timestamp, False)
        self.assertIs(offline(now), True)
        stopped = self.change(False, 1)['changed_at']
        self.assertIsNone(offline(stopped))
        resumed = self.change(True, 2)['changed_at']
        self.assertIsNone(offline(resumed))
        beat(resumed, False)
        beat(resumed+30, False)
        self.assertIsNone(offline(resumed+59))
        self.assertIs(offline(resumed+60), True)
        beat(resumed+61, True)
        self.assertIs(offline(resumed+61), False)

    def test_measurement_alarm_keeps_earlier_values_in_history_only_after_reactivation(self):
        source = AlarmSources(self.database, None, None)
        threshold = dict(condition=dict(kind='measurement_high', device_uid=UID, channel_id=1, threshold=80))
        absence = dict(condition=dict(kind='measurement_missing', device_uid=UID, channel_id=1, after_seconds=60))
        now = int(self.db.query('SELECT floor(extract(epoch FROM clock_timestamp()))')['rows'][0][0])
        self.assertEqual(self.sample(self.definition, now-5, [88, 75], [0, 0]), 1)
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertTrue(source.observe(DEPLOYMENT, threshold, now, False).matched)
        self.change(False, 1)
        resumed = self.change(True, 2)['changed_at']
        self.assertIsNone(source.observe(DEPLOYMENT, threshold, resumed, False).matched)
        self.assertIsNone(source.observe(DEPLOYMENT, threshold, resumed, True).matched)
        self.assertIsNone(source.observe(DEPLOYMENT, absence, resumed, False).matched)
        self.assertEqual(self.sample(self.definition, resumed, [75, 74], [0, 0]), 1)
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        self.assertIs(source.observe(DEPLOYMENT, threshold, resumed, True).matched, False)
        self.assertIs(source.observe(DEPLOYMENT, absence, resumed, False).matched, False)
        self.assertEqual(self.query("""SELECT value FROM query_010203040506.measurements
            WHERE channel_id=1 ORDER BY measured_at"""), [[21], [88], [75]])

    def test_reordered_catalog_and_renumbering_preserve_original_position_and_node(self):
        reordered = dict(self.definition, reads=[RH, TEMP], catalog_tag='ffeeddccbbaa9988', boot_id=2)
        self.register(reordered)
        self.sample(reordered, 1100, [55, 24], [0, 6])
        moved = dict(reordered, node_id=7, previous_origin=1, operation_id='b' * 32,
                     boot_id=3, catalog_tag='1122334455667788')
        self.assertTrue(identity_ingest.apply_assignment(self.db, UID, moved, self.stats))
        self.assertEqual(self.query("""SELECT m.node_id,c.node_id,c.read_id,m.value,m.status,m.quality
            FROM query_010203040506.measurements m JOIN query_010203040506.catalog c
            USING(device_uid,catalog_tag,channel_id) ORDER BY measured_at,read_id"""),
            [[1, 1, 'rh', 60, 4, 'error'], [1, 1, 'temp', 21, 0, 'good'],
             [1, 1, 'rh', 55, 0, 'good'], [1, 1, 'temp', 24, 6, 'error']])

        other = dict(self.definition, device_uid=OTHER, name='Otro')
        self.register(other)
        self.sample(other, 1200, [80, 90], [0, 0])
        sample = dict(origin=7, device_uid=UID, catalog_tag=moved['catalog_tag'],
                      boot_id=3, ts=1300, seq=1, v=[54, 25], st=[0, 0])
        for _ in range(2):
            self.assertEqual(identity_ingest.telemetry(self.db, 7, dict(deployment_id=DEPLOYMENT,
                                                                         samples=[sample]), self.stats), 1)
        self.db.query('SET SESSION AUTHORIZATION "modulinkr-api"')
        window = dict(start='1970-01-01T00:10:00Z', end='1970-01-01T01:10:00Z')

        def history(route, **params):
            result = self.admin.get('/api/v1/measurements/' + route, headers=self.auth, params=window | params)
            self.assertEqual(result.status_code, 200, result.text)
            return result

        rows = history('attempts', channel=1).json()['samples']
        self.assertEqual([(row['status'], row['value']) for row in rows], [(0, 25), (6, None), (0, 21)])
        self.assertEqual(history('attempts', channel=1, analysis=True).json()['valid_count'], 2)
        self.assertEqual(history('statistics', channels='1').json()['series'][0]['valid_count'], 2)
        exported = csv.DictReader(io.StringIO(history('export', channels='1', unify=True).text))
        self.assertEqual([(row['node_id'], row['node'], float(row['value'])) for row in exported],
                         [('1', 'Sensor', 21), ('1', 'Sensor', 24), ('7', 'Sensor', 25)])
