"""Tramas RTU y transferencia fragmentada de la Consola Modbus."""
import hashlib
import json
import struct

MAX_ADU = 256
CHUNK_SIZE = 128
MAX_TRANSFER = 272
ACTIVE = ('queued', 'sending', 'sent', 'accepted')
STATES = {0: 'accepted', 1: 'completed', 2: 'rejected', 3: 'rejected',
          4: 'rejected', 5: 'rejected', 6: 'rejected', 7: 'modbus_error',
          8: 'uncertain', 9: 'rejected'}


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS modbus_raw_requests (
        id INTEGER PRIMARY KEY, origin INTEGER NOT NULL, device_uid TEXT NOT NULL,
        node_name TEXT NOT NULL, slave_id INTEGER NOT NULL, signature INTEGER NOT NULL,
        body BLOB NOT NULL, request_hex TEXT NOT NULL, response_hex TEXT,
        state TEXT NOT NULL DEFAULT 'queued', error TEXT,
        created REAL NOT NULL, expires INTEGER NOT NULL, updated REAL NOT NULL,
        sent_at REAL NOT NULL DEFAULT 0, transport TEXT NOT NULL DEFAULT '',
        publisher INTEGER, path_json TEXT NOT NULL DEFAULT '[]', fragment_index INTEGER NOT NULL DEFAULT 0,
        modbus_status INTEGER, duration_ms INTEGER)''')
    conn.execute('CREATE INDEX IF NOT EXISTS modbus_raw_by_state ON modbus_raw_requests(state)')
    if 'catalog_revision' not in {row[1] for row in conn.execute('PRAGMA table_info(modbus_raw_requests)')}:
        conn.execute('ALTER TABLE modbus_raw_requests ADD COLUMN catalog_revision TEXT')
    conn.execute('''CREATE TABLE IF NOT EXISTS modbus_raw_delivery (
        request_id INTEGER PRIMARY KEY REFERENCES modbus_raw_requests(id) ON DELETE CASCADE,
        ticket INTEGER NOT NULL DEFAULT 0, next_query REAL NOT NULL DEFAULT 0,
        attempts BLOB NOT NULL DEFAULT X'000000')''')


def catalog_matches_binding(conn, origin, catalog):
    binding = conn.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    return bool(binding and catalog.get('device_uid') == binding[0]
                and catalog.get('catalog_node', origin) == origin and catalog.get('boot_id', binding[1]) == binding[1])


def catalog_revision(catalog):
    """La firma del bus por sí sola no identifica las direcciones ni la conversión de los registros."""
    contract = {key: catalog.get(key) for key in ('device_uid', 'boot_id', 'catalog_node', 'catalog_tag',
                                                  'raw_modbus', 'reads', 'writes', 'write_capable')}
    return hashlib.sha256(json.dumps(contract, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def crc16(data):
    value = 0xffff
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0xa001 if value & 1 else 0)
    return value


def fingerprint(data):
    value = 2166136261
    for byte in data:
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


def parse_hex(value):
    if not isinstance(value, str) or len(value) > 3 * MAX_ADU:
        raise ValueError('invalid_hex')
    compact = ''.join(value.split())
    if not compact or len(compact) % 2 or any(c not in '0123456789abcdefABCDEF' for c in compact):
        raise ValueError('invalid_hex')
    return bytes.fromhex(compact)


def validate_request(frame, slave=None):
    if not 4 <= len(frame) <= MAX_ADU:
        raise ValueError('invalid_length')
    if not 1 <= frame[0] <= 247 or (slave is not None and frame[0] != slave):
        raise ValueError('invalid_slave')
    if not 1 <= frame[1] <= 127:
        raise ValueError('invalid_function')
    if crc16(frame[:-2]) != int.from_bytes(frame[-2:], 'little'):
        raise ValueError('invalid_crc')
    function = frame[1]
    if function in (1, 2, 3, 4, 5, 6, 15, 16):
        if len(frame) < 8:
            raise ValueError('invalid_length')
        address, count = struct.unpack('>HH', frame[2:6])
        if function in (1, 2, 3, 4):
            if len(frame) != 8 or not 1 <= count <= (2000 if function < 3 else 125):
                raise ValueError('invalid_quantity')
        elif function in (5, 6):
            if len(frame) != 8 or (function == 5 and count not in (0, 0xff00)):
                raise ValueError('invalid_value')
            count = 1
        else:
            limit = 1968 if function == 15 else 123
            size = (count + 7) // 8 if function == 15 else 2 * count
            if not 1 <= count <= limit or len(frame) != 9 + size or frame[6] != size:
                raise ValueError('invalid_quantity')
            if function == 15 and count % 8 and frame[-3] >> (count % 8):
                raise ValueError('invalid_value')
        if address + count > 65536:
            raise ValueError('invalid_address')
    return function not in (1, 2, 3, 4)


def encode_request(identifier, expires, signature, frame):
    validate_request(frame)
    return struct.pack('<IIIH', identifier, expires, signature, len(frame)) + frame


def fragments(identifier, body):
    if not 1 <= len(body) <= MAX_TRANSFER:
        raise ValueError('invalid_transfer')
    checksum = fingerprint(body)
    return [struct.pack('<IIHH', identifier, checksum, len(body), offset) + body[offset:offset + CHUNK_SIZE]
            for offset in range(0, len(body), CHUNK_SIZE)]


class Assembly:
    def __init__(self):
        self.key = None
        self.data = bytearray()
        self.seen = set()

    def accept(self, fragment):
        if not 13 <= len(fragment) <= 12 + CHUNK_SIZE:
            raise ValueError('invalid_fragment')
        identifier, checksum, total, offset = struct.unpack('<IIHH', fragment[:12])
        part = fragment[12:]
        if not identifier or not 1 <= total <= MAX_TRANSFER or offset % CHUNK_SIZE or offset >= total or len(part) != min(CHUNK_SIZE, total - offset):
            raise ValueError('invalid_fragment')
        key = (identifier, checksum, total)
        if self.key != key:
            self.key, self.data, self.seen = key, bytearray(total), set()
        if offset in self.seen and self.data[offset:offset + len(part)] != part:
            raise ValueError('conflicting_fragment')
        self.data[offset:offset + len(part)] = part
        self.seen.add(offset)
        if len(self.seen) != (total + CHUNK_SIZE - 1) // CHUNK_SIZE:
            return None
        result = bytes(self.data)
        if fingerprint(result) != checksum:
            raise ValueError('invalid_transfer_crc')
        return result


def decode_result(body):
    if len(body) < 16:
        raise ValueError('invalid_result')
    identifier, checksum, state, bus, elapsed, size = struct.unpack('<IIBBIH', body[:16])
    if not identifier or state not in STATES or bus > 6 or size > MAX_ADU or len(body) != 16 + size:
        raise ValueError('invalid_result')
    response = body[16:]
    if state == 0 and (bus or response or elapsed):
        raise ValueError('invalid_result')
    return dict(id=identifier, fingerprint=checksum, status=state, modbus_status=bus,
                duration_ms=elapsed, response_hex=response.hex().upper())
