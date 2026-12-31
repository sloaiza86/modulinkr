"""Plan y comprobaciones persistentes de confianza TLS pública del Servidor."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from threading import RLock
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization

from .errors import ApiError
from .identities import IdentityRegistry, valid_uid
from .mqtt_policy import atomic_public


REQUEST_ID = re.compile(r'[0-9a-f]{32}')
FINGERPRINT = re.compile(r'[0-9a-f]{64}')
PEM_CERTIFICATE = re.compile(rb'-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----')
PLAN_FIELDS = frozenset(('request_id', 'deployment_id', 'expected_fingerprint', 'candidate_fingerprint',
                         'next_root_fingerprint', 'old_ca', 'next_ca', 'probe_port', 'expires_at'))
ACK_FIELDS = frozenset(('request_id', 'candidate_fingerprint', 'next_root_fingerprint'))
NODE_FIELDS = frozenset(('device_uid', 'purpose', 'client_fingerprint', 'publisher_id'))
MAX_PEM_BYTES = 16384
MAX_TTL = 86400
DESTINATIONS = ('gateway_api', 'supernode_mqtt')

EVIDENCE = '''
CREATE TABLE IF NOT EXISTS public_trust_transition_evidence(
    request_id TEXT NOT NULL,
    bundle_fingerprint TEXT NOT NULL,
    candidate_fingerprint TEXT NOT NULL,
    client_fingerprint TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    staged_at REAL,
    observed_at REAL,
    PRIMARY KEY(request_id,bundle_fingerprint,candidate_fingerprint,client_fingerprint)
)
'''
ELIGIBLE = '''
SELECT c.fingerprint, c.device_uid, c.purpose, b.publisher_id
FROM certificates AS c LEFT JOIN mqtt_bindings AS b
ON b.device_uid=c.device_uid AND b.deployment_id=c.deployment_id AND b.purpose=c.purpose
WHERE c.deployment_id=? AND c.revoked_at IS NULL AND c.expires_at>?
AND ((c.purpose='gateway_api' AND c.device_uid=COALESCE(
         (SELECT r.device_uid FROM gateway_replacements r
          WHERE r.deployment_id=c.deployment_id AND r.state='activated' ORDER BY r.rowid DESC LIMIT 1),
         c.deployment_id))
     OR (c.purpose='supernode_mqtt' AND b.publisher_id BETWEEN 1 AND 254))
'''


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def canonical_ca(content):
    if not isinstance(content, str):
        raise ValueError('public_trust_ca_invalid')
    raw = content.encode()
    if not 0 < len(raw) <= MAX_PEM_BYTES or PEM_CERTIFICATE.sub(b'', raw).strip():
        raise ValueError('public_trust_ca_invalid')
    blocks = PEM_CERTIFICATE.findall(raw)
    if not blocks or len(blocks) > 8:
        raise ValueError('public_trust_ca_invalid')
    result = {}
    try:
        for block in blocks:
            certificate = x509.load_pem_x509_certificate(block)
            if not certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                raise ValueError()
            fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
            if fingerprint in result:
                raise ValueError()
            result[fingerprint] = certificate
    except (ValueError, x509.ExtensionNotFound, x509.DuplicateExtension):
        raise ValueError('public_trust_ca_invalid') from None
    pem = b''.join(certificate.public_bytes(serialization.Encoding.PEM) for certificate in result.values())
    return pem.decode(), result


def normalize_plan(plan):
    if (not isinstance(plan, dict) or plan.keys() != PLAN_FIELDS or
            not matches(REQUEST_ID, plan['request_id']) or not valid_uid(plan['deployment_id']) or
            any(not matches(FINGERPRINT, plan[key]) for key in
                ('expected_fingerprint', 'candidate_fingerprint', 'next_root_fingerprint')) or
            plan['expected_fingerprint'] == plan['candidate_fingerprint'] or
            type(plan['probe_port']) is not int or not 1024 <= plan['probe_port'] <= 65535 or
            plan['probe_port'] in (2222, 8444, 8883, 8884, 8885) or type(plan['expires_at']) is not int):
        raise ValueError('public_trust_plan_invalid')
    old_ca, old_roots = canonical_ca(plan['old_ca'])
    next_ca, next_roots = canonical_ca(plan['next_ca'])
    if old_roots.keys() & next_roots.keys() or plan['next_root_fingerprint'] not in next_roots:
        raise ValueError('public_trust_ca_invalid')
    root = next_roots[plan['next_root_fingerprint']]
    try:
        root.verify_directly_issued_by(root)
    except (ValueError, InvalidSignature, UnsupportedAlgorithm):
        raise ValueError('public_trust_ca_invalid') from None
    return dict(plan, old_ca=old_ca, next_ca=next_ca,
                bundle_fingerprint=hashlib.sha256((old_ca + next_ca).encode()).hexdigest())


class PublicTrustTransition:
    def __init__(self, settings, directory):
        self.settings = settings
        self.directory = Path(directory)
        self.plan_path = self.directory / 'active.json'
        self.lock = RLock()
        self._registry = None

    @property
    def registry(self):
        if self._registry is None:
            self._registry = IdentityRegistry(self.settings.registry_path)
        return self._registry

    def _directory_fd(self):
        descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        info = os.fstat(descriptor)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            os.close(descriptor)
            raise ValueError('public_trust_storage_invalid')
        return descriptor

    def _read(self):
        directory = self._directory_fd()
        try:
            with os.fdopen(os.open('active.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                   dir_fd=directory), 'rb') as source:
                info = os.fstat(source.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= 40000):
                    raise ValueError('public_trust_storage_invalid')
                result = json.loads(source.read(40001))
            if not isinstance(result, dict) or result.keys() != PLAN_FIELDS | {'bundle_fingerprint'}:
                raise ValueError('public_trust_storage_invalid')
            expected = normalize_plan({name: result[name] for name in PLAN_FIELDS})
            if expected != result:
                raise ValueError('public_trust_storage_invalid')
            return result
        except FileNotFoundError:
            return None
        finally:
            os.close(directory)

    def current(self):
        with self.lock:
            plan = self._read()
            return plan if plan and time.time() < plan['expires_at'] else None

    def publish(self, plan):
        candidate = normalize_plan(plan)
        now = time.time()
        if not now < candidate['expires_at'] <= now + MAX_TTL:
            raise ValueError('public_trust_plan_expiry_invalid')
        with self.lock:
            previous = self._read()
            if previous and previous['expires_at'] > now:
                if all(previous[key] == candidate[key] for key in candidate if key != 'expires_at'):
                    return previous
                raise ValueError('public_trust_transition_busy')
            if previous and previous['request_id'] == candidate['request_id']:
                raise ValueError('public_trust_transition_expired')
            with self.registry.connection() as connection:
                if not self._scope(connection, candidate['deployment_id'], now):
                    raise ValueError('certificate_service_scope_unavailable')
                connection.execute(EVIDENCE)
                connection.execute('DELETE FROM public_trust_transition_evidence WHERE expires_at<=?', (now,))
                if connection.execute('SELECT 1 FROM public_trust_transition_evidence WHERE request_id=? LIMIT 1',
                                      (candidate['request_id'],)).fetchone():
                    raise ValueError('public_trust_transition_already_closed')
            directory = self._directory_fd()
            try:
                atomic_public(self.plan_path, json.dumps(candidate, separators=(',', ':'), ensure_ascii=False).encode(),
                              mode=0o600)
                os.fsync(directory)
            finally:
                os.close(directory)
            return candidate

    @staticmethod
    def _scope(connection, deployment_id, now):
        deployments = connection.execute('''SELECT DISTINCT deployment_id FROM certificates
            WHERE purpose='gateway_api' AND revoked_at IS NULL AND expires_at>?
            LIMIT 2''', (now,)).fetchall()
        return [row[0] for row in deployments] == [deployment_id]

    @staticmethod
    def _eligible(connection, plan, now):
        return connection.execute(ELIGIBLE, (plan['deployment_id'], now)).fetchall()

    @staticmethod
    def _verified(connection, plan, eligible):
        required = {(row['device_uid'], row['purpose']) for row in eligible}
        if (plan['deployment_id'], 'gateway_api') not in required:
            return False
        proofs = connection.execute('''SELECT client_fingerprint FROM public_trust_transition_evidence
            WHERE request_id=? AND bundle_fingerprint=? AND candidate_fingerprint=?
            AND staged_at IS NOT NULL AND observed_at IS NOT NULL''',
            (plan['request_id'], plan['bundle_fingerprint'], plan['candidate_fingerprint'])).fetchall()
        proven = {entry[0] for entry in proofs}
        return required == {(row['device_uid'], row['purpose']) for row in eligible if row['fingerprint'] in proven}

    def status(self, deployment_id):
        with self.lock:
            plan = self.current()
            if plan is None or plan['deployment_id'] != deployment_id:
                return {'state': 'idle'}
            now = time.time()
            with self.registry.connection() as connection:
                if not self._scope(connection, deployment_id, now):
                    raise ValueError('certificate_service_scope_unavailable')
                rows = self._eligible(connection, plan, now)
                verified = self._verified(connection, plan, rows)
            targets = sorted({(row['device_uid'], row['publisher_id']) for row in rows if row['purpose'] == 'supernode_mqtt'})
            return dict(plan, state='verified' if verified else 'staging',
                        targets=[{'device_uid': uid, 'publisher_id': publisher} for uid, publisher in targets])

    def ready(self, request_id):
        with self.lock:
            plan = self.current()
            if plan is None or plan['request_id'] != request_id:
                return False
            now = time.time()
            with self.registry.connection() as connection:
                return (self._scope(connection, plan['deployment_id'], now) and
                        self._verified(connection, plan, self._eligible(connection, plan, now)))

    @contextmanager
    def activation(self, request_id):
        with self.registry.connection() as connection:
            with self.lock:
                # Las altas para el broker se serializan con el cambio de confianza pública.
                connection.execute('BEGIN IMMEDIATE')
                plan = self.current()
                now = time.time()
                if (plan is None or plan['request_id'] != request_id or not self._scope(connection, plan['deployment_id'], now)
                        or not self._verified(connection, plan, self._eligible(connection, plan, now))):
                    raise ValueError('certificate_service_trust_destinations_unverified')
            yield plan

    def observe(self, request_id, client_pem):
        try:
            identity = self.registry.authenticate(client_pem.decode() if isinstance(client_pem, bytes) else client_pem)
        except (ApiError, TypeError, ValueError):
            return False
        with self.lock:
            plan = self.current()
            if (plan is None or plan['request_id'] != request_id or identity.deployment_id != plan['deployment_id']
                    or identity.purpose not in (*DESTINATIONS, 'gateway_mqtt', 'gateway_probe_mqtt')):
                return False
            now = time.time()
            with self.registry.connection() as connection:
                eligible = self._eligible(connection, plan, now)
                if not self._scope(connection, plan['deployment_id'], now):
                    return False
                if (identity.purpose in DESTINATIONS and
                        not any(item['fingerprint'] == identity.fingerprint for item in eligible)):
                    return False
                self._record(connection, plan, identity.fingerprint, observed_at=now)
            return True

    @staticmethod
    def _record(connection, plan, fingerprint, *, staged_at=None, observed_at=None):
        connection.execute('''INSERT INTO public_trust_transition_evidence
            (request_id,bundle_fingerprint,candidate_fingerprint,client_fingerprint,expires_at,staged_at,observed_at)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET
            staged_at=COALESCE(public_trust_transition_evidence.staged_at,excluded.staged_at),
            observed_at=COALESCE(public_trust_transition_evidence.observed_at,excluded.observed_at)''',
            (plan['request_id'], plan['bundle_fingerprint'], plan['candidate_fingerprint'],
             fingerprint, plan['expires_at'], staged_at, observed_at))

    def acknowledge(self, deployment_id, gateway_fingerprint, evidence):
        with self.lock:
            plan = self.current()
            if (plan is None or plan['deployment_id'] != deployment_id or
                    any(plan[key] != evidence.get(key) for key in ACK_FIELDS)):
                raise ValueError('public_trust_transition_conflict')
            if evidence.keys() == ACK_FIELDS | {'bundle_fingerprint'}:
                fingerprint, purpose = gateway_fingerprint, 'gateway_api'
                if evidence['bundle_fingerprint'] != plan['bundle_fingerprint']:
                    raise ValueError('public_trust_bundle_mismatch')
                uid, publisher = deployment_id, None
            elif evidence.keys() in (ACK_FIELDS | NODE_FIELDS, ACK_FIELDS | (NODE_FIELDS - {'publisher_id'})):
                fingerprint, purpose = evidence['client_fingerprint'], evidence['purpose']
                uid, publisher = evidence['device_uid'], evidence.get('publisher_id')
                if purpose != 'supernode_mqtt' or not valid_uid(uid) or not matches(FINGERPRINT, fingerprint):
                    raise ValueError('public_trust_evidence_invalid')
                if publisher is not None and (type(publisher) is not int or not 1 <= publisher <= 254):
                    raise ValueError('public_trust_evidence_invalid')
            else:
                raise ValueError('public_trust_evidence_invalid')
            now = time.time()
            with self.registry.connection() as connection:
                eligible = self._eligible(connection, plan, now)
                if not self._scope(connection, deployment_id, now) or not any(
                        row['purpose'] == 'gateway_api' and row['fingerprint'] == gateway_fingerprint for row in eligible):
                    raise ValueError('certificate_service_scope_unavailable')
                if not any(row['fingerprint'] == fingerprint and row['purpose'] == purpose and row['device_uid'] == uid
                           and (publisher is None or row['publisher_id'] == publisher) for row in eligible):
                    raise ValueError('public_trust_evidence_invalid')
                self._record(connection, plan, fingerprint, staged_at=now)
            return {'state': 'staged', 'request_id': plan['request_id'], 'client_fingerprint': fingerprint}

    def finish(self, request_id):
        with self.lock:
            plan = self._read()
            if plan is None or plan['request_id'] != request_id:
                return
            directory = self._directory_fd()
            try:
                os.unlink('active.json', dir_fd=directory)
                os.fsync(directory)
            finally:
                os.close(directory)
