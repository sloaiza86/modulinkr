"""Contrasta las señales de alarma con un PostgreSQL temporal y certificados de prueba."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from types import SimpleNamespace
import unittest
from uuid import uuid4

from api.alarm_sources import AlarmSources
from api.identities import IdentityRegistry
from test_postgres_queries import PostgresAdapter, PostgresProcess
from test_security import CertificateFactory, NoDatabase


DEPLOYMENT = '0123456789ab'
UID = '112233445566'
OTHER = '998877665544'


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PostgreSQL temporal no configurado')
class PostgresSignalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pg = PostgresProcess()
        cls.addClassCleanup(cls.pg.close)
        cls.pg.query('SET SESSION AUTHORIZATION postgres')
        cls.pg.query('GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_events(text) TO modulinkr')
        cls.pg.query('SET SESSION AUTHORIZATION modulinkr')
        cls.pg.query('SELECT public.ensure_modulinkr_events($1)', [DEPLOYMENT])
        cls.pg.query('SET SESSION AUTHORIZATION postgres')
        cls.pg.query("SELECT set_config('search_path',$1,false)", ['ml_' + DEPLOYMENT + ',public'])

    def setUp(self):
        self.pg.execute_script('''TRUNCATE operational_events, node_availability_observations,
            sample_values,samples,identity_catalogs,channels,nodes,public.system_health,
            gateway_resources,public.cloud_resources RESTART IDENTITY CASCADE''')
        self.pg.query('INSERT INTO nodes(node_id,device_uid,name) VALUES (1,$1,$2)', [UID, 'Caldera'])
        self.pg.query("""INSERT INTO channels(node_id,read_id,name,unit,position,active_from)
                         VALUES(1,'temp','Temperatura','C',0,to_timestamp(100))""")
        self.pg.query("""INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
                         VALUES($1,'tag',1,ARRAY[1]::bigint[],'{}'::jsonb)""", [UID])
        area = self.enterContext(tempfile.TemporaryDirectory())
        self.sources = AlarmSources(PostgresAdapter(self.pg), IdentityRegistry(Path(area) / 'identities.sqlite'),
                                    SimpleNamespace(certificate_inventory_file=str(Path(area) / 'inventory')))
        self.now = 1000

    def evaluate(self, kind, active=False, **condition):
        rule = dict(condition=dict(kind=kind, **condition), enabled_at=100)
        return self.sources.observe(DEPLOYMENT, rule, self.now, active)

    def beat(self, at, available):
        nodes = [dict(device_uid=UID, origin=1, available=available)]
        self.pg.query('''INSERT INTO node_availability_observations VALUES($1,to_timestamp($2),to_timestamp($3),
            $4::jsonb,1,$5,$6)''', [uuid4().hex, at, at+35, json.dumps(nodes), int(available is not None), int(available is True)])

    def sample(self, at, value):
        ident = self.pg.query("""INSERT INTO samples(origin,device_uid,catalog_tag,boot_id,seq,ts,source)
            VALUES(1,$1,'tag',1,$2,to_timestamp($3),'lora') RETURNING sample_id""", [UID, at, at])['rows'][0][0]
        if value is not None:
            self.pg.query('INSERT INTO sample_values VALUES($1,1,$2)', [ident, value])

    def event(self, code, at, uid=UID, source='firmware.campaign', **data):
        self.pg.query('''INSERT INTO operational_events(event_id,occurred_at,observed_at,origin,device_uid,code,level,
            source,data) VALUES($1,to_timestamp($2),to_timestamp($2),$3,$4,$5,'info',$6,$7::jsonb)''',
            [uuid4().hex, at, 1 if uid is not None else 255, uid, code, source, json.dumps(data)])

    def monitor(self, at, mqtt=True, error=False, started=0):
        payload = dict(consumer=dict(checked_at=at, started_at=started, mqtt_connected=mqtt, write_error=error))
        self.pg.query('''INSERT INTO public.system_health VALUES(1,to_timestamp($1),$2::jsonb)
            ON CONFLICT(id) DO UPDATE SET measured_at=excluded.measured_at,payload=excluded.payload''', [at,json.dumps(payload)])

    def resources(self, table, at, cpu, memory, storage):
        self.pg.query(f'''INSERT INTO {table}
            VALUES($1,to_timestamp($2),$3,$4,200,$5,400,$6)''',
            [uuid4().hex, at, cpu, 30 if cpu is not None else None, memory * 2, storage * 4])

    def test_resource_high_has_six_sources_and_skips_stale_future_or_unknown_samples(self):
        self.resources('gateway_resources', 960, 92, 81, 60)
        self.resources('public.cloud_resources', 970, 23, 70, 95)
        self.resources('public.cloud_resources', 1001, 25, 50, 35)
        expected = dict(gateway_cpu=92, gateway_memory=81, gateway_storage=60,
                        server_cpu=23, server_memory=70, server_storage=95)
        self.assertEqual(set(self.sources.choices(DEPLOYMENT)['resources']), set(expected))
        for component, value in expected.items():
            result = self.evaluate('resource_high', component=component, threshold=81)
            self.assertEqual((result.value, result.matched), (value, value > 81))
        self.resources('gateway_resources', 980, None, 81, 60)
        self.assertIsNone(self.evaluate('resource_high', component='gateway_cpu', threshold=80).matched)
        self.now = 1071
        self.assertIsNone(self.evaluate('resource_high', component='gateway_memory', threshold=80).matched)

    def test_resource_duration_missing_data_restart_and_single_recovery(self):
        from api.alarm_store import AlarmStore
        from api.alarm_worker import evaluate_alarms

        filename = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'alarms.sqlite'
        store = AlarmStore(filename)
        specification = dict(name='CPU', condition=dict(kind='resource_high', component='gateway_cpu',
                             threshold=80, hysteresis=5), pending_seconds=15, enabled=True,
                             notify_recovery=True, recipient_ids=['account'])
        store.save_rule(DEPLOYMENT, None, 0, specification, 980)
        for at, value in ((985, 90), (990, None), (995, 85), (1000, 88)):
            self.resources('gateway_resources', at, value, 20, 40)
            evaluate_alarms(store, self.sources, at)
        self.assertEqual(store.snapshot(DEPLOYMENT)['active'], [])
        self.resources('gateway_resources', 1010, 82, 20, 40)
        evaluate_alarms(store, self.sources, 1010)
        store = AlarmStore(filename)
        for at, value in ((1015, None), (1020, 76)):
            self.resources('gateway_resources', at, value, 20, 40)
            evaluate_alarms(store, self.sources, at)
            self.assertEqual(len(store.snapshot(DEPLOYMENT)['active']), 1)
        self.resources('gateway_resources', 1030, 75, 20, 40)
        evaluate_alarms(store, self.sources, 1030)
        evaluate_alarms(store, self.sources, 1035)
        self.assertEqual(store.snapshot(DEPLOYMENT)['active'], [])
        for transition in ('opened', 'recovered'):
            delivery = store.claim_delivery(1040)
            self.assertEqual(delivery['transition'], transition)
            store.finish_delivery(delivery['id'], 1040, 'accepted', None)
        self.assertIsNone(store.claim_delivery(1041))

    def test_thresholds_hysteresis_capture_time_and_catalog(self):
        condition = dict(device_uid=UID, channel_id=1, threshold=20, hysteresis=2)
        self.sample(960, 21)
        self.sample(500, 5)
        self.assertEqual(self.evaluate('measurement_high', **condition).value, 21)
        self.assertTrue(self.evaluate('measurement_high', **condition).matched)
        self.assertFalse(self.evaluate('measurement_low', **condition).matched)
        self.sample(970, 19)
        self.assertTrue(self.evaluate('measurement_high', active=True, **condition).matched)
        self.assertTrue(self.evaluate('measurement_low', **condition).matched)
        self.sample(980, 18)
        self.assertFalse(self.evaluate('measurement_high', active=True, **condition).matched)
        self.sample(990, None)
        self.assertIsNone(self.evaluate('measurement_high', **condition).matched)
        self.assertIsNone(self.evaluate('measurement_high', **(condition | dict(device_uid=OTHER))).matched)
        self.pg.query('UPDATE channels SET active_to=now()')
        self.assertIsNone(self.evaluate('measurement_low', **condition).matched)

    def test_notification_target_keeps_channel_bound_to_the_node(self):
        self.assertEqual(self.sources.notification_target(DEPLOYMENT, dict(device_uid=UID, channel_id=1)),
                         dict(origin=1, node='Caldera', reading='Temperatura', unit='C'))
        self.pg.query('INSERT INTO nodes(node_id,device_uid,name) VALUES (2,$1,$2)', [OTHER, 'Bomba'])
        self.assertEqual(self.sources.notification_target(DEPLOYMENT, dict(device_uid=OTHER, channel_id=1)),
                         dict(origin=2, node='Bomba', reading=None, unit=None))

    def test_absence_does_not_invent_fault_when_gateway_or_node_is_unobservable(self):
        condition = dict(device_uid=UID, channel_id=1, after_seconds=60)
        self.sample(900, 1)
        self.beat(700, True)
        self.assertIsNone(self.evaluate('measurement_missing', **condition).matched)
        self.beat(980, False)
        self.assertIsNone(self.evaluate('measurement_missing', **condition).matched)
        self.beat(985, True)
        self.assertTrue(self.evaluate('measurement_missing', **condition).matched)
        self.sample(990, 0)
        self.assertFalse(self.evaluate('measurement_missing', **condition).matched)

    def test_node_offline_needs_continuous_explicit_evidence_per_uid(self):
        condition = dict(device_uid=UID, after_seconds=60)
        for at, state in ((910, False),(951, False),(980, False)):
            self.beat(at, state)
        self.assertIsNone(self.evaluate('node_offline', **condition).matched)
        self.beat(930, False)
        self.assertTrue(self.evaluate('node_offline', **condition).matched)
        self.beat(950, None)
        self.assertIsNone(self.evaluate('node_offline', **condition).matched)
        self.beat(995, True)
        self.assertFalse(self.evaluate('node_offline', **condition).matched)
        self.assertIsNone(self.evaluate('node_offline', **(condition | dict(device_uid=OTHER))).matched)

    def test_gateway_and_infrastructure_distinguish_source_outage_from_gateway_silence(self):
        self.assertIsNone(self.evaluate('gateway_offline').matched)
        self.beat(800, False)
        self.monitor(980, mqtt=False)
        self.assertIsNone(self.evaluate('gateway_offline').matched)
        self.assertTrue(self.evaluate('infrastructure_failure', component='consumer_mqtt').matched)
        self.monitor(981, started=970)
        self.assertIsNone(self.evaluate('gateway_offline').matched)
        self.monitor(995)
        self.assertTrue(self.evaluate('gateway_offline').matched)
        self.beat(990, None)
        self.assertFalse(self.evaluate('gateway_offline').matched)
        self.event('gateway.radio.state', 960, uid=None, source='communications', current=False)
        self.assertTrue(self.evaluate('infrastructure_failure', component='gateway_radio').matched)
        self.event('gateway.radio.state', 982, uid=None, source='communications', current=True)
        self.event('gateway.radio.state', 970, uid=None, source='communications', current=False)
        self.assertFalse(self.evaluate('infrastructure_failure', component='gateway_radio').matched)
        self.monitor(995, error=True)
        self.assertTrue(self.evaluate('infrastructure_failure', component='consumer_storage').matched)

    def test_modbus_uses_normalized_fault_and_resolution_and_firmware_requires_correlation(self):
        self.beat(990, True)
        modbus = dict(device_uid=UID)
        self.event('firmware.usb.failed', 90, version='old')
        self.assertFalse(self.evaluate('firmware_failure').matched)
        self.assertIsNone(self.evaluate('modbus_failure', **modbus).matched)
        for code, at, result in (('notification.opened', 930, True),('notification.resolved', 970, False)):
            self.event(code, at, source='supervision.notification', reason='node.1.modbus')
            self.assertIs(self.evaluate('modbus_failure', **modbus).matched, result)
        self.event('firmware.usb.failed', 948, version='1')
        self.assertTrue(self.evaluate('firmware_failure', **modbus).matched)
        self.event('firmware.usb.confirmed', 960, uid=OTHER, version='1')
        self.event('firmware.usb.confirmed', 961, version='2')
        self.assertTrue(self.evaluate('firmware_failure', active=True, **modbus).matched)
        self.event('firmware.usb.confirmed', 963, version='1')
        self.assertFalse(self.evaluate('firmware_failure', active=True, **modbus).matched)
        self.event('firmware.campaign.incident', 965, operation_id='campaign')
        self.event('firmware.campaign.completed', 969, uid=None, operation_id='unrelated')
        self.assertTrue(self.evaluate('firmware_failure', **modbus).matched)
        self.event('firmware.campaign.completed', 971, uid=None, operation_id='campaign')
        self.assertFalse(self.evaluate('firmware_failure', active=True, **modbus).matched)
        self.event('firmware.campaign.blocked', 976, uid=None, operation_id='request')
        self.now += 600
        self.assertTrue(self.evaluate('firmware_failure', active=True).matched)

    def test_choices_select_only_current_channels_and_bound_supernodes(self):
        self.sources.registry.bind_mqtt(UID, DEPLOYMENT, 'supernode_mqtt', 1)
        choices = self.sources.choices(DEPLOYMENT)
        self.assertEqual(choices['channels'], [dict(channel_id=1, device_uid=UID, read_id='temp', name='Temperatura', unit='C')])
        self.assertEqual(choices['nodes'], [dict(device_uid=UID,origin=1,name='Caldera')])
        self.assertIn('supernode_mqtt:' + UID, choices['certificates'])
        self.assertNotIn('supernode_mqtt:' + OTHER, choices['certificates'])

    def test_viewer_expiry_follows_observed_installation_even_without_gateway(self):
        condition = dict(certificate_id='viewer_https')
        self.assertIsNone(self.evaluate('certificate_expiring', **condition).matched)
        self.event('viewer.certificate.observed', 500, uid=None, source='supervision.certificate',
                   kind='installed', source_at=1100, value=1200)
        result = self.evaluate('certificate_expiring', **condition)
        self.assertEqual((result.matched, result.observed_at, result.value), (False, 500, 1200))
        self.now = 1110
        self.assertTrue(self.evaluate('certificate_expiring', **condition).matched)
        self.event('viewer.certificate.observed', 1090, uid=None, source='supervision.certificate', kind='unavailable')
        self.assertIsNone(self.evaluate('certificate_expiring', **condition).matched)


class CertificateSignalTests(unittest.TestCase):
    def setUp(self):
        area = self.enterContext(tempfile.TemporaryDirectory())
        self.registry = IdentityRegistry(Path(area) / 'identities.sqlite')
        self.sources = AlarmSources(NoDatabase(), self.registry, SimpleNamespace(certificate_inventory_file=str(Path(area) / 'none')))
        self.now = int(time.time())

    def check(self, identifier, **condition):
        return self.sources.observe(DEPLOYMENT, dict(condition=dict(kind='certificate_expiring',
                                    certificate_id=identifier, **condition)), self.now, False)

    def test_missing_registry_record_has_no_expiry(self):
        self.assertIsNone(self.check('gateway_mqtt').matched)

    def test_expiry_of_a_deployment_client_uses_public_certificate(self):
        factory = CertificateFactory()
        self.registry.register(factory.identity(DEPLOYMENT, 'gateway_mqtt'), DEPLOYMENT, DEPLOYMENT, 'gateway_mqtt')
        self.assertIs(self.check('gateway_mqtt', after_seconds=60).matched, False)
        self.assertIs(self.check('gateway_mqtt', after_seconds=3*86400).matched, True)
        self.assertIsNone(self.check('supernode_mqtt:' + OTHER).matched)
