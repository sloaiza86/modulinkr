"""Acceso al asistente de puesta en marcha mediante el código local."""

from functools import lru_cache, partial
from hashlib import sha256
import json
import os
import secrets
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

import settingsapi
import setup_state
import setup_radio
import setup_first_radio
import setup_deployment
import setup_tls
from setup_ssh import FINGERPRINT, InstallAccess, discover_host, host_address, matching_key, scan_host

PAGE = '/setup'
PREFIX = '/api/setup'
COOKIE = '__Secure-modulinkr-setup'
RADIO_COOKIE = '__Secure-modulinkr-first-radio'
STARTUP_FAILURE = Path('/run/modulinkr-first-boot-failure')
HEADERS = {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
}


def context(request):
    current = setup_state.configured()
    if current is None:
        return None
    state, primary, platform = current
    origin = setup_state.request_origin(request, primary)
    return (state, origin, platform) if origin else None


def _error(status, code):
    return JSONResponse({'detail': code}, status_code=status, headers=HEADERS)


def startup_failure(platform):
    if platform != 'native':
        return None
    try:
        with STARTUP_FAILURE.open(encoding='ascii') as marker:
            stage = marker.read(32).strip()
    except (OSError, UnicodeError):
        return None
    return {'prepare': 'gateway_installation', 'install': 'gateway_installation', 'web': 'gateway_web',
            'communications': 'gateway_communications'}.get(stage)


async def _json(request, keys, limit=1024):
    if request.headers.get('content-type', '').split(';', 1)[0] != 'application/json':
        raise setup_state.SetupError('setup_request_invalid')
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            raise setup_state.SetupError('setup_request_invalid')
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise setup_state.SetupError('setup_request_invalid') from None
    if not isinstance(payload, dict) or (keys is not None and payload.keys() != keys):
        raise setup_state.SetupError('setup_request_invalid')
    return payload


