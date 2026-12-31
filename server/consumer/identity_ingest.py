"""Catálogos y muestras vinculados a equipo, sesión y despliegue."""
import json
import hashlib
import math
import struct
import re
import sys
from pathlib import Path

try:
    import node_locations
    import modbus_command
except ModuleNotFoundError as error:
    if error.name not in ('node_locations', 'modbus_command'):
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'gateway/pi-service'))
    import node_locations
    import modbus_command

UID=re.compile(r'^[0-9a-f]{12}$')
TAG=re.compile(r'^[0-9a-f]{16}$')
OPERATION_ID = re.compile(r'^[0-9a-f]{32}$')
DIGEST = re.compile(r'^[0-9a-f]{64}$')
ASSIGNMENT_CATALOG_FIELDS = ('schema_version', 'deployment_id', 'node_id',
                             'device_uid', 'boot_id', 'catalog_tag', 'name',
                             'reads', 'writes', 'location', 'fw_version')
REPLACEMENT_RESOLUTION = 'usb_configuration_replacement'


def valid_uid(value):
    return isinstance(value,str) and UID.fullmatch(value) and value!='000000000000'


def scoped(db,deployment,include_locations=False):
    if not valid_uid(deployment): raise ValueError('Despliegue inválido')
    conn=db.conn()
    with conn.cursor() as cur:
        statement = 'SELECT public.ensure_modulinkr_assignments(%s)' if include_locations else 'SELECT public.ensure_modulinkr_deployment(%s)'
        cur.execute(statement,(deployment,))
        scope=cur.fetchone()[0]
        cur.execute("SELECT set_config('search_path',%s,false)",(scope,))
    return conn


def incident(cur,kind,origin,detail):
    cur.execute('INSERT INTO identity_incidents(kind,origin,detail) VALUES(%s,%s,%s) ON CONFLICT(kind,origin) DO UPDATE SET detail=EXCLUDED.detail',
                (kind,origin,detail))


def catalog_rejection(cur, key, reason, **detail):
    cur.execute('''INSERT INTO identity_catalog_rejections(origin,device_uid,boot_id,catalog_tag,reason,detail)
        VALUES(%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT(origin,device_uid,boot_id,catalog_tag,reason)
        DO UPDATE SET detail=EXCLUDED.detail,last_seen=now(),
                      occurrences=identity_catalog_rejections.occurrences+1''',
        (*key, reason, json.dumps(detail)))


def discard_catalog_assembly(cur, key):
    cur.execute('''DELETE FROM identity_catalog_assembly_parts
        WHERE origin=%s AND device_uid=%s AND boot_id=%s AND catalog_tag=%s''', key)


def assemble_catalog(cur, key, payload, stats):
    index, total = payload.get('frag_idx'), payload.get('frag_total')
    if type(index) is not int or type(total) is not int or not 0 <= index < total <= 13:
        raise ValueError('invalid_catalog_fragment_index')
    fragment = payload['catalog_fragment']
    if not isinstance(fragment, str):
        raise ValueError('invalid_catalog_fragment_type')
    try:
        data = bytes.fromhex(fragment)
    except ValueError as error:
        raise ValueError('invalid_catalog_fragment_hex') from error
    if not 1 <= len(data) <= 160:
        raise ValueError('invalid_catalog_fragment_size')

    cur.execute('''SELECT device_uid,boot_id,catalog_tag,count(*)
        FROM identity_catalog_assembly_parts WHERE origin=%s
        GROUP BY device_uid,boot_id,catalog_tag
        HAVING min(received_at) <= now() - interval '1800 seconds'
        ''', (key[0],))
    for uid, boot, tag, count in cur.fetchall():
        expired_key = key[0], uid, boot, tag
        catalog_rejection(cur, expired_key, 'catalog_assembly_expired', part_count=count)
        discard_catalog_assembly(cur, expired_key)

    cur.execute('''SELECT idx,total,data
        FROM identity_catalog_assembly_parts
        WHERE origin=%s AND device_uid=%s AND boot_id=%s AND catalog_tag=%s ORDER BY idx''', key)
    rows = cur.fetchall()

    incompatible = next((part for part in rows if part[1] != total or
                         (part[0] == index and bytes(part[2]) != data)), None)
    if incompatible:
        previous_index, previous_total, previous_data = incompatible
        catalog_rejection(cur, key, 'catalog_fragment_conflict', index=index, total=total,
                          fragment_sha256=hashlib.sha256(data).hexdigest(), previous_index=previous_index,
                          previous_total=previous_total, previous_sha256=hashlib.sha256(previous_data).hexdigest())
        discard_catalog_assembly(cur, key)
        rows = []
        stats['reg_bad'] += 1

    parts = {part_index: bytes(part) for part_index, _, part in rows}
    if index not in parts:
        cur.execute('''INSERT INTO identity_catalog_assembly_parts(origin,device_uid,boot_id,catalog_tag,idx,total,data)
            VALUES(%s,%s,%s,%s,%s,%s,%s)''', (*key, index, total, data))
        parts[index] = data
    if sum(map(len, parts.values())) > 2048:
        discard_catalog_assembly(cur, key)
        raise ValueError('catalog_assembly_too_large')
    if len(parts) < total:
        return None

    # El catálogo validado y la eliminación de la ronda se guardan juntos.
    discard_catalog_assembly(cur, key)
    return b''.join(parts[index] for index in range(total))


