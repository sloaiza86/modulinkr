"""Configuración por salida celular y recorrido explícito de relés."""
from sqlite_contention import transaction
import hashlib
import json
import logging
import secrets
import sqlite3
import struct
import time

import identity
from modbus_command import valid_path
import node_commands
from operational_events import configuration_rejection
import protocol

FRAGMENT = 144
RETRY_S = 20
TIMEOUT_S = 600
LOG = logging.getLogger('modulinkr.config_mesh')
UNPROTECTED_CREDENTIALS = 'Las credenciales requieren USB o un enlace directo protegido.'
BACKUP_QUEUE = 'node_remote_backup'
BACKUP_PREPARATION_FAILED = 'No se pudo preparar el comprobante de la copia de configuración.'


def _unique_object(fields):
    result = {}
    for name, value in fields:
        if name in result:
            raise ValueError('configuration_duplicate_field')
        result[name] = value
    return result


def _credential_fields(config):
    if not isinstance(config, dict):
        raise ValueError('configuration_invalid')
    for path, fields in (
            (('transport', 'lora', 'security'), ('key',)),
            (('lora', 'security'), ('key',)),
            (('transport', 'nbiot'), ('apn_user', 'apn_pass', 'mqtt_user', 'mqtt_pass')),
            (('transport', 'mqtt'), ('user', 'password'))):
        value = config
        for name in path:
            value = value.get(name) if isinstance(value, dict) else None
        if isinstance(value, dict):
            for field in fields:
                if field in value:
                    yield value, field


def read_public_config(text):
    config = json.loads(text, object_pairs_hook=_unique_object)
    for obj, field in _credential_fields(config):
        del obj[field]
    return json.dumps(config, ensure_ascii=False, separators=(',', ':'))


