"""Ejecución de las órdenes de mantenimiento de nodos por LoRa."""
from sqlite_contention import transaction
import logging

import protocol
import identity

ACTIVE = ('queued', 'sent', 'accepted')
LOG = logging.getLogger('modulinkr.node_maintenance')


def tick(service, now):
    if getattr(service,'_firmware_network_busy',False):
        return
    c = service.buf.conn
    active = c.execute("""SELECT id,origin,action,expires,sent_at,created,state,attempts
                          FROM node_maintenance WHERE state IN ('queued','sent','accepted')
                          ORDER BY id""").fetchall()
    if not active:
        return
    expired = [(row[0], row[6]) for row in active if row[5] < now - 180]
    if expired:
        with transaction(c):
            c.executemany("""UPDATE node_maintenance SET state='unconfirmed',detail='Sin confirmación del nodo.'
                             WHERE id=? AND state=?""", expired)
    row = next((item for item in active if item[5] >= now - 180), None)
    if not row or now - row[4] < 10:
        return
    request_id, origin, action, expires, sent_at, _, state, attempts = row
    if getattr(service, 'identity', None) and identity.operations_blocked(c, origin):
        with transaction(c):
            c.execute("""UPDATE node_maintenance SET state='failed',detail='Conflicto de identidad.'
                         WHERE id=? AND state=?""", (request_id, state))
        return
    if hasattr(service, 'radio_tx_ready') and not service.radio_tx_ready():
        return
    frame = protocol.build_node_maintenance(origin, service._config_hop(origin),
        request_id, action, expires, service._next_gw_seq(), service.net_id,
        service.max_ttl, service.sec_key, service._gw_sec_ts())
    # Una desconexión después de enviar no habilita de inmediato otra orden de mantenimiento.
    reserved_state = 'sent' if state == 'queued' else state
    with transaction(c):
        if not c.execute("""UPDATE node_maintenance SET state=?,sent_at=?,attempts=attempts+1
                            WHERE id=? AND state=? AND sent_at=? AND attempts=?""",
                         (reserved_state, now, request_id, state, sent_at, attempts)).rowcount:
            return
    if service._tx(frame) is False:
        with transaction(c):
            c.execute("""UPDATE node_maintenance SET state=?,sent_at=?,attempts=?
                         WHERE id=? AND state=? AND sent_at=? AND attempts=?""",
                      (state, sent_at, attempts, request_id, reserved_state, now, attempts + 1))


def receive(service, parsed):
    result = parsed['maintenance']
    c = service.buf.conn
    row = c.execute("SELECT origin,action,state FROM node_maintenance WHERE id=?", (result['id'],)).fetchone()
    if not row or row[0] != parsed['origin_id'] or row[1] != result['action']:
        return
    if row[2] not in (*ACTIVE, 'unconfirmed'):
        return
    status = result['status']
    outcome = {
        0: ('accepted', 'Orden aceptada por el nodo.'),
        1: ('confirmed', ''),
        2: ('rejected', 'El nodo está actualizando firmware o configuración.'),
        3: ('rejected', 'El nodo no pudo guardar la operación.'),
        4: ('rejected', 'La orden ha caducado o ya fue sustituida.'),
        5: ('rejected', 'El nodo tiene muestras pendientes de confirmación. Vuelve a intentarlo cuando termine el envío.'),
    }.get(status)
    if outcome is None:
        LOG.warning("event=node.maintenance_result_ignored reason=unknown_status origin=%d request_id=%d action=%d status=%d",
                    row[0], result['id'], row[1], status)
        return
    state, detail = outcome
    if row[2] == 'unconfirmed' and state == 'accepted':
        return
    with transaction(c):
        c.execute("UPDATE node_maintenance SET state=?,detail=? WHERE id=?", (state, detail, result['id']))
        if state == 'confirmed':
            service.buf.set_health(row[0], *(result[k] for k in
                ('fault','reset_reason','boots','probes','reinits','resets','reboots')), counters_since=result['counters_since'])
