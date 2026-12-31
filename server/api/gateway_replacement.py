"""Preparación y activación de una nueva identidad física con el mismo despliegue."""
from __future__ import annotations

import base64
from binascii import Error as Base64Error
import hashlib
import hmac
import json
import math
import re
import secrets
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .equipment_authority import issuer_response
from .errors import ApiError
from .identities import gateway_uid_for_deployment, latest_gateway_replacement, valid_uid
from .issuer import validate_certificate, validate_request
from .mqtt_policy import policy_applied

PROOF_CONTEXT = b'modulinkr-gateway-replacement-v1\0'
REPLACEMENT_SECONDS = 1800
OPERATION_ID = re.compile(r'[0-9a-f]{32}')
PURPOSES = ('gateway_api', 'gateway_mqtt')
COLUMNS = ('operation_id', 'deployment_id', 'previous_device_uid', 'device_uid')


class ReplacementIdentity(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    operation_id: str
    deployment_id: str
    previous_device_uid: str
    device_uid: str

class ReplacementPreparation(ReplacementIdentity):
    api_csr: str = Field(min_length=1, max_length=16_384)
    mqtt_csr: str = Field(min_length=1, max_length=16_384)


class ReplacementActivation(ReplacementIdentity):
    api_signature: str = Field(min_length=1, max_length=1024)
    mqtt_signature: str = Field(min_length=1, max_length=1024)


def parse_input(raw, model):
    try:
        value = model.model_validate_json(raw)
    except ValidationError:
        raise ApiError(422, 'gateway_replacement_request_invalid') from None
    if (OPERATION_ID.fullmatch(value.operation_id) is None
            or not all(valid_uid(getattr(value, name)) for name in COLUMNS[1:])):
        raise ApiError(422, 'gateway_replacement_request_invalid')
    return value


def scope(value):
    return {name: getattr(value, name) for name in COLUMNS}


def select_operation(conn, value):
    row = conn.execute('SELECT * FROM gateway_replacements WHERE operation_id=?',
                       (value.operation_id,)).fetchone()
    if row is not None and any(row[name] != getattr(value, name) for name in COLUMNS[1:]):
        raise ApiError(409, 'gateway_replacement_operation_conflict')
    return row


def validate_pending(row, now):
    if row['state'] == 'expired' or (row['state'] == 'prepared' and row['expires_at'] <= now):
        raise ApiError(409, 'gateway_replacement_expired')


def public_key(csr):
    return csr.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)


def verify_active_operation(conn, value):
    latest = latest_gateway_replacement(conn, value.deployment_id)
    if latest is None or latest[0] != value.operation_id:
        raise ApiError(409, 'gateway_replacement_identity_changed')


def _activated_gateway_rows(conn, deployment):
    return conn.execute('''SELECT operation_id,previous_device_uid,device_uid,activated_at
        FROM gateway_replacements WHERE deployment_id=? AND state='activated' ORDER BY rowid''',
                        (deployment,)).fetchall()


def _radio_recovery_lineage_base(conn, deployment):
    return conn.execute('''SELECT anchor_operation_id,predecessor_roots FROM gateway_recovery_lineage_bases
        WHERE deployment_id=?''', (deployment,)).fetchone()


def _validate_radio_lineage_base(deployment, anchor_operation, predecessor_roots, rows):
    if (not valid_uid(deployment) or not isinstance(anchor_operation, str)
            or not OPERATION_ID.fullmatch(anchor_operation) or anchor_operation == '0' * 32
            or not isinstance(predecessor_roots, (list, tuple)) or not 1 <= len(predecessor_roots) <= 0xFFFFFFFF
            or predecessor_roots[0] != deployment or not all(valid_uid(uid) for uid in predecessor_roots)
            or any(left == right for left, right in zip(predecessor_roots, predecessor_roots[1:]))
            or not rows):
        raise ApiError(409, 'gateway_recovery_lineage_incomplete')
    operation, incumbent, target, activated_at = rows[0]
    if ((operation, incumbent) != (anchor_operation, deployment) or not valid_uid(target)
            or type(activated_at) not in (int, float)
            or not math.isfinite(activated_at) or not 0 < activated_at):
        raise ApiError(409, 'gateway_recovery_lineage_incomplete')
    return json.dumps(predecessor_roots, separators=(',', ':'))


