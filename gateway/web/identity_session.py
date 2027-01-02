"""Sesiones opacas en memoria, con límites de actividad independientes del sondeo."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
import json
import logging
import os
import re
from pathlib import Path
import secrets
import stat
import threading
import time
from urllib.parse import urlsplit

import httpx

from cloud_client import CloudError
import server_endpoint
from keycloak_auth import AuthenticationError, GatewayAdapter

LOG = logging.getLogger('modulinkr.identity')
IDENTITY_WORKERS = 4
PREAUTH_WORKERS = 3
CHECK_WAIT_SECONDS = 12
CHECK_RETRY_SECONDS = 1


@dataclass(frozen=True)
class IdentitySettings:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    public_origin: str = ''
    idle_seconds: int = 1800
    maximum_seconds: int = 28800
    ca_certificate: str | None = None
    cohosted: bool = False

    def __post_init__(self):
        if any(not isinstance(value, str) for value in (self.issuer, self.client_id, self.client_secret, self.public_origin)):
            raise AuthenticationError('identity_settings_invalid')
        origin = urlsplit(self.public_origin)
        if (origin.scheme != 'https' or not origin.hostname or origin.username or origin.password
                or origin.path or origin.query or origin.fragment or not re.fullmatch(r'[A-Za-z0-9.:[\]-]+', origin.netloc)):
            raise AuthenticationError('identity_public_origin_invalid')
        issuer = urlsplit(self.issuer)
        if (issuer.scheme != 'https' or not issuer.hostname or issuer.username or issuer.password
                or issuer.query or issuer.fragment or not re.fullmatch(r'[A-Za-z0-9.:[\]-]+', issuer.netloc)
                or not re.fullmatch(r'/realms/[A-Za-z0-9._-]+', issuer.path)):
            raise AuthenticationError('identity_https_issuer_required')
        if type(self.cohosted) is not bool or self.cohosted and (
                issuer.port not in (None, 443) or issuer.path != '/realms/modulinkr'):
            raise AuthenticationError('identity_settings_invalid')
        canonical_origin = 'https://' + origin.netloc.lower()
        if origin.port == 443:
            canonical_origin = canonical_origin.removesuffix(':443')
        object.__setattr__(self, 'public_origin', canonical_origin)
        if (not self.client_id or not self.client_secret or type(self.idle_seconds) is not int
                or type(self.maximum_seconds) is not int
                or not 0 < self.idle_seconds <= self.maximum_seconds):
            raise AuthenticationError('identity_settings_invalid')

    def transport_options(self):
        options = {'ca_certificate': self.ca_certificate}
        if self.cohosted:
            options['cohosted'] = True
        return options

    @classmethod
    def load(cls, filename, *, select=True):
        path = Path(filename)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                or info.st_uid not in (0, os.getuid())):
            raise AuthenticationError('identity_configuration_permissions_invalid')
        settings = cls(**json.loads(path.read_text()))
        active = server_endpoint.read().get('active') if select else None
        if active:
            settings = replace(settings, issuer=server_endpoint.at_host(settings.issuer, active['host']))
        return settings


@dataclass
class BrowserSession:
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    created: float = field(default_factory=time.monotonic)
    activity: float = field(default_factory=time.monotonic)
    authenticated_at: float | None = None
    checked_at: float = 0
    check_failure: tuple[float, str] | None = None
    idle_limit: int | None = None
    maximum_limit: int | None = None
    attempts: int = 0
    peer: str | None = None
    access: dict | None = field(default=None, repr=False)
    security: dict | None = field(default=None, repr=False)
    ai_access: object | None = field(default=None, repr=False)
    created_backups: set[str] = field(default_factory=set, repr=False)
    adapter: GatewayAdapter | None = field(default=None, repr=False)
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)


class SessionManager:
    def __init__(self, settings, adapter_factory=GatewayAdapter, clock=time.monotonic, authorization_loader=None):
        self.settings, self.adapter_factory, self.clock = settings, adapter_factory, clock
        self.sessions = {}
        self.lock = threading.RLock()
        self.maximum_sessions = 128
        self.maximum_preauth_sessions = 32
        self.maximum_preauth_per_peer = 8
        self.authorization_loader = authorization_loader
        self._workers = ThreadPoolExecutor(max_workers=IDENTITY_WORKERS, thread_name_prefix='gateway-identity')
        self._slots = threading.BoundedSemaphore(IDENTITY_WORKERS)
        self._preauth_workers = ThreadPoolExecutor(max_workers=PREAUTH_WORKERS, thread_name_prefix='gateway-login')
        self._preauth_peers = set()
        self._checks = {}
        self._closing = False

    def close(self):
        with self.lock:
            self._closing = True
        self._preauth_workers.shutdown(wait=True)
        self._workers.shutdown(wait=True)
        with self.lock:
            values, self.sessions = list(self.sessions.values()), {}
        for item in values:
            with item.lock:
                if item.ai_access:
                    item.ai_access.close()
                if item.security:
                    item.security['adapter'].close(); item.security = None
                if item.adapter:
                    item.adapter.close()

    def expired(self, item):
        now = self.clock()
        if item.authenticated_at is None:
            return now - item.created >= 600
        return (now - item.activity >= (item.idle_limit or self.settings.idle_seconds)
                or now - item.authenticated_at >= (item.maximum_limit or self.settings.maximum_seconds))

    def remove(self, sid):
        with self.lock:
            item = self.sessions.get(sid)
        if item:
            with item.lock:
                with self.lock:
                    if self.sessions.get(sid) is not item:
                        return
                    self.sessions.pop(sid)
                if item.ai_access:
                    item.ai_access.close()
                if item.security:
                    item.security['adapter'].close(); item.security = None
                if item.adapter:
                    item.adapter.close()

    def change_issuer(self, issuer):
        # Ni las sesiones abiertas ni los inicios a medias se transfieren a otro emisor.
        with self.lock:
            if self.settings.issuer == issuer:
                return
            self.settings = replace(self.settings, issuer=issuer)
            previous = list(self.sessions)
        for sid in previous:
            self.remove(sid)

    def revoke_subject(self, subject):
        # Cada sesión pertenece al emisor de este gestor. No se retiene el bloqueo
        # del directorio mientras se espera a una petición en curso.
        with self.lock:
            sessions = list(self.sessions.items())
        for sid, item in sessions:
            with item.lock:
                claims = item.adapter.claims if item.adapter else None
                if claims and claims.get('sub') == subject:
                    self.remove(sid)

    def find(self, sid, authenticated=False, *, cleanup_expired=True):
        with self.lock:
            item = self.sessions.get(sid)
        if not item:
            raise AuthenticationError('identity_session_required')
        if self.expired(item):
            if cleanup_expired:
                self.remove(sid)
            raise AuthenticationError('identity_session_expired')
        if authenticated and item.authenticated_at is None:
            raise AuthenticationError('identity_session_required')
        return item

    def is_current(self, sid, item):
        with self.lock:
            return (not self._closing and item is not None and self.sessions.get(sid) is item
                    and item.authenticated_at is not None and not self.expired(item)
                    and item.adapter.claims['exp'] > time.time())

    def _start_work(self, call, *args):
        with self.lock:
            if self._closing or not self._slots.acquire(blocking=False):
                raise CloudError('identity_provider_unavailable', 503)
            try:
                job = self._workers.submit(call, *args)
            except RuntimeError:
                self._slots.release()
                raise CloudError('identity_provider_unavailable', 503) from None
            job.add_done_callback(lambda _: self._slots.release())
            return job

    @staticmethod
    async def _wait_for_work(job, timeout=None):
        result = asyncio.wrap_future(job)
        # Un cliente puede desconectarse antes de que el proveedor devuelva un error.
        result.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
        # El plazo limita la espera del cliente. La consulta sigue ocupando su plaza hasta terminar.
        finished, _ = await asyncio.wait((result,), timeout=timeout)
        if not finished:
            raise CloudError('identity_provider_unavailable', 503)
        return result.result()

    async def run_identity(self, call, *args):
        # Una operación de escritura aceptada puede haberse aplicado aunque su respuesta tarde.
        return await self._wait_for_work(self._start_work(call, *args))

    async def run_preauth(self, call, sid, csrf, *args):
        with self.lock:
            item = self.find(sid, cleanup_expired=False)
            self.verify_csrf(item, csrf)
            if item.authenticated_at is not None:
                raise AuthenticationError('identity_already_authenticated')
            job = self._start_public_work(item.peer, call, sid, csrf, *args)
        return await self._wait_for_work(job)

    async def run_public(self, peer, call, *args):
        return await self._wait_for_work(self._start_public_work(peer, call, *args))

    def _start_public_work(self, peer, call, *args):
        with self.lock:
            if (self._closing or len(self._preauth_peers) >= PREAUTH_WORKERS
                    or peer in self._preauth_peers):
                raise CloudError('identity_session_capacity', 429)
            self._preauth_peers.add(peer)
            try:
                job = self._preauth_workers.submit(call, *args)
            except RuntimeError:
                self._preauth_peers.remove(peer)
                raise CloudError('identity_provider_unavailable', 503) from None
            job.add_done_callback(lambda _: self._release_preauth(peer))
            return job

    def _release_preauth(self, peer):
        with self.lock:
            self._preauth_peers.remove(peer)

    def _check_session(self, sid, item, account_loader):
        try:
            if account_loader is None:
                return self.require(sid), None
            # La cuenta ya incluye los permisos de esta consulta. Solo se comparte
            # con quienes esperan el mismo trabajo, sin conservar el perfil en la sesión.
            def load_access(current):
                nonlocal account
                account = account_loader(current)
                return {key: account[key] for key in ('revision', 'permissions', 'canManage', 'policy')}

            account = None
            checked = self.require(sid, load_access)
            return checked, account
        except CloudError as error:
            if error.status == 503:
                with self.lock:
                    item.check_failure = (self.clock() + CHECK_RETRY_SECONDS, error.code)
            raise
        finally:
            with self.lock:
                self._checks.pop(sid, None)

    async def require_async(self, sid, *, account_loader=None):
        with self.lock:
            item = self.find(sid, authenticated=True, cleanup_expired=False)
            job = self._checks.get(sid)
            if job is None:
                if item.check_failure and self.clock() < item.check_failure[0]:
                    raise CloudError(item.check_failure[1], 503)
                item.check_failure = None
                job = self._start_work(self._check_session, sid, item, account_loader)
                self._checks[sid] = job
        checked, account = await self._wait_for_work(job, CHECK_WAIT_SECONDS)
        if not self.is_current(sid, checked):
            raise AuthenticationError('identity_session_expired')
        return checked if account_loader is None else (checked, account)

    def create(self, peer=None):
        with self.lock:
            pending = list(self.sessions.items())
        for sid, item in pending:
            if self.expired(item) and item.lock.acquire(blocking=False):
                try:
                    if self.expired(item):
                        self.remove(sid)
                finally:
                    item.lock.release()
        with self.lock:
            pending = [item for item in self.sessions.values() if item.authenticated_at is None]
            if (self._closing or len(pending) >= self.maximum_preauth_sessions
                    or sum(item.peer == peer for item in pending) >= self.maximum_preauth_per_peer):
                raise AuthenticationError('identity_session_capacity')
            sid, now = secrets.token_urlsafe(32), self.clock()
            self.sessions[sid] = BrowserSession(created=now, activity=now, peer=peer)
            return sid, self.sessions[sid]

    def verify_csrf(self, item, token):
        if not isinstance(token, str) or not token.isascii() or not secrets.compare_digest(token, item.csrf):
            raise AuthenticationError('identity_csrf_invalid')

    def state(self, item):
        result = item.adapter.public_state() if item.adapter else {'step': 'credentials'}
        return dict(result, csrf_token=item.csrf)

    def reset(self, sid, csrf):
        item = self.find(sid)
        with item.lock:
            self.verify_csrf(item, csrf)
            if item.authenticated_at is not None:
                raise AuthenticationError('identity_already_authenticated')
            self.remove(sid)
            replacement, fresh = self.create(item.peer)
            return replacement, self.state(fresh)

    def require(self, sid, access_loader=None):
        item = self.find(sid, authenticated=True)
        with item.lock:
            with self.lock:
                if self.sessions.get(sid) is not item:
                    raise AuthenticationError('identity_session_required')
            if self.expired(item):
                self.remove(sid)
                raise AuthenticationError('identity_session_expired')
            now = self.clock()
            # La comprobación central limita la revocación sin renovar la actividad humana.
            if now - item.checked_at >= 60 or item.adapter.claims['exp'] <= time.time() + 15:
                try:
                    item.adapter.refresh()
                    self.authorize(item.adapter)
                    item.checked_at = now
                except httpx.HTTPError as error:
                    LOG.warning('event=auth.refresh_unavailable error_type=%s', type(error).__name__)
                    raise CloudError('identity_provider_unavailable', 503) from None
                except (AuthenticationError, ValueError, KeyError):
                    LOG.warning('event=auth.session_revoked reason=refresh_rejected')
                    self.remove(sid)
                    raise AuthenticationError('identity_session_revoked') from None
            load = access_loader or self.authorization_loader
            if load is not None:
                try:
                    item.access = load(item)
                except CloudError as error:
                    if error.status in (401,403):
                        self.remove(sid)
                        raise AuthenticationError('identity_session_revoked') from None
                    raise
                item.idle_limit = item.access['policy']['idleMinutes'] * 60
                item.maximum_limit = item.access['policy']['maximumHours'] * 3600
                if self.expired(item):
                    self.remove(sid)
                    raise AuthenticationError('identity_session_expired')
            return item

    @staticmethod
    def authorize(adapter):
        realm_access = adapter.claims.get('realm_access')
        roles = realm_access.get('roles', []) if isinstance(realm_access, dict) else []
        if not isinstance(roles, list) or not {'modulinkr-admin','modulinkr-user'}.intersection(roles):
            raise AuthenticationError('identity_access_denied')

    def submit(self, sid, csrf, fields, restart=False, *, callback_origin=None):
        item = self.find(sid)
        with item.lock:
            self.verify_csrf(item, csrf)
            if item.authenticated_at is not None:
                raise AuthenticationError('identity_already_authenticated')
            phase = 'start'
            try:
                if restart or item.adapter is None:
                    if item.security:
                        item.security['adapter'].close(); item.security = None
                    if item.adapter:
                        item.adapter.close()
                        item.adapter = None
                    item.adapter = self.adapter_factory(
                        self.settings.issuer, self.settings.client_id, self.settings.client_secret,
                        (callback_origin or self.settings.public_origin) + '/auth/callback',
                        **self.settings.transport_options())
                    item.adapter.start()
                item.attempts += 1
                if item.attempts > 30:
                    raise AuthenticationError('identity_transaction_attempt_limit')
                phase = 'submit'
                item.adapter.submit(fields)
                if item.adapter.tokens:
                    self.authorize(item.adapter)
                    replacement = secrets.token_urlsafe(32)
                    with self.lock:
                        if self.sessions.get(sid) is not item or self.expired(item):
                            raise AuthenticationError('identity_session_expired')
                        if sum(value.authenticated_at is not None and not self.expired(value)
                               for value in self.sessions.values()) >= self.maximum_sessions:
                            raise CloudError('identity_session_capacity', 429)
                        item.authenticated_at = item.activity = item.checked_at = self.clock()
                        item.csrf = secrets.token_urlsafe(32)
                        self.sessions.pop(sid, None)
                        self.sessions[replacement] = item
                    return replacement, self.state(item)
                return sid, self.state(item)
            except (AuthenticationError, CloudError, httpx.HTTPError, ValueError, KeyError) as error:
                if isinstance(error, httpx.HTTPError):
                    LOG.warning('event=auth.login_unavailable phase=%s error_type=%s', phase, type(error).__name__)
                if item.adapter and item.adapter.tokens:
                    try:
                        item.adapter.logout()
                    except (AuthenticationError, httpx.HTTPError, ValueError, KeyError):
                        pass
                self.remove(sid)
                raise

    def activity(self, sid, csrf):
        item = self.require(sid)
        with item.lock:
            self.verify_csrf(item, csrf)
            item.activity = self.clock()

    def logout(self, sid, csrf):
        item = self.find(sid)
        with item.lock:
            self.verify_csrf(item, csrf)
            with self.lock:
                self.sessions.pop(sid, None)
            if item.ai_access:
                item.ai_access.close()
            try:
                return item.adapter.logout() if item.adapter and item.adapter.tokens else False
            except (AuthenticationError, httpx.HTTPError, ValueError, KeyError):
                return False
            finally:
                if item.security:
                    item.security['adapter'].close(); item.security = None
                if item.adapter:
                    item.adapter.close()
