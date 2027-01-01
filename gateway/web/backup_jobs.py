"""Registro de restauraciones consultable durante un corte de autenticación."""

import fcntl
import json
import logging
import os
import re
import secrets
from threading import Thread

from backup_store import BackupStoreError, HANDLE, _atomic_json, _digest, _read_json, _private_directory, sync_directory
from setup_state import SetupError, open_restore_lock, restore_jobs_directory


LOG = logging.getLogger('modulinkr.backups')
SAME_PROCESS = secrets.token_hex(16)
EQUIPMENT_PENDING = 'equipment_pending'
SNAPSHOT = re.compile(r'[0-9a-f]{64}\Z')


def new_job_access():
    return {'job_id': secrets.token_hex(16), 'operation_access': secrets.token_urlsafe(32)}


class BackupJobs:
    def __init__(self, directory):
        self.directory = _private_directory(directory)

    def _lock(self):
        try:
            return open_restore_lock(self.directory, fcntl.LOCK_EX, create=True)
        except BlockingIOError:
            raise BackupStoreError('backup_restore_running') from None
        except (OSError, SetupError):
            raise BackupStoreError('backup_storage_unavailable') from None

    @staticmethod
    def active():
        try:
            with open_restore_lock(restore_jobs_directory(), fcntl.LOCK_SH):
                return False
        except FileNotFoundError:
            return False
        except (OSError, SetupError):
            return True

    def start(self, owner, operation, *, prepare=None, on_equipment_pending=None, on_completed=None):
        lock = self._lock()
        try:
            # La autorización SSH es de un solo uso. Un intento sin bloqueo puede repetirse.
            access = prepare() if prepare is not None else new_job_access()
            job_id, capability = access['job_id'], access['operation_access']
            receipt = self.directory / (job_id + '.json')
            if os.path.lexists(receipt):
                raise BackupStoreError('backup_restore_running')
            current = dict(job_id=job_id, state='running', owner=_digest(owner), process=SAME_PROCESS,
                           operation_access=_digest(capability))
        except BaseException:
            lock.close()
            raise
        self._start(receipt, current, operation, lock, on_equipment_pending=on_equipment_pending, on_completed=on_completed)
        return {'job_id': job_id, 'state': 'running', 'operation_access': capability}

    def continue_equipment(self, job_id, owner, operation, *, method, confirmation_id=None, on_completed=None):
        lock = self._lock()
        try:
            receipt, current = self._authorized(job_id, owner)
            if current['state'] != EQUIPMENT_PENDING:
                raise BackupStoreError('backup_restore_not_pending')
            confirmation = current.pop('equipment_confirmation_id', None)
            if confirmation_id != confirmation:
                raise BackupStoreError('backup_restore_not_pending')
            current.update(state='running', process=SAME_PROCESS, equipment_attempt_id=confirmation,
                           equipment_attempt_method=method)
            current.pop('error', None)
            response = self._visible_status(current)
            self._start(receipt, current, operation, lock, failure_state=EQUIPMENT_PENDING, on_completed=on_completed)
        except BaseException:
            lock.close()
            raise
        return response

    def _start(self, receipt, current, operation, lock, *, failure_state='failed', on_equipment_pending=None,
               on_completed=None):
        try:
            _atomic_json(receipt, current)
            Thread(target=self._run, args=(operation, receipt, current, lock, failure_state, on_equipment_pending, on_completed),
                   name='modulinkr-recovery', daemon=True).start()
        except BaseException:
            lock.close()
            raise

    @staticmethod
    def _run(operation, receipt, current, lock, failure_state, on_equipment_pending, on_completed):
        with lock:
            try:
                result = operation()
                if result == EQUIPMENT_PENDING and on_equipment_pending is not None:
                    on_equipment_pending(current['job_id'])
            except (SetupError, BackupStoreError) as error:
                current.update(state=failure_state, error=str(error))
            except Exception as error:
                LOG.error('event=backup.restore_failed job_id=%s type=%s', current['job_id'], type(error).__name__)
                current.update(state=failure_state, error='backup_restore_failed')
            else:
                current.update(state=EQUIPMENT_PENDING if result == EQUIPMENT_PENDING else 'completed')
            if current['state'] == EQUIPMENT_PENDING:
                current['equipment_confirmation_id'] = secrets.token_hex(16)
            try:
                _atomic_json(receipt, current)
            except OSError:
                LOG.error('event=backup.restore_receipt_failed job_id=%s', current['job_id'])
                return
            if current['state'] == 'completed' and on_completed is not None:
                try:
                    on_completed()
                except (BackupStoreError, OSError):
                    LOG.warning('event=backup.restore_cleanup_pending job_id=%s', current['job_id'])

    def _authorized(self, job_id, owner=None, capability=None):
        if not isinstance(job_id, str) or not HANDLE.fullmatch(job_id):
            raise BackupStoreError('backup_unknown')
        receipt = self.directory / (job_id + '.json')
        current = _read_json(receipt)
        if not (isinstance(owner, str) and secrets.compare_digest(current['owner'], _digest(owner))
                or isinstance(capability, str) and len(capability) == 43
                and secrets.compare_digest(current['operation_access'], _digest(capability))):
            raise BackupStoreError('backup_unknown')
        return receipt, current

    def status(self, job_id, owner=None, capability=None, *, completion_check=None):
        receipt, current = self._authorized(job_id, owner, capability)
        if current['state'] == 'running':
            try:
                with open_restore_lock(self.directory, fcntl.LOCK_SH):
                    # El trabajador puede haber guardado el resultado entre la primera lectura y el bloqueo.
                    current = _read_json(receipt)
                    if current['state'] == 'running' and completion_check is not None and completion_check(job_id):
                        current.update(state='completed')
            except BlockingIOError:
                if current['process'] == SAME_PROCESS:
                    return self._visible_status(current)
            except FileNotFoundError:
                pass
            except OSError:
                raise BackupStoreError('backup_storage_unavailable') from None
            if current['state'] == 'running':
                current.update(state='uncertain', error='backup_restore_status_unknown')
        return self._visible_status(current)

    @staticmethod
    def _visible_status(current):
        fields = ('job_id', 'state', 'error', 'equipment_confirmation_id', 'equipment_attempt_id',
                  'equipment_attempt_method')
        return {key: current[key] for key in fields if key in current and current[key] is not None}


