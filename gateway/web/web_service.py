#!/usr/bin/env python3
"""ModuLinkr, visor web del gateway (fase 2: red y topología).

Servidor FastAPI local del Pi (web/README.md). Sirve la interfaz
estática y la API modular: un router por función, añadir una función es
añadir un router sin tocar los demás.

Módulos locales (sin dependencia de Internet):
  /api/red         estado de la red, últimos valores (node_status,
                   buffer y catálogo)
  /api/topologia   grafo del árbol mesh
  /api/catalogos   reads/writes anunciados por nodo
Módulo remoto (fase 3, degrada a 503 sin Internet):
  /api/datos       histórico mediante la API HTTPS de la VM (dataapi.py)
Módulo de comisionamiento (fase 2 del plan, configapi.py):
  /api/config      detección y carga del config.json de un nodo por USB
Módulo de la radio LoRa (radioapi.py, acciones privilegiadas vía sudoers):
  /api/radio       puerto del módulo de radio LoRa y actualización de su firmware
Control Modbus:
  /api/comandos    acciones declaradas y seguimiento de escrituras

Autenticación: formulario de ModuLinkr con Keycloak como backend. Las sesiones
se conservan únicamente en memoria del Gateway; reiniciarlo invalida las cookies.
La configuración ausente o incorrecta impide el acceso.

Config por variables de entorno (/etc/modulinkr/web.env en el Pi):
  MODULINKR_DB            ruta del buffer.db del gateway (ver netstatus.py)
  MODULINKR_IDENTITY_CONFIG archivo JSON operativo privado de identidad
  MODULINKR_WEB_PORT      (default 443; lo usa el arranque uvicorn)
  MODULINKR_WEB_CERT      cert TLS (PEM) que sirve uvicorn con --ssl-certfile;
                          vacío = banco sin TLS (cookie sin Secure). El visor
                          lo sirve también en /cert para instalarlo como de
                          confianza. Lo genera el instalador (autofirmado)
  MODULINKR_WEB_KEY       clave privada del cert (--ssl-keyfile de uvicorn)
  MODULINKR_WEB_ONLINE_S  (default 30) umbral de "conectado", segundos
  MODULINKR_WEB_HEARTBEAT_S (default 15) frescura del latido del servicio
                          (gateway_status); pasado este plazo sin refresco,
                          el servicio se da por caído (ver netstatus.py)
  MODULINKR_WEB_SETTINGS  ruta del JSON de preferencias del visor (zona
                          horaria). Vacía = junto al buffer.db (settingsapi.py)
  MODULINKR_AI_PROVIDER   proveedor del asistente (openai u
                          openai_compatible)
  MODULINKR_AI_MODEL      identificador exacto del modelo
  MODULINKR_AI_BASE_URL   URL base HTTPS del proveedor
  MODULINKR_AI_API_KEY_B64 credencial codificada, nunca expuesta por la API
  MODULINKR_AI_VERIFIED_SHA256 huella de la configuración comprobada
  MODULINKR_AI_ALLOW_INSECURE_DEV (default 0) permite el asistente sin
                          autenticación ni HTTPS solo para desarrollo local

Arranque manual (banco):
  uvicorn web_service:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import json
import logging
import sqlite3
import os
import sys
import time
import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

# El visor comparte módulos con el servicio también cuando se inicia sin PYTHONPATH.
SERVICE_DIR = str(Path(__file__).resolve().parents[1] / 'service')
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

import netstatus
import viewer_identity
import viewer_address
import server_address
import server_endpoint
from identity_session import IdentitySettings, SessionManager
from identity_api import COOKIE, ensure_origin, router_for
from keycloak_auth import AuthenticationError
import user_management_api
import identity_security
import cohosted_identity
import identity_recovery
import user_permissions
import wifi_recovery_api
import setup_api
import setup_state
import service_tls_trust
import viewer_renewal
from cloud_client import CloudError, GATEWAY_RECOVERY_ENROLLMENT_PATH
import gui_v2
import backup_api
from backup_registry_source import configured_registry_reader
from backup_jobs import BackupJobs
from backup_schedule import run_scheduler
from gateway_recovery_api import RestoreInvitationResume
from gateway_radio_session_runtime import run_worker as run_radio_session_worker
import node_backup_api
from node_config_outbox import OutboxDeliveryError, OutboxError
from node_remote_backup import RemoteBackupError, RemoteNodeBackups


LOG = logging.getLogger("modulinkr.web")
logging.Formatter.converter = time.gmtime
logging.basicConfig(level=os.environ.get("MODULINKR_LOG_LEVEL", "INFO"),
                    format="%(asctime)sZ %(levelname)-8s %(name)-24s %(message)s",
                    datefmt="%Y-%m-%dT%H:%M:%S")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

WEB_CERT = os.environ.get("MODULINKR_WEB_CERT", "")
STATIC_FILES = StaticFiles(directory=Path(__file__).parent / "static")
PUBLIC_STATIC_ASSETS = {"rak-onboarding.js", "vendor/esptool-bundle.js"}
IDENTITY = None
try:
    configuration = os.environ.get('MODULINKR_IDENTITY_CONFIG')
    if configuration and WEB_CERT:
        IDENTITY = SessionManager(IdentitySettings.load(configuration), authorization_loader=user_management_api.current_access)
except (OSError, ValueError, TypeError):
    LOG.error('event=auth.configuration_invalid')


async def _session_ok(value):
    try:
        if IDENTITY is not None and value:
            await IDENTITY.require_async(value)
            return True
    except (AuthenticationError, CloudError):
        pass
    return False


async def _authorized_session(manager, sid, method, path):
    item = await manager.require_async(sid)
    access = item.access
    if not access:
        access = await manager.run_identity(user_management_api.current_access, item)
        item.idle_limit = access['policy']['idleMinutes'] * 60
        item.maximum_limit = access['policy']['maximumHours'] * 3600
    if not manager.is_current(sid, item):
        raise AuthenticationError('identity_session_expired')
    user_permissions.authorize(method, path, access)
    return item, access


async def _stream_access_ok(manager, sid, method, path, *, require_admin=False):
    try:
        _, access = await _authorized_session(manager, sid, method, path)
        return not require_admin or user_permissions.permits(access, 'diagnostics.run')
    except (AuthenticationError, CloudError, HTTPException):
        return False


async def require_auth(request: Request):
    manager = IDENTITY
    if manager is None:
        raise HTTPException(503, 'identity_configuration_required')
    origin = setup_state.request_origin(request, manager.settings.public_origin)
    if not origin:
        raise HTTPException(403, 'identity_origin_invalid')
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        ensure_origin(request, manager)
    sid = request.cookies.get(COOKIE)
    try:
        method, path = request.method, request.url.path
        item, access = await _authorized_session(manager, sid, method, path)
        request.state.identity_subject = item.adapter.claims['sub']
        request.state.identity_issuer = getattr(manager.settings, 'issuer', None)
        request.state.identity_can_manage = access.get('canManage') is True
        if path.startswith('/api/server-address/') and method == 'POST':
            def address_bearer():
                with item.lock:
                    if not manager.is_current(sid, item) or not item.access.get('canManage'):
                        raise server_address.AddressError('forbidden', 403)
                    try:
                        manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
                    except AuthenticationError:
                        raise server_address.AddressError('forbidden', 403) from None
                    return item.adapter.tokens['access_token']

            request.state.address_bearer = address_bearer
        if path.startswith('/api/viewer-address'):
            if method == 'POST' and server_endpoint.read().get('operation'):
                raise HTTPException(409, 'viewer_address_pending')
            request.state.viewer_callback = getattr(item.adapter, 'callback', None)
            if method == 'POST':
                try:
                    manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
                except AuthenticationError:
                    raise HTTPException(403, 'viewer_address_forbidden') from None
                request.state.viewer_bearer = item.adapter.tokens['access_token']
        request.state.diagnostics_advanced = user_permissions.permits(access, 'diagnostics.run')
        request.state.node_permissions = frozenset(access.get('permissions', ()))
        if path.startswith('/api/modbus/raw/'):
            request.state.modbus_write = request.state.identity_can_manage or 'controls.write' in access.get('permissions', ())
        if path.startswith('/api/ai/') and sid:
            request.state.ai_can_configure = (request.state.identity_can_manage or
                                              'gateway.configure' in access.get('permissions', ()))
            request.state.identity_origin = origin
            if getattr(item, 'ai_access', None) is not None and item.ai_access.issuer != request.state.identity_issuer:
                raise AuthenticationError('identity_session_expired')
            if getattr(item, 'ai_access', None) is None:
                item.ai_access = assistant_api.AssistantAccess(request.state.identity_subject, sid,
                                                               request.state.identity_issuer)
            request.state.ai_access = item.ai_access
            if path.startswith('/api/ai/chat'):
                if path in ('/api/ai/chat/decision', '/api/ai/chat/prepare', '/api/ai/chat/execute', '/api/ai/chat/equipment'):
                    manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
                request.state.ai_permissions = frozenset(access.get('permissions', ()))

                def check_chat_session():
                    if not manager.is_current(sid, item) or not item.access or item.ai_access.closed:
                        raise HTTPException(401, 'identity_session_required')
                    user_permissions.authorize(method, path, item.access)
                    if (bool(item.access.get('canManage')) != request.state.identity_can_manage or
                            frozenset(item.access.get('permissions', ())) != request.state.ai_permissions):
                        raise HTTPException(403, 'user_operation_forbidden')

                def active_alarms():
                    check_chat_session()
                    try:
                        result = alarm_api._proxy(manager, sid, item, 'GET', 'alarms', None, None)
                    except AuthenticationError:
                        raise HTTPException(401, 'identity_session_required') from None
                    return json.loads(result.body)['active']

                request.state.ai_recheck = check_chat_session
                request.state.ai_alarms = active_alarms
        if path.startswith('/api/debug/'):
            admin_stream = request.state.diagnostics_advanced
            request.state.auth_check = lambda: _stream_access_ok(manager, sid, method, path, require_admin=admin_stream)
        if path == '/api/logs/diagnostico/services':
            if not request.state.diagnostics_advanced:
                raise HTTPException(403, 'diagnostic_administrator_required')
            if method == 'POST':
                manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
            request.state.diagnostic_bearer = item.adapter.tokens['access_token']
        if method == 'POST' and path in ('/api/updates/prepare/server', '/api/updates/install/server', '/api/updates/schedules'):
            manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
            if not user_permissions.permits(access, 'updates.install'):
                raise HTTPException(403, 'update_server_administrator_required')
            request.state.server_update_bearer = item.adapter.tokens['access_token']
        if request.url.path.startswith('/api/certificates'):
            request.state.identity_origin = manager.settings.public_origin
            request.state.identity_can_manage = bool(access.get('canManage'))

            def certificate_csrf(value):
                if not manager.is_current(sid, item):
                    raise AuthenticationError('identity_session_expired')
                manager.verify_csrf(item, value)

            def certificate_admin(operation, csrf):
                with item.lock:
                    certificate_csrf(csrf)
                    if not item.access.get('canManage'):
                        raise HTTPException(403, 'certificate_administrator_required')
                    return operation(item.adapter.tokens['access_token'])

            request.state.verify_identity_csrf = certificate_csrf
            request.state.run_certificate_admin = certificate_admin
    except CloudError as error:
        raise HTTPException(error.status,error.code) from None
    except AuthenticationError:
        raise HTTPException(401, 'identity_session_required') from None


@asynccontextmanager
async def lifespan(app: FastAPI):
    systemapi.supervisor.start()
    address_recovery = asyncio.create_task(server_address.watch(lambda: IDENTITY, app.state.viewer_address))
    assistant_cleanup = asyncio.create_task(assistant_api.cleanup_sessions())
    app.state.account_cleanup_wake = asyncio.Event()
    account_cleanup = asyncio.create_task(user_management_api.run_account_cleanup(
        lambda: IDENTITY if not (_exclusive_write or BackupJobs.active() or update_gateway.installation_pending()) else None,
        app.state.account_cleanup_wake))
    report_scheduler = asyncio.create_task(lirki_reports.run(
        lirki_api.chat_path(), lambda: getattr(IDENTITY.settings, 'issuer', None) if IDENTITY else None))
    update_checks = asyncio.create_task(update_gateway.automatic_checks(systemapi.supervisor.store.available_updates))
    planned_updates = asyncio.create_task(run_planned_updates())
    service_trust = asyncio.create_task(service_tls_trust.watch(lambda: IDENTITY.settings if IDENTITY else None))
    node_backups = asyncio.create_task(sync_node_backups())
    app.state.integration_wake = asyncio.Event()
    integrations = asyncio.create_task(integration_commands.run_worker(
        lambda: IDENTITY is not None,
        lambda: not (_exclusive_write or BackupJobs.active() or radioapi.firmware_update_active()
                    or update_gateway.installation_pending()), app.state.integration_wake))
    from node_replacement_signing import run_worker
    from gateway_recovery_api import run_worker as run_gateway_recovery_worker
    replacement_tickets = asyncio.create_task(run_worker(lambda: IDENTITY is not None))
    gateway_recovery_tickets = asyncio.create_task(run_gateway_recovery_worker(lambda: IDENTITY is not None,
                                                                             gateway_recovery_resume))
    gateway_radio_sessions = asyncio.create_task(run_radio_session_worker(lambda: IDENTITY is not None))
    registry_radio = asyncio.create_task(netapi.run_registry_radio_worker(lambda: IDENTITY is not None))
    backup_scheduler = asyncio.create_task(run_scheduler(backup_api.store, backup_api.capture_scheduled,
                                                         backup_api.resume_scheduled_server))
    try:
        yield
    finally:
        address_recovery.cancel()
        assistant_cleanup.cancel()
        account_cleanup.cancel()
        report_scheduler.cancel()
        update_checks.cancel()
        planned_updates.cancel()
        service_trust.cancel()
        node_backups.cancel()
        integrations.cancel()
        replacement_tickets.cancel()
        gateway_recovery_resume.clear()
        gateway_recovery_tickets.cancel()
        gateway_radio_sessions.cancel()
        registry_radio.cancel()
        backup_scheduler.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await address_recovery
            with suppress(asyncio.CancelledError):
                await assistant_cleanup
            with suppress(asyncio.CancelledError):
                await account_cleanup
            with suppress(asyncio.CancelledError):
                await report_scheduler
            with suppress(asyncio.CancelledError):
                await update_checks
            with suppress(asyncio.CancelledError):
                await planned_updates
            with suppress(asyncio.CancelledError):
                await service_trust
            with suppress(asyncio.CancelledError):
                await node_backups
            with suppress(asyncio.CancelledError):
                await integrations
            with suppress(asyncio.CancelledError):
                await replacement_tickets
            with suppress(asyncio.CancelledError):
                await gateway_recovery_tickets
            with suppress(asyncio.CancelledError):
                await gateway_radio_sessions
            with suppress(asyncio.CancelledError):
                await registry_radio
            with suppress(asyncio.CancelledError):
                await backup_scheduler
        finally:
            await run_in_threadpool(systemapi.supervisor.close)
            if IDENTITY is not None:
                await run_in_threadpool(IDENTITY.close)
            await run_in_threadpool(cloud_runtime.clients.close)


def _deliver_node_backup():
    def read_revision(node_id, revision):
        params = {'limit': 1}
        if revision is not None:
            params['before'] = revision + 1
        try:
            response = cloud_runtime.request('GET', node_backup_api.cloud_path(node_id),
                                             params=params, timeout=15)
            records = node_backup_api.checked_revisions(response, node_id)
            if len(records) > 1:
                raise CloudError('node_configuration_response_invalid')
            return records[0] if records else None
        except CloudError as error:
            raise OutboxDeliveryError(error.status, error.code) from None

    def send(node_id, body):
        try:
            return cloud_runtime.request('POST', node_backup_api.cloud_path(node_id), body=body, timeout=15)
        except CloudError as error:
            raise OutboxDeliveryError(error.status, error.code) from None

    with setup_state.runtime_write_access() as allowed:
        if allowed:
            return node_backup_api.sync_queue().deliver_one(cloud_runtime.deployment_id(), send, read_revision=read_revision)


async def sync_node_backups():
    while True:
        await asyncio.sleep(3)
        if IDENTITY is not None:
            with suppress(CloudError, OutboxError):
                await run_in_threadpool(_deliver_node_backup)
            with suppress(CloudError, RemoteBackupError):
                await run_in_threadpool(_deliver_node_recovery)


def _deliver_node_recovery():
    def send(record):
        return cloud_runtime.request('POST', GATEWAY_RECOVERY_ENROLLMENT_PATH,
                                     body=record, timeout=15)

    with setup_state.runtime_write_access() as allowed:
        if allowed:
            manager = RemoteNodeBackups(netstatus.DB_PATH)
            deployment, gateway = cloud_runtime.deployment_id(), cloud_runtime.gateway_uid()
            if manager.needs_recovery_authority(deployment, gateway):
                anchor = node_backup_api.replacement_authority()
                if anchor['deployment_id'] != deployment:
                    raise CloudError('node_replacement_authority_response_invalid')
                manager.install_recovery_authority(deployment, gateway, bytes.fromhex(anchor['public_key']))
            return manager.deliver_recovery(deployment, send)


def load_viewer_history(change, settings):
    change.load(settings)
    if change.pending or change.retired or not change.path or not change.path.exists():
        return
    # El cambio de emisor conserva el origen retirado, sin reabrir solicitudes de otra sesión.
    if server_endpoint.read().get('active'):
        original = IdentitySettings.load(change.identity, select=False)
        if original.issuer != settings.issuer and original.public_origin == settings.public_origin:
            previous = viewer_address.AddressChange(change.identity)
            previous.load(original)
            if not previous.pending and original.client_id == settings.client_id:
                change.retired = previous.retired


app = FastAPI(title="ModuLinkr", lifespan=lifespan, docs_url=None, redoc_url=None,
              openapi_url=None)
app.state.viewer_address = viewer_address.AddressChange(configuration)
if IDENTITY:
    try:
        load_viewer_history(app.state.viewer_address, IDENTITY.settings)
    except (OSError, ValueError, TypeError, KeyError):
        LOG.warning('event=viewer.pending_address_invalid')
app.include_router(viewer_address.router_for(lambda: IDENTITY, require_auth, app.state.viewer_address))
app.include_router(server_address.router_for(lambda: IDENTITY, require_auth, app.state.viewer_address))


@app.exception_handler(sqlite3.Error)
async def sqlite_unavailable(request: Request, error: sqlite3.Error):
    LOG.warning("event=storage.unavailable type=%s", type(error).__name__)
    return Response(status_code=503, headers={"Cache-Control": "no-store"})


gateway_recovery_resume = RestoreInvitationResume(lambda: IDENTITY)
app.include_router(router_for(lambda: IDENTITY, on_signed_in=gateway_recovery_resume.signed_in))
app.include_router(user_management_api.router_for(lambda: IDENTITY))
app.include_router(identity_security.router_for(lambda: IDENTITY))
app.include_router(cohosted_identity.router_for(lambda: IDENTITY))
app.include_router(identity_recovery.router_for(lambda: IDENTITY))
app.include_router(wifi_recovery_api.router)
def activate_setup_identity(settings):
    global IDENTITY
    previous = IDENTITY
    IDENTITY = SessionManager(settings, authorization_loader=user_management_api.current_access)
    app.state.viewer_address.load(settings)
    if previous is not None:
        previous.close()


def reload_setup_tls():
    # El visor nativo y el de Compose recargan el certificado al cambiar el par de archivos.
    # El reinicio queda como respaldo si la conexión nueva no presenta la identidad esperada.
    if viewer_renewal.setup_certificate_active():
        return
    import signal
    os.kill(os.getpid(), signal.SIGTERM)


app.include_router(setup_api.router_for(lambda: IDENTITY is not None, activate_setup_identity, reload_setup_tls))
app.include_router(backup_api.setup_router(activate_setup_identity, protected_registry_loader=configured_registry_reader))
app.include_router(backup_api.admin_router(lambda: IDENTITY, activate_setup_identity,
                                           protected_registry_loader=configured_registry_reader))
app.include_router(backup_api.recovery_router(lambda: IDENTITY, activate_setup_identity,
                                              protected_registry_loader=configured_registry_reader))
app.include_router(node_backup_api.router_for(lambda: IDENTITY))


def setup_available(request):
    return IDENTITY is None and gui_v2.index_path() is not None and setup_api.context(request) is not None


def viewer_entry(request):
    """Resuelve los alias antes de crear una sesión. El destino nunca procede de Host."""
    if IDENTITY is None:
        return None
    primary = IDENTITY.settings.public_origin
    if setup_state.request_origin(request, primary):
        return None
    hosts = request.headers.getlist('host')
    if WEB_CERT and request.scope['scheme'] == 'https' and len(hosts) == 1:
        try:
            alias = urlsplit(setup_state.viewer_origin('https://' + hosts[0].lower()))
            target = urlsplit(setup_state.viewer_origin(primary))
        except ValueError:
            pass
        else:
            if ((alias.port or 443) == (target.port or 443)
                    and viewer_identity.certificate_alias(WEB_CERT, alias.hostname, target.hostname)):
                path = '/login?recovery=1' if request.query_params.get('recovery') == '1' else '/login'
                return RedirectResponse(primary + path, status_code=303,
                                        headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})
    if request.url.path == setup_api.PAGE:
        raise HTTPException(404)
    return gui_page(invalid_origin=True)


@app.get(setup_api.PAGE)
def setup_page(request: Request):
    entry = viewer_entry(request)
    if entry is not None:
        return entry
    if IDENTITY is not None and setup_state.request_origin(request, IDENTITY.settings.public_origin):
        return RedirectResponse('/login', status_code=303, headers=setup_api.HEADERS)
    if not setup_available(request):
        raise HTTPException(404)
    return gui_v2.index_response(gui_v2.dist() / 'index.html', settingsapi.load_settings()['locale'], setup_api.HEADERS)


async def wifi_recovery_redirect(request):
    if gui_v2.index_path() is not None and await wifi_recovery_api.hotspot_status(request):
        return RedirectResponse(wifi_recovery_api.PAGE, status_code=303, headers=wifi_recovery_api.NO_STORE)
    return None


@app.get(wifi_recovery_api.PAGE)
async def wifi_recovery_page(request: Request):
    path = gui_v2.index_path()
    if path is None or not await wifi_recovery_api.hotspot_status(request):
        raise HTTPException(404)
    return gui_v2.index_response(path, settingsapi.load_settings()['locale'], wifi_recovery_api.NO_STORE)


def gui_page(*, version=None, invalid_origin=False):
    path = gui_v2.index_path()
    if path is None:
        raise HTTPException(503, 'identity_gui_build_required')
    return gui_v2.index_response(path, settingsapi.load_settings()['locale'], version=version,
                                 invalid_origin=invalid_origin)


@app.get("/login")
async def login_page(request: Request):
    recovery = await wifi_recovery_redirect(request)
    if recovery is not None:
        return recovery
    if setup_available(request):
        return RedirectResponse(setup_api.PAGE, status_code=303, headers=setup_api.HEADERS)
    entry = viewer_entry(request)
    if entry is not None:
        return entry
    if request.query_params.get('recovery') != '1' and await _session_ok(request.cookies.get(COOKIE)):
        return RedirectResponse("/", status_code=303)
    return gui_page()


@app.get("/logout")
def logout():
    return gui_page()


@app.get('/recover-server')
def recover_server_page(request: Request):
    backup_api._recovery_origin(request, lambda: IDENTITY)
    return gui_page()


@app.get("/cert")
def descargar_cert():
    """Entrega certificados públicos para la recuperación de confianza del visor."""
    managed_root = Path(WEB_CERT).with_name('issuer-root.pem') if WEB_CERT else None
    certificate = str(managed_root) if managed_root and managed_root.is_file() else os.environ.get('MODULINKR_VIEWER_TRUST_CERT') or WEB_CERT
    try:
        if not certificate:
            raise ValueError()
        with Path(certificate).open('rb') as stream:
            content = stream.read(131073)
        if len(content) > 131072:
            raise ValueError()
        public = b''.join(leaf.public_bytes(serialization.Encoding.PEM) for leaf in x509.load_pem_x509_certificates(content))
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="certificado no disponible") from None
    return Response(public, media_type="application/x-pem-file", headers={
        'Content-Disposition': 'attachment; filename="modulinkr-gateway.pem"', 'Cache-Control': 'no-store',
    })


# ----- Módulo: estado de la red -----

red = APIRouter(prefix="/api/red", dependencies=[Depends(require_auth)])


@red.get("/resumen")
def red_resumen(request: Request):
    try:
        include_series = request.query_params.getlist('include_series') != ['false']
        snapshot = netstatus.snapshot(include_series=include_series)
        snapshot['state']['gateway_name'] = settingsapi.gateway_name()
        return dataapi.measurement_response(request, snapshot)
    except Exception as e:
        LOG.warning("event=network_snapshot.unavailable error=%s", e)
        return JSONResponse(status_code=503,
                            content={"error": "No se pudo consultar el estado de la red."})


@red.get("/estado")
def red_estado():
    try:
        return {"online_s": netstatus.ONLINE_S, **netstatus.network_state()}
    except Exception as e:                           # noqa: BLE001
        # buffer.db ausente o gateway sin arrancar: la web informa, no cae.
        LOG.warning("event=network_status.unavailable error=%s", e)
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})


@red.get("/ultimos")
def red_ultimos():
    """Últimos valores por nodo y serie de la última hora (tarjetas de la
    vista de red). Todo local, del buffer del gateway."""
    try:
        return netstatus.last_values()
    except Exception as e:                           # noqa: BLE001
        LOG.warning("event=latest_values.unavailable error=%s", e)
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})


# ----- Módulo: topología -----

topo = APIRouter(prefix="/api/topologia", dependencies=[Depends(require_auth)])


@topo.get("")
def topologia():
    try:
        return netstatus.topology()
    except Exception as e:                           # noqa: BLE001
        LOG.warning("event=topology.unavailable error=%s", e)
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})


# ----- Módulo: catálogos (apoyo de red y del módulo de datos) -----

cats = APIRouter(prefix="/api/catalogos", dependencies=[Depends(require_auth)])


@cats.get("")
def catalogos():
    try:
        return netstatus.catalogs()
    except Exception as e:                           # noqa: BLE001
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})


# ----- Módulo: datos (histórico remoto, fase 3) -----

import dataapi  # noqa: E402
import cloud_runtime

# ----- Módulo: comisionamiento de nodos por USB -----

import configapi  # noqa: E402

# ----- Módulo: radio LoRa del gateway -----

import radioapi  # noqa: E402

# ----- Módulo: ajustes del visor (preferencias del panel) -----

import settingsapi  # noqa: E402

# ----- Módulo: configuración del proveedor de IA -----

import assistant_api  # noqa: E402
import lirki_api  # noqa: E402
import lirki_reports  # noqa: E402

# ----- Módulos: configuración de MQTT y base de datos (acciones sudo) -----

import mqttapi  # noqa: E402
import mqtt_enrollment_api
import dbapi
import otaapi    # noqa: E402
import firmware_campaign_api  # noqa: E402
import firmware_attempts  # noqa: E402
import update_gateway

# ----- Módulo: parámetros de red LoRa del gateway (acción sudo) -----

import netapi  # noqa: E402

# ----- Módulo: red WiFi del gateway (acción sudo) -----

import wifiapi  # noqa: E402
import networkapi  # noqa: E402
import diagnosticsapi  # noqa: E402

# ----- Módulo: herramientas de depuración (logs en vivo por SSE) -----

import debugapi  # noqa: E402
import maintenanceapi  # noqa: E402

import commandapi  # noqa: E402
import modbusrawapi  # noqa: E402
import systemapi  # noqa: E402
import identityapi
import eventsapi
import certificate_settings_api
import locationapi
import smtp_api
import integration_api
import integration_commands
import proxy_api
import alarm_api
import bacnet_api

for r in (red, topo, cats):
    app.include_router(r)
app.include_router(commandapi.router, dependencies=[Depends(require_auth)])
app.include_router(modbusrawapi.router, dependencies=[Depends(require_auth)])
app.include_router(systemapi.router, dependencies=[Depends(require_auth)])
app.include_router(identityapi.router, dependencies=[Depends(require_auth)])
app.include_router(eventsapi.router, dependencies=[Depends(require_auth)])
app.include_router(certificate_settings_api.router, dependencies=[Depends(require_auth)])
app.include_router(locationapi.router, dependencies=[Depends(require_auth)])
app.include_router(smtp_api.router_for(lambda: IDENTITY))
app.include_router(integration_api.router_for(lambda: IDENTITY))
app.include_router(proxy_api.router_for(lambda: IDENTITY), dependencies=[Depends(require_auth)])
app.include_router(alarm_api.router_for(lambda: IDENTITY))
app.include_router(bacnet_api.router_for(lambda: IDENTITY))
# Los routers de datos y comisionamiento viven en sus módulos; la auth se
# aplica al incluirlos (las dependencias de router se fijan en el include,
# no a posteriori).
app.include_router(dataapi.router, dependencies=[Depends(require_auth)])
app.include_router(configapi.router, dependencies=[Depends(require_auth)])
app.include_router(radioapi.router, dependencies=[Depends(require_auth)])
app.include_router(settingsapi.router, dependencies=[Depends(require_auth)])
app.include_router(assistant_api.router, dependencies=[Depends(require_auth)])
app.include_router(lirki_api.router, dependencies=[Depends(require_auth)])
app.include_router(mqttapi.router, dependencies=[Depends(require_auth)])
app.include_router(mqtt_enrollment_api.router, dependencies=[Depends(require_auth)])
app.include_router(netapi.router, dependencies=[Depends(require_auth)])
app.include_router(dbapi.router, dependencies=[Depends(require_auth)])
app.include_router(otaapi.router, dependencies=[Depends(require_auth)])
app.include_router(otaapi.mesh_router, dependencies=[Depends(require_auth)])
app.include_router(firmware_campaign_api.router, dependencies=[Depends(require_auth)])
app.include_router(firmware_attempts.router, dependencies=[Depends(require_auth)])
app.include_router(update_gateway.router, dependencies=[Depends(require_auth)])
app.include_router(wifiapi.router, dependencies=[Depends(require_auth)])
app.include_router(networkapi.router, dependencies=[Depends(require_auth)])
app.include_router(diagnosticsapi.router, dependencies=[Depends(require_auth)])
app.include_router(debugapi.router, dependencies=[Depends(require_auth)])
app.include_router(maintenanceapi.router, dependencies=[Depends(require_auth)])

_active_writes = 0
_exclusive_write = False
RESTORE_PATHS = frozenset(('/api/setup/backups/apply', '/api/backups/restore', '/api/server-recovery/restore'))


async def run_planned_updates():
    global _exclusive_write
    while True:
        try:
            schedule = await run_in_threadpool(update_gateway.read_schedule)
            if schedule and update_gateway.schedule_due(schedule) and not (_active_writes or _exclusive_write):
                _exclusive_write = True
                try:
                    busy = BackupJobs.active() or radioapi.firmware_update_active()
                    await run_in_threadpool(update_gateway.schedule_tick, busy)
                finally:
                    _exclusive_write = False
        except (OSError, ValueError, HTTPException, update_gateway.UpdateError) as error:
            LOG.warning('event=updates.schedule_unavailable type=%s', type(error).__name__)
        await asyncio.sleep(5)


@app.middleware("http")
async def diagnostic_timing(request: Request, call_next):
    start = time.monotonic()
    response = await call_next(request)
    if request.url.path.startswith('/api/') and getattr(request.state, 'identity_subject', None):
        await run_in_threadpool(diagnosticsapi.trace_request, response.status_code,
                                int((time.monotonic() - start) * 1000), request.method not in ('GET', 'HEAD'))
    return response


@app.middleware("http")
async def maintenance_guard(request: Request, call_next):
    global _active_writes, _exclusive_write
    if request.method in ('GET', 'HEAD', 'OPTIONS') or request.url.path == '/api/logs/usb' or not request.url.path.startswith('/api/'):
        return await call_next(request)
    if radioapi.firmware_update_active():
        return JSONResponse(status_code=409, content={'error': 'radio_update_busy'})
    gateway_update = request.url.path == '/api/updates/install/gateway'
    restart = gateway_update or request.url.path.startswith(('/api/mantenimiento/reiniciar/', '/api/mantenimiento/nodos/'))
    restore = request.url.path in RESTORE_PATHS
    exclusive = restart or restore or request.url.path.startswith('/api/server-address/')
    if not gateway_update and await run_in_threadpool(update_gateway.installation_pending):
        return JSONResponse(status_code=409, content={'error': 'update_gateway_busy'})
    if _exclusive_write or (exclusive and _active_writes) or BackupJobs.active():
        return JSONResponse(status_code=409, content={'error': 'gateway_operation_busy'})
    # La ruta de ejecución despacha la operación interna, que obtiene su propio bloqueo.
    # Contarla dos veces impediría reservar en exclusiva una actualización o un reinicio.
    if request.url.path == '/api/ai/chat/execute':
        try:
            if await run_in_threadpool(maintenanceapi.pending):
                return JSONResponse(status_code=409, content={'error': 'gateway_maintenance_busy'})
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={'error': exc.detail})
        return await call_next(request)
    if exclusive:
        _exclusive_write = True
    _active_writes += 1
    try:
        if await run_in_threadpool(maintenanceapi.pending):
            return JSONResponse(status_code=409, content={'error': 'gateway_maintenance_busy'})
        return await call_next(request)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={'error': exc.detail})
    finally:
        _active_writes -= 1
        if exclusive:
            _exclusive_write = False



# ----- Frontend estático -----

@app.get("/")
async def index(request: Request):
    recovery = await wifi_recovery_redirect(request)
    if recovery is not None:
        return recovery
    if setup_available(request):
        return RedirectResponse(setup_api.PAGE, status_code=303, headers=setup_api.HEADERS)
    entry = viewer_entry(request)
    if entry is not None:
        return entry
    # A diferencia de la API, la página redirige al login en vez de 401.
    if not await _session_ok(request.cookies.get(COOKIE)):
        return RedirectResponse("/login", status_code=303)
    return gui_page(version=update_gateway.gateway_version())


@app.get("/assets/{asset:path}")
def gui_asset(asset: str, request: Request):
    path = gui_v2.asset_path(asset)
    if path is None:
        raise HTTPException(404, "Recurso no disponible")
    return gui_v2.asset_response(path, request)


@app.api_route("/static/{asset:path}", methods=["GET", "HEAD"])
async def static_asset(asset: str, request: Request):
    if asset not in PUBLIC_STATIC_ASSETS:
        raise HTTPException(404)
    return await STATIC_FILES.get_response(asset, request.scope)

if IDENTITY is None:
    LOG.warning("event=auth.unavailable reason=missing_valid_identity_configuration")
LOG.info("event=web.ready buffer=%s online_s=%.0f", netstatus.DB_PATH,
         netstatus.ONLINE_S)
