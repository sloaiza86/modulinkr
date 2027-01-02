"""Ejecuta las operaciones de certificados en la máquina que protege las claves."""

import argparse
import grp
import json
import os
from pathlib import Path
import re
import socketserver
import sqlite3
import stat
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from renew_certificate import FILE_ERRORS, PUBLIC_TARGETS, PublicCertificateOperations, write
from .certificate_inventory import available_chain, describe_chain, leaf_details
from .consumer_authority import authority_root
from .consumer_issuer_rotation import ConsumerIssuerRotation, TARGET as CONSUMER_ISSUER
from .equipment_issuer_rotation import EquipmentIssuerRotation, TARGET as EQUIPMENT_ISSUER
from .errors import ApiError
from .mqtt_certificate_operations import MqttCertificateOperations
from .public_trust_transition import PublicTrustTransition
from .server_address_worker import AddressChanges


FINGERPRINT = re.compile('[0-9a-f]{64}')
REQUEST_ID = re.compile('[0-9a-f]{32}')
DEVICE_UID = re.compile('[0-9a-f]{12}')
EQUIPMENT_PURPOSES = ('gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt', 'supernode_mqtt')
TARGETS = (*PUBLIC_TARGETS, 'mqtt_local_server', 'consumer_mqtt', CONSUMER_ISSUER, EQUIPMENT_ISSUER)
ROOT_APPROVAL_TARGETS = frozenset((*PUBLIC_TARGETS, CONSUMER_ISSUER, EQUIPMENT_ISSUER))
ACTION = ('stage', 'upload', 'validate', 'install', 'status', 'material')
OPTIONS = frozenset(('mode', 'certificate', 'ca_bundle', 'approved_root_sha256'))
BASE = frozenset(('action', 'target', 'request_id', 'expected_fingerprint', 'deployment_id'))
BUSY = frozenset(('requested', 'running', 'installing'))
UNFINISHED = BUSY | {'awaiting_certificate', 'staged', 'validated'}
EXPIRES = 86400
LIMIT = 100
PUBLIC_TRUST_PENDING = 'certificate_service_trust_destinations_unverified'
PUBLIC_TRUST_EXPIRED = 'certificate_service_trust_check_expired'


def protected_directory(path, mode=0o700):
    path.mkdir(mode=mode, parents=True, exist_ok=True)
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
        raise ValueError('certificate_worker_directory_untrusted')
    path.chmod(mode)
    return path


