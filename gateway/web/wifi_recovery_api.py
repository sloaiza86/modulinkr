"""Configuración local del Wi-Fi desde el hotspot del Gateway."""

import ipaddress
import json
import socket

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

PAGE = '/wifi-recovery'
CONTROL_SOCKET = '/run/modulinkr-wifi/control.sock'
NO_STORE = {'Cache-Control': 'no-store'}
MAX_BODY = 1024
HOSTNAME = socket.gethostname().split('.')[0].lower() + '.local'
router = APIRouter(prefix='/api/wifi-recovery')


def endpoint(request):
    server = request.scope.get('server')
    if request.url.scheme != 'https' or not server or not request.client:
        return None
    if any(name in request.headers for name in ('forwarded', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto')):
        return None
    try:
        local = str(ipaddress.IPv4Address(server[0]))
        peer = str(ipaddress.IPv4Address(request.client.host))
        if request.url.hostname not in (local, HOSTNAME) or (request.url.port or 443) != server[1]:
            return None
    except (TypeError, ValueError):
        return None
    return {'local': local, 'peer': peer}


def control(command, payload):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(6)
            connection.connect(CONTROL_SOCKET)
            connection.sendall(command.encode('ascii') + b' ' + json.dumps(payload).encode('ascii') + b'\n')
            with connection.makefile('rb') as response:
                line = response.readline(1025)
        if len(line) > 1024:
            return None
        reply = json.loads(line)
        return reply if isinstance(reply, dict) else None
    except (OSError, ValueError):
        return None


async def hotspot_status(request):
    address = endpoint(request)
    if address is None:
        return None
    value = await run_in_threadpool(control, 'provision_status', address)
    if value and value.get('allowed') is True and value.get('state') in ('idle', 'connecting', 'failed'):
        return {'state': value['state']}
    return None


def error_response(status, code, field=None):
    payload = {'error': code}
    if field in ('ssid', 'password'):
        payload['field'] = field
    return JSONResponse(payload, status_code=status, headers=NO_STORE)


@router.get('')
async def status(request: Request):
    value = await hotspot_status(request)
    if value is None:
        return error_response(404, 'recovery_unavailable')
    return JSONResponse(value, headers=NO_STORE)


@router.post('')
async def connect(request: Request):
    address = endpoint(request)
    if address is None:
        return error_response(404, 'recovery_unavailable')
    origin = request.url.replace(path='', query='', fragment='')
    if (request.headers.get('origin') != str(origin)
            or request.headers.get('sec-fetch-site') not in (None, 'same-origin')):
        return error_response(403, 'recovery_unavailable')
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        return error_response(415, 'invalid')
    raw = bytearray()
    async for part in request.stream():
        if len(raw) + len(part) > MAX_BODY:
            return error_response(413, 'invalid')
        raw.extend(part)
    try:
        data = json.loads(raw)
    except ValueError:
        return error_response(400, 'invalid')
    if not isinstance(data, dict) or set(data) != {'ssid', 'password'}:
        return error_response(400, 'invalid')
    for key in ('ssid', 'password'):
        if not isinstance(data[key], str):
            return error_response(400, 'invalid', key)
        try:
            data[key].encode('utf-8')
        except UnicodeError:
            return error_response(400, 'invalid', key)

    reply = await run_in_threadpool(control, 'provision_wifi', {**address, **data})
    if reply is None:
        return error_response(503, 'unavailable')
    if reply.get('allowed') is not True:
        return error_response(404, 'recovery_unavailable')
    if reply.get('state') == 'connecting':
        return JSONResponse({'state': 'connecting'}, status_code=202, headers=NO_STORE)
    code = reply.get('error')
    if code == 'invalid':
        return error_response(400, code, reply.get('field'))
    if code == 'busy':
        return error_response(409, code)
    return error_response(503, 'unavailable')
