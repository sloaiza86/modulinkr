"""Comprobación de capturas y recuperación autorizada de configuraciones de nodo."""
from __future__ import annotations

import base64
import binascii
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3
import struct
import time
from typing import Annotated
import uuid

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.x509.oid import NameOID
from fastapi import APIRouter, HTTPException, Path, Request

import cloud_runtime
from cloud_client import CloudError
import identity
from identity_api import COOKIE, ensure_origin, response
from keycloak_auth import AuthenticationError
from mesh_config import public_configuration_hash
import netstatus
from node_config_outbox import MAX_CONFIG_BYTES, OUTBOX_TABLE, NodeConfigOutbox, OutboxError
import node_replacement_mqtt
import node_replacement_radio
import protocol
import setup_state
from user_management_api import current_access, session_error
from node_remote_backup import RemoteBackupError, RemoteNodeBackups, Target
from sqlite_contention import gateway_connect

MAX_REQUEST_BYTES = 40_960
UID = re.compile(r'[0-9a-f]{12}')
OPERATION = re.compile(r'[0-9a-f]{32}')
DIGEST = re.compile(r'[0-9a-f]{64}')
BACKUP_REVISION_FIELDS = ('revision', 'device_uid', 'operation_id', 'configuration_hash')
REPLACEMENT_CONFLICT = 'node_configuration_replacement_conflict'
TRIAL_AUTHORITY = re.compile(r'04[0-9a-f]{128}')
TRIAL_SCOPE = struct.Struct('<BB6s6sB6s6s16sIII32s')
TRIAL_EVIDENCE = struct.Struct('<I8s16s')
TRIAL_SIGNATURE_BYTES = 64
TRIAL_PERMIT_BYTES = TRIAL_SCOPE.size + TRIAL_SIGNATURE_BYTES
TRIAL_CONTEXT = b'ModuLinkr node replacement ticket v1\0'
MQTT_SCOPE_FIELDS = {'device_uid', 'configuration', 'request_id', 'boot_id'}
MQTT_RESUME_FIELDS = MQTT_SCOPE_FIELDS | {'catalog_tag', 'nonce'}
MQTT_NETWORK_REQUIRED = 'node_configuration_replacement_network_confirmation_required'
MQTT_RESPONSE_INVALID = 'node_mqtt_replacement_response_invalid'
NodeId = Annotated[int, Path(ge=1, le=254)]
Revision = Annotated[int, Path(ge=1, le=2**63 - 1)]
OperationId = Annotated[str, Path(pattern=r'^[0-9a-f]{32}$')]


def valid_uid(value):
    return isinstance(value, str) and value != '000000000000' and UID.fullmatch(value) is not None


def sync_queue():
    return NodeConfigOutbox(netstatus.DB_PATH)


@contextmanager
def database(*, write=False):
    try:
        with closing(gateway_connect(netstatus.DB_PATH, timeout=2)) as conn, conn:
            if write:
                conn.execute('PRAGMA synchronous=FULL')
                conn.execute('BEGIN IMMEDIATE')
            yield conn
    except sqlite3.Error:
        raise HTTPException(503, 'node_configuration_queue_unavailable') from None


def require_binding(conn, node_id, device_uid):
    binding = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?',
                           (node_id,)).fetchone()
    if binding != (device_uid, 0):
        raise HTTPException(409, 'node_configuration_device_mismatch')


def require_no_cutover(conn, node_id):
    if identity.node_replacement_cutover_intent(conn, node_id) is not None:
        raise HTTPException(409, REPLACEMENT_CONFLICT)


def validate_identity(config, scope, node_id, device_uid):
    node = config.get('node') if isinstance(config, dict) else None
    if (not isinstance(node, dict) or type(node.get('id')) is not int or node['id'] != node_id
            or node.get('deployment_id') != scope or node.get('device_uid', device_uid) != device_uid
            or config.get('schema_version') != '3.8'):
        raise HTTPException(409, 'node_configuration_scope_mismatch')


def payload_json(text):
    if not isinstance(text, str):
        raise HTTPException(422, 'node_configuration_invalid')
    try:
        raw = text.encode('utf-8')
        if len(raw) > MAX_CONFIG_BYTES:
            raise HTTPException(413, 'node_configuration_too_large')
        return json.loads(text), hashlib.sha256(raw).hexdigest(), public_configuration_hash(text)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise HTTPException(422, 'node_configuration_invalid') from None


def cloud_path(node_id):
    return f'node-configurations/{node_id}/revisions'


def replacement_recorded(conn, node_id, uid, previous_uid):
    rows = conn.execute('''SELECT uid,replaced_uid FROM identity_resolutions WHERE origin=?
                           ORDER BY id DESC''', (node_id,))
    for accepted_uid, retired_uid in rows:
        if accepted_uid != uid:
            return False
        if retired_uid is None:
            continue
        if not valid_uid(retired_uid) or retired_uid == uid:
            return False
        if retired_uid == previous_uid:
            return True
        uid = retired_uid
    return False


def open_replacement(conn, node_id, operation_id, uid, owner):
    scope = cloud_runtime.deployment_id()
    replacement = identity.node_replacement(conn, operation_id)
    if (replacement is None or replacement.origin != node_id or replacement.deployment_id != scope
            or replacement.uid != uid or replacement.owner != owner):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    current = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (node_id,)).fetchone()
    if current != (replacement.previous_uid,):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return replacement


def latest_replacement_revision(node_id, bearer):
    result = cloud_runtime.request('GET', cloud_path(node_id), params={'limit': 1}, bearer=bearer)
    records = checked_revisions(result, node_id)
    return records[0] if records else None


def eligible_replacement_revision(conn, replacement, revision):
    return revision is not None and (revision['device_uid'] == replacement.previous_uid
        or replacement_recorded(conn, replacement.origin, replacement.previous_uid, revision['device_uid']))


def backup_revision_matches(expected, actual):
    if expected is None or actual is None:
        return expected is actual
    return all(expected[key] == actual[key] for key in BACKUP_REVISION_FIELDS)


def require_prepared_backup(preparation, latest):
    expected = None
    if preparation.previous_revision != 0:
        expected = {'revision': preparation.previous_revision, 'device_uid': preparation.revision_uid,
                    'operation_id': preparation.revision_operation_id,
                    'configuration_hash': preparation.revision_configuration_hash}
    if not backup_revision_matches(expected, latest):
        raise HTTPException(409, 'node_configuration_revision_conflict')


def _displaced_mqtt_candidate(conn, node_id, deployment, previous, uid, owner):
    replacement = identity.reserved_node_replacement(conn, node_id)
    if replacement is None or replacement.uid == uid:
        return None
    open_replacement(conn, node_id, replacement.operation_id, replacement.uid, owner)
    require_no_cutover(conn, node_id)
    if (replacement.deployment_id, replacement.previous_uid) != (deployment, previous):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    prep = identity.node_replacement_preparation(conn, replacement.operation_id)
    if prep is None or prep.node_type != 'super_node':
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    recovery = _mqtt_checkpoint(conn, replacement, prep, _mqtt_gateway(conn), applied=False)
    if recovery.attempt is None:
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return recovery


def reserve_replacement(node_id, value, bearer, owner):
    uid, previous = value['device_uid'], value['previous_device_uid']
    if not valid_uid(previous) or previous == uid:
        raise HTTPException(422, 'node_configuration_invalid')
    scope = cloud_runtime.deployment_id()
    with database() as conn:
        displaced = _displaced_mqtt_candidate(conn, node_id, scope, previous, uid, owner)
    if displaced is not None:
        remote = _mqtt_remote_state(displaced, bearer)
        if (remote.get('state') != 'expired' or remote.get('is_current') is not False
                or remote.get('commit_digest', '') is not None):
            raise HTTPException(409, REPLACEMENT_CONFLICT)
    with database(write=True) as conn:
        try:
            if cloud_runtime.deployment_id() != scope:
                raise ValueError()
            if displaced is not None:
                if _displaced_mqtt_candidate(conn, node_id, scope, previous, uid, owner) != displaced:
                    raise ValueError()
                identity.cancel_node_replacement(conn, displaced.replacement)
            replacement = identity.reserve_node_replacement(conn, origin=node_id, deployment_id=scope,
                                                            previous_uid=previous, uid=uid, owner=owner)
            preparation = identity.node_replacement_preparation(conn, replacement.operation_id)
            if preparation and has_usb_event(conn, node_id, uid, replacement.operation_id,
                                             preparation.config_hash, 'reverted'):
                identity.cancel_node_replacement(conn, replacement)
                replacement = identity.reserve_node_replacement(conn, origin=node_id, deployment_id=scope,
                                                                previous_uid=previous, uid=uid, owner=owner)
        except ValueError:
            raise HTTPException(409, REPLACEMENT_CONFLICT) from None
    available = True
    try:
        latest = latest_replacement_revision(node_id, bearer)
    except CloudError as error:
        if error.status in (401, 403):
            raise
        available, latest = False, None
    with database() as conn:
        open_replacement(conn, node_id, replacement.operation_id, uid, owner)
        revision = latest if eligible_replacement_revision(conn, replacement, latest) else None
        requested = usb_write_requested(conn, replacement)
    return {'state': 'reserved', 'operation_id': replacement.operation_id, 'revision': revision,
            'server_available': available, 'write_requested': requested}


def usb_write_requested(conn, replacement):
    code = 'node.config.usb.requested'
    event_id = uuid.uuid5(uuid.UUID(hex=replacement.operation_id), code).hex
    return conn.execute('''SELECT 1 FROM operational_events WHERE event_id=? AND origin=?
        AND device_uid=? AND code=?''', (event_id, replacement.origin, replacement.uid, code)).fetchone() is not None


def restore_replacement(node_id, operation_id, value, bearer, owner):
    uid, expected = value['device_uid'], value['expected_backup']
    revision = expected['revision']
    with database() as conn:
        replacement = open_replacement(conn, node_id, operation_id, uid, owner)
        require_no_cutover(conn, node_id)
    latest = latest_replacement_revision(node_id, bearer)
    with database() as conn:
        open_replacement(conn, node_id, operation_id, uid, owner)
        if not backup_revision_matches(expected, latest) or not latest['credentials_complete']:
            raise HTTPException(409, 'node_configuration_revision_conflict')
        if not eligible_replacement_revision(conn, replacement, latest):
            raise HTTPException(409, 'node_configuration_device_mismatch')

    metadata, config = restored_configuration(node_id, expected, replacement.deployment_id, bearer)
    with database() as conn:
        open_replacement(conn, node_id, operation_id, uid, owner)
        require_no_cutover(conn, node_id)
        if not eligible_replacement_revision(conn, replacement, metadata):
            raise HTTPException(409, 'node_configuration_revision_conflict')
    return replacement_configuration(revision, uid, metadata['device_uid'], config)


