"""Entrega de paquetes mediante la identidad de Gateway de la API central."""

import json
import logging
import os
from pathlib import Path
import re
import socket
import time

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse
import httpx

from .context import current_gateway, principal
from .errors import ApiError
from .user_routes import bearer, service
from . import update_schedules as schedules

router = APIRouter(prefix='/updates', tags=['updates'])
LOG = logging.getLogger('modulinkr.api')
UPDATE_SOCKET = '/run/modulinkr-updates/api.sock'
UPDATE_CACHE = Path('/var/lib/modulinkr-updates')


def local_distribution(path):
    try:
        with httpx.Client(transport=httpx.HTTPTransport(uds=UPDATE_SOCKET), trust_env=False,
                          timeout=httpx.Timeout(120, connect=3)) as client:
            response = client.get('http://localhost' + path)
            if response.status_code == 200 and isinstance(value := response.json(), dict):
                return value
    except (httpx.HTTPError, ValueError):
        pass
    raise ApiError(503, 'update_distribution_unavailable')


@router.get('/catalog')
def update_catalog():
    principal().require('data.read')
    return local_distribution('/catalog')


@router.get('/packages/{name}/{digest}')
def update_package(name: str, digest: str):
    principal().require('data.read')
    if name not in {'gateway', 'nodes', 'radio'} or not re.fullmatch('[a-f0-9]{64}', digest):
        raise ApiError(404, 'update_package_unavailable')
    package = local_distribution(f'/packages/{name}/{digest}')
    path = UPDATE_CACHE / digest
    if package.get('sha256') != digest or not path.is_file():
        raise ApiError(503, 'update_package_unavailable')
    return FileResponse(path, media_type='application/octet-stream', headers={'Cache-Control': 'private, no-store'})


def server_worker(value):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(4)
            connection.connect(os.environ.get('MODULINKR_SERVER_UPDATE_SOCKET',
                                              '/run/modulinkr-server-operations/updates.sock'))
            connection.sendall(json.dumps(value).encode() + b'\n')
            with connection.makefile('rb') as stream:
                raw = stream.readline(8193)
        if len(raw) > 8192 or not raw.endswith(b'\n'):
            raise ValueError()
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (OSError, ValueError):
        raise ApiError(503, 'update_server_management_unavailable') from None


@router.get('/schedules')
def update_schedule_status(request: Request, response: Response, operation_id: str):
    gateway = current_gateway()
    response.headers['Cache-Control'] = 'no-store'
    if not re.fullmatch('[a-f0-9]{32}', operation_id):
        raise ApiError(400, 'update_schedule_invalid')
    with schedules.transaction(request.app.state.update_schedules, poll=(gateway, time.time)) as db:
        row = schedules.lookup(db, gateway, operation_id)
        return dict(accepted=True, operation_id=operation_id, state=row['state'] if row else 'unknown')


@router.post('/schedules')
def update_schedule_submit(request: Request, response: Response, body: dict):
    gateway = current_gateway()
    response.headers['Cache-Control'] = 'no-store'
    if (body.keys() != {'action', 'operation_id', 'component', 'sha256', 'scheduled_at'}
            or body['action'] not in ('reserve', 'cancel', 'execute')
            or body['component'] not in ('gateway', 'server')
            or not isinstance(body['operation_id'], str) or not re.fullmatch('[a-f0-9]{32}', body['operation_id'])
            or not isinstance(body['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', body['sha256'])
            or type(body['scheduled_at']) is not int or not 0 < body['scheduled_at'] < 2**53
            or body['scheduled_at'] % 60):
        raise ApiError(400, 'update_schedule_invalid')
    path = request.app.state.update_schedules
    operation = body['operation_id']
    action = body['action']
    actor = None
    actor_id = gateway.device_uid
    try:
        management = service(request)
        if action != 'execute':
            with management.store.connection() as connection:
                actor = management.actor(bearer(request), gateway, connection, permissions=('updates.install',))
                actor_id = actor['user']['id']
        with schedules.transaction(path) as db:
            state = schedules.change(db, gateway, body, actor, management, time.time)
    except ApiError as error:
        LOG.warning('event=updates.schedule_rejected deployment=%s component=%s operation=%s '
                    'action=%s actor=%s reason=%s', gateway.deployment_id, body['component'], operation,
                    action, actor_id, error.detail)
        raise
    LOG.info('event=updates.schedule deployment=%s component=%s operation=%s action=%s actor=%s state=%s',
             gateway.deployment_id, body['component'], operation, action, actor_id, state)
    if state == 'accepted' and body['component'] == 'server':
        try:
            result = server_worker(dict(action='install', sha256=body['sha256'], scheduled_at=body['scheduled_at']))
        except ApiError:
            LOG.warning('event=updates.dispatch deployment=%s operation=%s result=unknown retry=false',
                        gateway.deployment_id, operation)
            raise
        if not result.get('accepted'):
            with schedules.transaction(path) as db:
                schedules.transition(db, gateway, operation, 'failed')
            LOG.warning('event=updates.dispatch deployment=%s operation=%s result=rejected retry=false',
                        gateway.deployment_id, operation)
            raise ApiError(409, result.get('error', 'update_server_management_unavailable'))
    return dict(accepted=True, operation_id=operation, state=state)


@router.get('/server-management')
def server_update_status():
    principal().require('data.read')
    try:
        return server_worker({'action': 'status'})
    except ApiError:
        try:
            version = Path('/var/lib/modulinkr/server-version').read_text().strip()
        except OSError:
            version = ''
        return {'managed': False, 'separate_operations': False, 'installed': version or None,
                'prepared_sha256': None, 'busy': False, 'progress': None}


@router.post('/server-management')
def server_update_submit(request: Request, body: dict):
    gateway = current_gateway()
    access = service(request).access(bearer(request), gateway)
    if not access.get('canManage') and 'updates.install' not in access.get('permissions', ()):
        raise ApiError(403, 'update_server_administrator_required')
    action = body.get('action')
    digest = body.get('sha256')
    if (body.keys() != {'action', 'sha256'} or action not in ('download', 'install')
            or not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest)):
        raise ApiError(400, 'update_request_invalid')
    with schedules.transaction(request.app.state.update_schedules, dispatch=(gateway, time.time)):
        result = server_worker({'action': action, 'sha256': digest})
    if not result.get('accepted'):
        raise ApiError(409, result.get('error', 'update_server_management_unavailable'))
    return result
