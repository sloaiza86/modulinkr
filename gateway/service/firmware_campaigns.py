"""Preparación persistente de campañas e imágenes de aplicación inmutables."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
import time
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import identity
import operational_events
from update_catalog import version_number

FRAGMENT_SIZE = 160
MAX_IMAGE_SIZE = 1280 * 1024
IDENTIFIER = re.compile(r'^[0-9a-f]{32}$')
DIGEST = re.compile(r'^[0-9a-f]{64}$')


class CampaignError(ValueError):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


def _require(condition, code, status=400):
    if not condition:
        raise CampaignError(code, status)


def is_downgrade(installed, image):
    # La compilación identifica el binario, pero no ordena versiones de un nodo.
    def release(value):
        return version_number(value.partition('+')[0].partition('-')[0]) if isinstance(value, str) else None

    before, after = release(installed), release(image)
    return before is not None and after is not None and after < before


def broadcast_downgrade(conn, version, origin=None):
    # Una difusión abierta no permite excluir a un receptor concreto.
    if origin is None:
        rows = conn.execute('SELECT fw_version FROM node_catalog WHERE origin_id BETWEEN 1 AND 254')
    else:
        rows = conn.execute('SELECT fw_version FROM node_catalog WHERE origin_id=?', (origin,))
    try:
        return any(is_downgrade(row[0], version) for row in rows)
    finally:
        rows.close()


def _belongs_to(catalog_json, uid):
    try:
        return json.loads(catalog_json).get('device_uid') == uid
    except (ValueError, TypeError, AttributeError):
        return False


def campaign_downgrade(conn, campaign_id):
    # Se sigue la identidad física aunque cambie el número de nodo. Un relevo
    # que solo distribuye fragmentos no es destinatario de la instalación.
    rows = conn.execute('''SELECT t.device_uid,k.catalog_json,k.fw_version,i.version
        FROM firmware_campaign_targets t JOIN firmware_campaigns c USING(campaign_id)
        JOIN firmware_campaign_images i USING(image_id)
        JOIN identity_bindings b ON b.uid=t.device_uid
        JOIN node_catalog k ON k.origin_id=b.origin
        WHERE t.campaign_id=? AND t.state NOT IN ('confirmed','cancelled')''', (campaign_id,))
    try:
        return any(is_downgrade(installed, version) and _belongs_to(catalog, uid)
                   for uid, catalog, installed, version in rows)
    finally:
        rows.close()


def _timestamp(value):
    _require(isinstance(value, str), 'campaign_timestamp_invalid')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        _require(parsed.tzinfo is not None and parsed.utcoffset() is not None,
                 'campaign_timestamp_timezone_required')
        _require(parsed.year >= 1970, 'campaign_timestamp_invalid')
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError) as error:
        if isinstance(error, CampaignError):
            raise
        raise CampaignError('campaign_timestamp_invalid') from error


def isolated_bench():
    """Solo el administrador del anfitrión habilita el banco durante este arranque."""
    try:
        marker = Path('/run/modulinkr-isolated-bench').lstat()
    except OSError:
        return False
    return stat.S_ISREG(marker.st_mode) and marker.st_uid == 0 and not marker.st_mode & 0o022


def fast_mode_allowed(settings):
    return (settings.get('radio_mode') == 'firmware_only'
            and settings.get('measurement_policy') == 'pause_sampling' and isolated_bench())


def normalize_request(body):
    """Conserva solo el contrato conocido y evita coerciones de booleanos o IDs."""
    required = {'request_id', 'device_uids', 'image_id', 'image_size', 'version',
                'timezone', 'start_time', 'end_time', 'starts_at', 'radio_mode'}
    optional = {'deadline_at', 'max_windows', 'measurement_policy', 'no_progress_window_limit', 'auto_install', 'allow_duty_override'}
    _require(isinstance(body, dict) and required <= body.keys()
             and not body.keys() - required - optional, 'campaign_request_invalid')
    _require(isinstance(body['request_id'], str) and IDENTIFIER.fullmatch(body['request_id']),
             'campaign_request_id_invalid')
    _require(isinstance(body['image_id'], str) and DIGEST.fullmatch(body['image_id']),
             'campaign_image_id_invalid')
    _require(type(body['image_size']) is int and 0 < body['image_size'] <= MAX_IMAGE_SIZE,
             'campaign_image_size_invalid')
    _require(isinstance(body['version'], str)
             and re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?\+[0-9a-f]{12}', body['version'])
             and len(body['version'].encode()) <= 32, 'campaign_version_invalid')
    for key in ('auto_install', 'allow_duty_override'):
        _require(key not in body or type(body[key]) is bool, 'campaign_request_invalid')
    selected = body['device_uids']
    _require(isinstance(selected, list) and 0 < len(selected) <= 254
             and all(identity.valid_uid(uid) for uid in selected)
             and len(set(selected)) == len(selected), 'campaign_devices_invalid')
    _require(isinstance(body['timezone'], str) and len(body['timezone']) <= 128,
             'campaign_timezone_invalid')
    try:
        ZoneInfo(body['timezone'])
    except (ZoneInfoNotFoundError, ValueError):
        raise CampaignError('campaign_timezone_invalid') from None
    for key in ('start_time', 'end_time'):
        _require(isinstance(body[key], str)
                 and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', body[key]),
                 'campaign_window_invalid')
    _require(body['start_time'] != body['end_time'], 'campaign_window_empty')
    _require(body['radio_mode'] in ('coexist', 'firmware_only'), 'campaign_radio_mode_invalid')
    policy = body.get('measurement_policy')
    _require(policy in (None, 'pause_sampling'), 'campaign_measurement_policy_invalid')
    _require(body['radio_mode'] != 'firmware_only' or policy == 'pause_sampling',
             'campaign_measurement_policy_invalid')
    _require(body['radio_mode'] != 'coexist' or policy is None,
             'campaign_measurement_policy_not_applicable')
    if body.get('allow_duty_override'):
        _require(fast_mode_allowed(body), 'campaign_fast_mode_unavailable')
    result = dict(body, device_uids=sorted(selected), starts_at=_timestamp(body['starts_at']),
                  measurement_policy=policy)
    deadline = body.get('deadline_at')
    result['deadline_at'] = _timestamp(deadline) if deadline is not None else None
    if result['deadline_at'] is not None:
        _require(datetime.fromisoformat(result['deadline_at']) > datetime.fromisoformat(result['starts_at']),
                 'campaign_deadline_invalid')
    for key in ('max_windows', 'no_progress_window_limit'):
        value = body.get(key)
        _require(value is None or type(value) is int and 1 <= value <= 2147483647,
                 'campaign_limit_invalid')
        result[key] = value
    return result


@dataclass(frozen=True)
class FragmentLayout:
    image_size: int

    def __post_init__(self):
        _require(type(self.image_size) is int and 0 < self.image_size <= MAX_IMAGE_SIZE,
                 'campaign_image_size_invalid')

    @property
    def count(self):
        return (self.image_size + FRAGMENT_SIZE - 1) // FRAGMENT_SIZE

    @property
    def bitmap_size(self):
        return (self.count + 7) // 8

    def byte_range(self, index):
        _require(type(index) is int and 0 <= index < self.count, 'campaign_fragment_index_invalid')
        start = index * FRAGMENT_SIZE
        return start, min(start + FRAGMENT_SIZE, self.image_size)

    def validate_bitmap(self, bitmap):
        _require(isinstance(bitmap, bytes) and len(bitmap) == self.bitmap_size,
                 'campaign_bitmap_invalid')
        remaining = self.count % 8
        _require(not remaining or bitmap[-1] >> remaining == 0, 'campaign_bitmap_padding_invalid')
        return bitmap

    def received(self, bitmap):
        return sum(bin(value).count('1') for value in self.validate_bitmap(bitmap))

    def missing_ranges(self, bitmap):
        """Devuelve intervalos de bytes contiguos con extremo final exclusivo."""
        self.validate_bitmap(bitmap)
        ranges = []
        for index in range(self.count):
            if bitmap[index // 8] & (1 << (index % 8)):
                continue
            start, end = self.byte_range(index)
            if ranges and ranges[-1][1] == start:
                ranges[-1] = (ranges[-1][0], end)
            else:
                ranges.append((start, end))
        return ranges


class ImageStore:
    def __init__(self, directory, version_reader):
        self.directory = Path(directory)
        self.version_reader = version_reader

    def path(self, image_id):
        _require(isinstance(image_id, str) and DIGEST.fullmatch(image_id), 'campaign_image_id_invalid')
        return self.directory / (image_id + '.bin')

    def verify(self, path, request):
        import firmware_release

        try:
            _require(stat.S_ISREG(path.lstat().st_mode), 'campaign_image_storage_invalid', 409)
            with path.open('rb') as stream:
                data = stream.read(MAX_IMAGE_SIZE + 1)
            _require(len(data) == request['image_size']
                     and hashlib.sha256(data).hexdigest() == request['image_id']
                     and firmware_release.verify(data),
                     'campaign_image_integrity_failed', 409)
            _require(self.version_reader(path) == request['version'], 'campaign_image_version_changed', 409)
        except FileNotFoundError as error:
            raise CampaignError('campaign_image_unavailable', 409) from error

    def freeze(self, source, request):
        """Publica por enlace atómico; nunca reemplaza un artefacto ya conservado."""
        destination = self.path(request['image_id'])
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if destination.exists() or destination.is_symlink():
            self.verify(destination, request)
            return destination
        temporary = None
        try:
            with Path(source).open('rb') as incoming:
                with tempfile.NamedTemporaryFile(dir=self.directory, prefix='.image-', delete=False) as outgoing:
                    temporary = Path(outgoing.name)
                    total = 0
                    while data := incoming.read(65536):
                        total += len(data)
                        _require(total <= MAX_IMAGE_SIZE, 'campaign_image_size_invalid')
                        outgoing.write(data)
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
            self.verify(temporary, request)
            temporary.chmod(0o444)
            try:
                os.link(temporary, destination)
            except FileExistsError:
                self.verify(destination, request)
            directory_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            return destination
        except FileNotFoundError as error:
            raise CampaignError('campaign_image_unavailable', 409) from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def initialize(conn):
    """Añade tablas de campaña sin modificar el historial o el OTA vigente."""
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_images(
        image_id TEXT PRIMARY KEY, image_size INTEGER NOT NULL,
        version TEXT NOT NULL, fragment_size INTEGER NOT NULL,
        created_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaigns(
        campaign_id TEXT PRIMARY KEY, deployment_uid TEXT NOT NULL,
        image_id TEXT NOT NULL REFERENCES firmware_campaign_images(image_id),
        request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
        settings_json TEXT NOT NULL, state TEXT NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        UNIQUE(deployment_uid,request_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_archive(
        campaign_id TEXT PRIMARY KEY REFERENCES firmware_campaigns(campaign_id) ON DELETE CASCADE,
        archived_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_deletions(
        campaign_id TEXT PRIMARY KEY, deployment_uid TEXT NOT NULL,
        request_id TEXT NOT NULL, deleted_at REAL NOT NULL,
        UNIQUE(deployment_uid,request_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_targets(
        campaign_id TEXT NOT NULL REFERENCES firmware_campaigns(campaign_id),
        device_uid TEXT NOT NULL, initial_origin INTEGER NOT NULL,
        initial_version TEXT, version_observed_at REAL,
        state TEXT NOT NULL, received_map BLOB NOT NULL,
        updated_at REAL NOT NULL, PRIMARY KEY(campaign_id,device_uid))''')
    conn.execute('CREATE INDEX IF NOT EXISTS firmware_campaigns_created '
                 'ON firmware_campaigns(deployment_uid,created_at,campaign_id)')
    operational_events.initialize(conn)
    from firmware_schedule import initialize as initialize_schedule
    initialize_schedule(conn)
    from firmware_network import initialize as initialize_network
    initialize_network(conn)
    from firmware_incidents import initialize as initialize_incidents
    initialize_incidents(conn)


def deployment_uid(conn):
    row = conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=255').fetchone()
    _require(row and identity.valid_uid(row[0]) and row[1] > 0 and not row[2],
             'campaign_gateway_identity_unverified', 409)
    return row[0]


def require_configured_timezone(request, configured_timezone, expected_timezone_setting=None):
    _require((expected_timezone_setting is None or expected_timezone_setting == configured_timezone)
             and (configured_timezone in (None, 'auto') or request['timezone'] == configured_timezone),
             'campaign_timezone_changed', 409)


class CampaignStore:
    def __init__(self, conn, images):
        self.conn = conn
        self.images = images

    def _targets(self, selected, version):
        targets = []
        for uid in selected:
            rows = self.conn.execute('SELECT origin,boot,conflict FROM identity_bindings WHERE uid=?', (uid,)).fetchall()
            _require(len(rows) == 1 and 1 <= rows[0][0] <= 254 and rows[0][1] > 0 and not rows[0][2],
                     'campaign_device_identity_unverified', 409)
            origin = rows[0][0]
            _require(not identity.operations_blocked(self.conn, origin), 'campaign_device_identity_blocked', 409)
            catalog = self.conn.execute('SELECT fw_version,t_updated,catalog_json FROM node_catalog WHERE origin_id=?', (origin,)).fetchone()
            same_uid = catalog and _belongs_to(catalog[2], uid)
            _require(not (same_uid and is_downgrade(catalog[0], version)), 'downgrade_blocked', 409)
            targets.append((uid, origin, catalog[0] if same_uid else None, catalog[1] if same_uid else None))
        return targets

    def prepare(self, body, source, now=None, *, configured_timezone=None, expected_timezone_setting=None,
                validate_targets=None):
        request = normalize_request(body)
        timestamp = time.time() if now is None else now
        serialized = json.dumps(request, sort_keys=True, separators=(',', ':'))
        fingerprint = hashlib.sha256(serialized.encode()).hexdigest()
        # El bloqueo evita duplicar solicitudes y fija la selección física de una vez.
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            initialize(self.conn)
            deployment = deployment_uid(self.conn)
            previous = self.conn.execute('SELECT campaign_id,request_hash FROM firmware_campaigns '
                                         'WHERE deployment_uid=? AND request_id=?', (deployment, request['request_id'])).fetchone()
            if previous:
                _require(previous[1] == fingerprint, 'campaign_request_id_conflict', 409)
                return self.get(previous[0]), False
            _require(not self.conn.execute('''SELECT 1 FROM firmware_campaign_deletions
                WHERE deployment_uid=? AND request_id=?''', (deployment, request['request_id'])).fetchone(),
                'campaign_deleted', 410)
            if validate_targets is not None:
                validate_targets(self, request)
            require_configured_timezone(request, configured_timezone, expected_timezone_setting)
            targets = self._targets(request['device_uids'], request['version'])
            self.images.freeze(source, request)
            self.conn.execute('INSERT OR IGNORE INTO firmware_campaign_images VALUES(?,?,?,?,?)',
                              (request['image_id'], request['image_size'], request['version'], FRAGMENT_SIZE, timestamp))
            known = self.conn.execute('SELECT image_size,version,fragment_size FROM firmware_campaign_images WHERE image_id=?',
                                      (request['image_id'],)).fetchone()
            _require(tuple(known) == (request['image_size'], request['version'], FRAGMENT_SIZE),
                     'campaign_image_metadata_conflict', 409)
            campaign_id = uuid.uuid4().hex
            settings = {key: value for key, value in request.items()
                        if key not in ('request_id', 'image_id', 'image_size', 'version', 'device_uids')}
            self.conn.execute('INSERT INTO firmware_campaigns VALUES(?,?,?,?,?,?,?,?,?)',
                              (campaign_id, deployment, request['image_id'], request['request_id'], fingerprint,
                               json.dumps(settings, sort_keys=True), 'draft', timestamp, timestamp))
            bitmap = bytes(FragmentLayout(request['image_size']).bitmap_size)
            self.conn.executemany('INSERT INTO firmware_campaign_targets VALUES(?,?,?,?,?,?,?,?)',
                                  [(campaign_id, uid, origin, version, observed, 'pending', bitmap, timestamp)
                                   for uid, origin, version, observed in targets])
            operational_events.append(self.conn, 'firmware.campaign.prepared', source='firmware.campaign',
                                      occurred_at=timestamp, data={'operation_id': campaign_id,
                                      'version': request['version'], 'state': 'draft'})
            return self.get(campaign_id), True

    def get(self, campaign_id):
        _require(isinstance(campaign_id, str) and IDENTIFIER.fullmatch(campaign_id), 'campaign_not_found', 404)
        deployment = deployment_uid(self.conn)
        row = self.conn.execute('''SELECT c.campaign_id,c.image_id,c.state,c.created_at,c.updated_at,
            c.settings_json,i.image_size,i.version,i.fragment_size,a.archived_at
            FROM firmware_campaigns c JOIN firmware_campaign_images i ON i.image_id=c.image_id
            LEFT JOIN firmware_campaign_archive a ON a.campaign_id=c.campaign_id
            WHERE c.campaign_id=? AND c.deployment_uid=?''', (campaign_id, deployment)).fetchone()
        if row is None:
            _require(not self._is_deleted(campaign_id, deployment), 'campaign_deleted', 410)
            raise CampaignError('campaign_not_found', 404)
        layout = FragmentLayout(row[6])
        targets = []
        for target in self.conn.execute('''SELECT device_uid,initial_origin,initial_version,version_observed_at,
                state,received_map,updated_at FROM firmware_campaign_targets WHERE campaign_id=? ORDER BY device_uid''', (campaign_id,)):
            targets.append(dict(device_uid=target[0], initial_origin=target[1], initial_version=target[2],
                                version_observed_at=target[3], state=target[4],
                                received_fragments=layout.received(target[5]), updated_at=target[6]))
        from firmware_schedule import decorate
        return decorate(self.conn, dict(campaign_id=row[0], image=dict(image_id=row[1], image_size=row[6], version=row[7],
                    fragment_size=row[8], fragment_count=layout.count), state=row[2],
                    created_at=row[3], updated_at=row[4], archived_at=row[9], settings=json.loads(row[5]), targets=targets,
                    execution_available=False, execution_blockers=['campaign_executor_unavailable']))

    def list(self, limit=50, offset=0, archived=False, active_first=False):
        _require(type(limit) is int and 1 <= limit <= 100 and type(offset) is int and offset >= 0,
                 'campaign_pagination_invalid')
        deployment = deployment_uid(self.conn)
        ids = self.conn.execute('''SELECT c.campaign_id FROM firmware_campaigns c
                                LEFT JOIN firmware_campaign_archive a ON a.campaign_id=c.campaign_id
                                WHERE c.deployment_uid=? AND (a.campaign_id IS NOT NULL)=?
                                ORDER BY (? AND c.state IN ('scheduled','paused')) DESC,
                                         c.created_at DESC,c.campaign_id DESC LIMIT ? OFFSET ?''',
                                (deployment, archived, active_first, limit, offset)).fetchall()
        return [self.get(row[0]) for row in ids]

    def set_archived(self, campaign_id, archived):
        from firmware_schedule import TERMINAL
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            campaign = self.get(campaign_id)
            if archived:
                _require(campaign['state'] in TERMINAL, 'campaign_archive_requires_terminal', 409)
                self.conn.execute('INSERT OR IGNORE INTO firmware_campaign_archive VALUES(?,?)',
                                  (campaign_id, time.time()))
            else:
                self.conn.execute('DELETE FROM firmware_campaign_archive WHERE campaign_id=?', (campaign_id,))
            return self.get(campaign_id)

    def _is_deleted(self, campaign_id, deployment):
        return self.conn.execute('''SELECT 1 FROM firmware_campaign_deletions
            WHERE campaign_id=? AND deployment_uid=?''', (campaign_id, deployment)).fetchone() is not None

    def delete_archived(self, campaign_id, now=None):
        from firmware_schedule import TERMINAL
        timestamp = time.time() if now is None else now
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            deployment = deployment_uid(self.conn)
            if self._is_deleted(campaign_id, deployment):
                return {'deleted': True}
            campaign = self.get(campaign_id)
            _require(campaign['archived_at'] is not None and campaign['state'] in TERMINAL,
                     'campaign_delete_requires_archive', 409)
            # La limpieza de una reserva o de una instalación puede continuar tras el cierre.
            busy = self.conn.execute('''SELECT 1 FROM firmware_network_members
                WHERE campaign_id=? AND (active_until>? OR prepared_until>?)
                UNION ALL SELECT 1 FROM firmware_network_jobs WHERE campaign_id=? AND auth_until>?
                UNION ALL SELECT 1 FROM firmware_network_requests
                WHERE campaign_id=? AND state='pending' AND expires>?
                UNION ALL SELECT 1 FROM firmware_campaign_jobs j JOIN fw_bcast b ON b.id=j.bcast_id
                WHERE j.campaign_id=? AND b.state='installing'
                UNION ALL SELECT 1 FROM firmware_campaign_jobs j JOIN fw_bcast_install i ON i.bcast_id=j.bcast_id
                WHERE j.campaign_id=? AND i.state IN ('pending','installing')
                LIMIT 1''', (campaign_id, timestamp, timestamp, campaign_id, timestamp,
                             campaign_id, timestamp, campaign_id, campaign_id)).fetchone()
            _require(busy is None, 'campaign_delete_cleanup_pending', 409)
            self.conn.execute('''INSERT INTO firmware_campaign_deletions
                SELECT campaign_id,deployment_uid,request_id,? FROM firmware_campaigns WHERE campaign_id=?''',
                (timestamp, campaign_id))
            transfers = 'SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=?'
            for table in ('fw_bcast_map', 'fw_bcast_install', 'fw_check', 'fw_event'):
                self.conn.execute(f'DELETE FROM {table} WHERE bcast_id IN ({transfers})', (campaign_id,))
            self.conn.execute(f'DELETE FROM fw_bcast WHERE id IN ({transfers})', (campaign_id,))
            for table in ('firmware_campaign_archive', 'firmware_campaign_targets', 'firmware_campaign_jobs',
                          'firmware_campaign_attempts', 'firmware_campaign_incidents', 'firmware_campaign_notices',
                          'firmware_network_jobs', 'firmware_network_members', 'firmware_network_requests',
                          'firmware_network_reports'):
                self.conn.execute(f'DELETE FROM {table} WHERE campaign_id=?', (campaign_id,))
            self.conn.execute('DELETE FROM firmware_campaigns WHERE campaign_id=?', (campaign_id,))
            operational_events.append(self.conn, 'firmware.campaign.deleted', source='firmware.campaign',
                                      occurred_at=timestamp, data={'operation_id': campaign_id, 'state': 'deleted'})
            return {'deleted': True}

    def cancel(self, campaign_id):
        from firmware_schedule import change
        return change(self, campaign_id, 'cancel')