def prepare_replacement(node_id, operation_id, value, bearer, owner):
    uid, expected = value['device_uid'], value['expected_backup']
    with database() as conn:
        replacement = open_replacement(conn, node_id, operation_id, uid, owner)
        require_no_cutover(conn, node_id)
    config, _, _ = payload_json(value['configuration'])
    node = config.get('node') if isinstance(config, dict) else None
    if isinstance(node, dict) and node.get('deployment_id') in (None, ''):
        node['deployment_id'] = replacement.deployment_id
    validate_identity(config, replacement.deployment_id, node_id, uid)
    encoded = json.dumps(config, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    digest = hashlib.sha256(encoded.encode('utf-8')).hexdigest()
    node_type = node.get('type')

    latest = latest_replacement_revision(node_id, bearer)
    with database(write=True) as conn:
        open_replacement(conn, node_id, operation_id, uid, owner)
        require_no_cutover(conn, node_id)
        if not backup_revision_matches(expected, latest):
            raise HTTPException(409, 'node_configuration_revision_conflict')
        if latest and not eligible_replacement_revision(conn, replacement, latest):
            raise HTTPException(409, 'node_configuration_device_mismatch')
        try:
            base = latest or {}
            identity.prepare_node_replacement(conn, operation_id, digest, base.get('revision', 0),
                                              base.get('device_uid'), node_type,
                                              revision_operation_id=base.get('operation_id'),
                                              revision_configuration_hash=base.get('configuration_hash'))
        except ValueError:
            raise HTTPException(409, REPLACEMENT_CONFLICT) from None
    return {'operation_id': operation_id, 'config': encoded}


def _checked_trial_authority(value, deployment):
    key = value.get('public_key') if isinstance(value, dict) else None
    if not isinstance(key, str) or not TRIAL_AUTHORITY.fullmatch(key) or value.get('deployment_id') != deployment:
        raise CloudError('node_replacement_authority_response_invalid')
    raw = bytes.fromhex(key)
    try:
        public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except ValueError:
        raise CloudError('node_replacement_authority_response_invalid') from None
    return key, raw, public_key


def replacement_authority():
    deployment = cloud_runtime.deployment_id()
    response = cloud_runtime.request('GET', 'node-replacement-tickets/authority')
    key, _, _ = _checked_trial_authority(response, deployment)
    return {'deployment_id': deployment, 'public_key': key}


def _checked_trial_ticket(value, replacement, gateway_uid, raw_digest, authority, *, phase=1, evidence=None):
    ticket = value.get('ticket') if isinstance(value, dict) else None
    bytes_expected = TRIAL_PERMIT_BYTES + (TRIAL_EVIDENCE.size if evidence is not None else 0)
    if not isinstance(ticket, str) or len(ticket) != 4 * ((bytes_expected + 2) // 3):
        raise CloudError('node_replacement_permit_response_invalid')
    try:
        raw = base64.b64decode(ticket, validate=True)
    except binascii.Error:
        raise CloudError('node_replacement_permit_response_invalid') from None
    if len(raw) != bytes_expected or raw[:2] != bytes((1, phase)):
        raise CloudError('node_replacement_permit_response_invalid')
    body, signature = raw[:-TRIAL_SIGNATURE_BYTES], raw[-TRIAL_SIGNATURE_BYTES:]
    _, _, scope, gateway, origin, previous, uid, operation, generation, issued, expiry, digest = TRIAL_SCOPE.unpack_from(body)
    if ((scope.hex(), gateway.hex(), origin, previous.hex(), uid.hex(), operation.hex(), digest.hex()) != (
            replacement.deployment_id, gateway_uid, replacement.origin, replacement.previous_uid,
            replacement.uid, replacement.operation_id, raw_digest)
            or not generation or not issued or not 0 < expiry - issued <= 600):
        raise CloudError('node_replacement_permit_response_invalid')
    if evidence is not None and TRIAL_EVIDENCE.unpack_from(body, TRIAL_SCOPE.size) != evidence:
        raise CloudError('node_replacement_permit_response_invalid')
    first, second = int.from_bytes(signature[:32], 'big'), int.from_bytes(signature[32:], 'big')
    try:
        authority.verify(utils.encode_dss_signature(first, second), TRIAL_CONTEXT + body, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise CloudError('node_replacement_permit_response_invalid') from None
    return ticket, raw


@dataclass(frozen=True)
class LoraRecovery:
    replacement: identity.NodeReplacement
    prep: identity.NodeReplacementPreparation
    gateway: str
    boot: int
    authority: bytes
    permit: bytes
    generation: int
    expiry: int
    tag: bytes
    nonce: bytes
    old_commit_digest: str | None
    checkpoint: str | None
    catalog_digest: str | None


def _lora_recovery(conn, node_id, operation_id, uid, owner, config, digest):
    applied = identity.applied_node_replacement(conn, operation_id)
    checkpoint = identity.node_replacement_cutover_intent(conn, node_id)
    if applied is None and checkpoint is None:
        return None
    replacement = applied or open_replacement(conn, node_id, operation_id, uid, owner)
    if (replacement.origin, replacement.uid, replacement.owner, replacement.deployment_id) != (
            node_id, uid, owner, cloud_runtime.deployment_id()):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    validate_identity(config, replacement.deployment_id, node_id, uid)
    if applied is not None and (checkpoint is not None or not identity.current_node_replacement(conn, applied)
                                or identity.node_replacement_pending(conn, node_id)):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    require_binding(conn, node_id, replacement.uid if applied else replacement.previous_uid)
    prep = identity.node_replacement_preparation(conn, operation_id)
    root = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
    old = identity.node_replacement_permit(conn, operation_id)
    if (not root or root[1] or not prep or prep.config_hash != digest or prep.node_type != 'node'
            or not old or len(old[2]) != TRIAL_PERMIT_BYTES):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    boot, authority, permit = old
    generation, _issued_at, expires = TRIAL_SCOPE.unpack_from(permit)[8:11]
    original_ticket = node_replacement_radio.original_commit_ticket(conn, operation_id)
    lease = node_replacement_radio.resume_lease(conn, operation_id)
    recorded, catalog_digest = None, None
    try:
        if checkpoint is not None:
            if checkpoint[0] != operation_id:
                raise ValueError()
            recorded = checkpoint[1]
            initial = json.loads(recorded)
            if ((initial['boot_id'], initial['generation'], initial['expires_at'], initial['gateway_uid'],
                 initial['configuration_hash'], initial['permit_sha256'], initial['authority_sha256']) != (
                    boot, generation, expires, root[0], digest, hashlib.sha256(permit).hexdigest(),
                    hashlib.sha256(authority).hexdigest())):
                raise ValueError()
            tag = bytes.fromhex(initial['catalog_tag'])
            nonce = bytes.fromhex(initial['nonce'])
            catalog_digest = initial['catalog_sha256']
            if not isinstance(catalog_digest, str) or not DIGEST.fullmatch(catalog_digest):
                raise ValueError()
        else:
            tag = bytes.fromhex(json.loads(prep.candidate_catalog)['catalog_tag'])
            if original_ticket is not None:
                old_boot, old_tag, nonce = TRIAL_EVIDENCE.unpack_from(original_ticket, TRIAL_SCOPE.size)
                if (old_boot, old_tag) != (boot, tag):
                    raise ValueError()
            elif lease and lease.catalog_tag == tag:
                nonce = lease.original_nonce
            else:
                raise ValueError()
        if len(tag) != 8 or len(nonce) != 16:
            raise ValueError()
    except (ValueError, KeyError, TypeError, struct.error):
        raise HTTPException(409, REPLACEMENT_CONFLICT) from None
    old_commit_digest = (hashlib.sha256(original_ticket).hexdigest() if original_ticket is not None
                         else lease.original_commit_digest if lease else None)
    return LoraRecovery(replacement, prep, root[0], boot, authority, permit, generation, expires, tag, nonce,
                        old_commit_digest, recorded, catalog_digest)


def _resume_network_permit(node_id, operation_id, value, bearer, owner, config, digest, recovery):
    boot = value['boot_id']
    if type(boot) is not int or boot < recovery.boot or boot > 0xFFFFFFFF:
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    with database() as conn:
        if boot == recovery.boot and node_replacement_radio.original_permit_usable(conn, operation_id, recovery.permit):
            return {'operation_id': operation_id, 'public_key': recovery.authority.hex(),
                    'ticket': base64.b64encode(recovery.permit).decode('ascii')}
    if time.time() < recovery.expiry:
        raise HTTPException(409, 'node_replacement_resume_pending')
    prefix = f'node-replacement-tickets/operations/{operation_id}'
    applied = cloud_runtime.request('GET', f'{prefix}/applied', bearer=bearer)
    if (not isinstance(applied, dict) or (applied.get('operation_id'), applied.get('node_id'),
            applied.get('device_uid'), applied.get('configuration_hash'), applied.get('generation')) != (
            operation_id, node_id, recovery.replacement.uid, digest, recovery.generation)
            or type(applied.get('node_id')) is not int or type(applied.get('generation')) is not int
            or applied.get('state') != 'applied' or applied.get('is_current') is not True):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    original_digest = applied.get('commit_digest')
    if (not isinstance(original_digest, str) or not DIGEST.fullmatch(original_digest)
            or recovery.old_commit_digest is not None and recovery.old_commit_digest != original_digest):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    with database(write=True) as conn:
        if _lora_recovery(conn, node_id, operation_id, value['device_uid'], owner, config, digest) != recovery:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        if recovery.checkpoint is None and conn.execute(
                'SELECT boot FROM identity_bindings WHERE origin=?', (node_id,)).fetchone()[0] > boot:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        lease = node_replacement_radio.begin_resume(conn, recovery.replacement, boot, recovery.tag,
                                                    recovery.nonce, original_digest)
        if lease is None:
            raise HTTPException(409, 'node_replacement_resume_pending')
    if lease.permit is not None:
        ticket = base64.b64encode(lease.permit).decode('ascii')
    else:
        result = cloud_runtime.request('POST', f'{prefix}/resume', bearer=bearer, body={
            'device_uid': recovery.replacement.uid, 'boot_id': boot, 'configuration_hash': digest})
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), recovery.authority)
        ticket, permit = _checked_trial_ticket(result, recovery.replacement, recovery.gateway, digest, public)
        with database(write=True) as conn:
            current = _lora_recovery(conn, node_id, operation_id, value['device_uid'], owner, config, digest)
            if (current is None or current.replacement != recovery.replacement
                    or current.checkpoint != recovery.checkpoint or current.old_commit_digest != original_digest
                    or not node_replacement_radio.store_resume_permit(conn, operation_id, lease,
                                                                      recovery.authority, permit)):
                raise HTTPException(409, REPLACEMENT_CONFLICT)
    return {'operation_id': operation_id, 'public_key': recovery.authority.hex(), 'ticket': ticket}


def network_permit(node_id, operation_id, value, bearer, owner):
    uid, boot = value['device_uid'], value['boot_id']
    config, raw_digest, _ = payload_json(value['configuration'])
    with database() as conn:
        recovery = _lora_recovery(conn, node_id, operation_id, uid, owner, config, raw_digest)
    if recovery is not None:
        return _resume_network_permit(node_id, operation_id, value, bearer, owner, config, raw_digest, recovery)
    with database() as conn:
        replacement = open_replacement(conn, node_id, operation_id, uid, owner)
        require_no_cutover(conn, node_id)
        validate_identity(config, replacement.deployment_id, node_id, uid)
        preparation = identity.node_replacement_preparation(conn, operation_id)
        if not preparation or preparation.node_type != 'node' or preparation.config_hash != raw_digest:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        root = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
        if not root or root[1]:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
    key, authority, public_key = _checked_trial_authority(
        cloud_runtime.request('GET', 'node-replacement-tickets/authority'), replacement.deployment_id)
    ticket, permit = _checked_trial_ticket(cloud_runtime.request(
        'POST', f'node-replacement-tickets/nodes/{node_id}', bearer=bearer,
        body={'operation_id': operation_id, 'previous_device_uid': replacement.previous_uid,
              'device_uid': uid, 'configuration_hash': raw_digest},
    ), replacement, root[0], raw_digest, public_key)
    with database(write=True) as conn:
        open_replacement(conn, node_id, operation_id, uid, owner)
        require_no_cutover(conn, node_id)
        if conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone() != root:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        try:
            identity.store_node_replacement_permit(conn, replacement, boot, authority, permit)
        except ValueError:
            raise HTTPException(409, REPLACEMENT_CONFLICT) from None
    return {'operation_id': operation_id, 'public_key': key, 'ticket': ticket}


def _signed_cutover_receipt(conn, node_id, operation_id, uid, owner, digest, evidence):
    applied = identity.applied_node_replacement(conn, operation_id)
    if applied is not None:
        if (applied.deployment_id, applied.origin, applied.uid, applied.owner) != (
                cloud_runtime.deployment_id(), node_id, uid, owner):
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        prep = identity.node_replacement_preparation(conn, operation_id)
        ticket = node_replacement_radio.committed_ticket(conn, operation_id, for_delivery=True)
        if (not prep or prep.config_hash != digest or not ticket
                or TRIAL_EVIDENCE.unpack_from(ticket, TRIAL_SCOPE.size) != evidence):
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        return {'state': 'transfer_recorded', 'operation_id': operation_id,
                'ticket': base64.b64encode(ticket).decode('ascii')}
    return None


def _network_cutover_intent(conn, node_id, operation_id, uid, owner, digest, evidence):
    replacement = open_replacement(conn, node_id, operation_id, uid, owner)
    prep = identity.node_replacement_preparation(conn, operation_id)
    permit = identity.node_replacement_permit(conn, operation_id)
    trial = node_replacement_radio.ready_for_usb(conn, operation_id)
    if not prep or prep.config_hash != digest or not permit or not trial or trial.configuration_hash != digest:
        raise HTTPException(409, 'node_configuration_replacement_network_confirmation_required')
    if (trial.boot_id, trial.catalog_tag, trial.nonce) != evidence or permit[0] != trial.boot_id:
        raise HTTPException(409, 'node_configuration_replacement_network_confirmation_required')
    root = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
    if not root or root[1]:
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return replacement, prep, permit, trial, root[0]


def _cutover_checkpoint(intent):
    replacement, prep, permit, trial, gateway = intent
    generation, _issued_at, expires_at = TRIAL_SCOPE.unpack_from(permit[2])[8:11]
    catalog = json.dumps(trial.catalog, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return json.dumps({
        'deployment_id': replacement.deployment_id, 'gateway_uid': gateway, 'origin': replacement.origin,
        'previous_device_uid': replacement.previous_uid, 'device_uid': replacement.uid, 'owner': replacement.owner,
        'configuration_hash': prep.config_hash, 'previous_revision': prep.previous_revision,
        'revision_uid': prep.revision_uid, 'generation': generation, 'expires_at': expires_at,
        'radio_profile_epoch': trial.profile_epoch,
        'boot_id': trial.boot_id, 'catalog_tag': trial.catalog_tag.hex(), 'nonce': trial.nonce.hex(),
        'authority_sha256': hashlib.sha256(permit[1]).hexdigest(), 'permit_sha256': hashlib.sha256(permit[2]).hexdigest(),
        'welcome_sha256': hashlib.sha256(trial.welcome).hexdigest(), 'catalog_sha256': hashlib.sha256(catalog).hexdigest(),
    }, sort_keys=True, separators=(',', ':'))


def _resume_usb_proof(conn, recovery, evidence):
    operation = recovery.replacement.operation_id
    lease = node_replacement_radio.resume_lease(conn, operation)
    trial = node_replacement_radio.ready_for_usb(conn, operation)
    if (lease is None or lease.permit is None or trial is None
            or (trial.boot_id, trial.catalog_tag, trial.nonce) != evidence
            or (trial.boot_id, trial.catalog_tag, trial.profile_epoch) != (
                lease.boot, recovery.tag, lease.profile_epoch)
            or trial.nonce == recovery.nonce or trial.configuration_hash != recovery.prep.config_hash):
        raise HTTPException(409, 'node_configuration_replacement_network_confirmation_required')
    original_catalog = {**trial.catalog, 'boot_id': recovery.boot}
    encoded = json.dumps(original_catalog, sort_keys=True, separators=(',', ':')).encode('utf-8')
    if recovery.checkpoint is not None:
        if hashlib.sha256(encoded).hexdigest() != recovery.catalog_digest:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
    elif original_catalog != json.loads(recovery.prep.candidate_catalog):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return lease, trial, original_catalog


def _commit_network_resume(node_id, operation_id, value, bearer, owner, config, digest, evidence, recovery):
    if recovery is None:
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    uid = value['device_uid']
    with database() as conn:
        proof = _resume_usb_proof(conn, recovery, evidence)
    permit_digest = hashlib.sha256(proof[0].permit).hexdigest()
    if recovery.checkpoint is not None:
        require_prepared_backup(recovery.prep, latest_replacement_revision(node_id, bearer))
    result = cloud_runtime.request('POST', f'node-replacement-tickets/operations/{operation_id}/commit',
                                   bearer=bearer, body={'boot_id': evidence[0], 'catalog_tag': value['catalog_tag'],
                                                        'nonce': value['nonce'], 'configuration_hash': digest,
                                                        'permit_digest': permit_digest})
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), recovery.authority)
    encoded, ticket = _checked_trial_ticket(result, recovery.replacement, recovery.gateway,
                                            digest, public, phase=2, evidence=evidence)
    with setup_state.runtime_write_access(exclusive=True) as allowed:
        if not allowed:
            raise HTTPException(409, 'node_configuration_replacement_busy')
        with database(write=True) as conn:
            current = _lora_recovery(conn, node_id, operation_id, uid, owner, config, digest)
            if (current is None or current.replacement != recovery.replacement
                    or current.old_commit_digest != recovery.old_commit_digest
                    or _resume_usb_proof(conn, current, evidence) != proof
                    or not node_replacement_radio.store_commit(conn, operation_id, ticket)):
                raise HTTPException(409, REPLACEMENT_CONFLICT)
            if current.checkpoint is not None:
                try:
                    identity.set_verified_replacement_catalog(conn, current.replacement, proof[2])
                    identity.activate_node_replacement(conn, current.replacement, identity.REPLACEMENT_RESOLUTION)
                    identity.finish_node_replacement_cutover(conn, current.replacement, current.checkpoint)
                except ValueError:
                    raise HTTPException(409, REPLACEMENT_CONFLICT) from None
                sync_queue().enqueue(current.replacement.deployment_id, node_id, uid, config, credentials_complete=True,
                                     operation_id=operation_id, expected_revision=current.prep.previous_revision,
                                     previous_device_uid=current.prep.revision_uid, conn=conn)
    return {'state': 'transfer_recorded', 'operation_id': operation_id, 'ticket': encoded}


