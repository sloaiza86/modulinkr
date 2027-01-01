"""Supervisión local y cloud independiente de MQTT."""
import copy
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time

from fastapi import APIRouter, HTTPException, Query, Request
from assistant_identity import principal
from bacnet_points import service_state as bacnet_service_state
from certificate_timing import local_certificates
import cloud_runtime
from cloud_client import CloudError
from mqtt_identity import MQTT_DIRECTORY
import netstatus
import buffer
from supervision import Notifications
from gateway_observations import GatewayObservations
from event_observer import EventObserver
from operational_events import confirm_from_cloud

LOG = logging.getLogger('modulinkr.supervision')
router = APIRouter(prefix='/api/sistema')


def disk_usage(path, now):
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    usage = shutil.disk_usage(path)
    return dict(total=usage.total, used=usage.used, free=usage.free,
                percent=round(usage.used * 100 / usage.total, 1), checked_at=now)


def local_status(now):
    result = dict(checked_at=now, current=False, disk=None, buffer=None,
                  services=dict(web=True, communications=None, bacnet='unknown'),
                  certificates=local_certificates(now, viewer_certificate=os.environ.get('MODULINKR_WEB_CERT'),
                                                  api_certificate=cloud_runtime.settings().certificate,
                                                  mqtt_directory=MQTT_DIRECTORY))
    path = Path(netstatus.DB_PATH)
    try:
        result['disk'] = disk_usage(path.resolve(), now)
    except OSError:
        pass
    try:
        with netstatus._conn() as conn:
            if not conn.in_transaction:
                conn.execute('BEGIN')
            result['services']['bacnet'] = bacnet_service_state(conn, now)
            total, pending = buffer.buffer_totals(conn)
            oldest = (conn.execute('SELECT MIN(t_recv) FROM buffer WHERE published=0').fetchone()[0]
                      if pending > 0 else None)
            meta = None
            try:
                meta = conn.execute('SELECT capacity,dropped,last_drop FROM buffer_runtime WHERE id=1').fetchone()
            except sqlite3.OperationalError:
                pass
            size = sum(p.stat().st_size for p in (path, Path(str(path)+'-wal'), Path(str(path)+'-shm')) if p.exists())
            result['buffer'] = dict(total=total, pending=pending, published=total-pending,
                                    oldest_pending=oldest, size=size,
                                    capacity=meta[0] if meta else None,
                                    dropped=meta[1] if meta else None,
                                    last_drop=meta[2] if meta else None)
        result['services']['communications'] = netstatus.gateway_link_state()['service_online']
        result['current'] = True
        result['measured_at'] = now
    except (sqlite3.Error, OSError, AttributeError):
        result['error'] = 'No se pueden consultar los datos locales del gateway.'
    return result


def cloud_status(now):
    configuration = cloud_runtime.settings()
    identity = cloud_runtime.identity_status(configuration)
    result = dict(configured=bool(configuration.url) and identity['state'] == 'valid',
                  checked_at=now, connected=None, current=False, size=None, disk=None,
                  consumer=None, quarantine=None, resources=None, node_availability=None,
                  target=cloud_runtime.connection_id(configuration))
    if not result['configured']:
        if configuration.url: result['error'] = identity.get('code', 'api_client_identity_invalid')
        return result
    try:
        payload = cloud_runtime.request('GET', 'system/status', configuration=configuration, timeout=8)
        if not isinstance(payload, dict) or type(payload.get('current')) is not bool or payload.get('connected') is not True:
            raise CloudError('api_response_invalid')
        result.update({key: payload[key] for key in
                       ('connected', 'current', 'size', 'disk', 'consumer', 'quarantine', 'resources',
                        'node_availability', 'server_availability', 'services', 'identity_incidents', 'measured_at') if key in payload})
        if payload['current'] is False: result['error'] = payload.get('error_code', 'system_status_incomplete')
        if payload.get('monitor_status') != 'current':
            result['monitor_error'] = 'cloud_monitor_not_installed' if payload.get('monitor_status') == 'not_installed' else 'cloud_monitor_stale'
        try:
            confirm_from_cloud(lambda method, path, **options: cloud_runtime.request(
                method, path, configuration=configuration, timeout=8, **options), netstatus.DB_PATH)
        except (sqlite3.Error, CloudError, ValueError):
            LOG.warning('event=events.confirmation_unavailable')
    except Exception as error:
        result.update(connected=False, current=False,
                      error=error.code if isinstance(error, CloudError) else 'api_unavailable')
        LOG.warning('event=api.supervision_unavailable code=%s', result['error'])
    return result


