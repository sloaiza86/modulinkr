"""Identidades y permisos MQTT limitados al despliegue autenticado."""
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Literal
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .certificate_policy import client_certificate_timing
from .context import principal, registry_context
from .equipment_authority import issuer_response, previous_certificate
from .errors import ApiError
from .issuer import validate_certificate, validate_request
from .mqtt_policy import policy_applied

router = APIRouter()


class MqttEnrollment(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(min_length=32, max_length=36)
    csr: str = Field(min_length=1, max_length=16384)
    purpose: Literal['gateway_mqtt', 'gateway_probe_mqtt']
    expected_fingerprint: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')


class DeviceRenewal(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(min_length=32, max_length=36)
    device_uid: str = Field(pattern='^[0-9a-f]{12}$')
    publisher_id: int = Field(ge=1, le=254)
    csr: str = Field(min_length=1, max_length=16384)
    expected_fingerprint: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')
    previous_fingerprint: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')


class CatalogDelegation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    device_uid: str = Field(pattern='^[0-9a-f]{12}$')
    publisher_id: int = Field(ge=1, le=254)
    owner_uid: str = Field(pattern='^[0-9a-f]{12}$')
    owner_id: int = Field(ge=1, le=254)


class DeviceIdentityCheck(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    device_uid: str = Field(pattern='^[0-9a-f]{12}$')
    publisher_id: int = Field(ge=1, le=254)
    fingerprint: str = Field(pattern='^[0-9a-f]{64}$')


class DeviceRenewalConfirmation(DeviceIdentityCheck):
    request_id: str = Field(pattern='^[0-9a-f]{32}$')


@router.post('/devices/identity-renewal-confirmations')
def confirm_supernode_identity(body: DeviceRenewalConfirmation):
    gateway = principal()
    gateway.require('device.renew')
    registry_context.get().confirm_supernode_renewal(gateway, body.request_id, body.device_uid,
                                                      body.publisher_id, body.fingerprint)
    return {'state': 'observed', 'request_id': body.request_id, 'fingerprint': body.fingerprint}


@router.post('/devices/identity-checks')
def check_supernode_identity(body: DeviceIdentityCheck):
    gateway = principal()
    gateway.require('device.enroll')
    registry = registry_context.get()
    with registry.connection() as conn:
        row = conn.execute("SELECT expires_at,revoked_at FROM certificates WHERE fingerprint=? AND device_uid=? AND deployment_id=? AND purpose='supernode_mqtt'",
            (body.fingerprint, body.device_uid, gateway.deployment_id)).fetchone()
    state = 'unknown' if row is None else 'revoked' if row['revoked_at'] is not None else 'expired' if row['expires_at'] <= time.time() else 'valid'
    if state == 'valid':
        try:
            registry.require_mqtt_binding(body.device_uid, gateway.deployment_id, body.publisher_id)
        except ApiError:
            state = 'reassignment_required'
    return {'state': state, 'device_uid': body.device_uid, 'fingerprint': body.fingerprint}


def broker_endpoint(request):
    if request.app.state.mqtt_endpoint is not None:
        return request.app.state.mqtt_endpoint.copy()
    try:
        path = Path(request.app.state.settings.mqtt_endpoint_file)
        if path.is_symlink() or path.stat().st_size > 32768 or path.stat().st_mode & 0o022:
            raise ValueError()
        value = json.loads(path.read_text())
        if (set(value) != {'host', 'port', 'server_ca'} or not isinstance(value['host'], str) or
                not re.fullmatch('[A-Za-z0-9.:-]{1,253}', value['host']) or
                type(value['port']) is not int or not 1 <= value['port'] <= 65535 or
                not isinstance(value['server_ca'], str) or not 1 <= len(value['server_ca']) <= 10240 or
                not x509.load_pem_x509_certificates(value['server_ca'].encode())):
            raise ValueError()
        return {**value, 'authentication': 'client_certificate',
                'mtls_enabled': Path('/etc/modulinkr/mqtt-mtls.enabled').is_file()}
    except (OSError, ValueError, TypeError, KeyError):
        raise ApiError(503, 'mqtt_endpoint_unavailable') from None


def issue_identity(request, request_id, csr, uid, purpose, actor, *, expected_fingerprint=None, previous_fingerprint=None,
                   replacement=None, provisional_mqtt_probe=False):
    gateway = principal()
    parsed = validate_request(csr, uid, purpose)
    try:
        identifier = UUID(request_id).hex
    except ValueError:
        raise ApiError(400, 'enrollment_request_id_invalid') from None
    registry = registry_context.get()
    registry.require_unrevoked_key(parsed, uid, purpose)
    fingerprint = expected_fingerprint or previous_fingerprint
    previous = (previous_certificate(registry, fingerprint, uid, gateway.deployment_id, purpose)
                if fingerprint else previous_certificate(registry, gateway.fingerprint, gateway.device_uid,
                                                         gateway.deployment_id, gateway.purpose))
    # Una nueva firma del mismo nodo no cambia la operación manual después de un reinicio.
    binding = csr.encode()
    if replacement is not None or provisional_mqtt_probe:
        binding = parsed.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    elif expected_fingerprint:
        binding = bytes.fromhex(expected_fingerprint) + parsed.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    certificate = registry.begin_enrollment(identifier, actor, gateway, uid,
        hashlib.sha256(binding).hexdigest(), purpose=purpose, restart_expired=True,
        previous_fingerprint=expected_fingerprint, replacement=replacement)
    if certificate is None:
        try:
            certificate = request.app.state.issuer.issue(csr, uid, purpose)
            validate_certificate(certificate, parsed, uid, purpose)
            registry.register(certificate, uid, gateway.deployment_id, purpose,
                              renewal_request=identifier if expected_fingerprint else None,
                              gateway_fingerprint=gateway.fingerprint,
                              replacement_request=identifier if replacement is not None else None,
                              provisional_mqtt_probe=identifier if provisional_mqtt_probe else None)
            if not expected_fingerprint and replacement is None and not provisional_mqtt_probe:
                registry.complete_enrollment(identifier, certificate)
        except Exception:
            registry.release_enrollment(identifier)
            raise
    identity = registry.authenticate(certificate)
    validate_certificate(certificate, parsed, uid, purpose)
    leaf = x509.load_pem_x509_certificate(certificate.encode())
    return {'request_id': identifier, 'device_uid': uid, 'deployment_id': gateway.deployment_id,
        'purpose': purpose, 'state': 'issued', 'certificate': certificate,
        'fingerprint': identity.fingerprint, 'expires_at': leaf.not_valid_after_utc.isoformat(),
        **client_certificate_timing(leaf),
        **issuer_response(request.app.state.settings, certificate, previous),
        'broker': broker_endpoint(request), 'server_time': int(time.time())}


@router.get('/mqtt/endpoint')
def get_mqtt_endpoint(request: Request):
    return {'deployment_id': principal().deployment_id, **broker_endpoint(request)}


@router.post('/mqtt/enrollments')
def enroll_gateway_mqtt(body: MqttEnrollment, request: Request):
    gateway = principal()
    gateway.require('mqtt.manage')
    broker_endpoint(request)
    publisher_id = 255 if body.purpose == 'gateway_mqtt' else 0
    registry = registry_context.get()
    if body.expected_fingerprint:
        parsed = validate_request(body.csr, gateway.device_uid, body.purpose)
        registry.require_unrevoked_key(parsed, gateway.device_uid, body.purpose)
        registry.require_renewal_key(parsed, gateway.device_uid, gateway.deployment_id, body.purpose,
                                     fingerprint=body.expected_fingerprint)
    registry.bind_mqtt(gateway.device_uid, gateway.deployment_id, body.purpose, publisher_id)
    actor = hashlib.sha256(('gateway-mqtt:' + gateway.device_uid).encode()).hexdigest()
    return issue_identity(request, body.request_id, body.csr, gateway.device_uid, body.purpose, actor,
                          previous_fingerprint=body.expected_fingerprint)


@router.post('/devices/identity-renewals')
def renew_supernode_identity(body: DeviceRenewal, request: Request):
    from .equipment_registry_runtime import record_equipment_change

    gateway = principal()
    gateway.require('device.renew')
    registry = registry_context.get()
    registry.require_mqtt_binding(body.device_uid, gateway.deployment_id, body.publisher_id)
    csr = validate_request(body.csr, body.device_uid, 'supernode_mqtt')
    registry.require_renewal_key(csr, body.device_uid, gateway.deployment_id, 'supernode_mqtt',
                                 fingerprint=body.expected_fingerprint or body.previous_fingerprint)
    actor = hashlib.sha256(('device-renewal:' + body.device_uid).encode()).hexdigest()
    return record_equipment_change(request, gateway.deployment_id, lambda: issue_identity(
        request, body.request_id, body.csr, body.device_uid, 'supernode_mqtt', actor,
        expected_fingerprint=body.expected_fingerprint, previous_fingerprint=body.previous_fingerprint))


@router.post('/mqtt/delegations')
def authorize_catalog_custody(body: CatalogDelegation, request: Request):
    gateway = principal()
    gateway.require('mqtt.manage')
    registry_context.get().delegate_catalog(gateway.deployment_id, body.device_uid, body.publisher_id,
                                            body.owner_uid, body.owner_id)
    applied = policy_applied(request.app.state.settings)
    return {'state': 'authorized' if applied else 'pending', 'owner_id': body.owner_id, 'owner_uid': body.owner_uid}
