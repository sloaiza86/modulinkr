"""Recibe desde el Gateway autorizado la prueba MQTT del perfil retenido."""

import base64
import hashlib
import time

from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import node_mqtt_probe
from .context import registry_context
from .equipment_registry_runtime import record_equipment_change
from .errors import ApiError
from .issuer import validate_request
from .mqtt_policy import policy_applied
from .mqtt_routes import broker_endpoint, issue_identity
from .node_config_routes import gateway_principal
from .node_replacement_routes import OperationId, _operator
from .node_replacement_ticket import BootChallenge, Phase

router = APIRouter(prefix='/node-replacement-tickets/operations')


class ProbeScope(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    boot_id: int = Field(ge=1, le=0xFFFFFFFF)


class MqttPreparation(ProbeScope):
    csr: str = Field(min_length=1, max_length=16384)
    catalog_tag: str = Field(pattern=r'^[0-9a-f]{16}$')


class MqttAcknowledgment(ProbeScope):
    signature: str = Field(min_length=1, max_length=684)


class MqttResume(ProbeScope):
    catalog_tag: str = Field(pattern=r'^[0-9a-f]{16}$')
    nonce: str = Field(pattern=r'^[0-9a-f]{32}$')


class MqttResumeConfirmation(MqttResume):
    signature: str = Field(min_length=1, max_length=684)


@router.post('/{operation_id}/mqtt-identity')
def prepare_mqtt_identity(operation_id: OperationId, value: MqttPreparation, request: Request, response: Response):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    registry = registry_context.get()
    authority = request.app.state.node_replacement_authority
    parsed = validate_request(value.csr, value.device_uid, 'supernode_mqtt')
    broker_endpoint(request)
    public = parsed.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    with registry.connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        ticket = authority._require_owner(conn, gateway, owner, operation_id)
        node_mqtt_probe.reserve(conn, ticket, value.request_id, value.device_uid, value.configuration_hash,
                               value.boot_id, bytes.fromhex(value.catalog_tag), hashlib.sha256(public).hexdigest(),
                               now=int(time.time()))
    result = issue_identity(request, value.request_id, value.csr, value.device_uid, 'supernode_mqtt', owner,
                            provisional_mqtt_probe=True)
    with registry.connection() as conn:
        authority._require_owner(conn, gateway, owner, operation_id)
        offer = node_mqtt_probe.offer(conn, gateway.deployment_id, operation_id, result['fingerprint'], now=int(time.time()))
    settings = request.app.state.settings
    if offer['replacement_state'] == 'activated':
        offer['replacement_policy_applied'] = policy_applied(
            settings, confirmed_revocations=True, since=offer['replacement_activated_at'])
    else:
        offer['probe_policy_applied'] = policy_applied(settings, confirmed_revocations=True)
    response.headers['Cache-Control'] = 'no-store'
    return {**result, **offer}


def _acknowledge(request, operation, value, *, cutover):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    with registry_context.get().connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        request.app.state.node_replacement_authority._require_owner(conn, gateway, owner, operation)
        return node_mqtt_probe.acknowledge(conn, gateway.deployment_id, operation, value.request_id, value.device_uid,
                                         value.configuration_hash, value.boot_id, value.signature, now=int(time.time()),
                                         cutover=cutover)


@router.post('/{operation_id}/mqtt-ack')
def acknowledge_mqtt_probe(operation_id: OperationId, value: MqttAcknowledgment, request: Request):
    return _acknowledge(request, operation_id, value, cutover=False)


@router.post('/{operation_id}/mqtt-cutover-ack')
def acknowledge_mqtt_cutover(operation_id: OperationId, value: MqttAcknowledgment, request: Request):
    return _acknowledge(request, operation_id, value, cutover=True)


@router.post('/{operation_id}/mqtt-prepare-cutover')
def prepare_mqtt_cutover(operation_id: OperationId, value: ProbeScope, request: Request, response: Response):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    proof, challenge = request.app.state.node_replacement_authority.prepare_mqtt_cutover(
        gateway, owner, operation_id, value.request_id, value.device_uid, value.configuration_hash,
        value.boot_id, now=int(time.time()),
    )
    response.headers['Cache-Control'] = 'no-store'
    return {'state': 'cutover_prepared', 'operation_id': operation_id,
            'ticket': base64.b64encode(proof).decode('ascii'), **challenge}


@router.post('/{operation_id}/mqtt-commit')
def commit_mqtt_replacement(operation_id: OperationId, value: ProbeScope, request: Request, response: Response):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    proof, activated_at = record_equipment_change(request, gateway.deployment_id,
        lambda: request.app.state.node_replacement_authority.commit_mqtt(gateway, owner, operation_id,
            value.request_id, value.device_uid, value.configuration_hash, value.boot_id, now=int(time.time())))
    response.headers['Cache-Control'] = 'no-store'
    applied = policy_applied(request.app.state.settings, confirmed_revocations=True, since=activated_at)
    result = {'state': 'transfer_recorded', 'operation_id': operation_id, 'replacement_policy_applied': applied}
    if applied:
        result['ticket'] = base64.b64encode(proof).decode('ascii')
    return result


def _resume_mqtt(operation, value, request, response, *, confirm):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    authority = request.app.state.node_replacement_authority
    evidence = BootChallenge(value.boot_id, bytes.fromhex(value.catalog_tag), bytes.fromhex(value.nonce))
    authority._validate_challenge(evidence)
    now = int(time.time())
    with registry_context.get().connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        ticket = authority._require_owner(conn, gateway, owner, operation)
        phase = Phase.COMMIT if confirm else Phase.MQTT_PREPARE

        def issue(expires):
            key, _ = authority._private_key(conn, gateway.deployment_id)
            return authority._issue(key, {**dict(ticket), 'expires_at': expires}, phase, now, evidence)

        if confirm:
            probe = node_mqtt_probe._probe(conn, gateway.deployment_id, operation)
            if probe is None or probe['activated_at'] is None or not policy_applied(
                    request.app.state.settings, confirmed_revocations=True, since=probe['activated_at']):
                raise ApiError(409, 'node_mqtt_resume_policy_pending')
            proof = node_mqtt_probe.commit_resume(conn, ticket, value.request_id, value.device_uid,
                value.configuration_hash, evidence, value.signature, issue, now=now)
            result = {'state': 'transfer_recorded'}
        else:
            proof, fingerprint = node_mqtt_probe.prepare_resume(conn, ticket, value.request_id, value.device_uid,
                value.configuration_hash, evidence, issue, now=now, ttl=authority.ttl)
            result = {'state': 'resume_prepared', 'fingerprint': fingerprint}
    response.headers['Cache-Control'] = 'no-store'
    return {**result, 'operation_id': operation, 'ticket': base64.b64encode(proof).decode('ascii')}


@router.post('/{operation_id}/mqtt-resume/prepare')
def prepare_mqtt_resume(operation_id: OperationId, value: MqttResume, request: Request, response: Response):
    return _resume_mqtt(operation_id, value, request, response, confirm=False)


@router.post('/{operation_id}/mqtt-resume/commit')
def commit_mqtt_resume(operation_id: OperationId, value: MqttResumeConfirmation, request: Request, response: Response):
    return _resume_mqtt(operation_id, value, request, response, confirm=True)
