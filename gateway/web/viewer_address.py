"""Cambio de dirección del visor con prueba de destino y acceso desde la dirección nueva."""
from dataclasses import replace
import json
from pathlib import Path
import re
import secrets
from threading import RLock
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

import cloud_identity
import cloud_runtime
from cloud_client import CloudError
from identity_api import COOKIE
from keycloak_auth import AuthenticationError
import setup_state


def address(value):
    if not isinstance(value, str) or not re.fullmatch(r'https://[a-z0-9.-]+(?::[0-9]{1,5})?/?', value.strip().lower()):
        raise ValueError('viewer_address_invalid')
    return setup_state.viewer_origin(value.strip().lower().removesuffix('/'))


def error(code, status=409):
    return HTTPException(status, 'viewer_address_' + code)


class AddressChange:
    def __init__(self, path):
        self.identity = Path(path) if path else None
        self.path = self.identity.with_name('viewer-address.json') if path else None
        self.lock = RLock()
        self.challenge = None
        self.pending = None
        self.pending_since = 0
        self.retired = None

    def load(self, settings):
        self.pending = self.challenge = self.retired = None
        if not self.path or not self.path.exists():
            return
        data = json.loads(self.path.read_text())
        if (data['issuer'], data['client_id']) != (settings.issuer, settings.client_id):
            return
        previous, candidate = address(data['previous']), address(data['candidate'])
        if candidate == settings.public_origin:
            self.retired = previous
        elif previous == settings.public_origin and data.get('subject'):
            self.pending_since = time.monotonic()
            self.pending = data
            self.retired = data.get('retired')

    def origins(self, primary):
        # Las IP de administración de la red local y de la VPN conservan su propio permiso.
        values = list(setup_state.management_origins(primary))
        pending = self.pending
        if pending and pending['previous'] == primary and pending['candidate'] not in values:
            values.append(pending['candidate'])
        return values

    def prepare(self, proposed, settings, origin, subject):
        if self.pending:
            raise error('pending')
        try:
            candidate = address(proposed)
        except ValueError:
            raise error('invalid', 400) from None
        if candidate == settings.public_origin:
            raise error('unchanged')
        self.challenge = dict(previous=settings.public_origin, source=origin, candidate=candidate,
                              subject=subject, proof=secrets.token_hex(32), expires=time.monotonic() + 300)
        return {'origin': candidate}

    def check(self, request):
        ticket = self.challenge
        if (not ticket or time.monotonic() >= ticket['expires'] or request.url.scheme != 'https'
                or 'cookie' in request.headers or 'authorization' in request.headers
                or request.headers.getlist('host') != [urlsplit(ticket['candidate']).netloc]):
            raise error('mismatch', 404)
        # En un GET al mismo origen el navegador puede omitir Origin. Solo se admite
        # la consulta explícita del visor al destino que preparó la sesión autorizada.
        origins = request.headers.getlist('origin')
        if ticket['source'] == ticket['candidate']:
            if (origins not in ([], [ticket['source']])
                    or request.headers.getlist('x-modulinkr-viewer-check') != ['1']
                    or request.headers.get('sec-fetch-site') not in (None, 'same-origin')):
                raise error('mismatch', 404)
        elif origins != [ticket['source']]:
            raise error('mismatch', 404)
        return JSONResponse({'proof': ticket['proof']}, headers={
            'Access-Control-Allow-Origin': ticket['source'], 'Cache-Control': 'no-store', 'Vary': 'Origin'})

    def verify(self, proof, settings, origin, subject):
        ticket = self.challenge
        if not ticket or time.monotonic() >= ticket['expires']:
            raise error('expired')
        if (ticket['source'], ticket['subject'], ticket['previous']) != (origin, subject, settings.public_origin):
            raise error('forbidden', 403)
        if (not isinstance(proof, str) or not re.fullmatch('[a-f0-9]{64}', proof)
                or not secrets.compare_digest(ticket['proof'], proof)):
            raise error('mismatch')
        return dict(previous=ticket['previous'], candidate=ticket['candidate'], subject=subject,
                    issuer=settings.issuer, client_id=settings.client_id)

    def store(self, path, value):
        cloud_identity.write_atomic(path, json.dumps(value).encode(), 0o600)

    def apply(self, operation, data, manager, token):
        if not self.identity:
            raise error('unavailable', 503)
        try:
            settings = manager.settings
            if type(settings).load(self.identity) != settings:
                raise error('unavailable', 503)
            payload = dict(action=operation, previous=data['previous'], candidate=data['candidate'])
            result = cloud_runtime.request('POST', 'identity/viewer-address', body=payload, bearer=token)
            if result != {'origin': data['candidate' if operation == 'confirm' else 'previous']}:
                raise error('unavailable', 503)
            if operation == 'verify':
                self.store(self.path, dict(data, retired=self.retired))
                self.pending_since = time.monotonic()
                self.pending = data
            elif operation == 'confirm':
                current = replace(settings, public_origin=data['candidate'])
                self.store(self.identity, current.__dict__)
                manager.settings = current
                self.retired = data['previous']
                self.pending = None
            else:
                if self.retired:
                    self.store(self.path, dict(data, previous=self.retired, candidate=data['previous'], subject=None))
                else:
                    self.path.unlink(missing_ok=True)
                self.pending = None
            self.challenge = None
        except (OSError, ValueError, TypeError, CloudError):
            raise error('unavailable', 503) from None


