"""Estado persistente de publicaciones y paquetes preparados para el Gateway."""

from __future__ import annotations

import asyncio
from contextlib import suppress
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tarfile
import tempfile
from threading import Lock
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

import cloud_runtime
from cloud_client import CloudError
import firmwaremeta
from firmware_images import verify_node_pair
import netstatus
from update_space import SpaceRequired, check_native
from update_catalog import (CATALOG_NAME, COMPONENTS, DIGEST, GATEWAY_STATE, VERSION_DIRECTORY, UpdateError, canonical,
                            check_install_minute, clock_synchronized, download_verified,
                            matched, package_matches, package_stamp, require_newer_catalog, stored_catalog_reference,
                            unsatisfied, verify_catalog, version_number, write_bytes)

LOG = logging.getLogger('modulinkr.web.updates')
STATE = Path(os.environ.get('MODULINKR_UPDATE_STATE', str(GATEWAY_STATE)))
RUNTIME = Path('/var/lib/modulinkr-package-update')
VERSIONS = VERSION_DIRECTORY
INSTALLER = Path('/usr/local/libexec/modulinkr-start-update')
GATEWAY_UPDATE_SOCKET = os.environ.get('MODULINKR_GATEWAY_UPDATE_SOCKET')
router = APIRouter(prefix='/api/updates', tags=['updates'])
_checking = Lock()
_preparing = Lock()
_scheduling = Lock()
_preferences_lock = Lock()
_progress = None
CHECK_INTERVAL = 86400
RETRY_INTERVAL = 1800


class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    automatic: bool


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sha256: str = Field(pattern='^[a-f0-9]{64}$')


class Schedule(Selection):
    action: Literal['reserve', 'cancel']
    component: Literal['server', 'gateway']
    operation_id: str = Field(pattern='^[a-f0-9]{32}$')
    scheduled_at: int = Field(gt=0, lt=2**53, multiple_of=60)


PENDING_SCHEDULES = {'reserving', 'scheduled', 'cancelling', 'executing', 'accepted'}
SCHEDULE_FIELDS = ('component', 'sha256', 'scheduled_at', 'operation_id')


def value_at(path):
    try:
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save(name, value):
    STATE.mkdir(mode=0o700, exist_ok=True)
    write_bytes(STATE / name, canonical(value))


def current_catalog():
    path = STATE / CATALOG_NAME
    return verify_catalog(path.read_bytes()) if path.is_file() else None


def check(notify=None):
    if not _checking.acquire(blocking=False):
        return
    observed = value_at(STATE / 'observation.json')
    candidate = None
    try:
        response = cloud_runtime.request('GET', 'updates/catalog')
        checked_at, envelope = response.get('checked_at'), response.get('catalog')
        if type(checked_at) is not int or not 0 < checked_at <= time.time() + 300:
            raise UpdateError('update_catalog_invalid')
        previous = stored_catalog_reference(STATE / CATALOG_NAME)
        if envelope is None:
            if previous:
                raise UpdateError('update_catalog_unavailable')
        else:
            candidate = verify_catalog(canonical(envelope))
            require_newer_catalog(candidate, previous)
            if not previous or candidate.digest != previous.digest:
                STATE.mkdir(mode=0o700, exist_ok=True)
                write_bytes(STATE / CATALOG_NAME, candidate.raw)
        server = response.get('server_version')
        save('observation.json', {'checked_at': checked_at, 'attempted_at': int(time.time()),
                                  'server_version': server if version_number(server) else None, 'error': None})
    except (CloudError, UpdateError, OSError, ValueError, TypeError, AttributeError) as error:
        LOG.warning('event=updates.check_failed type=%s', type(error).__name__)
        observed.update(attempted_at=int(time.time()), error='update_check_failed')
        save('observation.json', observed)
        raise UpdateError('update_check_failed') from None
    finally:
        _checking.release()
    if notify is not None and candidate is not None:
        try:
            notify(component_updates(candidate))
        except (OSError, sqlite3.Error):
            LOG.warning('event=updates.notification_unavailable')


