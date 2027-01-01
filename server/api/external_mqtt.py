"""Catálogo, medidas y órdenes de las integraciones MQTT del despliegue."""
from __future__ import annotations

import base64
from collections import Counter
import hashlib
from functools import cache
import json
import math
from pathlib import Path
import re
import secrets
import sys
import unicodedata
from urllib.parse import quote

from .history_labels import device_label

PORT = 8885
PREFIX = 'modulinkr/v1'
MAX_AGE = 120
MAX_COMMAND_TTL = 300
CLIENT = re.compile(r'ext_[0-9a-f]{24}')
KEY = re.compile(r'[0-9a-f]{32}')
REQUEST = re.compile(r'[A-Za-z0-9_-]{1,64}')
PUBLIC = ('key', 'direction', 'origin', 'device_uid', 'node_name', 'device', 'device_name', 'entry_id', 'name', 'unit')
BRIDGE = 'modulinkr_local_worker'
RESERVED = {BRIDGE, 'modulinkr', 'mosquitto'}
SHORT = re.compile(r'[a-z][a-z0-9_]{0,62}')
PATH = re.compile(r'[a-z0-9-]+/[A-Za-z0-9._~%-]+')
STREAMS = {'measurements': 'data', 'commands': 'set', 'results': 'result'}


def mqtt_slug(name, separator):
    plain = ''.join(c for c in unicodedata.normalize('NFKD', name or '') if not unicodedata.combining(c))
    return re.sub('[^a-z0-9]+', separator, plain.lower()).strip(separator)


def short_id(value):
    return (SHORT.fullmatch(value) is not None and value not in RESERVED and not CLIENT.fullmatch(value)
            and not value.startswith('mcp_'))


def available_id(name, occupied):
    base = mqtt_slug(name, '_') or 'cliente'
    if base[0].isdigit() or base == 'mcp' or base.startswith('mcp_'):
        base = 'cliente_' + base
    base = base[:48].rstrip('_')
    candidate = base
    suffix = 1
    # El intermediario comparte los usuarios entre despliegues. Se conservan las bajas.
    while not short_id(candidate) or occupied(candidate):
        suffix += 1
        candidate = f'{base}_{suffix}'
    return candidate


def assign_paths(points, reads, writes):
    names = {points[k]['origin']: points[k]['node_name'] for k in reads + writes}
    nodes = {}
    for origin, name in sorted(names.items()):
        node = mqtt_slug(name, '-')
        if not node or node == f'nodo-{origin}':
            node = f'nodo{origin}'
        if node in nodes.values():
            node = f'{node}-{origin}'
            while node in nodes.values():
                node += f'-{origin}'
        nodes[origin] = node
    counts = Counter((p['origin'], p['entry_id']) for p in points.values() if p['direction'] == 'write')
    paths = {}
    for key in reads + writes:
        point = points[key]
        origin, entry = point['origin'], point['entry_id']
        # La lectura puede contener caracteres reservados. Se escapan los bytes sin perder el ID.
        leaf = quote(entry, safe='')
        if point['direction'] == 'write' and counts[origin, entry] > 1:
            leaf += f"-d{point['device'] + 1}"
        paths[key] = f'{nodes[origin]}/{leaf}'
    for keys in (reads, writes):
        if len({paths[key] for key in keys}) != len(keys) or any(not PATH.fullmatch(paths[key]) for key in keys):
            raise ValueError('external_mqtt_path_invalid')
    return paths


def mqtt_topic(client_id, stream, key, paths):
    if KEY.fullmatch(key):
        if paths is None and CLIENT.fullmatch(client_id):
            return f'{PREFIX}/{client_id}/{stream}/{key}'
        if short_id(client_id) and isinstance(paths, dict) and PATH.fullmatch(paths.get(key, '')):
            return f'{client_id}/{STREAMS[stream]}/{paths[key]}'
    raise ValueError('external_mqtt_policy_invalid')


def client_routes(client_id, reads, writes, paths):
    topics, filters = {}, {}
    if reads:
        filters['data'] = f'{client_id}/data/#' if paths is not None else f'{PREFIX}/{client_id}/measurements/#'
    if writes:
        filters['result'] = f'{client_id}/result/#' if paths is not None else f'{PREFIX}/{client_id}/results/#'

    for key in reads:
        data = mqtt_topic(client_id, 'measurements', key, paths)
        topics[key] = {'data': data}
        if paths is not None:
            node, leaf = paths[key].split('/')
            topics[key].update(node_filter=f'{client_id}/data/{node}/#', variable_filter=f'{client_id}/data/+/{leaf}')
    for key in writes:
        topics[key] = {'set': mqtt_topic(client_id, 'commands', key, paths),
                       'result': mqtt_topic(client_id, 'results', key, paths)}
    return dict(topics=topics, filters=filters)


