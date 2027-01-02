"""Transición reversible del nombre público en la cola del gestor de certificados."""

import ipaddress
import json
import re
import shutil
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from renew_certificate import fingerprint, setup_tls, write
from .server_address_config import ServerConfiguration


ACTIVE = {'preparing', 'prepared', 'applying', 'applied', 'cancelling', 'recovery_required'}
OWNER = ('deployment_id', 'device_uid', 'gateway_fingerprint')
FIELDS = ('request_id', 'previous', 'host', 'state', 'reason', 'expires_at', 'certificate_sha256', 'certificate_pem')
ERRORS = {'server_address_' + suffix for suffix in (
    'invalid', 'unchanged', 'mismatch', 'certificate_invalid', 'unsupported', 'expired', 'pending', 'unavailable')}
PREPARE_SECONDS = 900
CONFIRM_SECONDS = 300


def check_host(host):
    try:
        if (setup_tls.normalize_host(host) != host or '.' not in host or host.endswith('.localhost')
                or re.fullmatch('0x[0-9a-f]*', host.rsplit('.', 1)[-1])):
            raise ValueError()
        if host.rsplit('.', 1)[-1].isdecimal():
            address = ipaddress.IPv4Address(host)
            if address.is_loopback or address.is_reserved:
                raise ValueError()
    except (ValueError, TypeError):
        raise ValueError('server_address_invalid') from None


def validate(message):
    action = message.get('operation')
    fields = {'operation', 'action', 'request_id', *OWNER}
    if action in ('prepare', 'apply'):
        fields.add('account')
    if action == 'prepare':
        fields.update(('previous', 'host'))
    if (action not in ('prepare', 'apply', 'status', 'confirm', 'cancel') or set(message) != fields
            or message['action'] != 'server_address' or not all(isinstance(v, str) for v in message.values())
            or not re.fullmatch('[a-f0-9]{32}', message['request_id'])
            or any(not re.fullmatch('[a-f0-9]{12}', message[k]) or message[k] == '000000000000' for k in OWNER[:2])
            or any(not re.fullmatch('[a-f0-9]{64}', message[k]) for k in ('gateway_fingerprint', 'account') if k in message)):
        raise ValueError('server_address_invalid')
    if action == 'prepare':
        check_host(message['host'])
        check_host(message['previous'])
        if message['host'] == message['previous']:
            raise ValueError('server_address_unchanged')
    return action


