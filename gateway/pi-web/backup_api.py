"""API de copias, con acceso limitado a la sesión del operador autorizado."""

from asyncio import CancelledError, create_task
from contextlib import ExitStack, closing, suppress
import fcntl
import os
from functools import lru_cache
import json
import logging
import secrets
from pathlib import Path
import sqlite3
from threading import Event, Lock, Timer
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from backup_destinations import BackupDestinationError, download_backup, list_backups, validate_destination
from backup_jobs import BackupJobs, EQUIPMENT_PENDING, ServerRestoreAttempt
from backup_registry_source import BackupRegistrySources
from backup_schedule import BackupSchedule, BackupScheduleError, FIELDS as SCHEDULE_FIELDS
from backup_server_installation import bundle_material, temporary_server_installer
from backup_snapshot import GatewaySnapshotError
from backup_store import (BackupArchiveError, BackupIntegrityError, BackupStore, BackupStoreError, HANDLE, _lock_upload,
                          archive_passphrase)
from buffer import arm_inplace_catalog_recovery, stage_inplace_catalog_recovery
from cloud_client import CloudError
import cloud_runtime
import gateway_recovery_api
from identity_api import COOKIE, ensure_origin
from identity_session import IdentitySettings
from keycloak_auth import AuthenticationError
import netstatus
from node_config_outbox import OutboxError, has_pending_backup
import scheduled_server_backup
from server_backup_access import BackupAccess
from server_backup_transport import (FINGERPRINT as BACKUP_FINGERPRINT, SERVER_MEMBER, activate_equipment_registry,
                                     request_equipment_registry_challenge, require_equipment_recovery, restore_server,
                                     verify_equipment_registry)
from server_recovery_state import COOKIE as RECOVERY_COOKIE
from server_recovery_state import RecoveryError, SESSION_LIFETIME, ServerRecoveryState
import settingsapi
import setup_api
from setup_backup_restore import completed_setup_restore, operation_id, recover_installation
from setup_ssh import host_address
import setup_state
from update_gateway import gateway_version
from user_management_api import session_error


NO_STORE = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
RECOVERY_PREFIX = '/api/server-recovery'
LOG = logging.getLogger(__name__)


def store() -> BackupStore:
    identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or setup_state.DEFAULT_IDENTITY)
    return BackupStore(identity.parent / 'backups')


def recovery_state() -> ServerRecoveryState:
    identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or setup_state.DEFAULT_IDENTITY)
    return ServerRecoveryState(identity.parent / 'server-recovery')


def _recovery_origin(request, get_identity):
    manager = get_identity()
    if manager is None:
        raise HTTPException(404, 'server_recovery_unavailable', headers=NO_STORE)
    origin = setup_state.request_origin(request, manager.settings.public_origin)
    if (not origin
            or request.method == 'POST' and (request.headers.getlist('origin') != [origin]
                                            or request.headers.get('sec-fetch-site') not in (None, 'same-origin'))):
        raise HTTPException(403, 'setup_origin_invalid', headers=NO_STORE)


def _failure(code):
    status = {'backup_unknown': 404, 'backup_session_expired': 401, 'backup_storage_unavailable': 503,
              'backup_upload_too_large': 413, 'backup_source_untrusted': 403, 'backup_restore_running': 409}.get(code, 400)
    return HTTPException(status, code, headers=NO_STORE)


async def _body(request, fields, *, limit=12 * 1024):
    try:
        return await setup_api._json(request, fields, limit=limit)
    except setup_state.SetupError:
        raise _failure('backup_request_invalid') from None


async def _call(action, *args, **kwargs):
    try:
        return await run_in_threadpool(action, *args, **kwargs)
    except (BackupStoreError, BackupArchiveError, BackupDestinationError, BackupScheduleError,
            GatewaySnapshotError, setup_state.SetupError) as error:
        raise _failure(str(error)) from None
    except RecoveryError as error:
        status = {'server_recovery_rate_limited': 429, 'server_recovery_storage_unavailable': 503,
                  'server_recovery_credential_exists': 409}.get(error.code, 401)
        headers = dict(NO_STORE)
        if error.retry_after:
            headers['Retry-After'] = str(error.retry_after)
        raise HTTPException(status, error.code, headers=headers) from None
    except CloudError as error:
        raise HTTPException(error.status, error.code, headers=NO_STORE) from None
    except OSError:
        raise _failure('backup_storage_unavailable') from None