def compact(document):
    return json.dumps(document, sort_keys=True, separators=(',', ':'), allow_nan=False)


def password_hash(password):
    """Genera una entrada PBKDF2-SHA512 de Mosquitto sin exponer la contraseña en argv."""
    salt = secrets.token_bytes(12)
    rounds = 101000
    digest = hashlib.pbkdf2_hmac('sha512', password.encode('ascii'), salt, rounds)
    return '$7$' + str(rounds) + '$' + base64.b64encode(salt).decode() + '$' + base64.b64encode(digest).decode()


@cache
def command_codec():
    # La instalación parcial de la API puede preceder a la del consumidor.
    try:
        from consumer import modbus_command
    except ImportError:
        source = Path(__file__).resolve().parents[2] / 'gateway/service'
        if not (source / 'modbus_command.py').is_file():
            raise
        sys.path.insert(0, str(source))
        try:
            import modbus_command
        finally:
            sys.path.remove(str(source))
    return modbus_command


def writable(action):
    if not isinstance(action, dict):
        return False
    modbus_command = command_codec()
    ui = action.get('ui', {})
    if (action.get('enabled', True) is not True or not isinstance(ui, dict) or ui.get('advanced') or ui.get('confirm')
            or type(action.get('device')) is not int or not 0 <= action['device'] < 4
            or type(action.get('signature')) is not int or not 0 < action['signature'] <= 0xffffffff
            or action.get('function') not in modbus_command.FUNCTIONS.values()
            or type(action.get('count')) is not int or not 1 <= action['count'] <= 125
            or not isinstance(action.get('id'), str) or not re.fullmatch('[a-z0-9_]{2,8}', action['id'])):
        return False
    try:
        modbus_command.validate_ui(action, ui)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return False
    return True


def catalog_points(rows, *, readings_only=False, resolve_devices=False):
    points = {}
    for origin, uid, name, tag, channels, document in rows:
        names = {entry['device']: entry['device_name'] for entry in document.get('writes', [])
                 if type(entry.get('device')) is int and entry.get('device_name')}
        directions = ('read',) if readings_only else ('read', 'write')
        for direction in directions:
            for index, entry in enumerate(document.get(direction + 's', [])):
                if direction == 'write' and (not writable(entry) or document.get('write_capable', True) is not True):
                    continue
                if direction == 'read' and index >= len(channels):
                    continue
                # Un cambio físico o de catálogo invalida las concesiones anteriores.
                key = hashlib.sha256(compact([direction, uid, origin, tag, entry]).encode()).hexdigest()[:32]
                device = entry.get('device')
                if device is not None and (type(device) is not int or not 0 <= device <= 3):
                    continue
                device_name = (device_label(document, entry) if readings_only or resolve_devices
                               else entry.get('device_name') or names.get(device, ''))
                points[key] = dict(key=key, direction=direction, origin=origin, device_uid=uid,
                                   node_name=name, device=device, device_name=device_name,
                                   entry_id=entry['id'], name=entry.get('name') or entry['id'], unit=entry.get('unit') or '',
                                   catalog_tag=tag, definition=entry, position=index,
                                   channel_id=channels[index] if direction == 'read' else None)
    return points


def public_point(point):
    result = {key: point[key] for key in PUBLIC}
    if point['direction'] == 'write':
        action = point['definition']
        ui = action.get('ui', {})
        if action['function'] in ('write_single_coil', 'write_multiple_coils'):
            candidates = [True if action['count'] == 1 else [False] * action['count']]
        elif ui.get('kind') == 'select':
            candidates = [ui['options'][0]['value']]
        else:
            candidates = [ui.get('value'), 0, ui.get('min'), ui.get('max'), action.get('offset')]
            # Puede haber límites de la interfaz entre dos valores representables del registro.
            scale, offset = action.get('scale', 1), action.get('offset', 0)
            if type(scale) in (float, int) and scale and type(offset) in (float, int):
                for bound in ('min', 'max'):
                    if bound in ui:
                        raw = (ui[bound] - offset) / scale
                        if math.isfinite(raw):
                            candidates.extend(offset + scale * f(raw) for f in (math.ceil, math.floor))
        for value in candidates:
            if value is not None and check_command(point, dict(value=value, expires_at=1), 0) is None:
                result['example_value'] = value
                break
    return result