def parse_binary_catalog(blob, payload):
    has_location = blob[-2:] == b'L\x01'
    blob, location = node_locations.split_catalog_location(blob)
    offset=0
    def string():
        nonlocal offset
        if offset>=len(blob): raise ValueError('Catálogo truncado')
        size=blob[offset]; offset+=1
        end=offset+size
        if end>len(blob): raise ValueError('Catálogo truncado')
        value=blob[offset:end].decode('utf-8'); offset=end; return value
    firmware,name=string(),string()
    def entries():
        nonlocal offset
        if offset >= len(blob): raise ValueError('catalog_truncated')
        count=blob[offset]; offset+=1
        return [dict(id=string(),name=string(),unit=string()) for _ in range(count)]
    reads, writes = entries(), entries()
    tail = modbus_command.catalog_tail(blob, offset, writes, reads)
    schemas = tail['schemas']
    if (not schemas or any(not part or len(part.split('.')) != 2 or
            not all(number.isdigit() for number in part.split('.')) for part in schemas.split(',')) or
            tail['catalog_node'] != payload['node_id'] or any('slave_id' not in reading for reading in reads)):
        raise ValueError('catalog_identity_invalid')
    if schemas in ('3.7', '3.8') and not has_location:
        raise ValueError('location_catalog_missing')
    return dict(payload,reads=reads,writes=writes,name=name,fw_version=firmware,location=location,**tail)


def catalog_definition(stored):
    return stored if isinstance(stored,dict) else json.loads(stored)


def same_catalog_read(previous, reading):
    if previous.keys() != reading.keys():
        return False
    for field, value in reading.items():
        stored = previous[field]
        if field in ('scale', 'offset'):
            # JSONB puede devolver el mismo número en notación entera.
            if type(stored) not in (int, float) or type(value) not in (int, float):
                return False
            try:
                stored, value = float(stored), float(value)
            except OverflowError:
                return False
            if not math.isfinite(value):
                return False
        if stored != value:
            return False
    return True


def catalog_channels(cur, origin, reads, active, provisional=()):
    reusable = {}
    if active:
        previous_ids, previous_definition = active[1:]
        reusable = {reading['id']: (channel_id, reading) for channel_id, reading in
                    zip(previous_ids, catalog_definition(previous_definition)['reads'])}
    channel_ids = []
    for position, reading in enumerate(reads):
        previous = reusable.get(reading['id'])
        if previous and same_catalog_read(previous[1], reading):
            channel_ids.append(previous[0])
            continue
        if provisional:
            channel_ids.append(provisional[position])
            continue
        cur.execute('''INSERT INTO channels(node_id,read_id,name,unit,position,active_to)
                     VALUES(%s,%s,%s,%s,%s,now()) RETURNING channel_id''',
                    (origin,reading['id'],reading['name'],reading.get('unit'),position))
        channel_ids.append(cur.fetchone()[0])
    return channel_ids


def valid_catalog_writes(writes, reads):
    if not isinstance(writes, list) or len(writes) > 16:
        return False
    names = {(reading['device'], reading['id']) for reading in reads if type(reading.get('device')) is int}
    for action in writes:
        if not isinstance(action, dict) or not isinstance(action.get('id'), str) or not action['id']:
            return False
        device = action.get('device')
        if device is None:
            continue
        if type(device) is not int or not 0 <= device <= 3 or (device, action['id']) in names:
            return False
        names.add((device, action['id']))
    return True


def catalog_validation_error(payload):
    reads, name = payload.get('reads'), payload.get('name')
    if (not isinstance(reads, list) or len(reads) > 8 or
            (name is not None and not isinstance(name, str)) or
            any(not isinstance(reading, dict) or
                not all(isinstance(reading.get(field), str) and reading[field] for field in ('id', 'name')) or
                (reading.get('unit') is not None and not isinstance(reading['unit'], str))
                for reading in reads) or len({reading['id'] for reading in reads}) != len(reads)):
        return 'invalid_catalog_readings'
    if not valid_catalog_writes(payload.get('writes', []), reads):
        return 'invalid_catalog_writes'
    try:
        node_locations.validate_location(payload.get('location'), reads)
    except ValueError:
        return 'invalid_catalog_location'
    return None


def active_catalog(cur, uid, origin):
    cur.execute('''SELECT c.tag,c.channel_ids,c.catalog_json FROM node_location_configs a
        JOIN identity_catalogs c ON c.device_uid=a.device_uid AND c.tag=a.catalog_tag AND c.origin=a.origin
        WHERE a.device_uid=%s AND a.origin=%s''', (uid, origin))
    return cur.fetchone()


def assignment_history(cur, uid):
    cur.execute('''SELECT origin,boot_id FROM identity_assignment_changes
        WHERE device_uid=%s ORDER BY boot_id DESC LIMIT 1''', (uid,))
    return cur.fetchone()


def inactive_device(cur, uid):
    cur.execute('''SELECT NOT active FROM modulinkr_configuration.node_activation_changes
        WHERE deployment_id=substring(current_schema() FROM 4) AND device_uid=%s
        ORDER BY changed_at DESC,change_id DESC LIMIT 1''', (uid,))
    row = cur.fetchone()
    return bool(row and row[0])


