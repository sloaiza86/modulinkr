"""API autenticada de programación y seguimiento de firmware por red."""
from contextlib import contextmanager
import hashlib
import logging
import os
from pathlib import Path
import sqlite3
import stat
import sys
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Body, Query
from fastapi.responses import JSONResponse

import firmwaremeta
import netstatus
import settingsapi

SERVICE_DIR = Path(__file__).resolve().parent.parent / 'service'
sys.path.insert(0, str(SERVICE_DIR))
from firmware_campaigns import (
    CampaignError, CampaignStore, DIGEST, IDENTIFIER, ImageStore, MAX_IMAGE_SIZE,
    initialize, isolated_bench, normalize_request, require_configured_timezone,
)
from firmware_attempts import CAMPAIGN_REASONS, record_campaign_block
import firmware_schedule
import firmware_release
from sqlite_contention import gateway_connect

LOG = logging.getLogger('modulinkr.web.firmware_campaigns')
APP_BIN = SERVICE_DIR / 'nodo-app.bin'
router = APIRouter(prefix='/api/firmware/campaigns', tags=['firmware_campaigns'])


def scheduled_body(body):
    body = dict(body)
    body.pop('timezone_setting', None)
    if 'start_date' in body:
        try:
            body['starts_at'] = firmware_schedule.local_boundary(date.fromisoformat(body.pop('start_date')), body['start_time'], ZoneInfo(body['timezone'])).isoformat()
        except (ValueError, KeyError, TypeError, OverflowError) as error:
            raise CampaignError('campaign_window_invalid') from error
    if 'deadline_date' in body:
        try:
            final_day = date.fromisoformat(body.pop('deadline_date'))
            body['deadline_at'] = firmware_schedule.window(body, final_day)[1].isoformat()
        except (ValueError, KeyError, TypeError, OverflowError) as error:
            raise CampaignError('campaign_window_invalid') from error
    return normalize_request(body)


@contextmanager
def _store():
    database = Path(netstatus.DB_PATH).resolve()
    image_directory = Path(os.environ.get('MODULINKR_FIRMWARE_IMAGES', str(database.parent / 'firmware-images')))
    # mode=rw impide crear por accidente otra base vacía con una ruta incorrecta.
    conn = gateway_connect(database.as_uri() + '?mode=rw', uri=True, timeout=5)
    try:
        conn.execute('PRAGMA foreign_keys=ON')
        with conn:
            initialize(conn)
        yield CampaignStore(conn, ImageStore(image_directory, firmwaremeta.image_version))
    finally:
        conn.close()


def _call(operation):
    try:
        with _store() as store:
            return operation(store)
    except CampaignError as error:
        return JSONResponse(status_code=error.status, content={'code': error.code})
    except (OSError, sqlite3.Error):
        LOG.exception('firmware.campaign.storage_unavailable')
        return JSONResponse(status_code=503, content={'code': 'campaign_storage_unavailable'})


def _record_block(store, request_id, reason, version=None):
    with store.conn:
        store.conn.execute('BEGIN IMMEDIATE')
        record_campaign_block(store.conn, request_id, reason, version)


def _valid_timezone_setting(value):
    if value in (None, 'auto'):
        return True
    if not isinstance(value, str) or len(value) > 128:
        return False
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


@router.post('', operation_id='prepare_firmware_campaign')
def prepare_campaign(body: dict = Body(...)):
    def prepare(store):
        from update_gateway import selected_firmware
        request = scheduled_body(body)
        expected_timezone = body.get('timezone_setting')
        try:
            campaign, created = store.prepare(request, selected_firmware('nodes', APP_BIN), configured_timezone=settingsapi.load_settings()['timezone'],
                                              expected_timezone_setting=expected_timezone,
                                              validate_targets=check_installed_targets)
        except (CampaignError, OSError, sqlite3.Error) as error:
            reason = error.code if isinstance(error, CampaignError) else 'campaign_storage_unavailable'
            if reason in CAMPAIGN_REASONS and _valid_timezone_setting(expected_timezone):
                try:
                    _record_block(store, request['request_id'], reason, request['version'])
                except (OSError, sqlite3.Error):
                    LOG.exception('firmware.campaign.block_record_failed reason=%s', reason)
            raise
        return JSONResponse(status_code=201 if created else 200, content=campaign)
    return _call(prepare)


@router.get('', operation_id='list_firmware_campaigns')
def list_campaigns(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                   archived: bool = False, active_first: bool = False):
    return _call(lambda store: {'campaigns': store.list(limit, offset, archived, active_first), 'execution_available': firmware_schedule.available(store.conn)})


def version_report(store, node):
    import json
    import time
    catalog = store.conn.execute('SELECT fw_version,t_updated,catalog_json FROM node_catalog WHERE origin_id=?', (node['origin'],)).fetchone()
    binding = store.conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=?', (node['origin'],)).fetchone()
    try:
        content = json.loads(catalog[2]) if catalog else {}
        same_device = catalog and content.get('device_uid') == node.get('device_uid')
        current = bool(same_device and binding and binding[0] == node.get('device_uid') and not binding[2]
                       and content.get('boot_id') == binding[1] and node.get('online') is True
                       and 0 < catalog[1] <= time.time())
    except (ValueError, TypeError, AttributeError):
        same_device, current = False, False
    return dict(fw_version=catalog[0] if same_device else None,
                version_observed_at=catalog[1] if same_device else None, version_current=current)


def check_installed_targets(store, request):
    for node in netstatus.network_state().get('nodes', []):
        if node.get('device_uid') in request['device_uids']:
            report = version_report(store, node)
            if report['version_current'] and report['fw_version'] == request['version']:
                raise CampaignError('campaign_image_already_installed', 409)