def install_radio_recovery_lineage(conn, deployment, anchor_operation, predecessor_roots):
    """Registra el linaje ya verificado dentro de la transacción de recuperación."""
    if not conn.in_transaction:
        raise ApiError(409, 'gateway_recovery_lineage_incomplete')
    rows = _activated_gateway_rows(conn, deployment)
    canonical = _validate_radio_lineage_base(deployment, anchor_operation, predecessor_roots, rows)
    stored = _radio_recovery_lineage_base(conn, deployment)
    if stored is not None:
        if tuple(stored) != (anchor_operation, canonical):
            raise ApiError(409, 'gateway_recovery_lineage_incomplete')
        return
    used = conn.execute('''SELECT 1 FROM gateway_recovery_operators WHERE deployment_id=?
        UNION ALL SELECT 1 FROM gateway_recovery_transitions WHERE deployment_id=?
        UNION ALL SELECT 1 FROM gateway_recovery_radio_generations WHERE deployment_id=?
        UNION ALL SELECT 1 FROM gateway_recovery_issues WHERE deployment_id=?
        UNION ALL SELECT 1 FROM gateway_recovery_enrollments WHERE deployment_id=? LIMIT 1''',
                       (deployment,) * 5).fetchone()
    if used is not None:
        raise ApiError(409, 'gateway_recovery_lineage_incomplete')
    conn.execute('''INSERT INTO gateway_recovery_lineage_bases(deployment_id,anchor_operation_id,predecessor_roots)
        VALUES(?,?,?)''', (deployment, anchor_operation, canonical))


def _radio_recovery_lineage(conn, deployment):
    rows = _activated_gateway_rows(conn, deployment)
    base = _radio_recovery_lineage_base(conn, deployment)
    roots = [deployment]
    anchor = None
    physical_operation = None
    if base is not None:
        anchor, encoded_roots = base
        if type(encoded_roots) is not str:
            raise ApiError(409, 'gateway_recovery_lineage_incomplete')
        try:
            roots = json.loads(encoded_roots)
        except (ValueError, RecursionError):
            raise ApiError(409, 'gateway_recovery_lineage_incomplete') from None
        if _validate_radio_lineage_base(deployment, anchor, roots, rows) != encoded_roots:
            raise ApiError(409, 'gateway_recovery_lineage_incomplete')
    for operation, incumbent, replacement, _ in rows:
        if operation == anchor:
            if replacement != roots[-1]:
                roots.append(replacement)
                physical_operation = operation
            continue
        if incumbent != roots[-1] or not valid_uid(replacement):
            raise ApiError(409, 'gateway_recovery_lineage_incomplete')
        if replacement != incumbent:
            roots.append(replacement)
            physical_operation = operation
    return physical_operation or (rows[-1][0] if rows else None), roots


def current_radio_recovery_generation(conn, deployment, target):
    _, roots = _radio_recovery_lineage(conn, deployment)
    if roots[-1] != target:
        raise ApiError(409, 'gateway_recovery_target_changed')
    generation = len(roots) - 1
    if generation > 0xFFFFFFFF:
        raise ApiError(409, 'gateway_recovery_generation_invalid')
    return generation


def _active_radio_recovery_roots(conn, deployment, operation, target):
    latest, roots = _radio_recovery_lineage(conn, deployment)
    if latest is None or latest != operation or roots[-1] != target:
        raise ApiError(409, 'gateway_recovery_target_changed')
    return roots