def materialize_catalog(cur, origin, uid, tag, channel_count, stats):
    cur.execute('''SELECT quarantine_id,seq,extract(epoch from ts)::bigint,v,source,boot_id,read_statuses,received_at::text
        FROM quarantine WHERE origin=%s AND device_uid=%s AND catalog_tag=%s
        AND reason IN ('no_channels','identity_conflict','assignment_destination_occupied')
        AND CASE WHEN jsonb_typeof(v)='array' THEN jsonb_array_length(v)=%s ELSE false END
        ORDER BY received_at,quarantine_id''', (origin, uid, tag, channel_count))
    pending = cur.fetchall()
    for qid, seq, ts, values, source, boot, statuses, received_at in pending:
        sample = dict(origin=origin, device_uid=uid, catalog_tag=tag,
                      boot_id=boot, seq=seq, ts=ts, v=values, st=statuses)
        if store(cur, sample, source, stats, received_at=received_at):
            cur.execute('DELETE FROM quarantine WHERE quarantine_id=%s', (qid,))
            stats['materialized'] += 1


def register(db,origin,payload,stats,*,historical=False):
    if historical:
        # Los archivos retenidos conservan el catálogo, nunca la autoridad de un aviso de sustitución.
        payload = {key: value for key, value in payload.items() if key not in ('identity_resolution', 'replaces_uid')}
    uid,tag=payload.get('device_uid'),payload.get('catalog_tag')
    boot, node_id = payload.get('boot_id'), payload.get('node_id')
    if (type(origin) is not int or not 1 <= origin <= 254 or
            'operation_id' in payload or 'previous_origin' in payload or 'replaces_uid' in payload or
            payload.get('identity_resolution') == REPLACEMENT_RESOLUTION or
            not valid_uid(uid) or not isinstance(tag,str) or not TAG.fullmatch(tag) or
            type(node_id) is not int or node_id != origin or
            (boot is not None and (type(boot) is not int or not 0 < boot <= 0xffffffff))):
        stats['reg_bad']+=1; return
    fragmented = 'catalog_fragment' in payload
    if (fragmented and boot is None) or (not fragmented and catalog_validation_error(payload)):
        stats['reg_bad'] += 1
        return

    conn=scoped(db,payload['deployment_id'],include_locations=True)
    with conn.cursor() as cur:
        key = origin, uid, boot or 0, tag
        digest = None
        if fragmented:
            try:
                blob = assemble_catalog(cur, key, payload, stats)
            except ValueError as error:
                catalog_rejection(cur, key, str(error))
                conn.commit(); stats['reg_bad'] += 1; return
            if blob is None:
                conn.commit(); return
            digest = hashlib.sha256(blob).hexdigest()
            if digest[:16] != tag:
                catalog_rejection(cur, key, 'catalog_hash_mismatch', sha256=digest)
                conn.commit(); stats['reg_bad'] += 1; return
            try:
                payload = parse_binary_catalog(blob, payload)
            except (ValueError, IndexError, struct.error):
                catalog_rejection(cur, key, 'invalid_catalog_descriptor', sha256=digest)
                conn.commit(); stats['reg_bad'] += 1; return
            invalid = catalog_validation_error(payload)
            if invalid:
                catalog_rejection(cur, key, invalid, sha256=digest)
                conn.commit(); stats['reg_bad'] += 1; return

        reads = payload['reads']
        cur.execute('SELECT node_id FROM nodes WHERE device_uid=%s ORDER BY node_id', (uid,))
        assigned_origins = [row[0] for row in cur.fetchall()]
        last_assignment = assignment_history(cur, uid)
        # Los anuncios retenidos de una baja pueden completar capturas antiguas,
        # pero solo una reactivación administrativa vuelve a asignar el equipo.
        historical = historical or inactive_device(cur, uid)
        archive_topic = historical
        if any(assigned != origin for assigned in assigned_origins) or (
                last_assignment and (last_assignment[0] != origin or (boot or 0) < last_assignment[1])):
            historical = True
        cur.execute('SELECT device_uid FROM nodes WHERE node_id=%s FOR UPDATE',(origin,))
        previous=cur.fetchone()
        resolution = not fragmented and previous and previous[0] == uid and payload.get('identity_resolution')
        if not archive_topic and previous and previous[0] and previous[0] != uid and not resolution:
            cur.execute('''SELECT 1 FROM identity_node_replacements
                WHERE origin=%s AND retired_uid=%s LIMIT 1''', (origin, uid))
            retired_replacement = cur.fetchone() is not None
            retired_assignment = False
            if not retired_replacement and historical and not fragmented and last_assignment and last_assignment[0] != origin:
                cur.execute('''SELECT 1 FROM identity_assignment_changes
                    WHERE device_uid=%s AND previous_origin=%s LIMIT 1''', (uid, origin))
                retired_assignment = cur.fetchone() is not None
            if retired_replacement:
                historical = True
            elif not historical or (not fragmented and not retired_assignment):
                incident(cur,'node_conflict',origin,'Otro equipo está anunciando el mismo identificador.')
                conn.commit(); stats['reg_bad']+=1; return
        active = None
        if len(assigned_origins) == 1:
            active = active_catalog(cur, uid, assigned_origins[0])
        active_boot = catalog_definition(active[2]).get('boot_id') if active else None
        cur.execute("SELECT 1 FROM identity_incidents WHERE origin=%s AND kind='node_conflict'", (origin,))
        disputed = bool(cur.fetchone())
        activate = not historical and (not disputed or resolution) and (
            active_boot is None or
            (boot is not None and (boot > active_boot or (boot == active_boot and tag == active[0]))))

        cur.execute('SELECT channel_ids,catalog_json,origin FROM identity_catalogs WHERE device_uid=%s AND tag=%s',(uid,tag))
        known=cur.fetchone()
        if known:
            existing=catalog_definition(known[1])
            stored_reads = existing.get('reads') or []
            if (known[2]!=origin or len(stored_reads) != len(reads) or
                    any(not same_catalog_read(old, new) for old, new in zip(stored_reads, reads)) or
                    existing.get('location')!=payload.get('location')):
                catalog_rejection(cur, key, 'catalog_definition_conflict', sha256=digest)
                incident(cur, 'catalog_conflict', origin, 'La huella del catálogo anuncia dos definiciones.')
                conn.commit(); stats['reg_bad']+=1; return
            # El primer anuncio del Gateway puede haber llegado sin los nombres de los dispositivos.
            # Solo se completa el mismo catálogo verificado. Nunca se reescriben nombres existentes.
            raw = payload.get('raw_modbus')
            if (not disputed and 'raw_modbus' not in existing and isinstance(raw, dict) and
                    isinstance(raw.get('devices'), list) and 1 <= len(raw['devices']) <= 4 and
                    all(isinstance(item, dict) and type(item.get('slave_id')) is int and
                        1 <= item['slave_id'] <= 247 and isinstance(item.get('name'), str) for item in raw['devices'])):
                cur.execute("UPDATE identity_catalogs SET catalog_json=catalog_json || %s::jsonb "
                            "WHERE device_uid=%s AND tag=%s AND NOT (catalog_json ? 'raw_modbus')",
                            (json.dumps({'raw_modbus': raw}), uid, tag))
            channel_ids = known[0]
        else:
            cur.execute('INSERT INTO nodes(node_id,name) VALUES(%s,%s) ON CONFLICT(node_id) DO NOTHING',
                        (origin,f'Nodo {origin}'))
            channel_ids = catalog_channels(cur,origin,reads,active)
            cur.execute('INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json) VALUES(%s,%s,%s,%s,%s::jsonb)',
                        (uid,tag,origin,channel_ids,json.dumps(payload)))
            stats['reg_synced']+=1

        if activate:
            if resolution:
                cur.execute("DELETE FROM identity_incidents WHERE origin=%s AND kind IN ('node_conflict','catalog_conflict')",(origin,))
            cur.execute('UPDATE nodes SET name=%s,device_uid=%s WHERE node_id=%s',
                        (payload.get('name') or f'Nodo {origin}',uid,origin))
            if not active or tag != active[0]:
                # Se liberan las posiciones antes de reordenar los canales conservados.
                cur.execute('UPDATE channels SET active_to=now() WHERE node_id=%s AND active_to IS NULL',(origin,))
                for position, channel_id in enumerate(channel_ids):
                    cur.execute('UPDATE channels SET active_to=NULL,position=%s WHERE channel_id=%s',
                                (position,channel_id))
                cur.execute('''INSERT INTO node_location_configs(device_uid,origin,catalog_tag,location) VALUES(%s,%s,%s,%s::jsonb)
                    ON CONFLICT(device_uid) DO UPDATE SET origin=EXCLUDED.origin,catalog_tag=EXCLUDED.catalog_tag,location=EXCLUDED.location''',
                    (uid,origin,tag,json.dumps(payload.get('location'))))
            if known and boot is not None and existing.get('boot_id') != boot:
                cur.execute("UPDATE identity_catalogs SET catalog_json=catalog_json || %s::jsonb WHERE device_uid=%s AND tag=%s",
                            (json.dumps({'boot_id':boot}),uid,tag))

        if (known or disputed) and not (activate and resolution):
            if known and not disputed and (historical or activate):
                # La restauración puede haber incorporado el catálogo antes de recibir su anuncio.
                materialize_catalog(cur, origin, uid, tag, len(channel_ids), stats)
            stats['reg_ok']+=1; conn.commit(); return
        materialize_catalog(cur, origin, uid, tag, len(channel_ids), stats)
        stats['reg_ok']+=1
    conn.commit()


