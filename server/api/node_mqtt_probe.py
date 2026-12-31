"""Conserva una prueba MQTT del perfil retenido hasta el relevo firmado."""

import base64
import hashlib
import json
import secrets

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from .certificate_policy import signing_in_progress
from .errors import ApiError
from .node_replacement_ticket import BootChallenge

PROBE_CONTEXT = b'modulinkr-supernode-replacement-proof-v1\0'
CUTOVER_CONTEXT = b'modulinkr-supernode-replacement-commit-ready-v1\0'
RESUME_CONTEXT = b'modulinkr-supernode-replacement-resume-v1\0'
PROBE_TTL = 600

SCHEMA = '''
CREATE TABLE IF NOT EXISTS node_mqtt_probes(
    request_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL,
    device_uid TEXT NOT NULL, csr_hash TEXT NOT NULL, boot_id INTEGER NOT NULL,
    catalog_tag BLOB NOT NULL CHECK(length(catalog_tag)=8),
    permit_issued_at INTEGER NOT NULL, nonce TEXT NOT NULL, expires_at INTEGER NOT NULL,
    fingerprint TEXT UNIQUE, probe_ack_at INTEGER,
    prepare_hash TEXT, cutover_nonce TEXT, cutover_ack_at INTEGER, activated_at REAL,
    UNIQUE(deployment_id,operation_id));
CREATE UNIQUE INDEX IF NOT EXISTS node_mqtt_probe_candidate
    ON node_mqtt_probes(device_uid) WHERE activated_at IS NULL;
CREATE TABLE IF NOT EXISTS node_mqtt_resume_challenges(
    deployment_id TEXT NOT NULL, operation_id TEXT NOT NULL, node_id INTEGER NOT NULL,
    boot_id INTEGER NOT NULL, catalog_tag BLOB NOT NULL CHECK(length(catalog_tag)=8),
    nonce BLOB NOT NULL CHECK(length(nonce)=16), issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
    prepared BLOB NOT NULL, committed BLOB,
    PRIMARY KEY(deployment_id,operation_id));
'''

JOIN_ATTEMPT = '''SELECT p.*, t.node_id, t.previous_uid, t.config_hash, t.gateway_uid, t.actor,
    t.candidate_uid, t.state, t.issued_at, t.expires_at AS permit_expires_at
    FROM node_mqtt_probes p JOIN node_replacement_tickets t USING(deployment_id,operation_id)'''


def probe_topic(deployment, request_id):
    return f'modulinkr/v2/{deployment}/replacement-probe/{request_id}'


def current_binding(conn, deployment, publisher):
    return conn.execute('''SELECT device_uid FROM mqtt_bindings
        WHERE deployment_id=? AND publisher_id=? AND purpose='supernode_mqtt' ''', (deployment, publisher)).fetchone()


def reserved_candidate(conn, uid):
    return conn.execute('SELECT 1 FROM node_mqtt_probes WHERE device_uid=? AND activated_at IS NULL', (uid,)).fetchone()


def _probe(conn, deployment, operation):
    return conn.execute(JOIN_ATTEMPT + ' WHERE p.deployment_id=? AND p.operation_id=?', (deployment, operation)).fetchone()


def _require_incumbent(conn, deployment, publisher, previous, candidate):
    holder = current_binding(conn, deployment, publisher)
    if holder is None or holder[0] != previous or conn.execute(
            "SELECT 1 FROM mqtt_bindings WHERE device_uid=? AND purpose='supernode_mqtt'", (candidate,)).fetchone():
        raise ApiError(409, 'mqtt_binding_conflict')


def _require_unique_certificate(conn, uid, fingerprint, now):
    if conn.execute('''SELECT 1 FROM certificates WHERE device_uid=? AND purpose='supernode_mqtt'
        AND revoked_at IS NULL AND expires_at>? AND fingerprint<>?''', (uid, now, fingerprint)).fetchone():
        raise ApiError(409, 'mqtt_candidate_credential_conflict')


def _current_preparation(row, now):
    return (row['state'] == 'prepared' and row['issued_at'] == row['permit_issued_at']
            and row['issued_at'] <= now < min(row['expires_at'], row['permit_expires_at']))


