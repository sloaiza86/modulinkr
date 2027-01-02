"""Cambio de nombre del mismo Servidor con recuperación tras una respuesta perdida."""
import asyncio
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import logging
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
import httpx
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import cloud_runtime
from cloud_client import CloudError
from cloud_renewal import read_state, renewal_lock
from identity_session import IdentitySettings
from mqtt_identity import PUBLIC_TRUST_STATE
import dataapi
import mqttapi
import server_address_probe as probe
from server_address_probe import AddressError
import server_endpoint as endpoint

LOG = logging.getLogger('modulinkr.server_address')
FAILURES = (CloudError, OSError, ValueError, TypeError, KeyError, httpx.HTTPError, AddressError)
TRANSIENT = ('preparing', 'applying', 'cancelling')


class PendingAddress(BaseModel):
    request_id: str
    host: str
    nodes: list[int]
    clients: list[str]
    incomplete: bool


class ServerAddress(BaseModel):
    host: str
    can_change: bool
    pending: PendingAddress | None


def current_host():
    return urlsplit(cloud_runtime.settings().url).hostname or ''


def request_server(op, action, bearer=None):
    # La consulta tras un reinicio no necesita la sesión ni conserva su token.
    current = cloud_runtime.settings()
    if (current.trusted_origin != op['origin'] or cloud_runtime.deployment_id() != op['deployment_id']
            or urlsplit(current.url).hostname not in (op['previous'], op['host'])):
        raise AddressError('mismatch')
    try:
        with cloud_runtime.lease(current) as client:
            return probe.exchange(client, op, action, bearer)
    except CloudError as error:
        # Si el Servidor volvió al nombre anterior, la respuesta puede no llegar al nuevo.
        if (action != 'status' or error.code != 'api_unavailable'
                or urlsplit(current.url).hostname != op['host']):
            raise
        prior = replace(current, url=endpoint.at_host(current.url, op['previous']),
                        approved_host=(op['before'] or {}).get('host', ''))
        prior.require_trusted_origin()
        with cloud_runtime.lease(prior) as client:
            return probe.exchange(client, op, 'status')


def remote(op, action='status', bearer=None):
    try:
        result = request_server(op, action, bearer)
    except CloudError as error:
        if action == 'prepare' and error.status in (404, 405):
            raise AddressError('unsupported') from None
        if error.status in (401, 403):
            raise AddressError('forbidden', 403) from None
        if error.code == 'api_deployment_mismatch':
            raise AddressError('mismatch') from None
        if error.status == 400 or error.status == 409 and error.code.startswith('server_address_'):
            raise AddressError(probe.reason(error.code)) from None
        if action == 'status':
            raise
        result = request_server(op, 'status')
    for _ in range(6):
        if result['state'] not in TRANSIENT:
            break
        time.sleep(0.5)
        result = request_server(op, 'status')
    return result


def selection(op):
    return dict(host=op['host'], origin=op['origin'], url=op['url'],
                deployment_id=op['deployment_id'], port=op['port'])


def refresh():
    import systemapi
    dataapi.clear_cache()
    mqttapi._verified.clear()
    systemapi.supervisor.refresh_cloud()


def finish(state, manager, result):
    op = state['operation']
    success = result['state'] == 'confirmed'
    active = selection(op) if success else op['before']
    issuer = endpoint.at_host(op['issuer'], op['host']) if success else op['issuer']
    if success and not op.get('verified'):
        raise AddressError('mismatch')
    changed = state.get('active') != active or manager.settings.issuer != issuer
    state['active'] = active
    state['last'] = dict(request_id=op['request_id'], account=op['account'], state=result['state'])
    del state['operation']
    endpoint.save(state)
    # Primero se guarda el resultado. Una sesión del antiguo emisor ya no se puede renovar.
    if changed:
        manager.change_issuer(issuer)
    if changed or success:
        refresh()
    LOG.info('event=server_address.completed state=%s', result['state'])


def rollback(state, manager):
    op = state['operation']
    op['phase'] = 'cancelling'
    previous = state.get('active')
    state['active'] = op['before']
    try:
        try:
            endpoint.save(state)
        except (OSError, ValueError):
            # Se solicita la reversión aunque el disco no permita registrar la intención.
            remote(op, 'cancel')
            raise
        if previous != op['before']:
            manager.change_issuer(op['issuer'])
            refresh()
        result = remote(op, 'cancel')
    except FAILURES:
        raise AddressError('recovery_required', 503) from None
    if result['state'] not in ('cancelled', 'rolled_back', 'failed', 'confirmed'):
        raise AddressError('recovery_required', 503)
    finish(state, manager, result)
    return result['state']


