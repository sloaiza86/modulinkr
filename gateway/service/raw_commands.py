"""Entrega RAW y recuperación de fragmentos en enlaces LoRa directos."""
from sqlite_contention import transaction
import json
import logging
import struct
import time
from dataclasses import dataclass

from radio_rx_parser import TX_LINE_OVERHEAD
import identity
import modbus_raw as wire
import node_commands
import protocol
from mqtt_publisher import PublicationOutcome

LOG = logging.getLogger('modulinkr.raw_commands')
ERRORS = {2: 'request_expired', 3: 'invalid_request', 4: 'invalid_request',
          5: 'configuration_changed', 6: 'node_busy', 8: 'result_unconfirmed', 9: 'storage_error'}
DATA_GAP_S = 5
MAX_DATA_ATTEMPTS = 3
MAX_QUERIES = 64
LISTEN_S = 2.0
SLOT_MARGIN_S = 0.20
QUERY = struct.Struct('<IIIHBBIB')
READY = struct.Struct('<IIHBB')


@dataclass
class ListenTurn:
    origin: int
    identifier: int
    fingerprint: int
    total: int
    ticket: int
    started: float
    heard: float
    received: int | None = None


def ready(service, origin, payload):
    turn = getattr(service, '_raw_turn', None)
    if turn is None or turn.origin != origin or turn.received is not None or len(payload) != READY.size:
        return False
    identifier, checksum, total, ticket, received = READY.unpack(payload)
    if (identifier, checksum, total, ticket) != (turn.identifier, turn.fingerprint, turn.total, turn.ticket):
        return False
    count = (total + wire.CHUNK_SIZE - 1) // wire.CHUNK_SIZE
    if received >= (1 << count) or time.monotonic() >= turn.started + LISTEN_S:
        return False
    turn.received = received
    LOG.info('event=raw.ready id=%s origin=%s ticket=%s received=%s', identifier, origin, ticket, received)
    return True


def _airtime(service, payload_size):
    overhead = protocol.IDENTITY_HEADER_BYTES + 2 + (8 if service.sec_key else 0)
    return protocol.toa_ms(overhead + payload_size, service.sf, service.bw_khz)