def public_configuration_hash(text):
    public = json.loads(read_public_config(text))
    encoded = json.dumps(public, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def has_credentials(text):
    config = json.loads(text, object_pairs_hook=_unique_object)
    return any(obj[field] not in (None, '') for obj, field in _credential_fields(config))


def _backup_scope(service):
    gateway = service.buf.conn.execute('SELECT uid FROM identity_bindings WHERE origin=255 AND conflict=0').fetchone()
    if not gateway:
        return None
    from mqtt_identity_service import CloudError, api_configuration

    try:
        deployment = api_configuration().deployment_id
    except CloudError:
        deployment = None
    if not deployment:
        deployment = getattr(getattr(service, 'mqtt', None), 'deployment', None) or gateway[0]
    return (deployment, gateway[0]) if identity.valid_uid(deployment) else None


def tracked_commit(service, push_id, origin, payload):
    manager = getattr(service, 'remote_backups', None)
    if manager is None:
        return b'', None
    c = service.buf.conn
    operation = manager.operation_for_push(c, push_id)
    if operation is None:
        return b'', None
    scope = _backup_scope(service)
    binding = c.execute('SELECT uid FROM identity_bindings WHERE origin=? AND conflict=0', (origin,)).fetchone()
    if not scope or not binding or identity.operations_blocked(c, origin):
        raise ValueError('config_backup_target_invalid')
    from node_remote_backup import Target

    target = Target(scope[0], scope[1], origin, binding[0])
    return manager.prepare_commit(target, operation, payload), target.device_uid


def backup_due(service, transport, now):
    manager = getattr(service, 'remote_backups', None)
    if manager is None:
        return None
    checks = getattr(service, '_remote_backup_checks', None)
    if checks is None:
        checks = service._remote_backup_checks = {}
    if now < checks.get(transport, 0):
        return None
    checks[transport] = now + 1
    try:
        scope = _backup_scope(service)
        if scope:
            job = manager.next_due(*scope, transport=transport, conn=service.buf.conn)
            if job and backup_current(service, job):
                return job
            conn = service.buf.conn
            route_now = manager.clock()
            for target, previous in manager.recovery_targets(*scope, conn=conn):
                reachable = node_commands.route(conn, target.node_id, transport, route_now)
                if reachable is None or any(identity.operations_blocked(conn, hop) for hop in reachable[0]):
                    continue
                if previous == 'lora' and transport == 'lora' and getattr(getattr(service, 'mqtt', None), 'connected', False):
                    cellular = node_commands.route(conn, target.node_id, 'nbiot', route_now)
                    if cellular and not any(identity.operations_blocked(conn, hop) for hop in cellular[0]):
                        continue
                job = manager.start_recovery(target, transport)
                if job:
                    return job
    except (ValueError, sqlite3.Error):
        LOG.warning('event=config_backup.queue_unavailable transport=%s', transport)
    return None


def backup_current(service, job):
    target, _, _ = job
    c = service.buf.conn
    binding = c.execute('SELECT uid FROM identity_bindings WHERE origin=? AND conflict=0', (target.node_id,)).fetchone()
    return (binding == (target.device_uid,) and _backup_scope(service) == (target.deployment_id, target.gateway_uid)
            and not identity.operations_blocked(c, target.node_id))


def backup_query(service, job, request_id, mask):
    target, operation, push = job
    if push is None:
        return service.remote_backups.build_recovery_get(target, operation, request_id, mask)
    return service.remote_backups.build_get(target, operation, request_id, mask)


def finish_backup_query(service, job, request_id, sealed=None):
    if sealed is None:
        return _finish_backup_query(service, job, request_id, None)

    def store():
        from node_remote_backup import radio_preparation
        with radio_preparation():
            _finish_backup_query(service, job, request_id, sealed)

    # La respuesta ya está completa. Solo se vuelve a intentar su registro local.
    service._save_radio_event(f'backup_response_{job[0].node_id}_{request_id}', store)


def _finish_backup_query(service, job, request_id, sealed):
    target, operation, push = job
    manager = service.remote_backups
    try:
        if sealed is not None and backup_current(service, job):
            if push is None:
                manager.accept_recovery(target, operation, request_id, sealed)
            else:
                manager.accept_response(target, operation, request_id, sealed)
            return
    except ValueError as error:
        if isinstance(error.__context__, sqlite3.Error):
            raise error.__context__
        LOG.warning('event=config_backup.response_invalid origin=%d', target.node_id)
    try:
        if push is None:
            manager.defer_recovery(target, operation, request_id)
        else:
            manager.defer(target, operation, request_id)
    except (ValueError, sqlite3.Error):
        LOG.warning('event=config_backup.retry_unavailable origin=%d', target.node_id)


def add_backup_fragment(op, idx, total, offset, chunk, limit):
    if (not 1 <= total <= 32 or not 0 <= idx < total or op.get('total', 0) not in (0, total)
            or not 1 <= len(chunk) <= limit or not 0 <= offset <= 32 * limit - len(chunk)):
        raise ValueError('config_backup_fragment_invalid')
    part = offset, bytes(chunk)
    if op['frags'].setdefault(idx, part) != part:
        raise ValueError('config_backup_fragment_conflict')
    op['total'] = total
    if len(op['frags']) != total:
        return None
    data = bytearray()
    for index in range(total):
        start, fragment = op['frags'][index]
        if start != len(data):
            raise ValueError('config_backup_fragment_offset_invalid')
        data.extend(fragment)
    return bytes(data)


def preempt_cellular_backup(service):
    operations = getattr(service, '_cellular_config', {})
    for key, op in list(operations.items()):
        if key[0] == BACKUP_QUEUE:
            del operations[key]
            finish_backup_query(service, op['backup'], op['token'])


def _send(service, op, frame_type, body):
    c = service.buf.conn
    if any(identity.operations_blocked(c, n) for n in op['path']):
        return False
    bound = {r[0]: r[1] for r in c.execute('SELECT origin,uid FROM identity_bindings')}
    if op['origin'] not in bound or op['publisher'] not in bound:
        return False
    if op.get('expected_uid', bound[op['origin']]) != bound[op['origin']]:
        return False
    message = dict(schema_version='4.0', deployment_id=service.mqtt.deployment,
                   destination_uid=bound[op['publisher']], target_uid=bound[op['origin']],
                   kind='config', frame_type=frame_type, body=body.hex(), path=op['path'],
                   expires=int(op['created'] + TIMEOUT_S))
    return service.mqtt.publish_command(op['publisher'], json.dumps(message, separators=(',', ':')))


def tick(service, now=None):
    if getattr(service,'_firmware_network_busy',False):
        return
    now = time.time() if now is None else now
    c = service.buf.conn
    operations = getattr(service, '_cellular_config', None)
    if operations is None:
        operations = service._cellular_config = {}
    for table in ('config_push', 'config_read'):
        rows = c.execute(f"SELECT id,origin,created_ts,route_json,publisher FROM {table} WHERE transport='nbiot' AND state NOT IN ('done','failed','cancelled') ORDER BY id").fetchall()
        for request_id, origin, created, route_json, publisher in rows:
            key = (table, request_id)
            if now > created + TIMEOUT_S or identity.operations_blocked(c, origin):
                with transaction(c):
                    c.execute(f"UPDATE {table} SET state='failed',updated_ts=?,detail=? WHERE id=?", (now, 'Sin confirmación por Red Mesh dentro del plazo.', request_id))
                operations.pop(key, None)
                LOG.warning('event=config_mesh.failed operation=%s id=%s origin=%s reason=expired_or_blocked', table, request_id, origin)
                continue
            preempt_cellular_backup(service)
            if getattr(service, 'cfg_rx', None) and service.cfg_rx.get('backup'):
                service.config_read_finish('failed', '')
            if any(getattr(service, k, None) for k in ('cfg_tx', 'cfg_rx', 'bcast', 'mig', 'quiet')):
                continue
            if not service.mqtt or not service.mqtt.connected:
                continue
            op = operations.get(key)
            if op is None:
                path = json.loads(route_json)
                if not valid_path(path, publisher, origin):
                    with transaction(c):
                        c.execute(f"UPDATE {table} SET state='failed',updated_ts=?,detail='Recorrido inválido.' WHERE id=?", (now, request_id))
                    continue
                op = dict(origin=origin, publisher=publisher, path=path, created=created,
                          next=0, token=secrets.randbits(32) or 1, mask=0, frags={})
                if table == 'config_push':
                    text, apply_at = c.execute('SELECT config,apply_at FROM config_push WHERE id=?', (request_id,)).fetchone()
                    try:
                        restricted = len(path) > 1 and has_credentials(text)
                    except (ValueError, TypeError):
                        with transaction(c):
                            c.execute("UPDATE config_push SET state='failed',updated_ts=?,detail='Configuración inválida.' WHERE id=?", (now, request_id))
                        continue
                    if restricted:
                        with transaction(c):
                            c.execute("UPDATE config_push SET state='failed',updated_ts=?,detail=? WHERE id=?",
                                      (now, UNPROTECTED_CREDENTIALS, request_id))
                        continue
                    data = text.encode('utf-8')
                    op.update(data=data, sha=hashlib.sha256(data).digest(), apply_at=apply_at or 0)
                    op['token'] = int.from_bytes(op['sha'][:4], 'little') or 1
                    op['total'] = (len(data) + FRAGMENT - 1) // FRAGMENT
                    if not 1 <= op['total'] <= 32:
                        with transaction(c):
                            c.execute("UPDATE config_push SET state='failed',updated_ts=?,detail='Configuración demasiado grande.' WHERE id=?", (now, request_id))
                        continue
                operations[key] = op
            if now < op['next']:
                continue
            if table == 'config_read':
                frame_type, body = 0x17, struct.pack('<II', op['token'], op['mask'])
                state = 'reading'
            else:
                missing = [i for i in range(op['total']) if not op['mask'] & (1 << i)]
                if missing:
                    idx = missing[0]
                    offset = idx * FRAGMENT
                    frame_type = 0x13
                    body = struct.pack('<IBBH', op['token'], idx, op['total'], offset) + op['data'][offset:offset + FRAGMENT]
                    state = 'sending'
                else:
                    frame_type = 0x15
                    body = protocol.config_commit_payload(op['token'], len(op['data']), op['sha'], op['apply_at'])
                    try:
                        suffix, uid = tracked_commit(service, request_id, origin, body)
                    except (ValueError, sqlite3.Error) as error:
                        cause = error.__context__ if isinstance(error, ValueError) else error
                        if isinstance(cause, sqlite3.Error):
                            raise cause
                        with transaction(c):
                            c.execute("UPDATE config_push SET state='failed',updated_ts=?,detail=? WHERE id=?",
                                      (now, BACKUP_PREPARATION_FAILED, request_id))
                        operations.pop(key, None)
                        return
                    body += suffix
                    if uid is not None:
                        op['expected_uid'] = uid
                    state = 'committing'
            sent = _send(service, op, frame_type, body)
            if sent is not False:
                op['next'] = now + RETRY_S
            if sent:
                with transaction(c):
                    c.execute(f'UPDATE {table} SET state=?,detail=? WHERE id=?', (state, 'Configuración mediante NB-IoT y recorrido de Red Mesh.', request_id))
                LOG.info('event=config_mesh.sent operation=%s id=%s origin=%s publisher=%s frame=%s', table, request_id, origin, publisher, frame_type)
            return
    _backup_tick(service, operations, now)


def _backup_tick(service, operations, now):
    if (any(key[0] != BACKUP_QUEUE for key in operations)
            or any(getattr(service, key, None) for key in ('cfg_tx', 'cfg_rx', 'bcast', 'mig', 'quiet'))
            or not getattr(service, 'mqtt', None) or not service.mqtt.connected):
        return
    if not operations:
        job = backup_due(service, 'nbiot', now)
        if job is None:
            return
        target, _, push_id = job
        if push_id is None:
            cellular = node_commands.route(service.buf.conn, target.node_id, 'nbiot', service.remote_backups.clock())
            if cellular is None:
                return
            path, publisher = cellular
        else:
            row = service.buf.conn.execute('SELECT publisher,route_json FROM config_push WHERE id=?', (push_id,)).fetchone()
            if row is None:
                return
            publisher, route_json = row
            try:
                path = json.loads(route_json)
            except (ValueError, TypeError):
                return
        if not valid_path(path, publisher, target.node_id):
            return
        operations[(BACKUP_QUEUE, push_id)] = dict(backup=job, origin=target.node_id, publisher=publisher, path=path,
            expected_uid=target.device_uid, created=now, next=0, token=secrets.randbits(32) or 1, frags={})
    key, op = next(iter(operations.items()))
    if now < op['next']:
        return
    if now >= op['created'] + 5 * RETRY_S or not backup_current(service, op['backup']):
        preempt_cellular_backup(service)
        return
    mask = sum(1 << idx for idx in op['frags'])
    try:
        query = backup_query(service, op['backup'], op['token'], mask)
    except (ValueError, sqlite3.Error) as error:
        cause = error.__context__ if isinstance(error, ValueError) else error
        if isinstance(cause, sqlite3.Error):
            raise cause
        preempt_cellular_backup(service)
        return
    if query is None:
        preempt_cellular_backup(service)
    elif _send(service, op, protocol.FRAME_CONFIG_GET, query) is not False:
        op['next'] = now + RETRY_S
        op['sent'] = True
    else:
        op['next'] = now + 1


def receive(service, publisher, result):
    try:
        body = bytes.fromhex(result.get('body', ''))
        frame_type = result.get('frame_type')
        if len(body) < 4:
            return
        token = struct.unpack_from('<I', body)[0]
        for (table, request_id), op in list(getattr(service, '_cellular_config', {}).items()):
            if (publisher != op['publisher'] or result.get('origin') != op['origin'] or token != op['token']
                    or time.time() > op['created'] + TIMEOUT_S):
                continue
            c = service.buf.conn
            if any(identity.operations_blocked(c, n) for n in op['path']):
                return
            target=c.execute('SELECT uid FROM identity_bindings WHERE origin=?',(op['origin'],)).fetchone()
            sender=c.execute('SELECT uid FROM identity_bindings WHERE origin=?',(publisher,)).fetchone()
            if not target or not sender or result.get('device_uid')!=target[0] or result.get('publisher_uid')!=sender[0]:
                return
            if table == BACKUP_QUEUE:
                if op.get('sent') and frame_type == protocol.FRAME_CONFIG_DATA and len(body) > 8:
                    try:
                        data = add_backup_fragment(op, *struct.unpack_from('<BBH', body, 4), body[8:], FRAGMENT)
                    except ValueError:
                        preempt_cellular_backup(service)
                    else:
                        if data is not None:
                            del service._cellular_config[(table, request_id)]
                            finish_backup_query(service, op['backup'], token, data)
                return
            complete = False
            with transaction(c):
                if table == 'config_push' and frame_type == 0x14 and len(body) == 9 and body[4] == op['total']:
                    c.execute('UPDATE config_push SET updated_ts=? WHERE id=?', (time.time(), request_id))
                    op['mask'] = struct.unpack_from('<I', body, 5)[0]
                    op['next'] = 0
                elif table == 'config_push' and frame_type == 0x16 and len(body) >= 5 and op['mask'] == (1 << op['total']) - 1:
                    c.execute('UPDATE config_push SET updated_ts=?,state=?,detail=? WHERE id=?',
                              (time.time(), 'done' if body[4] == 0 else 'failed',
                               ('' if body[4] == 0 else protocol.CFG_RESULT_NAMES.get(body[4], 'rejected') + ': ')
                               + body[5:].decode('utf-8', errors='replace'), request_id))
                    complete = True
                elif table == 'config_read' and frame_type == 0x16 and len(body)>=5 and body[4]!=0:
                    c.execute("UPDATE config_read SET updated_ts=?,state='failed',detail=? WHERE id=?",
                              (time.time(), 'El nodo rechazó la lectura de configuración: '+str(body[4]),request_id))
                    complete = True
                elif table == 'config_read' and frame_type == 0x18 and len(body) > 8:
                    idx, total, offset = struct.unpack_from('<BBH', body, 4)
                    if not 1 <= total <= 32 or idx >= total or offset != idx * FRAGMENT or len(body[8:]) > FRAGMENT or (idx < total-1 and len(body[8:])!=FRAGMENT):
                        return
                    if op.get('total', total) != total:
                        return
                    op['total'] = total
                    op['frags'][idx] = body[8:]
                    op['mask'] |= 1 << idx
                    service.buf.config_read_progress(request_id, len(op['frags']), total)
                    if len(op['frags']) == total:
                        data = b''.join(op['frags'][i] for i in range(total))
                        try:
                            text = read_public_config(data.decode('utf-8'))
                        except ValueError:
                            c.execute("UPDATE config_read SET state='failed',config=NULL,detail='El nodo devolvió una configuración inválida.' WHERE id=?",
                                      (request_id,))
                        else:
                            c.execute("UPDATE config_read SET state='done',config=?,detail='Configuración recibida por Red Mesh.' WHERE id=?", (text, request_id))
                        complete = True
                else:
                    return
            if complete:
                del service._cellular_config[(table, request_id)]
            LOG.info('event=config_mesh.response operation=%s id=%s origin=%s frame=%s', table, request_id, op['origin'], frame_type)
            return
    except (ValueError, TypeError, KeyError, struct.error):
        return


def _has_table(conn, table):
    return bool(conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone())


def configuration_result(conn, table, identifier, now):
    """La entrega de los fragmentos y la aplicación tras el reinicio son hechos distintos."""
    if table not in identity.ACTIVE_CONFIGURATION_STATES:
        raise ValueError('invalid_configuration_table')
    write = table == 'config_push'
    deferred = 'apply_at,NULL,NULL' if write else '0,received_fragments,total_fragments'
    row = conn.execute(f"""SELECT origin,state,detail,created_ts,updated_ts,transport,{deferred}
                            FROM {table} WHERE id=?""", (identifier,)).fetchone()
    if not row:
        return None
    origin, state, detail, created, updated, transport, apply_at, received, total = row
    if _has_table(conn, 'node_configuration_requests'):
        request = conn.execute("""SELECT device_uid,device_epoch,gateway_uid,gateway_epoch
            FROM node_configuration_requests WHERE kind=? AND job_id=?""", (table, identifier)).fetchone()
        if request and not conn.execute("""SELECT 1 FROM identity_bindings n JOIN identity_bindings g ON g.origin=255
            WHERE n.origin=? AND n.uid=? AND n.first_seen=? AND g.uid=? AND g.first_seen=?
            AND n.conflict=0 AND g.conflict=0""", (origin, *request)).fetchone():
            return None
    receipt = None
    if write and _has_table(conn, 'node_remote_backup_work'):
        receipt = conn.execute("""SELECT state,effective_hash FROM node_remote_backup_work
            WHERE push_id=? AND node_id=?""", (identifier, origin)).fetchone()
    code = None
    if receipt and receipt[0] in ('ack_pending', 'usb_captured', 'delivered') and receipt[1]:
        outcome = 'applied'
    elif receipt and receipt[0] in ('reverted', 'failed'):
        outcome, code = 'rejected', receipt[0]
    elif state in identity.ACTIVE_CONFIGURATION_STATES[table]:
        outcome = 'pending' if state == 'pending' else 'transferring'
    elif state == 'cancelled':
        outcome = 'cancelled'
    elif not write and state == 'done':
        outcome = 'received'
    elif state == 'done' and receipt and receipt[0] in ('waiting', 'pending', 'unknown') and (
            now < max(updated or created, apply_at or 0) + TIMEOUT_S):
        outcome = 'transferring'
    elif state == 'failed' and detail in ('Configuración inválida.', 'El nodo devolvió una configuración inválida.'):
        outcome, code = 'unconfirmed', 'invalid'
    elif state == 'failed' and (reason := configuration_rejection(detail)):
        outcome, code = 'rejected', reason
    else:
        outcome, code = 'unconfirmed', 'no_response'
    return dict(id=identifier, origin=origin, state=state, created_ts=created, updated_ts=updated,
                transport=transport, outcome=outcome, code=code, hace_s=round(now - (updated or created), 1),
                received_fragments=received, total_fragments=total, viva=outcome in ('pending', 'transferring'))