class BackupDownload(Response):
    def __init__(self, backup: BackupStore, identifier: str):
        super().__init__()
        self.backup = backup
        self.identifier = identifier

    async def __call__(self, scope, receive, send):
        with ExitStack() as lease:
            path, info = await _call(lease.enter_context, self.backup.using_export(self.identifier))
            suffix = 'mlbackup' if info['encrypted'] else 'tar.gz'
            response = FileResponse(path, filename=f"modulinkr-{info['component']}-{self.identifier}.{suffix}",
                                    media_type='application/octet-stream', headers=NO_STORE,
                                    background=self.background)
            await response(scope, receive, send)


def _capture_gateway(passphrase, *, identifier=None):
    uid = cloud_runtime.gateway_uid()
    try:
        identity = IdentitySettings.load(os.environ.get('MODULINKR_IDENTITY_CONFIG') or setup_state.DEFAULT_IDENTITY)
    except (OSError, ValueError, TypeError):
        raise BackupStoreError('backup_gateway_identity_invalid') from None
    return store().create_gateway(gateway_version() or 'development', archive_passphrase(passphrase),
                                  database=Path(netstatus.DB_PATH), preferences=Path(settingsapi.SETTINGS_PATH),
                                  deployment_id=cloud_runtime.deployment_id(), gateway_uid=uid,
                                  public_origin=identity.public_origin, identifier=identifier)


def _gateway_has_pending_node_configurations():
    try:
        scope = cloud_runtime.deployment_id()
        database = Path(netstatus.DB_PATH).absolute().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(database, uri=True, timeout=2)) as connection:
            return has_pending_backup(connection, scope)
    except sqlite3.Error as error:
        if netstatus.database_missing(error):
            return False
        raise _failure('backup_storage_unavailable') from error
    except (CloudError, OSError, OutboxError):
        return False


def _server_defaults():
    try:
        host = urlsplit(cloud_runtime.settings().url).hostname
        return scheduled_server_backup.connection_defaults(host) if host else None
    except (CloudError, OSError, ValueError, setup_state.SetupError):
        return None


def _schedule_status(component):
    schedule = BackupSchedule(store(), component)
    available = component == 'gateway' or scheduled_server_backup.available(urlsplit(cloud_runtime.settings().url).hostname)
    return {**schedule.status(), 'source_available': available}


def _configure_schedule(component, values):
    schedule = BackupSchedule(store(), component)
    server_source = None
    if component == 'server':
        host = urlsplit(cloud_runtime.settings().url).hostname
        origin = scheduled_server_backup.source_origin(host)
        if origin is None and values['enabled'] is True:
            raise BackupScheduleError('backup_schedule_source_unavailable')
        server_source = host, origin
    schedule.configure(values, server_source=server_source)
    return _schedule_status(component)


def capture_scheduled(component, passphrase, identifier):
    try:
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                raise BackupScheduleError('backup_restore_running')
            if component == 'gateway':
                _capture_gateway(passphrase, identifier=identifier)
                return
            backup = store()
            host = urlsplit(cloud_runtime.settings().url).hostname
            origin = scheduled_server_backup.source_origin(host)
            backup.acknowledge_server_captures(host, origin, scheduled_server_backup.acknowledge)
            encryption = archive_passphrase(passphrase)

            def source(stage):
                nonlocal origin
                files, receipt = scheduled_server_backup.capture(stage, identifier, host,
                    limit=backup.upload_limit(copies=2), include_recovery_authority=encryption is not None)
                origin = receipt['ssh_fingerprint']
                return files, receipt

            record = backup.create('server', '', encryption, source, metadata={}, identifier=identifier)
        backup.acknowledge_server_captures(host, origin, scheduled_server_backup.acknowledge)
        return record
    except scheduled_server_backup.ServerCaptureExhausted as error:
        raise BackupScheduleError(str(error), retry=False) from None
    except (BackupStoreError, BackupArchiveError, GatewaySnapshotError, setup_state.SetupError, CloudError) as error:
        raise BackupScheduleError(str(error)) from None


def resume_scheduled_server():
    source = None
    try:
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                return False
            host = urlsplit(cloud_runtime.settings().url).hostname
            scheduled_server_backup.resume_replacement(host)
            origin = scheduled_server_backup.source_origin(host)
            if origin is None:
                return
            source = host, origin
            backup = store()
            schedule = BackupSchedule(backup, 'server')
            with _lock_upload(schedule.directory, fcntl.LOCK_EX | fcntl.LOCK_NB):
                backup.acknowledge_server_captures(host, origin, scheduled_server_backup.acknowledge)
                blocked = backup.blocked_server_captures(host, origin)
                if blocked:
                    passphrase = archive_passphrase(schedule._load()['config']['passphrase'])
                    for identifier, digest, encrypted in blocked:
                        _repair_scheduled_server_capture(backup, schedule, source, identifier, digest,
                                                         passphrase if encrypted else None)
                    backup.acknowledge_server_captures(host, origin, scheduled_server_backup.acknowledge)
    except (ValueError, OSError):
        LOG.debug('Scheduled backup server retry pending')
    return source