def _result_map(service, identifier):
    partial = getattr(service, '_raw_assemblies', {}).get(identifier)
    if not partial or not partial[0].key or not partial[0].seen:
        return 0, 0
    assembly = partial[0]
    return assembly.key[1], sum(1 << (offset // wire.CHUNK_SIZE) for offset in assembly.seen)


def _send_query(service, identifier, origin, body, expires, status_only, ticket, now, heard):
    conn = service.buf.conn
    if ticket >= MAX_QUERIES:
        return
    at = time.monotonic()
    if not service.duty.fits(at, _airtime(service, QUERY.size)):
        return
    checksum = wire.fingerprint(body)
    result_hash, result_mask = _result_map(service, identifier)
    ticket += 1
    payload = QUERY.pack(identifier, checksum, expires, len(body), ticket, status_only, result_hash, result_mask)
    frame = protocol.build_modbus_raw_query(origin, payload, service._next_gw_seq(), service.net_id,
                                             1, service.sec_key, service._gw_sec_ts())
    # El ticket persiste antes de emitir. Tras un reinicio ninguna respuesta anterior concede un turno.
    retry_at = now + min(3 + (ticket - 1) // 2, 12)
    with transaction(conn):
        changed = conn.execute('''UPDATE modbus_raw_delivery SET ticket=?,next_query=?
            WHERE request_id=? AND ticket=? AND next_query<=?''',
            (ticket, retry_at, identifier, ticket - 1, now)).rowcount
    if not changed:
        return
    started = time.monotonic()
    if service._tx(frame) is False:
        LOG.warning('event=raw.query_not_sent id=%s origin=%s ticket=%s', identifier, origin, ticket)
        return
    if not status_only:
        service._raw_turn = ListenTurn(origin, identifier, checksum, len(body), ticket, started, heard)
    LOG.info('event=raw.query_sent id=%s origin=%s ticket=%s status_only=%s result_mask=%s',
             identifier, origin, ticket, int(status_only), result_mask)


def _send_missing(service, turn, body, attempts, now):
    parts = wire.fragments(turn.identifier, body)
    missing = [index for index in range(len(parts))
               if not turn.received & (1 << index) and attempts[index] < MAX_DATA_ATTEMPTS]
    if not missing:
        service._raw_turn = None
        return
    index = min(missing, key=lambda i: attempts[i])
    fragment = parts[index]
    # Se descuenta la escritura serie al baud configurado y el tiempo de radio del fragmento.
    payload_size = 3 + len(fragment)
    airtime = _airtime(service, payload_size)
    serial_s = (2 * (protocol.IDENTITY_OVERHEAD + payload_size) + TX_LINE_OVERHEAD) * 10 / service.baud
    latest_start = turn.started + LISTEN_S - airtime / 1000 - serial_s - SLOT_MARGIN_S
    clock = time.monotonic()
    if clock >= latest_start:
        service._raw_turn = None
        return
    if not service.duty.fits(clock, airtime):
        return
    conn = service.buf.conn
    frame = protocol.build_modbus_raw(turn.origin, [255, turn.origin], fragment, service._next_gw_seq(),
                                      service.net_id, 1, service.sec_key, service._gw_sec_ts())
    spent = bytearray(attempts)
    spent[index] += 1
    distinct = sum(bool(n) for n in spent)
    state = 'sent' if distinct == len(parts) else 'sending'
    service._raw_turn = None
    with transaction(conn):
        changed = conn.execute('''UPDATE modbus_raw_delivery SET attempts=? WHERE request_id=?
            AND ticket=? AND attempts=? AND EXISTS (SELECT 1 FROM modbus_raw_requests WHERE id=?
            AND state IN ('sending','sent') AND (sent_at=0 OR sent_at<=?) AND expires>=?)''',
            (spent, turn.identifier, turn.ticket, attempts, turn.identifier, now - DATA_GAP_S, now)).rowcount
        if changed:
            previous = conn.execute('''SELECT state,fragment_index,sent_at,updated
                FROM modbus_raw_requests WHERE id=?''', (turn.identifier,)).fetchone()
            conn.execute('''UPDATE modbus_raw_requests SET state=?,fragment_index=?,sent_at=?,updated=?
                WHERE id=?''', (state, distinct, now, now, turn.identifier))
    if not changed:
        return
    sent = None
    try:
        sent = service._tx(frame, latest_start=latest_start)
    finally:
        if sent is not False:
            service._raw_last_data[turn.identifier] = time.monotonic()
    if sent is False:
        # El rechazo previo a la escritura libera solo la reserva de este turno.
        with transaction(conn):
            released = conn.execute('''UPDATE modbus_raw_delivery SET attempts=?
                WHERE request_id=? AND ticket=? AND attempts=?''',
                (attempts, turn.identifier, turn.ticket, spent)).rowcount
            if released:
                conn.execute('''UPDATE modbus_raw_requests SET state=?,fragment_index=?,sent_at=?,updated=?
                    WHERE id=? AND state=? AND fragment_index=? AND sent_at=? AND updated=?''',
                    (*previous, turn.identifier, state, distinct, now, now))
        LOG.warning('event=raw.fragment_not_sent id=%s origin=%s index=%s', turn.identifier, turn.origin, index)
        return
    LOG.info('event=raw.fragment_sent id=%s origin=%s transport=lora index=%s attempt=%s',
             turn.identifier, turn.origin, index, spent[index])


def _radio_ready(service, clock):
    ready = getattr(service, 'radio_tx_ready', None)
    return ready() if ready is not None else service.ser is not None and clock >= service.radio_tx_available_at


def _coordinate(service, identifier, origin, body, state, sent_at, expires, now, next_query, ticket, attempts):
    clock = time.monotonic()
    turn = service._raw_turn
    if turn and (turn.identifier != identifier or turn.received is None):
        return
    _, result_mask = _result_map(service, identifier)
    status_only = state == 'accepted' or bool(result_mask) or now > expires
    if turn and status_only:
        service._raw_turn = None
        return
    if not turn and now < next_query:
        return
    if not status_only and sent_at and (now - sent_at < DATA_GAP_S or
            clock - service._raw_last_data.get(identifier, service._raw_started) < DATA_GAP_S):
        return
    if (not _radio_ready(service, clock) or service.sf != 7 or service.migration_radio_profile != 'nuevo' or
            not protocol.supports_raw_turns(service.buf.catalog_get(origin))):
        return
    route = node_commands.route(service.buf.conn, origin, 'lora', now)
    if not route or route[0] != [255, origin]:
        return
    if turn:
        heard = turn.heard
    else:
        row = service.buf.conn.execute('SELECT last_seen FROM node_status WHERE origin=?', (origin,)).fetchone()
        heard = clock - max(0, now - row[0]) if row else 0
    if not service._can_transmit_to_node(dict(origin=origin, heard_ms=heard), clock):
        return
    try:
        if turn:
            _send_missing(service, turn, body, attempts, now)
        else:
            _send_query(service, identifier, origin, body, expires, status_only, ticket, now, heard)
    except (ValueError, RuntimeError, OSError) as exc:
        service._raw_turn = None
        LOG.warning('event=raw.delivery_deferred id=%s origin=%s reason=%s', identifier, origin, type(exc).__name__)


def receive(service, origin, fragment, transport, publisher=None, envelope=None, path=None):
    conn = service.buf.conn
    if type(origin) is not int or not 1 <= origin <= 254 or len(fragment) < 13:
        return
    identifier = struct.unpack_from('<I', fragment)[0]
    row = conn.execute('SELECT origin,device_uid,body,state,transport,publisher,path_json,duration_ms FROM modbus_raw_requests WHERE id=?', (identifier,)).fetchone()
    if not row or row[0] != origin or row[3] not in (*wire.ACTIVE, 'uncertain') or identity.operations_blocked(conn, origin):
        return
    target = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    if not target or target[0] != row[1]:
        return
    if transport == 'lora':
        if row[4] != 'lora' or path != list(reversed(json.loads(row[6]))):
            return
    elif transport == 'nbiot':
        if row[4] != 'nbiot' or publisher != row[5] or not envelope:
            return
        sender = conn.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (publisher,)).fetchone()
        if (not sender or identity.operations_blocked(conn, publisher) or envelope.get('device_uid') != sender[0]
                or envelope.get('publisher_boot') != sender[1] or envelope.get('target_uid') != row[1]):
            return
    else:
        return
    assemblies = getattr(service, '_raw_assemblies', {})
    service._raw_assemblies = assemblies
    now = time.monotonic()
    for key, (_, started) in list(assemblies.items()):
        if now - started > 330:
            del assemblies[key]
    # Una aceptación cabe en un solo fragmento y puede cruzarse con el resultado largo.
    single = struct.unpack_from('<H', fragment, 8)[0] <= wire.CHUNK_SIZE
    assembly = wire.Assembly() if single else assemblies.setdefault(identifier, (wire.Assembly(), now))[0]
    try:
        body = assembly.accept(fragment)
        if body is None:
            # El primer fragmento del resultado incluye el ID y la huella de la orden ya ejecutada.
            # Tras un reinicio del Pi se puede volver a pedir el resultado completo.
            if 0 in assembly.seen:
                result_id, request_hash, status = struct.unpack_from('<IIB', assembly.data)
                if result_id != identifier or request_hash != wire.fingerprint(row[2]) or status not in (1, 7, 8):
                    assemblies.pop(identifier, None)
                    return
                if row[3] in ('sending', 'sent'):
                    with transaction(conn):
                        conn.execute("""UPDATE modbus_raw_requests SET state='accepted',updated=? WHERE id=?
                            AND state IN ('sending','sent') AND EXISTS (SELECT 1 FROM modbus_raw_delivery WHERE request_id=?)""",
                            (time.time(), identifier, identifier))
            return
        if not single:
            assemblies.pop(identifier, None)
        result = wire.decode_result(body)
        if result['id'] != identifier or result['fingerprint'] != wire.fingerprint(row[2]):
            return
        state, bus = result['status'], result['modbus_status']
        response = bytes.fromhex(result['response_hex'])
        request = row[2][14:]
        if state in (1, 7):
            if (len(response) < 4 or wire.crc16(response[:-2]) != int.from_bytes(response[-2:], 'little')
                    or response[0] != request[0] or response[1] != (request[1] | (128 if state == 7 else 0))
                    or (state == 1 and bus) or (state == 7 and (bus != 3 or len(response) != 5))):
                return
        if state == 0 and row[3] in ('uncertain', 'accepted'):
            return
        bus_reported = state in (1, 7) or (state == 8 and bool(bus or result['duration_ms'] or response))
        duration = result['duration_ms'] if bus_reported else None
        if state == 8 and not bus_reported:
            if row[3] == 'uncertain' and row[7] is not None:
                return
            bus = None
        with transaction(conn):
            conn.execute('UPDATE modbus_raw_requests SET state=?,error=?,modbus_status=?,duration_ms=?,response_hex=?,updated=? WHERE id=?',
                         (wire.STATES[state], ERRORS.get(state), bus, duration,
                          result['response_hex'] if bus_reported else None, time.time(), identifier))
        if state != 0:
            assemblies.pop(identifier, None)
        LOG.info('event=raw.result id=%s origin=%s state=%s transport=%s', identifier, origin, wire.STATES[state], transport)
    except (ValueError, struct.error):
        if not single and assembly.key and len(assembly.seen) == (assembly.key[2] + wire.CHUNK_SIZE - 1) // wire.CHUNK_SIZE:
            assemblies.pop(identifier, None)
        return


def tick(service, now=None):
    now = time.time() if now is None else now
    conn = service.buf.conn
    clock = time.monotonic()
    if not hasattr(service, '_raw_started'):
        service._raw_started = clock
        service._raw_last_data = {}
        service._raw_turn = None
    if service._raw_turn and clock >= service._raw_turn.started + LISTEN_S:
        service._raw_turn = None
    service._raw_last_data = {key: at for key, at in service._raw_last_data.items() if clock - at < DATA_GAP_S}
    active = conn.execute("""SELECT id,origin,device_uid,state,expires,attempts
        FROM modbus_raw_requests LEFT JOIN modbus_raw_delivery ON request_id=id
        WHERE state IN ('queued','sending','sent','accepted')""").fetchall()
    if not active:
        return
    with transaction(conn):
        for identifier, origin, uid, state, expires, attempts in active:
            if expires < now:
                unstarted = state == 'queued' or (state == 'sending' and attempts == bytes(3))
                if unstarted and conn.execute("""UPDATE modbus_raw_requests
                        SET state='rejected',error='request_expired',updated=?
                        WHERE id=? AND state=? AND (state='queued' OR id IN (
                            SELECT request_id FROM modbus_raw_delivery WHERE attempts=X'000000'))""",
                        (now, identifier, state)).rowcount:
                    continue
                if expires + 30 < now:
                    conn.execute("""UPDATE modbus_raw_requests SET state='uncertain',error='result_unconfirmed',updated=?
                        WHERE id=? AND state=?""", (now, identifier, state))
                    continue
            binding = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
            if not binding or binding[0] != uid or identity.operations_blocked(conn, origin):
                conn.execute("""UPDATE modbus_raw_requests SET state='uncertain',error='identity_unavailable',updated=?
                    WHERE id=? AND state=?""", (now, identifier, state))
    if (hasattr(service, '_clock_ok') and not service._clock_ok()) or any(getattr(service, key, None) for key in
            ('mig', 'bcast', 'quiet', 'cfg_tx', 'cfg_rx', '_cellular_config', '_firmware_network_busy')):
        return
    rows = conn.execute('''SELECT id,origin,device_uid,body,state,sent_at,transport,publisher,path_json,fragment_index,
        expires,next_query,ticket,attempts,catalog_revision FROM modbus_raw_requests LEFT JOIN modbus_raw_delivery ON request_id=id
        WHERE state IN ('queued','sending') OR (request_id IS NOT NULL AND state IN ('sent','accepted')) ORDER BY id''').fetchall()
    from firmware_network import modbus_waits_for_release
    for identifier, origin, uid, body, state, sent_at, via, publisher, path_json, index, expires, next_query, ticket, attempts, revision in rows:
        target = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        if not target or target[0] != uid or identity.operations_blocked(conn, origin):
            with transaction(conn):
                conn.execute("UPDATE modbus_raw_requests SET state='uncertain',error='identity_unavailable',updated=? WHERE id=?", (now, identifier))
            continue
        if revision and state in ('queued', 'sending'):
            catalog = service.buf.catalog_get(origin) or {}
            if (not wire.catalog_matches_binding(conn, origin, catalog)
                    or wire.catalog_revision(catalog) != revision):
                # Si ya se ha iniciado la transferencia, no se presupone que el nodo no haya actuado.
                outcome = 'rejected' if state == 'queued' else 'uncertain'
                with transaction(conn):
                    conn.execute("UPDATE modbus_raw_requests SET state=?,error='catalog_changed',updated=? WHERE id=?",
                                 (outcome, now, identifier))
                continue
        if modbus_waits_for_release(conn, uid, now):
            continue
        if ticket is not None:
            _coordinate(service, identifier, origin, body, state, sent_at, expires, now, next_query, ticket, attempts)
            continue
        if now > expires:
            continue
        if state == 'queued':
            resolved = node_commands.route(conn, origin, 'lora', now) if service.ser is not None and getattr(service, 'migration_radio_profile', 'nuevo') == 'nuevo' else None
            via = 'lora'
            if not resolved:
                via = 'nbiot'
                resolved = node_commands.route(conn, origin, via, now)
                if not resolved or not service.mqtt or not service.mqtt.connected:
                    continue
            path, publisher = resolved
            if (via == 'lora' and path == [255, origin] and getattr(service, 'sf', None) == 7
                    and protocol.supports_raw_turns(service.buf.catalog_get(origin))):
                with transaction(conn):
                    conn.execute('INSERT OR IGNORE INTO modbus_raw_delivery(request_id) VALUES(?)', (identifier,))
                    conn.execute('''UPDATE modbus_raw_requests SET state='sending',transport='lora',publisher=?,
                        path_json=?,updated=? WHERE id=? AND state='queued' ''', (publisher, json.dumps(path), now, identifier))
                _coordinate(service, identifier, origin, body, 'sending', 0, expires, now, 0, 0, bytes(3))
                continue
        else:
            path = json.loads(path_json)
            if via == 'lora' and node_commands.route(conn, origin, 'lora', now) != (path, publisher):
                continue
        participants = path[1:] if via == 'lora' else path
        if any(identity.operations_blocked(conn, node) or not (service.buf.catalog_get(node) or {}).get('raw_modbus') for node in participants):
            continue
        if via == 'lora':
            if (sent_at and now - sent_at < 10) or not _radio_ready(service, time.monotonic()):
                continue
            seen = conn.execute('SELECT last_seen FROM node_status WHERE origin=?', (origin,)).fetchone()
            if hasattr(service, '_can_transmit_to_node') and not service._can_transmit_to_node(dict(origin=origin, heard_ms=time.monotonic()-max(0, now-seen[0]) if seen else 0), time.monotonic()):
                continue
        elif (not service.mqtt or not service.mqtt.connected
              or (sent_at and now - sent_at < 1) or service.mqtt.command_in_flight(publisher)):
            continue
        parts = wire.fragments(identifier, body)
        if index >= len(parts):
            continue
        fragment = parts[index]
        payload = None
        if via == 'nbiot':
            destination = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (publisher,)).fetchone()
            if not destination:
                continue
            payload = json.dumps(dict(kind='modbus_raw', schema_version='4.0', deployment_id=service.mqtt.deployment,
                destination_uid=destination[0], target_uid=uid, path=path, fragment=fragment.hex()), separators=(',', ':'))
        # La reserva se persiste antes del envío para que un reinicio no lo repita.
        reserved_state = 'sent' if index + 1 == len(parts) else 'sending'
        with transaction(conn):
            reserved = conn.execute('''UPDATE modbus_raw_requests
                SET state=?,transport=?,publisher=?,path_json=?,fragment_index=?,sent_at=?,updated=?
                WHERE id=? AND state=? AND fragment_index=? AND sent_at=?''',
                (reserved_state, via, publisher, json.dumps(path), index + 1, now, now,
                 identifier, state, index, sent_at)).rowcount
        if not reserved:
            continue
        outcome = PublicationOutcome.QUEUED
        try:
            if via == 'lora':
                sent = service._tx(protocol.build_modbus_raw(origin, path, fragment, service._next_gw_seq(), service.net_id,
                    max(service.max_ttl, len(path)-1), service.sec_key, service._gw_sec_ts()))
                if sent is False:
                    raise RuntimeError('raw_transmission_blocked')
            else:
                outcome = service.mqtt.publish_command_outcome(publisher, payload)
        except (ValueError, RuntimeError, OSError):
            outcome = PublicationOutcome.UNKNOWN
        if outcome is PublicationOutcome.QUEUED:
            LOG.info('event=raw.fragment_sent id=%s origin=%s transport=%s index=%s', identifier, origin, via, index)
            continue
        not_sent = outcome is PublicationOutcome.NOT_SENT
        final_state, error = ('rejected', 'delivery_unavailable') if not_sent and index == 0 else ('uncertain', 'result_unconfirmed')
        with transaction(conn):
            conn.execute('''UPDATE modbus_raw_requests SET state=?,error=?,fragment_index=?,sent_at=?,updated=?
                WHERE id=? AND state=? AND fragment_index=? AND sent_at=? AND updated=?''',
                (final_state, error, index if not_sent else index + 1, sent_at if not_sent else now, now,
                 identifier, reserved_state, index + 1, now, now))
        event = 'raw.fragment_not_sent' if not_sent or via == 'lora' else 'raw.fragment_delivery_unknown'
        LOG.warning('event=%s id=%s origin=%s transport=%s index=%s', event, identifier, origin, via, index)
