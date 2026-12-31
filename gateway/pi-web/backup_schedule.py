"""Programación persistente y entrega de copias automáticas."""

import asyncio
from datetime import datetime, time, timedelta, timezone
import fcntl
from hashlib import sha256
import json
import logging
import re
import secrets
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backup_destinations import (BackupDestinationError, BackupNameCollision, BackupStageCollision, remove_backup,
                                 require_destination_support, upload_backup, validate_destination, verify_backup)
from backup_store import (BackupIntegrityError, BackupStoreError, _atomic_json, _lock_upload, _private_directory,
                          _read_json, archive_passphrase, open_backup_archive)


LOGGER = logging.getLogger(__name__)
RETRY = timedelta(minutes=5)
STATE_LIMIT = 128 * 1024
CLOCK = re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z')
COMPONENTS = ('gateway', 'server')
FIELDS = {'enabled', 'frequency', 'weekday', 'time', 'timezone', 'retention', 'destination', 'encrypted', 'passphrase'}
DEFAULTS = dict(enabled=False, frequency='daily', weekday=None, time='03:00', timezone='UTC', retention=7,
                destination=None, encrypted=False, passphrase=None)


class BackupScheduleError(ValueError):
    def __init__(self, code, *, retry=True):
        super().__init__(code)
        self.retry = retry


def _date(value=None):
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)


def _slot(config, now):
    zone = ZoneInfo(config['timezone'])
    today = now.astimezone(zone).date()
    step = 1
    if config['frequency'] == 'weekly':
        today -= timedelta(days=(today.weekday() - config['weekday']) % 7)
        step = 7
    clock = time.fromisoformat(config['time'])

    def at(day):
        # La primera ocurrencia evita ejecutar dos veces al atrasar el reloj.
        return datetime.combine(day, clock, tzinfo=zone).astimezone(timezone.utc)

    last = at(today)
    if last > now:
        return at(today - timedelta(days=step)), last
    return last, at(today + timedelta(days=step))


def _destination_identity(destination):
    return {key: value for key, value in (destination or {}).items() if key != 'credential'}


def _validate(values, previous):
    if not isinstance(values, dict) or values.keys() != FIELDS:
        raise BackupScheduleError('backup_schedule_invalid')
    enabled, encrypted = values['enabled'], values['encrypted']
    frequency, weekday = values['frequency'], values['weekday']
    clock, zone, retention = values['time'], values['timezone'], values['retention']
    if (type(enabled) is not bool or type(encrypted) is not bool or frequency not in ('daily', 'weekly')
            or not isinstance(clock, str) or not CLOCK.fullmatch(clock)
            or not isinstance(zone, str) or not 1 <= len(zone) <= 100
            or type(retention) is not int or not 1 <= retention <= 365):
        raise BackupScheduleError('backup_schedule_invalid')
    if frequency == 'weekly' and (type(weekday) is not int or not 0 <= weekday <= 6):
        raise BackupScheduleError('backup_schedule_invalid')
    try:
        ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise BackupScheduleError('backup_schedule_timezone_invalid') from None

    passphrase = values['passphrase']
    if encrypted and passphrase is None:
        passphrase = previous['passphrase']
    if not encrypted:
        passphrase = None
    elif archive_passphrase(passphrase) is None:
        raise BackupScheduleError('backup_passphrase_required')

    destination = values['destination']
    if destination is None:
        if enabled:
            raise BackupScheduleError('backup_destination_invalid')
    elif isinstance(destination, dict) and destination.get('credential') is None and previous['destination']:
        saved = previous['destination']
        destination = validate_destination({**destination, 'credential': saved['credential']})
        if _destination_identity(destination) != _destination_identity(saved):
            raise BackupScheduleError('backup_destination_credential_required')
    else:
        destination = validate_destination(destination)
    return dict(enabled=enabled, frequency=frequency, weekday=weekday if frequency == 'weekly' else None,
                time=clock, timezone=zone, retention=retention, destination=destination,
                encrypted=encrypted, passphrase=passphrase)


