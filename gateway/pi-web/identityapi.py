"""Comprobación de asignaciones y resolución explícita de conflictos."""
import hashlib
import json
from pathlib import Path
from contextlib import closing
import sqlite3
import sys
import time
from fastapi import APIRouter, HTTPException, Request
import netstatus
import cloud_runtime
import node_contract

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'pi-service'))
import identity
from sqlite_contention import gateway_connect

router=APIRouter(prefix='/api/identidad')


def require(conn,origin):
    reason=identity.operations_blocked(conn,origin)
    if reason:
        raise HTTPException(409,reason)


def deployment(conn):
    row=conn.execute('SELECT uid FROM identity_bindings WHERE origin=255').fetchone()
    if not row:
        raise HTTPException(503,'No se pudo consultar la identidad del gateway.')
    return cloud_runtime.settings().deployment_id or row[0]


def prepare(config_text,uid,operation_id=None,previous_origin=None):
    try:
        config=json.loads(config_text)
        node=config.get('node') if isinstance(config,dict) else None
        if not isinstance(node,dict): raise ValueError('Falta la identidad del nodo.')
        with closing(gateway_connect(netstatus.DB_PATH,timeout=2)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            root=deployment(c)
            if node.get('device_uid') not in (None, '', uid):
                raise ValueError('La configuración pertenece a otro equipo. Lee primero la configuración del Atom conectado por USB.')
            if node.get('deployment_id', '') not in ('', root):
                raise ValueError('La configuración pertenece a otro despliegue.')
            node['deployment_id']=root
            try:
                node_contract.validate(config, usb=True)
            except ValueError:
                raise HTTPException(400, 'node_configuration_invalid') from None
            encoded = node_contract.compact(config)
            origin = node.get('id')
            if type(previous_origin) is int and previous_origin != origin:
                if operation_id:
                    identity.prepare_address_change(c, operation_id, uid, previous_origin, origin,
                        hashlib.sha256(encoded.encode()).hexdigest(), node.get('type') == 'super_node')
                else:
                    identity.check_assignment(c, origin, uid, reserve=False)
            else:
                identity.check_assignment(c, origin, uid)
        return encoded
    except (ValueError,AttributeError) as exc:
        raise HTTPException(409,str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(503,'No se pudo comprobar la asignación del identificador.') from exc


@router.post('/configurar')
async def configure(request:Request):
    body=await request.json()
    if not isinstance(body,dict) or not isinstance(body.get('config'),str):
        raise HTTPException(400,'Configuración no válida.')
    config = prepare(body['config'], body.get('device_uid'), body.get('operation_id'), body.get('previous_origin'))
    candidate = json.loads(config)['node']
    previous = body.get('previous_origin')
    changing = type(previous) is int and previous != candidate['id']
    if changing and body.get('operation_id') and candidate.get('type') == 'super_node':
        import cloud_runtime
        from cloud_client import CloudError
        from starlette.concurrency import run_in_threadpool
        assignment = dict(operation_id=body['operation_id'], device_uid=body['device_uid'], previous_origin=previous,
                          node_id=candidate['id'], state='prepared')
        try:
            await run_in_threadpool(prepare_cellular_assignment, cloud_runtime.request, assignment)
        except (CloudError, ValueError) as exc:
            with closing(gateway_connect(netstatus.DB_PATH,timeout=2)) as c, c:
                identity.cancel_address_change(c, body['operation_id'], body['device_uid'], candidate['id'],
                                               hashlib.sha256(config.encode()).hexdigest())
            raise HTTPException(409,'mqtt_address_assignment_unconfirmed') from exc
    return {'config':config, 'renumbering':changing}


def prepare_cellular_assignment(request, assignment):
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        result = request('POST', 'devices/address-assignments', body=assignment, timeout=7)
        if result.get('operation_id') != assignment['operation_id'] or result.get('state') != 'prepared':
            break
        if result.get('policy_applied') is True:
            return
        time.sleep(1)
    raise ValueError('mqtt_address_assignment_unconfirmed')


@router.get('/estado')
def state():
    try:
        with netstatus._conn() as c:
            root=deployment(c)
            bindings=[dict(origin=r[0],device_uid=r[1],boot_id=r[2],conflict=bool(r[3]),last_seen=r[4],
                           catalog_mismatch=bool(r[5] and json.loads(r[5]).get('device_uid')!=r[1]))
                      for r in c.execute('''SELECT b.origin,b.uid,b.boot,b.conflict,b.last_seen,n.catalog_json
                          FROM identity_bindings b LEFT JOIN node_catalog n ON n.origin_id=b.origin''')]
            sightings=[dict(origin=r[0],device_uid=r[1],last_seen=r[2])
                       for r in c.execute('SELECT origin,uid,last_seen FROM identity_sightings')]
        return dict(deployment_id=root,bindings=bindings,sightings=sightings)
    except sqlite3.Error as exc:
        raise HTTPException(503,'No se pudo consultar el registro de identidades.') from exc


@router.post('/resolver')
async def resolve(request:Request):
    if request.headers.get('x-modulinkr-identity')!='1':
        raise HTTPException(403,'La resolución requiere una confirmación explícita.')
    body=await request.json()
    if not isinstance(body,dict): raise HTTPException(400,'Solicitud no válida.')
    origin,uid,reason=body.get('origin'),body.get('device_uid'),body.get('reason')
    if type(origin) is not int or not 1<=origin<=255 or not identity.valid_uid(uid) or not isinstance(reason,str) or not reason.strip() or len(reason)>500:
        raise HTTPException(400,'Indica el nodo, el equipo conservado y el motivo de resolución.')
    if body.get('disconnected_other_equipment') is not True:
        raise HTTPException(409,'Primero desconecta o cambia el ID del otro equipo y confirma esa acción.')
    with closing(gateway_connect(netstatus.DB_PATH,timeout=2)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        binding=c.execute('SELECT uid FROM identity_bindings WHERE origin=?',(origin,)).fetchone()
        if binding is None:
            raise HTTPException(409,'El número del nodo no está asignado.')
        old_uid=binding[0]
        expected_uid=body.get('expected_device_uid')
        if expected_uid is not None and expected_uid!=old_uid:
            raise HTTPException(409,'La asignación del nodo ha cambiado. Vuelve a revisar los equipos.')
        if uid != old_uid:
            if origin == 255:
                raise HTTPException(409,'Solo se puede conservar la identidad del gateway que sirve este visor.')
            raise HTTPException(409, 'node_configuration_replacement_confirmation_required')
        if identity.node_replacement_pending(c, origin):
            raise HTTPException(409, 'node_configuration_replacement_conflict')
        row=c.execute('SELECT boot FROM identity_sightings WHERE origin=? AND uid=?',(origin,uid)).fetchone()
        if not row:
            raise HTTPException(409,'El equipo seleccionado no ha anunciado esa identidad.')
        now=time.time()
        c.execute('UPDATE identity_bindings SET boot=?,conflict=0,last_seen=? WHERE origin=?',(row[0] if origin==255 else 0,now,origin))
        c.execute('UPDATE identity_incidents SET active=0,updated=? WHERE origin=? AND kind IN (?,?,?,?)',
                  (now,origin,'node_conflict','gateway_conflict','unverified','catalog_mismatch'))
        c.execute('INSERT INTO identity_resolutions(origin,uid,reason,created) VALUES(?,?,?,?)',
                  (origin,uid,reason.strip(),now))
        c.execute('DELETE FROM node_status WHERE origin=?',(origin,))
        c.execute('DELETE FROM nbiot_last WHERE origin=?',(origin,))
        c.execute('DELETE FROM nbiot_captures WHERE origin=?',(origin,))
        c.execute('DELETE FROM delivery_routes WHERE origin=?',(origin,))
    return {'resolved':True,'origin':origin,'device_uid':uid,'detail':'Reinicia los nodos que hayan detectado el conflicto entre gateways.' if origin==255 else 'Vuelve a registrar el equipo antes de enviar operaciones.'}