def valid(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


class CertificateOperations:
    def __init__(self, platform, directory):
        self.platform = platform
        self.directory = protected_directory(directory)
        self.mqtt = MqttCertificateOperations(platform, protected_directory(directory / 'mqtt'))
        self.public_trust = PublicTrustTransition(self.mqtt.settings, protected_directory(directory / 'public-trust'))
        self.public = PublicCertificateOperations(platform, protected_directory(directory / 'public'),
                                                  trust=self.public_trust)
        self.consumer_issuer = ConsumerIssuerRotation(self.mqtt)
        self.equipment_issuer = EquipmentIssuerRotation(self.mqtt)
        self.providers = (self.public, self.mqtt, self.consumer_issuer, self.equipment_issuer)
        self.jobs = protected_directory(directory / 'jobs')
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='certificate-operation')
        self.active = set()
        for provider in reversed(self.providers):
            provider.recover()
        self.public.resume_probe()
        self._resume()
        self.address = AddressChanges(self.public, protected_directory(directory / 'address'), self.executor, self.lock)

    def _provider(self, target):
        if target in PUBLIC_TARGETS:
            return self.public
        if target == CONSUMER_ISSUER:
            return self.consumer_issuer
        return self.equipment_issuer if target == EQUIPMENT_ISSUER else self.mqtt

    def _group(self, target):
        if target in PUBLIC_TARGETS:
            return 'public'
        return 'consumer_mqtt' if target == CONSUMER_ISSUER else target

    def capabilities(self):
        results = {}
        for backend in self.providers:
            for target, fingerprint in backend.capabilities().items():
                if target in TARGETS and valid(FINGERPRINT, fingerprint):
                    results[target] = fingerprint
        return results

    def modes(self):
        return {target: modes for provider in self.providers for target, modes in provider.modes().items()}

    def authorities(self, available):
        result = {}
        if CONSUMER_ISSUER in available:
            current = self.consumer_issuer.active / 'certificate.pem'
            result[CONSUMER_ISSUER] = self._authority_details(current, authority_root(self.mqtt.settings),
                                                               available[CONSUMER_ISSUER])
        if EQUIPMENT_ISSUER in available:
            current = self.equipment_issuer.marker
            if not current.is_file():
                current = self.equipment_issuer.step
            expected = available[EQUIPMENT_ISSUER]
            root = self.equipment_issuer.directory / expected / 'root.pem'
            result[EQUIPMENT_ISSUER] = self._authority_details(current, root if root.is_file() else self.mqtt.settings.ca_root,
                                                                expected)
        return {identifier: detail for identifier, detail in result.items() if detail is not None}

    @staticmethod
    def _authority_details(certificate, authority, expected):
        current = available_chain(certificate)
        if not current:
            return None
        details = leaf_details(current[0], time.time())
        if details['fingerprint'] != expected:
            return None
        details['chain'] = describe_chain(current, available_chain(authority))
        details['chain'][0]['role'] = 'issuer'
        return details

    def current_modes(self, available):
        return {target: self._provider(target).current_mode(target) for target in available}

    def _path(self, request_id):
        return self.jobs / (request_id + '.json')

    def _get(self, request_id):
        path = self._path(request_id)
        return json.loads(path.read_text()) if path.is_file() else None

    def _save(self, job, **change):
        job.update(**change, updated_at=time.time())
        write(self._path(job['request_id']), json.dumps(job, separators=(',', ':')).encode())

    def _existing(self):
        for path in self.jobs.glob('*.json'):
            if valid(REQUEST_ID, path.stem):
                yield self._get(path.stem)

    def _resume(self):
        for job in self._existing():
            if job['state'] in BUSY:
                candidate = job['candidate']
                installed = candidate and self.capabilities().get(job['target']) == candidate['fingerprint']
                if job['state'] == 'installing' and installed:
                    self._save(job, state='completed')
                elif candidate:
                    self._save(job, state='validated', reason='certificate_service_operation_interrupted')
                else:
                    self._save(job, state='failed', reason='certificate_service_operation_interrupted')

    @staticmethod
    def _awaits_public_trust(job):
        return (job['state'] == 'validated' and job['target'] in PUBLIC_TARGETS and
                bool(job['candidate'] and job['candidate'].get('root_requires_approval')))

    def _expire(self):
        cutoff = time.time() - EXPIRES
        for job in self._existing():
            request_id = job['request_id']
            if request_id in self.active:
                continue
            if self._awaits_public_trust(job):
                plan = self.public_trust.current()
                if plan is None or plan['request_id'] != request_id:
                    self.public.expire(request_id)
                    self._save(job, state='failed', candidate=None, reason=PUBLIC_TRUST_EXPIRED)
                continue
            if job['updated_at'] < cutoff:
                self._provider(job['target']).expire(request_id)
                self._path(request_id).unlink()

    def _view(self, job):
        view = {key: job[key] for key in ('state', 'candidate', 'reason')}
        if self._awaits_public_trust(job):
            if not self.public_trust.ready(job['request_id']):
                view['reason'] = PUBLIC_TRUST_PENDING
            elif view['reason'] == PUBLIC_TRUST_PENDING:
                view['reason'] = None
        return view

    def call(self, message):
        if isinstance(message, dict) and message.get('action') == 'server_address':
            with self.lock:
                self._expire()
                if message.get('operation') == 'prepare' and (
                        self.active or any(job['state'] in UNFINISHED for job in self._existing())):
                    raise ValueError('server_address_pending')
                return self.address.call(message)
        if isinstance(message, dict) and message.get('action') in ('public_trust_plan', 'ack_public_trust'):
            if not valid(DEVICE_UID, message.get('deployment_id')):
                raise ValueError('certificate_service_request_invalid')
            if message['action'] == 'public_trust_plan' and set(message) == {'action', 'deployment_id'}:
                return self.public_trust.status(message['deployment_id'])
            if (message['action'] == 'ack_public_trust' and set(message) ==
                    {'action', 'deployment_id', 'gateway_fingerprint', 'evidence'} and
                    valid(FINGERPRINT, message['gateway_fingerprint']) and isinstance(message['evidence'], dict)):
                return self.public_trust.acknowledge(message['deployment_id'], message['gateway_fingerprint'],
                                                     message['evidence'])
            raise ValueError('certificate_service_request_invalid')
        if isinstance(message, dict) and message.get('action') == 'issue_equipment':
            if (set(message) != {'action', 'csr', 'device_uid', 'purpose'}
                    or not isinstance(message['csr'], str) or not 0 < len(message['csr']) <= 16384
                    or not valid(DEVICE_UID, message['device_uid']) or message['device_uid'] == '000000000000'
                    or message['purpose'] not in EQUIPMENT_PURPOSES):
                raise ValueError('certificate_service_request_invalid')
            from .equipment_authority import issue_local
            return {'certificate': issue_local(self.mqtt.settings, message['csr'], message['device_uid'], message['purpose'])}
        if message == {'action': 'capabilities'}:
            available = self.capabilities()
            return {'available': available, 'modes': self.modes(), 'current_modes': self.current_modes(available),
                    'authorities': self.authorities(available)}
        if not isinstance(message, dict) or set(message) - OPTIONS != BASE:
            raise ValueError('certificate_service_request_invalid')
        action, target, request_id, fingerprint, deployment = (message[name] for name in
            ('action', 'target', 'request_id', 'expected_fingerprint', 'deployment_id'))
        if (action not in ACTION or target not in TARGETS or not valid(REQUEST_ID, request_id)
                or not valid(FINGERPRINT, fingerprint) or not valid(DEVICE_UID, deployment)):
            raise ValueError('certificate_service_request_invalid')
        mode, certificate, authority = (message.get(name) for name in ('mode', 'certificate', 'ca_bundle'))
        approved_root = message.get('approved_root_sha256')
        if (mode is not None and (action != 'stage' or mode not in self.modes().get(target, []))
                or any(value is not None and (action != 'upload' or not isinstance(value, str) or len(value) > 32768)
                       for value in (certificate, authority))
                or action == 'upload' and (not certificate or not authority)
                or approved_root is not None and (target not in ROOT_APPROVAL_TARGETS or action != 'validate'
                                                  or not valid(FINGERPRINT, approved_root))):
            raise ValueError('certificate_service_request_invalid')
        with self.lock:
            self._expire()
            job = self._get(request_id)
            if job and (job['target'], job['expected_fingerprint'], job['deployment_id']) != (target, fingerprint, deployment):
                raise ValueError('certificate_operation_conflict')
            if action == 'status':
                if job is None:
                    raise ValueError('certificate_service_operation_not_found')
                return self._view(job)
            if action == 'material':
                if job is None or job.get('mode') != 'organization_manual' or job['state'] not in UNFINISHED:
                    raise ValueError('certificate_service_operation_not_found')
                return {'csr': self._provider(target).material(target, request_id)}
            if action == 'stage' and job is not None:
                if mode is not None and job.get('mode') != mode:
                    raise ValueError('certificate_operation_conflict')
                return self._view(job)
            if action != 'stage':
                if job is None:
                    raise ValueError('certificate_service_operation_not_found')
                if job['state'] in BUSY or job['state'] == 'completed':
                    return self._view(job)
                required = {'upload': ('awaiting_certificate', 'staged'), 'validate': ('staged', 'validated'),
                            'install': ('validated',)}[action]
                if job['state'] not in required or action == 'upload' and job.get('mode') != 'organization_manual':
                    raise ValueError('certificate_candidate_state_invalid')
            if self.address.busy():
                raise ValueError('certificate_operation_busy')
            if self.capabilities().get(target) != fingerprint:
                raise ValueError('certificate_fingerprint_changed')
            if job is None:
                jobs = list(self._existing())
                if len(jobs) >= LIMIT:
                    raise ValueError('certificate_operation_busy')
                if any(other['state'] in UNFINISHED and self._group(other['target']) == self._group(target)
                       and other['expected_fingerprint'] == fingerprint for other in jobs):
                    raise ValueError('certificate_operation_busy')
                supported = self.modes().get(target, [])
                chosen = mode or (supported[0] if len(supported) == 1 else self._provider(target).current_mode(target))
                job = dict(request_id=request_id, target=target, expected_fingerprint=fingerprint,
                           deployment_id=deployment, candidate=None, mode=chosen)
            self._save(job, state='installing' if action == 'install' else 'requested', reason=None)
            self.active.add(request_id)
            self.executor.submit(self._run, action, job.copy(), certificate, authority, approved_root)
            return self._view(job)

    def _run(self, action, job, certificate, authority, approved_root):
        target, request_id, fingerprint = (job[name] for name in ('target', 'request_id', 'expected_fingerprint'))
        if action != 'install':
            with self.lock:
                self._save(job, state='running')
        try:
            provider = self._provider(target)
            options = {}
            if job.get('mode') is not None:
                options['mode'] = job['mode']
            if action == 'upload':
                options.update(certificate=certificate, ca_bundle=authority)
            if approved_root is not None:
                options['approved_root_sha256'] = approved_root
            if target in PUBLIC_TARGETS:
                options['deployment_id'] = job['deployment_id']
            response = provider.operate(action, target, request_id, fingerprint, **options)
            expected = {'stage': 'awaiting_certificate' if job.get('mode') == 'organization_manual' else 'staged',
                        'upload': 'staged', 'validate': 'validated', 'install': 'completed'}[action]
            candidate = response.get('candidate')
            if response.get('state') != expected or (expected != 'awaiting_certificate' and
                    (not isinstance(candidate, dict) or not valid(FINGERPRINT, candidate.get('fingerprint')))):
                raise ValueError(response.get('reason') or 'certificate_service_response_invalid')
            if action in ('validate', 'install') and job['candidate'] is not None and candidate['fingerprint'] != job['candidate']['fingerprint']:
                raise ValueError('certificate_candidate_changed')
            result = dict(state=expected, candidate=candidate, reason=None)
        except (*FILE_ERRORS, ApiError, sqlite3.Error) as error:
            code = error.detail if isinstance(error, ApiError) else str(error) if isinstance(error, ValueError) else ''
            code = code if isinstance(code, str) and re.fullmatch('[a-z][a-z0-9_]{0,95}', code) else 'certificate_service_operation_failed'
            status = {'install': 'validated', 'validate': 'staged', 'upload': 'awaiting_certificate', 'stage': 'failed'}[action]
            result = dict(state=status, reason=code)
        if result['state'] == 'completed' and self.platform == 'native':
            try:
                subprocess.run(['systemctl', 'start', 'modulinkr-certificate-inventory.service'],
                               check=False, timeout=10, capture_output=True)
            except (OSError, subprocess.SubprocessError):
                print('event=certificate_inventory.refresh_failed', flush=True)
        with self.lock:
            self._save(job, **result)
            self.active.discard(request_id)

    def automatic(self):
        with self.lock:
            self._expire()
            if self.active or self.address.busy():
                return
            pending = [job for job in self._existing() if job['state'] in UNFINISHED]
            if not any(job['target'] in PUBLIC_TARGETS for job in pending):
                self.executor.submit(self._automatic, self.public.auto_renew, 'server')
            if self.platform == 'compose' and not any(job['target'] in ('mqtt_local_server', 'consumer_mqtt', CONSUMER_ISSUER) for job in pending):
                self.executor.submit(self._automatic, self.mqtt.auto_renew, 'mqtt')
            if not any(job['target'] == EQUIPMENT_ISSUER for job in pending):
                self.executor.submit(self._automatic, self.equipment_issuer.retire_unused, 'equipment_issuer')

    @staticmethod
    def _automatic(operation, family):
        try:
            operation()
        except (*FILE_ERRORS, ApiError):
            print(f'event={family}.tls_renewal_failed', flush=True)