def _repair_scheduled_server_capture(backup, schedule, source, identifier, digest, passphrase):
    host, origin = source

    def collect(stage):
        return scheduled_server_backup.capture(stage, identifier, host, limit=backup.upload_limit(copies=2),
                                               original=(origin, digest), include_recovery_authority=passphrase is not None)

    try:
        try:
            backup.repair_server_capture(identifier, host, origin, passphrase, collect)
        except BackupIntegrityError:
            # La copia local se conserva mientras el Servidor todavía pueda aportar el original.
            scheduled_server_backup.check_original_capture(identifier, digest, host, origin)
            raise
    except scheduled_server_backup.ServerCaptureGone:
        schedule.settle_unavailable_server_capture(identifier)
        backup.close_server_repair(identifier, host, origin)
    except (ValueError, OSError):
        LOG.debug('Scheduled backup archive repair pending')


def _backup_destination(backup, component, destination):
    if component not in ('gateway', 'server'):
        raise BackupStoreError('backup_component_mismatch')
    if destination is None:
        return BackupSchedule(backup, component).saved_destination()
    return validate_destination(destination)


def _import_backup(backup, owner, component, destination, filename, cancelled, registry_sources):
    target = _backup_destination(backup, component, destination)
    if not isinstance(filename, str) or not filename.startswith(f'modulinkr-{component}-'):
        raise BackupStoreError('backup_component_mismatch')
    backup.clean_uploads()
    with backup.receive(owner) as (identifier, stream):
        download_backup(target, filename, stream, max_bytes=backup.upload_limit(), cancelled=cancelled)
        if cancelled():
            raise BackupStoreError('backup_destination_transfer_cancelled')
    _, entry = backup._upload(owner, identifier)
    if component == 'server':
        registry_sources.associate(owner, identifier, target, expires_at=entry['expires_at'])
    return {'upload_id': identifier, 'encrypted': entry['encrypted']}


def _file_routes(router, owner_for, registry_sources):
    @router.post('/uploads')
    async def upload(request: Request):
        owner = await owner_for(request)
        if request.headers.get('content-type') != 'application/octet-stream':
            raise _failure('backup_request_invalid')
        backup = await _call(store)
        await _call(backup.clean_uploads)
        maximum = await _call(backup.upload_limit)
        size = 0
        try:
            with backup.receive(owner) as (identifier, stream):
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > maximum:
                        raise _failure('backup_upload_too_large')
                    await run_in_threadpool(stream.write, chunk)
            return JSONResponse(await _call(backup.upload_status, owner, identifier), headers=NO_STORE)
        except BackupStoreError as error:
            raise _failure(str(error)) from None
        except OSError:
            raise _failure('backup_storage_unavailable') from None

    @router.post('/inspect')
    async def inspect(request: Request):
        owner = await owner_for(request)
        values = await _body(request, {'upload_id', 'component', 'passphrase'})
        try:
            secret = archive_passphrase(values['passphrase'])
        except BackupStoreError as error:
            raise _failure(str(error)) from None
        backup = await _call(store)
        result = await _call(backup.inspect, owner, values['upload_id'], values['component'], secret)
        return JSONResponse(result, headers=NO_STORE)

    @router.post('/destinations/backups')
    async def remote_backups(request: Request):
        await owner_for(request)
        values = await _body(request, {'component', 'destination'})
        backup = await _call(store)
        target = await _call(_backup_destination, backup, values['component'], values['destination'])
        result = await _call(list_backups, target, values['component'])
        return JSONResponse({'backups': result}, headers=NO_STORE)

    @router.post('/destinations/import')
    async def remote_upload(request: Request):
        owner = await owner_for(request)
        values = await _body(request, {'component', 'destination', 'filename'})
        backup = await _call(store)
        disconnected = Event()

        async def watch_disconnect():
            while True:
                if (await request.receive())['type'] == 'http.disconnect':
                    disconnected.set()
                    return

        watcher = create_task(watch_disconnect())
        try:
            result = await _call(_import_backup, backup, owner, values['component'], values['destination'],
                                 values['filename'], disconnected.is_set, registry_sources)
            return JSONResponse(result, headers=NO_STORE)
        finally:
            disconnected.set()
            watcher.cancel()
            with suppress(CancelledError):
                await watcher


def _restore_registry_proof(sources, owner, upload_id, *, validate, remote, mode, snapshot_id, deployment_id,
                            operation_id):
    validate()
    try:
        protected = sources.resolve_protected(owner, upload_id)
        if protected is None:
            raise setup_state.SetupError('server_backup_trust_recovery_required')
        validate()
        challenge = request_equipment_registry_challenge(remote, mode, snapshot_id, deployment_id,
                                                         operation_id=operation_id)
        proof = protected(challenge)
    except (BackupStoreError, setup_state.SetupError):
        raise
    except (OSError, BackupDestinationError, ValueError):
        raise setup_state.SetupError('server_backup_trust_recovery_required') from None
    validate()
    return proof