def retire_expired_probes(conn, deployment, origin, candidate, operation, *, now):
    rows = conn.execute(JOIN_ATTEMPT + ''' WHERE p.deployment_id=? AND p.operation_id<>?
        AND (t.node_id=? OR t.candidate_uid=?) AND t.state IN ('prepared','expired') AND t.expires_at<=?''',
                        (deployment, operation, origin, candidate, now)).fetchall()
    for row in rows:
        if (row['activated_at'] is not None or row['expires_at'] > now or row['device_uid'] != row['candidate_uid']):
            raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
        _require_incumbent(conn, deployment, row['node_id'], row['previous_uid'], row['device_uid'])
        enrollment = conn.execute('SELECT signing_at FROM enrollments WHERE request_id=?',
                                  (row['request_id'],)).fetchone()
        if enrollment and signing_in_progress(enrollment['signing_at'], now):
            raise ApiError(409, 'enrollment_in_progress')
        fingerprint = row['fingerprint']
        if fingerprint is not None:
            changed = conn.execute('''UPDATE certificates SET revoked_at=COALESCE(revoked_at,?)
                WHERE fingerprint=? AND deployment_id=? AND device_uid=? AND purpose='supernode_mqtt' ''',
                                   (now, fingerprint, deployment, row['device_uid'])).rowcount
            if changed != 1:
                raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
        conn.execute('DELETE FROM node_mqtt_probes WHERE request_id=?', (row['request_id'],))


def reserve(conn, ticket, request_id, device_uid, config_hash, boot, catalog_tag, csr_hash, *, now):
    if (device_uid, config_hash) != (ticket['candidate_uid'], ticket['config_hash']):
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    deployment, operation = ticket['deployment_id'], ticket['operation_id']
    row = _probe(conn, deployment, operation)
    if row is not None and (request_id, device_uid, csr_hash) != (row['request_id'], row['device_uid'], row['csr_hash']):
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    if row is not None and row['activated_at'] is not None:
        holder = current_binding(conn, deployment, row['node_id'])
        if (boot, catalog_tag) != (row['boot_id'], row['catalog_tag']) or holder is None or holder[0] != device_uid:
            raise ApiError(409, 'mqtt_binding_conflict')
        return
    if ticket['state'] != 'prepared' or not ticket['issued_at'] <= now < ticket['expires_at']:
        raise ApiError(409, 'node_replacement_ticket_expired')
    _require_incumbent(conn, deployment, ticket['node_id'], ticket['previous_uid'], device_uid)
    expires_at = min(ticket['expires_at'], now + PROBE_TTL)
    if row is None:
        if reserved_candidate(conn, device_uid) or conn.execute(
                'SELECT 1 FROM node_mqtt_probes WHERE request_id=? UNION SELECT 1 FROM enrollments WHERE request_id=?',
                (request_id, request_id)).fetchone():
            raise ApiError(409, 'mqtt_candidate_reserved')
        _require_unique_certificate(conn, device_uid, '', now)
        conn.execute('''INSERT INTO node_mqtt_probes(request_id,deployment_id,operation_id,device_uid,csr_hash,boot_id,
            catalog_tag,permit_issued_at,nonce,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?)''',
            (request_id, deployment, operation, device_uid, csr_hash, boot, catalog_tag, ticket['issued_at'],
             secrets.token_hex(32), expires_at))
    elif boot < row['boot_id'] or (boot == row['boot_id'] and catalog_tag != row['catalog_tag']):
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    elif boot != row['boot_id'] or not _current_preparation(row, now):
        conn.execute('''UPDATE node_mqtt_probes SET boot_id=?,catalog_tag=?,permit_issued_at=?,nonce=?,expires_at=?,probe_ack_at=NULL,
            prepare_hash=NULL,cutover_nonce=NULL,cutover_ack_at=NULL WHERE request_id=?''',
            (boot, catalog_tag, ticket['issued_at'], secrets.token_hex(32), expires_at, request_id))


def register_certificate(conn, request_id, authorizer, deployment, uid, purpose, fingerprint, pem, *, now):
    row = conn.execute(JOIN_ATTEMPT + ' WHERE p.request_id=?', (request_id,)).fetchone()
    if (row is None or purpose != 'supernode_mqtt' or row['activated_at'] is not None or not _current_preparation(row, now)
            or (deployment, uid, authorizer) != (row['deployment_id'], row['device_uid'], row['gateway_uid'])):
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    if row['fingerprint'] not in (None, fingerprint):
        raise ApiError(409, 'mqtt_candidate_credential_conflict')
    _require_incumbent(conn, deployment, row['node_id'], row['previous_uid'], uid)
    _require_unique_certificate(conn, uid, fingerprint, now)
    conn.execute('UPDATE node_mqtt_probes SET fingerprint=? WHERE request_id=?', (fingerprint, request_id))
    conn.execute('UPDATE enrollments SET certificate=?,signing_at=NULL WHERE request_id=?', (pem, request_id))


