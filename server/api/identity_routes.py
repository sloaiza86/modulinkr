"""Renovación de la identidad propia sin acceso a PostgreSQL."""
import hashlib
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .context import principal, registry_context
from .certificate_policy import client_certificate_timing
from .equipment_authority import issuer_response, previous_certificate
from .errors import ApiError
from .issuer import validate_request

router = APIRouter()


class RenewalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(min_length=32, max_length=36)
    csr: str = Field(min_length=1, max_length=16384)


@router.get('/identity')
def get_gateway_identity():
    gateway = principal()
    return {'device_uid': gateway.device_uid, 'deployment_id': gateway.deployment_id,
            'purpose': gateway.purpose, 'fingerprint': gateway.fingerprint}


@router.post('/identity/renewals')
def renew_gateway_identity(body: RenewalRequest, request: Request):
    gateway = principal()
    gateway.require('identity.renew')
    try:
        identifier = UUID(body.request_id).hex
    except ValueError:
        raise ApiError(400, 'enrollment_request_id_invalid') from None
    validate_request(body.csr, gateway.device_uid, 'gateway_api')
    registry = registry_context.get()
    previous = previous_certificate(registry, gateway.fingerprint, gateway.device_uid, gateway.deployment_id, gateway.purpose)
    # El ámbito procede del mTLS vigente; el cuerpo no puede seleccionar otro equipo.
    actor = hashlib.sha256(('gateway-renewal:' + gateway.device_uid).encode()).hexdigest()
    certificate = registry.begin_enrollment(identifier, actor, gateway, gateway.device_uid,
        hashlib.sha256(body.csr.encode()).hexdigest(), purpose='gateway_api')
    if certificate is None:
        try:
            certificate = request.app.state.issuer.issue(body.csr, gateway.device_uid, 'gateway_api')
            registry.register(certificate, gateway.device_uid, gateway.deployment_id, 'gateway_api',
                              gateway_fingerprint=gateway.fingerprint)
            registry.complete_enrollment(identifier, certificate)
        except Exception:
            registry.release_enrollment(identifier)
            raise
    registry.authenticate(certificate)
    leaf = x509.load_pem_x509_certificate(certificate.encode())
    return {'request_id': identifier, 'device_uid': gateway.device_uid, 'state': 'issued',
            'certificate': certificate, 'fingerprint': leaf.fingerprint(hashes.SHA256()).hex(),
            'expires_at': leaf.not_valid_after_utc.isoformat(), **client_certificate_timing(leaf),
            **issuer_response(request.app.state.settings, certificate, previous)}
