"""Entrega un plan TLS público al Gateway autorizado y recibe su confirmación."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .certificate_operation_routes import _require_service_scope, worker_call


PATH = '/public-trust-transition'
router = APIRouter(prefix='/certificates', tags=['certificates'])


class PublicTrustAcknowledgement(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    request_id: str = Field(pattern='^[0-9a-f]{32}$')
    candidate_fingerprint: str = Field(pattern='^[0-9a-f]{64}$')
    next_root_fingerprint: str = Field(pattern='^[0-9a-f]{64}$')
    bundle_fingerprint: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')
    device_uid: str | None = Field(default=None, pattern='^[0-9a-f]{12}$')
    purpose: Literal['supernode_mqtt'] | None = None
    client_fingerprint: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')
    publisher_id: int | None = Field(default=None, ge=1, le=254)


@router.get(PATH)
def public_trust_plan():
    gateway = _require_service_scope()
    return worker_call({'action': 'public_trust_plan', 'deployment_id': gateway.deployment_id})


@router.post(PATH + '/ack')
def acknowledge_public_trust(body: PublicTrustAcknowledgement):
    gateway = _require_service_scope()
    return worker_call({'action': 'ack_public_trust', 'deployment_id': gateway.deployment_id,
                        'gateway_fingerprint': gateway.fingerprint,
                        'evidence': body.model_dump(exclude_none=True)})
