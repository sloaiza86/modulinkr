"""Verifica validación, identidad y exclusión del envío RAW en la API."""
import ast
from pathlib import Path
import types
from unittest.mock import patch
import unittest

import test_command_api as legacy
import modbus_queue
import identity
import modbus_raw


class RawApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = legacy.ApiTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture
        self.f.request.state = types.SimpleNamespace(modbus_write=True)
        self.f.buf.catalog_upsert(1, dict(device_uid='010101010101', raw_modbus=dict(signature=42, devices=[dict(name='Equipo', slave_id=1)])))
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'modbusrawapi.py').read_text())
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        for node in functions: node.decorator_list = []
        self.ns = dict(self.f.ns, identity=identity, modbus_raw=modbus_raw)
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(Path(__file__).resolve().parents[1] / 'modbusrawapi.py'), 'exec'), self.ns)
        self.body = dict(device_uid='010101010101', signature=42, slave_id=1, request_hex='01 03 00 00 00 02 C4 0B', confirm=False)

    def send(self, **values):
        return self.ns['send'](1, {**self.body, **values}, self.f.request)

    def test_read_only_request_is_registered_without_inventing_a_response(self):
        operation = self.send()
        self.assertEqual(operation['state'], 'queued')
        self.assertEqual(operation['node_id'], 1)
        self.assertIsNone(operation['response_hex'])
        self.assertEqual(operation['sent_at'], 0)

    def test_consultation_allows_reads_but_rejects_writes_and_unknown_functions(self):
        self.f.request.state.modbus_write = False
        for data in (bytes.fromhex('010600000007'), bytes.fromhex('01410000')):
            frame = data + modbus_raw.crc16(data).to_bytes(2, 'little')
            with self.assertRaises(legacy.HttpError) as caught:
                self.send(request_hex=frame.hex(), confirm=True)
            self.assertIn('user_operation_forbidden', str(caught.exception.detail))
        self.assertEqual(self.send()['state'], 'queued')

    def test_writes_require_explicit_confirmation(self):
        data = bytes.fromhex('010600000007'); frame = data + modbus_raw.crc16(data).to_bytes(2, 'little')
        with self.assertRaises(legacy.HttpError) as caught: self.send(request_hex=frame.hex())
        self.assertEqual(caught.exception.detail, 'confirmation_required')
        self.assertEqual(self.send(request_hex=frame.hex(), confirm=True)['state'], 'queued')

    def test_bad_crc_slave_and_stale_catalog_never_queue(self):
        for body in (dict(request_hex='0103000000020000'), dict(slave_id=2), dict(signature=43), dict(device_uid='020202020202')):
            with self.assertRaises(legacy.HttpError): self.send(**body)
        self.assertEqual(self.f.buf.conn.execute('SELECT COUNT(*) FROM modbus_raw_requests').fetchone()[0], 0)

    def test_raw_and_catalog_writes_exclude_each_other(self):
        self.send()
        with self.assertRaises(legacy.HttpError) as caught: self.send()
        self.assertEqual(caught.exception.detail, 'node_busy')
        self.f.buf.catalog_upsert(1, dict(write_capable=True, writes=[self.f.action], reads=[]))
        with self.assertRaises(legacy.HttpError): self.f.send()

    def test_pending_command_blocks_raw_without_creating_a_request(self):
        self.f.store_catalog(raw_modbus=dict(signature=42, devices=[dict(name='Equipo', slave_id=1)]))
        self.f.send()
        with self.assertRaises(legacy.HttpError) as caught:
            self.send()
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (409, 'node_busy'))
        self.assertEqual(self.f.buf.conn.execute('SELECT COUNT(*) FROM modbus_raw_requests').fetchone()[0], 0)

    def test_sending_request_blocks_command_until_grace_boundary(self):
        self.send()
        self.f.store_catalog()
        conn = self.f.buf.conn
        conn.execute("UPDATE modbus_raw_requests SET state='sending', expires=1000")
        conn.commit()
        self.assertTrue(modbus_queue.has_pending_request(conn, 1, 1029.99))
        self.assertFalse(modbus_queue.has_pending_request(conn, 2, 1029.99))
        self.assertFalse(modbus_queue.has_pending_request(conn, 1, 1030))
        with patch.object(legacy.time, 'time', return_value=1029.99):
            with self.assertRaises(legacy.HttpError) as caught:
                self.f.send()
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn('Modbus', caught.exception.detail)
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM modbus_commands').fetchone()[0], 0)

    def test_unavailable_route_and_missing_confirmation_header_block_send(self):
        self.f.state['nodes'][0]['delivery_online'] = False
        with self.assertRaises(legacy.HttpError) as caught: self.send()
        self.assertEqual(caught.exception.detail, 'delivery_unavailable')
        self.f.request = types.SimpleNamespace(headers={})
        with self.assertRaises(legacy.HttpError) as caught: self.send()
        self.assertEqual(caught.exception.status_code, 403)

    def test_only_matching_device_readings_and_configured_writes_are_exposed(self):
        reading = dict(id='temp', name='Temperatura', unit='C', device=0, slave_id=5,
                       function=3, address=120, count=2, type='float32', byte_order=1)
        writing = dict(self.f.action, device=1, address=259, type='int16', scale=0.1,
                       ui=dict(kind='number', min=-10, max=10, step=0.1))
        catalog = dict(device_uid=self.f.uid, write_capable=True,
                       reads=[reading, dict(reading, slave_id=12), dict(reading, device=2)],
                       writes=[dict(writing, ui=dict(writing["ui"], internal="omitted")), dict(writing, device=0, address=None)],
                       raw_modbus=dict(signature=42, devices=[dict(name='Sensor', slave_id=5),
                                                             dict(name='Clima', slave_id=12)]))
        self.f.buf.catalog_upsert(1, catalog)
        sensor, climate = self.ns['nodes']()['nodes'][0]['devices']
        self.assertEqual(sensor['reads'], [{k: v for k, v in reading.items() if k != 'slave_id'}])
        self.assertEqual(sensor['writes'], [])
        self.assertEqual(climate['reads'], [])
        self.assertEqual(climate['writes'][0]['ui'], writing['ui'])
        self.assertEqual(climate['writes'][0]['scale'], 0.1)
        self.assertNotIn('signature', climate['writes'][0])
        self.f.buf.conn.execute("UPDATE identity_bindings SET uid='020202020202' WHERE origin=1")
        node = self.ns['nodes']()['nodes'][0]
        self.assertEqual((node['unavailable'], node['devices']), ('identity_unavailable', []))

    def test_revision_changes_even_with_same_bus_signature_and_blocks_enqueue_race(self):
        catalog = self.f.buf.catalog_get(1)
        self.f.request.headers['x-modulinkr-catalog-revision'] = self.ns['nodes']()['nodes'][0]['catalog_revision']
        def replace(**kwargs):
            self.f.buf.catalog_upsert(1, dict(catalog, reads=[dict(id='new')]))
        self.ns['maintenanceapi'].check_operations = replace
        for _ in range(2):
            with self.assertRaises(legacy.HttpError) as caught:
                self.send()
            self.assertEqual(caught.exception.detail, 'catalog_changed')
        self.assertEqual(self.f.buf.conn.execute('SELECT COUNT(*) FROM modbus_raw_requests').fetchone()[0], 0)
        revision = self.ns['nodes']()['nodes'][0]['catalog_revision']
        self.f.request.headers['x-modulinkr-catalog-revision'] = revision
        self.assertNotIn('catalog_revision', self.send())
        self.assertEqual(self.f.buf.conn.execute('SELECT catalog_revision FROM modbus_raw_requests').fetchone()[0], revision)

    def test_previous_boot_or_other_origin_hides_definitions_and_blocks_command(self):
        catalog = self.f.buf.catalog_get(1)
        self.f.buf.catalog_upsert(1, dict(catalog, catalog_node=2))
        self.assertEqual(self.ns['nodes']()['nodes'][0]['unavailable'], 'identity_unavailable')
        self.f.buf.catalog_upsert(1, dict(catalog, catalog_node=1, boot_id=1))
        self.assertIsNone(self.ns['nodes']()['nodes'][0]['unavailable'])
        identity.observe(self.f.buf.conn, 1, self.f.uid, 2)
        self.f.buf.conn.commit()
        self.assertEqual(self.ns['nodes']()['nodes'][0]['devices'], [])
        with self.assertRaises(legacy.HttpError) as caught:
            self.send()
        self.assertEqual(caught.exception.detail, 'identity_unavailable')