def reconcile(state, manager, result):
    op = state['operation']
    stage = result['state']
    if stage in ('confirmed', 'cancelled', 'rolled_back', 'failed'):
        finish(state, manager, result)
        if stage in ('rolled_back', 'failed'):
            raise AddressError(probe.reason(result['reason'], 'rolled_back'))
        return
    if stage in TRANSIENT:
        raise AddressError('pending')
    if op['phase'] == 'cancelling':
        rollback(state, manager)
        return
    if stage == 'recovery_required':
        raise AddressError('recovery_required', 503)
    if stage == 'prepared':
        try:
            if result['expires_at'] <= time.time():
                raise AddressError('expired')
            if (current_host() != op['previous'] or cloud_runtime.connection_id() != op['connection_id']
                    or manager.settings.issuer != op['issuer'] or mqttapi._shadow_config()['port'] != op['port']):
                raise AddressError('mismatch')
            probe.verify_target(cloud_runtime.settings(), manager.settings, op, result)
        except FAILURES:
            rollback(state, manager)
            raise
        op.update(phase='prepared', fingerprint=result['certificate_sha256'], expires_at=result['expires_at'])
        endpoint.save(state)
        return
    if stage != 'applied' or op['phase'] not in ('applying', 'confirming'):
        raise AddressError('mismatch')
    try:
        probe.verify_target(cloud_runtime.settings(), manager.settings, op, result, applied=True)
        op.update(phase='confirming', verified=True)
        state['active'] = selection(op)
        endpoint.save(state)
        installed = IdentitySettings.load(os.environ['MODULINKR_IDENTITY_CONFIG'])
        if (current_host() != op['host'] or mqttapi._shadow_config()['host'] != op['host']
                or installed != replace(manager.settings, issuer=endpoint.at_host(op['issuer'], op['host']))):
            raise AddressError('mismatch')
    except FAILURES:
        if rollback(state, manager) != 'confirmed':
            raise AddressError('rolled_back') from None
        return
    result = remote(op, 'confirm')
    if result['state'] not in ('confirmed', 'rolled_back', 'cancelled', 'failed'):
        raise AddressError('recovery_required', 503)
    finish(state, manager, result)
    if result['state'] != 'confirmed':
        raise AddressError('rolled_back')


def recover(state, manager):
    op = state.get('operation')
    if not op:
        return
    if op['phase'] == 'prepared':
        if op['expires_at'] > time.time() and cloud_runtime.connection_id() == op['connection_id']:
            return
        rollback(state, manager)
        raise AddressError('expired')
    try:
        result = remote(op)
    except CloudError as error:
        if error.status == 404 and op['phase'] == 'preparing':
            finish(state, manager, {'state': 'cancelled'})
            return
        raise
    reconcile(state, manager, result)


def prepare(state, manager, account, bearer, proposed):
    try:
        host = endpoint.hostname(proposed)
    except ValueError:
        raise AddressError('invalid', 400) from None
    if state.get('operation'):
        raise AddressError('pending')
    configuration = cloud_runtime.settings()
    configuration.require_trusted_origin()
    previous = urlsplit(configuration.url).hostname
    if previous == host:
        raise AddressError('unchanged')
    trust = read_state(endpoint.directory() / PUBLIC_TRUST_STATE)
    if trust and not trust.get('confirmed_at'):
        raise AddressError('pending')
    if not os.environ.get('MODULINKR_IDENTITY_CONFIG'):
        raise AddressError('unsupported')
    broker = mqttapi._shadow_config()
    port = broker['port']
    if not broker['host'] or type(port) is not int or not 1 <= port <= 65535:
        raise AddressError('unsupported')
    active = state.get('active')
    op = dict(request_id=secrets.token_hex(16), previous=previous, host=host, account=account,
              phase='preparing', origin=configuration.trusted_origin, deployment_id=cloud_runtime.deployment_id(),
              connection_id=cloud_runtime.connection_id(), issuer=manager.settings.issuer, port=port,
              url=active['url'] if active else configuration.url, before=active)
    op.update(probe.affected(op, bearer))
    state['operation'] = op
    endpoint.save(state)
    try:
        result = remote(op, 'prepare', bearer)
    except AddressError as error:
        if error.code != 'server_address_mismatch':
            finish(state, manager, {'state': 'failed'})
        raise
    reconcile(state, manager, result)
    if result['state'] == 'cancelled':
        raise AddressError('rolled_back')


def change(state, manager, account, bearer, action, request_id):
    if not isinstance(request_id, str) or not re.fullmatch('[a-f0-9]{32}', request_id):
        raise AddressError('invalid', 400)
    op = state.get('operation')
    last = state.get('last', {})
    if not op:
        if last.get('request_id') != request_id:
            raise AddressError('expired')
        if last['account'] != account:
            raise AddressError('forbidden', 403)
        if action == 'confirm' and last['state'] != 'confirmed':
            raise AddressError('rolled_back')
        return
    if op['request_id'] != request_id:
        raise AddressError('expired')
    if op['account'] != account:
        raise AddressError('forbidden', 403)
    if action == 'cancel':
        rollback(state, manager)
        return
    if op['phase'] != 'prepared':
        recover(state, manager)
        if 'operation' not in state and state['last']['state'] != 'confirmed':
            raise AddressError('rolled_back')
        return
    if time.time() >= op['expires_at']:
        rollback(state, manager)
        raise AddressError('expired')
    result = remote(op)
    reconcile(state, manager, result)
    if result['state'] != 'prepared':
        raise AddressError('rolled_back')
    op['phase'] = 'applying'
    endpoint.save(state)
    result = remote(op, 'apply', bearer)
    reconcile(state, manager, result)
    if result['state'] in ('prepared', 'cancelled'):
        raise AddressError('pending' if result['state'] == 'prepared' else 'rolled_back')