def router_for(identity_configured, activate_identity=lambda _settings: None, reload_tls=lambda: None):
    router = APIRouter(prefix=PREFIX)
    activation = setup_deployment.SetupActivation()
    install_access = InstallAccess()
    deployment_for = lru_cache(maxsize=1)(setup_deployment.Deployment)

    def authorized_context(request):
        return None if identity_configured() else context(request)

    @router.get('')
    async def status(request: Request):
        current = authorized_context(request)
        if current is None:
            return _error(404, 'setup_closed')
        state, _, platform = current
        try:
            welcome = await run_in_threadpool(state.welcome)
            if welcome:
                candidate = deployment_for(state.directory).gateway_tls / 'issuer-root.pem'
                return JSONResponse({'platform': platform, 'locale': None, 'welcome': {
                    'locale': welcome[0], 'gatewayAuthority': candidate.is_file(),
                }}, headers=HEADERS)
            locale = await run_in_threadpool(state.session, request.cookies.get(COOKIE))
        except setup_state.SetupError as error:
            if str(error) not in {'setup_code_required', 'setup_session_required'}:
                return _error(503, 'setup_storage_unavailable')
            locale = None
        except (OSError, sqlite3.Error):
            return _error(503, 'setup_storage_unavailable')
        result = {'platform': platform, 'locale': locale}
        if platform == 'native' and os.environ.get('MODULINKR_NATIVE_PC') == '1':
            result['nativePc'] = True
        if locale is None and await run_in_threadpool(setup_first_radio.available, state):
            result['firstRadio'] = True
        stage = startup_failure(platform)
        if stage:
            result['startupFailure'] = stage
        return JSONResponse(result, headers=HEADERS)

    @router.get('/first-radio')
    @router.post('/first-radio')
    async def first_radio(request: Request):
        current = authorized_context(request)
        if current is None or not setup_first_radio.enabled():
            return _error(404, 'setup_closed')
        state, origin, _ = current
        if (request.query_params or request.headers.get('sec-fetch-site') not in (None, 'same-origin')
                or request.method == 'POST' and request.headers.getlist('origin') != [origin]):
            return _error(403, 'setup_origin_invalid')
        try:
            action = None
            if request.method == 'POST':
                payload = await _json(request, None, limit=256)
                action = payload.get('action')
                if action == 'confirm':
                    if (payload.keys() != {'action', 'model', 'replace'} or payload['replace'] is not True
                            or payload['model'] != setup_first_radio.MODEL):
                        return _error(400, 'setup_request_invalid')
                elif action not in ('check', 'cancel') or payload.keys() != {'action'}:
                    return _error(400, 'setup_request_invalid')
            # Esta cookie identifica la espera del navegador. No permite canjear el código.
            token = request.cookies.get(RADIO_COOKIE)
            if not isinstance(token, str) or not setup_state.TOKEN_PATTERN.fullmatch(token):
                token = secrets.token_urlsafe(32) if action == 'check' else None
            owner = sha256(token.encode('ascii')).hexdigest() if token else None
            result = await run_in_threadpool(setup_first_radio.request, state, owner, action)
        except setup_state.SetupError as error:
            if str(error) == 'setup_radio_retry':
                return _error(409, 'setup_radio_retry')
            if str(error) == 'setup_request_invalid':
                return _error(400, 'setup_request_invalid')
            return _error(404, 'setup_closed')
        except (OSError, sqlite3.Error):
            return _error(503, 'setup_storage_unavailable')
        response = JSONResponse(result, headers=HEADERS)
        if action == 'check':
            response.set_cookie(RADIO_COOKIE, token, secure=True, httponly=True, samesite='strict',
                                path=PREFIX + '/first-radio', max_age=900)
        return response

    async def update(request, keys, action):
        current = authorized_context(request)
        if current is None:
            return _error(404, 'setup_closed')
        state, origin, platform = current
        if (request.headers.getlist('origin') != [origin]
                or request.headers.get('sec-fetch-site') not in (None, 'same-origin')):
            return _error(403, 'setup_origin_invalid')
        try:
            payload = await _json(request, keys)
            locale = payload['locale']
            token = await run_in_threadpool(partial(action, state, request, payload))
        except setup_state.SetupError as error:
            code = str(error)
            status_code = {
                'setup_closed': 404, 'setup_storage_unavailable': 503,
                'setup_code_required': 401, 'setup_code_invalid': 401, 'setup_session_required': 401,
            }.get(code, 400)
            return _error(status_code, code)
        except (OSError, sqlite3.Error):
            return _error(503, 'setup_storage_unavailable')
        response = JSONResponse({'platform': platform, 'locale': locale}, headers=HEADERS)
        if token:
            response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite='strict',
                                path=PREFIX, max_age=setup_state.SESSION_LIFETIME)
        return response

    def unlock_state(state, _request, payload):
        token = state.redeem(payload['code'], payload['locale'])
        try:
            settingsapi.save_installation_locale(payload['locale'])
        except OSError:
            # La sesión conserva el idioma y permite reintentar su guardado.
            pass
        return token

    @router.post('/unlock')
    async def unlock(request: Request):
        return await update(request, {'code', 'locale'}, unlock_state)

    def set_locale(state, request, payload):
        state.select_locale(request.cookies.get(COOKIE), payload['locale'])
        settingsapi.save_installation_locale(payload['locale'])

    @router.post('/locale')
    async def locale(request: Request):
        return await update(request, {'locale'}, set_locale)


    async def deploy(request, operation):
        current = authorized_context(request)
        if current is None:
            return _error(404, 'setup_closed')
        state, origin, platform = current
        if request.method == 'POST' and (request.headers.getlist('origin') != [origin]
                or request.headers.get('sec-fetch-site') not in (None, 'same-origin')):
            return _error(403, 'setup_origin_invalid')
        token = request.cookies.get(COOKIE)
        try:
            # Una bienvenida pendiente permite ver la CA pública y terminar, sin reabrir el instalador.
            if operation not in {'complete', 'gateway-authority'} or not await run_in_threadpool(state.welcome):
                await run_in_threadpool(state.session, token)
            deployment = deployment_for(state.directory)
            if operation == 'status':
                result = await run_in_threadpool(deployment.status, token)
            elif operation == 'radio-preparation':
                payload = {}
                if request.method == 'POST':
                    payload = await _json(request, {'action', 'confirmation'})
                    if payload['action'] not in ('check', 'install', 'update'):
                        raise setup_state.SetupError('setup_request_invalid')
                result = await run_in_threadpool(setup_radio.request, state, token, **payload)
            elif operation in ('radio', 'radio-hardware'):
                restore = operation == 'radio-hardware'
                fields = {'band', 'confirmed'} if restore else setup_deployment.RADIO_FIELDS
                payload = await _json(request, fields)
                await run_in_threadpool(deployment.configure_radio, payload, restore, state, token)
                result = {'ok': True}
            elif operation == 'recover':
                payload = await _json(request, {'action'})
                if payload['action'] not in ('check_status', 'resume', 'check_services', 'check_gateway'):
                    raise setup_state.SetupError('setup_request_invalid')
                result = await run_in_threadpool(deployment.recover, token, payload['action'])
            elif operation == 'start':
                payload = await _json(request, setup_deployment.FIELDS, limit=setup_tls.MAX_REQUEST_BYTES)
                if any(not isinstance(payload[field], str) for field in {'mode', 'address', 'sshUser', 'sshFingerprint'}):
                    raise setup_state.SetupError('setup_request_invalid')
                remote = None
                if payload['mode'] != 'existing':
                    host = host_address(payload['address'])
                    if not payload['sshFingerprint'] or payload['sshFingerprint'] != await run_in_threadpool(state.ssh_fingerprint, token, host):
                        raise setup_state.SetupError('setup_host_unverified')
                    remote = install_access.checked_remote(token, payload)
                result = await run_in_threadpool(partial(deployment.start, payload, origin, platform, remote, session=token))
                install_access.release(token, remote)
            elif operation == 'preflight':
                payload = await _json(request, {'mode', 'address', 'sshUser', 'sudoPassword', 'sshFingerprint'}, limit=8192)
                if any(not isinstance(value, str) for value in payload.values()):
                    raise setup_state.SetupError('setup_request_invalid')
                if payload['mode'] == 'existing':
                    await run_in_threadpool(setup_deployment.check_enrollment, payload['address'])
                else:
                    host = host_address(payload['address'])
                    setup_deployment.destination_mode(payload['mode'], platform, origin, host)
                    trusted = await run_in_threadpool(state.ssh_fingerprint, token, host)
                    if not trusted or trusted != payload['sshFingerprint']:
                        raise setup_state.SetupError('setup_host_unverified')
                    await run_in_threadpool(install_access.destination, token, payload, trusted)
                result = {'verified': True}
            elif operation == 'public-key':
                await _json(request, set())
                result = {'publicKey': await run_in_threadpool(install_access.public_key, token)}
            elif operation == 'activation':
                result = await run_in_threadpool(activation.state, token)
            elif operation in {'activation-start', 'activation-step'}:
                payload = await _json(request, {'fields'}, limit=4096)
                result = await run_in_threadpool(partial(activation.advance, token, state, deployment, payload['fields'],
                                                        start=operation == 'activation-start'))
            elif operation == 'host':
                payload = await _json(request, {'address'})
                host = host_address(payload['address'])
                fingerprint = await run_in_threadpool(state.ssh_fingerprint, token, host)
                result = await run_in_threadpool(discover_host, host, fingerprint)
            elif operation == 'trust':
                payload = await _json(request, {'address', 'fingerprint', 'expected'})
                host = host_address(payload['address'])
                fingerprint, expected = payload['fingerprint'], payload['expected']
                if (not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint)
                        or expected is not None and (not isinstance(expected, str) or expected.strip() != fingerprint)):
                    raise setup_state.SetupError('setup_host_unverified')
                await run_in_threadpool(lambda: matching_key(scan_host(host), fingerprint))
                await run_in_threadpool(partial(state.trust_ssh_host, token, host, fingerprint, verified=expected is not None))
                result = {'fingerprint': fingerprint}
            elif operation == 'gateway-authority':
                candidate = deployment.gateway_tls / 'issuer-root.pem'
                if deployment.status()['phase'] != 'ready' or not candidate.is_file():
                    return _error(404, 'setup_gateway_certificate_unavailable')
                authority = candidate.read_bytes()
                return Response(authority, media_type='application/x-pem-file', headers={**HEADERS,
                                'Content-Disposition': 'attachment; filename="modulinkr-gateway-ca.pem"'})
            elif operation == 'complete':
                await _json(request, set())
                destination = await run_in_threadpool(deployment.activate, state, activate_identity)
                # El certificado definitivo puede cubrir solo el nombre DNS elegido.
                result = {'phase': 'ready', 'origin': destination}
        except setup_state.SetupError as error:
            code = str(error)
            status_code = {
                'setup_deployment_missing': 404, 'setup_closed': 404, 'setup_session_required': 401, 'setup_code_required': 401,
                'setup_storage_unavailable': 503, 'setup_request_invalid': 400,
            }.get(code, 409)
            return _error(status_code, code)
        except (OSError, sqlite3.Error):
            return _error(503, 'setup_storage_unavailable')
        response = JSONResponse(result, status_code=202 if operation == 'start' else 200, headers=HEADERS)
        if operation in {'activation-start', 'activation-step'} and result.get('step') == 'authenticated':
            install_access.expire(token)
            response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='strict', path=PREFIX)
        if operation == 'complete':
            response.background = BackgroundTask(reload_tls)
        return response

    @router.get('/radio-preparation')
    @router.post('/radio-preparation')
    async def radio_preparation(request: Request):
        return await deploy(request, 'radio-preparation')

    @router.post('/radio')
    async def radio(request: Request):
        return await deploy(request, 'radio')

    @router.post('/radio-hardware')
    async def radio_hardware(request: Request):
        return await deploy(request, 'radio-hardware')

    @router.get('/deployment')
    async def deployment_status(request: Request):
        return await deploy(request, 'status')

    @router.post('/deployment')
    async def deployment_start(request: Request):
        return await deploy(request, 'start')

    @router.post('/deployment/recovery')
    async def deployment_recovery(request: Request):
        return await deploy(request, 'recover')

    @router.post('/ssh-host')
    async def ssh_host(request: Request):
        return await deploy(request, 'host')

    @router.post('/ssh-trust')
    async def ssh_trust(request: Request):
        return await deploy(request, 'trust')

    @router.post('/ssh-key')
    async def ssh_install_key(request: Request):
        return await deploy(request, 'public-key')

    @router.get('/gateway-authority')
    async def gateway_authority(request: Request):
        return await deploy(request, 'gateway-authority')

    @router.post('/preflight')
    async def preflight(request: Request):
        return await deploy(request, 'preflight')

    @router.get('/activation')
    async def activation_state(request: Request):
        return await deploy(request, 'activation')

    @router.post('/activation/start')
    async def activation_start(request: Request):
        return await deploy(request, 'activation-start')

    @router.post('/activation/step')
    async def activation_step(request: Request):
        return await deploy(request, 'activation-step')

    @router.post('/complete')
    async def complete(request: Request):
        return await deploy(request, 'complete')

    return router