def router_for(get_manager, require_auth, change):
    router = APIRouter(prefix='/api/viewer-address')

    @router.get('/check')
    def check(request: Request):
        return change.check(request)

    def status(request, manager):
        primary = manager.settings.public_origin
        origin = setup_state.request_origin(request, primary)
        if not origin:
            raise error('forbidden', 403)
        admin = request.state.identity_can_manage
        pending = change.pending if admin else None
        candidate = pending and pending['candidate']
        confirmed = bool(candidate and origin == candidate and pending['subject'] == request.state.identity_subject
                         and request.state.viewer_callback == candidate + '/auth/callback')
        if confirmed:
            # Una sesión de un intento cancelado puede conservar la misma URL de retorno.
            try:
                session = manager.find(request.cookies.get(COOKIE), authenticated=True, cleanup_expired=False)
            except AuthenticationError:
                raise error('forbidden', 403) from None
            confirmed = session.authenticated_at > change.pending_since
        return dict(current_origin=origin, configured_origin=primary, pending_origin=candidate,
                    can_change=admin, can_confirm=confirmed)

    @router.get('', dependencies=[Depends(require_auth)])
    def read(request: Request):
        with change.lock:
            return JSONResponse(status(request, get_manager()), headers={'Cache-Control': 'no-store'})

    def update(request, action, body):
        with change.lock:
            manager = get_manager()
            state = status(request, manager)
            if not state['can_change']:
                raise error('forbidden', 403)
            origin, subject = state['current_origin'], request.state.identity_subject
            if action == 'prepare':
                return change.prepare(body.get('origin'), manager.settings, origin, subject)
            if action == 'verify':
                data = change.verify(body.get('proof'), manager.settings, origin, subject)
            else:
                data = change.pending
                if not data:
                    raise error('expired')
                if action == 'confirm' and not state['can_confirm']:
                    raise error('forbidden', 403)
            change.apply(action, data, manager, request.state.viewer_bearer)
            if action == 'cancel' and origin == data['candidate']:
                return dict(state, pending_origin=None, can_confirm=False)
            return status(request, manager)

    @router.post('/prepare', dependencies=[Depends(require_auth)])
    def prepare(request: Request, body: dict):
        return update(request, 'prepare', body)

    @router.post('/verify', dependencies=[Depends(require_auth)])
    def verify(request: Request, body: dict):
        return update(request, 'verify', body)

    @router.post('/cancel', dependencies=[Depends(require_auth)])
    def cancel(request: Request, body: dict):
        return update(request, 'cancel', body)

    @router.post('/confirm', dependencies=[Depends(require_auth)])
    def confirm(request: Request, body: dict):
        return update(request, 'confirm', body)

    return router