def status(state, admin, account):
    op = state.get('operation')
    pending = None
    if admin and op and op['account'] == account:
        if op['phase'] == 'cancelling':
            raise AddressError('recovery_required', 503)
        if op['phase'] != 'prepared':
            raise AddressError('pending')
        pending = {key: op[key] for key in ('request_id', 'host', 'nodes', 'clients', 'incomplete')}
    return dict(host=current_host(), can_change=admin, pending=pending)


def locks(stack):
    for directory in (endpoint.directory(), mqttapi.MQTT_DIRECTORY / 'gateway', mqttapi.MQTT_DIRECTORY / 'probe'):
        if directory.is_dir() and not stack.enter_context(renewal_lock(directory)):
            raise AddressError('pending')


def execute(manager, viewer, request, action, body):
    account = hashlib.sha256(request.state.identity_subject.encode()).hexdigest()
    admin = request.state.identity_can_manage
    if action and not admin:
        raise AddressError('forbidden', 403)
    with endpoint.LOCK, viewer.lock, ExitStack() as stack:
        state = endpoint.read()
        if action or state.get('operation') and admin:
            if viewer.pending:
                raise AddressError('pending')
            locks(stack)
            if action:
                key = 'host' if action == 'prepare' else 'request_id'
                if not isinstance(body, dict) or set(body) != {key}:
                    raise AddressError('invalid', 400)
                bearer = request.state.address_bearer()
                if action == 'prepare':
                    prepare(state, manager, account, bearer, body[key])
                else:
                    change(state, manager, account, bearer, action, body[key])
            else:
                recover(state, manager)
        return status(state, admin, account)


async def watch(get_manager, viewer):
    def resume(manager):
        with endpoint.LOCK, viewer.lock, ExitStack() as stack:
            state = endpoint.read()
            if state.get('operation'):
                locks(stack)
                recover(state, manager)

    while True:
        await asyncio.sleep(5)
        try:
            manager = get_manager()
            if manager and (endpoint.directory() / endpoint.FILE).exists():
                await run_in_threadpool(resume, manager)
        except FAILURES:
            LOG.warning('event=server_address.recovery_pending')


def router_for(get_manager, require_auth, viewer):
    router = APIRouter(prefix='/api/server-address', dependencies=[Depends(require_auth)], responses={
        400: {'description': 'El nombre o el identificador de operación no es válido.'},
        403: {'description': 'La sesión no puede realizar esta operación.'},
        409: {'description': 'El estado o la comprobación del destino impiden el cambio.'},
        503: {'description': 'Se debe consultar el estado antes de reintentar la operación.'},
    })
    host = Body(json_schema_extra=dict(required=['host'], additionalProperties=False,
                                       properties={'host': {'type': 'string', 'maxLength': 253}}))
    ticket = Body(json_schema_extra=dict(required=['request_id'], additionalProperties=False,
                                         properties={'request_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'}}))

    def run(request, action=None, body=None):
        headers = {'Cache-Control': 'no-store'}
        try:
            result = execute(get_manager(), viewer, request, action, body)
            return JSONResponse(result, headers=headers)
        except AddressError as error:
            return JSONResponse({'code': error.code}, status_code=error.status, headers=headers)
        except FAILURES:
            return JSONResponse({'code': 'server_address_unavailable'}, status_code=503, headers=headers)

    @router.get('', response_model=ServerAddress)
    def read(request: Request):
        """Consulta la dirección vigente. Solo el administrador que inició el cambio ve la propuesta comprobada."""
        return run(request)

    @router.post('/prepare', response_model=ServerAddress)
    def start(request: Request, body: dict = host):
        """Comprueba el dominio, el certificado y el despliegue. Requiere una cuenta administradora."""
        return run(request, 'prepare', body)

    @router.post('/confirm', response_model=ServerAddress)
    def confirm(request: Request, body: dict = ticket):
        """Aplica la operación comprobada de la misma cuenta. Se consulta el estado si se pierde la respuesta."""
        return run(request, 'confirm', body)

    @router.post('/cancel', response_model=ServerAddress)
    def cancel(request: Request, body: dict = ticket):
        """Solicita la recuperación de la dirección anterior para la operación de la misma cuenta."""
        return run(request, 'cancel', body)

    return router