class Supervision:
    def __init__(self):
        self.store = Notifications(os.environ.get('MODULINKR_NOTIFICATIONS',
                                   str(Path(netstatus.DB_PATH).parent / 'modulinkr_notifications.json')))
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.cloud_wake = threading.Event()
        self.threads = []
        self.local = {}
        self.cloud = {}
        self.observations = GatewayObservations()
        self.events = EventObserver(netstatus.DB_PATH)
        self.firmware_observed_at = 0.0

    def start(self):
        if self.threads:
            return
        self.stop.clear()
        for target in (self.local_loop, self.cloud_loop):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)

    def close(self):
        self.stop.set()
        self.cloud_wake.set()
        for thread in self.threads:
            thread.join(timeout=6)
        self.threads = []

    def refresh_cloud(self):
        with self.lock:
            self.cloud = {**self.cloud, 'current': False, 'connected': None}
        self.cloud_wake.set()

    def cloud_loop(self):
        while not self.stop.is_set():
            self.cloud_wake.clear()
            now = time.time()
            fresh = cloud_status(now)
            with self.lock:
                if fresh.get('current'):
                    if fresh['target'] == self.cloud.get('target'):
                        for key in ('disk', 'consumer'):
                            if fresh.get(key) is None:
                                fresh[key] = copy.deepcopy(self.cloud.get(key))
                    self.cloud = fresh
                else:
                    saved = copy.deepcopy(self.cloud) if fresh['target'] == self.cloud.get('target') else fresh.copy()
                    saved.update({key: fresh[key] for key in ('configured', 'connected', 'current', 'error', 'checked_at', 'target') if key in fresh})
                    for key in ('services', 'server_availability'):
                        if key in fresh and fresh.get('connected') is True:
                            saved[key] = fresh[key]
                        else:
                            saved.pop(key, None)
                    self.cloud = saved
            self.cloud_wake.wait(30)

    def local_loop(self):
        try:
            self._observe()
        finally:
            self.observations.close()
            self.events.close()

    def _observe(self):
        while not self.stop.is_set():
            now = time.time()
            fresh = local_status(now)
            with self.lock:
                saved = copy.deepcopy(self.local)
                cloud = copy.deepcopy(self.cloud)
            if not fresh.get('current') and saved.get('buffer'):
                fresh['buffer'] = saved['buffer']
                fresh['measured_at'] = saved.get('measured_at')
            try:
                fresh['resources'] = self.observations.sample(Path(netstatus.DB_PATH).parent, now)
            except Exception:
                LOG.exception('event=supervision.resources_failed')
                if saved.get('resources') and 0 <= now-saved['resources'].get('measured_at', 0) <= 90:
                    fresh['resources'] = saved['resources']
            try:
                snapshot = netstatus.snapshot()
            except Exception:
                snapshot = None
            try:
                self.observations.record(netstatus.DB_PATH, snapshot, now)
                fresh['resources'] = self.observations.latest_resources
            except Exception:
                LOG.exception('event=supervision.observations_failed')
            with self.lock:
                self.local = fresh
            try:
                if time.monotonic() - self.firmware_observed_at >= 5:
                    from firmware_incidents import observe_database
                    self.firmware_observed_at = time.monotonic()
                    observe_database(netstatus.DB_PATH)
                with netstatus._conn() as conn:
                    self.store.update(fresh, self.live(cloud, now), snapshot, conn, now)
            except sqlite3.Error:
                self.store.update(fresh, self.live(cloud, now), snapshot, now=now)
                self.store.firmware_storage(True,now)
            except Exception:
                LOG.exception('event=supervision.local_failed')
            try:
                with self.store.lock:
                    notifications = list(self.store.data['events'])
                self.events.record(snapshot, self.live(cloud, now), notifications, now)
                self.events.maintenance()
            except Exception:
                LOG.exception('event=events.capture_failed')
            deadline = time.monotonic() + 2
            try:
                self.events.drain(self.stop, 2)
            except Exception as error:
                LOG.error('event=supervision.replay_failed error=%s', type(error).__name__)
            self.stop.wait(max(0, deadline - time.monotonic()))

    @staticmethod
    def live(values, now):
        result = copy.deepcopy(values)
        if not 0 <= now - result.get('checked_at', 0) <= 90:
            result['current'] = False
            result['connected'] = None
        disk = result.get('disk')
        if disk and (not result.get('current') or not 0 <= now-disk.get('checked_at', 0) <= 90):
            disk['current'] = False
        elif disk:
            disk['current'] = True
        consumer = result.get('consumer')
        if consumer and (not result.get('current') or not 0 <= now-consumer.get('checked_at', 0) <= 90):
            result['consumer_current'] = False
        else:
            result['consumer_current'] = bool(consumer)
        return result

    def snapshot(self, viewer=None):
        now = time.time()
        with self.lock:
            local, cloud = self.live(self.local, now), self.live(self.cloud, now)
        return dict(now=now, local=local, cloud=cloud, notifications=self.store.snapshot(viewer=viewer))