def _verify_restore_registry(backup, sources, owner, upload_id, *, validate, remote, mode, snapshot_id, deployment_id,
                             operation_id):
    validate()
    if backup.upload_status(owner, upload_id)['encrypted'] is not True:
        raise setup_state.SetupError('server_backup_trust_recovery_required')
    proof = _restore_registry_proof(sources, owner, upload_id, validate=validate, remote=remote, mode=mode,
                                    snapshot_id=snapshot_id, deployment_id=deployment_id, operation_id=operation_id)
    verify_equipment_registry(remote, mode, snapshot_id, deployment_id, operation_id=operation_id, proof=proof)
    validate()


def _activate_restore_registry(sources, owner, upload_id, archive, fingerprint, host, *, validate, remote, mode,
                               snapshot_id, deployment_id, operation_id, gateway_uid):
    def proof():
        return _restore_registry_proof(sources, owner, upload_id, validate=validate, remote=remote, mode=mode,
                                       snapshot_id=snapshot_id, deployment_id=deployment_id, operation_id=operation_id)

    validate()
    result = activate_equipment_registry(remote, mode, archive, fingerprint, host, snapshot_id=snapshot_id,
                                         deployment_id=deployment_id, operation_id=operation_id, proof=proof)
    if result['gateway_uid'] != gateway_uid:
        raise setup_state.SetupError('server_backup_trust_recovery_required')
    validate()
    return result


