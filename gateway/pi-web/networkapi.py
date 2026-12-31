"""Configuración de red y sincronización horaria del Gateway."""
import asyncio
import json
import logging
import os
import re
from pathlib import Path
import subprocess
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(prefix='/api/conexiones/red')
HELPER = Path('/opt/modulinkr/pi-service/network_config.py')
LOG = logging.getLogger('modulinkr.web.network')


def failure(status, category, reason, field=None):
    content = dict(code=category, error=dict(code=reason))
    if field:
        content['field'] = field
    return JSONResponse(status_code=status, content=content)


def helper(operation, payload=None):
    if not HELPER.is_file():
        return failure(503, 'unavailable', 'network_helper_missing')
    try:
        result = subprocess.run(['sudo', '-n', '/usr/bin/python3', '-I', str(HELPER), operation],
                                input=json.dumps(payload or {}), text=True, capture_output=True, timeout=20)
        response = json.loads(result.stdout)
        if not isinstance(response, dict) or not isinstance(response.get('ok'), bool):
            raise ValueError()
        if result.returncode != 0 and response['ok']:
            raise ValueError()
        if not response['ok']:
            category = 'invalid' if response.get('code') == 'invalid' else 'network'
            error = response.get('error')
            reason = error.get('code') if isinstance(error, dict) else None
            if not isinstance(reason, str) or not re.fullmatch(r'network_[a-z0-9_]{1,64}', reason):
                reason = 'network_operation_failed'
            field = response.get('field')
            if field not in ('form', 'interface', 'kind', 'ssid', 'password', 'method', 'address',
                             'prefix', 'gateway', 'dns_auto', 'dns', 'ipv6_method', 'address6', 'prefix6',
                             'gateway6', 'dns6', 'vlan', 'auth', 'identity', 'domain', 'server'):
                field = None
            LOG.warning('event=network.operation_failed operation=%s code=%s', operation, reason)
            return failure(400 if category == 'invalid' else 409, category, reason, field)
        return response.get('data')
    except (OSError, subprocess.SubprocessError, ValueError):
        LOG.warning('event=network.helper_unavailable operation=%s', operation)
        return failure(503, 'unavailable', 'network_manager_unavailable')


async def body(request):
    raw = await request.body()
    if len(raw) > 65536:
        return failure(400, 'invalid', 'network_request_too_large', 'form')
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except ValueError:
        return None


@router.get('')
async def inspect():
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        from bacnet_points import host_network_snapshot
        from netstatus import DB_PATH

        interfaces = await asyncio.to_thread(host_network_snapshot, DB_PATH, time.time())
        return {'interfaces': interfaces or [], 'pending': None, 'management': 'host'}
    return await asyncio.to_thread(helper, 'inspect')


@router.get('/estado')
async def status():
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        return failure(409, 'network_host_managed', 'network_host_managed')
    return await asyncio.to_thread(helper, 'status')


@router.get('/ntp')
async def time_status():
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        return failure(409, 'network_host_managed', 'network_host_managed')
    return await asyncio.to_thread(helper, 'time-status')


@router.post('/{action}')
async def change(action: str, request: Request):
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        return failure(409, 'network_host_managed', 'network_host_managed')
    operations = {'perfil':'profile', 'preparar':'prepare', 'activar':'activate', 'conservar':'confirm', 'ntp':'time-save'}
    if action not in operations:
        return failure(404, 'network', 'network_operation_unknown')
    payload = await body(request)
    if isinstance(payload, JSONResponse):
        return payload
    if payload is None:
        return failure(400, 'invalid', 'network_profile_invalid', 'form')
    return await asyncio.to_thread(helper, operations[action], payload)
