"""Emite permisos de prueba y de relevo para el Gateway autorizado."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from typing import Annotated

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .context import connection
from .equipment_registry_runtime import record_equipment_change
from .errors import ApiError
from .node_config_routes import gateway_principal
from .node_replacement_ticket import BootChallenge
from .user_routes import bearer, service


router = APIRouter(prefix='/node-replacement-tickets')
NodeId = Annotated[int, Path(ge=1, le=254)]
OperationId = Annotated[str, Path(pattern=r'^[0-9a-f]{32}$')]


class Preparation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    operation_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    previous_device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')


class NetworkChallenge(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    boot_id: int = Field(ge=1, le=0xFFFFFFFF)
    catalog_tag: str = Field(pattern=r'^[0-9a-f]{16}$')
    nonce: str = Field(pattern=r'^[0-9a-f]{32}$')
    permit_digest: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')

    def evidence(self):
        return BootChallenge(self.boot_id, bytes.fromhex(self.catalog_tag), bytes.fromhex(self.nonce))


class RelayChallenge(NetworkChallenge):
    relay_device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    node_id: int = Field(ge=1, le=254)


class Cutover(NetworkChallenge):
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')

class Resume(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    device_uid: str = Field(pattern=r'^[0-9a-f]{12}$')
    boot_id: int = Field(ge=1, le=0xFFFFFFFF)
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')


def _operator(request, gateway):
    management = service(request)
    with management.store.connection() as conn:
        identity = management.actor(bearer(request), gateway, conn, admin=True)['claims']
    scope = json.dumps([identity['iss'], identity['sub']], separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(scope).hexdigest()


def _attempt_owner(request):
    owner = request.headers.get('x-modulinkr-actor', '')
    if not re.fullmatch(r'[0-9a-f]{64}', owner):
        raise ApiError(403, 'operator_identity_required')
    return owner


def _ticket(response, value):
    response.headers['Cache-Control'] = 'no-store'
    return {'ticket': base64.b64encode(value).decode('ascii')}


@router.get('/authority')
def node_replacement_authority_key(request: Request, response: Response):
    gateway = gateway_principal()
    public_key = request.app.state.node_replacement_authority.public_key(gateway)
    response.headers['Cache-Control'] = 'no-store'
    return {'deployment_id': gateway.deployment_id, 'public_key': public_key.hex()}


@router.post('/nodes/{node_id}')
def prepare_node_replacement_ticket(node_id: NodeId, value: Preparation, request: Request, response: Response):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute('SELECT device_uid FROM nodes WHERE node_id=%s', (node_id,))
        previous = cursor.fetchone()
        cursor.execute('SELECT 1 FROM nodes WHERE device_uid=%s AND node_id<>%s LIMIT 1', (value.device_uid, node_id))
        if cursor.fetchone() is not None:
            raise ApiError(409, 'node_replacement_candidate_assigned')
    permit = request.app.state.node_replacement_authority.prepare(
        gateway, owner, node_id, value.operation_id, value.previous_device_uid, value.device_uid,
        value.configuration_hash, previous[0] if previous else None, now=int(time.time()),
    )
    return _ticket(response, permit)

@router.get('/operations/{operation_id}/applied')
def node_replacement_applied(operation_id: OperationId, request: Request, response: Response):
    gateway = gateway_principal()
    result = request.app.state.node_replacement_authority.applied(gateway, _operator(request, gateway), operation_id,
                                                                  now=int(time.time()))
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.post('/operations/{operation_id}/resume')
def resume_node_replacement_ticket(operation_id: OperationId, value: Resume, request: Request, response: Response):
    gateway = gateway_principal()
    proof = request.app.state.node_replacement_authority.resume(
        gateway, _operator(request, gateway), operation_id, value.device_uid, value.boot_id,
        value.configuration_hash, now=int(time.time()),
    )
    return _ticket(response, proof)


@router.post('/operations/{operation_id}/relay-admission')
def authorize_node_replacement_relay(operation_id: OperationId, value: RelayChallenge, request: Request, response: Response):
    gateway = gateway_principal()
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute('SELECT 1 FROM nodes WHERE device_uid=%s LIMIT 1', (value.relay_device_uid,))
        if cursor.fetchone() is None:
            raise ApiError(409, 'node_replacement_relay_unknown')
        cursor.execute('SELECT device_uid FROM nodes WHERE node_id=%s', (value.node_id,))
        incumbent = cursor.fetchone()
    permit = request.app.state.node_replacement_authority.relay_admission(
        gateway, _attempt_owner(request), operation_id, value.relay_device_uid, value.evidence(),
        (value.node_id, incumbent[0] if incumbent else None), now=int(time.time()), permit_digest=value.permit_digest,
    )
    return _ticket(response, permit)


@router.post('/operations/{operation_id}/welcome')
def authorize_node_replacement_network_test(operation_id: OperationId, value: NetworkChallenge, request: Request, response: Response):
    gateway = gateway_principal()
    proof = request.app.state.node_replacement_authority.welcome(
        gateway, _attempt_owner(request), operation_id, value.evidence(), now=int(time.time()),
        permit_digest=value.permit_digest,
    )
    return _ticket(response, proof)


@router.post('/operations/{operation_id}/commit')
def commit_node_replacement_ticket(operation_id: OperationId, value: Cutover, request: Request, response: Response):
    gateway = gateway_principal()
    owner = _operator(request, gateway)
    proof = record_equipment_change(request, gateway.deployment_id,
        lambda: request.app.state.node_replacement_authority.commit(gateway, owner, operation_id, value.evidence(),
            value.configuration_hash, now=int(time.time()), permit_digest=value.permit_digest))
    return _ticket(response, proof)