def _server_routes(router, owner_for, access, public_origin, *, registry_sources=None, standalone=True,
                   activate_identity=None):
    @router.post('/access/key')
    async def ssh_key(request: Request):
        owner = await owner_for(request)
        await _body(request, set())
        return JSONResponse({'public_key': await _call(access.public_key, owner)}, headers=NO_STORE)

    @router.post('/access/host')
    async def ssh_host(request: Request):
        owner = await owner_for(request)
        data = await _body(request, {'address'})
        return JSONResponse(await _call(access.host, owner, data['address']), headers=NO_STORE)

    @router.post('/access/check')
    async def ssh_check(request: Request):
        owner = await owner_for(request)
        data = await _body(request, {'address', 'ssh_user', 'ssh_fingerprint', 'sudo_password', 'mode'})
        return JSONResponse(await _call(access.check, owner, data), headers=NO_STORE)

    if not standalone:
        return

    remember_equipment = _equipment_routes(router, owner_for)

    @router.post('/restore')
    async def restore(request: Request):
        owner, principal, validate_owner = await owner_for(request, continuation=True)
        data = await _body(request, {'upload_id', 'component', 'backup_fingerprint', 'server_host', 'access_id'})
        fingerprint, host = data['backup_fingerprint'], data['server_host']
        if (data['component'] != 'server' or not isinstance(fingerprint, str) or not BACKUP_FINGERPRINT.fullmatch(fingerprint)
                or not isinstance(host, str) or not 1 <= len(host) <= 253):
            raise _failure('backup_request_invalid')
        backup = await _call(store)
        await _call(backup.verified, owner, data['upload_id'], 'server')
        jobs = await _call(BackupJobs, backup.directory / 'jobs')
        origin = public_origin(request)
        bundle = lru_cache(maxsize=1)(bundle_material)
        remote, mode, job_access, attempt = None, None, None, None
        host = await _call(host_address, host)

        def prepare():
            nonlocal remote, mode, job_access
            validate_owner()
            remote, mode, job_access = access.take_for_restore(owner, data['access_id'])
            return job_access

        def prepare_install(source):
            return temporary_server_installer(bundle(), mode, host, origin, source=source, remote=remote,
                                              recovery_deployment=attempt.deployment_id or cloud_runtime.deployment_id())

        def apply():
            nonlocal attempt
            with backup.using_verified(owner, data['upload_id'], 'server') as (stage, _, manifest):
                if not isinstance(manifest, str) or not BACKUP_FINGERPRINT.fullmatch(manifest):
                    raise BackupStoreError('backup_archive_invalid')
                validate_owner()
                scope = dict(origin=origin, host=host, mode=mode, ssh_host=remote.host,
                             ssh_fingerprint=remote.fingerprint, source_fingerprint=fingerprint, manifest=manifest)
                attempt = ServerRestoreAttempt(jobs.directory, scope, principal, job_access['job_id'])
                if attempt.deployment_id is not None:
                    if cloud_runtime.deployment_id() != attempt.deployment_id:
                        raise BackupStoreError('backup_gateway_identity_invalid')
                    received = require_equipment_recovery(remote, mode, attempt.snapshot_id,
                                                          operation_id=attempt.operation_id,
                                                          allow_unconfirmed=not attempt.confirmed)
                    if received is not None:
                        attempt.checkpoint(attempt.snapshot_id, attempt.deployment_id, confirmed=True)
                        if (received['equipment_state'] == 'gateway_reenrolled'
                                and (not attempt.registry_requested or received.get('registry_state') == 'activated')):
                            reestablish('reenroll', validate_owner, completed_only=True)
                            return None
                        return EQUIPMENT_PENDING

                inplace_database = None

                def checkpoint(snapshot_id, *, suspended):
                    nonlocal inplace_database
                    deployment = cloud_runtime.deployment_id() if suspended else None
                    attempt.checkpoint(snapshot_id, deployment)
                    database = Path(netstatus.DB_PATH)
                    if not suspended and database.exists():
                        try:
                            stage_inplace_catalog_recovery(database, attempt.operation_id, cloud_runtime.deployment_id())
                        except (OSError, sqlite3.Error, ValueError, CloudError):
                            raise setup_state.SetupError('backup_gateway_database_invalid') from None
                        inplace_database = database

                result = restore_server(remote, mode, stage / SERVER_MEMBER, fingerprint, host,
                                        prepare_install=prepare_install, bundle=bundle, operation_id=attempt.operation_id,
                                        on_inspected=checkpoint)
                if isinstance(result, dict) and result.get('equipment_state') == 'suspended':
                    attempt.checkpoint(result['snapshot_id'], attempt.deployment_id, confirmed=True)
                    return EQUIPMENT_PENDING
                if inplace_database is not None:
                    try:
                        arm_inplace_catalog_recovery(inplace_database, attempt.operation_id)
                    except (OSError, sqlite3.Error, ValueError):
                        raise setup_state.SetupError('backup_gateway_database_invalid') from None

        def reestablish(method, validate, *, completed_only=False):
            from operating_gateway_recovery import recover_operating_gateway

            def validate_continuation():
                validate()
                validate_owner()
                attempt.require_current()

            def reenroll(*, completed_only=False):
                return recover_operating_gateway(remote=remote, mode=mode, server_host=host, origin=origin,
                    deployment=attempt.deployment_id, snapshot_id=attempt.snapshot_id, operation_id=attempt.operation_id,
                    validate_session=validate_continuation, completed_only=completed_only)

            if method == 'verify_registry':
                with backup.using_verified(owner, data['upload_id'], 'server') as (stage, _, manifest):
                    if manifest != attempt.scope['manifest']:
                        raise BackupStoreError('backup_archive_invalid')
                    validate_continuation()
                    scope = dict(snapshot_id=attempt.snapshot_id, operation_id=attempt.operation_id)
                    equipment = require_equipment_recovery(remote, mode, **scope)
                    if equipment.get('registry_state') == 'activated':
                        identity = reenroll(completed_only=True)
                    else:
                        options = dict(remote=remote, mode=mode, deployment_id=attempt.deployment_id,
                                       validate=validate_continuation, **scope)
                        _verify_restore_registry(backup, registry_sources, owner, data['upload_id'], **options)
                        attempt.request_registry()
                        identity = reenroll()
                        equipment = require_equipment_recovery(remote, mode, **scope)
                        gateway_uid = equipment.get('device_uid')
                        if equipment['equipment_state'] != 'gateway_reenrolled' or not gateway_uid:
                            raise setup_state.SetupError('server_backup_trust_recovery_required')
                        _activate_restore_registry(registry_sources, owner, data['upload_id'], stage / SERVER_MEMBER,
                                                   fingerprint, host, gateway_uid=gateway_uid, **options)
                        completed = require_equipment_recovery(remote, mode, **scope)
                        if (completed.get('registry_state') != 'activated'
                                or completed.get('device_uid') != gateway_uid):
                            raise setup_state.SetupError('server_backup_trust_recovery_required')
            else:
                identity = reenroll(completed_only=completed_only)
            activate_identity(identity)

        def finish_attempt():
            if attempt is not None:
                attempt.complete()

        result = await _call(jobs.start, owner, apply, prepare=prepare,
                             on_equipment_pending=lambda job: remember_equipment(job, reestablish, finish_attempt),
                             on_completed=finish_attempt)
        return JSONResponse(result, headers=NO_STORE)

    @router.get('/restore/{job_id}')
    async def restore_status(job_id: str, request: Request):
        capability = request.headers.get('x-modulinkr-backup-operation')
        owner = None if capability else await owner_for(request)
        backup = await _call(store)
        jobs = await _call(BackupJobs, backup.directory / 'jobs')
        return JSONResponse(await _call(jobs.status, job_id, owner, capability), headers=NO_STORE)


