"""Expone las operaciones del gestor TLS a una instalación autorizada."""

import json
import os
import re
import socket
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .context import principal, registry_context
from .identities import authoritative_gateway
from .errors import ApiError
from .user_routes import bearer, service


router = APIRouter(prefix='/certificates', tags=['certificates'])
PUBLIC_TARGETS = ('api_server', 'mqtt_server', 'keycloak_server')
CONSUMER_ISSUER = 'consumer_mqtt_issuer'
EQUIPMENT_ISSUER = 'equipment_mqtt_issuer'
TARGETS = frozenset((*PUBLIC_TARGETS, 'mqtt_local_server', 'consumer_mqtt', CONSUMER_ISSUER, EQUIPMENT_ISSUER))
ROOT_APPROVAL_TARGETS = frozenset((*PUBLIC_TARGETS, CONSUMER_ISSUER, EQUIPMENT_ISSUER))
PATHS = {'compose': '/var/lib/modulinkr/certificate-operations/certificates.sock',
         'native': '/run/modulinkr-certificates/operations.sock'}
CODE = re.compile('[a-z][a-z0-9_]{0,95}')


class ServiceOperation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['stage', 'upload', 'validate', 'install']
    target: str
    request_id: str = Field(pattern='^[0-9a-f]{32}$')
    expected_fingerprint: str = Field(pattern='^[0-9a-f]{64}$')
    mode: Literal['local', 'organization_manual', 'public_acme', 'modulinkr_private'] | None = None
    certificate: str | None = Field(default=None, max_length=32768)
    ca_bundle: str | None = Field(default=None, max_length=32768)
    approved_root_sha256: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')


def worker_call(body):
    path = PATHS.get(os.environ.get('MODULINKR_SERVER_PLATFORM'), PATHS['native'])
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(2)
            connection.connect(path)
            connection.sendall(json.dumps(body, separators=(',', ':')).encode() + b'\n')
            with connection.makefile('rb') as stream:
                raw = stream.readline(70001)
        if not raw.endswith(b'\n') or len(raw) > 70000:
            raise ValueError()
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
    except (OSError, ValueError):
        raise ApiError(503, 'certificate_service_worker_unavailable') from None
    if 'error' in result:
        code = result['error']
        if not isinstance(code, str) or not CODE.fullmatch(code):
            raise ApiError(503, 'certificate_service_worker_unavailable')
        raise ApiError(404 if code == 'certificate_service_operation_not_found' else 409, code)
    return result


def deployment_is_exclusive(connection, gateway, now):
    return (authoritative_gateway(connection, gateway) and
            [row[0] for row in connection.execute("""SELECT DISTINCT deployment_id FROM certificates
                WHERE purpose='gateway_api' AND revoked_at IS NULL AND expires_at>? LIMIT 2""", (now,)).fetchall()]
            == [gateway.deployment_id])


def _require_service_scope():
    gateway = principal()
    gateway.require('data.read')
    with registry_context.get().connection() as connection:
        if not deployment_is_exclusive(connection, gateway, time.time()):
            raise ApiError(403, 'certificate_service_scope_unavailable')
    return gateway


def service_capabilities():
    try:
        response = worker_call({'action': 'capabilities'})
        values = response.get('available')
        modes = response.get('modes', {})
        current_modes = response.get('current_modes', {})
        authorities = response.get('authorities', {})
    except ApiError:
        return {}, {}, {}, {}
    if not isinstance(values, dict):
        return {}, {}, {}, {}
    available = {target: fingerprint for target, fingerprint in values.items()
                 if target in TARGETS and isinstance(fingerprint, str) and re.fullmatch('[a-f0-9]{64}', fingerprint)}
    return available, modes, current_modes, authorities


@router.post('/service-operations')
def change_service_certificate(request: Request, body: ServiceOperation):
    gateway = _require_service_scope()
    access = service(request).access(bearer(request), gateway)
    if not access.get('canManage'):
        raise ApiError(403, 'certificate_administrator_required')
    if body.target not in TARGETS:
        raise ApiError(400, 'certificate_service_request_invalid')
    if (body.action == 'upload') != (body.certificate is not None and body.ca_bundle is not None):
        raise ApiError(400, 'certificate_service_request_invalid')
    if (body.action != 'stage' and body.mode is not None
            or body.approved_root_sha256 is not None and (body.target not in ROOT_APPROVAL_TARGETS or body.action != 'validate')
            or body.action != 'upload' and (body.certificate is not None or body.ca_bundle is not None)):
        raise ApiError(400, 'certificate_service_request_invalid')
    return worker_call(dict(**body.model_dump(exclude_none=True), deployment_id=gateway.deployment_id))


@router.get('/service-operations')
def service_certificate_status(target: str, request_id: str, expected_fingerprint: str, material: bool = False):
    gateway = _require_service_scope()
    if (target not in TARGETS or not re.fullmatch('[a-f0-9]{32}', request_id)
            or not re.fullmatch('[a-f0-9]{64}', expected_fingerprint)):
        raise ApiError(400, 'certificate_service_request_invalid')
    return worker_call(dict(action='material' if material else 'status', target=target, request_id=request_id,
                            expected_fingerprint=expected_fingerprint, deployment_id=gateway.deployment_id))
