"""Ubicación configurada y última posición válida por identidad física."""
import json
import math
import struct

MAX_LOCATION_BYTES = 512


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_location(location, reads):
    if location is None:
        return None
    if not isinstance(location, dict) or set(location) - {'initial', 'source', 'modbus'}:
        raise ValueError('location_invalid')
    initial = location.get('initial')
    if (not isinstance(initial, dict) or set(initial) != {'latitude', 'longitude'} or
            not finite(initial['latitude']) or not -90 <= initial['latitude'] <= 90 or
            not finite(initial['longitude']) or not -180 <= initial['longitude'] <= 180):
        raise ValueError('location_coordinates_invalid')
    if location.get('source') == 'fixed':
        if 'modbus' in location:
            raise ValueError('location_source_invalid')
        return location
    mapping = location.get('modbus')
    required = {'slave_id', 'latitude_read_id', 'longitude_read_id', 'max_age_s'}
    if (location.get('source') != 'modbus' or not isinstance(mapping, dict) or
            not required <= set(mapping) or set(mapping) - required - {'fix_read_id', 'valid_fix_values'} or
            type(mapping['slave_id']) is not int or not 1 <= mapping['slave_id'] <= 247 or
            type(mapping['max_age_s']) is not int or not 1 <= mapping['max_age_s'] <= 86400):
        raise ValueError('location_source_invalid')
    keys = ['latitude_read_id', 'longitude_read_id']
    if ('fix_read_id' in mapping) != ('valid_fix_values' in mapping):
        raise ValueError('location_fix_invalid')
    if 'fix_read_id' in mapping:
        keys.append('fix_read_id')
        valid = mapping['valid_fix_values']
        if (not isinstance(valid, list) or not 1 <= len(valid) <= 8 or
                any(not finite(value) for value in valid) or len(set(valid)) != len(valid)):
            raise ValueError('location_fix_invalid')
    ids = [mapping[key] for key in keys]
    if any(not isinstance(value, str) or not 2 <= len(value) <= 8 or
           any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in value) for value in ids) or len(set(ids)) != len(ids):
        raise ValueError('location_read_invalid')
    for read_id in ids:
        matches = [reading for reading in reads if reading.get('id') == read_id]
        if (len(matches) != 1 or matches[0].get('slave_id') != mapping['slave_id'] or
                matches[0].get('function') not in (3, 4, 'read_holding_registers', 'read_input_registers') or
                not finite(matches[0].get('scale', 1)) or not matches[0].get('scale', 1) or
                not finite(matches[0].get('offset', 0))):
            raise ValueError('location_read_invalid')
    return location


def split_catalog_location(blob):
    # El pie permite retirar la extensión sin buscar marcadores dentro del JSON.
    if blob[-2:] != b'L\x01':
        return blob, None
    if len(blob) < 4:
        raise ValueError('location_catalog_truncated')
    length = struct.unpack_from('<H', blob, len(blob) - 4)[0]
    if not 1 <= length <= MAX_LOCATION_BYTES or length + 4 > len(blob):
        raise ValueError('location_catalog_truncated')
    try:
        location = json.loads(blob[-4-length:-4])
    except (ValueError, UnicodeError) as error:
        raise ValueError('location_catalog_invalid') from error
    if location is not None and not isinstance(location, dict):
        raise ValueError('location_catalog_invalid')
    return blob[:-4-length], location


def sample_position(catalog, values, statuses=None):
    location = validate_location(catalog.get('location'), catalog.get('reads', []))
    if not location or location['source'] != 'modbus':
        return None
    reads = catalog['reads']
    if not isinstance(values, list) or len(values) != len(reads):
        return None
    if statuses is not None and (not isinstance(statuses, list) or len(statuses) != len(values)):
        return None
    mapping = location['modbus']
    keys = ['latitude_read_id', 'longitude_read_id']
    if 'fix_read_id' in mapping:
        keys.append('fix_read_id')
    positions = [next(i for i, reading in enumerate(reads) if reading['id'] == mapping[key]) for key in keys]
    if any(not finite(values[i]) or statuses is not None and (type(statuses[i]) is not int or statuses[i] != 0) for i in positions):
        return None
    latitude, longitude = (values[i] for i in positions[:2])
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return None
    if len(positions) == 3 and values[positions[2]] not in mapping['valid_fix_values']:
        return None
    return dict(latitude=latitude, longitude=longitude)