def known_operation_catalog(cur, origin, uid, tag, catalog, conflict):
    cur.execute('SELECT channel_ids,catalog_json,origin FROM identity_catalogs WHERE device_uid=%s AND tag=%s',
                (uid, tag))
    known = cur.fetchone()
    if known is None:
        return None
    definition = catalog_definition(known[1])
    reads = definition.get('reads', [])
    if (known[2] != origin or len(reads) != len(catalog['reads']) or
            any(not same_catalog_read(current, announced) for current, announced in zip(reads, catalog['reads'])) or
            definition.get('writes', []) != catalog['writes'] or definition.get('location') != catalog['location']):
        raise ValueError(conflict)
    return known[0], definition


def materialize_confirmed_replacement(cur, origin, uid, tag, stats):
    # La copia puede conservar muestras en cuarentena aunque el catálogo ya esté acreditado.
    cur.execute('''SELECT channel_ids FROM identity_catalogs WHERE origin=%s AND device_uid=%s AND tag=%s
        AND NOT EXISTS (SELECT 1 FROM identity_incidents WHERE origin=%s AND kind='node_conflict')''',
                (origin, uid, tag, origin))
    stored = cur.fetchone()
    if stored:
        materialize_catalog(cur, origin, uid, tag, len(stored[0]), stats)