def radio_recovery_invitation_target(conn, deployment, operation, target):
    roots = _active_radio_recovery_roots(conn, deployment, operation, target)
    generation = len(roots) - 1
    if not 1 <= generation <= 0xFFFFFFFF:
        raise ApiError(409, 'gateway_recovery_generation_invalid')
    return roots[-2], generation


def committed_radio_recovery_digest(conn, deployment, operation, generation):
    generation_digest, operation_digest = conn.execute('''SELECT
        (SELECT radio_key_digest FROM gateway_recovery_radio_generations WHERE deployment_id=? AND generation=?),
        (SELECT radio_key_digest FROM gateway_recovery_transitions WHERE deployment_id=? AND operation_id=?)''',
        (deployment, generation, deployment, operation)).fetchone()
    if generation_digest is None and operation_digest is None:
        return None
    if (type(generation_digest) is not bytes or len(generation_digest) != 32
            or type(operation_digest) is not bytes or not hmac.compare_digest(generation_digest, operation_digest)):
        raise ApiError(409, 'gateway_recovery_transition_conflict')
    return generation_digest.hex()


def inspect_radio_recovery(registry, raw):
    try:
        request = json.loads(raw)
        if not isinstance(request, dict) or set(request) != {'deployment_id', 'device_uid', 'operation_id'}:
            raise ValueError()
        deployment, target, operation = (request[key] for key in ('deployment_id', 'device_uid', 'operation_id'))
        if (not valid_uid(deployment) or not valid_uid(target) or not isinstance(operation, str)
                or not OPERATION_ID.fullmatch(operation) or operation == '0' * 32):
            raise ValueError()
    except ValueError:
        raise ApiError(422, 'gateway_replacement_request_invalid') from None

    with registry.connection() as conn:
        conn.execute('BEGIN')
        previous, generation = radio_recovery_invitation_target(conn, deployment, operation, target)
        authority = conn.execute('SELECT public_key FROM node_replacement_authorities WHERE deployment_id=?',
                                 (deployment,)).fetchone()
        if (authority is None or type(authority[0]) is not bytes or len(authority[0]) != 65 or authority[0][0] != 4):
            raise ApiError(409, 'gateway_recovery_authority_invalid')
        committed_digest = committed_radio_recovery_digest(conn, deployment, operation, generation)
    return {'previous_device_uid': previous, 'generation': generation, 'authority_public_key': authority[0].hex(),
            'committed_radio_key_sha256': committed_digest}


def radio_recovery_generation(conn, deployment, operation, target, previous, previous_generation):
    roots = _active_radio_recovery_roots(conn, deployment, operation, target)
    generation = len(roots) - 1
    if not 0 <= previous_generation < generation <= 0xFFFFFFFF or roots[previous_generation] != previous:
        raise ApiError(409, 'gateway_recovery_generation_invalid')
    return generation


def previous_gateway_keys(conn, value):
    rows = conn.execute('''SELECT certificate FROM certificates WHERE deployment_id=? AND device_uid=?
                           AND purpose IN ('gateway_api','gateway_mqtt','gateway_probe_mqtt')''',
                        (value.deployment_id, value.previous_device_uid))
    return {public_key(x509.load_pem_x509_certificate(row[0].encode('ascii'))) for row in rows}