def _challenge(row, *, cutover=False):
    fields = {key: row[key] for key in ('operation_id', 'request_id', 'deployment_id', 'device_uid',
                                        'boot_id', 'fingerprint', 'expires_at')}
    fields.update(publisher_id=row['node_id'], previous_device_uid=row['previous_uid'],
                  configuration_hash=row['config_hash'], catalog_tag=row['catalog_tag'].hex(),
                  nonce=row['cutover_nonce' if cutover else 'nonce'])
    if cutover:
        fields['prepare_hash'] = row['prepare_hash']
    return json.dumps(fields, sort_keys=True, separators=(',', ':')).encode('ascii')


def _encoded_challenge(row, *, cutover=False):
    return base64.b64encode(_challenge(row, cutover=cutover)).decode('ascii')


def offer(conn, deployment, operation, fingerprint, *, now):
    row = _probe(conn, deployment, operation)
    if row is None or row['fingerprint'] != fingerprint:
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    if row['activated_at'] is not None:
        return {'replacement_state': 'activated', 'replacement_activated_at': row['activated_at']}
    if not _current_preparation(row, now):
        raise ApiError(409, 'node_replacement_ticket_expired')
    return {'replacement_state': 'pending_probe', 'operation_id': operation,
            'probe_topic': probe_topic(deployment, row['request_id']), 'probe_expires_at': row['expires_at'],
            'probe_challenge': _encoded_challenge(row)}


def _require_provisional(conn, row, now):
    if row is None or not row['fingerprint'] or not _current_preparation(row, now) or row['activated_at'] is not None:
        raise ApiError(409, 'node_replacement_ticket_expired')
    _require_incumbent(conn, row['deployment_id'], row['node_id'], row['previous_uid'], row['device_uid'])
    _require_unique_certificate(conn, row['device_uid'], row['fingerprint'], now)
    cert = conn.execute('''SELECT certificate FROM certificates WHERE fingerprint=? AND deployment_id=? AND device_uid=?
        AND purpose='supernode_mqtt' AND revoked_at IS NULL AND expires_at>?''',
        (row['fingerprint'], row['deployment_id'], row['device_uid'], now)).fetchone()
    if cert is None:
        raise ApiError(409, 'mqtt_identity_required')
    return cert[0]


def _verify_proof(certificate, signature, message, error):
    try:
        key = x509.load_pem_x509_certificate(certificate.encode('ascii')).public_key()
        proof = base64.b64decode(signature, validate=True)
        if isinstance(key, rsa.RSAPublicKey):
            key.verify(proof, message, padding.PKCS1v15(), hashes.SHA256())
        elif isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(proof, message, ec.ECDSA(hashes.SHA256()))
        else:
            raise ValueError('unsupported_key')
    except (ValueError, InvalidSignature):
        raise ApiError(403, error) from None


def acknowledge(conn, deployment, operation, request_id, uid, config_hash, boot, signature, *, now, cutover=False):
    row = _probe(conn, deployment, operation)
    if row is None or (request_id, uid, config_hash, boot) != (
            row['request_id'], row['device_uid'], row['config_hash'], row['boot_id']):
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    certificate = _require_provisional(conn, row, now)
    if cutover and (row['probe_ack_at'] is None or row['prepare_hash'] is None):
        raise ApiError(409, 'node_mqtt_cutover_unprepared')
    payload = (CUTOVER_CONTEXT if cutover else PROBE_CONTEXT) + _challenge(row, cutover=cutover)
    _verify_proof(certificate, signature, payload, 'node_mqtt_probe_signature_invalid')
    if cutover:
        conn.execute('UPDATE node_mqtt_probes SET cutover_ack_at=COALESCE(cutover_ack_at,?) WHERE request_id=?', (now, request_id))
    else:
        conn.execute('UPDATE node_mqtt_probes SET probe_ack_at=COALESCE(probe_ack_at,?) WHERE request_id=?', (now, request_id))
    return {'state': 'cutover_acknowledged' if cutover else 'probe_acknowledged', 'operation_id': operation,
            'request_id': request_id, 'device_uid': uid, 'configuration_hash': config_hash, 'boot_id': boot}