async def automatic_checks(notify):
    while True:
        observed = value_at(STATE / 'observation.json')
        if (value_at(STATE / 'preferences.json').get('automatic') is True
                and time.time() >= max((observed.get('checked_at') or 0) + CHECK_INTERVAL if not observed.get('error') else 0,
                                       (observed.get('attempted_at') or 0) + RETRY_INTERVAL)):
            with suppress(UpdateError, OSError):
                await run_in_threadpool(check, notify)
        await asyncio.sleep(60)


def gateway_version():
    try:
        value = (VERSIONS / 'gateway').read_text().strip()
        if version_number(value):
            return value
    except OSError:
        pass
    return None


def installation_pending():
    if GATEWAY_UPDATE_SOCKET:
        with suppress(UpdateError):
            return gateway_worker({'action': 'status'}).get('busy') is True
        return False
    request = value_at(STATE / 'gateway-request.json')
    requested = request.get('requested_at', 0)
    operation = value_at(RUNTIME / 'status.json')
    return (operation.get('phase') in {'preparing', 'installing', 'checking_boot'}
            and 0 <= time.time() - (operation.get('updated_at') or 0) < 900
            or 0 <= time.time() - requested < 30 and (operation.get('updated_at') or 0) < requested)


def installed_versions():
    import radioapi
    observed = value_at(STATE / 'observation.json')
    gateway = gateway_version()
    if GATEWAY_UPDATE_SOCKET:
        gateway = gateway_management().get('installed') or gateway
    return {'gateway': gateway,
            'server': observed.get('server_version') if not observed.get('error') else None,
            'radio': radioapi.installed_version()}


def package_directory(package):
    return STATE / 'packages' / package['sha256']


def selected_firmware(component, default):
    """Resuelve la imagen aprobada sin cambiar los archivos que utiliza una transferencia activa."""
    receipt = value_at(STATE / f'{component}.json')
    digest = receipt.get('sha256')
    if not matched(DIGEST, digest):
        return default
    directory = package_directory(receipt)
    try:
        # El nodo y el Gateway conservan las verificaciones que ya se aplican al firmware.
        catalog = verify_catalog((directory / CATALOG_NAME).read_bytes())
        package = catalog.data['packages'][component]
        if (package['sha256'] != digest or unsatisfied(package, installed_versions())
                or not package_matches(directory / package['asset'], package)):
            return default
        path = directory / Path(default).name
        images = value_at(directory / 'images.json')
        if path.name in images:
            with path.open('rb') as image:
                if hashlib.file_digest(image, 'sha256').hexdigest() == images[path.name]:
                    return path
    except (UpdateError, OSError, KeyError, TypeError):
        pass
    return default


def prepare_images(directory, package, component):
    artifact = directory / package['asset']
    if component == 'radio':
        paths = [artifact]
        version = firmwaremeta.image_version(artifact)
    else:
        paths = [directory / name for name in ('nodo-app.bin', 'nodo.bin')]
        with tarfile.open(artifact, 'r:gz') as archive:
            for path in paths:
                member = archive.next()
                if not member or member.name != path.name or not member.isfile() or not 0 < member.size <= 2 * 1024 * 1024:
                    raise UpdateError('update_node_package_invalid')
                with archive.extractfile(member) as source:
                    write_bytes(path, source.read())
            if archive.next() is not None:
                raise UpdateError('update_node_package_invalid')
        try:
            version, digest = verify_node_pair(directory, revision=package['commit'], sidecars=False)
        except ValueError:
            raise UpdateError('update_node_image_untrusted') from None
        if digest != package['application_sha256']:
            raise UpdateError('update_node_image_untrusted')
        write_bytes(directory / 'nodo-app.bin.sha256', digest.encode())
    if version != package['version']:
        raise UpdateError('update_firmware_version_mismatch')
    write_bytes(directory / 'images.json', canonical({path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                                       for path in paths}))


def file_stamps(component, package):
    directory = package_directory(package)
    artifact = package['asset']
    names = [artifact, CATALOG_NAME]
    if component in {'nodes', 'radio'}:
        names.append('images.json')
    if component == 'nodes':
        names.extend(('nodo-app.bin', 'nodo.bin', 'nodo-app.bin.sha256'))
    stamps = {name: package_stamp(directory / name, package['size'] if name == artifact else None) for name in names}
    return stamps if all(stamps.values()) else None


