"""Cola de recuperación LoRa separada de las identidades y rutas operativas."""

from contextlib import closing, contextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
from sqlite_contention import gateway_connect, transaction
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import gateway_recovery_exchange as exchange
import identity
from backup_radio_profile import LoRaProfile, _private_read, _private_write, radio_profile_commitment
from node_config_outbox import OutboxError, _load_key


INVITE_INTERVAL = 28
INVITE_PREVIOUS_ONLY = 'previous_only'
INVITE_OPERATIONAL = 'operational'
PAIR_GAP = 3
RETRY_INTERVAL = 20
CHALLENGE_HOLD = 30
OBSERVATION_RETRY = 10
OBSERVATION_REPLACE = 120
JOBS = 'gateway_recovery_radio_jobs'
CHALLENGES = 'gateway_recovery_radio_challenges'
RESTORES = 'gateway_recovery_radio_restores'
RADIO_RECOVERY_MEMBER = 'gateway/radio-recovery.json'
RADIO_RECOVERY_KEYS_MEMBER = 'gateway/radio-recovery.keys'
_BACKUP_INVALID = 'gateway_recovery_backup_invalid'
_PROFILE_DIGEST = re.compile(r'[0-9a-f]{64}\Z')


@dataclass(frozen=True)
class RadioRecoveryBackup:
    invitation: exchange.Invitation
    authority: bytes
    wire: bytes
    previous_key: bytes | None = field(default=None, repr=False)
    radio_key: bytes | None = field(default=None, repr=False)


def _historic_invitation(wire, authority):
    if type(wire) is not bytes or len(wire) != exchange.INVITATION_BYTES:
        raise ValueError(_BACKUP_INVALID)
    issued = exchange.INVITATION.unpack_from(wire)[-2]
    try:
        return exchange.verify_invitation(wire, authority, now=issued)
    except ValueError:
        raise ValueError(_BACKUP_INVALID) from None


