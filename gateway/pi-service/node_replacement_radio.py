"""Custodia temporal de la incorporación por radio sin alterar al titular."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric import ec

from backup_radio_profile import migration_active
import identity
import protocol
import replacement_radio_exchange as exchange

try:
    from node_replacement_ticket import COMMON, BootChallenge, Phase, verify
except ModuleNotFoundError as error:
    if error.name != 'node_replacement_ticket':
        raise
    from server.api.node_replacement_ticket import COMMON, BootChallenge, Phase, verify


PHASES = {'welcome': Phase.WELCOME, 'relay_admission': Phase.RELAY_ADMISSION, 'commit': Phase.COMMIT}
MAX_CATALOG_BYTES = 2048
RESEND_DELAY = 3
COMMIT_RESEND_DELAY = 12


@dataclass(frozen=True)
class ResumeLease:
    boot: int
    profile_epoch: int
    catalog_tag: bytes
    original_nonce: bytes
    original_commit_digest: str
    expires: int
    permit: bytes | None
    original_ticket: bytes | None


@dataclass(frozen=True)
class SigningRequest:
    operation_id: str
    kind: str
    boot_id: int
    catalog_tag: bytes
    nonce: bytes
    relay_device_uid: str | None
    permit_hash: str

    def evidence(self):
        return BootChallenge(self.boot_id, self.catalog_tag, self.nonce)


@dataclass(frozen=True)
class UsbProof:
    boot_id: int
    catalog_tag: bytes
    nonce: bytes
    catalog: dict
    welcome: bytes
    configuration_hash: str
    profile_epoch: int


@dataclass(frozen=True)
class Transmission:
    request: SigningRequest
    data: bytes
    hop: int
    hop_uid: str
    hop_boot: int
    relay: int | None


def _now(now):
    return int(time.time()) if now is None else now


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS node_replacement_radio_trials(
        operation_id TEXT PRIMARY KEY, permit_hash TEXT NOT NULL, expires INTEGER NOT NULL,
        boot INTEGER NOT NULL, tag BLOB NOT NULL, nonce BLOB NOT NULL,
        hop INTEGER NOT NULL, hop_uid TEXT NOT NULL, hop_boot INTEGER NOT NULL,
        catalog TEXT, total INTEGER)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_replacement_radio_fragments(
        operation_id TEXT NOT NULL, part INTEGER NOT NULL, data BLOB NOT NULL,
        PRIMARY KEY(operation_id,part))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_replacement_radio_signatures(
        operation_id TEXT NOT NULL, kind TEXT NOT NULL, relay_uid TEXT NOT NULL,
        permit_hash TEXT NOT NULL, expires INTEGER NOT NULL,
        boot INTEGER NOT NULL, tag BLOB NOT NULL, nonce BLOB NOT NULL,
        hop INTEGER NOT NULL, hop_uid TEXT NOT NULL, hop_boot INTEGER NOT NULL, relay INTEGER,
        due INTEGER NOT NULL, ticket BLOB, next_send INTEGER, sent INTEGER,
        PRIMARY KEY(operation_id,kind,relay_uid))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_replacement_radio_profile(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch INTEGER NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_replacement_radio_profile_attempts(
        operation_id TEXT PRIMARY KEY, permit_hash TEXT NOT NULL, epoch INTEGER NOT NULL, expires INTEGER NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_replacement_radio_resumes(
        operation_id TEXT PRIMARY KEY, origin INTEGER NOT NULL, boot INTEGER NOT NULL,
        profile_epoch INTEGER NOT NULL, catalog_tag BLOB NOT NULL, original_nonce BLOB NOT NULL,
        original_commit_digest TEXT NOT NULL, expires INTEGER NOT NULL, permit BLOB, original_ticket BLOB)''')


def rotate_profile(conn):
    initialize(conn)
    conn.execute('''INSERT INTO node_replacement_radio_profile VALUES(1,1)
        ON CONFLICT(singleton) DO UPDATE SET epoch=epoch+1''')


def _profile_epoch(conn):
    row = conn.execute('SELECT epoch FROM node_replacement_radio_profile WHERE singleton=1').fetchone()
    return row[0] if row and not migration_active(conn) else None


def resume_lease(conn, operation_id):
    try:
        row = conn.execute('''SELECT boot,profile_epoch,catalog_tag,original_nonce,
            original_commit_digest,expires,permit,original_ticket FROM node_replacement_radio_resumes
            WHERE operation_id=?''', (operation_id,)).fetchone()
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: node_replacement_radio_resumes':
            raise
        return None
    return ResumeLease(*row) if row else None


def begin_resume(conn, replacement, boot, catalog_tag, original_nonce, original_digest, *, now=None):
    if not conn.in_transaction:
        raise ValueError('node_replacement_transaction_required')
    now = _now(now)
    initialize(conn)
    epoch = _profile_epoch(conn)
    current = resume_lease(conn, replacement.operation_id)
    evidence = catalog_tag, original_nonce, original_digest
    if epoch is None or identity.pending_address_change(conn, replacement.origin, include_previous=True):
        return None
    if current:
        if ((current.catalog_tag, current.original_nonce, current.original_commit_digest) != evidence
                or boot < current.boot):
            return None
        if current.expires > now:
            return current if (current.boot, current.profile_epoch) == (boot, epoch) else None
    ticket = original_commit_ticket(conn, replacement.operation_id)
    if ticket is not None and _digest(ticket) != original_digest:
        return None
    conn.execute('''INSERT INTO node_replacement_radio_resumes
        (operation_id,origin,boot,profile_epoch,catalog_tag,original_nonce,original_commit_digest,expires,original_ticket)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(operation_id) DO UPDATE SET boot=excluded.boot,
        profile_epoch=excluded.profile_epoch,expires=excluded.expires,permit=NULL''',
        (replacement.operation_id, replacement.origin, boot, epoch, *evidence, now + 600, ticket))
    return resume_lease(conn, replacement.operation_id)


def store_resume_permit(conn, operation_id, expected, authority, permit, *, now=None):
    if not conn.in_transaction:
        raise ValueError('node_replacement_transaction_required')
    now = _now(now)
    current = resume_lease(conn, operation_id)
    if current is None or current.expires <= now or current.profile_epoch != _profile_epoch(conn):
        return False
    if current != expected:
        return current.permit == permit
    original = identity.node_replacement_permit(conn, operation_id)
    if original is None or original[1] != authority:
        return False
    old_claims = COMMON.unpack_from(original[2])
    claims = COMMON.unpack_from(permit)
    if (claims[:9] != old_claims[:9] or claims[11] != old_claims[11]
            or not old_claims[10] <= claims[9] <= now < claims[10]
            or current.permit is not None and current.permit != permit):
        return False
    if not _bind_attempt_profile(conn, operation_id, _digest(permit), claims[10]):
        return False
    conn.execute('UPDATE node_replacement_radio_resumes SET permit=?,expires=? WHERE operation_id=?',
                 (permit, claims[10], operation_id))
    return True


def signing_replacement(conn, operation_id, *, now=None):
    attempt = _attempt(conn, operation_id, _now(now))
    return attempt[0] if attempt else None


def original_permit_usable(conn, operation_id, permit, *, now=None):
    if resume_lease(conn, operation_id) is not None:
        return False
    attempt = _attempt(conn, operation_id, _now(now), applied=True)
    return (attempt is not None and permit == attempt[4]
            and _attempt_profile_epoch(conn, operation_id, _digest(permit)) is not None)


def _attempt_profile_epoch(conn, operation, permit_hash):
    epoch = _profile_epoch(conn)
    row = conn.execute('''SELECT epoch FROM node_replacement_radio_profile_attempts
        WHERE operation_id=? AND permit_hash=?''', (operation, permit_hash)).fetchone()
    return epoch if row == (epoch,) else None


def _bind_attempt_profile(conn, operation, permit_hash, expires):
    epoch = _profile_epoch(conn)
    if epoch is None:
        return False
    row = conn.execute('''SELECT permit_hash,epoch FROM node_replacement_radio_profile_attempts
        WHERE operation_id=?''', (operation,)).fetchone()
    if row is not None and row[0] == permit_hash:
        return row[1] == epoch
    conn.execute('''INSERT INTO node_replacement_radio_profile_attempts VALUES(?,?,?,?)
        ON CONFLICT(operation_id) DO UPDATE SET permit_hash=excluded.permit_hash,
        epoch=excluded.epoch,expires=excluded.expires''', (operation, permit_hash, epoch, expires))
    return True


def _active(conn, origin, uid, boot):
    return conn.execute('''SELECT 1 FROM identity_bindings WHERE origin=? AND uid=? AND boot=? AND conflict=0''',
                        (origin, uid, boot)).fetchone() is not None


def _attempt(conn, operation_id, now, *, applied=False):
    replacement = identity.node_replacement(conn, operation_id)
    lease = resume_lease(conn, operation_id)
    if replacement is None and (applied or lease):
        table = conn.execute("SELECT 1 FROM sqlite_master WHERE name='identity_node_replacements'").fetchone()
        replacement = identity.applied_node_replacement(conn, operation_id) if table else None
    if replacement is None or identity.blocked(conn, 255):
        return None
    root = conn.execute('SELECT uid FROM identity_bindings WHERE origin=255').fetchone()[0]
    entry = identity.node_replacement_permit(conn, operation_id)
    if entry is None:
        return None
    boot, authority, permit = entry
    locally_applied = identity.applied_node_replacement(conn, operation_id) == replacement
    binding = conn.execute('SELECT uid,conflict,boot FROM identity_bindings WHERE origin=?', (replacement.origin,)).fetchone()
    expected_uid = replacement.uid if locally_applied else replacement.previous_uid
    if (not binding or binding[:2] != (expected_uid, 0) or locally_applied and
            (not identity.current_node_replacement(conn, replacement)
             or identity.node_replacement_pending(conn, replacement.origin))):
        return None
    if lease is not None:
        if (lease.permit is None or lease.expires <= now
                or _attempt_profile_epoch(conn, operation_id, _digest(lease.permit)) != lease.profile_epoch):
            return None
        boot, permit = lease.boot, lease.permit
    if locally_applied and boot < binding[2]:
        return None
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), authority)
        claims = verify(key, permit, deployment_uid=bytes.fromhex(replacement.deployment_id),
                        gateway_uid=bytes.fromhex(root), now=now)
        if (claims.phase != Phase.PERMIT or claims.operation_id.hex() != operation_id
                or (claims.origin, claims.previous_uid.hex(), claims.candidate_uid.hex())
                != (replacement.origin, replacement.previous_uid, replacement.uid)):
            return None
    except (TypeError, ValueError):
        return None
    preparation = identity.node_replacement_preparation(conn, operation_id)
    if preparation is None or preparation.node_type != 'node' or claims.config_hash.hex() != preparation.config_hash:
        return None
    return replacement, boot, key, claims, permit


def _digest(permit):
    return hashlib.sha256(permit).hexdigest()


def _same_attempt(expected, signed):
    return (
        expected.origin, expected.previous_uid, expected.candidate_uid,
        expected.operation_id, expected.generation, expected.config_hash
    ) == (
        signed.origin, signed.previous_uid, signed.candidate_uid,
        signed.operation_id, signed.generation, signed.config_hash
    ) and signed.issued_at >= expected.issued_at


def _verified_ticket(attempt, request, ticket, now):
    if attempt is None:
        return None
    _, _, key, claims, permit = attempt
    if request.permit_hash != _digest(permit):
        return None
    try:
        signed = verify(key, ticket, deployment_uid=claims.deployment_uid, gateway_uid=claims.gateway_uid, now=now)
    except (TypeError, ValueError):
        return None
    if (signed.phase != PHASES[request.kind] or not _same_attempt(claims, signed)
            or signed.evidence != request.evidence()):
        return None
    return signed


def _prune(conn, now):
    conn.execute('''DELETE FROM node_replacement_radio_signatures WHERE kind<>'commit' AND expires<=?''', (now,))
    conn.execute('''DELETE FROM node_replacement_radio_trials WHERE expires<=?''', (now,))
    conn.execute('''DELETE FROM node_replacement_radio_profile_attempts WHERE expires<=?''', (now,))
    conn.execute('''DELETE FROM node_replacement_radio_fragments WHERE operation_id NOT IN
                    (SELECT operation_id FROM node_replacement_radio_trials)''')


def _request(row):
    operation, kind, relay_uid, permit_hash, boot, tag, nonce = row[:7]
    return SigningRequest(operation, kind, boot, tag, nonce, relay_uid or None, permit_hash)


SELECT = '''SELECT operation_id,kind,relay_uid,permit_hash,boot,tag,nonce,ticket,
                    hop,hop_uid,hop_boot,relay,expires,due,next_send,sent
             FROM node_replacement_radio_signatures'''


def _row(conn, request):
    return conn.execute(SELECT + ' WHERE operation_id=? AND kind=? AND relay_uid=?',
                        (request.operation_id, request.kind, request.relay_device_uid or '')).fetchone()


def _matches_row(row, request):
    return row is not None and _request(row) == request


def _queue(conn, request, expires, hop, relay, now):
    row = _row(conn, request)
    if _matches_row(row, request):
        next_send = row[14]
        if row[7] is not None and (next_send is None or request.kind == 'commit'):
            requested = max(now, (row[15] or now) + RESEND_DELAY)
            next_send = requested if next_send is None else min(next_send, requested)
        conn.execute('''UPDATE node_replacement_radio_signatures
            SET hop=?,hop_uid=?,hop_boot=?,relay=?,next_send=?
            WHERE operation_id=? AND kind=? AND relay_uid=?''',
            (*hop, relay, next_send, request.operation_id, request.kind, request.relay_device_uid or ''))
        return
    conn.execute('''INSERT INTO node_replacement_radio_signatures
        (operation_id,kind,relay_uid,permit_hash,expires,boot,tag,nonce,hop,hop_uid,hop_boot,relay,due)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(operation_id,kind,relay_uid) DO UPDATE SET
          permit_hash=excluded.permit_hash,expires=excluded.expires,boot=excluded.boot,tag=excluded.tag,
          nonce=excluded.nonce,hop=excluded.hop,hop_uid=excluded.hop_uid,hop_boot=excluded.hop_boot,
          relay=excluded.relay,due=excluded.due,ticket=NULL,next_send=NULL,sent=NULL''',
        (request.operation_id, request.kind, request.relay_device_uid or '', request.permit_hash, expires,
         request.boot_id, request.catalog_tag, request.nonce, *hop, relay, now))


def pending_signatures(conn, operation_id=None, limit=8, *, now=None):
    now = _now(now)
    initialize(conn)
    rows = conn.execute(SELECT + ''' WHERE kind IN ('welcome','relay_admission')
                      AND ticket IS NULL AND due<=? AND expires>? AND (? IS NULL OR operation_id=?)
                      ORDER BY due,operation_id,kind,relay_uid''', (now, now, operation_id, operation_id))
    requests = []
    for row in rows:
        request = _request(row)
        if _attempt_profile_epoch(conn, request.operation_id, request.permit_hash) is None:
            continue
        attempt = _attempt(conn, request.operation_id, now)
        if attempt is not None and request.permit_hash == _digest(attempt[4]) and _valid_hop(conn, row[8:11]):
            if request.kind != 'relay_admission' or _active(conn, row[11], request.relay_device_uid, request.boot_id):
                requests.append(request)
                if len(requests) >= max(1, min(64, limit)):
                    break
    return requests


def defer_signature(conn, request, retry_at):
    row = _row(conn, request)
    if not _matches_row(row, request) or row[7] is not None:
        return False
    return conn.execute('''UPDATE node_replacement_radio_signatures SET due=?
        WHERE operation_id=? AND kind=? AND relay_uid=? AND ticket IS NULL AND permit_hash=? AND nonce=?''',
        (retry_at, request.operation_id, request.kind, request.relay_device_uid or '',
         request.permit_hash, request.nonce)).rowcount == 1


def complete_signature(conn, request, ticket, *, now=None):
    now = _now(now)
    if (request.kind not in ('welcome', 'relay_admission')
            or _attempt_profile_epoch(conn, request.operation_id, request.permit_hash) is None):
        return False
    row = _row(conn, request)
    if not _matches_row(row, request):
        return False
    attempt = _attempt(conn, request.operation_id, now)
    proof = _verified_ticket(attempt, request, ticket, now)
    if proof is None or not _valid_hop(conn, row[8:11]):
        return False
    if request.kind == 'relay_admission' and not _active(conn, row[11], request.relay_device_uid, request.boot_id):
        return False
    if row[7] is not None:
        return hmac.compare_digest(row[7], ticket)
    return conn.execute('''UPDATE node_replacement_radio_signatures SET ticket=?,next_send=?,expires=?
        WHERE operation_id=? AND kind=? AND relay_uid=? AND ticket IS NULL AND permit_hash=? AND nonce=?''',
        (ticket, now, min(row[12], proof.expires_at), request.operation_id, request.kind,
         request.relay_device_uid or '', request.permit_hash, request.nonce)).rowcount == 1


def _valid_hop(conn, hop):
    return hop == (0, '', 0) or _active(conn, *hop)


def _hop(parsed):
    if not parsed['hop_src']:
        return 0, '', 0
    return parsed['hop_src'], parsed['tx_uid'], parsed['tx_boot']


def _admitted_hop(conn, operation_id, permit_hash, hop, now):
    if hop == (0, '', 0):
        return True
    if not _active(conn, *hop):
        return False
    return conn.execute('''SELECT 1 FROM node_replacement_radio_signatures
        WHERE operation_id=? AND kind='relay_admission' AND relay_uid=? AND relay=? AND boot=?
          AND permit_hash=? AND expires>? AND ticket IS NOT NULL''',
        (operation_id, hop[1], hop[0], hop[2], permit_hash, now)).fetchone() is not None


def _read_trial(conn, operation_id):
    return conn.execute('''SELECT permit_hash,expires,boot,tag,nonce,hop,hop_uid,hop_boot,catalog,total
        FROM node_replacement_radio_trials WHERE operation_id=?''', (operation_id,)).fetchone()


def _welcome(conn, operation_id, trial, now):
    permit_hash, expires, boot, tag, nonce, *rest = trial
    _queue(conn, SigningRequest(operation_id, 'welcome', boot, tag, nonce, None, permit_hash),
           expires, tuple(rest[:3]), None, now)


def _note_permit(conn, operation, attempt, frame, hop, now):
    lease = resume_lease(conn, operation)
    if lease is not None and (frame.catalog_tag != lease.catalog_tag or frame.nonce == lease.original_nonce):
        return False
    old = _read_trial(conn, operation)
    permit_hash, expires = _digest(attempt[4]), attempt[3].expires_at
    scope = permit_hash, expires, frame.boot_id, frame.catalog_tag, frame.nonce
    if old is not None and old[0] == permit_hash:
        if old[:5] != scope:
            return False
        conn.execute('''UPDATE node_replacement_radio_trials SET hop=?,hop_uid=?,hop_boot=? WHERE operation_id=?''',
                     (*hop, operation))
        if old[8] is not None:
            _welcome(conn, operation, (*scope, *hop, old[8], old[9]), now)
        return True
    conn.execute('DELETE FROM node_replacement_radio_fragments WHERE operation_id=?', (operation,))
    conn.execute('''INSERT INTO node_replacement_radio_trials
         (operation_id,permit_hash,expires,boot,tag,nonce,hop,hop_uid,hop_boot) VALUES(?,?,?,?,?,?,?,?,?)
         ON CONFLICT(operation_id) DO UPDATE SET permit_hash=excluded.permit_hash,expires=excluded.expires,
         boot=excluded.boot,tag=excluded.tag,nonce=excluded.nonce,hop=excluded.hop,hop_uid=excluded.hop_uid,
         hop_boot=excluded.hop_boot,catalog=NULL,total=NULL''', (operation, *scope, *hop))
    return True


def _note_fragment(conn, attempt, frame, hop, now):
    operation = frame.operation_id
    trial = _read_trial(conn, operation)
    if trial is None or (trial[0], trial[2], trial[3], *trial[5:8]) != (
            _digest(attempt[4]), frame.boot_id, frame.catalog_tag, *hop):
        return False
    if trial[9] is not None and trial[9] != frame.total:
        return False
    previous = conn.execute('''SELECT data FROM node_replacement_radio_fragments
        WHERE operation_id=? AND part=?''', (operation, frame.index)).fetchone()
    if previous is not None:
        if previous[0] != frame.message:
            return False
        if trial[8] is not None:
            _welcome(conn, operation, trial, now)
        return True
    size, = conn.execute('''SELECT coalesce(sum(length(data)),0) FROM node_replacement_radio_fragments
        WHERE operation_id=?''', (operation,)).fetchone()
    if size + len(frame.message) > MAX_CATALOG_BYTES:
        return False
    conn.execute('''UPDATE node_replacement_radio_trials SET total=? WHERE operation_id=?''', (frame.total, operation))
    conn.execute('INSERT INTO node_replacement_radio_fragments VALUES(?,?,?)', (operation, frame.index, frame.message))
    parts = conn.execute('''SELECT data FROM node_replacement_radio_fragments
        WHERE operation_id=? ORDER BY part''', (operation,)).fetchall()
    if len(parts) != frame.total:
        return True
    raw = b''.join(data for (data,) in parts)
    replacement = attempt[0]
    catalog = protocol.parse_catalog(raw)
    if (not hmac.compare_digest(hashlib.sha256(raw).digest()[:8], frame.catalog_tag)
            or 'error' in catalog or catalog.get('catalog_node') != replacement.origin):
        conn.execute('DELETE FROM node_replacement_radio_fragments WHERE operation_id=?', (operation,))
        conn.execute('UPDATE node_replacement_radio_trials SET total=NULL WHERE operation_id=?', (operation,))
        return False
    tag = frame.catalog_tag.hex()
    catalog.update(node_id=replacement.origin, device_uid=frame.device_uid, boot_id=frame.boot_id, catalog_tag=tag)
    conn.execute('''UPDATE node_replacement_radio_trials SET catalog=? WHERE operation_id=?''',
                 (json.dumps(catalog), operation))
    _welcome(conn, operation, trial, now)
    return True


def _retry_commit(conn, operation, attempt, frame, hop, gateway_uid, now):
    if attempt is None or attempt[3].gateway_uid.hex() != gateway_uid:
        return False
    replacement, boot, _key, permit, raw = attempt
    if (frame.device_uid != replacement.uid or frame.boot_id != boot
            or not hmac.compare_digest(raw, frame.message)):
        return False
    initialize(conn)
    request = SigningRequest(operation, 'commit', boot, frame.catalog_tag, frame.nonce, None, _digest(raw))
    if _attempt_profile_epoch(conn, operation, request.permit_hash) is None:
        return False
    row = _row(conn, request)
    if (not _matches_row(row, request) or row[7] is None or row[12] <= now
            or not _admitted_hop(conn, operation, request.permit_hash, hop, now)):
        return False
    _queue(conn, request, permit.expires_at, hop, None, now)
    return True


def receive(conn, packet, network_id, gateway_uid, security_key, *, now=None):
    parsed = protocol.parse_frame(packet, security_key)
    if 'error' in parsed or parsed['network_id'] != network_id or parsed['frame_type'] != exchange.FRAME_NODE_REPLACEMENT:
        return False
    now = _now(now)
    hop = _hop(parsed)
    candidate = parsed['origin_id'] == exchange.ONBOARDING_ORIGIN
    try:
        if candidate:
            frame = exchange.decode_candidate(packet, network_id, gateway_uid, security_key)
            operation = frame.operation_id if frame.nonce is None else COMMON.unpack_from(frame.message)[7].hex()
        else:
            frame = exchange.decode_relay_challenge(packet, network_id, gateway_uid, security_key,
                                                    lambda *sender: _active(conn, *sender))
            operation = frame.operation_id
    except (ValueError, KeyError):
        return False
    conn.execute('BEGIN IMMEDIATE')
    with conn:
        attempt = _attempt(conn, operation, now)
        if attempt is None:
            if not candidate or frame.nonce is None:
                return False
            applied = _attempt(conn, operation, now, applied=True)
            return _retry_commit(conn, operation, applied, frame, hop, gateway_uid, now)
        if attempt[3].gateway_uid.hex() != gateway_uid:
            return False
        if candidate and frame.nonce is not None and _retry_commit(conn, operation, attempt, frame, hop, gateway_uid, now):
            return True
        replacement, boot, _key, permit, raw = attempt
        permit_hash = _digest(raw)
        initialize(conn)
        if not candidate:
            if frame.relay_uid in (replacement.previous_uid, replacement.uid) or not _active(conn, frame.relay, frame.relay_uid, frame.boot_id):
                return False
            if not _valid_hop(conn, hop) or not _bind_attempt_profile(conn, operation, permit_hash, permit.expires_at):
                return False
            _prune(conn, now)
            request = SigningRequest(operation, 'relay_admission', frame.boot_id, frame.catalog_tag, frame.nonce,
                                     frame.relay_uid, permit_hash)
            _queue(conn, request, permit.expires_at, hop, frame.relay, now)
            return True
        if frame.device_uid != replacement.uid or frame.boot_id != boot:
            return False
        if frame.nonce is not None and not hmac.compare_digest(raw, frame.message):
            return False
        if not _admitted_hop(conn, operation, permit_hash, hop, now):
            return False
        _prune(conn, now)
        if frame.nonce is not None:
            if not _bind_attempt_profile(conn, operation, permit_hash, permit.expires_at):
                return False
            return _note_permit(conn, operation, attempt, frame, hop, now)
        if _attempt_profile_epoch(conn, operation, permit_hash) is None:
            return False
        return _note_fragment(conn, attempt, frame, hop, now)


def ready_for_usb(conn, operation_id, *, now=None):
    initialize(conn)
    now = _now(now)
    attempt = _attempt(conn, operation_id, now)
    if attempt is None:
        return None
    trial = _read_trial(conn, operation_id)
    if trial is None or trial[8] is None or trial[0] != _digest(attempt[4]):
        return None
    epoch = _attempt_profile_epoch(conn, operation_id, trial[0])
    if epoch is None:
        return None
    request = SigningRequest(operation_id, 'welcome', trial[2], trial[3], trial[4], None, trial[0])
    row = _row(conn, request)
    if not _matches_row(row, request) or row[7] is None:
        return None
    if _verified_ticket(attempt, request, row[7], now) is None:
        return None
    return UsbProof(trial[2], trial[3], trial[4], json.loads(trial[8]), row[7], attempt[3].config_hash.hex(), epoch)


def store_commit(conn, operation_id, ticket, *, now=None):
    if not conn.in_transaction:
        raise ValueError('node_replacement_transaction_required')
    now = _now(now)
    proof = ready_for_usb(conn, operation_id, now=now)
    attempt = _attempt(conn, operation_id, now)
    if proof is None or attempt is None:
        return False
    request = SigningRequest(operation_id, 'commit', proof.boot_id, proof.catalog_tag, proof.nonce,
                             None, _digest(attempt[4]))
    verified = _verified_ticket(attempt, request, ticket, now)
    if verified is None:
        return False
    trial = _read_trial(conn, operation_id)
    _queue(conn, request, min(verified.expires_at, trial[1]), tuple(trial[5:8]), None, now)
    row = _row(conn, request)
    if row[7] is not None:
        return hmac.compare_digest(row[7], ticket)
    conn.execute('''UPDATE node_replacement_radio_signatures SET ticket=?,next_send=?
                    WHERE operation_id=? AND kind='commit' AND relay_uid='' ''', (ticket, now, operation_id))
    return True


def committed_ticket(conn, operation_id, *, for_delivery=False):
    initialize(conn)
    row = conn.execute('''SELECT ticket,permit_hash FROM node_replacement_radio_signatures
        WHERE operation_id=? AND kind='commit' AND relay_uid='' ''', (operation_id,)).fetchone()
    if row is None or row[0] is None or identity.applied_node_replacement(conn, operation_id) is None:
        return None
    if for_delivery:
        attempt = _attempt(conn, operation_id, _now(None), applied=True)
        if (attempt is None or row[1] != _digest(attempt[4])
                or _attempt_profile_epoch(conn, operation_id, row[1]) is None):
            return None
    return row[0]


def original_commit_ticket(conn, operation_id):
    lease = resume_lease(conn, operation_id)
    return lease.original_ticket if lease else committed_ticket(conn, operation_id)


def _transmission(conn, row, now):
    request = _request(row)
    if _attempt_profile_epoch(conn, request.operation_id, request.permit_hash) is None:
        return None
    attempt = _attempt(conn, request.operation_id, now, applied=request.kind == 'commit')
    if attempt is None or _verified_ticket(attempt, request, row[7], now) is None:
        return None
    if request.kind == 'commit' and identity.applied_node_replacement(conn, request.operation_id) is None:
        return None
    if request.kind == 'relay_admission':
        if not _valid_hop(conn, row[8:11]) or not _active(conn, row[11], request.relay_device_uid, request.boot_id):
            return None
    elif not _admitted_hop(conn, request.operation_id, request.permit_hash, row[8:11], now):
        return None
    return Transmission(request, row[7], *row[8:12])


def next_transmission(conn, *, now=None):
    initialize(conn)
    now = _now(now)
    for row in conn.execute(SELECT + ''' WHERE next_send<=? AND expires>?
                                        ORDER BY next_send,operation_id,kind,relay_uid''', (now, now)):
        result = _transmission(conn, row, now)
        if result is not None:
            return result
    return None


def wrap_transmission(context, tx, network_id, sequence, ttl, security_key, security_timestamp, *, now=None):
    now = _now(now)
    row = _row(context.conn, tx.request)
    if row is None or _transmission(context.conn, row, now) != tx:
        raise ValueError('node_replacement_evidence_mismatch')
    relay_target = (tx.relay, tx.request.relay_device_uid) if tx.relay is not None else None
    return exchange.build_reply(context, network_id, tx.hop, sequence, ttl, tx.data,
                                security_key, security_timestamp, relay_target=relay_target)


def defer_transmission(conn, tx, *, now=None):
    row = _row(conn, tx.request)
    if _matches_row(row, tx.request) and row[7] == tx.data:
        conn.execute('''UPDATE node_replacement_radio_signatures SET next_send=?
          WHERE operation_id=? AND kind=? AND relay_uid=? AND ticket=?''',
          (_now(now) + RESEND_DELAY, tx.request.operation_id, tx.request.kind, tx.request.relay_device_uid or '', tx.data))


def mark_transmitted(conn, tx, *, now=None):
    row = _row(conn, tx.request)
    if _matches_row(row, tx.request) and row[7] == tx.data:
        now = _now(now)
        next_send = now + COMMIT_RESEND_DELAY if tx.request.kind == 'commit' and row[15] is None else None
        conn.execute('''UPDATE node_replacement_radio_signatures SET next_send=?,sent=?
          WHERE operation_id=? AND kind=? AND relay_uid=? AND ticket=?''',
          (next_send, now, tx.request.operation_id, tx.request.kind, tx.request.relay_device_uid or '', tx.data))