def apply_replacement_catalog(db, operation_id, payload, digest, stats):
    required = set(ASSIGNMENT_CATALOG_FIELDS) | {'operation_id', 'identity_resolution', 'replaces_uid'}
    uid, retired, deployment = (payload.get(key) for key in ('device_uid', 'replaces_uid', 'deployment_id'))
    origin, boot, tag = (payload.get(key) for key in ('node_id', 'boot_id', 'catalog_tag'))
    if (set(payload) != required or payload.get('operation_id') != operation_id or
            not isinstance(operation_id, str) or not OPERATION_ID.fullmatch(operation_id) or
            not isinstance(digest, str) or not DIGEST.fullmatch(digest) or
            not valid_uid(uid) or not valid_uid(retired) or retired == uid or not valid_uid(deployment) or
            payload['schema_version'] != '4.0' or payload['identity_resolution'] != REPLACEMENT_RESOLUTION or
            type(origin) is not int or not 1 <= origin <= 254 or
            type(boot) is not int or not 0 < boot <= 0xffffffff or
            not isinstance(tag, str) or not TAG.fullmatch(tag) or
            not isinstance(payload['fw_version'], str) or not payload['fw_version'] or
            not isinstance(payload['name'], str) or catalog_validation_error(payload)):
        stats['reg_bad'] += 1
        return False
    catalog = {field: payload[field] for field in ASSIGNMENT_CATALOG_FIELDS}
    try:
        catalog_json = json.dumps(catalog, allow_nan=False)
    except ValueError:
        stats['reg_bad'] += 1
        return False

    conn = scoped(db, deployment, include_locations=True)
    with conn.cursor() as cur:
        def reject(reason):
            catalog_rejection(cur, (origin, uid, boot, tag), reason, operation_id=operation_id)
            conn.commit()
            stats['reg_bad'] += 1
            return False

        cur.execute('SELECT catalog_digest FROM identity_node_replacements WHERE operation_id=%s', (operation_id,))
        replay = cur.fetchone()
        if replay:
            if replay[0] != digest:
                return reject('replacement_operation_conflict')
            materialize_confirmed_replacement(cur, origin, uid, tag, stats)
            conn.commit()
            stats['reg_ok'] += 1
            return True

        if inactive_device(cur, uid):
            return reject('replacement_device_inactive')
        cur.execute('''SELECT node_id,device_uid FROM nodes WHERE node_id=%s OR device_uid=%s
            ORDER BY node_id FOR UPDATE''', (origin, uid))
        bindings = dict(cur.fetchall())
        try:
            known = known_operation_catalog(cur, origin, uid, tag, catalog, 'replacement_catalog_conflict')
        except ValueError as error:
            return reject(str(error))

        cur.execute('''SELECT replacement_id,operation_id FROM identity_node_replacements
            WHERE origin=%s AND retired_uid=%s AND replacement_uid=%s ORDER BY replacement_id''',
            (origin, retired, uid))
        pair = cur.fetchall()
        legacy = [number for number, operation in pair if operation is None]
        if legacy:
            # El catálogo anterior debe vincular la misma transición y acreditar el contenido anunciado.
            definition = known[1] if known else {}
            exact = bool(known) and all(definition.get(field) == catalog[field] for field in ASSIGNMENT_CATALOG_FIELDS
                                       if field != 'reads')
            if len(pair) != 1 or not exact:
                return reject('replacement_legacy_cutoff_unconfirmed')
            linked = definition.get('replaces_uid') == retired and definition.get('identity_resolution')
            if not linked:
                # El catálogo archivado carece del aviso antiguo. La activación anterior deja el puntero por UID.
                active = active_catalog(cur, uid, origin)
                cur.execute('''SELECT replacement_id FROM identity_node_replacements WHERE origin=%s AND replacement_uid=%s
                    ORDER BY cutoff_at DESC,replacement_id DESC LIMIT 1''', (origin, uid))
                latest = cur.fetchone()
                if not active or active[0] != tag or not latest or latest[0] != legacy[0]:
                    return reject('replacement_legacy_cutoff_unconfirmed')
            cur.execute('''UPDATE identity_node_replacements SET operation_id=%s,catalog_digest=%s
                WHERE replacement_id=%s AND operation_id IS NULL''', (operation_id, digest, legacy[0]))
            materialize_confirmed_replacement(cur, origin, uid, tag, stats)
            conn.commit()
            stats['reg_ok'] += 1
            return True

        if bindings.get(origin) != retired:
            return reject('replacement_previous_uid_mismatch')
        if uid in bindings.values():
            return reject('replacement_destination_uid_assigned')
        last_assignment = assignment_history(cur, uid)
        if last_assignment and (last_assignment[0] != origin or boot < last_assignment[1]):
            return reject('replacement_assignment_conflict')

        channel_ids = known[0] if known else catalog_channels(cur, origin, catalog['reads'], None)
        if not known:
            cur.execute('''INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
                VALUES(%s,%s,%s,%s,%s::jsonb)''', (uid, tag, origin, channel_ids, catalog_json))
        cur.execute('''INSERT INTO identity_node_replacements
            (origin,retired_uid,replacement_uid,operation_id,catalog_digest) VALUES(%s,%s,%s,%s,%s)''',
            (origin, retired, uid, operation_id, digest))
        cur.execute('UPDATE channels SET active_to=now() WHERE node_id=%s AND active_to IS NULL', (origin,))
        for position, channel_id in enumerate(channel_ids):
            cur.execute('UPDATE channels SET active_to=NULL,position=%s WHERE channel_id=%s', (position, channel_id))
        cur.execute('UPDATE nodes SET name=%s,device_uid=%s WHERE node_id=%s',
                    (catalog['name'] or f'Nodo {origin}', uid, origin))
        cur.execute('''INSERT INTO node_location_configs(device_uid,origin,catalog_tag,location)
            VALUES(%s,%s,%s,%s::jsonb) ON CONFLICT(device_uid) DO UPDATE SET
            origin=EXCLUDED.origin,catalog_tag=EXCLUDED.catalog_tag,location=EXCLUDED.location''',
            (uid, origin, tag, json.dumps(catalog['location'])))
        cur.execute("DELETE FROM identity_incidents WHERE origin=%s AND kind IN ('node_conflict','catalog_conflict')",
                    (origin,))
        materialize_catalog(cur, origin, uid, tag, len(channel_ids), stats)
    conn.commit()
    stats['reg_ok'] += 1
    if not known:
        stats['reg_synced'] += 1
    return True