def prepared_package(component, package):
    receipt = value_at(STATE / f'{component}.json')
    if receipt.get('sha256') != package['sha256']:
        return False
    stamps = file_stamps(component, package)
    if not stamps:
        return False
    if receipt.get('files') is not None:
        expiry = receipt.get('expires_at')
        return type(expiry) is int and expiry > time.time() and receipt['files'] == stamps
    if component == 'gateway':
        return False
    directory = package_directory(package)
    try:
        cached = verify_catalog((directory / CATALOG_NAME).read_bytes())
        return cached.data['packages'][component]['sha256'] == package['sha256'] and package_matches(directory / package['asset'], package)
    except (UpdateError, OSError, KeyError):
        return False


def current_package(component, digest):
    catalog = current_catalog()
    package = catalog.data['packages'].get(component) if catalog else None
    if not package or package['sha256'] != digest:
        raise UpdateError('update_package_changed')
    return catalog, package


def progress_record(component, package, action, phase, **fields):
    return {'component': component, 'version': package['version'], 'sha256': package['sha256'],
            'action': action, 'phase': phase, 'updated_at': time.time(), **fields}


def gateway_worker(value):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(4)
            connection.connect(GATEWAY_UPDATE_SOCKET)
            connection.sendall(canonical(value) + b'\n')
            with connection.makefile('rb') as stream:
                raw = stream.readline(8193)
        if len(raw) > 8192 or not raw.endswith(b'\n'):
            raise ValueError()
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (OSError, ValueError):
        raise UpdateError('update_installer_unavailable') from None


def gateway_management():
    if GATEWAY_UPDATE_SOCKET:
        with suppress(UpdateError):
            return gateway_worker({'action': 'status'})
        return {}
    supported = INSTALLER.is_file()
    return {'managed': supported, 'separate_operations': supported, 'busy': installation_pending()}


def supports_separate_operations(status):
    return status.get('managed') is not False and status.get('separate_operations') is True


def prepare(component, digest):
    global _progress
    if not _preparing.acquire(blocking=False):
        raise UpdateError('update_preparation_running')
    package = None
    try:
        gateway = gateway_management()
        if gateway.get('busy'):
            raise UpdateError('update_gateway_busy')
        if component == 'gateway' and not supports_separate_operations(gateway):
            raise UpdateError('update_installer_unavailable')
        catalog, package = current_package(component, digest)
        if unsatisfied(package, installed_versions()):
            raise UpdateError('update_dependency_required')
        if prepared_package(component, package):
            return
        directory = package_directory(package)
        directory.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        _progress = progress_record(component, package, 'download', 'downloading', received=0, size=package['size'])
        temporary = Path(tempfile.mkdtemp(dir=directory.parent))
        try:
            def progress(received, size):
                _progress.update(received=received, size=size, updated_at=time.time())

            existing = directory / package['asset']
            if component == 'gateway' and 'unpacked_size' in package:
                if GATEWAY_UPDATE_SOCKET:
                    check = gateway_worker({'action': 'space', 'sha256': digest})
                    if check.get('error') == 'update_space_insufficient':
                        raise SpaceRequired(**check['space'])
                    if check.get('accepted') is not True:
                        raise UpdateError('update_space_unavailable')
                else:
                    check_native(package, VERSIONS.parent, RUNTIME, Path(netstatus.DB_PATH), download=directory.parent)
            if package_matches(existing, package):
                shutil.copyfile(existing, temporary / package['asset'])
            else:
                with cloud_runtime.lease() as client, client.update_package(component, digest) as chunks:
                    download_verified(chunks, package, temporary / package['asset'], progress=progress)
            _progress = progress_record(component, package, 'download', 'preparing')
            if component in {'nodes', 'radio'}:
                prepare_images(temporary, package, component)
            write_bytes(temporary / CATALOG_NAME, catalog.raw)
            if directory.exists():
                shutil.rmtree(directory)
            temporary.rename(directory)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
        if unsatisfied(package, installed_versions()):
            raise UpdateError('update_dependency_required')
        if component == 'nodes':
            node_digest = value_at(directory / 'images.json').get('nodo-app.bin')
            if not matched(DIGEST, node_digest):
                raise UpdateError('update_node_package_invalid')
            requirements = STATE / 'firmware-requirements'
            requirements.mkdir(exist_ok=True, mode=0o700)
            write_bytes(requirements / (node_digest + '.json'), catalog.raw)
        save(f'{component}.json', {'sha256': digest, 'expires_at': catalog.data['expires_at'],
                                    'files': file_stamps(component, package)})
        save(f'{component}-download.json', progress_record(component, package, 'download', 'completed'))
    except (UpdateError, OSError, CloudError, tarfile.TarError) as error:
        if package is not None:
            code = str(error) if isinstance(error, UpdateError) else 'update_preparation_failed'
            with suppress(OSError):
                fields = {'space': error.space} if isinstance(error, SpaceRequired) else {}
                save(f'{component}-download.json', progress_record(component, package, 'download', 'failed', code=code, **fields))
        raise
    finally:
        _progress = None
        _preparing.release()