class AddressChanges:
    def __init__(self, public, directory, executor, lock):
        self.public, self.executor, self.lock = public, executor, lock
        self.record = directory / 'operation.json'
        self.backup = directory / 'previous'
        self.configuration = ServerConfiguration(public, self.backup)
        self.job = json.loads(self.record.read_bytes()) if self.record.exists() else {}
        self.abort = threading.Event()
        self.generation = 0
        self.running = False
        self.retry_after = 0
        self._reconcile_confirmation()
        if self.job.get('state') in ('preparing', 'applying', 'cancelling', 'recovery_required'):
            self._schedule('cancelling', self._rollback)
        elif not self.busy():
            self._cleanup()

    def busy(self):
        return self.running or self.job.get('state') in ACTIVE

    def _save(self, state, reason=None, **changes):
        job = dict(self.job, state=state, reason=reason, **changes)
        write(self.record, json.dumps(job, separators=(',', ':')).encode())
        self.job = job

    def _cleanup(self):
        if self.backup.is_dir():
            shutil.rmtree(self.backup)

    def _view(self):
        return {key: self.job.get(key) for key in FIELDS}

    def _reconcile_confirmation(self):
        # La sustitución atómica del historial es el punto de confirmación, incluso si se corta la respuesta.
        if self.job.get('state') == 'applied' and self.configuration.confirmed(self.job):
            self.configuration.pending.unlink(missing_ok=True)
            self._save('confirmed')
            self._cleanup()

    def call(self, message):
        action = validate(message)
        with self.lock:
            self.tick()
            state = self.job.get('state')
            if self.job.get('request_id') != message['request_id']:
                if action != 'prepare':
                    raise ValueError('server_address_mismatch')
                if self.busy():
                    raise ValueError('server_address_pending')
                self._cleanup()
                self.abort.clear()
                self.job = {key: message[key] for key in (*OWNER, 'request_id', 'account', 'host', 'previous')}
                self._schedule('preparing', self._prepare, expires_at=time.time() + PREPARE_SECONDS)
            elif any(self.job[k] != message[k] for k in (*OWNER, 'account') if k in message):
                raise ValueError('server_address_forbidden')
            elif action == 'prepare' and any(self.job[k] != message[k] for k in ('host', 'previous')):
                raise ValueError('server_address_mismatch')
            elif action == 'apply' and state == 'prepared':
                self._schedule('applying', self._apply)
            elif action == 'confirm' and state == 'applied':
                self.configuration.confirm(self.job)
                self._save('confirmed')
                self._cleanup()
            elif action == 'cancel' and state in ACTIVE:
                self.abort.set()
                if not self.running or state in ('prepared', 'applied'):
                    self._schedule('cancelling', self._rollback, reason=None)
            elif action in ('apply', 'confirm') and state in ('preparing', 'prepared'):
                raise ValueError('server_address_pending')
            return self._view()

    def tick(self):
        with self.lock:
            if self.running:
                return
            self._reconcile_confirmation()
            state = self.job.get('state')
            now = time.time()
            if state in ('prepared', 'applied') and now >= self.job['expires_at']:
                self._schedule('cancelling', self._rollback, reason='server_address_expired')
            elif state == 'recovery_required' and now >= self.retry_after:
                self._schedule('cancelling', self._rollback)
            elif self.job and state not in ACTIVE and now > self.job['expires_at'] + 86400:
                self._cleanup()
                self.record.unlink(missing_ok=True)
                self.job = {}

    def _schedule(self, state, operation, reason=None, **changes):
        self._save(state, reason, **changes)
        self.running = True
        self.generation += 1
        self.executor.submit(self._run, operation, self.generation)

    def _run(self, operation, generation):
        try:
            if operation == self._rollback:
                self._rollback()
                return
            try:
                state, changes = operation()
                with self.lock:
                    if not self.abort.is_set():
                        self._save(state, **changes)
                        return
                    self._save('cancelling')
            except Exception as error:
                # El registro solo conserva códigos públicos, sin rutas ni respuestas de servicios.
                code = str(error) if str(error) in ERRORS else 'server_address_unavailable'
                with self.lock:
                    self._save('cancelling', code)
            self._rollback()
        except Exception:
            with self.lock:
                self.retry_after = time.time() + 30
                self._save('recovery_required', 'server_address_recovery_required')
        finally:
            with self.lock:
                if self.generation == generation:
                    self.running = False

    def _prepare(self):
        job = self.job
        self.configuration.prepare(job)
        certificate = self.public.leaf.read_bytes()
        leaf = x509.load_pem_x509_certificate(certificate)
        if leaf.not_valid_after_utc.timestamp() < time.time() + CONFIRM_SECONDS + 60:
            raise ValueError('server_address_certificate_invalid')
        return 'prepared', dict(certificate_sha256=fingerprint(certificate),
                                certificate_pem=leaf.public_bytes(Encoding.PEM).decode(),
                                expires_at=min(time.time() + PREPARE_SECONDS,
                                               leaf.not_valid_after_utc.timestamp() - CONFIRM_SECONDS))

    def _apply(self):
        if time.time() >= self.job['expires_at']:
            raise ValueError('server_address_expired')
        self.configuration.apply(self.job)
        return 'applied', dict(expires_at=time.time() + CONFIRM_SECONDS)

    def _rollback(self):
        applied = (self.backup / 'applying').is_file()
        self.configuration.rollback(self.job)
        reason = self.job.get('reason')
        with self.lock:
            if applied and (reason or not self.abort.is_set()):
                self._save('rolled_back', 'server_address_rolled_back')
            else:
                self._save('failed' if reason else 'cancelled', reason)
            self._cleanup()
