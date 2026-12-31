"""Solicitudes Modbus de asistentes externos y entrega al Gateway del despliegue."""
import secrets
import time

from .errors import ApiError
from .external_mqtt import (catalog_points, catalog_rows, check_command, compact, decode_command,
                            gateway_command, result_state)
from .reading_queries import QueryError


def lock_queue(cursor):
    # La misma exclusión cubre altas, bajas, desactivación, admisión y entrega.
    # Se toma antes de consultar la concesión en READ COMMITTED.
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext('modulinkr_mcp.commands'), 1)")


def points(cursor):
    return catalog_points(catalog_rows(cursor), resolve_devices=True)


def describe(point):
    action = point['definition']
    ui = action.get('ui', {})
    coils = action['function'] in ('write_single_coil', 'write_multiple_coils')
    limits = {k: ui[k] for k in ('min', 'max', 'step', 'value', 'labels') if k in ui}
    if ui.get('kind') == 'select':
        limits['options'] = [dict(label=o['label'], value=o['value']) for o in ui['options']]
    return dict(point_key=point['key'], node_id=point['origin'], node_name=point['node_name'],
                device=point['device'], device_name=point['device_name'], action_id=point['entry_id'],
                name=point['name'], unit=point['unit'], value_type='boolean' if coils else 'number',
                count=action['count'] if coils else 1, constraints=limits)


class WriteCommands:
    def __init__(self, cursor, client_id, write_points):
        self.cursor = cursor
        self.client_id = client_id
        self.allowed = frozenset(write_points)

    def list_write_points(self, node_id=None):
        items = [describe(p) for key, p in points(self.cursor).items()
                 if key in self.allowed and p['direction'] == 'write'
                 and (node_id is None or node_id == p['origin'])]
        return dict(points=items, server_time=int(time.time()))

    def get_write_status(self, request_id):
        self.cursor.execute("""SELECT command_id,point_key,state,expires_at,updated_at
            FROM modulinkr_mcp.commands WHERE client_id=%s AND request_id=%s""",
            (self.client_id, request_id))
        row = self.cursor.fetchone()
        if not row or row[1] not in self.allowed:
            raise QueryError('request_unavailable')
        command_id, key, state, deadline, updated = row
        # El Gateway puede estar desconectado en el momento del vencimiento.
        now = int(time.time())
        if state == 'pending' and deadline <= now:
            state, updated = 'expired', deadline
        elif state in ('claimed', 'queued') and deadline + 30 <= now:
            state, updated = 'uncertain', deadline + 30
        return dict(request_id=request_id, command_id=command_id, point_key=key, state=state,
                    expires_at=deadline, updated_at=updated)

    def write_point(self, point_key, request_id, value, expires_at):
        if point_key not in self.allowed:
            raise QueryError('point_unavailable')
        try:
            payload = decode_command(compact(dict(request_id=request_id, value=value,
                                                  expires_at=expires_at)).encode())
        except ValueError:
            raise QueryError('invalid_arguments') from None
        cursor = self.cursor
        cursor.execute("""SELECT point_key=%s AND value=%s::jsonb AND expires_at=%s
            FROM modulinkr_mcp.commands WHERE client_id=%s AND request_id=%s""",
            (point_key, compact(value), expires_at, self.client_id, request_id))
        previous = cursor.fetchone()
        if previous:
            if not previous[0]:
                raise QueryError('request_conflict')
            return self.get_write_status(request_id)
        now = int(time.time())
        cursor.execute("""SELECT count(*) FROM modulinkr_mcp.commands
            WHERE client_id=%s AND created_at >= %s""", (self.client_id, now - 60))
        if cursor.fetchone()[0] >= 30:
            raise QueryError('rate_limited')
        point = points(cursor).get(point_key)
        if not point:
            raise QueryError('point_unavailable')
        error = check_command(point, payload, now)
        if error:
            raise QueryError(error)
        cursor.execute("""SELECT 1 FROM modulinkr_mcp.commands WHERE origin=%s
            AND ((state='pending' AND expires_at>%s) OR (state IN ('claimed','queued') AND expires_at>%s))
            LIMIT 1""", (point['origin'], now, now - 30))
        if cursor.fetchone():
            raise QueryError('node_busy')
        cursor.execute("""INSERT INTO modulinkr_mcp.commands
            (command_id,client_id,request_id,point_key,origin,value,expires_at)
            VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s)""",
            (secrets.token_hex(16), self.client_id, request_id, point_key, point['origin'], compact(value), expires_at))
        return self.get_write_status(request_id)


def claim(cursor, deployment):
    now = int(time.time())
    cursor.execute("DELETE FROM modulinkr_mcp.commands WHERE created_at < %s", (now - 7 * 86400,))
    cursor.execute("""UPDATE modulinkr_mcp.commands
        SET state=CASE WHEN state='pending' THEN 'expired' ELSE 'uncertain' END, updated_at=%s
        WHERE (state='pending' AND expires_at<=%s) OR (state IN ('claimed','queued') AND expires_at<=%s)""",
        (now, now, now - 30))
    cursor.execute("""SELECT 1 FROM modulinkr_mcp.clients c JOIN modulinkr_mcp.service s USING(deployment)
        WHERE s.enabled AND s.deployment=%s AND cardinality(c.write_points)>0 LIMIT 1""", (deployment,))
    if not cursor.fetchone():
        return dict(enabled=False, command=None)
    cursor.execute("""SELECT q.command_id,q.client_id,q.point_key,q.origin,q.value,q.expires_at,c.write_points
        FROM modulinkr_mcp.commands q JOIN modulinkr_mcp.clients c USING(client_id)
        WHERE c.deployment=%s AND q.state='pending' ORDER BY q.created_at,q.command_id""", (deployment,))
    pending = cursor.fetchall()
    catalog = points(cursor) if pending else {}
    for command, client, key, origin, value, deadline, allowed in pending:
        point = catalog.get(key)
        state = check_command(point, dict(value=value, expires_at=deadline), now)
        if not state and (key not in allowed or point['origin'] != origin):
            state = 'rejected'
        # Una entrega perdida queda en estado incierto. No se repite una operación física.
        cursor.execute("""UPDATE modulinkr_mcp.commands SET state=%s,updated_at=%s WHERE command_id=%s""",
                       (state or 'claimed', now, command))
        if not state:
            return dict(enabled=True, command=gateway_command(command, client, point, value, deadline))
    return dict(enabled=True, command=None)


def record(cursor, deployment, command, state, *, verification_conflict=False):
    cursor.execute("""SELECT q.state FROM modulinkr_mcp.commands q
        JOIN modulinkr_mcp.clients c USING(client_id) WHERE c.deployment=%s AND q.command_id=%s FOR UPDATE OF q""",
        (deployment, command))
    row = cursor.fetchone()
    if not row:
        raise ApiError(404, 'external_mcp_command_unknown')
    updated = result_state(row[0], state, verification_conflict=verification_conflict)
    if updated is None:
        raise ApiError(409, 'external_mcp_result_invalid')
    if updated != row[0]:
        cursor.execute("""UPDATE modulinkr_mcp.commands SET state=%s,updated_at=%s WHERE command_id=%s""",
                       (updated, int(time.time()), command))
    return dict(state=updated)