def _file_signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _verified_image_version(path, signature, image_id):
    with path.open('rb') as stream:
        if _file_signature(os.fstat(stream.fileno())) != signature:
            raise CampaignError('campaign_image_integrity_failed', 409)
        data = stream.read(MAX_IMAGE_SIZE + 1)
        if _file_signature(os.fstat(stream.fileno())) != signature:
            raise CampaignError('campaign_image_integrity_failed', 409)
        if hashlib.sha256(data).hexdigest() != image_id or not firmware_release.verify(data):
            raise CampaignError('campaign_image_integrity_failed', 409)
        return firmwaremeta.content_version(path, data)


def _campaign_image():
    from update_gateway import selected_firmware
    path = selected_firmware('nodes', APP_BIN)
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise CampaignError('campaign_image_storage_invalid', 409)
        if not 0 < info.st_size <= MAX_IMAGE_SIZE:
            raise CampaignError('campaign_image_size_invalid', 409)
        signature = _file_signature(info)
        sidecar = path.with_name(path.name + '.sha256')
        if not sidecar.is_file():
            raise CampaignError('campaign_image_unavailable', 409)
        with sidecar.open('r', encoding='ascii') as stream:
            digest_text = stream.read(129)
        image_id = digest_text.strip()
        if len(digest_text) > 128 or not DIGEST.fullmatch(image_id):
            raise CampaignError('campaign_image_integrity_failed', 409)
        version = _verified_image_version(path, signature, image_id)
        if not firmwaremeta.release_number(version):
            raise CampaignError('campaign_image_version_changed', 409)
        if _file_signature(path.stat()) != signature:
            raise CampaignError('campaign_image_integrity_failed', 409)
        return dict(available=True, version=version, image_id=image_id, image_size=info.st_size,
                    release_notes=firmwaremeta.release_notes('node', version), blocker=None)
    except CampaignError as error:
        blocker = error.code
    except FileNotFoundError:
        blocker = 'campaign_image_unavailable'
    except UnicodeError:
        blocker = 'campaign_image_integrity_failed'
    except OSError:
        blocker = 'campaign_image_storage_invalid'
    return dict(available=False, version=None, image_id=None, image_size=None, release_notes=[], blocker=blocker)


@router.get('/options', operation_id='firmware_campaign_options')
def campaign_options():
    def options(store):
        import firmware_network
        nodes = netstatus.network_state().get('nodes', [])
        for node in nodes:
            node.update(version_report(store, node))
        network=firmware_network.enabled(store.conn)
        return dict(image=_campaign_image(), nodes=[node for node in nodes if 1 <= node['origin'] <= 254],
                    transports={'lora_direct': True, 'lora_relay': network, 'nbiot': network},
                    radio_maintenance=network, fast_mode_available=network and isolated_bench(),
                    scheduler_available=firmware_schedule.available(store.conn),
                    timezone=settingsapi.load_settings()['timezone'])
    return _call(options)


@router.post('/availability', operation_id='check_firmware_campaign_availability')
def campaign_availability(body: dict = Body(...)):
    def check(store):
        if body.keys() != {'request_id'}:
            raise CampaignError('campaign_request_invalid')
        request_id = body['request_id']
        if not isinstance(request_id, str) or not IDENTIFIER.fullmatch(request_id):
            raise CampaignError('campaign_request_id_invalid')
        blocker = _campaign_image()['blocker']
        if blocker:
            _record_block(store, request_id, blocker)
            raise CampaignError(blocker, 409)
        return {'available': True}
    return _call(check)


@router.post('/preview', operation_id='preview_firmware_campaign')
def preview_campaign(body: dict = Body(...)):
    def preview(store):
        request = scheduled_body(body)
        expected = body.get('timezone_setting')
        require_configured_timezone(request, settingsapi.load_settings()['timezone'], expected)
        store._targets(request['device_uids'], request['version'])
        check_installed_targets(store, request)
        return dict(request={**request, 'timezone_setting': expected} if expected is not None else request,
                    schedule=firmware_schedule.agenda(request))
    return _call(preview)


@router.get('/{campaign_id}', operation_id='get_firmware_campaign')
def get_campaign(campaign_id: str):
    return _call(lambda store: store.get(campaign_id))


@router.post('/{campaign_id}/cancel', operation_id='cancel_firmware_campaign')
def cancel_campaign(campaign_id: str):
    return _call(lambda store: store.cancel(campaign_id))


@router.post('/{campaign_id}/archive', operation_id='archive_firmware_campaign')
def archive_campaign(campaign_id: str):
    return _call(lambda store: store.set_archived(campaign_id, True))


@router.post('/{campaign_id}/restore', operation_id='restore_firmware_campaign')
def restore_campaign(campaign_id: str):
    return _call(lambda store: store.set_archived(campaign_id, False))


@router.post('/{campaign_id}/delete', operation_id='delete_archived_firmware_campaign')
def delete_campaign(campaign_id: str):
    return _call(lambda store: store.delete_archived(campaign_id))


@router.post('/{campaign_id}/start', operation_id='start_firmware_campaign')
def start_campaign(campaign_id: str):
    return _call(lambda store: firmware_schedule.change(store, campaign_id, 'start'))


@router.post('/{campaign_id}/pause', operation_id='pause_firmware_campaign')
def pause_campaign(campaign_id: str):
    return _call(lambda store: firmware_schedule.change(store, campaign_id, 'pause'))


@router.post('/{campaign_id}/resume', operation_id='resume_firmware_campaign')
def resume_campaign(campaign_id: str):
    return _call(lambda store: firmware_schedule.change(store, campaign_id, 'resume'))
