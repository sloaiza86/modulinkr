"""Conserva las autorizaciones de sustitución de nodos por despliegue."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from time import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import node_mqtt_probe
from .node_replacement_ticket import BootChallenge, Claims, Phase, P256_ORDER, sign
from .errors import ApiError
from .identities import authoritative_gateway, valid_uid
from .node_config_store import NodeConfigKey

CLOCK_LIMIT = 0xFFFFFFFF
IDENTIFIER = re.compile(r'[0-9a-f]{32}')
DIGEST = re.compile(r'[0-9a-f]{64}')
PRINCIPAL = re.compile(r'[0-9a-f]{64}')
_AUTHORITY_MISMATCH = 'node_replacement_authority_mismatch'
_SCOPED_KEY_BYTES = 60


def _derived_scalar(seed, deployment):
    purpose = b'ModuLinkr node replacement authority v1\0' + bytes.fromhex(deployment)
    counter = 0
    while True:
        candidate = hmac.new(seed, purpose + counter.to_bytes(4, 'big'), hashlib.sha256).digest()
        if 1 <= int.from_bytes(candidate, 'big') < P256_ORDER:
            return candidate
        counter += 1


def _authority_key(value):
    scalar = int.from_bytes(value, 'big')
    if not 1 <= scalar < P256_ORDER:
        raise ValueError(_AUTHORITY_MISMATCH)
    private = ec.derive_private_key(scalar, ec.SECP256R1())
    public = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return private, public


def _scope_cipher(seed, deployment, public):
    uid = bytes.fromhex(deployment)
    wrap_key = hmac.digest(seed, b'ModuLinkr node replacement scope wrapping v1\0' + uid, 'sha256')
    return AESGCM(wrap_key), b'ModuLinkr node replacement scope scalar v1\0' + uid + public


def _unseal_scalar(seed, deployment, public, wrapped):
    if type(wrapped) is not bytes or len(wrapped) != _SCOPED_KEY_BYTES:
        raise ValueError(_AUTHORITY_MISMATCH)
    cipher, associated = _scope_cipher(seed, deployment, public)
    return cipher.decrypt(wrapped[:12], wrapped[12:], associated)


class ReplacementAuthority:
    def __init__(self, registry, seed_path, *, ttl=600):
        if not 0 < ttl <= 600:
            raise ValueError('node_replacement_lifetime_invalid')
        self.registry = registry
        self.seed = NodeConfigKey(seed_path)
        self.ttl = ttl
        with registry.connection() as conn:
            conn.executescript('''
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS node_replacement_authorities(
                    deployment_id TEXT PRIMARY KEY, public_key BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS node_replacement_scoped_keys(
                    deployment_id TEXT PRIMARY KEY REFERENCES node_replacement_authorities(deployment_id),
                    wrapped_scalar BLOB NOT NULL CHECK(length(wrapped_scalar)=60));
                CREATE TABLE IF NOT EXISTS node_replacement_bindings(
                    deployment_id TEXT NOT NULL, node_id INTEGER NOT NULL,
                    device_uid TEXT NOT NULL, generation INTEGER NOT NULL,
                    PRIMARY KEY(deployment_id,node_id), UNIQUE(deployment_id,device_uid));
                CREATE TABLE IF NOT EXISTS node_replacement_tickets(
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL, node_id INTEGER NOT NULL,
                    gateway_uid TEXT NOT NULL, actor TEXT NOT NULL, previous_uid TEXT NOT NULL,
                    candidate_uid TEXT NOT NULL, config_hash TEXT NOT NULL, generation INTEGER NOT NULL,
                    issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, state TEXT NOT NULL,
                    permit BLOB NOT NULL, welcome BLOB, committed BLOB,
                    boot INTEGER, catalog BLOB, nonce BLOB,
                    PRIMARY KEY(deployment_id,operation_id));
                CREATE UNIQUE INDEX IF NOT EXISTS node_replacement_ticket_node
                    ON node_replacement_tickets(deployment_id,node_id) WHERE state='prepared';
                CREATE UNIQUE INDEX IF NOT EXISTS node_replacement_ticket_candidate
                    ON node_replacement_tickets(deployment_id,candidate_uid) WHERE state='prepared';
                CREATE TRIGGER IF NOT EXISTS node_replacement_ticket_applied_update
                    BEFORE UPDATE ON node_replacement_tickets WHEN OLD.state='applied'
                    BEGIN SELECT RAISE(ABORT,'node_replacement_applied_immutable'); END;
                CREATE TRIGGER IF NOT EXISTS node_replacement_ticket_applied_delete
                    BEFORE DELETE ON node_replacement_tickets WHEN OLD.state='applied'
                    BEGIN SELECT RAISE(ABORT,'node_replacement_applied_immutable'); END;
                CREATE TABLE IF NOT EXISTS node_replacement_relay_admissions(
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL, relay_uid TEXT NOT NULL,
                    boot INTEGER NOT NULL, catalog BLOB NOT NULL, nonce BLOB NOT NULL,
                    permit_issued_at INTEGER NOT NULL, reply BLOB NOT NULL,
                    PRIMARY KEY(deployment_id,operation_id,relay_uid));
                CREATE TABLE IF NOT EXISTS node_replacement_lora_resumes(
                    resume_id INTEGER PRIMARY KEY,
                    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL, node_id INTEGER NOT NULL,
                    boot INTEGER NOT NULL, issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
                    permit BLOB NOT NULL, catalog BLOB, nonce BLOB, welcome BLOB, committed BLOB);
                CREATE INDEX IF NOT EXISTS node_replacement_lora_resume_operation
                    ON node_replacement_lora_resumes(deployment_id,operation_id,resume_id DESC);
                CREATE INDEX IF NOT EXISTS node_replacement_lora_resume_node
                    ON node_replacement_lora_resumes(deployment_id,node_id,expires_at);
                CREATE TABLE IF NOT EXISTS node_replacement_lora_resume_relays(
                    resume_id INTEGER NOT NULL, relay_uid TEXT NOT NULL,
                    boot INTEGER NOT NULL, catalog BLOB NOT NULL, nonce BLOB NOT NULL, reply BLOB NOT NULL,
                    PRIMARY KEY(resume_id,relay_uid,nonce));
            ''')

    def _active_gateway(self, conn, gateway):
        gateway.require('device.enroll')
        if not authoritative_gateway(conn, gateway):
            raise ApiError(403, 'gateway_identity_retired')

    @staticmethod
    def _stored_authority(conn, deployment):
        return conn.execute('''SELECT
            (SELECT public_key FROM node_replacement_authorities WHERE deployment_id=?),
            (SELECT wrapped_scalar FROM node_replacement_scoped_keys WHERE deployment_id=?)''',
                            (deployment, deployment)).fetchone()

    def _local_seed(self, conn, *, allow_create=False):
        create = allow_create and conn.execute('''SELECT 1 FROM node_replacement_authorities
            UNION ALL SELECT 1 FROM node_replacement_scoped_keys LIMIT 1''').fetchone() is None
        try:
            return self.seed.read(create=create)
        except ApiError:
            raise ApiError(503, 'node_replacement_authority_unavailable') from None

    def _private_key(self, conn, deployment, *, existing=False):
        saved, wrapped = self._stored_authority(conn, deployment)
        if (wrapped is not None and saved is None) or (saved is not None and type(saved) is not bytes):
            raise ApiError(503, _AUTHORITY_MISMATCH)
        if existing and saved is None:
            raise ApiError(503, 'node_replacement_authority_unavailable')
        seed = self._local_seed(conn, allow_create=saved is None)
        try:
            scalar = (_derived_scalar(seed, deployment) if wrapped is None
                      else _unseal_scalar(seed, deployment, saved, wrapped))
            private_key, public_key = _authority_key(scalar)
        except (ValueError, InvalidTag):
            raise ApiError(503, _AUTHORITY_MISMATCH) from None
        if saved is not None and not hmac.compare_digest(saved, public_key):
            raise ApiError(503, _AUTHORITY_MISMATCH)
        if saved is None:
            conn.execute('INSERT INTO node_replacement_authorities VALUES(?,?)', (deployment, public_key))
        return private_key, public_key

    def restore_deployment_authority(self, conn, deployment: str, expected_public_key: bytes, archived_seed: bytes,
                                     archived_scoped_key: bytes | None = None) -> None:
        """Resella solo la autoridad del despliegue dentro de la transacción de recuperación."""
        if (not conn.in_transaction or not valid_uid(deployment)
                or type(expected_public_key) is not bytes or len(expected_public_key) != 65
                or expected_public_key[0] != 4 or type(archived_seed) is not bytes or len(archived_seed) != 32):
            raise ApiError(409, _AUTHORITY_MISMATCH)
        try:
            scalar = (_derived_scalar(archived_seed, deployment) if archived_scoped_key is None else
                      _unseal_scalar(archived_seed, deployment, expected_public_key, archived_scoped_key))
            _, public = _authority_key(scalar)
        except (ValueError, InvalidTag):
            raise ApiError(409, _AUTHORITY_MISMATCH) from None
        if not hmac.compare_digest(expected_public_key, public):
            raise ApiError(409, _AUTHORITY_MISMATCH)

        saved, wrapped = self._stored_authority(conn, deployment)
        if saved is not None:
            if type(saved) is not bytes or not hmac.compare_digest(saved, expected_public_key):
                raise ApiError(409, _AUTHORITY_MISMATCH)
            current, _ = self._private_key(conn, deployment, existing=True)
            if not hmac.compare_digest(current.private_numbers().private_value.to_bytes(32, 'big'), scalar):
                raise ApiError(409, _AUTHORITY_MISMATCH)
            return
        if wrapped is not None:
            raise ApiError(409, _AUTHORITY_MISMATCH)

        local_seed = self._local_seed(conn, allow_create=True)
        if hmac.compare_digest(local_seed, archived_seed):
            raise ApiError(409, _AUTHORITY_MISMATCH)
        cipher, associated = _scope_cipher(local_seed, deployment, expected_public_key)
        nonce = secrets.token_bytes(12)
        wrapped = nonce + cipher.encrypt(nonce, scalar, associated)
        conn.execute('INSERT INTO node_replacement_authorities VALUES(?,?)', (deployment, expected_public_key))
        conn.execute('INSERT INTO node_replacement_scoped_keys (deployment_id,wrapped_scalar) VALUES(?,?)',
                     (deployment, wrapped))

    def gateway_recovery_signer(self, conn, deployment):
        return self._private_key(conn, deployment, existing=True)[0]

    def public_key(self, gateway):
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            self._active_gateway(conn, gateway)
            return self._private_key(conn, gateway.deployment_id)[1]

    @staticmethod
    def _row(conn, deployment, operation_id):
        return conn.execute('''SELECT * FROM node_replacement_tickets
            WHERE deployment_id=? AND operation_id=?''', (deployment, operation_id)).fetchone()

    @staticmethod
    def _binding(conn, deployment, origin):
        return conn.execute('''SELECT device_uid,generation FROM node_replacement_bindings
            WHERE deployment_id=? AND node_id=?''', (deployment, origin)).fetchone()

    @staticmethod
    def _latest_lora_resume(conn, row):
        return conn.execute('''SELECT * FROM node_replacement_lora_resumes
            WHERE deployment_id=? AND operation_id=? ORDER BY resume_id DESC LIMIT 1''',
            (row['deployment_id'], row['operation_id'])).fetchone()

    @staticmethod
    def _require_no_pending_resume(conn, deployment, origin, now):
        lora = conn.execute('''SELECT 1 FROM node_replacement_lora_resumes r
            JOIN node_replacement_tickets t USING(deployment_id,operation_id)
            JOIN node_replacement_bindings b ON b.deployment_id=t.deployment_id AND b.node_id=t.node_id
                AND b.device_uid=t.candidate_uid AND b.generation=t.generation
            WHERE r.deployment_id=? AND r.node_id=? AND r.expires_at>? LIMIT 1''',
            (deployment, origin, now)).fetchone()
        if lora is not None or node_mqtt_probe.resume_pending(conn, deployment, origin, now):
            raise ApiError(409, 'node_replacement_resume_pending')

    def _issue(self, private_key, fields, phase, now, evidence=None):
        expiry = now + self.ttl if phase == Phase.PERMIT else min(now + self.ttl, fields['expires_at'])
        scope = Claims(phase, bytes.fromhex(fields['deployment_id']), bytes.fromhex(fields['gateway_uid']),
                       fields['node_id'], bytes.fromhex(fields['previous_uid']), bytes.fromhex(fields['candidate_uid']),
                       bytes.fromhex(fields['operation_id']), fields['generation'], now, expiry,
                       bytes.fromhex(fields['config_hash']), evidence)
        return sign(private_key, scope)

    def prepare(self, gateway, actor, origin, operation_id, previous_uid, candidate_uid, config_hash,
                observed_previous_uid, *, now):
        if (type(origin) is not int or not 1 <= origin <= 254 or not PRINCIPAL.fullmatch(actor)
                or not IDENTIFIER.fullmatch(operation_id) or not DIGEST.fullmatch(config_hash)
                or not all(valid_uid(uid) for uid in (previous_uid, candidate_uid))
                or previous_uid == candidate_uid or gateway.device_uid in (previous_uid, candidate_uid)
                or not 0 < now < CLOCK_LIMIT - self.ttl):
            raise ApiError(422, 'node_replacement_ticket_invalid')
        deployment = gateway.deployment_id
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            self._active_gateway(conn, gateway)
            self._require_no_pending_resume(conn, deployment, origin, now)
            current = self._binding(conn, deployment, origin)
            existing = self._row(conn, deployment, operation_id)
            if existing is not None:
                expected = (origin, gateway.device_uid, actor, previous_uid, candidate_uid, config_hash)
                actual = tuple(existing[key] for key in ('node_id', 'gateway_uid', 'actor', 'previous_uid',
                                                          'candidate_uid', 'config_hash'))
                if expected != actual or existing['state'] != 'prepared':
                    raise ApiError(409, 'node_replacement_ticket_conflict')
                if now < existing['expires_at']:
                    return bytes(existing['permit'])
            if (current[0] if current else observed_previous_uid) != previous_uid:
                raise ApiError(409, 'node_replacement_incumbent_changed')
            if conn.execute('''SELECT 1 FROM node_replacement_bindings
                WHERE deployment_id=? AND device_uid=?''', (deployment, candidate_uid)).fetchone():
                raise ApiError(409, 'node_replacement_candidate_assigned')
            node_mqtt_probe.retire_expired_probes(conn, deployment, origin, candidate_uid, operation_id, now=now)
            conn.execute('''UPDATE node_replacement_tickets SET state='expired' WHERE deployment_id=?
                AND (node_id=? OR candidate_uid=?) AND operation_id<>? AND state='prepared' AND expires_at<=?''',
                (deployment, origin, candidate_uid, operation_id, now))
            other = conn.execute('''SELECT 1 FROM node_replacement_tickets WHERE deployment_id=?
                AND (node_id=? OR candidate_uid=?) AND operation_id<>? AND state='prepared' ''',
                (deployment, origin, candidate_uid, operation_id)).fetchone()
            if other:
                raise ApiError(409, 'node_replacement_ticket_conflict')
            private_key, _ = self._private_key(conn, deployment)
            generation = current[1] + 1 if current else 1
            fields = dict(deployment_id=deployment, operation_id=operation_id, node_id=origin,
                          gateway_uid=gateway.device_uid, previous_uid=previous_uid, candidate_uid=candidate_uid,
                          config_hash=config_hash, generation=generation)
            permit = self._issue(private_key, fields, Phase.PERMIT, now)
            if existing is None:
                conn.execute('''INSERT INTO node_replacement_tickets(deployment_id,operation_id,node_id,
                    gateway_uid,actor,previous_uid,candidate_uid,config_hash,generation,issued_at,expires_at,state,permit)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,'prepared',?)''',
                    (deployment, operation_id, origin, gateway.device_uid, actor, previous_uid,
                     candidate_uid, config_hash, generation, now, now + self.ttl, permit))
            else:
                conn.execute('''UPDATE node_replacement_tickets SET issued_at=?,expires_at=?,permit=?,
                    boot=NULL,catalog=NULL,nonce=NULL,welcome=NULL WHERE deployment_id=? AND operation_id=?''', (now, now + self.ttl, permit, deployment, operation_id))
            return permit

    def _require_owner(self, conn, gateway, actor, operation_id):
        self._active_gateway(conn, gateway)
        row = self._row(conn, gateway.deployment_id, operation_id)
        if row is None:
            raise ApiError(404, 'node_replacement_ticket_unknown')
        if row['actor'] != actor or row['gateway_uid'] != gateway.device_uid:
            raise ApiError(403, 'node_replacement_ticket_owner_mismatch')
        return row

    def applied(self, gateway, actor, operation_id, *, now=None):
        now = int(time()) if now is None else now
        with self.registry.connection() as conn:
            conn.execute('BEGIN')
            row = self._require_owner(conn, gateway, actor, operation_id)
            original_commit = row['committed']
            state = 'expired' if row['state'] == 'prepared' and now >= row['expires_at'] else row['state']
            return dict(operation_id=row['operation_id'], node_id=row['node_id'], device_uid=row['candidate_uid'],
                        configuration_hash=row['config_hash'], generation=row['generation'], state=state,
                        is_current=self._is_current_applied(conn, row),
                        commit_digest=hashlib.sha256(original_commit).hexdigest() if original_commit else None)

    def resume(self, gateway, actor, operation_id, uid, boot, config_hash, *, now):
        if type(boot) is not int or not 0 < boot <= CLOCK_LIMIT or not 0 < now < CLOCK_LIMIT - self.ttl:
            raise ApiError(422, 'node_replacement_ticket_invalid')
        deployment = gateway.deployment_id
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = self._require_owner(conn, gateway, actor, operation_id)
            if row['state'] != 'applied' or (uid, config_hash) != (row['candidate_uid'], row['config_hash']):
                raise ApiError(409, 'node_replacement_resume_conflict')
            self._require_current_applied(conn, row)
            self._require_lora(conn, row)
            prior = self._latest_lora_resume(conn, row)
            previous_boot = prior['boot'] if prior is not None else row['boot']
            if previous_boot is None or boot < previous_boot:
                raise ApiError(409, 'node_replacement_evidence_mismatch')
            if prior is not None and prior['issued_at'] <= now < prior['expires_at'] and boot == prior['boot']:
                return bytes(prior['permit'])
            if now < (prior['expires_at'] if prior is not None else row['expires_at']):
                raise ApiError(409, 'node_replacement_resume_pending')
            if conn.execute('''SELECT 1 FROM node_replacement_tickets WHERE deployment_id=? AND node_id=?
                AND state='prepared' AND expires_at>? LIMIT 1''', (deployment, row['node_id'], now)).fetchone():
                raise ApiError(409, 'node_replacement_ticket_conflict')
            private_key, _ = self._private_key(conn, deployment)
            permit = self._issue(private_key, row, Phase.PERMIT, now)
            conn.execute('''INSERT INTO node_replacement_lora_resumes
                (deployment_id,operation_id,node_id,boot,issued_at,expires_at,permit) VALUES(?,?,?,?,?,?,?)''',
                (deployment, operation_id, row['node_id'], boot, now, now + self.ttl, permit))
            return permit

    def _lora_resume_attempt(self, conn, row, now, permit_digest):
        resume = None
        if row['state'] == 'applied':
            self._require_current_applied(conn, row)
            resume = self._latest_lora_resume(conn, row)
        if resume is not None and not resume['issued_at'] <= now < resume['expires_at']:
            raise ApiError(409, 'node_replacement_ticket_expired')
        if resume is not None or permit_digest is not None:
            permit = (resume if resume is not None else row)['permit']
            if (not isinstance(permit_digest, str) or not DIGEST.fullmatch(permit_digest)
                    or not hmac.compare_digest(permit_digest, hashlib.sha256(permit).hexdigest())):
                raise ApiError(409, 'node_replacement_evidence_mismatch')
        return resume

    @staticmethod
    def _validate_challenge(evidence):
        if (not isinstance(evidence, BootChallenge) or type(evidence.boot_id) is not int
                or not 0 < evidence.boot_id <= CLOCK_LIMIT or not isinstance(evidence.catalog_tag, bytes)
                or len(evidence.catalog_tag) != 8 or not isinstance(evidence.nonce, bytes)
                or len(evidence.nonce) != 16 or not any(evidence.nonce)):
            raise ApiError(422, 'node_replacement_evidence_invalid')

    def relay_admission(self, gateway, actor, operation_id, relay_uid, evidence, observed_binding, *, now,
                        permit_digest=None):
        self._validate_challenge(evidence)
        deployment = gateway.deployment_id
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = self._require_owner(conn, gateway, actor, operation_id)
            if not valid_uid(relay_uid) or relay_uid in (gateway.device_uid, row['previous_uid'], row['candidate_uid']):
                raise ApiError(422, 'node_replacement_relay_invalid')
            resume = self._lora_resume_attempt(conn, row, now, permit_digest)
            if resume is None and (row['state'] != 'prepared' or not row['issued_at'] <= now < row['expires_at']):
                raise ApiError(409, 'node_replacement_ticket_expired')
            observed_origin, observed_uid = observed_binding
            current = self._binding(conn, deployment, row['node_id'])
            incumbent = tuple(current) if current is not None else (observed_uid, 0)
            expected = (row['candidate_uid'], row['generation']) if resume is not None else (
                row['previous_uid'], row['generation'] - 1)
            if observed_origin != row['node_id'] or incumbent != expected:
                raise ApiError(409, 'node_replacement_incumbent_changed')
            if resume is not None:
                self._require_lora(conn, row)
                return self._resume_relay(conn, row, resume, relay_uid, evidence, now)
            existing = conn.execute('''SELECT boot,catalog,nonce,permit_issued_at,reply
                FROM node_replacement_relay_admissions WHERE deployment_id=? AND operation_id=? AND relay_uid=?''',
                (deployment, operation_id, relay_uid)).fetchone()
            claim = (evidence.boot_id, evidence.catalog_tag, evidence.nonce, row['issued_at'])
            if existing is not None and tuple(existing[:4]) == claim:
                return bytes(existing['reply'])
            private_key, _ = self._private_key(conn, deployment)
            reply = self._issue(private_key, row, Phase.RELAY_ADMISSION, now, evidence)
            conn.execute('''INSERT INTO node_replacement_relay_admissions VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(deployment_id,operation_id,relay_uid) DO UPDATE SET boot=excluded.boot,
                    catalog=excluded.catalog,nonce=excluded.nonce,permit_issued_at=excluded.permit_issued_at,
                    reply=excluded.reply''', (deployment, operation_id, relay_uid, *claim, reply))
            return reply

    def _resume_relay(self, conn, row, resume, relay_uid, evidence, now):
        deployment, operation_id = row['deployment_id'], row['operation_id']
        claim = (evidence.boot_id, evidence.catalog_tag, evidence.nonce)
        used = conn.execute('''SELECT a.resume_id,a.boot,a.catalog,a.reply
            FROM node_replacement_lora_resume_relays a JOIN node_replacement_lora_resumes r USING(resume_id)
            WHERE r.deployment_id=? AND r.operation_id=? AND a.relay_uid=? AND a.nonce=? LIMIT 1''',
            (deployment, operation_id, relay_uid, evidence.nonce)).fetchone()
        if used is not None:
            if tuple(used[:3]) != (resume['resume_id'], *claim[:2]):
                raise ApiError(409, 'node_replacement_evidence_mismatch')
            return bytes(used['reply'])
        if conn.execute('''SELECT 1 FROM node_replacement_relay_admissions
            WHERE deployment_id=? AND operation_id=? AND relay_uid=? AND nonce=?''',
            (deployment, operation_id, relay_uid, evidence.nonce)).fetchone():
            raise ApiError(409, 'node_replacement_evidence_mismatch')
        private_key, _ = self._private_key(conn, deployment)
        scope = dict(row, expires_at=resume['expires_at'])
        reply = self._issue(private_key, scope, Phase.RELAY_ADMISSION, now, evidence)
        conn.execute('INSERT INTO node_replacement_lora_resume_relays VALUES(?,?,?,?,?,?)',
                     (resume['resume_id'], relay_uid, *claim, reply))
        return reply

    def _require_attempt(self, conn, gateway, actor, operation_id, evidence, now, permit_digest):
        row = self._require_owner(conn, gateway, actor, operation_id)
        self._validate_challenge(evidence)
        self._require_lora(conn, row)
        resume = self._lora_resume_attempt(conn, row, now, permit_digest)
        attempt = resume if resume is not None else row
        if ((attempt['boot'] is not None and attempt['boot'] != evidence.boot_id)
                or (attempt['nonce'] is not None and (attempt['catalog'], attempt['nonce']) !=
                    (evidence.catalog_tag, evidence.nonce))):
            raise ApiError(409, 'node_replacement_evidence_mismatch')
        if resume is not None and (row['nonce'] == evidence.nonce or conn.execute('''
            SELECT 1 FROM node_replacement_lora_resumes WHERE deployment_id=? AND operation_id=?
                AND resume_id<>? AND nonce=? LIMIT 1''',
            (row['deployment_id'], operation_id, resume['resume_id'], evidence.nonce)).fetchone()):
            raise ApiError(409, 'node_replacement_evidence_mismatch')
        return row, resume

    @staticmethod
    def _require_lora(conn, row):
        if (node_mqtt_probe.current_binding(conn, row['deployment_id'], row['node_id'])
                or (row['welcome'] and row['welcome'][1] == Phase.MQTT_PREPARE)):
            raise ApiError(409, 'node_mqtt_replacement_authorization_required')

    def welcome(self, gateway, actor, operation_id, evidence, *, now, permit_digest=None):
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row, resume = self._require_attempt(conn, gateway, actor, operation_id, evidence, now, permit_digest)
            if resume is not None:
                if resume['welcome'] is not None:
                    return bytes(resume['welcome'])
                private_key, _ = self._private_key(conn, gateway.deployment_id)
                scope = dict(row, expires_at=resume['expires_at'])
                reply = self._issue(private_key, scope, Phase.WELCOME, now, evidence)
                conn.execute('''UPDATE node_replacement_lora_resumes SET catalog=?,nonce=?,welcome=?
                    WHERE resume_id=?''', (evidence.catalog_tag, evidence.nonce, reply, resume['resume_id']))
                return reply
            if row['state'] != 'prepared' or not row['issued_at'] <= now < row['expires_at']:
                raise ApiError(409, 'node_replacement_ticket_expired')
            if row['welcome'] is not None:
                return bytes(row['welcome'])
            private_key, _ = self._private_key(conn, gateway.deployment_id)
            reply = self._issue(private_key, row, Phase.WELCOME, now, evidence)
            conn.execute('''UPDATE node_replacement_tickets SET boot=?,catalog=?,nonce=?,welcome=?
                WHERE deployment_id=? AND operation_id=?''', (evidence.boot_id, evidence.catalog_tag, evidence.nonce,
                        reply, gateway.deployment_id, operation_id))
            return reply

    def commit(self, gateway, actor, operation_id, evidence, witnessed_digest, *, now, permit_digest=None):
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row, resume = self._require_attempt(conn, gateway, actor, operation_id, evidence, now, permit_digest)
            attempt = resume if resume is not None else row
            if attempt['welcome'] is None or witnessed_digest != row['config_hash']:
                raise ApiError(409, 'node_replacement_evidence_mismatch')
            if resume is not None:
                if resume['committed'] is not None:
                    return bytes(resume['committed'])
                private_key, _ = self._private_key(conn, gateway.deployment_id)
                scope = dict(row, expires_at=resume['expires_at'])
                reply = self._issue(private_key, scope, Phase.COMMIT, now, evidence)
                conn.execute('UPDATE node_replacement_lora_resumes SET committed=? WHERE resume_id=?',
                             (reply, resume['resume_id']))
                return reply
            if row['state'] == 'applied':
                return self._applied_reply(conn, row)
            return self._commit_binding(conn, row, evidence, now)

    def prepare_mqtt_cutover(self, gateway, actor, operation, request_id, uid, config_hash, boot, *, now):
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = self._require_owner(conn, gateway, actor, operation)
            evidence, _ = node_mqtt_probe.cutover_evidence(conn, row, request_id, uid, config_hash, boot, now=now)
            proof = row['welcome']
            if (not proof or proof[1] != Phase.MQTT_PREPARE
                    or (row['boot'], row['catalog'], row['nonce']) != (boot, evidence.catalog_tag, evidence.nonce)):
                if row['state'] == 'applied':
                    raise ApiError(409, 'node_mqtt_cutover_unprepared')
                private_key, _ = self._private_key(conn, gateway.deployment_id)
                proof = self._issue(private_key, row, Phase.MQTT_PREPARE, now, evidence)
                conn.execute('''UPDATE node_replacement_tickets SET boot=?,catalog=?,nonce=?,welcome=?
                    WHERE deployment_id=? AND operation_id=?''',
                    (boot, evidence.catalog_tag, evidence.nonce, proof, gateway.deployment_id, operation))
            return proof, node_mqtt_probe.arm_cutover(conn, row, proof, now=now)

    def commit_mqtt(self, gateway, actor, operation, request_id, uid, config_hash, boot, *, now):
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = self._require_owner(conn, gateway, actor, operation)
            evidence, activated_at = node_mqtt_probe.cutover_evidence(conn, row, request_id, uid, config_hash, boot, now=now)
            if not row['issued_at'] <= now < row['expires_at']:
                raise ApiError(409, 'node_replacement_ticket_expired')
            proof = row['welcome']
            if (not proof or proof[1] != Phase.MQTT_PREPARE
                    or (row['boot'], row['catalog'], row['nonce']) != (boot, evidence.catalog_tag, evidence.nonce)):
                raise ApiError(409, 'node_mqtt_cutover_unprepared')
            if row['state'] == 'applied':
                holder = node_mqtt_probe.current_binding(conn, gateway.deployment_id, row['node_id'])
                if activated_at is None or holder is None or holder[0] != uid:
                    raise ApiError(409, 'mqtt_binding_conflict')
                return self._applied_reply(conn, row), activated_at
            node_mqtt_probe.activate(conn, row, proof, boot, now=now)
            return self._commit_binding(conn, row, evidence, now), now

    def _applied_reply(self, conn, row):
        self._require_current_applied(conn, row)
        return bytes(row['committed'])

    def _is_current_applied(self, conn, row):
        current = self._binding(conn, row['deployment_id'], row['node_id'])
        return row['state'] == 'applied' and current is not None and tuple(current) == (row['candidate_uid'], row['generation'])

    def _require_current_applied(self, conn, row):
        if not self._is_current_applied(conn, row):
            raise ApiError(409, 'node_replacement_incumbent_changed')

    def _commit_binding(self, conn, row, evidence, now):
        if row['state'] != 'prepared' or not row['issued_at'] <= now < row['expires_at']:
            raise ApiError(409, 'node_replacement_ticket_expired')
        deployment = row['deployment_id']
        current = self._binding(conn, deployment, row['node_id'])
        if current is not None and tuple(current) != (row['previous_uid'], row['generation'] - 1):
            raise ApiError(409, 'node_replacement_incumbent_changed')
        private_key, _ = self._private_key(conn, deployment)
        commit = self._issue(private_key, row, Phase.COMMIT, now, evidence)
        conn.execute('''INSERT INTO node_replacement_bindings VALUES(?,?,?,?)
            ON CONFLICT(deployment_id,node_id) DO UPDATE SET
                device_uid=excluded.device_uid,generation=excluded.generation''',
            (deployment, row['node_id'], row['candidate_uid'], row['generation']))
        conn.execute('''UPDATE node_replacement_tickets SET state='applied',committed=?
            WHERE deployment_id=? AND operation_id=?''', (commit, deployment, row['operation_id']))
        return commit
