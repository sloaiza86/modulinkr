"""Destinos MQTT observados en la configuración de los nodos del Gateway."""
from contextlib import closing
from pathlib import Path
import json
import re
import sqlite3
import time

_UID = re.compile(r'[0-9a-f]{12}')


def _valid_uid(value):
    return isinstance(value, str) and value != '000000000000' and _UID.fullmatch(value)


def _observations(db, tables, deployment):
    # Se proyectan solo los campos de destino de la última operación por nodo.
    # El número de nodo se puede reutilizar tras una sustitución o un cambio de ID.
    if 'node_configuration_requests' not in tables:
        return
    for table in ('config_read', 'config_push'):
        if table not in tables:
            continue
        if table == 'config_read':
            latest = "WHERE origin=n.origin AND state='done' ORDER BY updated_ts DESC,id DESC"
            confirmed = '1'
            receipt = ''
        else:
            latest = 'WHERE origin=n.origin ORDER BY created_ts DESC,id DESC'
            confirmed = '0'
            receipt = ''
            if 'node_remote_backup_work' in tables:
                receipt = """LEFT JOIN node_remote_backup_work w ON w.push_id=c.id AND w.node_id=n.origin
                    AND w.gateway_uid=g.uid AND w.gateway_epoch=g.first_seen
                    AND w.device_uid=n.uid AND w.device_epoch=n.first_seen AND w.deployment_id=:deployment"""
                confirmed = """c.state='done' AND w.state IN ('ack_pending','usb_captured','delivered')
                    AND length(w.effective_hash)=32"""
        yield from db.execute(f"""
            SELECT n.origin, COALESCE(c.updated_ts,c.created_ts), ({confirmed}) AND r.job_id IS NOT NULL,
                CASE WHEN length(CAST(c.config AS BLOB)) <= 16384 AND json_valid(c.config)
                    THEN json_extract(c.config, '$.node.id', '$.node.deployment_id', '$.node.device_uid',
                        '$.node.type', '$.transport.mqtt.host', '$.transport.mqtt.port',
                        '$.transport.mqtt.tls', '$.transport.mqtt.authentication') END
            FROM identity_bindings n JOIN identity_bindings g ON g.origin=255
            JOIN {table} c ON c.id=(SELECT id FROM {table} {latest} LIMIT 1)
            LEFT JOIN node_configuration_requests r ON r.kind=:kind AND r.job_id=c.id AND r.origin=n.origin
                AND r.device_uid=n.uid AND r.device_epoch=n.first_seen
                AND r.gateway_uid=g.uid AND r.gateway_epoch=g.first_seen
            {receipt}
            WHERE n.origin BETWEEN 1 AND 254""", {'kind': table, 'deployment': deployment})


def _review(db, deployment, host, port):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    bindings = {num: (uid, boot, conflict) for num, uid, boot, conflict in db.execute(
        'SELECT origin,uid,boot,conflict FROM identity_bindings WHERE origin BETWEEN 1 AND 255')}
    root, boot, conflict = bindings.pop(255, (None, 0, 1))
    if not _valid_uid(root) or not boot or conflict:
        return [], True

    incomplete = False
    if 'node_status' in tables:
        incomplete = db.execute("""SELECT 1 FROM node_status s
            WHERE s.origin BETWEEN 1 AND 254 AND (s.mqtt_seen>0 OR s.nbiot_flags>0)
            AND NOT EXISTS (SELECT 1 FROM identity_bindings n WHERE n.origin=s.origin)
            LIMIT 1""").fetchone() is not None

    # Una confirmación USB posterior invalida la lectura anterior. El alta del
    # certificado por sí sola tampoco identifica el destino aplicado.
    changed = {}
    if 'operational_events' in tables:
        changed.update(db.execute("""SELECT e.origin, max(e.observed_at) FROM operational_events e
            JOIN identity_bindings n ON n.origin=e.origin AND n.uid=e.device_uid
            WHERE e.code IN ('node.config.usb.saved','node.config.usb.confirmed','node.config.usb.applied')
            GROUP BY e.origin"""))
    if 'mqtt_device_enrollments' in tables:
        for num, stamp in db.execute("""SELECT m.publisher_id,max(m.updated_at) FROM mqtt_device_enrollments m
                LEFT JOIN identity_bindings n ON n.origin=m.publisher_id
                WHERE m.publisher_id BETWEEN 1 AND 254 AND (n.uid IS NULL OR n.uid=m.device_uid)
                GROUP BY m.publisher_id"""):
            if num not in bindings:
                incomplete = True
            changed[num] = max(stamp, changed.get(num, 0))
    pending = set()
    if 'node_config_outbox' in tables:
        pending.update(row[0] for row in db.execute("""SELECT DISTINCT node_id FROM node_config_outbox
            WHERE scope=? AND state NOT IN ('synced','discarded','archived')""", (deployment,)))

    observations = {}
    for number, stamp, confirmed, fields in _observations(db, tables, deployment):
        if number not in observations or stamp >= observations[number][0]:
            observations[number] = stamp, confirmed, fields

    result = []
    for number, (uid, boot, conflict) in sorted(bindings.items()):
        stamp, confirmed, fields = observations.get(number, (0, False, None))
        if (conflict or not boot or not _valid_uid(uid) or uid == root or not confirmed or not fields
                or changed.get(number, 0) >= stamp or number in pending):
            incomplete = True
            continue
        origin, scope, device, role, address, service_port, tls, auth = json.loads(fields)
        if type(origin) is not int or origin != number or scope != deployment or device not in (None, uid):
            incomplete = True
        elif role == 'node' and address is None and service_port is None:
            continue
        elif (role != 'super_node' or not isinstance(address, str) or not re.fullmatch(r'[A-Za-z0-9.:-]{1,48}', address)
              or type(service_port) is not int or not 1 <= service_port <= 65535
              or tls is not True or auth != 'client_certificate'):
            incomplete = True
        elif (address, service_port) != (host, port):
            result.append(number)
    return result, incomplete


def affected_nodes(database, deployment_id, host, port) -> tuple[list[int], bool]:
    """Devuelve los números con otro destino confirmado y si faltan datos para completar la comparación."""
    if (not _valid_uid(deployment_id) or not isinstance(host, str) or not host
            or type(port) is not int or not 1 <= port <= 65535):
        return [], True
    try:
        uri = Path(database).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
            # El tiempo de espera del bloqueo no limita el recorrido del historial.
            deadline = time.monotonic() + 0.25
            db.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
            db.execute('BEGIN')
            return _review(db, deployment_id, host, port)
    except (sqlite3.Error, OSError, TypeError, ValueError, RecursionError):
        return [], True