def present_location(location, position, now):
    if not location:
        return dict(status='unconfigured', source=None, latitude=None, longitude=None, captured_at=None, age_s=None)
    if location['source'] == 'fixed' or position is None:
        return dict(status='fixed' if location['source'] == 'fixed' else 'initial', source='configured',
                    **location['initial'], captured_at=None, age_s=None)
    age = max(0, now - position['captured_at'])
    return dict(status='gps' if age <= location['modbus']['max_age_s'] else 'last_known', source='modbus',
                latitude=position['latitude'], longitude=position['longitude'],
                captured_at=position['captured_at'], age_s=age, catalog_tag=position['catalog_tag'])


def present_verified_location(location, position, now, *, conflict=False, gps_location=None):
    if position is not None and gps_location and gps_location.get('source') == 'modbus':
        result = present_location(gps_location, position, now)
        result['status'] = 'last_known'
    else:
        result = present_location(location, position, now)
    if conflict:
        result['identity_conflict'] = True
        if result['status'] == 'unconfigured':
            result['status'] = 'identity_conflict'
    return result


def initialize_sqlite(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS node_locations (
        device_uid TEXT PRIMARY KEY, origin INTEGER NOT NULL, latitude REAL NOT NULL,
        longitude REAL NOT NULL, captured_at INTEGER NOT NULL, boot_id INTEGER NOT NULL,
        seq INTEGER NOT NULL, catalog_tag TEXT NOT NULL)''')


def store_sqlite(conn, origin, uid, tag, boot, seq, captured_at, values, statuses, received_at):
    if (type(captured_at) is not int or not 0 < captured_at <= received_at or
            type(boot) is not int or boot <= 0 or type(seq) is not int or not 0 <= seq <= 65535):
        return
    row = conn.execute('SELECT catalog_json FROM identity_catalogs WHERE uid=? AND tag=? AND origin=?',
                       (uid, tag, origin)).fetchone()
    if not row:
        return
    catalog = json.loads(row[0])
    position = sample_position(catalog, values, statuses)
    if not position:
        return
    conn.execute('''INSERT INTO node_locations VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(device_uid) DO UPDATE SET origin=excluded.origin, latitude=excluded.latitude,
        longitude=excluded.longitude, captured_at=excluded.captured_at, boot_id=excluded.boot_id,
        seq=excluded.seq, catalog_tag=excluded.catalog_tag
        WHERE excluded.captured_at > node_locations.captured_at OR
        (excluded.captured_at = node_locations.captured_at AND excluded.boot_id = node_locations.boot_id
         AND (excluded.seq - node_locations.seq + 65536) % 65536 BETWEEN 1 AND 32767)''',
        (uid, origin, position['latitude'], position['longitude'], captured_at, boot, seq, tag))


def locations_sqlite(conn, now):
    has_assignments = conn.execute("SELECT 1 FROM sqlite_master WHERE name='identity_address_assignments'").fetchone()
    confirmed_change = """OR EXISTS (
        SELECT 1 FROM identity_address_assignments a
        WHERE a.uid=b.uid AND a.origin=b.origin AND a.state='confirmed' AND a.candidate_boot<=b.boot
    )""" if has_assignments else ""
    rows = conn.execute(f'''SELECT b.origin,c.node_name,c.catalog_json,b.uid,b.conflict,
        p.latitude,p.longitude,p.captured_at,p.catalog_tag,g.catalog_json,p.origin
        FROM identity_bindings b
        LEFT JOIN node_catalog c ON c.origin_id=b.origin
        LEFT JOIN node_locations p ON p.device_uid=b.uid AND (p.origin=b.origin {confirmed_change})
        LEFT JOIN identity_catalogs g ON g.uid=p.device_uid AND g.tag=p.catalog_tag AND g.origin=p.origin
        WHERE b.origin BETWEEN 1 AND 254 AND (c.origin_id IS NOT NULL OR p.device_uid IS NOT NULL)
        ORDER BY b.origin''').fetchall()
    items = []
    for origin, name, raw, uid, conflict, latitude, longitude, captured_at, tag, gps_raw, gps_origin in rows:
        catalog = json.loads(raw) if raw else {}
        gps_catalog = json.loads(gps_raw) if gps_raw else {}
        gps_location = gps_catalog.get('location') or {}
        gps_attributable = gps_origin == origin or (gps_catalog.get('device_uid') == uid and gps_location.get('source') == 'modbus')
        position = None
        if captured_at is not None and gps_attributable:
            position = dict(latitude=latitude, longitude=longitude, captured_at=captured_at, catalog_tag=tag)
        if catalog.get('device_uid') == uid:
            result = present_verified_location(catalog.get('location'), position, now, conflict=conflict)
        else:
            name = gps_catalog.get('node_name') or ''
            result = present_verified_location(None, position, now, conflict=conflict or bool(raw),
                                               gps_location=gps_location)
        items.append(dict(node_id=origin, device_uid=uid, name=name, **result))
    return dict(checked_at=now, nodes=items)
