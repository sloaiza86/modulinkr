"""Contrasta los límites de radio y Modbus con la configuración que carga el nodo."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_serial_startup_delay import ARDUINO, SRC

spec = importlib.util.spec_from_file_location('node_contract', SRC.parents[1] / 'gateway/pi-web/node_contract.py')
contract = importlib.util.module_from_spec(spec)
with patch.object(sys, 'path', sys.path.copy()):
    spec.loader.exec_module(contract)


DRIVER = r'''
#include "config.h"
#include <iostream>
#include <string>

int main() {
    std::string text;
    std::getline(std::cin, text);
    cfg::Config config;
    char error[160] = {};
    if (!cfg::load(text.c_str(), config, error, sizeof(error))) {
        std::cerr << error;
        return 1;
    }
    const auto& device = config.devices[0];
    std::cout << unsigned(config.sf) << ' ' << config.bw_khz << ' ' << unsigned(config.tx_dbm)
              << ' ' << unsigned(config.max_retries) << ' ' << config.ack_enabled
              << ' ' << device.inter_read_ms << ' ' << device.reads[0].address
              << ' ' << unsigned(config.total_reads);
}
'''


class ConfigValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / 'Arduino.h').write_text(ARDUINO)
        (root / 'driver.cpp').write_text(DRIVER)
        cls.binary = root / 'config'
        library = SRC.parent / '.pio/libdeps/atom-lite/ArduinoJson/src'
        subprocess.run(['clang++', '-std=c++17', '-Werror=deprecated-declarations', '-I', str(root),
                        '-I', str(SRC), '-I', str(library), str(root / 'driver.cpp'),
                        str(SRC / 'config.cpp'), '-o', str(cls.binary)], check=True)

    def setUp(self):
        self.config = json.loads((SRC.parent / 'tests/fixtures/sensor.json').read_text())
        self.radio = self.config['transport']['lora']
        self.device = self.config['modbus']['devices'][0]

    def read(self, valid):
        result = subprocess.run([self.binary], input=contract.compact(self.config), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0 if valid else 1, result.stdout or result.stderr)
        if valid:
            return tuple(map(int, result.stdout.split()))
        self.assertTrue(result.stderr.strip())

    def test_entire_channel_must_fit_the_region(self):
        for region, low, high in (('EU868', 863, 870), ('US915', 902, 928),
                                  ('CN470', 470, 510), ('AS923', 920, 925)):
            for width in (125, 250, 500):
                half = width * 500
                for center, step in ((low * 1_000_000 + half, -1), (high * 1_000_000 - half, 1)):
                    with self.subTest(region=region, width=width, center=center):
                        self.radio.update(region=region, frequency_hz=center, bw_khz=width)
                        self.read(True)
                        self.radio.update(frequency_hz=center + step)
                        self.read(False)

    def test_rejects_unknown_region_and_incompatible_frequency(self):
        for region, frequency in (('eu868', 869525000), ('EU868', 915000000), ('US915', 869525000),
                                  ('AS923', 4294967295), ('EU868', '869525000'), ('CN470', 0)):
            with self.subTest(region=region, frequency=frequency):
                self.radio.update(region=region, frequency_hz=frequency)
                self.read(False)

    def test_write_ids_can_be_encoded_in_a_modbus_command(self):
        self.device['reads'][0]['id'] = 'r'
        write = dict(name='Salida', address=1, function='write_single_register', type='uint16')
        self.device['writes'] = [write]
        for value in ('w', 'W1', 'w-', 'wa\n', 'é1', '123456789', '_0', 'w_123456'):
            with self.subTest(value=value):
                write['id'] = value
                valid = value in ('_0', 'w_123456')
                self.read(valid)
                if valid:
                    contract.validate(self.config, usb=True)
                else:
                    with self.assertRaises(ValueError):
                        contract.validate(self.config, usb=True)

    def test_valid_boundaries_round_trip(self):
        self.device['reads'] = [dict(self.device['reads'][0], id=f'r{i}', address=i) for i in range(8)]
        for sf, bw, power, retries, ack in ((7, 125, 2, 0, False), (12, 500, 22, 10, True)):
            self.radio.update(sf=sf, bw_khz=bw, tx_power_dbm=power, max_retries=retries, ack_enabled=ack)
            self.device.update(name='abcdefghijklmnop', inter_read_ms=5000, read_mode='individual')
            self.device['reads'][0]['address'] = 65535
            self.assertEqual(self.read(True), (sf, bw, power, retries, int(ack), 5000, 65535, 8))

    def test_gateway_and_node_reject_ambiguous_types_and_truncated_fields(self):
        for path, values in (
                (('transport', 'lora', 'security'), ({'enabled': 'false'}, None, True)),
                (('transport', 'lora', 'region'), ('EU\0Z',)),
                (('transport', 'mesh', 'max_ttl'), (None,)),
                (('transport', 'nbiot'), (None, 0)),
                (('transport', 'mqtt'), (None, 0)),
                (('node', 'name'), ('n\0x',)),
                (('node', 'class'), ('B', None, False)),
                (('modbus', 'debug'), ('off\0x', None, False)),
                (('modbus', 'devices', 0, 'read_mode'), (1, None, False, 'grouped\0x')),
                (('modbus', 'devices', 0, 'writes'), ({}, None, '')),
                (('modbus', 'devices', 0, 'reads', 0, 'unit'), (None, 'X\0Y')),
                (('modbus', 'devices', 0, 'reads', 0, 'id'), ('t\0a',))):
            for value in values:
                with self.subTest(path=path, value=value):
                    self.setUp()
                    field = self.config
                    for part in path[:-1]:
                        field = field[part]
                    field[path[-1]] = value
                    for usb in (False, True):
                        with self.assertRaises(ValueError):
                            contract.validate(self.config, usb=usb)
                    self.read(False)

    def test_compact_utf8_limits_include_deployment_id(self):
        self.config['node'].update(name='Estación', deployment_id='123456789abc')
        self.radio['security'] = {'enabled': False}
        for usb, limit in ((False, 4096), (True, 16384)):
            self.config['padding'] = ''
            self.config['padding'] = 'x' * (limit - len(contract.compact(self.config).encode()))
            contract.validate(self.config, usb=usb)
            self.read(True)
            self.config['padding'] += 'x'
            with self.assertRaises(ValueError):
                contract.validate(self.config, usb=usb)

    def test_forbidden_fields_are_rejected_even_with_null_values(self):
        self.config = json.loads((SRC.parent / 'tests/fixtures/motion.json').read_text())
        self.read(True)
        for section, keys in (
            (self.config['transport']['nbiot'], ('mqtt_broker', 'mqtt_port', 'tls', 'mqtt_user', 'mqtt_pass')),
            (self.config['transport']['mqtt'], ('user', 'password')),
            (self.config['modbus']['devices'][0], ('addressing', 'poll_interval_ms')),
        ):
            for key in keys:
                with self.subTest(key=key):
                    section[key] = None
                    self.read(False)
                    del section[key]

    def test_mobile_credentials_and_diagnostics_are_not_silently_discarded(self):
        self.config = json.loads((SRC.parent / 'tests/fixtures/motion.json').read_text())
        nb = self.config['transport']['nbiot']
        nb.update(apn_user='Á' * 8, apn_pass='', debug=False, relay_enabled=False)
        self.read(True)
        for key, values in (('apn_user', ('Á' * 9, None)), ('apn_pass', ('x' * 17, False)),
                            ('debug', ('false', None)), ('relay_queue_max', (0, 129))):
            for value in values:
                with self.subTest(key=key, value=value):
                    self.config['transport']['nbiot'] = dict(nb, **{key: value})
                    with self.assertRaises(ValueError):
                        contract.validate(self.config, usb=True)
                    self.read(False)

    def test_radio_fields_require_types_and_ranges_before_narrowing(self):
        for key, value in (('sf', 13), ('sf', 263), ('bw_khz', 65661), ('tx_power_dbm', 270),
                           ('max_retries', 2.5), ('max_retries', 'invalid'), ('ack_enabled', 'false')):
            with self.subTest(key=key, value=value):
                original = self.radio[key]
                self.radio[key] = value
                try:
                    self.read(False)
                finally:
                    self.radio[key] = original

    def test_modbus_rejects_invalid_device_and_read_definitions(self):
        reads = self.device['reads']
        for field, value in (('inter_read_ms', 5001), ('inter_read_ms', -1), ('inter_read_ms', '100'),
                             ('inter_read_ms', 1.5), ('name', 'abcdefghijklmnopqrst'),
                             ('reads', [dict(reads[0], address=65536)]),
                             ('reads', [dict(reads[0], id=f'r{i}') for i in range(9)]),
                             ('reads', [reads[0], reads[0]]),
                             ('reads', [{k: v for k, v in reads[0].items() if k != 'address'}])):
            with self.subTest(field=field, value=value):
                self.config['modbus']['devices'][0] = dict(self.device, **{field: value})
                self.read(False)

    def test_mobile_and_mesh_relay_require_boolean_permissions_and_valid_limits(self):
        self.config = json.loads((SRC.parent / 'tests/fixtures/motion.json').read_text())
        transport = self.config['transport']
        for limit in (1, 128):
            transport['nbiot']['relay_queue_max'] = limit
            self.read(True)
        for section, key, values in (('nbiot', 'relay_queue_max', (0, 129, 65537, '1', 1.5)),
                                     ('nbiot', 'relay_enabled', ('false', 0)),
                                     ('mesh', 'relay_enabled', ('true', 1)),
                                     ('mesh', 'parent_min_rssi', (-65536, '0', 0.5))):
            original = transport[section][key]
            for value in values:
                with self.subTest(section=section, key=key, value=value):
                    transport[section][key] = value
                    self.read(False)
            transport[section][key] = original
