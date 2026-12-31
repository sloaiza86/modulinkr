"""API de acciones Modbus declaradas y operaciones persistidas en el gateway."""
import json
from ipaddress import IPv4Address
import logging
from contextlib import closing
import sqlite3
import subprocess
import sys
import time
import math
import os
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
import netstatus
import identityapi
import maintenanceapi
import modbus_queue

sys.path.insert(0,str(Path(__file__).resolve().parent.parent / 'pi-service'))
from modbus_command import ACTIVE, encode_request, validate_value
from sqlite_contention import gateway_connect

router=APIRouter(prefix='/api/comandos')
LOG = logging.getLogger('modulinkr.commands')
BACNET_RETRY_WINDOW_SECONDS = 30


def queue_action(conn, origin, target_uid, action, value, now, busy, *, deadline=None):
    if modbus_queue.has_pending_command(conn, origin, now):
        raise busy('Este nodo tiene una escritura pendiente de resultado.')
    if modbus_queue.has_pending_request(conn, origin, now):
        raise busy('Este nodo tiene una solicitud Modbus pendiente de resultado.')
    previous = conn.execute('SELECT MAX(id) FROM modbus_commands').fetchone()[0] or 0
    request_id = max(int(now), previous + 1)
    expires = int(now) + 300 if deadline is None else min(deadline, int(now) + 300)
    encoded = encode_request(request_id, expires, action, value)
    conn.execute('''INSERT INTO modbus_commands(id,origin,device_uid,device,action,action_json,
                    value_json,body,created,expires,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                 (request_id,origin,target_uid,action['device'],action['id'],json.dumps(action,allow_nan=False),
                  json.dumps(value,allow_nan=False),encoded,now,expires,now))
    return request_id


def catalog(origin):
    with netstatus._conn() as c:
        row=c.execute('SELECT catalog_json FROM node_catalog WHERE origin_id=?',(origin,)).fetchone()
    if not row:
        raise HTTPException(404,'El nodo no tiene un catálogo disponible.')
    return json.loads(row[0])


def catalog_matches_binding(conn, origin, device_uid):
    return bool(device_uid and conn.execute(
        'SELECT 1 FROM identity_bindings WHERE origin=? AND uid=?',(origin,device_uid)
    ).fetchone())


def observed_actions(cat, sample):
    payload = json.loads(sample['reads_json']) if sample else {}
    values = payload.get('v', []) if isinstance(payload, dict) else payload
    statuses = (payload.get('st') or []) if isinstance(payload, dict) else []
    actions = []
    for definition in cat.get('writes', []):
        action = dict(definition)
        channels = action.get('read_channels', [])
        good = bool(channels) and all(i < len(values) and type(values[i]) in (int,float) and math.isfinite(values[i])
            and (i >= len(statuses) or not (statuses[i] & 15)) for i in channels)
        read = [values[i] for i in channels] if good else None
        if read is not None:
            if action['function'] in ('write_single_coil', 'write_multiple_coils'):
                read = [bool(v) for v in read] if all(v in (0, 1) for v in read) else None
            if read is not None and len(read) == 1 and action['function'] != 'write_multiple_coils':
                read = read[0]
            elif read is not None and action['type'] is not None:
                read = read[0]
        action['observed'] = dict(value=read, captured=sample['ts'] if sample and read is not None else None,
                                  received=sample['t_recv'] if sample and read is not None else None)
        if len(channels)==1 and channels[0]<len(cat.get('reads',[])) and not action.get('ui',{}).get('advanced') and action.get('ui',{}).get('kind','number')=='number':
            action['display_name']=cat['reads'][channels[0]].get('name') or action['name']
        actions.append(action)
    return actions


def verify_operation(operation, action):
    observed = action.get('observed', {}) if action else {}
    operation['verification'] = 'unavailable'
    if operation.get('verification_conflict'):
        operation.update(verification='sample_conflict', detail='La lectura usada para verificar esta escritura tiene datos en conflicto.')
        return
    if operation.get('verified_ts') is not None:
        operation.update(verification='verified', observed=json.loads(operation['verified_value_json']),
                         observed_at=operation['verified_ts'])
        return
    if not action or not action.get('read_channels'):
        return
    operation['verification'] = 'pending'
    previous = operation['action_info']
    if previous.get('signature') != action.get('signature') or previous.get('read_channels') != action.get('read_channels') or previous.get('read_signature') != action.get('read_signature'):
        operation['verification'] = 'catalog_changed'
        return
    if operation['state'] != 'confirmed' or observed.get('value') is None or not observed.get('captured') or observed['captured'] <= operation['updated']:
        return
    expected = operation['value']
    if action.get('function') == 'write_multiple_coils' and type(expected) is bool:
        expected = [expected]
    value = observed['value']
    if type(expected) in (int, float) and type(value) in (int, float):
        tolerance = max(1e-5, abs(expected)*2e-7) if action.get('type') == 'float32' else 1e-5
        matches = math.isclose(value, expected, rel_tol=0, abs_tol=tolerance)
    else:
        matches = value == expected
    operation.update(verification='verified' if matches else 'different', observed=value,
                     observed_at=observed['captured'])


def reading_period(conn, origin, now):
    try:
        binding=conn.execute('SELECT first_seen,conflict,boot FROM identity_bindings WHERE origin=?',(origin,)).fetchone()
        if not binding or binding[1] or not binding[2]:
            return None
        resolution=conn.execute('SELECT MAX(created) FROM identity_resolutions WHERE origin=?',(origin,)).fetchone()[0]
        since=max(binding[0],resolution or 0)
        row=conn.execute("SELECT config,created_ts,updated_ts FROM config_read WHERE origin=? AND state='done' AND created_ts>=? AND updated_ts<=? ORDER BY updated_ts DESC,id DESC LIMIT 1",(origin,since,now)).fetchone()
        if not row or conn.execute('SELECT 1 FROM config_push WHERE origin=? AND created_ts>=? LIMIT 1',(origin,row[1])).fetchone():
            return None
        config=json.loads(row[0])
        node=config.get('node',{})
        root=conn.execute('SELECT uid FROM identity_bindings WHERE origin=255').fetchone()
        if node.get('id')!=origin or not root or node.get('deployment_id') not in (None,'',root[0]):
            return None
        interval=config.get('transport',{}).get('lora',{}).get('send_interval_ms')
        if type(interval) is not int or not 100<=interval<=4294967295:
            return None
        return dict(interval_ms=interval,confirmed_at=row[2],source='config_read')
    except (sqlite3.Error,ValueError,TypeError,AttributeError):
        return None


def _latest_sample(conn, origin, uid, tag, now):
    # Un conflicto descarta la muestra antes de elegir la última de cada medio.
    return conn.execute('''WITH radio AS (
        SELECT ts,t_recv,reads_json,boot_id,seq FROM buffer b
        WHERE origin_id=:origin AND device_uid=:uid AND catalog_tag=:tag
          AND ts>0 AND ts<=:now AND json_valid(reads_json) AND NOT EXISTS (
            SELECT 1 FROM sample_identity_conflicts x WHERE
            (x.origin,x.device_uid,x.boot_id,x.ts,x.seq) = (b.origin_id,b.device_uid,b.boot_id,b.ts,b.seq))
        ORDER BY ts DESC,boot_id DESC,t_recv DESC,seq DESC LIMIT 1
    ), cellular AS (
        SELECT captured_ts AS ts,recv_ts AS t_recv,reads_json,
            json_extract(reads_json,'$.boot_id') AS boot_id,json_extract(reads_json,'$.seq') AS seq
        FROM nbiot_last WHERE origin=:origin AND captured_ts>0 AND captured_ts<=:now
          AND CASE WHEN json_valid(reads_json) THEN
            json_extract(reads_json,'$.device_uid')=:uid AND json_extract(reads_json,'$.catalog_tag')=:tag
            ELSE 0 END
    )
        SELECT * FROM radio UNION ALL SELECT * FROM cellular WHERE NOT EXISTS (
            SELECT 1 FROM sample_identity_conflicts x WHERE
            (x.origin,x.device_uid,x.boot_id,x.ts,x.seq) =
            (:origin,:uid,cellular.boot_id,cellular.ts,cellular.seq))
        ORDER BY ts DESC,boot_id DESC,t_recv DESC,seq DESC LIMIT 1''',
        dict(origin=origin, uid=uid, tag=tag, now=now)).fetchone()


@router.get('/nodos/{origin}')
def node_control(origin: int):
    cat=catalog(origin)
    state=netstatus.network_state()
    node=next((n for n in state['nodes'] if n['origin']==origin),None)
    catalog_uid=cat.get('device_uid')
    with netstatus._conn() as c:
        identity_reason=__import__('identity').operations_blocked(c,origin)
        if not identity_reason and not catalog_matches_binding(c,origin,catalog_uid):
            identity_reason='El catálogo no corresponde al equipo identificado. Espera su registro.'
    unavailable=identity_reason
    unavailable_reason='identity' if identity_reason else None
    if unavailable:
        pass
    elif not cat.get('write_capable'):
        unavailable='El nodo necesita firmware con control Modbus y anunciar su catálogo actualizado.'
        unavailable_reason='catalog'
    elif not state.get('service_online'):
        unavailable='El servicio de comunicaciones del gateway no está disponible.'
        unavailable_reason='service'
    elif not node or not node.get('delivery_online'):
        unavailable='No hay una vía de entrega disponible para este nodo.'
        unavailable_reason='delivery'
    try:
        with netstatus._conn() as c:
            c.row_factory=sqlite3.Row
            history=[dict(r) for r in c.execute('SELECT id,device_uid,device,action,action_json,value_json,state,created,updated,expires,transport,detail,modbus_status,exception,verified_ts,verified_value_json,verification_conflict FROM modbus_commands WHERE origin=? ORDER BY id DESC LIMIT 20',(origin,))]
            sample = _latest_sample(c, origin, catalog_uid, cat.get('catalog_tag'), time.time())
    except sqlite3.OperationalError as exc:
        raise HTTPException(503,'Actualiza el servicio del gateway para habilitar el control Modbus.') from exc
    now=time.time()
    if sample:
        sample_data=json.loads(sample['reads_json'])
        if isinstance(sample_data,dict) and (
            sample_data.get('catalog_tag',cat.get('catalog_tag'))!=cat.get('catalog_tag')
            or sample_data.get('device_uid',catalog_uid)!=catalog_uid):
            sample=None
    actions=observed_actions(cat, None if identity_reason else sample)
    for item in history:
        item['value']=json.loads(item.pop('value_json'))
        item['action_info']=json.loads(item.pop('action_json'))
        if item['state'] in ACTIVE and item['expires']+30<now:
            item.update(state='unconfirmed',detail='Sin confirmación del nodo.')
        action=None
        if not identity_reason and item['device_uid']==catalog_uid:
            if item['action_info'].get('integration_catalog_tag',cat.get('catalog_tag'))==cat.get('catalog_tag'):
                action=next((a for a in actions if a.get('device')==item['device'] and a['id']==item['action']),None)
        newer=any(o['id']>item['id'] and o['device_uid']==item['device_uid'] and o['device']==item['device'] and
                  action and (action['observed'].get('captured') or 0)>=o['created'] for o in history)
        if newer and item['verified_ts'] is None:
            item['verification']='superseded'
        else:
            verify_operation(item,action)
        if item['verification']=='verified' and item['verified_ts'] is None:
            with closing(gateway_connect(netstatus.DB_PATH,timeout=2)) as c, c:
                write = c.execute('''UPDATE modbus_commands SET verified_ts=?,verified_value_json=?,
                    verified_boot_id=?,verified_seq=? WHERE id=? AND verified_ts IS NULL AND NOT EXISTS (
                    SELECT 1 FROM sample_identity_conflicts WHERE origin=? AND device_uid=? AND boot_id=? AND ts=? AND seq=?)''',
                    (item['observed_at'],json.dumps(item['observed'],allow_nan=False),sample['boot_id'],sample['seq'],item['id'],
                     origin,catalog_uid,sample['boot_id'],sample['ts'],sample['seq']))
                if not write.rowcount:
                    item.update(verification='pending', observed=None, observed_at=None)
    with netstatus._conn() as c:
        period=reading_period(c,origin,now)
    return dict(origin=origin,actions=actions,unavailable=unavailable,unavailable_reason=unavailable_reason,operations=history,
                generated_at=now,reading_period=period,
                catalog_identity=dict(device_uid=cat.get('device_uid'),tag=cat.get('catalog_tag')))


@router.post('/nodos/{origin}')
def write_action(origin: int, body: dict, request: Request):
    if request.headers.get('x-modulinkr-command')!='1':
        raise HTTPException(403,'Confirma la acción desde el control del nodo.')
    if type(origin) is not int or not 1<=origin<=254:
        raise HTTPException(400,'Nodo destino inválido.')
    if set(body)!={'device','action','value'}:
        raise HTTPException(400,'La orden requiere dispositivo, acción y valor.')
    control=node_control(origin)
    if control['unavailable']:
        raise HTTPException(409,control['unavailable'])
    action=next((a for a in control['actions'] if a.get('device')==body['device'] and a.get('id')==body['action']),None)
    if type(body['device']) is not int or action is None:
        raise HTTPException(400,'La acción no está declarada en este dispositivo.')
    action={k:v for k,v in action.items() if k not in ('observed','display_name')}
    try:
        validate_value(action,body['value'])
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    maintenanceapi.check_operations(include_commands=False)
    now=time.time()
    try:
        with closing(gateway_connect(netstatus.DB_PATH,timeout=2)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            identityapi.require(c,origin)
            # Un catálogo sustituido entre la confirmación y el encolado exige revisar la acción.
            row=c.execute('SELECT catalog_json FROM node_catalog WHERE origin_id=?',(origin,)).fetchone()
            current=json.loads(row[0]) if row else {}
            target_uid=current.get('device_uid')
            if control['catalog_identity']['device_uid']!=target_uid or not catalog_matches_binding(c,origin,target_uid):
                raise HTTPException(409,'El equipo cambió. Revisa la acción antes de enviarla.')
            expected_headers=(('x-modulinkr-action-signature',action.get('signature')),
                              ('x-modulinkr-read-signature',action.get('read_signature',0)),
                              ('x-modulinkr-device-uid',current.get('device_uid')),
                              ('x-modulinkr-catalog-tag',current.get('catalog_tag')))
            if any(request.headers.get(header) is not None and request.headers.get(header)!=str(value)
                   for header,value in expected_headers):
                raise HTTPException(409,'El catálogo cambió. Revisa la acción antes de enviarla.')
            if action not in current.get('writes',[]):
                raise HTTPException(409,'El catálogo cambió. Revisa la acción antes de enviarla.')
            request_id = queue_action(c, origin, target_uid, action, body['value'], now, lambda reason: HTTPException(409, reason))
        return dict(id=request_id,state='queued')
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    except (sqlite3.Error,OverflowError) as exc:
        raise HTTPException(503,'No se pudo registrar la escritura en el gateway.') from exc


def _recent_bacnet_request(connection, ident, now):
    return connection.execute('''SELECT command_id FROM bacnet_transactions
        WHERE peer=? AND port=? AND invoke_id=? AND point_key=? AND value_json=? AND accepted_at>?''',
        (*ident, now - BACNET_RETRY_WINDOW_SECONDS)).fetchone()


def _bacnet_gateway_state():
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        status = netstatus.gateway_link_state()
        return status['service_online'] and status['lora_link']
    reply = subprocess.run(['systemctl', 'is-active', 'modulinkr-gateway.service', 'modulinkr-radio-restore.timer'],
                           capture_output=True, text=True, timeout=2)
    status = reply.stdout.splitlines()
    return len(status) == 2 and status[0] == 'active' and status[1] in ('inactive', 'unknown')


def _bacnet_write_allowed(settings, address, listener):
    from bacnet_points import write_peer_allowed

    if listener is not None:
        interface, port = listener
        selected = settings['interfaces']
        if settings['udp_port'] != port or selected is not None and interface not in selected:
            return False
    return write_peer_allowed(settings, address)


def bacnet_write(db_path, point_key, value, peer, invoke_id, now, *, listener=None):
    """Encarga una escritura declarada y admite reintentos de la misma transacción BACnet."""
    from bacnet_points import BacnetError, validate_selected

    address, port = peer
    try:
        address = str(IPv4Address(address))
        value_json = json.dumps(value, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        raise BacnetError('bacnet_value_invalid', 400) from None
    if type(port) is not int or not 1 <= port <= 65535 or type(invoke_id) is not int or not 0 <= invoke_id <= 255:
        raise BacnetError('bacnet_write_denied', 403)
    ident = (address, port, invoke_id, point_key, value_json)
    try:
        with closing(gateway_connect(Path(db_path).absolute().as_uri() + '?mode=rw', uri=True, timeout=2)) as connection, connection:
            settings, point = validate_selected(connection, point_key)
            if not _bacnet_write_allowed(settings, address, listener) or point['direction'] != 'write':
                raise BacnetError('bacnet_write_denied', 403)
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name='bacnet_transactions'").fetchone():
                previous = _recent_bacnet_request(connection, ident, now)
                if previous:
                    return dict(id=previous[0], state='queued')
            origin = point['origin']
            control = node_control(origin)
            if control['unavailable']:
                raise BacnetError('bacnet_point_unavailable', 409)
            if not _bacnet_gateway_state() or maintenanceapi.pending():
                raise BacnetError('bacnet_node_busy', 409)
            connection.execute('BEGIN IMMEDIATE')
            settings, current = validate_selected(connection, point_key)
            if not _bacnet_write_allowed(settings, address, listener):
                raise BacnetError('bacnet_write_denied', 403)
            if (current['origin'], current['device_uid'], current['catalog_tag']) != (
                    origin, control['catalog_identity']['device_uid'], control['catalog_identity']['tag']):
                raise BacnetError('bacnet_point_unavailable', 409)
            action = current['action']
            validate_value(action, value)
            connection.execute('''CREATE TABLE IF NOT EXISTS bacnet_transactions (
                peer TEXT NOT NULL, port INTEGER NOT NULL, invoke_id INTEGER NOT NULL, point_key TEXT NOT NULL,
                value_json TEXT NOT NULL, command_id INTEGER NOT NULL, accepted_at REAL NOT NULL,
                PRIMARY KEY(peer,port,invoke_id,point_key,value_json))''')
            connection.execute('DELETE FROM bacnet_transactions WHERE accepted_at<=?', (now - BACNET_RETRY_WINDOW_SECONDS,))
            previous = _recent_bacnet_request(connection, ident, now)
            if previous:
                return dict(id=previous[0], state='queued')
            maintenanceapi.check_operations(include_commands=False)
            request_id = queue_action(connection, origin, current['device_uid'], action, value, now,
                                      lambda _: BacnetError('bacnet_node_busy', 409))
            connection.execute('INSERT INTO bacnet_transactions VALUES(?,?,?,?,?,?,?)', (*ident, request_id, now))
        LOG.info('event=command.bacnet_queued id=%s origin=%s', request_id, origin)
        return dict(id=request_id, state='queued')
    except HTTPException as error:
        raise BacnetError('bacnet_node_busy' if error.status_code == 409 else 'bacnet_gateway_unavailable',
                          409 if error.status_code == 409 else 503) from None
    except (ValueError, OverflowError):
        raise BacnetError('bacnet_value_invalid', 400) from None
    except (sqlite3.Error, OSError, subprocess.SubprocessError):
        raise BacnetError('bacnet_gateway_unavailable', 503) from None