supervisor = Supervision()


def notification_viewer(request):
    subject = getattr(request.state, 'identity_subject', None) if request else None
    if not subject:
        return None
    actor = principal(getattr(request.state, 'identity_issuer', None), subject)
    return actor, getattr(request.state, 'identity_can_manage', False) is True, getattr(request.state, 'node_permissions', ())


@router.get('/estado')
def estado(request: Request = None):
    return supervisor.snapshot(notification_viewer(request))


@router.post('/notificaciones/leidas')
async def leidas(request: Request, firmware_attempts: bool = False, software_updates: bool = False):
    if request.headers.get('x-modulinkr-notifications') != '1':
        raise HTTPException(403, 'La lectura debe marcarse desde el visor.')
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, 'Solicitud no válida.')
    ids = body.get('ids')
    if ids is not None and (not isinstance(ids, list) or len(ids) > 5000 or any(not isinstance(i, str) for i in ids)):
        raise HTTPException(400, 'Identificadores no válidos.')
    viewer = notification_viewer(request)
    supervisor.store.read(ids, firmware_attempts=firmware_attempts, software_updates=software_updates, viewer=viewer)
    return supervisor.store.snapshot(firmware_attempts=firmware_attempts, software_updates=software_updates, viewer=viewer)


@router.post('/notificaciones/clear-read')
def clear_read_notifications(request: Request, body: dict, firmware_attempts: bool = False, software_updates: bool = False):
    if request.headers.get('x-modulinkr-notifications') != '1':
        raise HTTPException(403, 'notification_confirmation_required')
    if set(body) != {'confirm'} or body['confirm'] is not True:
        raise HTTPException(400, 'notification_confirmation_required')
    try:
        supervisor.store.clear_read(firmware_attempts=firmware_attempts, software_updates=software_updates,
                                    viewer=notification_viewer(request))
    except OSError:
        raise HTTPException(503, 'notification_clear_failed') from None
    return supervisor.store.snapshot(firmware_attempts=firmware_attempts, software_updates=software_updates,
                                     viewer=notification_viewer(request))


@router.get('/notificaciones')
def notificaciones(request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                   firmware_attempts: bool = False, software_updates: bool = False):
    return supervisor.store.snapshot(offset, limit, firmware_attempts=firmware_attempts, software_updates=software_updates,
                                     viewer=notification_viewer(request))