class CertificateRequest(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            raw = self.rfile.readline(70001)
            if len(raw) > 70000 or not raw.endswith(b'\n'):
                raise ValueError('certificate_service_request_invalid')
            reply = self.server.operations.call(json.loads(raw))
        except (OSError, ValueError, ApiError, sqlite3.Error) as error:
            code = error.detail if isinstance(error, ApiError) else str(error)
            reply = {'error': code if isinstance(code, str) and re.fullmatch('[a-z][a-z0-9_]{0,95}', code)
                     else 'certificate_service_operation_failed'}
        try:
            self.wfile.write(json.dumps(reply, separators=(',', ':')).encode() + b'\n')
        except OSError:
            pass


class CertificateSocketServer(socketserver.UnixStreamServer):
    timeout = 1


def serve(platform, *, directory, socket_path):
    os.umask(0o077)
    protected_directory(socket_path.parent, mode=0o755)
    if socket_path.is_socket():
        socket_path.unlink()
    operations = CertificateOperations(platform, directory)
    with CertificateSocketServer(str(socket_path), CertificateRequest) as server:
        server.operations = operations
        os.chown(socket_path, 0, grp.getgrnam('modulinkr-api').gr_gid)
        socket_path.chmod(0o660)
        next_check = 0
        while True:
            server.handle_request()
            operations.address.tick()
            if time.monotonic() >= next_check:
                operations.automatic()
                next_check = time.monotonic() + 12 * 3600


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--socket', dest='socket_path', type=Path, required=True)
    args = parser.parse_args()
    serve('native', directory=args.directory, socket_path=args.socket_path)