def apply_assignment(db, topic_uid, payload, stats):
    required = set(ASSIGNMENT_CATALOG_FIELDS) | {'operation_id', 'previous_origin'}
    operation = payload.get('operation_id')
    previous, origin, boot, tag = (payload.get(field) for field in
                                   ('previous_origin', 'node_id', 'boot_id', 'catalog_tag'))
    uid, deployment = payload.get('device_uid'), payload.get('deployment_id')
    if (set(payload) != required or not valid_uid(uid) or uid != topic_uid or not valid_uid(deployment) or
            payload['schema_version'] != '4.0' or not isinstance(operation, str) or not OPERATION_ID.fullmatch(operation) or
            type(previous) is not int or type(origin) is not int or not 1 <= previous <= 254 or
            not 1 <= origin <= 254 or origin == previous or type(boot) is not int or not 0 < boot <= 0xffffffff or
            not isinstance(tag, str) or not TAG.fullmatch(tag) or
            not isinstance(payload['fw_version'], str) or not payload['fw_version'] or
            not isinstance(payload['name'], str) or catalog_validation_error(payload)):
        stats['reg_bad'] += 1
        return False
    try:
        serialized = json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                ensure_ascii=False, allow_nan=False).encode('utf-8')
    except ValueError:
        stats['reg_bad'] += 1
        return False
    digest = hashlib.sha256(serialized).hexdigest()
    catalog = {field: payload[field] for field in ASSIGNMENT_CATALOG_FIELDS}
    conn = scoped(db, deployment, include_locations=True)
    with conn.cursor() as cur:
        key = origin, uid, boot, tag

        def reject(reason):
            catalog_rejection(cur, key, reason, operation_id=operation, previous_origin=previous)
            conn.commit()
            stats['reg_bad'] += 1
            return False

        cur.execute('SELECT payload_digest FROM identity_assignment_changes WHERE operation_id=%s', (operation,))
        replay = cur.fetchone()
        if replay:
            if replay[0] != digest:
                return reject('assignment_operation_conflict')
            conn.commit()
            stats['reg_ok'] += 1
            return True

        if inactive_device(cur, uid):
            return reject('assignment_device_inactive')
        last = assignment_history(cur, uid)
        if last and boot <= last[1]:
            return reject('assignment_stale_boot')
        cur.execute('''SELECT node_id,device_uid FROM nodes
            WHERE node_id IN (%s,%s) OR device_uid=%s ORDER BY node_id FOR UPDATE''', (previous, origin, uid))
        bindings = dict(cur.fetchall())
        if [number for number, assigned in bindings.items() if assigned == uid] != [previous]:
            return reject('assignment_previous_origin_mismatch')
        if bindings.get(origin) is not None:
            return reject('assignment_destination_occupied')
        active = active_catalog(cur, uid, previous)
        if active is None:
            return reject('assignment_previous_catalog_missing')
        previous_boot = catalog_definition(active[2]).get('boot_id')
        if type(previous_boot) is int and boot <= previous_boot:
            return reject('assignment_stale_boot')
        try:
            known = known_operation_catalog(cur, origin, uid, tag, catalog, 'assignment_catalog_conflict')
        except ValueError as error:
            return reject(str(error))

        cur.execute('INSERT INTO nodes(node_id,name) VALUES(%s,%s) ON CONFLICT(node_id) DO NOTHING',
                    (origin, catalog['name'] or f'Nodo {origin}'))
        provisional = known[0] if known else ()
        channels = catalog_channels(cur, origin, catalog['reads'], active, provisional)
        # Una captura provisional conserva su identidad al enlazar sus valores al canal anterior.
        for old_channel, channel in zip(provisional, channels):
            if old_channel != channel:
                cur.execute('''UPDATE sample_values v SET channel_id=%s FROM samples s
                    WHERE v.sample_id=s.sample_id AND s.origin=%s AND s.device_uid=%s
                      AND s.catalog_tag=%s AND v.channel_id=%s''',
                    (channel, origin, uid, tag, old_channel))
        cur.execute('''INSERT INTO identity_catalogs(device_uid,tag,origin,channel_ids,catalog_json)
            VALUES(%s,%s,%s,%s::bigint[],%s::jsonb)
            ON CONFLICT(device_uid,tag) DO UPDATE SET channel_ids=EXCLUDED.channel_ids,catalog_json=EXCLUDED.catalog_json''',
            (uid, tag, origin, channels, json.dumps(catalog)))
        cur.execute('UPDATE channels SET active_to=now() WHERE node_id IN (%s,%s) AND active_to IS NULL',
                    (previous, origin))
        for position, channel in enumerate(channels):
            cur.execute('UPDATE channels SET node_id=%s,active_to=NULL,position=%s WHERE channel_id=%s',
                        (origin, position, channel))
        cur.execute('UPDATE nodes SET device_uid=NULL WHERE node_id=%s', (previous,))
        cur.execute('UPDATE nodes SET name=%s,device_uid=%s WHERE node_id=%s',
                    (catalog['name'] or f'Nodo {origin}', uid, origin))
        cur.execute('''INSERT INTO node_location_configs(device_uid,origin,catalog_tag,location)
            VALUES(%s,%s,%s,%s::jsonb) ON CONFLICT(device_uid) DO UPDATE SET
            origin=EXCLUDED.origin,catalog_tag=EXCLUDED.catalog_tag,location=EXCLUDED.location''',
            (uid, origin, tag, json.dumps(catalog['location'])))
        cur.execute('UPDATE node_locations SET origin=%s WHERE device_uid=%s AND origin=%s',
                    (origin, uid, previous))
        cur.execute('''INSERT INTO identity_assignment_changes
            (operation_id,device_uid,previous_origin,origin,boot_id,catalog_tag,payload_digest)
            VALUES(%s,%s,%s,%s,%s,%s,%s)''', (operation, uid, previous, origin, boot, tag, digest))
        materialize_catalog(cur, origin, uid, tag, len(channels), stats)
    conn.commit()
    stats['reg_ok'] += 1
    stats['reg_synced'] += 1
    return True