class ServerRestoreAttempt:
    """Intención privada que se consulta con el bloqueo de restauración adquirido."""

    def __init__(self, directory, scope, principal, operation_id):
        key = _digest(json.dumps([scope['origin'], scope['host'], scope['manifest']], separators=(',', ':')))
        self.path = directory / ('server-' + key + '.json')
        self.lease = secrets.token_hex(16)
        self.owner = _digest(principal)
        self.scope = scope
        self.operation_id = operation_id
        self.snapshot_id = None
        self.deployment_id = None
        self.confirmed = False
        self.registry_requested = False
        if not os.path.lexists(self.path):
            return
        current = _read_json(self.path)
        owner = current.get('owner')
        if not isinstance(owner, str) or not SNAPSHOT.fullmatch(owner):
            raise BackupStoreError('backup_storage_unavailable')
        if not secrets.compare_digest(owner, self.owner):
            raise BackupStoreError('backup_unknown')
        if current['scope'] != scope:
            raise BackupStoreError('server_backup_destination_mismatch')
        identifier, snapshot = current.get('operation_id'), current.get('snapshot_id')
        deployment, confirmed = current.get('deployment_id'), current.get('confirmed')
        registry_requested = current.get('registry_requested', False)
        if (not isinstance(identifier, str) or not HANDLE.fullmatch(identifier)
                or not isinstance(snapshot, str) or not SNAPSHOT.fullmatch(snapshot)
                or 'deployment_id' not in current or type(confirmed) is not bool
                or type(registry_requested) is not bool or registry_requested and not confirmed
                or (deployment is None and confirmed)
                or (deployment is not None and (not isinstance(deployment, str)
                                                or not re.fullmatch(r'[0-9a-f]{12}', deployment)))):
            raise BackupStoreError('backup_storage_unavailable')
        self.operation_id, self.snapshot_id, self.confirmed = identifier, snapshot, confirmed
        self.deployment_id = deployment
        self.registry_requested = registry_requested

    def checkpoint(self, snapshot_id, deployment_id, *, confirmed=False):
        if not isinstance(snapshot_id, str) or not SNAPSHOT.fullmatch(snapshot_id):
            raise BackupStoreError('backup_archive_invalid')
        if (confirmed or deployment_id is not None) and (not isinstance(deployment_id, str)
                                                         or not re.fullmatch(r'[0-9a-f]{12}', deployment_id)):
            raise BackupStoreError('backup_gateway_identity_invalid')
        if self.snapshot_id is not None and (snapshot_id != self.snapshot_id or deployment_id != self.deployment_id):
            raise BackupStoreError('server_backup_destination_mismatch')
        self.snapshot_id = snapshot_id
        self.deployment_id = deployment_id
        self.confirmed = self.confirmed or confirmed
        self._save()

    def request_registry(self):
        self.require_current()
        if not self.confirmed or self.deployment_id is None:
            raise BackupStoreError('server_backup_trust_recovery_required')
        self.registry_requested = True
        self._save()

    def _save(self):
        _atomic_json(self.path, {'owner': self.owner, 'scope': self.scope, 'operation_id': self.operation_id,
                                'snapshot_id': self.snapshot_id, 'deployment_id': self.deployment_id,
                                'confirmed': self.confirmed, 'lease': self.lease,
                                'registry_requested': self.registry_requested})

    def require_current(self):
        if not os.path.lexists(self.path) or _read_json(self.path).get('lease') != self.lease:
            raise BackupStoreError('backup_session_expired')

    def complete(self):
        if os.path.lexists(self.path) and _read_json(self.path).get('lease') == self.lease:
            self.path.unlink()
            sync_directory(self.path.parent)