def reserve(registry, value, digests, keys, now):
    with registry.connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = select_operation(conn, value)
        if row is not None:
            validate_pending(row, now)
            if row['state'] == 'activated':
                verify_active_operation(conn, value)
            if (row['api_csr_hash'], row['mqtt_csr_hash']) != digests:
                raise ApiError(409, 'gateway_replacement_operation_conflict')
            return row
        if gateway_uid_for_deployment(conn, value.deployment_id) != value.previous_device_uid:
            raise ApiError(409, 'gateway_replacement_identity_changed')
        if not conn.execute('''SELECT 1 FROM certificates
                WHERE deployment_id=? AND device_uid=? AND purpose='gateway_api' LIMIT 1''',
                            (value.deployment_id, value.previous_device_uid)).fetchone():
            raise ApiError(404, 'gateway_replacement_previous_unknown')
        if value.device_uid != value.previous_device_uid and conn.execute('''
                SELECT 1 FROM certificates WHERE device_uid=?
                    AND purpose IN ('gateway_api','gateway_mqtt','gateway_probe_mqtt') LIMIT 1
                ''', (value.device_uid,)).fetchone():
            raise ApiError(409, 'gateway_replacement_target_reserved')
        if keys & previous_gateway_keys(conn, value):
            raise ApiError(409, 'gateway_replacement_key_already_registered')
        conn.execute("UPDATE gateway_replacements SET state='expired' WHERE state='prepared' AND expires_at<=?", (now,))
        if conn.execute('''SELECT 1 FROM gateway_replacements
                WHERE state='prepared' AND (deployment_id=? OR device_uid=?) LIMIT 1''',
                        (value.deployment_id, value.device_uid)).fetchone():
            raise ApiError(409, 'gateway_replacement_pending')

        expires_at = int(now + REPLACEMENT_SECONDS)
        challenge_data = {**scope(value), 'api_csr_hash': digests[0], 'mqtt_csr_hash': digests[1],
                          'expires_at': expires_at, 'nonce': secrets.token_hex(32)}
        challenge = base64.b64encode(json.dumps(challenge_data, sort_keys=True,
                                               separators=(',', ':')).encode('ascii')).decode('ascii')
        conn.execute('''INSERT INTO gateway_replacements (
                operation_id, deployment_id, previous_device_uid, device_uid,
                api_csr_hash, mqtt_csr_hash, challenge, expires_at
            ) VALUES (?,?,?,?,?,?,?,?)''', (*scope(value).values(), *digests, challenge, expires_at))
        return select_operation(conn, value)


def activation_receipt(settings, value, row):
    activated = row['activated_at']
    return {**scope(value), 'activated_at': activated,
            'state': 'completed' if policy_applied(settings, confirmed_revocations=True, since=activated)
            else 'broker_pending'}


def prepare_replacement(registry, settings, issuer, value, *, clock=time.time):
    api_csr, mqtt_csr = (validate_request(pem, value.device_uid, purpose) for pem, purpose in
                         zip((value.api_csr, value.mqtt_csr), PURPOSES, strict=True))
    keys = {public_key(api_csr), public_key(mqtt_csr)}
    if len(keys) != 2:
        raise ApiError(422, 'gateway_replacement_keys_must_differ')
    digests = tuple(hashlib.sha256(pem.encode('utf-8')).hexdigest() for pem in (value.api_csr, value.mqtt_csr))
    row = reserve(registry, value, digests, keys, clock())
    if row['state'] == 'activated':
        return activation_receipt(settings, value, row)
    if row['api_certificate'] is None:
        api_pem = issuer.issue(value.api_csr, value.device_uid, PURPOSES[0])
        validate_certificate(api_pem, api_csr, value.device_uid, PURPOSES[0])
        mqtt_pem = issuer.issue(value.mqtt_csr, value.device_uid, PURPOSES[1])
        validate_certificate(mqtt_pem, mqtt_csr, value.device_uid, PURPOSES[1])
        with registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = select_operation(conn, value)
            validate_pending(row, clock())
            conn.execute('''UPDATE gateway_replacements SET api_certificate=?, mqtt_certificate=?
                           WHERE operation_id=? AND state='prepared' AND api_certificate IS NULL''',
                         (api_pem, mqtt_pem, value.operation_id))
            row = select_operation(conn, value)
    if row['state'] == 'activated':
        return activation_receipt(settings, value, row)
    return {**scope(value), 'state': 'prepared', 'challenge': row['challenge'], 'expires_at': row['expires_at'],
            'api_certificate': row['api_certificate'], 'mqtt_certificate': row['mqtt_certificate'],
            'api_issuer_root': issuer_response(settings, row['api_certificate'])['issuer_root'],
            'mqtt_issuer_root': issuer_response(settings, row['mqtt_certificate'])['issuer_root']}


