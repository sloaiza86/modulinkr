"""Revocación de una credencial MQTT del despliegue por sesión administrativa."""
import logging
import time

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .context import principal, registry_context
from .equipment_registry_runtime import record_equipment_change
from .errors import ApiError
from .identities import authoritative_gateway, valid_uid
from .user_routes import bearer, service

router = APIRouter()
LOG = logging.getLogger('modulinkr.api.certificate_revocations')


class Revocation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(pattern='^[a-f0-9]{32}$', min_length=32, max_length=32)
    device_uid: str = Field(pattern='^[a-f0-9]{12}$', min_length=12, max_length=12)
    expected_fingerprint: str = Field(pattern='^[a-f0-9]{64}$', min_length=64, max_length=64)


def record_revocation(registry, gateway, actor, request):
    expected = (gateway.deployment_id, actor, request.device_uid, request.expected_fingerprint)
    now = time.time()
    with registry.connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('''CREATE TABLE IF NOT EXISTS mqtt_certificate_revocations (
            request_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, actor TEXT NOT NULL,
            device_uid TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE, revoked_at REAL NOT NULL)''')
        previous = connection.execute('''SELECT deployment_id,actor,device_uid,fingerprint,revoked_at
            FROM mqtt_certificate_revocations WHERE request_id=?''', (request.request_id,)).fetchone()
        if previous is not None:
            if tuple(previous)[:4] != expected:
                raise ApiError(409, 'certificate_operation_conflict')
            return previous['revoked_at']
        binding = connection.execute('''SELECT 1 FROM mqtt_bindings
            WHERE deployment_id=? AND device_uid=? AND purpose='supernode_mqtt' ''',
            (gateway.deployment_id, request.device_uid)).fetchone()
        if binding is None:
            raise ApiError(404, 'certificate_target_unavailable')
        active = connection.execute('''SELECT fingerprint FROM certificates
            WHERE deployment_id=? AND device_uid=? AND purpose='supernode_mqtt'
            AND revoked_at IS NULL AND expires_at>? LIMIT 2''',
            (gateway.deployment_id, request.device_uid, now)).fetchall()
        if len(active) > 1:
            raise ApiError(409, 'certificate_identity_has_multiple_active_credentials')
        if not active or active[0]['fingerprint'] != request.expected_fingerprint:
            raise ApiError(409, 'certificate_changed')
        connection.execute('''UPDATE certificates SET revoked_at=? WHERE fingerprint=?''',
                           (now, request.expected_fingerprint))
        connection.execute('INSERT INTO mqtt_certificate_revocations VALUES(?,?,?,?,?,?)',
                           (request.request_id, *expected, now))
    LOG.info('event=certificate.revocation_recorded deployment_id=%s device_uid=%s request_id=%s fingerprint=%s',
             gateway.deployment_id, request.device_uid, request.request_id, request.expected_fingerprint)
    return now


@router.post('/certificates/mqtt/revocations')
def revoke_mqtt_certificate(request: Request, operation: Revocation):
    gateway = principal()
    gateway.require('mqtt.manage')
    with registry_context.get().connection() as connection:
        if not authoritative_gateway(connection, gateway):
            raise ApiError(403, 'permission_denied')
    if not valid_uid(operation.device_uid):
        raise ApiError(400, 'certificate_target_unavailable')
    management = service(request)
    with management.store.connection() as connection:
        actor = management.actor(bearer(request), gateway, connection, admin=True)
    revoked_at = record_equipment_change(request, gateway.deployment_id,
        lambda: record_revocation(registry_context.get(), gateway, actor['user']['id'], operation))
    return {'state': 'recorded', 'revoked_at': revoked_at}