def commit_network_replacement(node_id, operation_id, value, bearer, owner):
    uid = value['device_uid']
    config, digest, _ = payload_json(value['configuration'])
    evidence = value['boot_id'], bytes.fromhex(value['catalog_tag']), bytes.fromhex(value['nonce'])
    with database() as conn:
        resumed = node_replacement_radio.resume_lease(conn, operation_id)
        recovery = _lora_recovery(conn, node_id, operation_id, uid, owner, config, digest) if resumed else None
    if resumed is not None:
        return _commit_network_resume(node_id, operation_id, value, bearer, owner, config, digest, evidence, recovery)
    with database() as conn:
        receipt = _signed_cutover_receipt(conn, node_id, operation_id, uid, owner, digest, evidence)
        if receipt:
            return receipt
        intent = _network_cutover_intent(conn, node_id, operation_id, uid, owner, digest, evidence)
        replacement, prep, permit, trial, gateway = intent
        validate_identity(config, replacement.deployment_id, node_id, uid)
    checkpoint = _cutover_checkpoint(intent)
    with setup_state.runtime_write_access(exclusive=True) as allowed:
        if not allowed:
            raise HTTPException(409, 'node_configuration_replacement_busy')
        require_prepared_backup(prep, latest_replacement_revision(node_id, bearer))
        with database(write=True) as conn:
            receipt = _signed_cutover_receipt(conn, node_id, operation_id, uid, owner, digest, evidence)
            if receipt:
                return receipt
            if _network_cutover_intent(conn, node_id, operation_id, uid, owner, digest, evidence) != intent:
                raise HTTPException(409, REPLACEMENT_CONFLICT)
            try:
                identity.record_node_replacement_cutover(conn, replacement, checkpoint)
            except ValueError:
                raise HTTPException(409, REPLACEMENT_CONFLICT) from None

        # La autoridad sólo puede cambiar de titular después de persistir el intento local.
        public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), permit[1])
        server = cloud_runtime.request(
            'POST', f'node-replacement-tickets/operations/{operation_id}/commit', bearer=bearer,
            body={'boot_id': evidence[0], 'catalog_tag': value['catalog_tag'], 'nonce': value['nonce'],
                  'configuration_hash': digest},
        )
        encoded, ticket = _checked_trial_ticket(server, replacement, gateway, digest, public_key, phase=2, evidence=evidence)
        with database(write=True) as conn:
            receipt = _signed_cutover_receipt(conn, node_id, operation_id, uid, owner, digest, evidence)
            if receipt:
                return receipt
            current = _network_cutover_intent(conn, node_id, operation_id, uid, owner, digest, evidence)
            if current != intent or identity.node_replacement_cutover_intent(conn, node_id) != (operation_id, checkpoint):
                raise HTTPException(409, REPLACEMENT_CONFLICT)
            if not node_replacement_radio.store_commit(conn, operation_id, ticket):
                raise HTTPException(409, REPLACEMENT_CONFLICT)
            try:
                identity.set_verified_replacement_catalog(conn, replacement, trial.catalog)
                identity.activate_node_replacement(conn, replacement, 'usb_configuration_replacement')
                identity.finish_node_replacement_cutover(conn, replacement, checkpoint)
            except ValueError:
                raise HTTPException(409, REPLACEMENT_CONFLICT) from None
            sync_queue().enqueue(replacement.deployment_id, node_id, uid, config, credentials_complete=True,
                                 operation_id=operation_id, expected_revision=prep.previous_revision,
                                 previous_device_uid=prep.revision_uid, conn=conn)
    return {'state': 'transfer_recorded', 'operation_id': operation_id, 'ticket': encoded}