def _float32(value):
    if value is None:
        return None
    result = struct.unpack('!f', struct.pack('!f', value))[0]
    if result == 0 and value != 0:
        raise ValueError('real_underflow')
    return result


def compare_stored_sample(cur, key, tag, channels, values, statuses, stats, *, require_known_statuses=False):
    cur.execute('''SELECT s.catalog_tag,s.read_statuses,v.channel_id,v.value
        FROM samples s LEFT JOIN sample_values v ON v.sample_id=s.sample_id
        WHERE s.origin=%s AND s.device_uid=%s AND s.boot_id=%s
          AND s.ts=to_timestamp(%s) AND s.seq=%s''', key)
    previous = cur.fetchall()
    if not previous:
        return None
    stored = {channel: _float32(value) for _, _, channel, value in previous if channel is not None}
    expected = {channel: value for channel, value in zip(channels, values) if value is not None}
    # Las capturas anteriores conservan sus valores y no tienen estados demostrables.
    stored_statuses = previous[0][1]
    matches = (previous[0][0] == tag and stored == expected and
               (stored_statuses is None or stored_statuses == statuses))
    if not matches:
        incident(cur, 'sample_conflict', key[0], 'La misma identidad de muestra llegó con otro contenido.')
    stats['dup'] += 1
    return matches and (not require_known_statuses or stored_statuses is not None)