def arm_cutover(conn, ticket, verified_prepare_packet, *, now):
    """Registra el reto tras generar la orden firmada de preparación del mismo intento."""
    deployment, operation = ticket['deployment_id'], ticket['operation_id']
    row = _probe(conn, deployment, operation)
    _require_provisional(conn, row, now)
    if row['probe_ack_at'] is None:
        raise ApiError(409, 'node_mqtt_probe_required')
    digest = hashlib.sha256(verified_prepare_packet).hexdigest()
    if row['prepare_hash'] is None:
        conn.execute('UPDATE node_mqtt_probes SET prepare_hash=?,cutover_nonce=? WHERE request_id=?',
                     (digest, secrets.token_hex(32), row['request_id']))
        row = _probe(conn, deployment, operation)
    elif row['prepare_hash'] != digest:
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    return {'cutover_challenge': _encoded_challenge(row, cutover=True),
            'probe_topic': probe_topic(deployment, row['request_id']), 'probe_expires_at': row['expires_at']}


def cutover_evidence(conn, ticket, request_id, uid, config_hash, boot, *, now):
    row = _probe(conn, ticket['deployment_id'], ticket['operation_id'])
    if row is None or (request_id, uid, config_hash, boot) != (
            row['request_id'], row['device_uid'], row['config_hash'], row['boot_id']):
        raise ApiError(409, 'node_mqtt_probe_scope_mismatch')
    if row['activated_at'] is None:
        _require_provisional(conn, row, now)
    if row['probe_ack_at'] is None:
        raise ApiError(409, 'node_mqtt_probe_required')
    nonce = bytes.fromhex(row['nonce'])[:16]
    if not any(nonce):
        raise ApiError(409, 'node_replacement_evidence_invalid')
    return BootChallenge(boot, bytes(row['catalog_tag']), nonce), row['activated_at']


def _resume_context(conn, ticket, request_id, uid, config_hash, evidence, now):
    if not conn.in_transaction:
        raise ValueError('node_mqtt_resume_requires_transaction')
    deployment, operation, origin = ticket['deployment_id'], ticket['operation_id'], ticket['node_id']
    row = _probe(conn, deployment, operation)
    if (row is None or row['activated_at'] is None or ticket['state'] != 'applied' or not ticket['committed']
            or (request_id, uid, config_hash) != (row['request_id'], row['device_uid'], ticket['config_hash'])
            or ticket['boot'] is None or evidence.boot_id < ticket['boot'] or evidence.catalog_tag != ticket['catalog']):
        raise ApiError(409, 'node_mqtt_resume_scope_mismatch')
    if now < ticket['expires_at'] or (evidence.boot_id == ticket['boot'] and evidence.nonce == ticket['nonce']):
        raise ApiError(409, 'node_mqtt_resume_not_ready')
    binding = conn.execute('''SELECT device_uid,generation FROM node_replacement_bindings
        WHERE deployment_id=? AND node_id=?''', (deployment, origin)).fetchone()
    mqtt = current_binding(conn, deployment, origin)
    if binding is None or tuple(binding) != (uid, ticket['generation']) or mqtt is None or mqtt[0] != uid:
        raise ApiError(409, 'node_replacement_incumbent_changed')
    certificate = conn.execute('''SELECT certificate,expires_at FROM certificates
        WHERE fingerprint=? AND deployment_id=? AND device_uid=? AND purpose='supernode_mqtt'
          AND revoked_at IS NULL AND expires_at>?''', (row['fingerprint'], deployment, uid, now)).fetchone()
    if certificate is None:
        raise ApiError(409, 'mqtt_identity_required')
    _require_unique_certificate(conn, uid, row['fingerprint'], now)
    resume = conn.execute('''SELECT * FROM node_mqtt_resume_challenges WHERE deployment_id=? AND operation_id=?''',
                          (deployment, operation)).fetchone()
    return row, certificate, resume


def _same_resume(resume, evidence):
    return (resume['boot_id'], resume['catalog_tag'], resume['nonce']) == (
        evidence.boot_id, evidence.catalog_tag, evidence.nonce)


def resume_pending(conn, deployment, origin, now):
    return conn.execute('''SELECT 1 FROM node_mqtt_resume_challenges r
        JOIN node_replacement_tickets t USING(deployment_id,operation_id)
        JOIN node_replacement_bindings b ON b.deployment_id=t.deployment_id AND b.node_id=t.node_id
            AND b.device_uid=t.candidate_uid AND b.generation=t.generation
        WHERE r.deployment_id=? AND r.node_id=? AND r.expires_at>? LIMIT 1''',
        (deployment, origin, now)).fetchone() is not None