def _mqtt_gateway(conn):
    root = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
    if not root or root[1]:
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return root[0]


def _mqtt_replacement(conn, node_id, operation_id, value, owner, config, digest, *, allow_applied=False):
    uid = value['device_uid']
    applied = identity.applied_node_replacement(conn, operation_id) if allow_applied else None
    if applied is None:
        replacement = open_replacement(conn, node_id, operation_id, uid, owner)
    else:
        if (applied.deployment_id, applied.origin, applied.uid, applied.owner) != (
                cloud_runtime.deployment_id(), node_id, uid, owner):
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        require_binding(conn, node_id, uid)
        replacement = applied
    validate_identity(config, replacement.deployment_id, node_id, uid)
    preparation = identity.node_replacement_preparation(conn, operation_id)
    transport = config.get('transport')
    mqtt = transport.get('mqtt') if isinstance(transport, dict) else None
    if (not preparation or preparation.node_type != 'super_node' or preparation.config_hash != digest
            or config['node'].get('type') != 'super_node' or not isinstance(mqtt, dict)
            or mqtt.get('tls') is not True or mqtt.get('authentication') != 'client_certificate'
            or not isinstance(mqtt.get('host'), str) or type(mqtt.get('port')) is not int
            or not 1 <= mqtt['port'] <= 65535):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return replacement, preparation, _mqtt_gateway(conn), mqtt, applied is not None


def _mqtt_cloud(action, replacement, bearer, value, digest, **more):
    return cloud_runtime.request('POST', f'node-replacement-tickets/operations/{replacement.operation_id}/{action}',
                                 bearer=bearer, timeout=45,
                                 body={key: value[key] for key in ('request_id', 'device_uid', 'boot_id')}
                                      | {'configuration_hash': digest} | more)


def _mqtt_challenge(response, key, replacement, value, digest, tag, fingerprint, *, prepare_hash=None):
    expected_topic = f'modulinkr/v2/{replacement.deployment_id}/replacement-probe/{value["request_id"]}'
    if not isinstance(response, dict) or response.get('probe_topic') != expected_topic:
        raise CloudError(MQTT_RESPONSE_INVALID)
    try:
        decoded = node_replacement_mqtt.decode_b64(response.get(key), 1500)
        challenge = json.loads(decoded)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise CloudError(MQTT_RESPONSE_INVALID) from None
    expiry = response.get('probe_expires_at')
    expected = {'operation_id': replacement.operation_id, 'request_id': value['request_id'],
                'deployment_id': replacement.deployment_id, 'device_uid': replacement.uid, 'boot_id': value['boot_id'],
                'fingerprint': fingerprint, 'expires_at': expiry, 'publisher_id': replacement.origin,
                'previous_device_uid': replacement.previous_uid, 'configuration_hash': digest, 'catalog_tag': tag}
    if prepare_hash is not None:
        expected['prepare_hash'] = prepare_hash
    if (not isinstance(challenge, dict) or set(challenge) != set(expected) | {'nonce'}
            or any(challenge[field] != expected[field] for field in expected)
            or type(challenge['boot_id']) is not int or type(challenge['publisher_id']) is not int
            or type(expiry) is not int or not int(time.time()) < expiry <= int(time.time()) + 600
            or not isinstance(challenge['nonce'], str) or not DIGEST.fullmatch(challenge['nonce'])
            or challenge['nonce'][:32] == '0' * 32):
        raise CloudError(MQTT_RESPONSE_INVALID)
    return challenge['nonce'], expiry


def _already_committing_mqtt(conn, replacement, value):
    attempt = node_replacement_mqtt.attempt(conn, replacement.operation_id)
    if attempt is None or (attempt.request_id, attempt.boot) != (value['request_id'], value['boot_id']):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return {'replacement_state': 'cutover_pending', 'operation_id': replacement.operation_id}


def mqtt_replacement_identity(node_id, operation_id, value, bearer, owner):
    config, digest, _ = payload_json(value['configuration'])
    with database() as conn:
        replacement, _, gateway, mqtt, applied = _mqtt_replacement(conn, node_id, operation_id, value, owner,
                                                                   config, digest, allow_applied=True)
        if applied or identity.node_replacement_cutover_intent(conn, node_id) is not None:
            return _already_committing_mqtt(conn, replacement, value)
        if not usb_write_requested(conn, replacement):
            raise HTTPException(409, 'node_configuration_usb_confirmation_required')
    try:
        csr = x509.load_pem_x509_csr(value['csr'].encode('ascii'))
        if (not csr.is_signature_valid or csr.subject != x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-' + replacement.uid)])):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise HTTPException(422, 'mqtt_identity_csr_mismatch') from None
    key, authority, public_key = _checked_trial_authority(
        cloud_runtime.request('GET', 'node-replacement-tickets/authority'), replacement.deployment_id)
    permit_reply = cloud_runtime.request('POST', f'node-replacement-tickets/nodes/{node_id}', bearer=bearer,
        body={'operation_id': operation_id, 'previous_device_uid': replacement.previous_uid,
              'device_uid': replacement.uid, 'configuration_hash': digest})
    permit_encoded, permit = _checked_trial_ticket(permit_reply, replacement, gateway, digest, public_key)
    offer = _mqtt_cloud('mqtt-identity', replacement, bearer, value, digest, csr=value['csr'],
                        catalog_tag=value['catalog_tag'])
    fingerprint = offer.get('fingerprint') if isinstance(offer, dict) else None
    broker = offer.get('broker') if isinstance(offer, dict) else None
    if (not isinstance(fingerprint, str) or not DIGEST.fullmatch(fingerprint) or not isinstance(broker, dict)
            or (offer.get('replacement_state'), offer.get('request_id'), offer.get('device_uid'),
                offer.get('deployment_id'), offer.get('operation_id'), broker.get('host'), broker.get('port')) != (
                    'pending_probe', value['request_id'], replacement.uid, replacement.deployment_id, operation_id,
                    mqtt['host'], mqtt['port']) or type(offer.get('probe_policy_applied')) is not bool):
        raise CloudError(MQTT_RESPONSE_INVALID)
    nonce, expiry = _mqtt_challenge(offer, 'probe_challenge', replacement, value, digest, value['catalog_tag'], fingerprint)
    if expiry > TRIAL_SCOPE.unpack_from(permit)[10]:
        raise CloudError(MQTT_RESPONSE_INVALID)
    attempt = node_replacement_mqtt.Attempt(operation_id, replacement.deployment_id, value['request_id'],
                                            value['boot_id'], value['catalog_tag'], fingerprint, nonce, expiry)
    with database(write=True) as conn:
        current, _, current_gateway, _, _ = _mqtt_replacement(conn, node_id, operation_id, value, owner, config, digest)
        require_no_cutover(conn, node_id)
        if (current, current_gateway) != (replacement, gateway):
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        try:
            identity.store_node_replacement_permit(conn, replacement, attempt.boot, authority, permit)
            if not node_replacement_mqtt.save_attempt(conn, attempt):
                raise ValueError()
        except ValueError:
            raise HTTPException(409, REPLACEMENT_CONFLICT) from None
    return {'operation_id': operation_id, 'replacement_state': 'pending_probe', 'public_key': key,
            'ticket': permit_encoded, 'identity': offer, 'probe_policy_applied': offer['probe_policy_applied']}


def _mqtt_trial(conn, node_id, operation_id, value, owner, config, digest, *, allow_applied=False):
    replacement, prep, gateway, _, applied = _mqtt_replacement(conn, node_id, operation_id, value, owner,
                                                               config, digest, allow_applied=allow_applied)
    attempt = node_replacement_mqtt.attempt(conn, operation_id)
    permit = identity.node_replacement_permit(conn, operation_id)
    if (attempt is None or permit is None or attempt.deployment_id != replacement.deployment_id
            or (attempt.request_id, attempt.boot) != (value['request_id'], value['boot_id']) or permit[0] != attempt.boot):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    if attempt.expires <= int(time.time()):
        raise HTTPException(409, MQTT_NETWORK_REQUIRED)
    return replacement, prep, gateway, attempt, permit, applied


def _mqtt_catalog(conn, attempt, origin, uid, phase, signature=None):
    raw = node_replacement_mqtt.received_catalog(conn, attempt, phase, signature)
    if raw is None:
        raise HTTPException(409, MQTT_NETWORK_REQUIRED)
    result = protocol.parse_catalog(raw)
    if 'error' in result or result.get('catalog_node') != origin:
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return result | {'node_id': origin, 'device_uid': uid, 'boot_id': attempt.boot, 'catalog_tag': attempt.catalog_tag}


def acknowledge_mqtt_replacement(node_id, operation_id, value, bearer, owner, *, phase):
    config, digest, _ = payload_json(value['configuration'])
    with database() as conn:
        replacement, _, _, attempt, _, _ = _mqtt_trial(conn, node_id, operation_id, value, owner, config, digest)
        require_no_cutover(conn, node_id)
        _mqtt_catalog(conn, attempt, node_id, replacement.uid, phase, value['signature'])
    action = 'mqtt-cutover-ack' if phase == 'cutover' else 'mqtt-ack'
    response = _mqtt_cloud(action, replacement, bearer, value, digest, signature=value['signature'])
    state = phase + '_acknowledged'
    if (not isinstance(response, dict) or (response.get('state'), response.get('operation_id'), response.get('request_id'),
            response.get('device_uid'), response.get('configuration_hash'), response.get('boot_id')) != (
                state, operation_id, attempt.request_id, replacement.uid, digest, attempt.boot)):
        raise CloudError(MQTT_RESPONSE_INVALID)
    return {'state': state, 'operation_id': operation_id}


def _mqtt_evidence(attempt):
    return attempt.boot, bytes.fromhex(attempt.catalog_tag), bytes.fromhex(attempt.nonce[:32])


def _mqtt_ticket(response, replacement, gateway, digest, attempt, permit, phase):
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), permit[1])
    encoded, ticket = _checked_trial_ticket(response, replacement, gateway, digest, key,
                                             phase=phase, evidence=_mqtt_evidence(attempt))
    generation, issued, expiry = TRIAL_SCOPE.unpack_from(ticket)[8:11]
    prior_generation, prior_issued, prior_expiry = TRIAL_SCOPE.unpack_from(permit[2])[8:11]
    if (generation != prior_generation or not prior_issued <= issued <= int(time.time()) < expiry
            or expiry > min(prior_expiry, attempt.expires)):
        raise CloudError(MQTT_RESPONSE_INVALID)
    return encoded, ticket