def catalog_rows(cur):
    cur.execute("SELECT to_regclass('node_location_configs') IS NOT NULL")
    if not cur.fetchone()[0]:
        return []
    cur.execute("""SELECT n.node_id,n.device_uid,n.name,c.tag,c.channel_ids,c.catalog_json
        FROM nodes n JOIN node_location_configs a ON a.origin=n.node_id AND a.device_uid=n.device_uid
        JOIN identity_catalogs c ON c.device_uid=n.device_uid AND c.tag=a.catalog_tag AND c.origin=n.node_id
        WHERE NOT EXISTS (SELECT 1 FROM identity_incidents i WHERE i.origin=n.node_id
            AND i.kind IN ('node_conflict','catalog_conflict')) ORDER BY n.node_id""")
    return cur.fetchall()


def catalog(database, deployment):
    with database.connection(deployment) as conn, conn.cursor() as cur:
        return catalog_points(catalog_rows(cur))


def samples(database, deployment, after):
    # La ingesta serializa cada despliegue. Una consulta independiente solo ve muestras confirmadas.
    with database.connection(deployment) as conn, conn.cursor() as cur:
        cur.execute("""WITH fresh AS (
            SELECT sample_id,device_uid,origin,catalog_tag,boot_id,seq,ts,received_at,read_statuses
            FROM samples WHERE sample_id > %s AND ts > now() - %s * interval '1 second'
            AND ts <= now() ORDER BY sample_id LIMIT 256)
            SELECT s.sample_id,s.device_uid,s.origin,s.catalog_tag,s.boot_id,s.seq,
                   extract(epoch FROM s.ts)::bigint,extract(epoch FROM s.received_at)::double precision,
                   s.read_statuses,ARRAY(SELECT v.channel_id FROM sample_values v WHERE v.sample_id=s.sample_id
                                         ORDER BY v.channel_id),
                   ARRAY(SELECT v.value FROM sample_values v WHERE v.sample_id=s.sample_id ORDER BY v.channel_id)
            FROM fresh s ORDER BY s.sample_id""", (after, MAX_AGE))
        return cur.fetchall()


def measurement(point, sample, now):
    number, uid, origin, tag, boot, seq, captured, received, statuses, channels, values = sample
    if ((point['device_uid'], point['origin'], point['catalog_tag']) != (uid, origin, tag)
            or not captured <= now < captured + MAX_AGE):
        return None
    status = statuses[point['position']] if isinstance(statuses, list) and point['position'] < len(statuses) else None
    value = dict(zip(channels, values)).get(point['channel_id'])
    quality = 'unknown' if type(status) is not int else 'error' if status & 15 else 'good'
    if value is None or not math.isfinite(value):
        quality = 'error'
    return dict(sample_id=number, point_key=point['key'], device_uid=uid, origin=origin, boot_id=boot, seq=seq,
                captured_at=captured, received_at=int(received), expires_at=captured + MAX_AGE,
                value=value if quality == 'good' else None, unit=point['unit'], quality=quality, status=status)


def unique_pairs(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('duplicate_field')
    return result


def decode_command(payload):
    if len(payload) > 2048:
        raise ValueError('payload_too_large')
    try:
        obj = json.loads(payload.decode('utf-8'), object_pairs_hook=unique_pairs)
        compact(obj)
    except (ValueError, RecursionError):
        raise ValueError('payload_invalid') from None
    if (not isinstance(obj, dict) or obj.keys() != {'request_id', 'expires_at', 'value'}
            or not isinstance(obj['request_id'], str) or not REQUEST.fullmatch(obj['request_id'])
            or type(obj['expires_at']) is not int):
        raise ValueError('payload_invalid')
    return obj


def gateway_command(command_id, client_id, point, value, expires_at):
    return dict(command_id=command_id, client_id=client_id, point_key=point['key'],
                origin=point['origin'], device_uid=point['device_uid'], catalog_tag=point['catalog_tag'],
                device=point['device'], action_id=point['entry_id'], signature=point['definition']['signature'],
                value=value, expires_at=expires_at)


def result_state(previous, state, *, verification_conflict=False):
    # Un acuse tardío no invalida una lectura. Solo lo hace el conflicto de esa muestra.
    if verification_conflict:
        if state != 'confirmed':
            return None
        if previous == 'verified':
            return 'confirmed'
    if (previous == state or (state == 'queued' and previous not in ('pending', 'claimed'))
            or (previous == 'verified' and state == 'confirmed')):
        return previous
    if (previous in ('claimed', 'queued') or previous == 'confirmed' and state == 'verified'
            or previous == 'uncertain' and state in ('confirmed', 'verified', 'error', 'rejected')):
        return state
    return None


def check_command(point, command, now):
    if not now < command['expires_at'] <= now + MAX_COMMAND_TTL:
        return 'expired' if command['expires_at'] <= now else 'rejected'
    if not point or point['direction'] != 'write' or not writable(point['definition']):
        return 'rejected'
    try:
        command_codec().encode_request(1, command['expires_at'], point['definition'], command['value'])
    except (ValueError, TypeError, KeyError, ArithmeticError):
        return 'rejected'
    return None