def store(cur,sample,source,stats,*,received_at=None):
    origin,uid,boot,tag=sample.get('origin'),sample.get('device_uid'),sample.get('boot_id'),sample.get('catalog_tag')
    ts,seq,values=sample.get('ts'),sample.get('seq'),sample.get('v')
    if (type(origin) is not int or not 1<=origin<=254 or not valid_uid(uid) or type(boot) is not int or not 0<boot<=0xFFFFFFFF or
        not isinstance(tag,str) or not TAG.fullmatch(tag) or type(ts) is not int or not 0<ts<=0xFFFFFFFF or type(seq) is not int or not 0<=seq<=65535 or
        not isinstance(values,list) or not 1<=len(values)<=8 or any(v is not None and (type(v) not in (int,float) or not -sys.float_info.max <= v <= sys.float_info.max) for v in values)):
        stats['msg_bad']+=1; return False
    reported_statuses = sample.get('st')
    if reported_statuses is None:
        statuses = [0] * len(values)
    elif (not isinstance(reported_statuses, list) or len(reported_statuses) != len(values) or
          any(type(status) is not int or not 0 <= status <= 255 for status in reported_statuses)):
        stats['msg_bad'] += 1
        return False
    else:
        statuses = reported_statuses
    try:
        database_values = [_float32(value) for value in values]
    except (OverflowError, ValueError, struct.error):
        stats['msg_bad'] += 1
        return False
    cur.execute('SELECT channel_ids,catalog_json FROM identity_catalogs WHERE device_uid=%s AND tag=%s AND origin=%s',(uid,tag,origin))
    catalog=cur.fetchone()
    cur.execute('''SELECT EXISTS(SELECT 1 FROM identity_incidents WHERE origin=%s AND kind='node_conflict'),
        EXISTS(SELECT 1 FROM nodes occupied JOIN nodes assigned ON assigned.device_uid=%s
            AND assigned.node_id<>occupied.node_id
            WHERE occupied.node_id=%s AND occupied.device_uid<>%s AND NOT EXISTS(
                SELECT 1 FROM identity_assignment_changes history
                WHERE history.device_uid=%s AND history.previous_origin=occupied.node_id AND history.boot_id>%s)),
        COALESCE((SELECT retired_uid=%s FROM identity_node_replacements
            WHERE origin=%s AND (retired_uid=%s OR replacement_uid=%s) AND cutoff_at<=to_timestamp(%s)
            ORDER BY cutoff_at DESC,replacement_id DESC LIMIT 1),false)
        OR COALESCE((SELECT NOT active FROM modulinkr_configuration.node_activation_changes
            WHERE deployment_id=substring(current_schema() FROM 4) AND device_uid=%s AND changed_at<=%s
            ORDER BY changed_at DESC,change_id DESC LIMIT 1),false)''',
        (origin, uid, origin, uid, uid, boot, uid, origin, uid, uid, ts, uid, ts))
    disputed, destination_occupied, retired = cur.fetchone()
    key = origin, uid, boot, ts, seq
    catalog_matches = catalog and len(catalog[0]) == len(values)
    if (disputed or destination_occupied or retired) and catalog_matches:
        previous = compare_stored_sample(cur, key, tag, catalog[0], database_values, statuses, stats,
                                         require_known_statuses=disputed or destination_occupied)
        if previous is not None:
            return previous
    if retired:
        stats['msg_bad'] += 1
        return False
    if disputed or destination_occupied or not catalog_matches:
        reason = ('length_mismatch' if catalog and not catalog_matches else
                  'identity_conflict' if disputed else
                  'assignment_destination_occupied' if destination_occupied else 'no_channels')
        fields = (origin, ts, seq, source, json.dumps(values), reason, uid, boot, tag,
                  json.dumps(reported_statuses))
        # El bloqueo transaccional del despliegue serializa la comprobación con el alta del catálogo.
        cur.execute('''INSERT INTO quarantine(origin,ts,seq,source,v,reason,device_uid,boot_id,catalog_tag,read_statuses,received_at)
            SELECT %s,to_timestamp(%s),%s,%s,%s::jsonb,%s,%s,%s,%s,%s::jsonb,COALESCE(%s::timestamptz,now())
            WHERE NOT EXISTS (SELECT 1 FROM quarantine
                WHERE origin=%s AND ts=to_timestamp(%s) AND seq=%s AND source=%s AND v=%s::jsonb
                AND reason=%s AND device_uid=%s AND boot_id=%s AND catalog_tag=%s
                AND COALESCE(read_statuses, 'null'::jsonb)=%s::jsonb)''', fields + (received_at,) + fields)
        stats['quarantined']+=1; return False
    cur.execute('''INSERT INTO samples(origin,ts,seq,source,device_uid,boot_id,catalog_tag,read_statuses,received_at)
                    VALUES(%s,to_timestamp(%s),%s,%s,%s,%s,%s,%s::jsonb,COALESCE(%s::timestamptz,now()))
                    ON CONFLICT(origin,device_uid,boot_id,ts,seq) DO NOTHING RETURNING sample_id''',
                (origin, ts, seq, source, uid, boot, tag, json.dumps(statuses), received_at))
    inserted = cur.fetchone()
    if not inserted:
        return bool(compare_stored_sample(cur, key, tag, catalog[0], database_values, statuses, stats))
    for channel,value in zip(catalog[0],database_values):
        if value is not None:
            cur.execute('INSERT INTO sample_values(sample_id,channel_id,value) VALUES(%s,%s,%s)',(inserted[0],channel,value))
    definition = catalog[1] if isinstance(catalog[1], dict) else json.loads(catalog[1])
    position = node_locations.sample_position(definition, values, statuses)
    if position:
        cur.execute('SELECT extract(epoch from now())')
        now = float(cur.fetchone()[0])
    if position and ts <= now:
        cur.execute('''INSERT INTO node_locations(device_uid,origin,latitude,longitude,captured_at,boot_id,seq,catalog_tag)
            SELECT %s,%s,%s,%s,%s,%s,%s,%s
            WHERE EXISTS(SELECT 1 FROM nodes WHERE node_id=%s AND device_uid=%s)
              AND NOT EXISTS(SELECT 1 FROM identity_assignment_changes WHERE device_uid=%s AND boot_id>%s)
            ON CONFLICT(device_uid) DO UPDATE SET
            origin=EXCLUDED.origin,latitude=EXCLUDED.latitude,longitude=EXCLUDED.longitude,captured_at=EXCLUDED.captured_at,
            boot_id=EXCLUDED.boot_id,seq=EXCLUDED.seq,catalog_tag=EXCLUDED.catalog_tag
            WHERE EXCLUDED.captured_at > node_locations.captured_at OR
            (EXCLUDED.captured_at = node_locations.captured_at AND EXCLUDED.boot_id = node_locations.boot_id
             AND mod(EXCLUDED.seq - node_locations.seq + 65536, 65536) BETWEEN 1 AND 32767)''',
            (uid, origin, position['latitude'], position['longitude'], ts, boot, seq, tag,
             origin, uid, uid, boot))
    stats['inserted']+=1
    return True


def telemetry(db, publisher, payload, stats) -> int:
    samples = payload.get('samples')
    if type(publisher) is not int or not 1 <= publisher <= 255 or not isinstance(samples, list):
        stats['msg_bad'] += 1
        return 0
    source = 'lora' if publisher == 255 else 'nbiot'
    receipt_enabled = source == 'nbiot' and 0 < len(samples) <= 16
    stored_mask = 0
    conn = scoped(db, payload['deployment_id'], include_locations=True)
    with conn.cursor() as cur:
        for index, sample in enumerate(samples):
            if not isinstance(sample, dict):
                stats['msg_bad'] += 1
                continue
            stored = store(cur, sample, source, stats)
            if stored and receipt_enabled:
                stored_mask |= 1 << index
    conn.commit()
    return stored_mask