def prepare_mqtt_replacement_cutover(node_id, operation_id, value, bearer, owner):
    config, digest, _ = payload_json(value['configuration'])
    with database() as conn:
        replacement, _, gateway, attempt, permit, _ = _mqtt_trial(conn, node_id, operation_id, value, owner, config, digest)
        require_no_cutover(conn, node_id)
        _mqtt_catalog(conn, attempt, node_id, replacement.uid, 'probe')
    response = _mqtt_cloud('mqtt-prepare-cutover', replacement, bearer, value, digest)
    if not isinstance(response, dict) or (response.get('state'), response.get('operation_id')) != ('cutover_prepared', operation_id):
        raise CloudError(MQTT_RESPONSE_INVALID)
    encoded, ticket = _mqtt_ticket(response, replacement, gateway, digest, attempt, permit, 7)
    nonce, cutoff = _mqtt_challenge(response, 'cutover_challenge', replacement, value, digest, attempt.catalog_tag,
                                    attempt.fingerprint, prepare_hash=hashlib.sha256(ticket).hexdigest())
    if cutoff != attempt.expires or nonce == attempt.nonce:
        raise CloudError(MQTT_RESPONSE_INVALID)
    return {'state': 'cutover_prepared', 'operation_id': operation_id, 'ticket': encoded,
            'cutover_challenge': response['cutover_challenge']}


def _mqtt_transfer_checkpoint(prep, gateway, attempt, permit, digest):
    return json.dumps({'network': 'mqtt', 'request_id': attempt.request_id, 'boot_id': attempt.boot,
        'catalog_tag': attempt.catalog_tag, 'certificate_fingerprint': attempt.fingerprint, 'nonce': attempt.nonce,
        'configuration_hash': digest, 'gateway_uid': gateway, 'expires': attempt.expires,
        'permit_sha256': hashlib.sha256(permit[2]).hexdigest(), 'previous_revision': prep.previous_revision,
        'revision_uid': prep.revision_uid}, sort_keys=True, separators=(',', ':'))


def _finish_mqtt_transfer(conn, replacement, prep, checkpoint, catalog, ticket, config):
    if identity.node_replacement_cutover_intent(conn, replacement.origin) != (replacement.operation_id, checkpoint):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    try:
        if not node_replacement_mqtt.save_commit(conn, replacement.operation_id, ticket):
            raise ValueError()
        identity.set_verified_replacement_catalog(conn, replacement, catalog)
        identity.activate_node_replacement(conn, replacement, 'usb_configuration_replacement')
        identity.finish_node_replacement_cutover(conn, replacement, checkpoint)
        sync_queue().enqueue(replacement.deployment_id, replacement.origin, replacement.uid, config,
            credentials_complete=True, operation_id=replacement.operation_id, expected_revision=prep.previous_revision,
            previous_device_uid=prep.revision_uid, conn=conn)
    except ValueError:
        raise HTTPException(409, REPLACEMENT_CONFLICT) from None


def commit_mqtt_replacement(node_id, operation_id, value, bearer, owner):
    config, digest, _ = payload_json(value['configuration'])
    with database() as conn:
        trial = _mqtt_trial(conn, node_id, operation_id, value, owner, config, digest, allow_applied=True)
        replacement, prep, gateway, attempt, permit, applied = trial
        catalog = _mqtt_catalog(conn, attempt, node_id, replacement.uid, 'cutover')
    checkpoint = _mqtt_transfer_checkpoint(prep, gateway, attempt, permit, digest)
    with setup_state.runtime_write_access(exclusive=True) as allowed:
        if not allowed:
            raise HTTPException(409, 'node_configuration_replacement_busy')
        if not applied:
            require_prepared_backup(prep, latest_replacement_revision(node_id, bearer))
            with database(write=True) as conn:
                if _mqtt_trial(conn, node_id, operation_id, value, owner, config, digest) != trial:
                    raise HTTPException(409, REPLACEMENT_CONFLICT)
                try:
                    identity.record_node_replacement_cutover(conn, replacement, checkpoint)
                except ValueError:
                    raise HTTPException(409, REPLACEMENT_CONFLICT) from None
        response = _mqtt_cloud('mqtt-commit', replacement, bearer, value, digest)
        if (not isinstance(response, dict) or (response.get('state'), response.get('operation_id')) != (
                'transfer_recorded', operation_id) or type(response.get('replacement_policy_applied')) is not bool):
            raise CloudError(MQTT_RESPONSE_INVALID)
        if not response['replacement_policy_applied']:
            return {'state': 'waiting_for_policy', 'operation_id': operation_id}
        encoded, ticket = _mqtt_ticket(response, replacement, gateway, digest, attempt, permit, 2)
        with database(write=True) as conn:
            current = _mqtt_trial(conn, node_id, operation_id, value, owner, config, digest, allow_applied=True)
            if (current[0] != replacement or current[1][:-1] != prep[:-1] or current[2:5] != trial[2:5]
                    or _mqtt_catalog(conn, attempt, node_id, replacement.uid, 'cutover') != catalog):
                raise HTTPException(409, REPLACEMENT_CONFLICT)
            if current[5]:
                if node_replacement_mqtt.committed_ticket(conn, operation_id) != ticket:
                    raise HTTPException(409, REPLACEMENT_CONFLICT)
            else:
                _finish_mqtt_transfer(conn, replacement, prep, checkpoint, catalog, ticket, config)
    return {'state': 'transfer_recorded', 'operation_id': operation_id, 'ticket': encoded}


@dataclass(frozen=True)
class MqttRecovery:
    replacement: identity.NodeReplacement
    prep: identity.NodeReplacementPreparation
    gateway: str
    attempt: node_replacement_mqtt.Attempt | None
    permit: tuple | None
    applied: bool
    generation: int | None = None
    expiry: int | None = None


def _mqtt_recovery(conn, node_id, operation_id, value, owner, config, digest):
    replacement, prep, gateway, _, applied = _mqtt_replacement(conn, node_id, operation_id, value, owner,
                                                                config, digest, allow_applied=True)
    if applied and not identity.current_node_replacement(conn, replacement):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return _mqtt_checkpoint(conn, replacement, prep, gateway, applied=applied)


def _mqtt_checkpoint(conn, replacement, prep, gateway, *, applied):
    attempt = node_replacement_mqtt.attempt(conn, replacement.operation_id)
    permit = identity.node_replacement_permit(conn, replacement.operation_id)
    if attempt is None and permit is None and not applied:
        return MqttRecovery(replacement, prep, gateway, None, None, False)
    if (attempt is None or permit is None or attempt.deployment_id != replacement.deployment_id
            or permit[0] != attempt.boot):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    try:
        authority = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), permit[1])
        _checked_trial_ticket({'ticket': base64.b64encode(permit[2]).decode('ascii')},
                              replacement, gateway, prep.config_hash, authority)
    except (ValueError, TypeError, CloudError):
        raise HTTPException(409, REPLACEMENT_CONFLICT) from None
    generation, _, expiry = TRIAL_SCOPE.unpack_from(permit[2])[8:11]
    return MqttRecovery(replacement, prep, gateway, attempt, permit, applied, generation, expiry)


def _mqtt_remote_state(recovery, bearer):
    replacement = recovery.replacement
    reply = cloud_runtime.request('GET', f'node-replacement-tickets/operations/{replacement.operation_id}/applied',
                                  bearer=bearer)
    if (not isinstance(reply, dict) or type(reply.get('node_id')) is not int
            or type(reply.get('generation')) is not int or reply['generation'] < 1
            or (reply.get('operation_id'), reply['node_id'], reply.get('device_uid'),
                reply.get('configuration_hash')) != (replacement.operation_id, replacement.origin, replacement.uid,
                                                     recovery.prep.config_hash)
            or recovery.generation is not None and reply['generation'] != recovery.generation):
        raise CloudError(MQTT_RESPONSE_INVALID)
    return reply


def _mqtt_remote_applied(recovery, bearer):
    try:
        reply = _mqtt_remote_state(recovery, bearer)
    except CloudError as error:
        if (error.status, error.code) == (404, 'node_replacement_ticket_unknown') and recovery.attempt is None:
            return False
        raise
    receipt = reply.get('commit_digest')
    if (reply.get('state') in ('prepared', 'expired') and reply.get('is_current') is False
            and receipt is None and not recovery.applied):
        return False
    if (reply.get('state') != 'applied' or reply.get('is_current') is not True or recovery.attempt is None
            or not isinstance(receipt, str) or not DIGEST.fullmatch(receipt)):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return True


def mqtt_replacement_resume_status(node_id, operation_id, value, bearer, owner):
    config, digest, _ = payload_json(value['configuration'])
    with database() as conn:
        recovery = _mqtt_recovery(conn, node_id, operation_id, value, owner, config, digest)
    result = {'state': 'initial', 'operation_id': operation_id}
    if _mqtt_remote_applied(recovery, bearer):
        now = int(time.time())
        if value['boot_id'] < recovery.attempt.boot:
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        if now >= recovery.expiry:
            result['state'] = 'resume_ready'
        elif value['boot_id'] != recovery.attempt.boot or now >= recovery.attempt.expires:
            result['state'] = 'waiting_for_expiry'
    return result


