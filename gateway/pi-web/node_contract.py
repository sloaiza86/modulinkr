"""Límites de configuración que se comprueban antes de reservar un ID o enviar al nodo."""
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pi-service'))
from backup_radio_profile import radio_band
from modbus_command import valid_write_id, validate_ui
from node_locations import validate_location

MESH_BYTES = 4096
USB_BYTES = 16384
MAX_UINT32 = 2**32 - 1


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def size(text):
    return len(text.encode('utf-8'))


def catalog_bytes(devices, name_bytes, location_bytes):
    """Se cuenta el catálogo de operaciones que genera cfg::load, aparte del JSON."""
    reads = sum(len(d['reads']) for d in devices)
    total = 63 + name_bytes + 16 * reads + location_bytes
    for device in devices:
        name = size(device['name'])
        total += 2 + name
        for kind in ('reads', 'writes'):
            for op in device.get(kind, []):
                total += 3 + sum(size(op.get(k, '')) for k in ('id', 'name', 'unit'))
                if kind == 'writes':
                    total += 27 + name + reads + (size(compact(op['ui'])) if 'ui' in op else 0)
    return total


def require(condition):
    if not condition:
        raise ValueError('node_configuration_invalid')


def integer(value, low, high):
    require(type(value) is int and low <= value <= high)


def label(value, limit, minimum=1):
    require(isinstance(value, str) and '\0' not in value and minimum <= size(value) <= limit)


def check_transport(transport, super_node, usb):
    lora = transport['lora']
    radio_band(lora['region'], lora['frequency_hz'], lora['bw_khz'])
    integer(lora['sf'], 7, 12)
    integer(lora['tx_power_dbm'], 2, 22)
    integer(lora['network_id'], 1, 254)
    integer(lora['send_interval_ms'], 100, MAX_UINT32)
    require(type(lora['ack_enabled']) is bool)
    integer(lora['ack_timeout_ms'], 100, MAX_UINT32)
    integer(lora['max_retries'], 0, 10)
    integer(lora['max_ttl'], 1, 15)
    security = lora.get('security', {})
    require(type(security.get('enabled', False)) is bool)
    if security.get('enabled') and (usb or 'key' in security):
        require(re.fullmatch('[a-fA-F0-9]{32}', security['key']))
    mesh = transport['mesh']
    require('max_ttl' not in mesh and type(mesh['relay_enabled']) is bool)
    integer(mesh['beacon_timeout_ms'], 10000, MAX_UINT32)
    integer(mesh['parent_min_rssi'], -120, 0)
    integer(mesh['parent_hysteresis_db'], 0, 255)
    integer(mesh['parent_missed_frames'], 1, 255)
    integer(mesh['sn_offer_wait_ms'], 200, MAX_UINT32)
    integer(mesh.get('gateway_wait_ms', 90000), 1000, MAX_UINT32)
    require(('nbiot' in transport) == super_node and ('mqtt' in transport) == super_node)
    if super_node:
        nb, mqtt = transport['nbiot'], transport['mqtt']
        require(not {'mqtt_broker', 'mqtt_port', 'mqtt_user', 'mqtt_pass', 'tls'}.intersection(nb))
        label(nb['apn'], 32)
        for field in ('apn_user', 'apn_pass'):
            label(nb.get(field, ''), 16, 0)
        require(type(nb.get('debug', True)) is bool)
        require(type(nb['relay_enabled']) is bool)
        integer(nb['relay_queue_max'], 1, 128)
        label(mqtt['host'], 48)
        integer(mqtt['port'], 1, 65535)
        require('user' not in mqtt and 'password' not in mqtt)
        require(mqtt['tls'] is True and mqtt['authentication'] == 'client_certificate')