def _equipment_routes(router, owner_for):
    pending = {}
    lock = Lock()

    def forget(job_id):
        with lock:
            pending.pop(job_id, None)

    def remember(job_id, continue_restore, on_completed=None):
        timer = Timer(SESSION_LIFETIME, forget, args=(job_id,))
        timer.daemon = True
        with lock:
            pending[job_id] = (continue_restore, timer, on_completed)
        timer.start()

    @router.post('/restore/{job_id}/equipment')
    async def restore_equipment(job_id: str, request: Request):
        owner = await owner_for(request)
        values = await _body(request, {'method'})
        method = values['method']
        confirmation = request.headers.get('x-modulinkr-backup-confirmation')
        if (method not in ('verify_registry', 'reenroll')
                or confirmation is not None and not HANDLE.fullmatch(confirmation)):
            raise _failure('backup_request_invalid')
        backup = await _call(store)
        jobs = await _call(BackupJobs, backup.directory / 'jobs')
        found = await _call(jobs.status, job_id, owner)
        if found['state'] != EQUIPMENT_PENDING:
            raise _failure('backup_restore_not_pending')
        with lock:
            continuation = pending.get(job_id)
        if continuation is None:
            raise _failure('backup_session_expired')
        apply, timer, on_completed = continuation

        def validate():
            if not timer.is_alive():
                raise setup_state.SetupError('backup_session_expired')

        def finish():
            validate()
            return apply(method, validate)

        def finish_receipt():
            timer.cancel()
            forget(job_id)
            if on_completed is not None:
                on_completed()

        return JSONResponse(await _call(jobs.continue_equipment, job_id, owner, finish, method=method,
                                        confirmation_id=confirmation, on_completed=finish_receipt),
                            headers=NO_STORE)

    return remember


def setup_router(activate_identity, *, protected_registry_loader=None):
    router = APIRouter(prefix='/api/setup/backups')
    access = BackupAccess()
    registry_sources = BackupRegistrySources(protected_loader=protected_registry_loader)

    async def owner_for(request):
        current = setup_api.context(request)
        if current is None:
            raise HTTPException(404, 'setup_closed', headers=NO_STORE)
        state, origin, _ = current
        if request.headers.getlist('origin') != [origin] or request.headers.get('sec-fetch-site') not in (None, 'same-origin'):
            raise HTTPException(403, 'setup_origin_invalid', headers=NO_STORE)
        credential = request.cookies.get(setup_api.COOKIE)
        try:
            await run_in_threadpool(state.session, credential)
        except setup_state.SetupError:
            raise _failure('backup_session_expired') from None
        return 'setup:' + credential

    remember_equipment = _equipment_routes(router, owner_for)

    @router.post('/apply')
    async def apply_backup(request: Request):
        owner = await owner_for(request)
        data = await _body(request, {'gateway', 'server', 'access_id', 'backup_fingerprint', 'server_host'})
        server_id, fingerprint, host = data['server'], data['backup_fingerprint'], data['server_host']
        if (server_id is not None and not isinstance(server_id, str) or not isinstance(host, str)
                or not 1 <= len(host) <= 253
                or server_id is not None and (not isinstance(fingerprint, str) or not BACKUP_FINGERPRINT.fullmatch(fingerprint))):
            raise _failure('backup_request_invalid')
        backup = await _call(store)
        await _call(backup.verified, owner, data['gateway'], 'gateway')
        if server_id is not None:
            await _call(backup.verified, owner, server_id, 'server')
        state, origin, _ = setup_api.context(request)
        token = request.cookies.get(setup_api.COOKIE)
        jobs = await _call(BackupJobs, backup.directory / 'jobs')
        remote, mode, restore_job_id = None, None, None

        def prepare():
            nonlocal remote, mode, restore_job_id
            remote, mode, job_access = access.take_for_restore(owner, data['access_id'])
            restore_job_id = job_access['job_id']
            return job_access

        def apply(equipment_action=None, _validate=None):
            with ExitStack() as inputs:
                gateway, metadata, gateway_manifest = inputs.enter_context(
                    backup.using_verified(owner, data['gateway'], 'gateway'))
                server, server_manifest = None, None
                if server_id is not None:
                    server, _, server_manifest = inputs.enter_context(backup.using_verified(owner, server_id, 'server'))
                    if server_manifest is None:
                        raise setup_state.SetupError('backup_archive_invalid')
                operation = operation_id(gateway_manifest, server_manifest, hostname=host, mode=mode,
                                         ssh_fingerprint=remote.fingerprint, backup_fingerprint=fingerprint)

                def validate():
                    _validate()
                    state.session(token)

                def verify_registry(snapshot_id, deployment_id, server_operation):
                    _verify_restore_registry(backup, registry_sources, owner, server_id, validate=validate,
                                             remote=remote, mode=mode, snapshot_id=snapshot_id,
                                             deployment_id=deployment_id, operation_id=server_operation)

                def activate_registry(snapshot_id, deployment_id, server_operation, gateway_uid):
                    return _activate_restore_registry(registry_sources, owner, server_id, server / SERVER_MEMBER,
                        fingerprint, host, validate=validate, remote=remote, mode=mode, snapshot_id=snapshot_id,
                        deployment_id=deployment_id, operation_id=server_operation, gateway_uid=gateway_uid)

                registry_verification = verify_registry if equipment_action == 'verify_registry' else None
                registry_activation = activate_registry if equipment_action == 'verify_registry' else None
                return recover_installation(
                    remote=remote, mode=mode, origin=origin, state=state, token=token, gateway_stage=gateway,
                    gateway_metadata=metadata, server_stage=server, server_host=host, fingerprint=fingerprint,
                    operation=operation, activate_identity=activate_identity, equipment_action=equipment_action,
                    restore_job_id=restore_job_id, verify_registry=registry_verification,
                    activate_registry=registry_activation)

        result = await _call(jobs.start, owner, apply, prepare=prepare,
                             on_equipment_pending=lambda job: remember_equipment(job, apply))
        return JSONResponse(result, headers=NO_STORE)

    @router.get('/restore/{job_id}')
    async def restore_status(job_id: str, request: Request):
        capability = request.headers.get('x-modulinkr-backup-operation')
        owner = None if capability else await owner_for(request)
        backup = await _call(store)
        jobs = await _call(BackupJobs, backup.directory / 'jobs')
        result = await _call(jobs.status, job_id, owner, capability, completion_check=completed_setup_restore)
        return JSONResponse(result, headers=NO_STORE)

    _file_routes(router, owner_for, registry_sources)
    _server_routes(router, owner_for, access, lambda request: setup_api.context(request)[1], standalone=False)
    return router