def _mqtt_resume_catalog(conn, recovery, digest):
    replacement = recovery.replacement
    checkpoint = _mqtt_transfer_checkpoint(recovery.prep, recovery.gateway, recovery.attempt, recovery.permit, digest)
    if identity.node_replacement_cutover_intent(conn, replacement.origin) != (replacement.operation_id, checkpoint):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    return checkpoint, _mqtt_catalog(conn, recovery.attempt, replacement.origin, replacement.uid, 'cutover')


def _mqtt_resume_ticket(reply, recovery, value, digest, *, confirm):
    expected = 'transfer_recorded' if confirm else 'resume_prepared'
    if (not isinstance(reply, dict) or (reply.get('state'), reply.get('operation_id')) != (
            expected, recovery.replacement.operation_id)
            or not confirm and reply.get('fingerprint') != recovery.attempt.fingerprint):
        raise CloudError(MQTT_RESPONSE_INVALID)
    evidence = value['boot_id'], bytes.fromhex(value['catalog_tag']), bytes.fromhex(value['nonce'])
    authority = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), recovery.permit[1])
    encoded, ticket = _checked_trial_ticket(reply, recovery.replacement, recovery.gateway, digest, authority,
                                          phase=2 if confirm else 7, evidence=evidence)
    generation, issued, expiry = TRIAL_SCOPE.unpack_from(ticket)[8:11]
    if generation != recovery.generation or not recovery.expiry <= issued <= int(time.time()) < expiry:
        raise CloudError(MQTT_RESPONSE_INVALID)
    return encoded, ticket


def mqtt_replacement_resume(node_id, operation_id, value, bearer, owner, *, confirm):
    config, digest, _ = payload_json(value['configuration'])
    with database() as conn:
        recovery = _mqtt_recovery(conn, node_id, operation_id, value, owner, config, digest)
        attempt = recovery.attempt
        if (attempt is None or value['request_id'] != attempt.request_id or value['boot_id'] < attempt.boot
                or value['catalog_tag'] != attempt.catalog_tag or value['nonce'] == attempt.nonce[:32]
                or not DIGEST.fullmatch(attempt.fingerprint)):
            raise HTTPException(409, REPLACEMENT_CONFLICT)
        if int(time.time()) < recovery.expiry:
            raise HTTPException(409, 'node_replacement_resume_pending')
        original = _mqtt_resume_catalog(conn, recovery, digest) if not recovery.applied else None
    if not _mqtt_remote_applied(recovery, bearer):
        raise HTTPException(409, REPLACEMENT_CONFLICT)
    fields = ('catalog_tag', 'nonce', 'signature') if confirm else ('catalog_tag', 'nonce')
    action = 'mqtt-resume/commit' if confirm else 'mqtt-resume/prepare'
    try:
        reply = _mqtt_cloud(action, recovery.replacement, bearer, value, digest,
                            **{field: value[field] for field in fields})
    except CloudError as error:
        if confirm and (error.status, error.code) == (409, 'node_mqtt_resume_policy_pending'):
            return {'state': 'waiting_for_policy', 'operation_id': operation_id}
        raise
    encoded, ticket = _mqtt_resume_ticket(reply, recovery, value, digest, confirm=confirm)
    if not confirm:
        return {'state': 'resume_prepared', 'operation_id': operation_id, 'ticket': encoded,
                'fingerprint': attempt.fingerprint}
    if not recovery.applied:
        latest = latest_replacement_revision(node_id, bearer)
        with setup_state.runtime_write_access(exclusive=True) as allowed:
            if not allowed:
                raise HTTPException(409, 'node_configuration_replacement_busy')
            with database(write=True) as conn:
                current = _mqtt_recovery(conn, node_id, operation_id, value, owner, config, digest)
                if not current.applied:
                    if (current != recovery or _mqtt_resume_catalog(conn, current, digest) != original
                            or int(time.time()) >= TRIAL_SCOPE.unpack_from(ticket)[10]):
                        raise HTTPException(409, REPLACEMENT_CONFLICT)
                    require_prepared_backup(recovery.prep, latest)
                    checkpoint, catalog = original
                    _finish_mqtt_transfer(conn, recovery.replacement, recovery.prep, checkpoint, catalog, ticket, config)
    return {'state': 'transfer_recorded', 'operation_id': operation_id, 'ticket': encoded}


def has_usb_event(conn, node_id, uid, operation, raw_digest, state):
    code = f'node.config.usb.{state}'
    event_id = uuid.uuid5(uuid.UUID(hex=operation), f'{code}:{state}:{node_id}:{uid}:{raw_digest}').hex
    row = conn.execute('SELECT origin,device_uid,code,data_json FROM operational_events WHERE event_id=?',
                       (event_id,)).fetchone()
    if row is None or row[:3] != (node_id, uid, code):
        return False
    try:
        details = json.loads(row[3])
    except (TypeError, ValueError):
        return False
    expected = {'operation_id': operation, 'config_hash': raw_digest, 'state': state, 'kind': 'node'}
    return isinstance(details, dict) and all(details.get(key) == value for key, value in expected.items())


def require_confirmed_usb_event(conn, node_id, uid, operation, raw_digest):
    if not has_usb_event(conn, node_id, uid, operation, raw_digest, 'confirmed'):
        raise HTTPException(409, 'node_configuration_usb_confirmation_required')


def confirmed_usb_scope(conn, node_id, uid, operation, config, raw_digest):
    require_no_cutover(conn, node_id)
    scope = cloud_runtime.deployment_id()
    require_binding(conn, node_id, uid)
    validate_identity(config, scope, node_id, uid)
    require_confirmed_usb_event(conn, node_id, uid, operation, raw_digest)
    return scope


def adoption_operation(operation, revision, reference=None):
    if not OPERATION.fullmatch(operation):
        raise HTTPException(422, 'node_configuration_invalid')
    name = f'adopt:{revision}'
    if reference is not None:
        name += f':{reference["device_uid"]}:{reference["operation_id"]}:{reference["configuration_hash"]}'
    return uuid.uuid5(uuid.UUID(hex=operation), name).hex


def _retain_earlier_usb(conn, scope, node_id, uid, operation):
    # La hora del reintento puede ser posterior a la de un cambio ya aplicado por radio.
    if not conn.execute("SELECT 1 FROM sqlite_schema WHERE name='node_remote_backup_work'").fetchone():
        return False
    later = conn.execute("""SELECT 1 FROM node_remote_backup_work w JOIN config_push p ON p.id=w.push_id
        WHERE w.deployment_id=? AND w.node_id=? AND w.device_uid=? AND w.effective_hash IS NOT NULL
        AND w.state IN ('ack_pending','delivered','usb_captured') AND p.created_ts > (
            SELECT min(occurred_at) FROM operational_events WHERE origin=? AND device_uid=?
            AND code IN ('node.config.usb.requested','node.config.usb.confirmed')
            AND json_extract(data_json,'$.operation_id')=?) LIMIT 1""", (scope,node_id,uid,node_id,uid,operation)).fetchone()
    if later:
        conn.execute(f"""UPDATE {OUTBOX_TABLE} SET state='archived'
            WHERE scope=? AND node_id=? AND device_uid=? AND operation_id=? AND state='pending'
            AND attempts=0 AND expected_revision IS NULL AND encrypted IS NOT NULL""", (scope,node_id,uid,operation))
    return bool(conn.execute(f"""SELECT 1 FROM {OUTBOX_TABLE} WHERE scope=? AND operation_id=?
                               AND state='archived'""", (scope,operation)).fetchone())


def usb_capture(node_id, value, *, expected_revision=None, expected_backup=None, previous_device_uid=None):
    uid, operation = value['device_uid'], value['operation_id']
    if not OPERATION.fullmatch(operation):
        raise HTTPException(422, 'node_configuration_invalid')
    config, raw_digest, _ = payload_json(value['configuration'])
    with database(write=True) as conn:
        scope = confirmed_usb_scope(conn, node_id, uid, operation, config, raw_digest)
        outbox = sync_queue()
        queued_operation = operation
        if expected_revision is not None:
            if previous_device_uid and not replacement_recorded(conn, node_id, uid, previous_device_uid):
                raise HTTPException(409, 'node_configuration_device_mismatch')
            queued_operation = adoption_operation(operation, expected_revision, expected_backup)
        outbox.enqueue(scope, node_id, uid, config, credentials_complete=True, operation_id=queued_operation,
                       expected_revision=expected_revision, previous_device_uid=previous_device_uid,
                       expected_backup=expected_backup,
                       source_operation_id=operation if expected_backup is not None else None, conn=conn)
        if expected_revision is None and _retain_earlier_usb(conn, scope, node_id, uid, operation):
            return {'state': 'archived', 'operation_id': operation}
        if expected_revision is not None:
            earlier = conn.execute(f'''SELECT operation_id, expected_revision, state, encrypted FROM {OUTBOX_TABLE}
                WHERE scope=? AND node_id=? AND device_uid=? AND state NOT IN ('synced','discarded','archived')
                    AND operation_id<>?''', (scope, node_id, uid, queued_operation)).fetchall()
            for candidate, revision, state, encrypted in earlier:
                if (candidate not in (operation, adoption_operation(operation, revision))
                        and outbox.adoption_source(scope, node_id, candidate, encrypted) != operation):
                    continue
                if state not in ('conflict', 'failed'):
                    raise HTTPException(409, 'node_configuration_revision_conflict')
                outbox.dismiss_conflict(scope, node_id, candidate, conn=conn)
    return {'state': 'queued', 'operation_id': queued_operation}


def remote_backup_target(conn, node_id, uid):
    require_no_cutover(conn, node_id)
    require_binding(conn, node_id, uid)
    gateway = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
    if gateway is None or not valid_uid(gateway[0]) or gateway[1]:
        raise HTTPException(503, 'api_gateway_identity_unavailable')
    return Target(cloud_runtime.deployment_id(), gateway[0], node_id, uid)


def remote_backup_usb_key(node_id, value):
    with database(write=True) as conn:
        target = remote_backup_target(conn, node_id, value['device_uid'])
        key = RemoteNodeBackups(netstatus.DB_PATH).usb_key(target, conn=conn)
    return {'device_uid': target.device_uid, 'key': key.hex()}


def confirm_remote_backup_usb_key(node_id, value):
    expected_hash = value['key_sha256']
    if not DIGEST.fullmatch(expected_hash):
        raise HTTPException(422, 'node_configuration_invalid')
    with database(write=True) as conn:
        target = remote_backup_target(conn, node_id, value['device_uid'])
        RemoteNodeBackups(netstatus.DB_PATH).confirm_usb_key(target, expected_hash, conn=conn)
    return {'device_uid': target.device_uid, 'state': 'confirmed'}