def check_operation(op, reading):
    label(op['id'], 8)
    label(op['name'], 32)
    label(op.get('unit', ''), 8, 0)
    require(all(ord(ch) >= 32 and ord(ch) != 127 for ch in op.get('unit', '')))
    integer(op['address'], 0, 65535)
    count = op.get('count', 1)
    integer(count, 1, min(125, 65536 - op['address']))
    fn = op['function']
    functions = ('read_coils', 'read_discrete_inputs', 'read_input_registers', 'read_holding_registers') if reading else (
        'write_single_coil', 'write_multiple_coils', 'write_single_register', 'write_multiple_registers')
    require(fn in functions)
    if 'register' in fn:
        width = 2 if op['type'] in ('uint32', 'int32', 'float32') else 1
        require(width == 2 or op['type'] in ('uint16', 'int16'))
        require(count == width and (fn != 'write_single_register' or count == 1))
        require(op.get('byte_order') in (('ABCD', 'BADC', 'CDAB', 'DCBA') if width == 2 else (None,)))
    else:
        require(op.get('type') is None and op.get('byte_order') is None)
        require(count == 1 or fn == 'write_multiple_coils')
    for key in ('scale', 'offset'):
        value = op.get(key, 1)
        require(type(value) in (float, int) and abs(value) <= 3.402823466e38)
    if not reading:
        require(valid_write_id(op['id']))
        require(op.get('scale', 1) != 0)
        if 'ui' in op:
            require(isinstance(op['ui'], dict) and size(compact(op['ui'])) <= 320)
            validate_ui({**op, 'count': count}, op['ui'])


def check_modbus(bus):
    require(type(bus['baudrate']) is int and bus['baudrate'] in (2400, 4800, 9600, 19200, 38400, 57600, 115200))
    require(bus['parity'] in ('N', 'E', 'O'))
    require(bus.get('debug', 'off') in ('off', 'errors_last', 'errors_each', 'all_last', 'all_each'))
    integer(bus['stopbits'], 1, 2)
    devices = bus['devices']
    require(isinstance(devices, list) and 1 <= len(devices) <= 4)
    addresses, readings = set(), set()
    for device in devices:
        label(device['name'], 16)
        require('addressing' not in device and 'poll_interval_ms' not in device)
        integer(device['slave_id'], 1, 247)
        require(device['slave_id'] not in addresses)
        addresses.add(device['slave_id'])
        require(device.get('read_mode', 'grouped') in ('grouped', 'individual'))
        integer(device.get('inter_read_ms', 250), 0, 5000)
        local = set()
        for entries, reading in ((device['reads'], True), (device.get('writes', []), False)):
            require(isinstance(entries, list) and len(entries) <= (8 if reading else 4))
            for op in entries:
                check_operation(op, reading)
                require(op['id'] not in local)
                local.add(op['id'])
                if reading:
                    require(op['id'] not in readings and len(readings) < 8)
                    readings.add(op['id'])
                elif 'read_ids' in op.get('ui', {}):
                    ids = op['ui']['read_ids']
                    expected = op.get('count', 1) if 'coil' in op['function'] else 1
                    require(isinstance(ids, list) and len(ids) == len(set(ids)) == expected)
                    require(set(ids) <= {read['id'] for read in device['reads']})
    return devices


def validate(config, *, usb):
    """Se valida el original sin convertir cadenas, booleanos ni números fraccionarios."""
    try:
        require(config['schema_version'] == '3.8')
        node = config['node']
        integer(node['id'], 1, 254)
        deployment = node.get('deployment_id', '')
        require(deployment == '' or (deployment != '0' * 12 and re.fullmatch('[a-f0-9]{12}', deployment)))
        integer(node.get('serial_startup_delay_s', 0), 0, 20)
        require(node['type'] in ('node', 'super_node'))
        require(node.get('class', 'C') in ('A', 'a', 'C', 'c'))
        name = node.get('name', '(unnamed)')
        label(name, 32)
        check_transport(config['transport'], node['type'] == 'super_node', usb)
        devices = check_modbus(config['modbus'])
        validate_location(node.get('location'), [{**op, 'slave_id': d['slave_id']} for d in devices for op in d['reads']])
        location = size(compact(node.get('location')))
        require(location <= 512 and catalog_bytes(devices, size(name), location) <= 2048)
        # Se incluye el identificador de despliegue que el gateway añade antes de transmitir.
        candidate = {**config, 'node': {**node, 'deployment_id': node.get('deployment_id') or '0' * 12}}
        require(size(compact(candidate)) <= (USB_BYTES if usb else MESH_BYTES))
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError('node_configuration_invalid') from None
