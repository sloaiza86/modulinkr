"""Entrega de escrituras por LoRa y respaldo celular con identidad común."""
from sqlite_contention import transaction
import json
import logging
import time
import protocol
import identity
from buffer import LORA_COMMAND_ROUTE_TTL_S, lora_return_path
from modbus_command import ACTIVE, DETAILS, STATES, encode_request, fingerprint, status_query, valid_path

LOG = logging.getLogger('modulinkr.commands')
RETRY_S = 10
LORA_ATTEMPTS = 3
RESULT_GRACE_S = 30


def route(conn, origin, source, now):
    if source == 'lora':
        hop, path = lora_return_path(conn, origin, now)
        if path:
            return path, 255
        if hop is None:
            return None
        path = [origin]
        while path[-1] != 255 and len(path) < 16:
            status = conn.execute('SELECT parent_id,last_seen,parent_updated FROM node_status WHERE origin=?',
                                  (path[-1],)).fetchone()
            if (not status or not status[0] or identity.blocked(conn, path[-1])
                    or not all(0 <= now - (stamp or 0) < LORA_COMMAND_ROUTE_TTL_S for stamp in status[1:])
                    or status[0] in path):
                return None
            path.append(status[0])
        if valid_path(path, origin, 255) and path[-2] == hop:
            return list(reversed(path)), 255
        return None
    row = conn.execute('SELECT publisher,captured_ts,observed_at,received_at,path_json FROM delivery_routes WHERE origin=? AND source=?', (origin,source)).fetchone()
    if row:
        publisher, captured, observed, received, raw = row
        captures = conn.execute(
            'SELECT captured_ts FROM nbiot_captures WHERE origin=? AND captured_ts<=? ORDER BY captured_ts DESC LIMIT 2',
            (origin, now)).fetchall()
        period = captures[0][0]-captures[1][0] if len(captures)==2 else 0
        lifetime = max(45,2*period+15)
        path = json.loads(raw)
        modem=conn.execute('SELECT nbiot_flags,nbiot_updated FROM node_status WHERE origin=?',(publisher,)).fetchone()
        if modem and modem[0] is not None and (modem[1] or 0)>=received:
            flags=modem[0]
            if not flags&8 and (not flags&1 or (not flags&4 and not flags&2)):
                return None
        if (min(captured, observed, received) > now - lifetime and max(observed, received) <= now
                and captured <= received and valid_path(path, origin, publisher)):
            return list(reversed(path)), publisher
    # El módem propio puede estar disponible antes de publicar una muestra.
    status=conn.execute('SELECT nbiot_flags,nbiot_updated,mqtt_seen FROM node_status WHERE origin=?',(origin,)).fetchone()
    if status and ((status[0] is not None and status[0]&3==3 and (status[1] or 0)>now-135) or (status[2] or 0)>now-135):
        return [origin],origin
    return None


def target_matches(conn, origin, uid):
    if not uid or identity.operations_blocked(conn, origin):
        return False
    binding = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    return bool(binding and binding[0] == uid)


def action_matches(catalog, saved_action, request_id, expires, value, body):
    try:
        saved = json.loads(saved_action)
        if not isinstance(saved, dict):
            return False
        if 'integration_catalog_tag' in saved and saved['integration_catalog_tag'] != catalog.get('catalog_tag'):
            return False
        current = next((action for action in catalog.get('writes', [])
                        if (action['device'], action['id']) == (saved.get('device'), saved.get('id'))), None)
        if current and 'integration_catalog_tag' in saved and any(
                (current.get('ui') or {}).get(flag) for flag in ('confirm', 'advanced')):
            return False
        fields = ('signature', 'unit', 'address', 'function', 'count', 'type', 'byte_order', 'scale', 'offset')
        if current is None or any(current.get(field) != saved.get(field) for field in fields):
            return False
        return encode_request(request_id, expires, current, json.loads(value)) == body
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def receive(service, origin, result, transport, publisher=None, *, target_uid=None):
    c=service.buf.conn
    identifier, status, mark = result.get('id'), result.get('status'), result.get('fingerprint')
    if (type(origin) is not int or not 1 <= origin <= 254
            or type(identifier) is not int or not 1 <= identifier <= 0xffffffff
            or type(mark) is not int or not 0 <= mark <= 0xffffffff
            or type(status) is not int or status not in STATES):
        return
    row = c.execute('SELECT origin,body,state,transport,publisher,device_uid,publisher_uid '
                    'FROM modbus_commands WHERE id=?', (identifier,)).fetchone()
    if not row:
        return
    destination, body, state, sent_via, sent_by, device_uid, publisher_uid = row
    if (origin != destination or mark != fingerprint(body) or state not in (*ACTIVE, 'unconfirmed')
            or not target_matches(c, origin, device_uid)):
        return
    if transport == 'nbiot':
        if (sent_via != 'nbiot' or type(publisher) is not int or publisher != sent_by
                or result.get('target_uid') != device_uid or not publisher_uid
                or result.get('device_uid') != publisher_uid or identity.operations_blocked(c, publisher)):
            return
        sender = c.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (publisher,)).fetchone()
        boot = result.get('publisher_boot')
        if (not sender or type(boot) is not int or not 1 <= boot <= 0xffffffff
                or sender[0] != publisher_uid or sender[1] != boot):
            return
    elif transport != 'lora' or target_uid != device_uid:
        return
    bus,exception=result.get('modbus_status'),result.get('exception')
    if type(bus) is not int or not 0<=bus<=6 or type(exception) is not int or not 0<=exception<=255:
        return
    if status in (0,1) and (bus or exception):
        return
    if status==0 and state=='unconfirmed':
        return
    detail=DETAILS[status]
    if status==7:
        detail+=f" Excepción Modbus: {result.get('exception',0)}."
    with transaction(c):
        c.execute('UPDATE modbus_commands SET state=?,detail=?,modbus_status=?,exception=?,updated=? WHERE id=?',
                  (STATES[status],detail,result.get('modbus_status'),result.get('exception'),time.time(),result['id']))
    LOG.info('event=command.result id=%s origin=%s state=%s transport=%s',result['id'],origin,STATES[status],transport)


