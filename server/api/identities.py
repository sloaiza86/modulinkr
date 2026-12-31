"""Autorización persistente independiente de los atributos solicitados en una CSR."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .certificate_policy import signing_in_progress
from .errors import ApiError
from . import node_mqtt_probe

UID_PATTERN = re.compile(r'[0-9a-f]{12}')
ADDRESS_ASSIGNMENT_TTL_SECONDS = 1800
PERMISSIONS = {
    'gateway_api': frozenset(('data.read', 'quarantine.delete', 'device.enroll', 'device.renew', 'identity.renew', 'mqtt.manage')),
    'gateway_mqtt': frozenset(),
    'gateway_probe_mqtt': frozenset(),
    'supernode_mqtt': frozenset(),
    'consumer_mqtt': frozenset(),
}


def valid_uid(value):
    return isinstance(value, str) and UID_PATTERN.fullmatch(value) is not None and value != '000000000000'


def latest_gateway_replacement(conn, deployment_id):
    return conn.execute('''SELECT operation_id,device_uid FROM gateway_replacements
        WHERE deployment_id=? AND state='activated' ORDER BY rowid DESC LIMIT 1''', (deployment_id,)).fetchone()


def replacement_gateway_uid(conn, deployment_id):
    row = latest_gateway_replacement(conn, deployment_id)
    return row[1] if row else None


def gateway_uid_for_deployment(conn, deployment_id):
    return replacement_gateway_uid(conn, deployment_id) or deployment_id


def authoritative_gateway(conn, gateway):
    return (gateway.purpose == 'gateway_api'
            and gateway.device_uid == gateway_uid_for_deployment(conn, gateway.deployment_id))


def enrollment_authorizer(conn, deployment_id, fingerprint):
    row = conn.execute('''SELECT device_uid FROM certificates WHERE fingerprint=? AND deployment_id=?
                          AND purpose='gateway_api' AND revoked_at IS NULL AND expires_at>?''',
                       (fingerprint, deployment_id, time.time())).fetchone()
    current_gateway = replacement_gateway_uid(conn, deployment_id)
    if row is None or (current_gateway is not None and row[0] != current_gateway):
        raise ApiError(403, 'gateway_identity_retired')
    return row[0]


@dataclass(frozen=True)
class Principal:
    fingerprint: str
    device_uid: str
    deployment_id: str
    purpose: str

    def require(self, permission):
        if permission not in PERMISSIONS.get(self.purpose, ()):
            raise ApiError(403, 'permission_denied')


class IdentityRegistry:
    def __init__(self, filename):
        self.filename = str(filename)
        path = Path(filename)
        if path.is_symlink():
            raise ValueError('registry_symlink_rejected')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connection() as conn:
            conn.executescript('''
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS certificates(
                    fingerprint TEXT PRIMARY KEY, serial TEXT NOT NULL UNIQUE,
                    device_uid TEXT NOT NULL, deployment_id TEXT NOT NULL,
                    purpose TEXT NOT NULL, certificate TEXT NOT NULL,
                    expires_at REAL NOT NULL, revoked_at REAL);
                CREATE INDEX IF NOT EXISTS current_device_certificates
                    ON certificates(deployment_id,device_uid,purpose,expires_at) WHERE revoked_at IS NULL;
                CREATE TABLE IF NOT EXISTS gateway_replacements(
                    operation_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL,
                    previous_device_uid TEXT NOT NULL, device_uid TEXT NOT NULL,
                    api_csr_hash TEXT NOT NULL, mqtt_csr_hash TEXT NOT NULL, challenge TEXT NOT NULL,
                    expires_at INTEGER NOT NULL, activated_at REAL,
                    api_certificate TEXT, mqtt_certificate TEXT,
                    state TEXT NOT NULL DEFAULT 'prepared' CHECK(state IN ('prepared','activated','expired')));
                CREATE UNIQUE INDEX IF NOT EXISTS gateway_replacement_deployment
                    ON gateway_replacements(deployment_id) WHERE state='prepared';
                CREATE UNIQUE INDEX IF NOT EXISTS gateway_replacement_equipment
                    ON gateway_replacements(device_uid) WHERE state='prepared';
                CREATE INDEX IF NOT EXISTS gateway_replacement_active
                    ON gateway_replacements(deployment_id) WHERE state='activated';
                CREATE TABLE IF NOT EXISTS deletion_plans(
                    token_hash TEXT PRIMARY KEY, actor TEXT NOT NULL,
                    deployment_id TEXT NOT NULL, scope TEXT NOT NULL,
                    ids TEXT NOT NULL, expires_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS enrollments(
                    request_id TEXT PRIMARY KEY, actor TEXT NOT NULL,
                    gateway_uid TEXT NOT NULL, device_uid TEXT NOT NULL,
                    deployment_id TEXT NOT NULL, purpose TEXT NOT NULL,
                    csr_hash TEXT NOT NULL, certificate TEXT, signing_at REAL,
                    created_at REAL NOT NULL, expires_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS mqtt_bindings(
                    device_uid TEXT NOT NULL, purpose TEXT NOT NULL,
                    deployment_id TEXT NOT NULL, publisher_id INTEGER NOT NULL,
                    PRIMARY KEY(device_uid,purpose),
                    UNIQUE(deployment_id,publisher_id,purpose));
                CREATE TABLE IF NOT EXISTS mqtt_supernode_renewals(
                    request_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, gateway_uid TEXT NOT NULL,
                    device_uid TEXT NOT NULL, previous_fingerprint TEXT NOT NULL,
                    candidate_fingerprint TEXT UNIQUE, observed_at REAL);
                CREATE TABLE IF NOT EXISTS mqtt_supernode_replacements(
                    request_id TEXT PRIMARY KEY, resolution_id INTEGER NOT NULL,
                    deployment_id TEXT NOT NULL, publisher_id INTEGER NOT NULL,
                    previous_device_uid TEXT NOT NULL, device_uid TEXT NOT NULL,
                    activated_at REAL);
                CREATE INDEX IF NOT EXISTS mqtt_supernode_replacement_publisher
                    ON mqtt_supernode_replacements(deployment_id,publisher_id);
                CREATE TABLE IF NOT EXISTS mqtt_delegations(
                    deployment_id TEXT NOT NULL, supernode_uid TEXT NOT NULL,
                    owner_uid TEXT NOT NULL, owner_id INTEGER NOT NULL,
                    PRIMARY KEY(deployment_id,supernode_uid,owner_id));
                CREATE TABLE IF NOT EXISTS mqtt_retained_sources(
                    username TEXT PRIMARY KEY, deployment_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mqtt_address_assignments(
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL,
                    gateway_uid TEXT NOT NULL, device_uid TEXT NOT NULL,
                    previous_origin INTEGER NOT NULL, node_id INTEGER NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('prepared','confirmed','cancelled','expired')),
                    expires_at INTEGER NOT NULL,
                    PRIMARY KEY(deployment_id,operation_id));
                CREATE UNIQUE INDEX IF NOT EXISTS mqtt_address_candidate
                    ON mqtt_address_assignments(deployment_id,node_id) WHERE state='prepared';
                CREATE UNIQUE INDEX IF NOT EXISTS mqtt_address_device
                    ON mqtt_address_assignments(deployment_id,device_uid) WHERE state='prepared';
                CREATE TABLE IF NOT EXISTS gateway_recovery_lineage_bases(
                    deployment_id TEXT PRIMARY KEY NOT NULL, anchor_operation_id TEXT NOT NULL,
                    predecessor_roots TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gateway_recovery_enrollments(
                    device_uid TEXT PRIMARY KEY NOT NULL, deployment_id TEXT NOT NULL,
                    node_id INTEGER NOT NULL CHECK(node_id BETWEEN 1 AND 254),
                    public_key BLOB NOT NULL UNIQUE CHECK(length(public_key)=65),
                    boot_id INTEGER NOT NULL CHECK(boot_id BETWEEN 1 AND 4294967295),
                    first_generation INTEGER NOT NULL CHECK(first_generation BETWEEN 0 AND 4294967295));
                CREATE TABLE IF NOT EXISTS gateway_recovery_transitions(
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL,
                    operator TEXT NOT NULL, radio_key_digest BLOB NOT NULL CHECK(length(radio_key_digest)=32),
                    PRIMARY KEY(deployment_id,operation_id));
                CREATE TABLE IF NOT EXISTS gateway_recovery_operators(
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL, operator TEXT NOT NULL,
                    authorized_until INTEGER CHECK(authorized_until BETWEEN 1 AND 4294967295),
                    PRIMARY KEY(deployment_id,operation_id));
                CREATE TABLE IF NOT EXISTS gateway_recovery_radio_generations(
                    deployment_id TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation BETWEEN 1 AND 4294967295),
                    radio_key_digest BLOB NOT NULL CHECK(length(radio_key_digest)=32),
                    PRIMARY KEY(deployment_id,generation));
                CREATE TABLE IF NOT EXISTS gateway_recovery_issues(
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL,
                    node_id INTEGER NOT NULL CHECK(node_id BETWEEN 1 AND 254), device_uid TEXT NOT NULL,
                    boot_id INTEGER NOT NULL CHECK(boot_id BETWEEN 1 AND 4294967295), issued_at REAL NOT NULL,
                    PRIMARY KEY(deployment_id,operation_id,node_id,device_uid,boot_id));
                CREATE TABLE IF NOT EXISTS gateway_radio_session_reservations(
                    deployment_id TEXT NOT NULL, device_uid TEXT NOT NULL, request_id TEXT NOT NULL,
                    installation_id TEXT NOT NULL,
                    mode TEXT NOT NULL CHECK(mode IN ('continue','restore')),
                    minimum_boot INTEGER NOT NULL CHECK(minimum_boot BETWEEN 1 AND 4294967295),
                    first_boot INTEGER NOT NULL CHECK(first_boot > minimum_boot),
                    last_boot INTEGER NOT NULL CHECK(last_boot BETWEEN first_boot AND 4294967295),
                    PRIMARY KEY(deployment_id,device_uid,request_id));
                CREATE UNIQUE INDEX IF NOT EXISTS gateway_radio_session_reservations_limit
                    ON gateway_radio_session_reservations(deployment_id,device_uid,last_boot DESC);
            ''' + node_mqtt_probe.SCHEMA)
            if not any(row['name'] == 'first_generation' for row in conn.execute('PRAGMA table_info(gateway_recovery_enrollments)')):
                conn.execute('''ALTER TABLE gateway_recovery_enrollments ADD COLUMN first_generation INTEGER
                    CHECK(first_generation BETWEEN 0 AND 4294967295)''')
            if not any(row['name'] == 'authorized_until' for row in conn.execute('PRAGMA table_info(gateway_recovery_operators)')):
                conn.execute('''ALTER TABLE gateway_recovery_operators ADD COLUMN authorized_until INTEGER
                    CHECK(authorized_until BETWEEN 1 AND 4294967295)''')
        path.chmod(0o600)

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.filename, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def register(self, pem, device_uid, deployment_id, purpose, *, renewal_request=None, gateway_fingerprint=None,
                 replacement_request=None, provisional_mqtt_probe=None):
        if not valid_uid(device_uid) or not valid_uid(deployment_id) or purpose not in PERMISSIONS:
            raise ValueError('certificate_registration_invalid')
        cert = x509.load_pem_x509_certificate(pem.encode())
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        expected = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, purpose.replace('_', '-') + '-' + device_uid)])
        if constraints.ca or set(usage) != {ExtendedKeyUsageOID.CLIENT_AUTH} or cert.subject != expected:
            raise ValueError('client_certificate_required')
        fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        values = (fingerprint, str(cert.serial_number), device_uid, deployment_id, purpose, pem,
                  cert.not_valid_after_utc.timestamp())
        with self.connection() as conn:
            gateway_purpose = purpose in ('gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt')
            if gateway_fingerprint or gateway_purpose or purpose == 'supernode_mqtt':
                conn.execute('BEGIN IMMEDIATE')
            # El equipo que inició la solicitud puede haberse retirado durante la firma.
            authorizer = enrollment_authorizer(conn, deployment_id, gateway_fingerprint) if gateway_fingerprint is not None else None
            if gateway_purpose:
                self._require_gateway_registration(conn, deployment_id, device_uid)
            if purpose == 'supernode_mqtt':
                self._require_unrevoked_key(conn, cert, device_uid, purpose)
            if replacement_request:
                self._activate_supernode_replacement(conn, replacement_request, authorizer, deployment_id,
                                                    device_uid, purpose, pem)
            # Una credencial retirada nunca se reactiva mediante un reintento de alta.
            conn.execute('INSERT INTO certificates VALUES(?,?,?,?,?,?,?,NULL) ON CONFLICT(fingerprint) DO NOTHING', values)
            row = conn.execute('SELECT * FROM certificates WHERE fingerprint=?', (fingerprint,)).fetchone()
            if any(row[key] != value for key, value in zip(('device_uid', 'deployment_id', 'purpose'), values[2:5])):
                raise ValueError('certificate_registration_conflict')
            if row['revoked_at'] is not None:
                raise ApiError(403, 'certificate_revoked')
            if provisional_mqtt_probe:
                node_mqtt_probe.register_certificate(conn, provisional_mqtt_probe, authorizer, deployment_id, device_uid,
                                                    purpose, fingerprint, pem, now=int(time.time()))
            if renewal_request:
                linked = conn.execute('''UPDATE mqtt_supernode_renewals SET candidate_fingerprint=?
                    WHERE request_id=? AND device_uid=? AND deployment_id=? AND previous_fingerprint<>?
                    AND (candidate_fingerprint IS NULL OR candidate_fingerprint=?)''',
                    (fingerprint, renewal_request, device_uid, deployment_id, fingerprint, fingerprint)).rowcount
                if linked != 1:
                    raise ApiError(409, 'mqtt_renewal_request_conflict')
                conn.execute('UPDATE enrollments SET certificate=?,signing_at=NULL WHERE request_id=?',
                             (pem, renewal_request))
        return fingerprint

    def authenticate(self, pem):
        try:
            if not 1 <= len(pem) <= 16384:
                raise ValueError()
            cert = x509.load_pem_x509_certificate(pem.encode())
            now = time.time()
            if not cert.not_valid_before_utc.timestamp() <= now < cert.not_valid_after_utc.timestamp():
                raise ValueError()
            usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
            if ExtendedKeyUsageOID.CLIENT_AUTH not in usage:
                raise ValueError()
            fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        except (ValueError, x509.ExtensionNotFound):
            raise ApiError(401, 'client_certificate_invalid') from None
        with self.connection() as conn:
            row = conn.execute('SELECT * FROM certificates WHERE fingerprint=? AND revoked_at IS NULL AND expires_at>?',
                               (fingerprint, now)).fetchone()
            if row is not None and row['purpose'] == 'gateway_api':
                current = replacement_gateway_uid(conn, row['deployment_id'])
                if current is not None and current != row['device_uid']:
                    row = None
        if row is None:
            raise ApiError(403, 'client_certificate_not_authorized')
        return Principal(fingerprint, row['device_uid'], row['deployment_id'], row['purpose'])

    @staticmethod
    def _require_gateway_registration(conn, deployment_id, device_uid):
        active = replacement_gateway_uid(conn, deployment_id)
        if active is not None and active != device_uid:
            raise ApiError(403, 'gateway_identity_retired')
        if conn.execute('''SELECT 1 FROM gateway_replacements WHERE device_uid=?
                AND previous_device_uid<>device_uid AND state='prepared' AND expires_at>? LIMIT 1''',
                        (device_uid, time.time())).fetchone():
            raise ApiError(409, 'gateway_replacement_pending')

    def revoke(self, fingerprint):
        with self.connection() as conn:
            return conn.execute('UPDATE certificates SET revoked_at=? WHERE fingerprint=? AND revoked_at IS NULL',
                                (time.time(), fingerprint)).rowcount

    def revoke_identity(self, device_uid, purpose, *, deployment_id=None):
        if not valid_uid(device_uid) or purpose not in PERMISSIONS:
            raise ValueError('certificate_identity_invalid')
        with self.connection() as conn:
            predicate = 'device_uid=? AND purpose=? AND revoked_at IS NULL'
            scope = (device_uid, purpose)
            if deployment_id is not None:
                if not valid_uid(deployment_id):
                    raise ValueError('certificate_identity_invalid')
                predicate += ' AND deployment_id=?'
                scope += (deployment_id,)
            return conn.execute(f'UPDATE certificates SET revoked_at=? WHERE {predicate}',
                                (time.time(), *scope)).rowcount

    def remember_retained_source(self, username, deployment_id):
        if (not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.@-]{1,128}', username) or
                not valid_uid(deployment_id) or any(username.startswith(p.replace('_', '-') + '-') for p in PERMISSIONS)):
            raise ValueError('mqtt_retained_source_invalid')
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            previous = conn.execute('SELECT deployment_id FROM mqtt_retained_sources WHERE username=?', (username,)).fetchone()
            if previous and previous['deployment_id'] != deployment_id:
                raise ValueError('mqtt_retained_source_conflict')
            conn.execute('INSERT INTO mqtt_retained_sources VALUES(?,?) ON CONFLICT(username) DO NOTHING', (username, deployment_id))

    @staticmethod
    def _expire_address_assignments(conn, now):
        conn.execute("UPDATE mqtt_address_assignments SET state='expired' WHERE state='prepared' AND expires_at<=?", (now,))

    @staticmethod
    def _supersede_address_assignments(conn, deployment, device_uid, node_id):
        # Una asignación posterior retira el derecho a confirmar la anterior, aunque después se cancele.
        conn.execute("UPDATE mqtt_address_assignments SET state='cancelled' WHERE deployment_id=? "
                     "AND state='expired' AND (device_uid=? OR node_id=?)", (deployment, device_uid, node_id))

    def bind_mqtt(self, device_uid, deployment_id, purpose, publisher_id):
        if (not valid_uid(device_uid) or not valid_uid(deployment_id) or
                purpose not in ('gateway_mqtt', 'gateway_probe_mqtt', 'consumer_mqtt', 'supernode_mqtt') or
                type(publisher_id) is not int or
                not (purpose == 'supernode_mqtt' and 1 <= publisher_id <= 254 or
                     purpose == 'gateway_mqtt' and publisher_id == 255 or
                     purpose in ('consumer_mqtt', 'gateway_probe_mqtt') and publisher_id == 0)):
            raise ApiError(400, 'mqtt_binding_invalid')
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if purpose in ('gateway_mqtt', 'gateway_probe_mqtt'):
                self._require_gateway_registration(conn, deployment_id, device_uid)
            previous = conn.execute('SELECT deployment_id,publisher_id FROM mqtt_bindings WHERE device_uid=? AND purpose=?',
                                    (device_uid, purpose)).fetchone()
            if previous:
                if (previous['deployment_id'], previous['publisher_id']) != (deployment_id, publisher_id):
                    raise ApiError(409, 'mqtt_binding_conflict')
                return
            if purpose == 'supernode_mqtt':
                if node_mqtt_probe.reserved_candidate(conn, device_uid):
                    raise ApiError(409, 'mqtt_candidate_reserved')
                self._expire_address_assignments(conn, time.time())
                if conn.execute("SELECT 1 FROM mqtt_address_assignments WHERE deployment_id=? AND node_id=? AND state='prepared'",
                                (deployment_id, publisher_id)).fetchone():
                    raise ApiError(409, 'mqtt_binding_conflict')
            try:
                conn.execute('INSERT INTO mqtt_bindings VALUES(?,?,?,?)',
                             (device_uid, purpose, deployment_id, publisher_id))
            except sqlite3.IntegrityError:
                raise ApiError(409, 'mqtt_binding_conflict') from None
            if purpose == 'supernode_mqtt':
                self._supersede_address_assignments(conn, deployment_id, device_uid, publisher_id)

    def supernode_replacement(self, gateway, request_id, device_uid, publisher_id, previous_device_uid, resolution_id):
        scope = gateway.deployment_id, publisher_id
        with self.connection() as conn:
            saved = conn.execute('SELECT 1 FROM mqtt_supernode_replacements WHERE request_id=?', (request_id,)).fetchone()
            current = self._supernode_publisher(conn, *scope)
            if saved is not None or current == previous_device_uid:
                return publisher_id, previous_device_uid, resolution_id
            previous = conn.execute("SELECT 1 FROM mqtt_bindings WHERE device_uid=? AND purpose='supernode_mqtt'",
                                    (previous_device_uid,)).fetchone()
            if current is None and previous is None:
                return None
            if current == device_uid and conn.execute('''SELECT 1 FROM mqtt_supernode_replacements
                     WHERE deployment_id=? AND publisher_id=? AND resolution_id=? AND previous_device_uid=?
                         AND device_uid=? AND activated_at IS NOT NULL''',
                    (*scope, resolution_id, previous_device_uid, device_uid)).fetchone():
                return None
        raise ApiError(409, 'mqtt_binding_conflict')

    @staticmethod
    def _supernode_publisher(conn, deployment_id, publisher_id):
        row = conn.execute('''SELECT device_uid FROM mqtt_bindings WHERE deployment_id=? AND publisher_id=?
                              AND purpose='supernode_mqtt' ''', (deployment_id, publisher_id)).fetchone()
        return row[0] if row else None

    def _require_supernode_transfer(self, conn, deployment_id, publisher_id, previous_uid, device_uid):
        if (self._supernode_publisher(conn, deployment_id, publisher_id) != previous_uid or
                conn.execute("SELECT 1 FROM mqtt_bindings WHERE device_uid=? AND purpose='supernode_mqtt'",
                             (device_uid,)).fetchone()):
            raise ApiError(409, 'mqtt_binding_conflict')

    def _reserve_supernode_replacement(self, conn, request_id, gateway, device_uid, replacement, now, new):
        existing = conn.execute('SELECT * FROM mqtt_supernode_replacements WHERE request_id=?',
                                (request_id,)).fetchone()
        if replacement is None:
            if existing is not None:
                raise ApiError(409, 'enrollment_request_conflict')
            return
        enrollment_authorizer(conn, gateway.deployment_id, gateway.fingerprint)
        publisher_id, previous_uid, resolution_id = replacement
        scope = gateway.deployment_id, publisher_id
        expected = (*scope, previous_uid, device_uid, resolution_id)
        if existing is not None:
            actual = tuple(existing[key] for key in ('deployment_id', 'publisher_id', 'previous_device_uid',
                                                      'device_uid', 'resolution_id'))
            if actual != expected:
                raise ApiError(409, 'enrollment_request_conflict')
            if existing['activated_at'] is not None:
                if self._supernode_publisher(conn, *scope) != device_uid:
                    raise ApiError(409, 'mqtt_binding_conflict')
                return
        elif not new:
            raise ApiError(409, 'enrollment_request_conflict')
        self._require_supernode_transfer(conn, *scope, previous_uid, device_uid)
        if conn.execute('''SELECT 1 FROM mqtt_supernode_replacements r JOIN enrollments e USING(request_id)
                            WHERE r.activated_at IS NULL AND e.expires_at>? AND r.request_id<>?
                              AND ((r.deployment_id=? AND r.publisher_id=?) OR r.device_uid=?)''',
                        (now, request_id, *scope, device_uid)).fetchone():
            raise ApiError(409, 'enrollment_in_progress')
        if existing is None:
            conn.execute('''INSERT INTO mqtt_supernode_replacements
                            (request_id,deployment_id,publisher_id,previous_device_uid,device_uid,resolution_id)
                            VALUES(?,?,?,?,?,?)''', (request_id, *expected))

    def _activate_supernode_replacement(self, conn, request_id, authorizer, deployment_id, device_uid,
                                        purpose, certificate):
        now = time.time()
        row = conn.execute('''SELECT r.*, e.expires_at, e.signing_at, e.gateway_uid FROM mqtt_supernode_replacements r
                              JOIN enrollments e USING(request_id) WHERE request_id=?''', (request_id,)).fetchone()
        if (purpose != 'supernode_mqtt' or row is None or row['signing_at'] is None or row['expires_at'] <= now or
                row['activated_at'] is not None or (row['deployment_id'], row['device_uid']) != (deployment_id, device_uid)):
            raise ApiError(409, 'enrollment_request_conflict')
        if row['gateway_uid'] != authorizer:
            raise ApiError(403, 'gateway_identity_retired')
        previous_uid, publisher_id = row['previous_device_uid'], row['publisher_id']
        self._require_supernode_transfer(conn, deployment_id, publisher_id, previous_uid, device_uid)
        conn.execute("UPDATE mqtt_bindings SET device_uid=? WHERE deployment_id=? AND publisher_id=? AND purpose='supernode_mqtt'",
                     (device_uid, deployment_id, publisher_id))
        conn.execute("UPDATE certificates SET revoked_at=? WHERE deployment_id=? AND device_uid=? AND purpose='supernode_mqtt' AND revoked_at IS NULL",
                     (now, deployment_id, previous_uid))
        conn.execute('DELETE FROM mqtt_delegations WHERE deployment_id=? AND (supernode_uid=? OR owner_uid=?)',
                     (deployment_id, previous_uid, previous_uid))
        conn.execute('''UPDATE mqtt_address_assignments SET state='cancelled' WHERE deployment_id=? AND device_uid=?
                        AND state IN ('prepared','expired')''', (deployment_id, previous_uid))
        conn.execute('UPDATE mqtt_supernode_replacements SET activated_at=? WHERE request_id=?', (now, request_id))
        conn.execute('UPDATE enrollments SET certificate=?,signing_at=NULL WHERE request_id=?', (certificate, request_id))

    def assign_mqtt_address(self, gateway, operation_id, device_uid, previous_origin, node_id, desired_state):
        if (not valid_uid(device_uid) or not isinstance(operation_id, str) or
                re.fullmatch(r'[0-9a-f]{32}', operation_id) is None or
                any(type(origin) is not int or not 1 <= origin <= 254 for origin in (previous_origin, node_id)) or
                previous_origin == node_id or desired_state not in ('prepared', 'confirmed', 'cancelled')):
            raise ApiError(400, 'address_assignment_invalid')

        deployment = gateway.deployment_id
        expected = gateway.device_uid, device_uid, previous_origin, node_id
        key = deployment, operation_id
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            now = time.time()
            self._expire_address_assignments(conn, now)
            row = conn.execute('SELECT * FROM mqtt_address_assignments WHERE deployment_id=? AND operation_id=?', key).fetchone()
            if row and tuple(row[col] for col in ('gateway_uid', 'device_uid', 'previous_origin', 'node_id')) != expected:
                raise ApiError(409, 'address_assignment_conflict')
            state = row['state'] if row else None
            if state in ('confirmed', 'cancelled') or (row and desired_state == 'prepared'):
                if state == 'prepared':
                    self._require_address_identity(conn, deployment, device_uid, previous_origin, now)
                return state, row['expires_at']
            if not row and desired_state != 'prepared':
                raise ApiError(409, 'address_assignment_not_prepared')
            if desired_state == 'cancelled':
                conn.execute("UPDATE mqtt_address_assignments SET state='cancelled' WHERE deployment_id=? AND operation_id=?", key)
                return desired_state, row['expires_at']

            self._require_address_identity(conn, deployment, device_uid, previous_origin, now)
            owner = conn.execute("SELECT 1 FROM mqtt_bindings WHERE deployment_id=? AND publisher_id=? AND purpose='supernode_mqtt'",
                                 (deployment, node_id)).fetchone()
            delegated = conn.execute('SELECT 1 FROM mqtt_delegations WHERE deployment_id=? AND owner_id=? AND (owner_uid<>? OR ?)',
                                     (deployment, node_id, device_uid, state == 'expired')).fetchone()
            if state == 'expired':
                successor = conn.execute("SELECT 1 FROM mqtt_address_assignments WHERE deployment_id=? AND operation_id<>? "
                    "AND state='prepared' AND (device_uid=? OR node_id=?) LIMIT 1",
                    (deployment, operation_id, device_uid, node_id)).fetchone()
                if owner or delegated or successor:
                    conn.execute("UPDATE mqtt_address_assignments SET state='cancelled' WHERE deployment_id=? AND operation_id=?", key)
                    return 'cancelled', row['expires_at']
            if owner or delegated:
                raise ApiError(409, 'mqtt_binding_conflict')
            if desired_state == 'prepared':
                expires_at = int(now) + ADDRESS_ASSIGNMENT_TTL_SECONDS
                try:
                    conn.execute('INSERT INTO mqtt_address_assignments VALUES(?,?,?,?,?,?,?,?)',
                                 (*key, *expected, desired_state, expires_at))
                except sqlite3.IntegrityError:
                    raise ApiError(409, 'address_assignment_conflict') from None
                self._supersede_address_assignments(conn, deployment, device_uid, node_id)
                return desired_state, expires_at

            conn.execute("UPDATE mqtt_bindings SET publisher_id=? WHERE deployment_id=? AND device_uid=? AND purpose='supernode_mqtt'",
                         (node_id, deployment, device_uid))
            conn.execute('DELETE FROM mqtt_delegations WHERE deployment_id=? AND (supernode_uid=? OR owner_uid=?)',
                         (deployment, device_uid, device_uid))
            conn.execute("UPDATE mqtt_address_assignments SET state='confirmed' WHERE deployment_id=? AND operation_id=?", key)
            return desired_state, row['expires_at']

    @staticmethod
    def _require_address_identity(conn, deployment, device_uid, publisher_id, now):
        scope = deployment, device_uid
        if not conn.execute("SELECT 1 FROM mqtt_bindings WHERE deployment_id=? AND device_uid=? AND publisher_id=? AND purpose='supernode_mqtt'",
                            (*scope, publisher_id)).fetchone():
            raise ApiError(403, 'mqtt_binding_required')
        if not conn.execute("SELECT 1 FROM certificates WHERE deployment_id=? AND device_uid=? AND purpose='supernode_mqtt' AND revoked_at IS NULL AND expires_at>?",
                            (*scope, now)).fetchone():
            raise ApiError(403, 'mqtt_identity_required')

    def require_mqtt_binding(self, device_uid, deployment_id, publisher_id):
        with self.connection() as conn:
            row = conn.execute('SELECT 1 FROM mqtt_bindings WHERE device_uid=? AND deployment_id=? AND publisher_id=? AND purpose=?',
                               (device_uid, deployment_id, publisher_id, 'supernode_mqtt')).fetchone()
        if row is None:
            raise ApiError(403, 'mqtt_binding_required')

    def require_renewal_key(self, csr, device_uid, deployment_id, purpose, *, fingerprint=None):
        encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        expected = csr.public_key().public_bytes(encoding, form)
        with self.connection() as conn:
            rows = conn.execute('SELECT certificate FROM certificates WHERE device_uid=? AND deployment_id=? AND purpose=? '
                                'AND revoked_at IS NULL AND expires_at>? AND (? IS NULL OR fingerprint=?)',
                                (device_uid, deployment_id, purpose, time.time(), fingerprint, fingerprint)).fetchall()
        for row in rows:
            cert = x509.load_pem_x509_certificate(row['certificate'].encode())
            if cert.public_key().public_bytes(encoding, form) == expected:
                return
        raise ApiError(403, 'mqtt_renewal_identity_required')

    def confirm_supernode_renewal(self, gateway, identifier, uid, publisher, fingerprint):
        now = time.time()
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            changed = conn.execute('''UPDATE mqtt_supernode_renewals SET observed_at=COALESCE(observed_at,?)
                WHERE request_id=? AND gateway_uid=? AND deployment_id=? AND device_uid=? AND candidate_fingerprint=?
                    AND EXISTS (SELECT 1 FROM mqtt_bindings WHERE deployment_id=? AND device_uid=?
                        AND publisher_id=? AND purpose='supernode_mqtt')
                    AND EXISTS (SELECT 1 FROM certificates WHERE fingerprint=? AND deployment_id=?
                        AND device_uid=? AND purpose='supernode_mqtt' AND revoked_at IS NULL AND expires_at>?)''',
                (now, identifier, gateway.device_uid, gateway.deployment_id, uid, fingerprint, gateway.deployment_id,
                 uid, publisher, fingerprint, gateway.deployment_id, uid, now)).rowcount
            if changed != 1:
                raise ApiError(409, 'mqtt_renewal_confirmation_invalid')

    def require_unrevoked_key(self, csr, device_uid, purpose):
        with self.connection() as conn:
            self._require_unrevoked_key(conn, csr, device_uid, purpose)

    @staticmethod
    def _require_unrevoked_key(conn, identity, device_uid, purpose):
        encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        expected = identity.public_key().public_bytes(encoding, form)
        rows = conn.execute('SELECT certificate FROM certificates WHERE device_uid=? AND purpose=? AND revoked_at IS NOT NULL',
                            (device_uid, purpose)).fetchall()
        if any(x509.load_pem_x509_certificate(row['certificate'].encode()).public_key().public_bytes(encoding,form) == expected for row in rows):
            raise ApiError(403,'mqtt_identity_revoked')

    def delegate_catalog(self, deployment_id, supernode_uid, publisher_id, owner_uid, owner_id):
        if not valid_uid(owner_uid) or type(owner_id) is not int or not 1 <= owner_id <= 254 or owner_id == publisher_id:
            raise ApiError(400, 'mqtt_delegation_invalid')
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute("SELECT 1 FROM mqtt_bindings WHERE deployment_id=? AND device_uid=? AND publisher_id=? AND purpose='supernode_mqtt'",
                                (deployment_id, supernode_uid, publisher_id)).fetchone():
                raise ApiError(403, 'mqtt_binding_required')
            self._expire_address_assignments(conn, time.time())
            if conn.execute("SELECT 1 FROM mqtt_address_assignments WHERE deployment_id=? AND node_id=? AND device_uid<>? AND state='prepared'",
                            (deployment_id, owner_id, owner_uid)).fetchone():
                raise ApiError(409, 'mqtt_binding_conflict')
            conn.execute('INSERT INTO mqtt_delegations VALUES(?,?,?,?) '
                         'ON CONFLICT(deployment_id,supernode_uid,owner_id) DO UPDATE SET owner_uid=excluded.owner_uid',
                         (deployment_id, supernode_uid, owner_uid, owner_id))
            conn.execute("UPDATE mqtt_address_assignments SET state='cancelled' WHERE deployment_id=? "
                         "AND node_id=? AND state='expired'", (deployment_id, owner_id))

    def prepare_deletion(self, actor, deployment_id, scope, ids):
        now = time.time()
        token = secrets.token_urlsafe(32)
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('DELETE FROM deletion_plans WHERE expires_at<=?', (now,))
            if conn.execute('SELECT count(*) FROM deletion_plans').fetchone()[0] >= 8:
                raise ApiError(429, 'too_many_deletion_plans')
            conn.execute('INSERT INTO deletion_plans VALUES(?,?,?,?,?,?)',
                         (hashlib.sha256(token.encode()).hexdigest(), actor, deployment_id, scope, json.dumps(ids), now + 300))
        return token

    def consume_deletion(self, token, actor, deployment_id):
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            digest = hashlib.sha256(token.encode()).hexdigest()
            row = conn.execute('SELECT * FROM deletion_plans WHERE token_hash=?', (digest,)).fetchone()
            if row is None or row['actor'] != actor or row['deployment_id'] != deployment_id or row['expires_at'] <= time.time():
                raise ApiError(409, 'deletion_plan_expired_or_used')
            conn.execute('DELETE FROM deletion_plans WHERE token_hash=?', (digest,))
        return {'scope': row['scope'], 'ids': json.loads(row['ids'])}

    def begin_enrollment(self, request_id, actor, gateway, device_uid, csr_hash, purpose='supernode_mqtt', *,
                         restart_expired=False, previous_fingerprint=None, replacement=None):
        now = time.time()
        if purpose not in PERMISSIONS:
            raise ValueError('certificate_purpose_invalid')
        expected = (actor, gateway.device_uid, device_uid, gateway.deployment_id, purpose, csr_hash)
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM enrollments WHERE request_id=?', (request_id,)).fetchone()
            new = row is None
            if new:
                recent = conn.execute('SELECT count(*) FROM enrollments WHERE device_uid=? AND purpose=? AND created_at>?',
                                      (device_uid, purpose, now - 60)).fetchone()[0]
                if recent >= 4:
                    raise ApiError(429, 'enrollment_rate_limited')
                conn.execute('INSERT INTO enrollments VALUES(?,?,?,?,?,?,?,NULL,NULL,?,?)',
                             (request_id, *expected, now, now + 600))
                row = conn.execute('SELECT * FROM enrollments WHERE request_id=?', (request_id,)).fetchone()
            actual = tuple(row[key] for key in ('actor', 'gateway_uid', 'device_uid', 'deployment_id', 'purpose', 'csr_hash'))
            if actual != expected:
                raise ApiError(409, 'enrollment_request_conflict')
            if purpose == 'supernode_mqtt':
                self._reserve_supernode_replacement(conn, request_id, gateway, device_uid, replacement, now, new)
            if previous_fingerprint:
                conn.execute('''INSERT INTO mqtt_supernode_renewals
                    (request_id,deployment_id,gateway_uid,device_uid,previous_fingerprint) VALUES(?,?,?,?,?)
                    ON CONFLICT(request_id) DO NOTHING''',
                    (request_id, gateway.deployment_id, gateway.device_uid, device_uid, previous_fingerprint))
            if row['certificate'] is not None:
                return row['certificate']
            if row['expires_at'] <= now:
                if not restart_expired:
                    raise ApiError(409, 'enrollment_expired')
                # El mismo actor autenticado puede reintentar una firma que nunca terminó.
                conn.execute('UPDATE enrollments SET expires_at=?,signing_at=NULL WHERE request_id=?', (now+600,request_id))
            if signing_in_progress(row['signing_at'], now):
                raise ApiError(409, 'enrollment_in_progress')
            conn.execute('UPDATE enrollments SET signing_at=? WHERE request_id=?', (now, request_id))
        return None

    def release_enrollment(self, request_id):
        with self.connection() as conn:
            conn.execute('UPDATE enrollments SET signing_at=NULL WHERE request_id=? AND certificate IS NULL', (request_id,))

    def complete_enrollment(self, request_id, certificate):
        with self.connection() as conn:
            conn.execute('UPDATE enrollments SET certificate=?,signing_at=NULL WHERE request_id=?', (certificate, request_id))