def prepare_resume(conn, ticket, request_id, uid, config_hash, evidence, issue, *, now, ttl):
    row, certificate, resume = _resume_context(conn, ticket, request_id, uid, config_hash, evidence, now)
    if resume is not None:
        if now < resume['expires_at']:
            if not resume['issued_at'] <= now or not _same_resume(resume, evidence):
                raise ApiError(409, 'node_mqtt_resume_in_progress')
            return bytes(resume['prepared']), row['fingerprint']
        if evidence.boot_id < resume['boot_id'] or _same_resume(resume, evidence):
            raise ApiError(409, 'node_mqtt_resume_evidence_stale')
    if conn.execute('''SELECT 1 FROM node_replacement_tickets WHERE deployment_id=? AND node_id=?
        AND state='prepared' AND operation_id<>? AND expires_at>?''',
        (ticket['deployment_id'], ticket['node_id'], ticket['operation_id'], now)).fetchone():
        raise ApiError(409, 'node_replacement_ticket_conflict')
    expires = min(now + ttl, int(certificate[1]))
    if expires - now <= 1:
        raise ApiError(409, 'mqtt_identity_required')
    prepared = issue(expires)
    conn.execute('''INSERT INTO node_mqtt_resume_challenges
        (deployment_id,operation_id,node_id,boot_id,catalog_tag,nonce,issued_at,expires_at,prepared)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(deployment_id,operation_id) DO UPDATE SET
            boot_id=excluded.boot_id,catalog_tag=excluded.catalog_tag,nonce=excluded.nonce,issued_at=excluded.issued_at,
            expires_at=excluded.expires_at,prepared=excluded.prepared,committed=NULL''',
        (ticket['deployment_id'], ticket['operation_id'], ticket['node_id'], evidence.boot_id, evidence.catalog_tag,
         evidence.nonce, now, expires, prepared))
    return prepared, row['fingerprint']


def commit_resume(conn, ticket, request_id, uid, config_hash, evidence, signature, issue, *, now):
    _, certificate, resume = _resume_context(conn, ticket, request_id, uid, config_hash, evidence, now)
    if resume is None or not resume['issued_at'] <= now < resume['expires_at'] or not _same_resume(resume, evidence):
        raise ApiError(409, 'node_mqtt_resume_evidence_stale')
    _verify_proof(certificate[0], signature, RESUME_CONTEXT + bytes(resume['prepared']),
                  'node_mqtt_resume_signature_invalid')
    if resume['committed'] is not None:
        return bytes(resume['committed'])
    if resume['expires_at'] - now <= 1:
        raise ApiError(409, 'node_mqtt_resume_evidence_stale')
    committed = issue(resume['expires_at'])
    conn.execute('UPDATE node_mqtt_resume_challenges SET committed=? WHERE deployment_id=? AND operation_id=?',
                 (committed, ticket['deployment_id'], ticket['operation_id']))
    return committed


def activate(conn, ticket, verified_prepare_packet, boot, *, now):
    """Se ejecuta dentro de la transacción que registra el COMMIT firmado."""
    if not conn.in_transaction:
        raise ValueError('node_mqtt_cutover_requires_transaction')
    deployment, operation = ticket['deployment_id'], ticket['operation_id']
    row = _probe(conn, deployment, operation)
    _require_provisional(conn, row, now)
    if (row['probe_ack_at'] is None or row['cutover_ack_at'] is None or row['boot_id'] != boot
            or row['prepare_hash'] != hashlib.sha256(verified_prepare_packet).hexdigest()):
        raise ApiError(409, 'node_mqtt_cutover_ack_required')
    publisher, previous, candidate = row['node_id'], row['previous_uid'], row['device_uid']
    moved = conn.execute("UPDATE mqtt_bindings SET device_uid=? WHERE deployment_id=? AND publisher_id=? "
                         "AND purpose='supernode_mqtt' AND device_uid=?", (candidate, deployment, publisher, previous))
    if moved.rowcount != 1:
        raise ApiError(409, 'mqtt_binding_conflict')
    conn.execute("UPDATE certificates SET revoked_at=? WHERE deployment_id=? AND device_uid=? "
                 "AND purpose='supernode_mqtt' AND revoked_at IS NULL", (now, deployment, previous))
    conn.execute('DELETE FROM mqtt_delegations WHERE deployment_id=? AND (supernode_uid=? OR owner_uid=?)',
                 (deployment, previous, previous))
    conn.execute("UPDATE mqtt_address_assignments SET state='cancelled' WHERE deployment_id=? AND device_uid=? "
                 "AND state IN ('prepared','expired')", (deployment, previous))
    conn.execute('UPDATE node_mqtt_probes SET activated_at=? WHERE request_id=?', (now, row['request_id']))