def verify_proof(certificate, encoded_signature, challenge, purpose):
    try:
        signature = base64.b64decode(encoded_signature, validate=True)
        message = PROOF_CONTEXT + purpose.encode('ascii') + b'\0' + base64.b64decode(challenge, validate=True)
        cert = x509.load_pem_x509_certificate(certificate.encode('ascii'))
        key = cert.public_key()
        if isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        else:
            key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())
        return cert
    except (ValueError, Base64Error, InvalidSignature):
        raise ApiError(403, 'gateway_replacement_proof_invalid') from None


def activate_replacement(registry, settings, value, *, clock=time.time):
    with registry.connection() as conn:
        row = select_operation(conn, value)
        if row is None:
            raise ApiError(404, 'gateway_replacement_unknown')
        validate_pending(row, clock())
        if row['api_certificate'] is None:
            raise ApiError(409, 'gateway_replacement_credentials_pending')

    api_cert = verify_proof(row['api_certificate'], value.api_signature, row['challenge'], PURPOSES[0])
    mqtt_cert = verify_proof(row['mqtt_certificate'], value.mqtt_signature, row['challenge'], PURPOSES[1])
    with registry.connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        now = clock()
        row = select_operation(conn, value)
        validate_pending(row, now)
        current = gateway_uid_for_deployment(conn, value.deployment_id)
        if row['state'] == 'activated':
            verify_active_operation(conn, value)
        if row['state'] == 'prepared':
            if current != value.previous_device_uid:
                raise ApiError(409, 'gateway_replacement_identity_changed')
            if not all(cert.not_valid_before_utc.timestamp() <= now < cert.not_valid_after_utc.timestamp()
                       for cert in (api_cert, mqtt_cert)):
                raise ApiError(409, 'gateway_replacement_credentials_expired')

            if {public_key(api_cert), public_key(mqtt_cert)} & previous_gateway_keys(conn, value):
                raise ApiError(409, 'gateway_replacement_key_already_registered')

            conn.execute('''DELETE FROM mqtt_bindings WHERE deployment_id=? AND device_uid=?
                AND purpose IN ('gateway_mqtt','gateway_probe_mqtt')''',
                         (value.deployment_id, value.previous_device_uid))
            if conn.execute('''SELECT 1 FROM mqtt_bindings WHERE
                    (deployment_id=? AND purpose='gateway_mqtt') OR
                    (device_uid=? AND purpose IN ('gateway_mqtt','gateway_probe_mqtt')) LIMIT 1''',
                            (value.deployment_id, value.device_uid)).fetchone():
                raise ApiError(409, 'gateway_replacement_mqtt_binding_conflict')

            # La reinstalación conserva el UID. Se retiran solo los certificados que ya existían.
            conn.execute('''UPDATE certificates SET revoked_at=? WHERE deployment_id=? AND device_uid=?
                AND revoked_at IS NULL AND purpose IN ('gateway_api','gateway_mqtt','gateway_probe_mqtt')''',
                         (now, value.deployment_id, value.previous_device_uid))
            for cert, purpose, pem in zip((api_cert, mqtt_cert), PURPOSES,
                                          (row['api_certificate'], row['mqtt_certificate']), strict=True):
                conn.execute('INSERT INTO certificates VALUES (?,?,?,?,?,?,?,NULL)', (
                    cert.fingerprint(hashes.SHA256()).hex(), str(cert.serial_number), value.device_uid,
                    value.deployment_id, purpose, pem, cert.not_valid_after_utc.timestamp()))
            conn.execute("INSERT INTO mqtt_bindings VALUES (?,'gateway_mqtt',?,255)",
                         (value.device_uid, value.deployment_id))
            conn.execute("UPDATE gateway_replacements SET state='activated',activated_at=? WHERE operation_id=?",
                         (now, value.operation_id))
            row = select_operation(conn, value)

    return activation_receipt(settings, value, row)
