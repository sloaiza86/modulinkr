"""Alta MQTT autorizada desde la sesión de configuración USB."""
import hashlib
import json
import re
from contextlib import closing
import sqlite3
import time
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.x509.oid import NameOID
from fastapi import APIRouter, HTTPException, Request

import cloud_runtime
from cloud_client import CloudError
from dataapi import api_error
import identityapi
import netstatus
from sqlite_contention import gateway_connect

router = APIRouter(prefix='/api/mqtt/devices')


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS mqtt_device_enrollments(
        request_id TEXT PRIMARY KEY, device_uid TEXT NOT NULL, publisher_id INTEGER NOT NULL,
        fingerprint TEXT NOT NULL, expires_at TEXT NOT NULL, state TEXT NOT NULL, updated_at REAL NOT NULL)''')


def local_replacement(node, device_uid):
    try:
        with closing(gateway_connect(netstatus.DB_PATH, timeout=2)) as conn, conn:
            conn.execute('BEGIN')
            if identityapi.deployment(conn) != node['deployment_id']:
                raise HTTPException(409, {'code': 'mqtt_binding_conflict'})
            row = conn.execute('''SELECT b.uid,b.conflict,r.id,r.replaced_uid FROM identity_bindings b
                        LEFT JOIN identity_resolutions r ON r.origin=b.origin AND r.uid=b.uid AND r.replaced_uid IS NOT NULL
                        WHERE b.origin=? ORDER BY r.id DESC LIMIT 1''', (node['id'],)).fetchone()
            if row is None or row[:2] != (device_uid, 0):
                raise HTTPException(409, {'code': 'mqtt_binding_conflict'})
            if row[2] is not None:
                return {'resolution_id': row[2], 'previous_device_uid': row[3]}
    except sqlite3.Error:
        raise HTTPException(503, {'code': 'mqtt_enrollment_unavailable'}) from None
    return None


async def body_of(request, keys, limit=32768):
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > limit:
            raise HTTPException(413, {'code': 'mqtt_enrollment_too_large'})
    try:
        body = json.loads(content)
        if not isinstance(body, dict) or set(body) != set(keys): raise ValueError()
        return body
    except (ValueError, UnicodeError):
        raise HTTPException(400, {'code': 'mqtt_enrollment_invalid'}) from None


def enroll(body, actor):
    try:
        identifier = UUID(body['request_id']).hex
        if not re.fullmatch('[0-9a-f]{12}', body['device_uid']) or not isinstance(body['config'], str) or len(body['config']) > 16384:
            raise ValueError()
        prepared = json.loads(identityapi.prepare(body['config'], body['device_uid']))
        node = prepared['node']; mqtt = prepared['transport']['mqtt']
        if prepared['schema_version'] != '3.8' or node['type'] != 'super_node' or mqtt.get('tls') is not True or mqtt.get('authentication') != 'client_certificate':
            raise ValueError()
        csr = x509.load_pem_x509_csr(body['csr'].encode())
        if not csr.is_signature_valid or csr.subject != x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-' + body['device_uid'])]):
            raise HTTPException(409, {'code': 'mqtt_identity_csr_mismatch'})
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(400, {'code': 'mqtt_enrollment_invalid'}) from None
    try:
        endpoint = cloud_runtime.request('GET', 'mqtt/endpoint')
        if (mqtt['host'] != endpoint['host'] or mqtt['port'] != endpoint['port'] or
                endpoint.get('deployment_id') != node['deployment_id']):
            raise HTTPException(409, {'code': 'mqtt_configuration_invalid'})
        outgoing = {'request_id': identifier, 'device_uid': body['device_uid'], 'publisher_id': node['id'], 'csr': body['csr']}
        replacement = local_replacement(node, body['device_uid'])
        if replacement is not None:
            outgoing['replacement'] = replacement
        result = cloud_runtime.request('POST', 'devices/enrollments', actor=actor, timeout=45, body=outgoing)
    except CloudError as error:
        raise api_error(error) from None
    if result.get('device_uid') != body['device_uid'] or result.get('request_id') != identifier or not re.fullmatch('[0-9a-f]{64}', result.get('fingerprint', '')):
        raise HTTPException(502, {'code': 'mqtt_enrollment_response_invalid'})
    with closing(gateway_connect(netstatus.DB_PATH, timeout=2)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        initialize(conn)
        conn.execute('INSERT INTO mqtt_device_enrollments VALUES(?,?,?,?,?,?,?) '
            'ON CONFLICT(request_id) DO UPDATE SET updated_at=excluded.updated_at',
            (identifier, body['device_uid'], node['id'], result['fingerprint'], result['expires_at'], 'issued', time.time()))
    return result


@router.post('/enrollments')
async def enroll_device(request: Request):
    subject = getattr(request.state, 'identity_subject', None)
    if not isinstance(subject, str) or not subject:
        raise HTTPException(403, {'code': 'operator_session_required'})
    body = await body_of(request, ('request_id', 'device_uid', 'config', 'csr'))
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(enroll, body, hashlib.sha256(subject.encode()).hexdigest())


@router.post('/identity-installations')
async def confirm_installation(request: Request):
    body = await body_of(request, ('device_uid', 'publisher_id', 'fingerprint', 'state'), limit=1024)
    if (not isinstance(body['device_uid'], str) or not re.fullmatch('[0-9a-f]{12}', body['device_uid']) or
            type(body['publisher_id']) is not int or not 1 <= body['publisher_id'] <= 254 or
            not isinstance(body['fingerprint'], str) or not re.fullmatch('[0-9a-f]{64}', body['fingerprint']) or body['state'] not in ('installed', 'connected')):
        raise HTTPException(400, {'code': 'mqtt_identity_installation_unconfirmed'})
    from starlette.concurrency import run_in_threadpool
    try:
        checked = await run_in_threadpool(cloud_runtime.request,'POST','devices/identity-checks',
            body={key:body[key] for key in ('device_uid','publisher_id','fingerprint')})
    except CloudError as error:
        raise api_error(error) from None
    if checked.get('state') != 'valid':
        raise HTTPException(409, {'code': 'mqtt_identity_revoked' if checked.get('state')=='revoked' else 'mqtt_identity_installation_unconfirmed'})
    with closing(gateway_connect(netstatus.DB_PATH, timeout=2)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        initialize(conn)
        count = conn.execute('UPDATE mqtt_device_enrollments SET state=?,publisher_id=?,updated_at=? WHERE device_uid=? AND fingerprint=?',
            (body['state'], body['publisher_id'], time.time(), body['device_uid'], body['fingerprint'])).rowcount
        if not count:
            # La renovación por MQTT puede haber cambiado la huella desde la última conexión USB.
            conn.execute('INSERT INTO mqtt_device_enrollments VALUES(?,?,?,?,?,?,?)',
                (uuid4().hex,body['device_uid'],body['publisher_id'],body['fingerprint'],'',body['state'],time.time()))
    return {'state': body['state'], 'device_uid': body['device_uid'], 'fingerprint': body['fingerprint']}


@router.post('/identity-checks')
async def check_identity(request: Request):
    body = await body_of(request, ('device_uid', 'publisher_id', 'fingerprint'), limit=1024)
    if (not isinstance(body['device_uid'], str) or not re.fullmatch('[0-9a-f]{12}', body['device_uid']) or
            not isinstance(body['fingerprint'], str) or not re.fullmatch('[0-9a-f]{64}', body['fingerprint']) or
            type(body['publisher_id']) is not int or not 1 <= body['publisher_id'] <= 254):
        raise HTTPException(400, {'code': 'mqtt_enrollment_invalid'})
    from starlette.concurrency import run_in_threadpool
    try:
        return await run_in_threadpool(cloud_runtime.request, 'POST', 'devices/identity-checks', body=body)
    except CloudError as error:
        raise api_error(error) from None