class BackupSchedule:
    def __init__(self, store, component):
        if component not in COMPONENTS:
            raise BackupScheduleError('backup_component_mismatch')
        root = _private_directory(store.directory / 'schedules')
        self.directory = _private_directory(root / component)
        self.path = self.directory / 'schedule.json'
        self.component = component
        self.store = store

    def _load(self):
        if not self.path.exists():
            return dict(config=dict(DEFAULTS), since=None, settled=None, pending=None, delivered=[],
                        last_created_at=None, last_delivered_at=None, error=None, retry_at=None)
        return _read_json(self.path, maximum=STATE_LIMIT)

    def _save(self, state):
        _atomic_json(self.path, state)

    def _destination_record(self, identity):
        canonical = json.dumps(identity, sort_keys=True, separators=(',', ':')).encode('utf-8')
        return _private_directory(self.directory / 'destinations') / f'{sha256(canonical).hexdigest()}.json'

    def _switch_destination(self, state, previous, current):
        deliveries = dict(delivered=[], last_delivered_at=None)
        if current:
            path = self._destination_record(current)
            if path.exists():
                try:
                    deliveries = _read_json(path, maximum=STATE_LIMIT)
                except BackupStoreError:
                    raise BackupStoreError('backup_storage_unavailable') from None
                if (deliveries.keys() != {'delivered', 'last_delivered_at'} or not isinstance(deliveries['delivered'], list)
                        or deliveries['last_delivered_at'] is not None and not isinstance(deliveries['last_delivered_at'], str)):
                    raise BackupStoreError('backup_storage_unavailable')
        if previous:
            # Hasta publicar la nueva configuración, el horario vigente conserva su registro activo.
            _atomic_json(self._destination_record(previous), dict(delivered=state['delivered'],
                                                                  last_delivered_at=state['last_delivered_at']))
        state.update(deliveries)

    def status(self, now=None):
        state = self._load()
        config = state['config']
        destination = config['destination']
        return {**config, 'destination': _destination_identity(destination) if destination else None,
                'credential_saved': bool(destination), 'passphrase_saved': bool(config['passphrase']),
                'passphrase': None, 'last_created_at': state['last_created_at'],
                'last_delivered_at': state['last_delivered_at'], 'error': state['error'],
                'retry_at': state['retry_at'] if config['enabled'] else None,
                'next_run_at': _slot(config, _date(now))[1].isoformat() if config['enabled'] else None}

    def saved_destination(self):
        destination = self._load()['config']['destination']
        if destination is None:
            raise BackupScheduleError('backup_destination_invalid')
        return validate_destination(destination)

    def _check_server_archives_before_disabling_encryption(self, pending, server_source):
        identifiers = {pending['id']} if pending else set()
        identifiers.update(self.store.encrypted_server_captures_awaiting_ack(*(server_source or (None, None))))
        # Se conserva la contraseña vigente hasta disponer de las copias locales íntegras.
        for identifier in identifiers:
            try:
                with self.store.using_export(identifier) as (archive, record):
                    if record.get('encrypted') is not True:
                        raise BackupIntegrityError()
                    with open_backup_archive(archive, integrity=self.store.archive_integrity(archive, record)):
                        pass
            except BackupStoreError as error:
                if not isinstance(error, BackupIntegrityError) and str(error) != 'backup_unknown':
                    raise
                raise BackupScheduleError('backup_schedule_busy') from None

    def configure(self, values, now=None, *, server_source=None):
        now = _date(now)
        try:
            with _lock_upload(self.directory, fcntl.LOCK_EX | fcntl.LOCK_NB):
                state = self._load()
                previous = state['config']
                config = _validate(values, previous)
                if config['enabled']:
                    require_destination_support(config['destination']['kind'])
                if self.component == 'server' and previous['encrypted'] and not config['encrypted']:
                    self._check_server_archives_before_disabling_encryption(state['pending'], server_source)
                previous_destination = _destination_identity(previous['destination'])
                current_destination = _destination_identity(config['destination'])
                destination_changed = previous_destination != current_destination
                previous_clock = tuple(previous[key] for key in ('enabled', 'frequency', 'weekday', 'time', 'timezone'))
                new_clock = tuple(config[key] for key in ('enabled', 'frequency', 'weekday', 'time', 'timezone'))
                if destination_changed or new_clock != previous_clock:
                    state.update(since=now.isoformat(), settled=None)
                if destination_changed:
                    self._switch_destination(state, previous_destination, current_destination)
                    if state['pending']:
                        state['pending'].pop('transfer', None)
                if state['pending'] and config['encrypted'] != previous['encrypted']:
                    try:
                        self.store.download(state['pending']['id'])
                    except BackupStoreError as error:
                        # Se conserva la operación del Servidor hasta registrar su copia local.
                        if str(error) != 'backup_unknown':
                            raise
                    else:
                        state['settled'] = state['pending']['slot']
                        state['pending'] = None
                state.update(config=config, retry_at=None, error=None)
                self._save(state)
        except BlockingIOError:
            raise BackupScheduleError('backup_schedule_busy') from None
        return self.status(now)

    def _verified_delivery(self, records, destination):
        for delivered in reversed(records):
            try:
                archive, record = self.store.download(delivered['id'])
                integrity = self.store.archive_integrity(archive, record)
            except BackupIntegrityError:
                continue
            except BackupStoreError as error:
                if str(error) != 'backup_unknown':
                    raise
                continue
            if verify_backup(destination, delivered['filename'], integrity=integrity):
                return True
        return False

    def _prune(self, state, *, delivered_now=False, server_source=None):
        config = state['config']
        retention = config['retention']
        if len(state['delivered']) <= retention:
            return
        # Una entrega anterior pudo desaparecer después de verificarla.
        if not delivered_now and not self._verified_delivery(state['delivered'][-retention:], config['destination']):
            raise BackupDestinationError('backup_schedule_failed')
        while len(state['delivered']) > retention:
            oldest = state['delivered'][0]
            if self.component == 'server' and self.store.server_receipt_retained(oldest['id'], source=server_source):
                return
            try:
                with self.store.using_export(oldest['id'], exclusive=True) as (archive, record):
                    integrity = self.store.archive_integrity(archive, record)
                    if remove_backup(config['destination'], oldest['filename'], source=archive, integrity=integrity):
                        self.store.discard_scheduled(oldest['id'])
            except BlockingIOError:
                # La descarga conserva ambas copias hasta que termine.
                return
            except (BackupIntegrityError, FileNotFoundError):
                pass
            except BackupStoreError as error:
                if str(error) != 'backup_unknown':
                    raise
            state['delivered'].pop(0)
            self._save(state)

    def _capture_and_deliver(self, state, capture, now, server_source):
        config = state['config']
        slot = _slot(config, now)[0].isoformat()
        if state['pending'] is None:
            if slot <= (state['since'] or slot) or slot <= (state['settled'] or ''):
                return False
            state['pending'] = dict(slot=slot, id=secrets.token_hex(16))
            self._save(state)
        pending = state['pending']
        identifier = pending['id']
        try:
            archive, record = self.store.download(identifier)
        except BackupStoreError as error:
            if str(error) != 'backup_unknown':
                raise
            if self.component == 'server' and self.store.server_receipt_retained(identifier):
                if server_source and not self.store.server_receipt_retained(identifier, source=server_source):
                    raise BackupScheduleError('backup_schedule_source_unavailable', retry=False) from None
                raise BackupScheduleError('backup_schedule_failed') from None
            capture(self.component, config['passphrase'], identifier)
            archive, record = self.store.download(identifier)
        state['last_created_at'] = record['created_at']
        self._save(state)

        suffix = 'mlbackup' if record['encrypted'] else 'tar.gz'
        name_id = pending.get('name_id', identifier)
        filename = f'modulinkr-{self.component}-{name_id}.{suffix}'
        destination = config['destination']

        def prepare_stage(digest, *, renew=False):
            scope = dict(destination=_destination_identity(destination), sha256=digest)
            transfer = pending.get('transfer')
            if renew or transfer is None or transfer.get('scope') != scope:
                transfer = pending['transfer'] = dict(scope=scope, token=secrets.token_hex(16), owned=False)
                self._save(state)

            def acknowledge_stage():
                transfer['owned'] = True
                self._save(state)

            return transfer['token'], transfer['owned'], acknowledge_stage

        try:
            integrity = self.store.archive_integrity(archive, record)
            publication = pending.get('publication')
            target = dict(destination=_destination_identity(destination), filename=filename)
            current = {**target, 'size': integrity[0], 'sha256': integrity[1].hex()}
            # Una copia cifrada reconstruida puede conservar el manifiesto con otros bytes externos.
            already_published = (publication is not None and publication != current
                                 and all(publication.get(key) == value for key, value in target.items())
                                 and verify_backup(destination, filename,
                                                   integrity=(publication['size'], bytes.fromhex(publication['sha256']))))
            if not already_published:
                if self.component == 'server' and (self.store.retain_server_receipt(identifier, record) or publication):
                    pending['publication'] = current
                    self._save(state)
                upload_backup(destination, archive, filename, prepare_stage=prepare_stage, integrity=integrity)
        except BackupNameCollision:
            pending['name_id'] = secrets.token_hex(16)
            raise
        except BackupStageCollision:
            # El siguiente intento emplea otro nombre. El archivo desconocido queda en el destino.
            pending.pop('transfer', None)
            raise
        state['delivered'].append(dict(id=identifier, filename=filename))
        state.update(last_delivered_at=max(now, _date()).isoformat(), settled=pending['slot'], pending=None,
                     error=None, retry_at=None)
        self._save(state)
        return True

    def settle_unavailable_server_capture(self, identifier):
        state = self._load()
        pending = state['pending']
        if pending and pending['id'] == identifier and self.store.server_receipt_retained(identifier):
            state.update(settled=pending['slot'], pending=None, error='backup_schedule_failed', retry_at=None)
            self._save(state)

    def run_due(self, capture, now=None, *, server_source=None):
        now = _date(now)
        try:
            with _lock_upload(self.directory, fcntl.LOCK_EX | fcntl.LOCK_NB):
                state = self._load()
                if not state['config']['enabled']:
                    return
                if state['retry_at'] and now.isoformat() < state['retry_at']:
                    return
                try:
                    needs_pruning = len(state['delivered']) > state['config']['retention']
                    pruning_error = None
                    try:
                        self._prune(state, server_source=server_source)
                    except BackupDestinationError as error:
                        # El destino puede admitir entregas aunque rechace el borrado.
                        pruning_error = error
                    completed = self._capture_and_deliver(state, capture, now, server_source)
                    if completed:
                        self._prune(state, delivered_now=True, server_source=server_source)
                    elif pruning_error is not None:
                        raise pruning_error
                except BackupIntegrityError:
                    LOGGER.warning('event=backup.archive_integrity_rejected component=%s', self.component)
                    pending = state['pending']
                    if server_source and self.store.server_capture_needs_repair(pending['id'], *server_source):
                        state.update(error='backup_schedule_failed', retry_at=(max(now, _date()) + RETRY).isoformat())
                    else:
                        state.update(settled=pending['slot'], pending=None, error='backup_schedule_failed', retry_at=None)
                    self._save(state)
                except (BackupScheduleError, BackupDestinationError, BackupStoreError, OSError) as error:
                    code = 'backup_storage_unavailable' if isinstance(error, OSError) else str(error)
                    if isinstance(error, BackupScheduleError) and not error.retry and state['pending']:
                        state.update(settled=state['pending']['slot'], pending=None, error=code, retry_at=None)
                    else:
                        state.update(error=code, retry_at=(max(now, _date()) + RETRY).isoformat())
                    self._save(state)
                else:
                    if (needs_pruning or completed) and (state['error'] or state['retry_at']):
                        state.update(error=None, retry_at=None)
                        self._save(state)
        except BlockingIOError:
            return


async def run_scheduler(create_store, capture, resume_server):
    def run(component):
        try:
            source = resume_server() if component == 'server' else None
            if source is not False:
                BackupSchedule(create_store(), component).run_due(capture, server_source=source)
        except (BackupStoreError, OSError):
            LOGGER.warning('Backup schedule storage unavailable for %s', component)
        except Exception as error:
            LOGGER.error('Backup schedule failed for %s: %s', component, type(error).__name__)

    async def component_scheduler(component):
        while True:
            await asyncio.sleep(30)
            await asyncio.to_thread(run, component)

    await asyncio.gather(*(component_scheduler(component) for component in COMPONENTS))
