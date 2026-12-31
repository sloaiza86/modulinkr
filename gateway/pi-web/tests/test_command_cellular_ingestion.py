"""Comprueba controles HTTP con muestras celulares recibidas por MQTT y SQLite."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))
from buffer import GatewayBuffer
import commandapi
import identity
from mqtt_publisher import MqttPublisher


class CellularControlTests(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        clock = patch.object(time, 'time', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = str(Path(temporary.name) / 'buffer.db')
        self.buf = GatewayBuffer(self.path)
        self.addCleanup(self.buf.close)
        for origin in (1, 2, 255):
            identity.observe(self.buf.conn, origin, f'{origin:012x}', 1)
        self.buf.conn.commit()
        self.tag = '0011223344556677'
        self.action = dict(id='setpoint', name='Consigna', device=0,
                           device_name='Sensor', signature=123, read_signature=456,
                           function='write_single_register', type='uint16', count=1,
                           scale=1, offset=0, read_channels=[0], ui={})
        for origin in (1, 2):
            self.buf.catalog_upsert(origin, dict(
                device_uid=f'{origin:012x}', catalog_tag=self.tag,
                write_capable=True, writes=[self.action],
                reads=[dict(id='temperature', name='Temperatura', unit='C')]))
        with patch.dict(os.environ, {}, clear=True):
            self.publisher = MqttPublisher(self.buf)
        state = dict(service_online=True, lora_online=False, nodes=[
            dict(origin=1, delivery_online=True, lora_route_online=False,
                 transport='relay', publisher=2),
            dict(origin=2, delivery_online=True, lora_route_online=False,
                 transport='nbiot', publisher=2)])
        for target in (patch.object(commandapi.netstatus, 'DB_PATH', self.path),
                       patch.object(commandapi.netstatus, 'network_state', return_value=state),
                       patch.object(commandapi.maintenanceapi, 'check_operations')):
            target.start()
            self.addCleanup(target.stop)
        app = FastAPI()
        app.include_router(commandapi.router)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)

    def receive(self, value=15, **sample_fields):
        self.now += 1
        samples = []
        for origin in (1, 2):
            sample = dict(origin=origin, ts=self.now, seq=self.now % 65536,
                          v=[value], device_uid=f'{origin:012x}', boot_id=1,
                          catalog_tag=self.tag, path=[1, 2] if origin == 1 else [2],
                          path_at=self.now)
            sample.update(sample_fields)
            samples.append(sample)
        message = SimpleNamespace(
            topic=f'{self.publisher.topic_prefix}/2/telemetry', retain=False,
            payload=json.dumps(dict(schema_version='4.0',
                deployment_id=self.publisher.deployment,
                publisher_uid='000000000002', publisher_boot=1,
                samples=samples)).encode())
        self.publisher._on_message(None, None, message)
        self.publisher.drain_nbiot()

    def control(self, origin=1):
        response = self.client.get(f'/api/comandos/nodos/{origin}')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def enqueue(self, value):
        response = self.client.post('/api/comandos/nodos/1',
            headers={'X-Modulinkr-Command': '1'},
            json=dict(device=0, action='setpoint', value=value))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['state'], 'queued')
        return response.json()['id']

    def confirm(self, operation_id):
        self.now += 1
        self.buf.conn.execute(
            "UPDATE modbus_commands SET state='confirmed',updated=?,transport='nbiot' WHERE id=?",
            (self.now, operation_id))
        self.buf.conn.commit()

    def test_omitted_statuses_survive_mqtt_storage_and_http_for_both_origins(self):
        self.receive()
        for origin in (1, 2):
            stored = json.loads(self.buf.conn.execute(
                'SELECT reads_json FROM nbiot_last WHERE origin=?', (origin,)).fetchone()[0])
            self.assertIsNone(stored['st'])
            self.assertEqual(stored['device_uid'], f'{origin:012x}')
            self.assertEqual(stored['catalog_tag'], self.tag)
            self.assertEqual(stored['boot_id'], 1)
            control = self.control(origin)
            self.assertFalse(control['unavailable'])
            self.assertEqual(control['actions'][0]['observed']['value'], 15)
            self.assertEqual(control['operations'], [])
        self.assertEqual(self.buf.conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0], 0)

    def test_explicit_null_statuses_are_readable(self):
        self.receive(st=None)
        self.assertEqual(self.control()['actions'][0]['observed']['value'], 15)

    def test_empty_statuses_are_readable(self):
        self.receive(st=[])
        self.assertEqual(self.control()['actions'][0]['observed']['value'], 15)

    def test_zero_value_is_readable(self):
        self.receive(value=0)
        self.assertEqual(self.control()['actions'][0]['observed']['value'], 0)

    def test_latest_valid_observation_precedes_limit_and_rejects_conflicts_on_both_paths(self):
        self.receive(value=15)
        conn = self.buf.conn
        uid = '000000000001'
        with conn:
            for offset, value in ((-1, 14), (1, 16), (2, 17), (300, 18)):
                conn.execute('''INSERT INTO buffer
                    (origin_id,device_uid,boot_id,catalog_tag,ts,seq,t_recv,reads_json) VALUES(1,?,1,?,?,?,?,?)''',
                    (uid, self.tag, self.now+offset, 40+offset, self.now, json.dumps(dict(v=[value]))))
        self.now += 3
        for value, age, seq in ((17, 1, 42), (16, 2, 41), (15, 3, (self.now-3) % 65536)):
            self.assertEqual(self.control()['actions'][0]['observed']['value'], value)
            with conn:
                conn.execute('INSERT INTO sample_identity_conflicts VALUES(1,?,1,?,?,?)',
                             (uid, self.now-age, seq, self.now))
        self.assertEqual(self.control()['actions'][0]['observed']['value'], 14)

    def test_later_cellular_sample_verifies_the_confirmed_operation(self):
        self.receive()
        operation_id = self.enqueue(20)
        self.confirm(operation_id)
        self.assertEqual(self.control()['operations'][0]['verification'], 'pending')
        self.receive(value=20)
        operation = self.control()['operations'][0]
        self.assertEqual(operation['verification'], 'verified')
        self.assertEqual(operation['observed'], 20)
        self.assertEqual(operation['transport'], 'nbiot')
        self.assertEqual(self.control()['operations'][0]['verification'], 'verified')
        self.assertEqual(self.buf.conn.execute('SELECT verified_value_json FROM modbus_commands WHERE id=?',
            (operation_id,)).fetchone()[0], '20')

    def test_modbus_fault_does_not_verify_the_operation(self):
        self.receive(st=[0])
        operation_id = self.enqueue(20)
        self.confirm(operation_id)
        self.receive(value=20, st=[1])
        control = self.control()
        self.assertIsNone(control['actions'][0]['observed']['value'])
        self.assertEqual(control['operations'][0]['verification'], 'pending')
        self.assertIsNone(self.buf.conn.execute('SELECT verified_ts FROM modbus_commands WHERE id=?',
            (operation_id,)).fetchone()[0])


if __name__ == '__main__':
    unittest.main()