def _backup_metadata(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError(_BACKUP_INVALID)
    return result


def _backup_hex(value, size):
    if not isinstance(value, str) or len(value) != size * 2:
        raise ValueError(_BACKUP_INVALID)
    decoded = bytes.fromhex(value)
    if decoded.hex() != value:
        raise ValueError(_BACKUP_INVALID)
    return decoded


def _valid_pair(previous, radio):
    return (type(previous) is bytes and len(previous) == 16 and any(previous)
            and type(radio) is bytes and len(radio) == 16 and any(radio)
            and not hmac.compare_digest(previous, radio))


def _valid_current_key(pair, current_key):
    return type(current_key) is bytes and len(current_key) == 16 and any(current_key) and any(
        hmac.compare_digest(current_key, candidate) for candidate in pair)


def load_radio_recovery_backup(stage):
    stage = Path(stage)
    metadata = stage / RADIO_RECOVERY_MEMBER
    keys = stage / RADIO_RECOVERY_KEYS_MEMBER
    present, has_keys = os.path.lexists(metadata), os.path.lexists(keys)
    if not present and not has_keys:
        return None
    if not present or metadata.parent.is_symlink():
        raise ValueError(_BACKUP_INVALID)
    try:
        entry = json.loads(_private_read(metadata, 512), object_pairs_hook=_backup_metadata)
        if (type(entry) is not dict or entry.keys() != {'version', 'invitation', 'authority'}
                or type(entry['version']) is not int or entry['version'] != 1):
            raise ValueError(_BACKUP_INVALID)
        wire = _backup_hex(entry['invitation'], exchange.INVITATION_BYTES)
        authority = _backup_hex(entry['authority'], 65)
        invitation = _historic_invitation(wire, authority)
        if not has_keys:
            return RadioRecoveryBackup(invitation, authority, wire)
        secret = _private_read(keys, 32)
        if not _valid_pair(secret[:16], secret[16:]):
            raise ValueError(_BACKUP_INVALID)
        return RadioRecoveryBackup(invitation, authority, wire, secret[:16], secret[16:])
    except (OSError, ValueError, RecursionError):
        raise ValueError(_BACKUP_INVALID) from None


@dataclass(frozen=True)
class Job:
    invitation: exchange.Invitation
    invitation_bytes: bytes
    authority: bytes
    old_key: bytes = field(repr=False)
    radio_key: bytes = field(repr=False)
    next_invite: int
    invite_transport: str


@dataclass(frozen=True)
class SigningRequest:
    invitation: exchange.Invitation
    challenge: exchange.Challenge
    radio_key: bytes = field(repr=False)


@dataclass(frozen=True)
class Observation:
    operation_id: str
    node_id: int
    device_uid: str
    boot_id: int
    ts: int
    seq: int


@dataclass(frozen=True)
class SampleReceipt:
    sample: Observation
    gateway: str
    generation: int
    challenge_boot: int
    nonce: bytes = field(repr=False)
    challenged: int
    received: int
    key_digest: bytes = field(repr=False)


@dataclass(frozen=True)
class RestoreIntent:
    job_id: str
    operation_id: str
    deployment: str
    gateway: str
    previous_gateway: str
    started: bool = False
    resume_only: bool = False
    expected_generation: int | None = None
    profile_sha256: str | None = None


@dataclass(frozen=True)
class Transmission:
    operation: str
    phase: exchange.Phase
    body: bytes
    key: bytes = field(repr=False)
    request: exchange.Challenge | None = None
    invite_due: int | None = None


class RadioRecovery:
    def __init__(self, database, *, clock=time.time):
        self.database = Path(database)
        self.clock = clock
        self.key_path = self.database.parent / 'gateway-radio-recovery' / 'local.key'

    @contextmanager
    def _connection(self, conn=None, *, write=False, readonly=False):
        try:
            if conn is None:
                path = self.database.absolute().as_uri() + '?mode=ro' if readonly else self.database
                with closing(gateway_connect(path, timeout=2, uri=readonly)) as owned, owned:
                    owned.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                    yield owned
            elif write:
                conn.execute('BEGIN IMMEDIATE')
                with conn:
                    yield conn
            else:
                yield conn
        except sqlite3.Error:
            raise ValueError('gateway_recovery_storage_unavailable') from None

    @staticmethod
    def _create(conn):
        conn.execute(f'''CREATE TABLE IF NOT EXISTS {JOBS}(
            id INTEGER PRIMARY KEY CHECK(id=1), deployment TEXT NOT NULL, gateway TEXT NOT NULL,
            operation TEXT NOT NULL, generation INTEGER NOT NULL, authority BLOB NOT NULL,
            invitation BLOB NOT NULL, expires INTEGER NOT NULL, keys BLOB NOT NULL, next_invite INTEGER NOT NULL,
            radio_key_digest BLOB NOT NULL, switched INTEGER NOT NULL DEFAULT 0 CHECK(switched IN (0,1)),
            invite_transport TEXT NOT NULL DEFAULT 'previous_only'
                CHECK(invite_transport IN ('previous_only','previous','operational')))''')
        conn.execute(f'''CREATE TABLE IF NOT EXISTS {CHALLENGES}(
            node_id INTEGER PRIMARY KEY, device_uid TEXT NOT NULL, boot INTEGER NOT NULL,
            previous_gateway TEXT NOT NULL, previous_generation INTEGER NOT NULL, nonce BLOB NOT NULL,
            hop INTEGER NOT NULL, hop_uid TEXT NOT NULL, hop_boot INTEGER NOT NULL,
            challenged INTEGER NOT NULL, due INTEGER NOT NULL, ticket BLOB, envelope BLOB,
            phase INTEGER, dispatched INTEGER NOT NULL DEFAULT 0, observed_boot INTEGER,
            observed_ts INTEGER, observed_seq INTEGER, observed_at INTEGER, observation_due INTEGER,
            confirmed INTEGER NOT NULL DEFAULT 0 CHECK(confirmed IN (0,1)))''')

    @staticmethod
    def _ensure_invite_transport(conn):
        if not any(row[1] == 'invite_transport' for row in conn.execute(f'PRAGMA table_info({JOBS})')):
            conn.execute(f'''ALTER TABLE {JOBS} ADD COLUMN invite_transport TEXT NOT NULL DEFAULT 'previous_only'
                CHECK(invite_transport IN ('previous_only','previous','operational'))''')

    @staticmethod
    def _present(conn):
        return conn.execute('SELECT 1 FROM sqlite_schema WHERE type=\'table\' AND name=?', (JOBS,)).fetchone() is not None

    def remember_restore(self, intent):
        if (not exchange.valid_operation(intent.job_id) or not exchange.valid_operation(intent.operation_id)
                or not all(identity.valid_uid(uid) for uid in (intent.deployment, intent.gateway, intent.previous_gateway))
                or intent.gateway == intent.previous_gateway
                or type(intent.started) is not bool or type(intent.resume_only) is not bool
                or not self._valid_restore_profile(intent.expected_generation, intent.profile_sha256)):
            raise ValueError('gateway_recovery_request_invalid')
        with self._connection(write=True) as conn:
            conn.execute(f'''CREATE TABLE IF NOT EXISTS {RESTORES}(
                id INTEGER PRIMARY KEY CHECK(id=1), job_id TEXT NOT NULL, operation TEXT NOT NULL,
                deployment TEXT NOT NULL, gateway TEXT NOT NULL, previous_gateway TEXT NOT NULL,
                started INTEGER NOT NULL DEFAULT 0 CHECK(started IN (0,1)),
                resume_only INTEGER NOT NULL DEFAULT 0 CHECK(resume_only IN (0,1)),
                expected_generation INTEGER, profile_sha256 TEXT)''')
            self._ensure_restore_profile_columns(conn)
            existing = self._restore(conn)
            started, resume_only = intent.started, intent.resume_only
            if existing is not None and (existing.operation_id, existing.deployment, existing.gateway,
                                         existing.previous_gateway) == (intent.operation_id, intent.deployment,
                                                                        intent.gateway, intent.previous_gateway):
                if existing.expected_generation is not None and (existing.expected_generation, existing.profile_sha256) != (
                        intent.expected_generation, intent.profile_sha256):
                    raise ValueError('gateway_recovery_profile_invalid')
                started = started or existing.started
                resume_only = resume_only or existing.resume_only
            conn.execute(f'''INSERT OR REPLACE INTO {RESTORES}
                (id,job_id,operation,deployment,gateway,previous_gateway,started,resume_only,expected_generation,profile_sha256)
                VALUES(1,?,?,?,?,?,?,?,?,?)''',
                         (intent.job_id, intent.operation_id, intent.deployment, intent.gateway, intent.previous_gateway,
                          started, resume_only, intent.expected_generation, intent.profile_sha256))

    @staticmethod
    def _ensure_restore_profile_columns(conn):
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info({RESTORES})')}
        for name, kind in (('resume_only', 'INTEGER NOT NULL DEFAULT 0 CHECK(resume_only IN (0,1))'),
                           ('expected_generation', 'INTEGER'), ('profile_sha256', 'TEXT')):
            if name not in columns:
                conn.execute(f'ALTER TABLE {RESTORES} ADD COLUMN {name} {kind}')

    @staticmethod
    def _valid_restore_profile(generation, digest):
        return (generation is None and digest is None or
                type(generation) is int and 1 <= generation <= 0xFFFFFFFF
                and isinstance(digest, str) and _PROFILE_DIGEST.fullmatch(digest) is not None and digest != '0' * 64)

    @staticmethod
    def _restore(conn):
        if conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (RESTORES,)).fetchone() is None:
            return None
        with closing(conn.cursor()) as cursor:
            cursor.row_factory = sqlite3.Row
            row = cursor.execute(f'SELECT * FROM {RESTORES} WHERE id=1').fetchone()
        if row is None:
            return None
        fields = row.keys()
        generation = row['expected_generation'] if 'expected_generation' in fields else None
        digest = row['profile_sha256'] if 'profile_sha256' in fields else None
        if not RadioRecovery._valid_restore_profile(generation, digest):
            raise ValueError('gateway_recovery_storage_unavailable')
        return RestoreIntent(row['job_id'], row['operation'], row['deployment'], row['gateway'], row['previous_gateway'],
                             started=bool(row['started']), resume_only='resume_only' in fields and bool(row['resume_only']),
                             expected_generation=generation, profile_sha256=digest)

    def restore_intent(self):
        if not self.database.is_file():
            return None
        with self._connection() as conn:
            return self._restore(conn)

    def mark_restore_started(self, intent):
        with self._connection(write=True) as conn:
            self._ensure_restore_profile_columns(conn)
            conn.execute(f'UPDATE {RESTORES} SET started=1 WHERE job_id=? AND operation=? AND deployment=? AND gateway=?'
                         ' AND previous_gateway=? AND expected_generation IS ? AND profile_sha256 IS ?',
                         (intent.job_id, intent.operation_id, intent.deployment, intent.gateway, intent.previous_gateway,
                          intent.expected_generation, intent.profile_sha256))

    def invitation_active(self, gateway, operation, key):
        with self._connection() as conn:
            if not self._present(conn):
                return False
            row = conn.execute(f'''SELECT radio_key_digest FROM {JOBS}
                WHERE gateway=? AND operation=? AND expires>?''', (gateway, operation, int(self.clock()))).fetchone()
            return row is not None and hmac.compare_digest(row[0], hashlib.sha256(key).digest())

    def _key_cipher(self, create=False):
        try:
            return AESGCM(_load_key(self.key_path, create=create))
        except (ValueError, OutboxError):
            raise ValueError('gateway_recovery_storage_unavailable') from None

    @staticmethod
    def _context(deployment, gateway, generation):
        return (b'ModuLinkr gateway recovery local keys v1\0' + bytes.fromhex(deployment)
                + bytes.fromhex(gateway) + generation.to_bytes(4, 'little'))

    def _job(self, conn, gateway):
        if not self._present(conn):
            return None
        now = int(self.clock())
        with closing(conn.cursor()) as cursor:
            cursor.row_factory = sqlite3.Row
            row = cursor.execute(f'SELECT * FROM {JOBS} WHERE id=1 AND gateway=? AND expires>?',
                                 (gateway, now)).fetchone()
        if row is None:
            return None
        deployment, generation, authority, blob = (row['deployment'], row['generation'], row['authority'], row['invitation'])
        invitation = exchange.verify_invitation(blob, authority, now=now)
        if (invitation.deployment, invitation.gateway, invitation.generation, invitation.operation) != (
                deployment, gateway, generation, row['operation']):
            raise ValueError('gateway_recovery_invitation_invalid')
        keys = self._unseal(deployment, gateway, generation, row['keys'])
        transport = row['invite_transport'] if 'invite_transport' in row.keys() else INVITE_PREVIOUS_ONLY
        return Job(invitation, blob, authority, keys[:16], keys[16:], row['next_invite'], transport)

    def _unseal(self, deployment, gateway, generation, sealed):
        if type(sealed) is not bytes or len(sealed) != 60:
            raise ValueError('gateway_recovery_storage_unavailable')
        try:
            return self._key_cipher().decrypt(sealed[:12], sealed[12:], self._context(deployment, gateway, generation))
        except InvalidTag:
            raise ValueError('gateway_recovery_storage_unavailable') from None

    def _seal(self, invitation, keys):
        nonce = os.urandom(12)
        scope = self._context(invitation.deployment, invitation.gateway, invitation.generation)
        return nonce + self._key_cipher(create=True).encrypt(nonce, keys, scope)

    def _backup_from_row(self, row):
        deployment, gateway, generation, authority, operation, sealed, wire, digest = row
        invitation = _historic_invitation(wire, authority)
        if (invitation.deployment, invitation.gateway, invitation.generation, invitation.operation) != (
                deployment, gateway, generation, operation):
            raise ValueError(_BACKUP_INVALID)
        secret = self._unseal(deployment, gateway, generation, sealed)
        previous, radio = secret[:16], secret[16:]
        if (not _valid_pair(previous, radio) or type(digest) is not bytes
                or not hmac.compare_digest(digest, hashlib.sha256(radio).digest())):
            raise ValueError(_BACKUP_INVALID)
        return RadioRecoveryBackup(invitation, authority, wire, previous, radio)

    def capture_backup(self, stage, *, deployment, gateway, current_key, include_keys):
        if type(include_keys) is not bool:
            raise ValueError(_BACKUP_INVALID)
        if not self.database.is_file():
            return {}
        with self._connection() as conn:
            if not self._present(conn):
                return {}
            row = conn.execute(f'''SELECT deployment,gateway,generation,authority,operation,keys,invitation,radio_key_digest
                FROM {JOBS} WHERE id=1 AND deployment=? AND gateway=?''', (deployment, gateway)).fetchone()
            if row is None:
                return {}
            backup = self._backup_from_row(row)
        if not _valid_current_key((backup.previous_key, backup.radio_key), current_key):
            raise ValueError(_BACKUP_INVALID)
        stage = Path(stage)
        metadata = stage / RADIO_RECOVERY_MEMBER
        _private_write(metadata, json.dumps({'version': 1, 'invitation': backup.wire.hex(),
                                             'authority': backup.authority.hex()}, separators=(',', ':')).encode())
        members = {RADIO_RECOVERY_MEMBER: metadata}
        if include_keys:
            target = stage / RADIO_RECOVERY_KEYS_MEMBER
            _private_write(target, backup.previous_key + backup.radio_key)
            members[RADIO_RECOVERY_KEYS_MEMBER] = target
        return members

    def restore_backup(self, context, *, deployment, gateway, current_key):
        if context is None:
            return
        invitation = _historic_invitation(context.wire, context.authority)
        if invitation != context.invitation or (invitation.deployment, invitation.gateway) != (deployment, gateway):
            raise ValueError(_BACKUP_INVALID)
        has_keys = context.previous_key is not None or context.radio_key is not None
        pair = context.previous_key, context.radio_key
        if has_keys and (not _valid_pair(*pair) or not _valid_current_key(pair, current_key)):
            raise ValueError(_BACKUP_INVALID)
        if not self.database.is_file() and not has_keys:
            return
        with self._connection(write=True) as conn:
            if self._present(conn):
                row = conn.execute(f'''SELECT deployment,gateway,generation,authority,operation,keys,invitation,radio_key_digest
                    FROM {JOBS} WHERE id=1''').fetchone()
                if row is not None:
                    existing = self._backup_from_row(row)
                    old = existing.invitation
                    current = existing.previous_key, existing.radio_key
                    if ((old.deployment, old.gateway, old.previous_gateway, old.operation, old.generation) != (
                            deployment, gateway, invitation.previous_gateway, invitation.operation, invitation.generation)
                            or not hmac.compare_digest(existing.authority, context.authority)
                            or not _valid_current_key(current, current_key)
                            or has_keys and not hmac.compare_digest(b''.join(current), b''.join(pair))):
                        raise ValueError(_BACKUP_INVALID)
                    return
            if not has_keys:
                return
            self._create(conn)
            self._ensure_invite_transport(conn)
            conn.execute(f'DELETE FROM {CHALLENGES}')
            conn.execute(f'''INSERT INTO {JOBS}
                (id,deployment,gateway,operation,generation,authority,invitation,expires,keys,next_invite,radio_key_digest,
                 switched,invite_transport) VALUES(1,?,?,?,?,?,?,0,?,0,?,?,?)''',
                         (deployment, gateway, invitation.operation, invitation.generation, context.authority, context.wire,
                          self._seal(invitation, b''.join(pair)), hashlib.sha256(context.radio_key).digest(),
                          int(hmac.compare_digest(context.radio_key, current_key)), INVITE_OPERATIONAL))

    def stage(self, invitation_bytes, authority, current_key, *, deployment, gateway, committed_key_digest=None,
              resume_only=False, expected_previous_profile_sha256=None, radio_profile_values=None):
        now = int(self.clock())
        invitation = exchange.verify_invitation(invitation_bytes, authority, now=now)
        if ((invitation.deployment, invitation.gateway) != (deployment, gateway)
                or type(current_key) is not bytes or len(current_key) != 16 or not any(current_key)
                or type(resume_only) is not bool
                or (expected_previous_profile_sha256 is not None or radio_profile_values is not None)
                and (not isinstance(radio_profile_values, dict) or not isinstance(expected_previous_profile_sha256, str)
                     or not _PROFILE_DIGEST.fullmatch(expected_previous_profile_sha256))
                or (committed_key_digest is not None
                    and (type(committed_key_digest) is not bytes or len(committed_key_digest) != 32))):
            raise ValueError('gateway_recovery_profile_invalid')

        def verify_previous_profile(previous_key):
            if expected_previous_profile_sha256 is not None:
                try:
                    actual = radio_profile_commitment(LoRaProfile(radio_profile_values, previous_key.hex()))
                except ValueError:
                    raise ValueError('gateway_recovery_profile_invalid') from None
                if not hmac.compare_digest(actual, expected_previous_profile_sha256):
                    raise ValueError('gateway_recovery_profile_invalid')

        with self._connection(write=True) as conn:
            self._create(conn)
            self._ensure_invite_transport(conn)
            if not self._known(conn, 255, gateway, 0):
                raise ValueError('gateway_recovery_identity_invalid')
            old = conn.execute(f'''SELECT deployment,gateway,generation,authority,operation,keys,invitation,
                radio_key_digest,expires,next_invite
                FROM {JOBS} WHERE id=1''').fetchone()
            if old is not None and (old[0] != deployment or old[2] > invitation.generation
                                    or not hmac.compare_digest(old[3], authority)):
                raise ValueError('gateway_recovery_profile_invalid')
            if old is not None and old[2] == invitation.generation:
                if old[1] != gateway or old[4] != invitation.operation:
                    raise ValueError('gateway_recovery_profile_invalid')
                backup = self._backup_from_row(old[:8])
                pair = backup.previous_key, backup.radio_key
                if (backup.invitation.previous_gateway != invitation.previous_gateway
                        or not _valid_current_key(pair, current_key)):
                    raise ValueError('gateway_recovery_profile_invalid')
                verify_previous_profile(backup.previous_key)
                if committed_key_digest is not None and not hmac.compare_digest(
                        committed_key_digest, old[7]):
                    raise ValueError('gateway_recovery_profile_invalid')
                if invitation.expires <= old[8]:
                    return backup.radio_key
                keys = b''.join(pair)
                sealed = old[5]
                next_invite, transport = old[9], INVITE_OPERATIONAL
            else:
                if resume_only or committed_key_digest is not None:
                    raise ValueError('gateway_recovery_profile_invalid')
                if old is not None:
                    previous = self._unseal(deployment, old[1], old[2], old[5])[16:]
                    if not hmac.compare_digest(previous, current_key):
                        raise ValueError('gateway_recovery_profile_invalid')
                verify_previous_profile(current_key)
                while True:
                    new_key = os.urandom(16)
                    if any(new_key) and not hmac.compare_digest(new_key, current_key):
                        break
                keys = current_key + new_key
                sealed = self._seal(invitation, keys)
                next_invite, transport = now, INVITE_PREVIOUS_ONLY
            if old is None or old[4] != invitation.operation:
                conn.execute(f'DELETE FROM {CHALLENGES}')
            conn.execute(f'''INSERT OR REPLACE INTO {JOBS}
                (id,deployment,gateway,operation,generation,authority,invitation,expires,keys,next_invite,radio_key_digest,
                 switched,invite_transport) VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?)''',
                         (deployment, gateway, invitation.operation, invitation.generation, authority,
                          invitation_bytes, invitation.expires, sealed, next_invite, hashlib.sha256(keys[16:]).digest(),
                          int(hmac.compare_digest(keys[16:], current_key)), transport))
        return keys[16:]

    @staticmethod
    def _known(conn, node, uid, boot):
        return (conn.execute('SELECT 1 FROM identity_bindings WHERE origin=? AND uid=? AND boot>0 AND boot<=? AND conflict=0',
                             (node, uid, boot or 0xFFFFFFFF)).fetchone() is not None
                and not identity.operations_blocked(conn, node))

    def operational_key_ready(self, conn, gateway, current_key):
        intent = self._restore(conn)
        restoring = intent is not None and intent.gateway == gateway and not intent.started
        if not self._present(conn):
            return not restoring
        job = conn.execute(f'SELECT operation,radio_key_digest,switched,generation FROM {JOBS} WHERE gateway=?',
                           (gateway,)).fetchone()
        if restoring and (job is None or job[0] != intent.operation_id
                          or intent.expected_generation is not None and job[3] != intent.expected_generation):
            return False
        if job is None or (job[2] and not restoring):
            return True
        if not hmac.compare_digest(hashlib.sha256(current_key or b'').digest(), job[1]):
            return False
        if not job[2]:
            with transaction(conn):
                conn.execute(f'UPDATE {JOBS} SET switched=1 WHERE gateway=? AND operation=? AND radio_key_digest=?',
                             (gateway, job[0], job[1]))
        return True

    def receive(self, conn, frame, network, gateway, current_key):
        with self._connection(conn, write=True):
            job = self._job(conn, gateway)
            if job is None or not hmac.compare_digest(job.radio_key, current_key or b''):
                return False
            try:
                challenge = exchange.decode_challenge(frame, network, job.invitation, job.old_key)
            except ValueError:
                return False
            if (not self._known(conn, challenge.node_id, challenge.device_uid, challenge.boot)
                    or not self._known(conn, challenge.hop, challenge.hop_uid, challenge.hop_boot)):
                return False
            now = int(self.clock())
            existing = conn.execute(f'''SELECT device_uid,boot,nonce,challenged,observed_boot,previous_gateway,
                previous_generation FROM {CHALLENGES} WHERE node_id=?''', (challenge.node_id,)).fetchone()
            if existing is not None:
                if existing[0] != challenge.device_uid or existing[4] is not None:
                    return False
                if (existing[1], existing[2], existing[5], existing[6]) == (
                        challenge.boot, challenge.nonce, challenge.previous_gateway, challenge.previous_generation):
                    conn.execute(f'UPDATE {CHALLENGES} SET hop=?,hop_uid=?,hop_boot=? WHERE node_id=?',
                                 (challenge.hop, challenge.hop_uid, challenge.hop_boot, challenge.node_id))
                    return True
                if now < existing[3] + CHALLENGE_HOLD:
                    return False
            conn.execute(f'''INSERT OR REPLACE INTO {CHALLENGES}
                (node_id,device_uid,boot,previous_gateway,previous_generation,nonce,hop,hop_uid,hop_boot,challenged,due)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                         (challenge.node_id, challenge.device_uid, challenge.boot, challenge.previous_gateway,
                          challenge.previous_generation, challenge.nonce, challenge.hop, challenge.hop_uid,
                          challenge.hop_boot, now, now))
            return True

    def pending(self, gateway, *, limit=8):
        with self._connection() as conn:
            job = self._job(conn, gateway)
            if job is None:
                return []
            now = int(self.clock())
            rows = conn.execute(f'''SELECT node_id,device_uid,boot,previous_gateway,previous_generation,nonce,hop,hop_uid,hop_boot
                FROM {CHALLENGES} WHERE due<=? AND ticket IS NULL AND observed_boot IS NULL
                ORDER BY due,node_id LIMIT ?''', (now, limit)).fetchall()
            return [SigningRequest(job.invitation, exchange.Challenge(job.invitation.operation, *row), job.radio_key)
                    for row in rows if self._known(conn, row[0], row[1], row[2])]

    @staticmethod
    def _match(request):
        return request.node_id, request.device_uid, request.boot, request.nonce

    def accept_signature(self, request, ticket, envelope):
        with self._connection(write=True) as conn:
            job = self._job(conn, request.invitation.gateway)
            if (job is None or job.invitation.operation != request.invitation.operation
                    or not hmac.compare_digest(job.radio_key, request.radio_key)):
                return False
            exchange.verify_transition(job.invitation, job.authority, request.challenge, ticket, envelope)
            return conn.execute(f'''UPDATE {CHALLENGES} SET ticket=?,envelope=?,phase=?,due=?
                WHERE node_id=? AND device_uid=? AND boot=? AND nonce=? AND ticket IS NULL AND observed_boot IS NULL''',
                                (ticket, envelope, exchange.Phase.TICKET, int(self.clock()),
                                 *self._match(request.challenge))).rowcount == 1

    def defer_signature(self, request):
        with self._connection(write=True) as conn:
            job = self._job(conn, request.invitation.gateway)
            if job is not None and job.invitation.operation == request.invitation.operation:
                conn.execute(f'''UPDATE {CHALLENGES} SET due=? WHERE node_id=? AND device_uid=? AND boot=?
                    AND nonce=? AND ticket IS NULL AND observed_boot IS NULL''',
                             (int(self.clock()) + RETRY_INTERVAL, *self._match(request.challenge)))

    def next_transmission(self, conn, gateway, current_key):
        job = self._job(conn, gateway)
        if job is None or not hmac.compare_digest(job.radio_key, current_key or b''):
            return None
        now = int(self.clock())
        announcement = None
        if now >= job.next_invite:
            invite_key = job.radio_key if job.invite_transport == INVITE_OPERATIONAL else job.old_key
            announcement = Transmission(job.invitation.operation, exchange.Phase.INVITATION, job.invitation_bytes,
                                        invite_key, invite_due=job.next_invite)
            if job.invite_transport != INVITE_PREVIOUS_ONLY:
                return announcement
        cursor = conn.execute(f'''SELECT node_id,device_uid,boot,previous_gateway,previous_generation,
            nonce,hop,hop_uid,hop_boot,phase,ticket,envelope FROM {CHALLENGES}
            WHERE due<=? AND ticket IS NOT NULL AND observed_boot IS NULL
            ORDER BY CASE phase WHEN ? THEN 0 ELSE 1 END,due,node_id''', (now, exchange.Phase.ENVELOPE))
        for *fields, phase, ticket, envelope in cursor:
            request = exchange.Challenge(job.invitation.operation, *fields)
            if (self._known(conn, request.node_id, request.device_uid, request.boot)
                    and self._known(conn, request.hop, request.hop_uid, request.hop_boot)):
                body = ticket if phase == exchange.Phase.TICKET else envelope
                return Transmission(job.invitation.operation, exchange.Phase(phase), body, job.old_key, request)
        return announcement

    def note_sent(self, conn, transmission):
        now = int(self.clock())
        with self._connection(conn, write=True):
            active = conn.execute(f'SELECT operation FROM {JOBS} WHERE id=1').fetchone()
            if active != (transmission.operation,):
                return
            if transmission.phase == exchange.Phase.INVITATION:
                self._ensure_invite_transport(conn)
                conn.execute(f'''UPDATE {JOBS} SET next_invite=?, invite_transport=CASE
                    WHEN invitation<>? THEN invite_transport
                    WHEN invite_transport='operational' THEN 'previous'
                    WHEN invite_transport='previous' THEN 'operational'
                    ELSE invite_transport END WHERE id=1 AND operation=? AND next_invite=?''',
                             (now + INVITE_INTERVAL, transmission.body, transmission.operation, transmission.invite_due))
            else:
                first = transmission.phase == exchange.Phase.TICKET
                phase, due = ((exchange.Phase.ENVELOPE, now + PAIR_GAP) if first
                              else (exchange.Phase.TICKET, now + RETRY_INTERVAL))
                conn.execute(f'''UPDATE {CHALLENGES} SET phase=?,due=?,dispatched=MAX(dispatched,?)
                    WHERE node_id=? AND device_uid=? AND boot=? AND nonce=? AND phase=? AND observed_boot IS NULL''',
                             (phase, due, int(not first), *self._match(transmission.request), transmission.phase))

    def sample_receipt(self, conn, gateway, node, device_uid, boot, ts, seq, current_key, received_at=None):
        if (type(ts) is not int or not 1 <= ts <= 0xFFFFFFFF or type(seq) is not int
                or not 0 <= seq <= 0xFFFF or not self._present(conn)):
            return None
        received = int(self.clock() if received_at is None else received_at)
        # Una sola lectura vincula la muestra con la operación y el desafío de ese instante.
        row = conn.execute(f'''SELECT j.operation,j.generation,c.boot,c.nonce,c.challenged,j.radio_key_digest
            FROM {CHALLENGES} c CROSS JOIN {JOBS} j
            WHERE c.node_id=? AND c.device_uid=? AND c.boot<? AND c.dispatched=1 AND c.confirmed=0
            AND c.challenged<=? AND (c.observed_at IS NULL OR c.observed_at<=?)
            AND j.gateway=? AND j.switched=1''',
            (node, device_uid, boot, received, received - OBSERVATION_REPLACE, gateway)).fetchone()
        if row is None or not hmac.compare_digest(row[5], hashlib.sha256(current_key or b'').digest()):
            return None
        sample = Observation(row[0], node, device_uid, boot, ts, seq)
        return SampleReceipt(sample, gateway, row[1], row[2], row[3], row[4], received, row[5])

    def store_sample_receipt(self, conn, receipt, gateway, current_key):
        if (gateway != receipt.gateway
                or not hmac.compare_digest(receipt.key_digest, hashlib.sha256(current_key or b'').digest())):
            return False
        sample = receipt.sample
        with transaction(conn):
            changed = conn.execute(f'''UPDATE {CHALLENGES}
                SET observed_boot=?,observed_ts=?,observed_seq=?,observed_at=?,observation_due=?
                WHERE node_id=? AND device_uid=? AND boot=? AND nonce=? AND challenged=?
                AND dispatched=1 AND confirmed=0 AND (observed_at IS NULL OR observed_at<=?)
                AND EXISTS(SELECT 1 FROM identity_bindings WHERE origin=? AND uid=? AND boot>0 AND boot<=? AND conflict=0)
                AND EXISTS(SELECT 1 FROM {JOBS} WHERE gateway=? AND operation=? AND generation=?
                    AND switched=1 AND radio_key_digest=?)''',
                (sample.boot_id, sample.ts, sample.seq, receipt.received, receipt.received,
                 sample.node_id, sample.device_uid, receipt.challenge_boot, receipt.nonce, receipt.challenged,
                 receipt.received - OBSERVATION_REPLACE, sample.node_id, sample.device_uid, sample.boot_id,
                 gateway, sample.operation_id, receipt.generation,
                 receipt.key_digest)).rowcount
        return bool(changed)

    def pending_observations(self, gateway, *, limit=16):
        with self._connection() as conn:
            if not self._present(conn):
                return []
            scope = conn.execute(f'SELECT operation FROM {JOBS} WHERE gateway=? AND switched=1',
                                 (gateway,)).fetchone()
            if scope is None:
                return []
            rows = conn.execute(f'''SELECT node_id,device_uid,observed_boot,observed_ts,observed_seq
                FROM {CHALLENGES} WHERE observation_due<=? AND confirmed=0
                ORDER BY observation_due,node_id LIMIT ?''', (int(self.clock()), limit)).fetchall()
            return [Observation(scope[0], *row) for row in rows]

    def _record_observations(self, gateway, operation_id, samples, *, confirm):
        if not samples:
            return 0
        with self._connection(write=True) as conn:
            if not self._present(conn) or conn.execute(
                    f'SELECT 1 FROM {JOBS} WHERE gateway=? AND operation=? AND switched=1',
                    (gateway, operation_id)).fetchone() is None:
                return 0
            due = int(self.clock()) + OBSERVATION_RETRY
            changed = 0
            for sample in samples:
                changed += conn.execute(f'''UPDATE {CHALLENGES} SET confirmed=?,observation_due=?
                    WHERE node_id=? AND device_uid=? AND observed_boot=? AND observed_ts=?
                      AND observed_seq=? AND confirmed=0''',
                                        (int(confirm), due, sample['node_id'], sample['device_uid'],
                                         sample['boot_id'], sample['ts'], sample['seq'])).rowcount
            return changed

    def confirm_observations(self, gateway, operation_id, samples):
        return self._record_observations(gateway, operation_id, samples, confirm=True)

    def defer_observations(self, gateway, operation_id, samples):
        self._record_observations(gateway, operation_id, samples, confirm=False)

    def confirmed_operational_profile(self, deployment, gateway, key, *, profile_values):
        if (not identity.valid_uid(deployment) or not identity.valid_uid(gateway)
                or type(key) is not bytes or len(key) != 16 or not any(key) or not self.database.is_file()):
            return False
        with self._connection(readonly=True) as conn:
            if not self._present(conn):
                return False
            job = conn.execute(f'''SELECT deployment,gateway,generation,authority,operation,keys,invitation,radio_key_digest
                FROM {JOBS}
                WHERE id=1 AND deployment=? AND gateway=? AND switched=1''', (deployment, gateway)).fetchone()
            if job is None:
                return False
            _, _, generation, authority, operation, _, wire, key_digest = job
            if not hmac.compare_digest(key_digest, hashlib.sha256(key).digest()):
                return False
            intent = self._restore(conn)
            if intent is not None:
                if (not intent.started or (intent.deployment, intent.gateway, intent.operation_id) != (
                        deployment, gateway, operation)
                        or intent.expected_generation is not None and intent.expected_generation != generation):
                    return False
                if intent.profile_sha256 is not None:
                    backup = self._backup_from_row(job)
                    try:
                        previous_profile = radio_profile_commitment(LoRaProfile(profile_values, backup.previous_key.hex()))
                    except ValueError:
                        return False
                    if not hmac.compare_digest(previous_profile, intent.profile_sha256):
                        return False
                    invitation = backup.invitation
                else:
                    invitation = _historic_invitation(wire, authority)
                if (invitation.deployment, invitation.gateway, invitation.operation, invitation.generation,
                        invitation.previous_gateway) != (deployment, gateway, operation, generation, intent.previous_gateway):
                    return False
            # La cola del único relevo se vacía al instalar otra operación.
            return conn.execute(f'SELECT 1 FROM {CHALLENGES} WHERE confirmed=1 LIMIT 1').fetchone() is not None

    def status(self, gateway):
        with self._connection() as conn:
            if not self._present(conn):
                return {'state': 'not_started'}
            row = conn.execute(f'SELECT operation,generation,expires FROM {JOBS} WHERE id=1 AND gateway=?',
                               (gateway,)).fetchone()
            if row is None:
                return {'state': 'not_started'}
            operation, generation, expires = row
            count, observed, confirmed = conn.execute(
                f'SELECT count(*),count(observed_boot),COALESCE(sum(confirmed),0) FROM {CHALLENGES}').fetchone()
            return dict(state='recovering' if expires > int(self.clock()) else 'expired',
                        operation_id=operation, generation=generation, expires_at=expires,
                        responding=count, observed=observed, confirmed=confirmed)