def capture_remote_backup_usb(node_id, value):
    uid, operation, expected_hash = value['device_uid'], value['operation_id'], value['config_hash']
    if not OPERATION.fullmatch(operation) or operation == '0' * 32 or not DIGEST.fullmatch(expected_hash):
        raise HTTPException(422, 'node_configuration_invalid')
    config, raw_digest, _ = payload_json(value['configuration'])
    if raw_digest != expected_hash:
        raise HTTPException(409, 'node_configuration_usb_confirmation_required')
    with database(write=True) as conn:
        target = remote_backup_target(conn, node_id, uid)
        validate_identity(config, target.deployment_id, node_id, uid)
        require_confirmed_usb_event(conn, node_id, uid, operation, raw_digest)
        RemoteNodeBackups(netstatus.DB_PATH).capture_usb(
            target, operation, value['configuration'], expected_hash, conn=conn,
        )
    return {'state': 'queued', 'operation_id': operation}


def adopt(node_id, value, bearer):
    reference = value['expected_backup']
    expected = reference['revision'] if reference is not None else 0
    if expected >= 2**63 - 1:
        raise HTTPException(422, 'node_configuration_invalid')
    uid, operation = value['device_uid'], value['operation_id']
    queued_operation = adoption_operation(operation, expected, reference)
    path = cloud_path(node_id)
    result = cloud_runtime.request('GET', path, params={'limit': 1}, bearer=bearer)
    records = checked_revisions(result, node_id)
    latest = records[0] if records else None
    if not backup_revision_matches(reference, latest):
        confirmed_revision = expected + 1
        if latest and latest['revision'] > confirmed_revision:
            result = cloud_runtime.request('GET', path, params={'limit': 1, 'before': confirmed_revision + 1}, bearer=bearer)
            records = checked_revisions(result, node_id)
        confirmed = records[0] if records else None
        if (not confirmed or confirmed['revision'] != confirmed_revision or confirmed['operation_id'] != queued_operation
                or confirmed['device_uid'] != uid or not confirmed['credentials_complete']):
            raise HTTPException(409, 'node_configuration_revision_conflict')
        config, raw_digest, public_digest = payload_json(value['configuration'])
        if confirmed['configuration_hash'] != public_digest:
            raise HTTPException(409, 'node_configuration_revision_conflict')
        with database() as conn:
            confirmed_usb_scope(conn, node_id, uid, operation, config, raw_digest)
        return {'state': 'queued', 'operation_id': queued_operation}
    previous_uid = latest['device_uid'] if latest and latest['device_uid'] != uid else None
    return usb_capture(node_id, value, expected_revision=expected, expected_backup=reference,
                       previous_device_uid=previous_uid)


def checked_revisions(result, node_id):
    revisions = result.get('revisions') if isinstance(result, dict) else None
    if not isinstance(revisions, list):
        raise CloudError('node_configuration_response_invalid')
    records = []
    for entry in revisions:
        if (not isinstance(entry, dict) or type(entry.get('node_id')) is not int or entry['node_id'] != node_id
                or type(entry.get('revision')) is not int or entry['revision'] < 1
                or not valid_uid(entry.get('device_uid'))
                or type(entry.get('credentials_complete')) is not bool
                or not isinstance(entry.get('configuration_hash'), str)
                or DIGEST.fullmatch(entry['configuration_hash']) is None
                or not isinstance(entry.get('operation_id'), str)
                or OPERATION.fullmatch(entry['operation_id']) is None
                or not isinstance(entry.get('created_at'), str)
                or entry.get('schema_version') != '3.8'):
            raise CloudError('node_configuration_response_invalid')
        records.append({key: entry[key] for key in ('node_id', 'revision', 'device_uid', 'operation_id',
                                                     'schema_version', 'configuration_hash',
                                                     'credentials_complete', 'created_at')})
    return records


def status(node_id):
    with database() as conn:
        scope = cloud_runtime.deployment_id()
    outbox = sync_queue()
    outbox.initialize()
    local = outbox.status(scope, node_id)
    local['recovery_enrollment'] = None
    try:
        remote = cloud_runtime.request('GET', cloud_path(node_id))
        local.update(revisions=checked_revisions(remote, node_id), server_available=True)
        enrollment = remote.get('recovery_enrollment')
        if (isinstance(enrollment, dict) and enrollment.get('state') == 'enrolled'
                and valid_uid(enrollment.get('device_uid'))):
            local['recovery_enrollment'] = dict(device_uid=enrollment['device_uid'], state='enrolled')
    except CloudError:
        local.update(revisions=[], server_available=False)
    return local


def compare(node_id, value, bearer):
    uid = value['device_uid']
    config, _, configuration_digest = payload_json(value['configuration'])
    with database() as conn:
        scope = cloud_runtime.deployment_id()
        require_binding(conn, node_id, uid)
        validate_identity(config, scope, node_id, uid)
    result = cloud_runtime.request('GET', cloud_path(node_id), params={'limit': 1}, bearer=bearer)
    records = checked_revisions(result, node_id)
    revision = records[0] if records else None
    credentials_verified = False
    if revision is None:
        state = 'missing'
    elif revision['device_uid'] != uid:
        with database() as conn:
            state = 'different' if replacement_recorded(conn, node_id, uid, revision['device_uid']) else 'device_mismatch'
    elif revision['configuration_hash'] == configuration_digest:
        state = 'match'
        if revision['credentials_complete']:
            _, archived = restored_configuration(node_id, revision, scope, bearer)
            state = 'match' if archived == config else 'different'
            credentials_verified = True
    else:
        state = 'different'
    return {'state': state, 'revision': revision, 'credentials_verified': credentials_verified}


def restored_configuration(node_id, expected_backup, scope, bearer):
    revision = expected_backup['revision']
    result = cloud_runtime.request('POST', f'{cloud_path(node_id)}/{revision}/restore', bearer=bearer)
    metadata = checked_revisions({'revisions': [result]}, node_id)[0]
    config = result.get('configuration')
    if not backup_revision_matches(expected_backup, metadata):
        raise HTTPException(409, 'node_configuration_revision_conflict')
    if not metadata['credentials_complete']:
        raise CloudError('node_configuration_response_invalid')
    source_uid = metadata['device_uid']
    validate_identity(config, scope, node_id, source_uid)
    try:
        digest = public_configuration_hash(json.dumps(config, ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError, RecursionError):
        raise CloudError('node_configuration_response_invalid') from None
    if digest != metadata['configuration_hash']:
        raise CloudError('node_configuration_response_invalid')
    return metadata, config


def replacement_configuration(revision, uid, source_uid, config):
    if 'device_uid' in config['node']:
        config = {**config, 'node': {**config['node'], 'device_uid': uid}}
    return {'revision': revision, 'device_uid': uid, 'source_device_uid': source_uid, 'configuration': config}


def restore(node_id, revision, value, bearer):
    uid, expected = value['device_uid'], value['expected_backup']
    if revision != expected['revision']:
        raise HTTPException(409, 'node_configuration_revision_conflict')
    with database() as conn:
        require_no_cutover(conn, node_id)
        scope = cloud_runtime.deployment_id()
        require_binding(conn, node_id, uid)
    metadata, config = restored_configuration(node_id, expected, scope, bearer)
    source_uid = metadata['device_uid']
    # Se comprueba otra vez por si cambió el equipo mientras respondía el Servidor.
    with database() as conn:
        require_no_cutover(conn, node_id)
        require_binding(conn, node_id, uid)
        if scope != cloud_runtime.deployment_id():
            raise HTTPException(409, 'node_configuration_scope_mismatch')
        if source_uid != uid and not replacement_recorded(conn, node_id, uid, source_uid):
            raise HTTPException(409, 'node_configuration_device_mismatch')
    return replacement_configuration(revision, uid, source_uid, config)


def inactive_nodes():
    scope = cloud_runtime.deployment_id()
    inactive, pending = [], []
    with database() as conn:
        rows = conn.execute('''SELECT origin,uid,operation_id,active,changed_at
            FROM identity_node_activations a WHERE deployment_id=? AND id=(
                SELECT MAX(id) FROM identity_node_activations WHERE uid=a.uid AND deployment_id=a.deployment_id)
            ORDER BY origin,uid''', (scope,))
        for node, uid, operation, active, changed_at in rows:
            if changed_at is None:
                pending.append(dict(node_id=node, device_uid=uid, operation_id=operation, active=bool(active)))
            elif not active:
                catalog = conn.execute('''SELECT catalog_json FROM identity_catalogs
                    WHERE origin=? AND uid=? ORDER BY rowid DESC LIMIT 1''', (node, uid)).fetchone()
                name = json.loads(catalog[0]).get('node_name') if catalog else None
                available = not conn.execute('SELECT 1 FROM identity_bindings WHERE origin=? OR uid=?',
                                             (node, uid)).fetchone() and not identity.pending_activation(conn, node)
                inactive.append(dict(node_id=node, device_uid=uid, name=name, changed_at=changed_at,
                                     can_reactivate=available))
    return dict(inactive=inactive, pending=pending)


def activation_status(node, bearer):
    result = cloud_runtime.request('GET', f'node-configurations/{node}/activation', bearer=bearer)
    if (not isinstance(result, dict) or set(result) != {'node_id', 'device_uid', 'inactive'}
            or type(result['node_id']) is not int or result['node_id'] != node
            or (result['device_uid'] is not None and not valid_uid(result['device_uid']))
            or not isinstance(result['inactive'], list) or not all(map(valid_uid, result['inactive']))):
        raise HTTPException(503, 'node_activation_unavailable')
    with database() as conn:
        pending = identity.pending_activation(conn, node)
        if pending:
            return dict(result, pending=dict(operation_id=pending[0], device_uid=pending[1], active=bool(pending[2])))
    return result


def change_activation(node, value, bearer):
    operation, uid, active = value['operation_id'], value['device_uid'], value['active']
    with setup_state.runtime_write_access() as allowed:
        if not allowed:
            raise HTTPException(503, 'node_activation_unavailable')
        scope = cloud_runtime.deployment_id()
        try:
            with database(write=True) as conn:
                retry = identity.pending_activation(conn, node) is not None
                applied = identity.reserve_activation(conn, scope, node, uid, active, operation)
            if applied is not None:
                return dict(value, node_id=node, changed_at=applied)
            # La espera de red se hace fuera de la transacción de escritura.
            # Si se pierde la respuesta se conserva la operación para repetirla.
            try:
                result = cloud_runtime.request('PUT', f'node-configurations/{node}/activation',
                                               body=value, bearer=bearer)
            except CloudError as error:
                if error.code == 'node_activation_conflict' or (not retry and error.status in (400, 401, 403, 404, 422)):
                    with database(write=True) as conn:
                        conn.execute('DELETE FROM identity_node_activations WHERE operation_id=? AND changed_at IS NULL',
                                     (operation,))
                raise
            if (not isinstance(result, dict) or type(result.get('changed_at')) is not int or result['changed_at'] <= 0
                    or type(result.get('node_id')) is not int or result.get('active') is not active
                    or result != dict(value, node_id=node, changed_at=result['changed_at'])
                    or cloud_runtime.deployment_id() != scope):
                raise HTTPException(503, 'node_activation_unavailable')
            with database(write=True) as conn:
                identity.confirm_activation(conn, node, uid, active, operation, result['changed_at'])
            return result
        except ValueError:
            raise HTTPException(409, 'node_activation_conflict') from None


def valid_backup_revision(value):
    return (isinstance(value, dict) and value.keys() == set(BACKUP_REVISION_FIELDS)
            and type(value['revision']) is int and 1 <= value['revision'] <= 2**63 - 1
            and valid_uid(value['device_uid'])
            and isinstance(value['operation_id'], str) and OPERATION.fullmatch(value['operation_id']) is not None
            and isinstance(value['configuration_hash'], str) and DIGEST.fullmatch(value['configuration_hash']) is not None)


async def body(request, fields, *, allow_no_backup=False):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'node_configuration_json_required')
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, 'node_configuration_too_large')
        raw.extend(chunk)
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(422, 'node_configuration_invalid') from None
    if 'active' in fields:
        if (not isinstance(value, dict) or value.keys() != fields or type(value['active']) is not bool
                or not valid_uid(value['device_uid']) or not isinstance(value['operation_id'], str)
                or not OPERATION.fullmatch(value['operation_id'])):
            raise HTTPException(422, 'node_activation_invalid')
        return value
    if (not isinstance(value, dict) or value.keys() != fields
            or any(not isinstance(item, str) for key, item in value.items()
                   if key not in ('expected_backup', 'boot_id'))
            or not valid_uid(value['device_uid'])):
        raise HTTPException(422, 'node_configuration_invalid')
    if 'expected_backup' in fields:
        expected = value['expected_backup']
        if not (allow_no_backup and expected is None) and not valid_backup_revision(expected):
            raise HTTPException(422, 'node_configuration_invalid')
    if 'boot_id' in fields and (type(value['boot_id']) is not int or not 1 <= value['boot_id'] <= 0xFFFFFFFF):
        raise HTTPException(422, 'node_configuration_invalid')
    if ('catalog_tag' in fields and not re.fullmatch(r'[0-9a-f]{16}', value['catalog_tag'])
            or 'nonce' in fields and (not OPERATION.fullmatch(value['nonce']) or value['nonce'] == '0' * 32)
            or 'request_id' in fields and (not OPERATION.fullmatch(value['request_id']) or value['request_id'] == '0' * 32)
            or 'csr' in fields and not 1 <= len(value['csr']) <= 16_384
            or 'signature' in fields and node_replacement_mqtt.decode_b64(value['signature'], 512) is None):
        raise HTTPException(422, 'node_configuration_invalid')
    return value