def admin_router(get_identity, activate_identity=None, *, protected_registry_loader=None):
    router = APIRouter(prefix='/api/backups')
    access = BackupAccess()
    registry_sources = BackupRegistrySources(protected_loader=protected_registry_loader)

    async def owner_for(request, *, continuation=False, session=False, capture=False):
        manager = get_identity()
        if manager is None:
            raise HTTPException(503, 'identity_configuration_required', headers=NO_STORE)
        sid = request.cookies.get(COOKIE)
        if request.method == 'POST':
            ensure_origin(request, manager)
        try:
            item = await manager.require_async(sid)
            if not item.access or not (item.access.get('canManage') or
                    capture and 'backups.create' in item.access.get('permissions', ())):
                raise HTTPException(403, 'backup_administrator_required', headers=NO_STORE)
            if request.method == 'POST':
                manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status, error.code, headers=NO_STORE) from None
        if session:
            return manager, sid, item
        owner = 'administrator:' + sid
        if not continuation:
            return owner
        subject = item.adapter.claims.get('sub')
        if not isinstance(subject, str) or not subject:
            raise _failure('backup_session_expired')
        principal = 'administrator:' + json.dumps([manager.settings.issuer, subject], separators=(',', ':'))

        def validate():
            if get_identity() is not manager or not manager.is_current(sid, item) or not (item.access or {}).get('canManage'):
                raise setup_state.SetupError('backup_session_expired')

        return owner, principal, validate

    @router.get('')
    async def list_backups(request: Request):
        _, _, item = await owner_for(request, capture=True, session=True)
        backup = await _call(store)
        rows = await _call(backup.list)
        # El permiso de creación no da acceso a los archivos de otras sesiones.
        if not item.access.get('canManage'):
            rows = [row for row in rows if row['backup_id'] in item.created_backups]
        return JSONResponse({'backups': rows, 'server': await _call(_server_defaults),
                             'gateway_has_pending_node_configurations': await _call(_gateway_has_pending_node_configurations)},
                            headers=NO_STORE)

    @router.get('/recovery-code')
    async def recovery_status(request: Request):
        await owner_for(request)
        configured = await _call(recovery_state().configured)
        return JSONResponse({'configured': configured}, headers=NO_STORE)

    @router.post('/recovery-code')
    async def generate_recovery_code(request: Request):
        await owner_for(request)
        values = await _body(request, {'rotate'})
        if type(values['rotate']) is not bool:
            raise _failure('backup_request_invalid')
        code = await _call(recovery_state().issue, rotate=values['rotate'])
        return JSONResponse({'recovery_code': code}, headers=NO_STORE)

    @router.get('/access/source')
    async def probe_source(request: Request):
        await owner_for(request, capture=True)
        settings = await _call(cloud_runtime.settings)
        result = await _call(scheduled_server_backup.probe_source, urlsplit(settings.url).hostname)
        return JSONResponse(result, headers=NO_STORE)

    @router.post('/access/source')
    async def check_source(request: Request):
        owner = await owner_for(request, capture=True)
        values = await _body(request, {'address', 'ssh_user', 'ssh_fingerprint', 'sudo_password'})
        return JSONResponse(await _call(access.check_source, owner, values), headers=NO_STORE)

    @router.post('/create')
    async def create(request: Request):
        _, sid, item = await owner_for(request, capture=True, session=True)
        delegated = not item.access.get('canManage')
        values = await _body(request, {'component', 'passphrase', 'access_id'})
        if values['component'] == 'gateway' and values['access_id'] is None:
            result = await _call(_capture_gateway, values['passphrase'])
        elif values['component'] == 'server' and values['access_id'] is None:
            # La clave de captura no admite restaurar ni ejecutar órdenes administrativas.
            server = await _call(_server_defaults)
            if not server or not server['source_available']:
                raise _failure('setup_ssh_check_required')
            result = await _call(capture_scheduled, 'server', values['passphrase'], secrets.token_hex(16))
        elif values['component'] == 'server':
            try:
                passphrase = archive_passphrase(values['passphrase'])
            except BackupStoreError as error:
                raise _failure(str(error)) from None
            remote, mode = await _call(access.take, 'administrator:' + sid, values['access_id'])
            backup = await _call(store)
            result = await _call(backup.create_server, passphrase, remote, mode)
        else:
            raise _failure('backup_component_mismatch')
        if delegated:
            item.created_backups.add(result['backup_id'])
        return JSONResponse(result, headers=NO_STORE)

    @router.get('/schedule/{component}')
    async def get_schedule(component: str, request: Request):
        await owner_for(request)
        return JSONResponse(await _call(_schedule_status, component), headers=NO_STORE)

    @router.post('/schedule/{component}')
    async def set_schedule(component: str, request: Request):
        await owner_for(request)
        values = await _body(request, SCHEDULE_FIELDS, limit=32 * 1024)
        return JSONResponse(await _call(_configure_schedule, component, values), headers=NO_STORE)

    @router.get('/{backup_id}/download')
    async def download(backup_id: str, request: Request):
        _, _, item = await owner_for(request, capture=True, session=True)
        if not item.access.get('canManage') and backup_id not in item.created_backups:
            raise _failure('backup_unknown')
        backup = await _call(store)
        return BackupDownload(backup, backup_id)

    gateway_recovery_api.register_admin_routes(router, owner_for, get_identity, _body)
    _file_routes(router, owner_for, registry_sources)
    _server_routes(router, owner_for, access, lambda _: get_identity().settings.public_origin,
                   activate_identity=activate_identity, registry_sources=registry_sources)
    return router