def tick(service, now=None):
    if getattr(service,'_firmware_network_busy',False):
        return
    now=time.time() if now is None else now
    from firmware_network import modbus_waits_for_release
    c=service.buf.conn
    rows = c.execute("""SELECT id,origin,body,device_uid,expires,sent_at,attempts,transport,
        state,action_json,value_json,publisher,publisher_uid,path_json,updated FROM modbus_commands
        WHERE state IN ('queued','sent','accepted')
           OR (state='unconfirmed' AND attempts>0 AND sent_at<=expires+?
               AND expires+?<? AND NOT EXISTS (
                   SELECT 1 FROM modbus_commands AS newer
                   WHERE newer.device_uid=modbus_commands.device_uid AND newer.id>modbus_commands.id
                     AND newer.attempts>0))
        ORDER BY id""", (RESULT_GRACE_S, RESULT_GRACE_S, now)).fetchall()
    for row in rows:
        request_id, origin, body, device_uid, expires, sent_at, attempts, transport, state, saved_action, value = row[:11]
        late = state == 'unconfirmed'
        if not late and expires + RESULT_GRACE_S < now:
            with transaction(c):
                c.execute("""UPDATE modbus_commands SET state='unconfirmed',detail='Sin confirmación del nodo.',updated=?
                    WHERE id=? AND state=? AND expires+?<?""", (now, request_id, state, RESULT_GRACE_S, now))
            continue
        if not target_matches(c, origin, device_uid):
            if late:
                continue
            with transaction(c):
                c.execute("UPDATE modbus_commands SET state='unconfirmed',detail=?,updated=? WHERE id=?",
                          ('La identidad física del destino cambió o no está verificada.', now, request_id))
            continue
        # Tras la aceptación solo se pide el resultado guardado. Si el enlace
        # vuelve tarde se permite una consulta para la última orden enviada.
        query = state == 'accepted' or (now > expires and attempts > 0)
        if (now > expires and not query) or (sent_at and now-sent_at<RETRY_S):
            continue
        if hasattr(service,'_clock_ok') and not service._clock_ok():
            continue
        if any(getattr(service,key,None) for key in ('mig','bcast','quiet','cfg_tx','cfg_rx','_cellular_config')):
            continue
        if modbus_waits_for_release(c, device_uid, now):
            continue
        catalog = service.buf.catalog_get(origin)
        boot = c.execute('SELECT boot FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        if not boot or not catalog or (catalog.get('device_uid'), catalog.get('boot_id')) != (device_uid, boot[0]):
            continue
        if not action_matches(catalog, saved_action, request_id, expires, value, body):
            if late:
                continue
            # Se conserva la conciliación tardía de una orden que ya pudo ejecutarse.
            already_sent = state != 'queued' or attempts > 0 or sent_at > 0
            final_state = 'unconfirmed' if already_sent else STATES[5]
            detail = f'{DETAILS[5]} {DETAILS[8]}' if already_sent else DETAILS[5]
            with transaction(c):
                c.execute('UPDATE modbus_commands SET state=?,detail=?,updated=? WHERE id=?',
                          (final_state, detail, now, request_id))
            LOG.info('event=command.catalog_changed id=%s origin=%s state=%s', request_id, origin, final_state)
            continue
        lora=route(c,origin,'lora',now) if service.ser is not None and getattr(service,'migration_radio_profile','nuevo')=='nuevo' else None
        outgoing = status_query(request_id, int(now)+RESULT_GRACE_S, body) if query else body
        # Si se recibió el acuse por vía celular, también debe seguir siendo
        # válida la respuesta del mismo publicador durante la consulta.
        use_lora = lora and transport != 'nbiot' and (query or attempts < LORA_ATTEMPTS)
        publisher_uid = None
        if use_lora:
            path,publisher=lora
            catalogs=[service.buf.catalog_get(n) for n in path[1:]]
            if any(not cat or not cat.get('write_capable') for cat in catalogs):
                lora=None; use_lora=False
        if use_lora:
            seen=c.execute('SELECT last_seen FROM node_status WHERE origin=?',(origin,)).fetchone()
            if hasattr(service,'_can_transmit_to_node') and not service._can_transmit_to_node(
                    dict(origin=origin,heard_ms=time.monotonic()-max(0,now-seen[0]) if seen else 0),time.monotonic()):
                continue
            if hasattr(service, 'radio_tx_ready') and not service.radio_tx_ready():
                continue
            if time.monotonic() < service.radio_tx_available_at:
                continue
            frame = protocol.build_modbus_write(origin, path, outgoing, service._next_gw_seq(), service.net_id,
                                                max(service.max_ttl, len(path)-1), service.sec_key, service._gw_sec_ts())
            via='lora'
        else:
            fallback=route(c,origin,'nbiot',now)
            if not fallback or not service.mqtt or not service.mqtt.connected:
                continue
            path,publisher=fallback
            if hasattr(service.mqtt, 'command_in_flight') and service.mqtt.command_in_flight(publisher):
                continue
            catalogs=[service.buf.catalog_get(n) for n in path]
            if any(not cat or not cat.get('write_capable') for cat in catalogs):
                continue
            if not protocol.supports_cellular_write_identity(catalogs[0]):
                continue
            if identity.operations_blocked(c, publisher):
                continue
            sender = c.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (publisher,)).fetchone()
            if not sender or sender[0] != catalogs[0].get('device_uid') or sender[1] != catalogs[0].get('boot_id'):
                continue
            publisher_uid = sender[0]
            payload=json.dumps(dict(schema_version='4.0',deployment_id=getattr(service.mqtt,'deployment',None),
                destination_uid=publisher_uid,target_uid=device_uid,
                body=bytes(outgoing).hex(),path=path),separators=(',',':'))
            via='nbiot'

        # Se reserva antes de transmitir. Una consulta no modifica la orden ni
        # aumenta el contador de intentos de escritura.
        increment = 0 if query else 1
        with transaction(c):
            reserved = c.execute("""UPDATE modbus_commands SET state=CASE WHEN state='queued' THEN 'sent' ELSE state END,
                sent_at=?,attempts=attempts+?,transport=?,publisher=?,publisher_uid=?,path_json=?,updated=?
                WHERE id=? AND state=? AND attempts=? AND sent_at=? AND device_uid=? AND body=? AND expires=?""",
                (now, increment, via, publisher, publisher_uid, json.dumps(path), now, request_id, state, attempts,
                 sent_at, device_uid, body, expires)).rowcount
        if not reserved:
            continue
        if use_lora:
            refused = service._tx(frame, expected_destination_uid=device_uid) is False
        else:
            from mqtt_publisher import PublicationOutcome
            outcome = service.mqtt.publish_command_outcome(publisher, payload)
            refused = outcome is PublicationOutcome.NOT_SENT
            if outcome is PublicationOutcome.UNKNOWN:
                LOG.warning('event=command.delivery_unknown id=%s origin=%s transport=%s', request_id, origin, via)
                continue
        if refused:
            # Solo se revierte un rechazo anterior al envío y sin respuesta posterior.
            with transaction(c):
                c.execute("""UPDATE modbus_commands SET state=?,sent_at=?,attempts=?,transport=?,publisher=?,
                    publisher_uid=?,path_json=?,updated=? WHERE id=? AND state=? AND attempts=? AND sent_at=? AND updated=?""",
                    (state, sent_at, attempts, transport, *row[11:], request_id,
                     'sent' if state == 'queued' else state, attempts+increment, now, now))
            continue
        event = 'command.status_requested' if query else 'command.sent'
        LOG.info('event=%s id=%s origin=%s transport=%s publisher=%s', event, request_id, origin, via, publisher)