def router_for(get_manager):
    router = APIRouter(prefix='/api/node-backups')

    async def run(request, operation, *, fields=None, admin=False, identify_owner=False, allow_no_backup=False):
        manager = get_manager()
        if manager is None:
            raise HTTPException(503, 'identity_configuration_required')
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            item = await manager.require_async(sid)
            loaded_access = item.access or await manager.run_identity(current_access, item)

            def authorize():
                if not manager.is_current(sid, item):
                    raise AuthenticationError('identity_session_expired')
                access = item.access or loaded_access
                if not access.get('canManage') and (admin or 'nodes.configure' not in access.get('permissions', ())):
                    raise HTTPException(403, 'node_configuration_operation_forbidden')
                if fields is not None:
                    manager.verify_csrf(item, csrf)

            if fields is not None:
                ensure_origin(request, manager)
            authorize()
            value = await body(request, fields, allow_no_backup=allow_no_backup) if fields is not None else None

            def execute():
                with item.lock:
                    authorize()
                    token = item.adapter.tokens['access_token'] if admin else None
                    if not identify_owner:
                        return operation(value, token)
                    subject = item.adapter.claims.get('sub')
                    if not isinstance(subject, str) or not subject:
                        raise AuthenticationError('identity_session_expired')
                    principal = json.dumps([manager.settings.issuer, subject], separators=(',', ':')).encode('utf-8')
                    owner = hashlib.sha256(principal).hexdigest()
                    return operation(value, token, owner)

            return response(await manager.run_identity(execute))
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status, error.code) from None
        except (OutboxError, RemoteBackupError) as error:
            status_code = 409 if error.code == 'node_configuration_operation_conflict' else 503
            raise HTTPException(status_code, error.code) from None

    @router.get('/replacement-authority')
    async def node_replacement_authority(request: Request):
        return await run(request, lambda _value, _token: replacement_authority())

    @router.get('/inactive')
    async def inactive_node_list(request: Request):
        return await run(request, lambda _value, _token: inactive_nodes(), admin=True)

    @router.get('/{node_id}/activation')
    async def get_node_activation(node_id: NodeId, request: Request):
        return await run(request, lambda _value, token: activation_status(node_id, token), admin=True)

    @router.put('/{node_id}/activation')
    async def set_node_activation(node_id: NodeId, request: Request):
        return await run(request, lambda value, token: change_activation(node_id, value, token),
                         fields={'operation_id', 'device_uid', 'active'}, admin=True)

    @router.get('/{node_id}')
    async def node_backup_status(node_id: NodeId, request: Request):
        return await run(request, lambda _value, _token: status(node_id))

    @router.post('/{node_id}/usb-confirmations')
    async def capture_usb_node_configuration(node_id: NodeId, request: Request):
        return await run(request, lambda value, _token: usb_capture(node_id, value),
                         fields={'device_uid', 'operation_id', 'configuration'})

    @router.post('/{node_id}/remote-backup-key')
    async def provision_remote_node_backup_key(node_id: NodeId, request: Request):
        return await run(request, lambda value, _token: remote_backup_usb_key(node_id, value),
                         fields={'device_uid'}, admin=True)

    @router.post('/{node_id}/remote-backup-key-confirmation')
    async def confirm_remote_node_backup_key(request: Request, node_id: NodeId):
        return await run(request, lambda value, _token: confirm_remote_backup_usb_key(node_id, value),
                         fields={'device_uid', 'key_sha256'}, admin=True)

    @router.post('/{node_id}/remote-backup-usb')
    async def capture_remote_node_backup_using_usb(node_id: NodeId, request: Request):
        return await run(request, lambda value, _token: capture_remote_backup_usb(node_id, value),
                         fields={'device_uid', 'operation_id', 'config_hash', 'configuration'})

    @router.post('/{node_id}/adopt')
    async def adopt_node_configuration(node_id: NodeId, request: Request):
        return await run(request, lambda value, token: adopt(node_id, value, token),
                         fields={'device_uid', 'operation_id', 'configuration', 'expected_backup'},
                         admin=True, allow_no_backup=True)

    @router.post('/{node_id}/comparison')
    async def compare_node_configuration(node_id: NodeId, request: Request):
        return await run(request, lambda value, token: compare(node_id, value, token),
                         fields={'device_uid', 'configuration'}, admin=True)

    @router.post('/{node_id}/revisions/{revision}/restore')
    async def restore_node_configuration(node_id: NodeId, revision: Revision, request: Request):
        return await run(request, lambda value, token: restore(node_id, revision, value, token),
                         fields={'device_uid', 'expected_backup'}, admin=True)

    @router.post('/{node_id}/replacements')
    async def reserve_node_replacement(node_id: NodeId, request: Request):
        return await run(request, lambda value, token, owner: reserve_replacement(node_id, value, token, owner),
                         fields={'device_uid', 'previous_device_uid'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/restore')
    async def restore_for_node_replacement(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: restore_replacement(node_id, operation_id, value, token, owner),
                         fields={'device_uid', 'expected_backup'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/prepare')
    async def prepare_node_replacement(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: prepare_replacement(node_id, operation_id, value, token, owner),
                         fields={'device_uid', 'configuration', 'expected_backup'}, admin=True, identify_owner=True,
                         allow_no_backup=True)

    @router.post('/{node_id}/replacements/{operation_id}/network-permit')
    async def authorize_node_replacement_network(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: network_permit(node_id, operation_id, value, token, owner),
                         fields={'device_uid', 'configuration', 'boot_id'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/commit-network')
    async def commit_node_network_replacement(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: commit_network_replacement(node_id, operation_id, value, token, owner),
                         fields={'device_uid', 'configuration', 'boot_id', 'catalog_tag', 'nonce'},
                         admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-identity')
    async def enroll_mqtt_replacement(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: mqtt_replacement_identity(node_id, operation_id, value, token, owner),
                         fields=MQTT_SCOPE_FIELDS | {'csr', 'catalog_tag'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-ack')
    async def acknowledge_mqtt_replacement_probe(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: acknowledge_mqtt_replacement(
                            node_id, operation_id, value, token, owner, phase='probe'),
                         fields=MQTT_SCOPE_FIELDS | {'signature'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-prepare-cutover')
    async def prepare_mqtt_replacement_transfer(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: prepare_mqtt_replacement_cutover(node_id, operation_id, value, token, owner),
                         fields=MQTT_SCOPE_FIELDS, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-cutover-ack')
    async def acknowledge_mqtt_replacement_cutover(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: acknowledge_mqtt_replacement(
                            node_id, operation_id, value, token, owner, phase='cutover'),
                         fields=MQTT_SCOPE_FIELDS | {'signature'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-commit')
    async def apply_mqtt_replacement(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: commit_mqtt_replacement(node_id, operation_id, value, token, owner),
                         fields=MQTT_SCOPE_FIELDS, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-resume-status')
    async def get_mqtt_replacement_resume_status(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: mqtt_replacement_resume_status(
                            node_id, operation_id, value, token, owner),
                         fields={'device_uid', 'configuration', 'boot_id'}, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-resume-prepare')
    async def prepare_mqtt_replacement_resume(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: mqtt_replacement_resume(
                            node_id, operation_id, value, token, owner, confirm=False),
                         fields=MQTT_RESUME_FIELDS, admin=True, identify_owner=True)

    @router.post('/{node_id}/replacements/{operation_id}/mqtt-resume-commit')
    async def commit_mqtt_replacement_resume(node_id: NodeId, operation_id: OperationId, request: Request):
        return await run(request, lambda value, token, owner: mqtt_replacement_resume(
                            node_id, operation_id, value, token, owner, confirm=True),
                         fields=MQTT_RESUME_FIELDS | {'signature'}, admin=True, identify_owner=True)

    return router