def install_gateway(digest, *, scheduled_at=None):
    if not _preparing.acquire(blocking=False):
        raise UpdateError('update_preparation_running')
    try:
        gateway = gateway_management()
        if gateway.get('busy'):
            raise UpdateError('update_gateway_busy')
        if not supports_separate_operations(gateway):
            raise UpdateError('update_installer_unavailable')
        _, package = current_package('gateway', digest)
        if not prepared_package('gateway', package):
            raise UpdateError('update_package_not_downloaded')
        versions = installed_versions()
        if unsatisfied(package, versions):
            raise UpdateError('update_dependency_required')
        previous = gateway.get('installed') or versions['gateway']
        if version_number(previous) and version_number(previous) >= version_number(package['version']):
            raise UpdateError('update_package_older')

        import maintenanceapi
        maintenanceapi.check_operations()
        check_install_minute(scheduled_at)
        if GATEWAY_UPDATE_SOCKET:
            request = {'action': 'install', 'sha256': digest}
            if scheduled_at is not None:
                request['scheduled_at'] = scheduled_at
            result = gateway_worker(request)
            if result.get('accepted') is not True:
                raise UpdateError(result.get('error', 'update_installer_unavailable'))
            return
        try:
            save('gateway-install.json', progress_record('gateway', package, 'install', 'preparing'))
            request = {'sha256': digest, 'requested_at': int(time.time())}
            if scheduled_at is not None:
                request['scheduled_at'] = scheduled_at
            save('gateway-request.json', request)
            subprocess.run(['/usr/bin/sudo', '-n', str(INSTALLER)], check=True, timeout=10,
                           stdin=subprocess.DEVNULL, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            (STATE / 'gateway-request.json').unlink(missing_ok=True)
            save('gateway-install.json', progress_record('gateway', package, 'install', 'failed',
                                                         code='update_install_failed'))
            raise
    finally:
        _preparing.release()


def component_updates(catalog, server=None, gateway=None):
    server = server or {}
    gateway = gateway or {}
    versions = installed_versions()
    for name, status in (('server', server), ('gateway', gateway)):
        if version_number(status.get('installed')):
            versions[name] = status['installed']
    nodes = netstatus.network_state().get('nodes', [])
    versions['nodes'] = sorted({node['fw_version'] for node in nodes if 1 <= node['origin'] <= 254
                                and node.get('online') and version_number(node.get('fw_version'))}, key=version_number)
    offered = catalog.data['packages'] if catalog else {}
    rows = []
    for component in COMPONENTS:
        package = offered.get(component)
        installed = versions[component]
        confirmed = installed if isinstance(installed, list) else [installed] if installed else []
        available = bool(package and (not confirmed or any(version_number(value) < version_number(package['version'])
                                                           for value in confirmed)))
        row = {'component': component, 'installed': confirmed, 'available': package['version'] if package else None,
               'newer': available, 'sha256': package['sha256'] if package else None,
               'notes': package['notes'] if package else [], 'blocked_by': unsatisfied(package, versions) if package else []}
        if package:
            if component == 'server':
                if supports_separate_operations(server):
                    row['downloaded'] = server.get('prepared_sha256') == package['sha256']
            elif component in {'nodes', 'radio'} or supports_separate_operations(gateway):
                row['downloaded'] = prepared_package(component, package)
        rows.append(row)
    return rows


def server_management():
    try:
        result = cloud_runtime.request('GET', 'updates/server-management', timeout=3)
        return result if isinstance(result, dict) else {}
    except (CloudError, OSError, ValueError):
        return {}


def read_schedule():
    path = STATE / 'schedule.json'
    if not path.exists():
        return None
    data = value_at(path)
    try:
        Schedule(action='reserve', **{key: data[key] for key in SCHEDULE_FIELDS})
        if data['state'] not in PENDING_SCHEDULES | {'cancelled', 'installed', 'missed', 'denied', 'failed'}:
            raise ValueError()
        if not version_number(data['version']) or type(data['updated_at']) is not int:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise UpdateError('update_schedule_invalid') from None
    return data


def schedule_due(item):
    return item['state'] in PENDING_SCHEDULES and (item['state'] != 'scheduled' or time.time() >= item['scheduled_at'])


def schedule_state(item, state, code=None):
    item = {key: item[key] for key in (*SCHEDULE_FIELDS, 'version')}
    item.update(state=state, updated_at=int(time.time()))
    if code:
        item['code'] = code
    save('schedule.json', item)
    LOG.info('event=updates.schedule_changed operation=%s component=%s state=%s',
             item['operation_id'], item['component'], state)
    return item


def schedule_remote(item, action=None, token=None):
    if action:
        payload = {key: item[key] for key in SCHEDULE_FIELDS}
        result = cloud_runtime.request('POST', 'updates/schedules', body=dict(payload, action=action), bearer=token)
    else:
        result = cloud_runtime.request('GET', 'updates/schedules', params={'operation_id': item['operation_id']})
    expected = {'reserve': ('scheduled',), 'cancel': ('cancelled',), 'execute': ('accepted',)}
    states = expected.get(action, ('scheduled', 'accepted', 'cancelled', 'denied', 'missed', 'failed', 'unknown'))
    if (not isinstance(result, dict) or result.get('accepted') is not True
            or result.get('operation_id') != item['operation_id'] or result.get('state') not in states):
        raise CloudError('update_schedule_unavailable')
    return result['state']


def schedule_package(item):
    component = item['component']
    _, package = current_package(component, item['sha256'])
    if item.get('version', package['version']) != package['version']:
        raise UpdateError('update_package_changed')
    gateway, server = gateway_management(), server_management()
    if gateway.get('busy') or server.get('busy') or _preparing.locked():
        raise UpdateError('update_operation_busy')
    status = gateway if component == 'gateway' else server
    if not supports_separate_operations(status):
        raise UpdateError('update_installer_unavailable')
    versions = installed_versions()
    current = status.get('installed') or versions.get(component)
    if version_number(current) and version_number(current) >= version_number(package['version']):
        raise UpdateError('update_package_older')
    if unsatisfied(package, versions):
        raise UpdateError('update_dependency_required')
    if component == 'gateway':
        if not prepared_package(component, package) or not package_matches(package_directory(package) / package['asset'], package):
            raise UpdateError('update_package_not_downloaded')
    elif status.get('prepared_sha256') != package['sha256']:
        raise UpdateError('update_package_not_downloaded')
    return package['version']


@router.post('/schedules')
def schedule_update(body: Schedule, request: Request):
    token = getattr(request.state, 'server_update_bearer', None)
    if not token:
        raise HTTPException(403, 'update_server_administrator_required')
    if not _scheduling.acquire(blocking=False):
        raise HTTPException(409, 'update_operation_busy')
    try:
        item = body.model_dump(exclude={'action'})
        previous = read_schedule()
        same = previous and all(previous[key] == value for key, value in item.items())
        if body.action == 'reserve':
            if previous and previous['state'] in PENDING_SCHEDULES:
                if same and previous['state'] == 'scheduled':
                    return update_status()
                raise UpdateError('update_schedule_conflict')
            if body.scheduled_at <= time.time():
                raise UpdateError('update_schedule_invalid')
            item['version'] = schedule_package(item)
            item = schedule_state(item, 'reserving')
        else:
            if not same or previous['state'] != 'scheduled':
                raise UpdateError('update_schedule_conflict')
            item = schedule_state(previous, 'cancelling')
        try:
            state = schedule_remote(item, body.action, token)
        except CloudError as error:
            if error.status < 500:
                if body.action == 'cancel':
                    schedule_state(item, 'scheduled')
                else:
                    schedule_state(item, 'denied' if error.status == 403 else 'failed', error.code)
            raise HTTPException(error.status, error.code) from None
        schedule_state(item, state)
    except UpdateError as error:
        raise HTTPException(409, str(error)) from None
    except OSError:
        raise HTTPException(503, 'update_schedule_unavailable') from None
    finally:
        _scheduling.release()
    return update_status()


def confirm_installed(item):
    gateway = item['component'] == 'gateway'
    status = gateway_management() if gateway else server_management()
    if not status or status.get('busy'):
        return
    installed = status.get('installed') or (gateway_version() if gateway else None)
    progress = status.get('progress') or (value_at(RUNTIME / 'status.json') if gateway else {})
    if (progress.get('sha256') == item['sha256'] and progress.get('updated_at', 0) >= item['scheduled_at']
            and progress.get('phase') in ('failed', 'rolled_back', 'recovery_required')):
        code = progress.get('code') or 'update_install_failed'
        schedule_state(item, 'missed' if code == 'update_schedule_missed' else 'failed', code)
    elif installed == item['version']:
        schedule_state(item, 'installed')
    elif time.time() >= item['updated_at'] + 120:
        schedule_state(item, 'failed', 'update_install_failed')


def schedule_tick(busy=False):
    if not _scheduling.acquire(blocking=False):
        return
    item = None
    try:
        item = read_schedule()
        if not item or not schedule_due(item):
            return
        if item['state'] == 'accepted':
            confirm_installed(item)
            return
        # Se conserva la cita hasta poder distinguir si sigue vigente o ha vencido.
        if not clock_synchronized():
            return
        authorized = False
        if item['state'] != 'scheduled':
            state = schedule_remote(item)
            if state == 'unknown':
                schedule_state(item, 'failed', 'update_schedule_unavailable')
                return
            if state == 'accepted' and item['state'] == 'executing' and item['component'] == 'gateway':
                # El instalador local solo se invoca tras persistir el estado accepted.
                authorized = True
            elif state != 'scheduled':
                schedule_state(item, state)
                return
            else:
                item = schedule_state(item, 'scheduled')
        due = item['scheduled_at']
        if time.time() >= due + 60:
            schedule_state(item, 'missed', 'update_schedule_missed')
            return
        if busy or time.time() < due:
            return
        import maintenanceapi
        if maintenanceapi.pending():
            return
        maintenanceapi.check_operations()
        schedule_package(item)
        check_install_minute(due)
        if not authorized:
            item = schedule_state(item, 'executing')
            schedule_remote(item, 'execute')
        if item['component'] == 'gateway' and not due <= time.time() < due + 60:
            schedule_state(item, 'missed', 'update_schedule_missed')
            return
        item = schedule_state(item, 'accepted')
        if item['component'] == 'gateway':
            install_gateway(item['sha256'], scheduled_at=due)
    except CloudError as error:
        if error.status < 500:
            state = 'denied' if error.status in (401, 403) else 'missed' if error.code == 'update_schedule_missed' else 'failed'
            schedule_state(item, state, error.code)
        elif (time.time() >= item['scheduled_at'] + 60
              and not (item['component'] == 'server' and item['state'] == 'executing')):
            # Una orden enviada al Servidor puede haberse ejecutado antes de
            # perder la respuesta. Se consulta su estado al volver la conexión.
            schedule_state(item, 'missed', 'update_schedule_missed')
    except UpdateError as error:
        if item is None:
            raise
        if str(error) != 'update_operation_busy':
            schedule_state(item, 'missed' if str(error) == 'update_schedule_missed' else 'failed', str(error))
    except HTTPException:
        if item['state'] == 'accepted':
            schedule_state(item, 'failed', 'update_operation_busy')
    except subprocess.SubprocessError:
        schedule_state(item, 'failed', 'update_install_failed')
    finally:
        _scheduling.release()


@router.get('')
def update_status():
    observed = value_at(STATE / 'observation.json')
    try:
        schedule = read_schedule()
    except UpdateError:
        schedule = None
        observed['error'] = 'update_schedule_invalid'
    try:
        catalog = current_catalog()
    except (UpdateError, OSError):
        catalog = None
        observed['error'] = 'update_check_failed'
    server = server_management()
    gateway = gateway_management()
    recent = [value_at(STATE / f'{name}-download.json') for name in ('gateway', 'nodes', 'radio')]
    active = {'downloading', 'preparing', 'installing', 'migrating', 'checking_boot'}
    if not GATEWAY_UPDATE_SOCKET:
        native = (value_at(STATE / 'gateway-install.json'), value_at(RUNTIME / 'status.json'))
        recent.extend(item for item in native if gateway.get('busy') or item.get('phase') not in active)
    recent.extend((gateway.get('progress'), server.get('progress'), dict(_progress) if _progress else None))
    operations = {}
    for progress in recent:
        if not isinstance(progress, dict) or progress.get('component') not in COMPONENTS:
            continue
        timestamp = progress.get('updated_at')
        if type(timestamp) not in (int, float):
            continue
        component = progress['component']
        if timestamp >= operations.get(component, {}).get('updated_at', 0):
            operations[component] = progress
    progress = max(operations.values(), key=lambda item: (item.get('phase') in active, item['updated_at']), default=None)
    return {'checked_at': observed.get('checked_at'), 'error': observed.get('error'),
            'checking': _checking.locked(), 'automatic': value_at(STATE / 'preferences.json').get('automatic') is True,
            'components': component_updates(catalog, server, gateway),
            'server_managed': server.get('managed') is True, 'server_busy': server.get('busy') is True,
            'gateway_busy': gateway.get('busy') is True, 'progress': progress, 'operations': operations,
            'schedule': schedule}


@router.post('/check')
def check_updates():
    try:
        check()
    except (UpdateError, OSError):
        raise HTTPException(503, 'update_check_failed') from None
    return update_status()


@router.post('/preferences')
def update_preferences(body: Preferences):
    with _preferences_lock:
        save('preferences.json', {'automatic': body.automatic})
    return {'automatic': body.automatic}



def server_operation(request, action, digest):
    token = getattr(request.state, 'server_update_bearer', None)
    if token is None:
        raise HTTPException(403, 'update_server_administrator_required')
    current_package('server', digest)
    if not supports_separate_operations(server_management()):
        raise UpdateError('update_server_management_unavailable')
    cloud_runtime.request('POST', 'updates/server-management',
                          body={'action': action, 'sha256': digest}, bearer=token)


def run_operation(component, action, request, digest):
    if not _scheduling.acquire(blocking=False):
        raise HTTPException(409, 'update_operation_busy')
    try:
        schedule = read_schedule()
        if schedule and schedule['state'] in PENDING_SCHEDULES and (action == 'install' or component == schedule['component']):
            raise UpdateError('update_schedule_conflict')
        if component == 'server':
            server_operation(request, action, digest)
        elif action == 'download':
            prepare(component, digest)
        else:
            install_gateway(digest)
    except SpaceRequired as error:
        return JSONResponse({'code': str(error), 'space': error.space}, status_code=409)
    except CloudError as error:
        raise HTTPException(error.status, error.code) from None
    except UpdateError as error:
        raise HTTPException(409, str(error)) from None
    except (OSError, tarfile.TarError, subprocess.SubprocessError):
        code = 'update_preparation_failed' if action == 'download' else 'update_install_failed'
        raise HTTPException(503, code) from None
    finally:
        _scheduling.release()
    return update_status()


@router.post('/prepare/{component}')
def prepare_update(component: str, body: Selection, request: Request):
    if component not in COMPONENTS:
        raise HTTPException(404, 'update_package_unavailable')
    return run_operation(component, 'download', request, body.sha256)


@router.post('/install/{component}')
def install_update(component: str, body: Selection, request: Request):
    if component not in {'gateway', 'server'}:
        raise HTTPException(404, 'update_package_unavailable')
    return run_operation(component, 'install', request, body.sha256)
