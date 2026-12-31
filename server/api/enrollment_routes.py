"""Emisión de identidades MQTT iniciada por un Gateway autorizado."""
import base64
from hashlib import sha256
import hmac
import json
import re
from time import time
from typing import Annotated, Literal
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .context import connection, principal, registry_context
from .equipment_registry_runtime import record_equipment_change
from .errors import ApiError
from . import gateway_radio_sessions
from .gateway_replacement import (committed_radio_recovery_digest, current_radio_recovery_generation, radio_recovery_generation,
                                  radio_recovery_invitation_target)
from .gateway_recovery_ticket import INVITATION_TTL, RecoveryChallenge, seal, sign_invitation
from .issuer import validate_request
from .identities import authoritative_gateway, enrollment_authorizer, valid_uid
from .mqtt_routes import broker_endpoint, issue_identity
from .mqtt_policy import policy_applied
from .node_replacement_routes import _operator

router = APIRouter()


class SupernodeReplacement(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    previous_device_uid: str = Field(pattern='^[0-9a-f]{12}$')
    resolution_id: int = Field(ge=1, le=2**63 - 1)


class EnrollmentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(min_length=32, max_length=36)
    device_uid: str = Field(pattern='^[0-9a-f]{12}$')
    publisher_id: int = Field(ge=1, le=254)
    csr: str = Field(min_length=1, max_length=16384)
    replacement: SupernodeReplacement | None = None


class GatewayRecoveryEnrollment(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    node_id: int = Field(ge=1, le=254)
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    public_key: str = Field(pattern=r'^04[0-9a-f]{128}$')
    boot_id: int = Field(ge=1, le=0xFFFFFFFF)


class EquipmentRegistryRadioRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    action: Literal['status', 'reserve', 'commit']
    operation_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')
    expected_generation: int | None = Field(default=None, ge=0, lt=2**63 - 1)
    radio_profile_sha256: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    outcome: Literal['applied', 'unchanged'] | None = None


class GatewayRecoveryTransition(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    previous_gateway_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    operation_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    previous_generation: int = Field(ge=0, lt=0xFFFFFFFF)
    boot_id: int = Field(ge=1, le=0xFFFFFFFF)
    nonce: str = Field(pattern=r'^[0-9a-f]{32}$')
    radio_key: str = Field(pattern=r'^[0-9a-f]{32}$')


class GatewayRecoveryInvitation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    operation_id: str = Field(pattern=r'^[0-9a-f]{32}$')


class RecoveredSample(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    node_id: int = Field(ge=1, le=254)
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    boot_id: int = Field(ge=1, le=0xFFFFFFFF)
    ts: int = Field(ge=1, le=0xFFFFFFFF)
    seq: int = Field(ge=0, le=0xFFFF)


class GatewayRecoveryObservations(GatewayRecoveryInvitation):
    samples: list[RecoveredSample] = Field(min_length=1, max_length=16)


class AddressAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    operation_id: str = Field(pattern='^[0-9a-f]{32}$')
    device_uid: str = Field(pattern='^[0-9a-f]{12}$')
    previous_origin: int = Field(ge=1, le=254)
    node_id: int = Field(ge=1, le=254)
    state: Literal['prepared', 'confirmed', 'cancelled']


@router.post('/devices/gateway-radio-sessions/reserve')
def reserve_gateway_radio_sessions(body: gateway_radio_sessions.GatewaySessionRequest, request: Request, response: Response):
    gateway = principal()
    writer = gateway_radio_sessions.configured_writer(request.app.state.settings, gateway.deployment_id)
    result = gateway_radio_sessions.reserve(registry_context.get(), body, gateway=gateway, writer=writer)
    response.headers['Cache-Control'] = 'no-store'
    return result


def _require_current_recovery_gateway(registry, gateway):
    if (not authoritative_gateway(registry, gateway)
            or enrollment_authorizer(registry, gateway.deployment_id, gateway.fingerprint) != gateway.device_uid):
        raise ApiError(403, 'gateway_identity_retired')


def _require_recovery_node(registry, deployment, node_id, device_uid):
    with connection() as database, database.cursor() as cursor:
        cursor.execute('SELECT device_uid FROM nodes WHERE node_id=%s', (node_id,))
        holder = cursor.fetchone()
    latest_replacement = registry.execute('''SELECT device_uid FROM node_replacement_bindings
        WHERE deployment_id=? AND node_id=?''', (deployment, node_id)).fetchone()
    if (holder is None or holder[0] != device_uid
            or latest_replacement is not None and latest_replacement['device_uid'] != device_uid):
        raise ApiError(409, 'gateway_recovery_node_not_bound')


def _require_matching_recovery_operator(registry, deployment, operation, operator):
    existing = registry.execute('''SELECT operator FROM gateway_recovery_operators
        WHERE deployment_id=? AND operation_id=?
        UNION SELECT operator FROM gateway_recovery_transitions WHERE deployment_id=? AND operation_id=?''',
        (deployment, operation, deployment, operation)).fetchall()
    if any(row['operator'] != operator for row in existing):
        raise ApiError(409, 'gateway_recovery_transition_conflict')


def _bind_recovery_operator(registry, deployment, operation, operator, *, authorized_until=None):
    _require_matching_recovery_operator(registry, deployment, operation, operator)
    registry.execute('''INSERT INTO gateway_recovery_operators(deployment_id,operation_id,operator,authorized_until)
        VALUES(?,?,?,?) ON CONFLICT(deployment_id,operation_id) DO UPDATE SET
            authorized_until=COALESCE(excluded.authorized_until,gateway_recovery_operators.authorized_until)''',
        (deployment, operation, operator, authorized_until))


def _invited_recovery_operator(registry, deployment, operation):
    now = int(time())
    invited = registry.execute('''SELECT operator FROM gateway_recovery_operators
        WHERE deployment_id=? AND operation_id=? AND authorized_until>? AND authorized_until<=?''',
        (deployment, operation, now, now + INVITATION_TTL)).fetchone()
    if invited is None:
        raise ApiError(403, 'gateway_recovery_invitation_required')
    return invited['operator']


@router.post('/devices/gateway-recovery-enrollments')
def enroll_gateway_recovery(body: GatewayRecoveryEnrollment, request: Request):
    gateway = principal()
    gateway.require('device.enroll')
    if not valid_uid(body.device_uid) or body.device_uid in (gateway.device_uid, gateway.deployment_id):
        raise ApiError(422, 'gateway_recovery_recipient_invalid')
    public_key = bytes.fromhex(body.public_key)
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
    except ValueError:
        raise ApiError(422, 'gateway_recovery_recipient_invalid') from None

    return record_equipment_change(request, gateway.deployment_id, lambda: _record_gateway_recovery_enrollment(
        gateway, body, public_key))


def _record_gateway_recovery_enrollment(gateway, body, public_key):
    deployment = gateway.deployment_id
    with registry_context.get().connection() as registry:
        registry.execute('BEGIN IMMEDIATE')
        _require_current_recovery_gateway(registry, gateway)
        _require_recovery_node(registry, deployment, body.node_id, body.device_uid)

        existing = registry.execute('''SELECT deployment_id,device_uid,public_key FROM gateway_recovery_enrollments
            WHERE device_uid=? OR public_key=?''', (body.device_uid, public_key)).fetchall()
        if any(tuple(row) != (deployment, body.device_uid, public_key) for row in existing):
            raise ApiError(409, 'gateway_recovery_enrollment_conflict')
        generation = current_radio_recovery_generation(registry, deployment, gateway.device_uid)
        registry.execute('''INSERT INTO gateway_recovery_enrollments
            (device_uid,deployment_id,node_id,public_key,boot_id,first_generation)
            VALUES(?,?,?,?,?,?) ON CONFLICT(device_uid) DO UPDATE SET node_id=excluded.node_id,
                boot_id=MAX(gateway_recovery_enrollments.boot_id,excluded.boot_id),
                first_generation=COALESCE(gateway_recovery_enrollments.first_generation,excluded.first_generation)''',
            (body.device_uid, deployment, body.node_id, public_key, body.boot_id, generation))
    return {'state': 'enrolled', **body.model_dump()}


@router.post('/devices/equipment-registry-radio')
def equipment_registry_radio(body: EquipmentRegistryRadioRequest, request: Request, response: Response):
    gateway = principal()
    gateway.require('device.enroll')
    with registry_context.get().connection() as registry:
        _require_current_recovery_gateway(registry, gateway)
    if body.action == 'status' and body.model_fields_set != {'action'}:
        raise ApiError(422, 'request_invalid')
    values = body.model_dump()
    if body.action == 'commit' and values['outcome'] is None:
        values['outcome'] = 'applied'
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.equipment_registry.radio(gateway, **values)


def _restored_radio_profile(registry, deployment, operation, gateway_uid, generation, *, previous=None):
    available = registry.execute('''SELECT 1 FROM sqlite_schema
        WHERE type='table' AND name='equipment_recovery_activations' ''').fetchone()
    if available is None:
        return None
    stored = registry.execute('SELECT receipt FROM equipment_recovery_activations WHERE deployment_id=?',
                              (deployment,)).fetchone()
    if stored is None:
        return None
    try:
        receipt = json.loads(stored[0])
        if (type(receipt) is not dict or receipt.get('deployment_id') != deployment
                or receipt.get('state') != 'activated' or not isinstance(receipt.get('anchor_operation'), str)):
            raise ValueError()
        if receipt['anchor_operation'] != operation:
            return None
        commitment = receipt.get('radio_profile_sha256')
        if (receipt.get('gateway_uid') != gateway_uid or type(receipt.get('radio_generation')) is not int
                or receipt['radio_generation'] != generation
                or receipt.get('gateway_uid_is_new') is not True
                or previous is not None and receipt.get('previous_gateway_uid') != previous
                or not isinstance(commitment, str) or not re.fullmatch(r'[0-9a-f]{64}', commitment)
                or commitment == '0' * 64):
            raise ValueError()
    except (ValueError, TypeError, RecursionError):
        raise ApiError(409, 'gateway_recovery_profile_invalid') from None
    return commitment


@router.post('/devices/gateway-recovery-enrollments/invitation')
def issue_gateway_recovery_invitation(body: GatewayRecoveryInvitation, request: Request, response: Response):
    gateway = principal()
    gateway.require('device.enroll')
    operator = _operator(request, gateway)
    deployment = gateway.deployment_id

    with registry_context.get().connection() as registry:
        registry.execute('BEGIN IMMEDIATE')
        _require_current_recovery_gateway(registry, gateway)
        previous, generation = radio_recovery_invitation_target(registry, deployment, body.operation_id, gateway.device_uid)
        profile_commitment = _restored_radio_profile(registry, deployment, body.operation_id,
                                                     gateway.device_uid, generation, previous=previous)
        committed_digest = committed_radio_recovery_digest(registry, deployment, body.operation_id, generation)
        signer = request.app.state.node_replacement_authority.gateway_recovery_signer(registry, deployment)
        issued = int(time())
        expires = issued + INVITATION_TTL
        try:
            invitation = sign_invitation(signer, deployment_uid=bytes.fromhex(deployment), previous_uid=bytes.fromhex(previous),
                replacement_uid=bytes.fromhex(gateway.device_uid), operation_id=bytes.fromhex(body.operation_id),
                generation=generation, issued_at=issued, expires_at=expires)
        except ValueError as error:
            raise ApiError(422, str(error)) from None
        _bind_recovery_operator(registry, deployment, body.operation_id, operator, authorized_until=expires)

    response.headers['Cache-Control'] = 'no-store'
    result = {'invitation': base64.b64encode(invitation).decode('ascii'), 'generation': generation,
              'previous_gateway_uid': previous, 'committed_radio_key_sha256': committed_digest}
    if profile_commitment is not None:
        result['previous_profile_sha256'] = profile_commitment
    return result


@router.post('/devices/gateway-recovery-enrollments/{node_id}/transition')
def issue_gateway_recovery_transition(node_id: Annotated[int, Path(ge=1, le=254)], body: GatewayRecoveryTransition,
                                      request: Request, response: Response):
    gateway = principal()
    gateway.require('device.enroll')
    requested_operator = _operator(request, gateway) if request.headers.getlist('authorization') else None
    deployment = gateway.deployment_id
    radio_key = bytes.fromhex(body.radio_key)
    digest = sha256(radio_key).digest()
    challenge = RecoveryChallenge(bytes.fromhex(deployment), node_id, bytes.fromhex(body.device_uid),
                                  bytes.fromhex(body.previous_gateway_uid), bytes.fromhex(gateway.device_uid),
                                  bytes.fromhex(body.operation_id), body.previous_generation, body.boot_id,
                                  bytes.fromhex(body.nonce))

    def validate(registry):
        _require_current_recovery_gateway(registry, gateway)
        generation = radio_recovery_generation(registry, deployment, body.operation_id, gateway.device_uid,
                                               body.previous_gateway_uid, body.previous_generation)
        profile = _restored_radio_profile(registry, deployment, body.operation_id, gateway.device_uid, generation)
        operator = (requested_operator if requested_operator is not None else
                    _invited_recovery_operator(registry, deployment, body.operation_id))
        _require_recovery_node(registry, deployment, node_id, body.device_uid)
        enrolled = registry.execute('''SELECT public_key,boot_id,first_generation FROM gateway_recovery_enrollments
            WHERE deployment_id=? AND device_uid=? AND node_id=?''', (deployment, body.device_uid, node_id)).fetchone()
        if (enrolled is None or enrolled['first_generation'] is None
                or body.previous_generation < enrolled['first_generation'] or body.boot_id < enrolled['boot_id']):
            raise ApiError(409, 'gateway_recovery_enrollment_not_current')
        _require_matching_recovery_operator(registry, deployment, body.operation_id, operator)
        committed = committed_radio_recovery_digest(registry, deployment, body.operation_id, generation)
        if committed is not None and not hmac.compare_digest(committed, digest.hex()):
            raise ApiError(409, 'gateway_recovery_transition_conflict')
        if not any(challenge.nonce) or len({challenge.node_uid, challenge.previous_uid, challenge.replacement_uid}) != 3:
            raise ApiError(422, 'gateway_recovery_ticket_invalid')
        if not any(radio_key):
            raise ApiError(422, 'gateway_recovery_radio_key_invalid')
        return generation, profile, operator, enrolled, committed

    with registry_context.get().connection() as registry:
        generation, profile, _, _, committed = validate(registry)

    def needs_publication():
        with registry_context.get().connection() as registry:
            return committed_radio_recovery_digest(registry, deployment, body.operation_id, generation) is None

    def issue():
        with registry_context.get().connection() as registry:
            registry.execute('BEGIN IMMEDIATE')
            current_generation, current_profile, operator, enrolled, current_digest = validate(registry)
            if ((current_generation, current_profile) != (generation, profile)
                    or committed is not None and current_digest is None):
                raise ApiError(409, 'gateway_recovery_transition_conflict')
            _bind_recovery_operator(registry, deployment, body.operation_id, operator)
            signer = request.app.state.node_replacement_authority.gateway_recovery_signer(registry, deployment)
            try:
                ticket, envelope = seal(signer, enrolled['public_key'], challenge, generation, radio_key)
            except ValueError as error:
                raise ApiError(422, str(error)) from None
            if current_digest is None:
                registry.execute('INSERT INTO gateway_recovery_transitions VALUES(?,?,?,?)',
                                 (deployment, body.operation_id, operator, digest))
                registry.execute('INSERT INTO gateway_recovery_radio_generations VALUES(?,?,?)',
                                 (deployment, generation, digest))
            registry.execute('''INSERT INTO gateway_recovery_issues VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING''',
                             (deployment, body.operation_id, node_id, body.device_uid, body.boot_id, time()))
        return ticket, envelope

    if committed is None:
        ticket, envelope = request.app.state.equipment_registry.run(
            deployment, issue, require_writer=profile is not None, needs_publication=needs_publication)
    else:
        ticket, envelope = issue()

    response.headers['Cache-Control'] = 'no-store'
    return {'ticket': base64.b64encode(ticket).decode('ascii'), 'envelope': base64.b64encode(envelope).decode('ascii'),
            'generation': generation}


def _confirmed_recovery_samples(registry, deployment, body):
    candidates = []
    for slot, sample in enumerate(body.samples):
        uid, node_id = sample.device_uid, sample.node_id
        first = registry.execute('''SELECT MIN(issued_at) FROM gateway_recovery_issues
            WHERE deployment_id=? AND operation_id=? AND node_id=? AND device_uid=? AND boot_id<?
            AND NOT EXISTS(SELECT 1 FROM node_replacement_bindings
                WHERE deployment_id=? AND node_id=? AND device_uid<>?)''',
                                 (deployment, body.operation_id, node_id, uid, sample.boot_id,
                                  deployment, node_id, uid)).fetchone()[0]
        if first is not None:
            candidates.append((slot, node_id, uid, sample.boot_id, sample.ts, sample.seq, first))
    if not candidates:
        return []
    values = ','.join(['(%s::integer,%s::smallint,%s::text,%s::bigint,%s::bigint,%s::integer,%s::double precision)'] * len(candidates))
    with connection() as database, database.cursor() as cursor:
        cursor.execute(f'''SELECT wanted.slot FROM (VALUES {values})
            AS wanted(slot,origin,device_uid,boot_id,ts,seq,issued_at)
            JOIN nodes AS node ON node.node_id=wanted.origin AND node.device_uid=wanted.device_uid
            JOIN samples AS sample ON sample.origin=wanted.origin AND sample.device_uid=wanted.device_uid
                AND sample.boot_id=wanted.boot_id AND sample.ts=to_timestamp(wanted.ts) AND sample.seq=wanted.seq
            WHERE sample.source='lora' AND sample.received_at>=to_timestamp(wanted.issued_at)
            ORDER BY wanted.slot''', tuple(value for candidate in candidates for value in candidate))
        return [body.samples[slot].model_dump() for (slot,) in cursor.fetchall()]


@router.post('/devices/gateway-recovery-enrollments/observations')
def check_gateway_recovery_observations(body: GatewayRecoveryObservations, request: Request, response: Response):
    gateway = principal()
    gateway.require('device.enroll')
    deployment = gateway.deployment_id
    if (len({item.node_id for item in body.samples}) != len(body.samples)
            or any(not valid_uid(item.device_uid) for item in body.samples)):
        raise ApiError(422, 'gateway_recovery_observations_invalid')

    with registry_context.get().connection() as registry:
        registry.execute('BEGIN IMMEDIATE')
        _require_current_recovery_gateway(registry, gateway)
        _, generation = radio_recovery_invitation_target(registry, deployment, body.operation_id, gateway.device_uid)
        activation = registry.execute('''SELECT activated_at FROM gateway_replacements
            WHERE deployment_id=? AND state='activated' ORDER BY rowid DESC LIMIT 1''', (deployment,)).fetchone()[0]
        if activation is None or not policy_applied(request.app.state.settings, confirmed_revocations=True, since=activation):
            raise ApiError(503, 'gateway_recovery_broker_pending')
        confirmed = _confirmed_recovery_samples(registry, deployment, body)

    response.headers['Cache-Control'] = 'no-store'
    return {'operation_id': body.operation_id, 'generation': generation, 'confirmed': confirmed}


@router.post('/devices/address-assignments')
def assign_supernode_address(body: AddressAssignmentRequest, request: Request):
    gateway = principal()
    gateway.require('device.enroll')
    def assign():
        return registry_context.get().assign_mqtt_address(
            gateway, body.operation_id, body.device_uid, body.previous_origin, body.node_id, body.state)

    state, expires_at = record_equipment_change(request, gateway.deployment_id, assign)
    return {'operation_id': body.operation_id, 'device_uid': body.device_uid, 'previous_origin': body.previous_origin,
            'node_id': body.node_id, 'state': state, 'expires_at': expires_at,
            'policy_applied': policy_applied(request.app.state.settings)}


@router.post('/devices/enrollments')
def enroll_supernode(body: EnrollmentRequest, request: Request):
    gateway = principal()
    gateway.require('device.enroll')
    actor = request.headers.get('x-modulinkr-actor', '')
    if not re.fullmatch('[0-9a-f]{64}', actor):
        raise ApiError(403, 'operator_identity_required')
    validate_request(body.csr, body.device_uid, 'supernode_mqtt')
    broker_endpoint(request)
    return record_equipment_change(request, gateway.deployment_id,
                                   lambda: _enroll_supernode(body, request, gateway, actor))


def _enroll_supernode(body, request, gateway, actor):
    registry = registry_context.get()
    replacement = None
    if body.replacement is not None:
        previous_uid = body.replacement.previous_device_uid
        if not valid_uid(previous_uid) or previous_uid == body.device_uid:
            raise ApiError(400, 'mqtt_binding_invalid')
        try:
            identifier = UUID(body.request_id).hex
        except ValueError:
            raise ApiError(400, 'enrollment_request_id_invalid') from None
        replacement = registry.supernode_replacement(gateway, identifier, body.device_uid, body.publisher_id,
                                                      previous_uid, body.replacement.resolution_id)
        if replacement is not None:
            raise ApiError(409, 'node_mqtt_replacement_authorization_required')
    registry.bind_mqtt(body.device_uid, gateway.deployment_id, 'supernode_mqtt', body.publisher_id)
    return issue_identity(request, body.request_id, body.csr, body.device_uid, 'supernode_mqtt', actor)