def recovery_router(get_identity, activate_identity=None, *, protected_registry_loader=None):
    router = APIRouter(prefix=RECOVERY_PREFIX)
    access = BackupAccess()
    registry_sources = BackupRegistrySources(protected_loader=protected_registry_loader)

    async def owner_for(request, *, continuation=False):
        _recovery_origin(request, get_identity)
        credential = request.cookies.get(RECOVERY_COOKIE)
        state = recovery_state()
        if not continuation:
            await _call(state.session, credential)
            return 'recovery:' + credential
        principal = await _call(state.continuation_owner, credential)

        def validate():
            try:
                if state.continuation_owner(credential) == principal:
                    return
            except RecoveryError:
                pass
            raise setup_state.SetupError('backup_session_expired')

        return 'recovery:' + credential, 'recovery:' + principal, validate

    @router.post('/unlock')
    async def unlock(request: Request):
        _recovery_origin(request, get_identity)
        value = await _body(request, {'recovery_code'})
        credential = await _call(recovery_state().unlock, value['recovery_code'])
        defaults = await _call(_server_defaults)
        server = {key: defaults[key] for key in ('host', 'address')} if defaults else None
        result = JSONResponse({'authorized': True, 'server': server}, headers=NO_STORE)
        result.set_cookie(RECOVERY_COOKIE, credential, secure=True, httponly=True, samesite='strict',
                          path=RECOVERY_PREFIX, max_age=SESSION_LIFETIME)
        return result

    _file_routes(router, owner_for, registry_sources)
    _server_routes(router, owner_for, access, lambda _: get_identity().settings.public_origin,
                   activate_identity=activate_identity, registry_sources=registry_sources)
    return router
