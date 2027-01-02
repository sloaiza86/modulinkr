"""Autoriza el cambio de nombre del mismo Servidor por la API privada."""

from hashlib import sha256
from pathlib import Path
import sqlite3
import sys
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .certificate_operation_routes import _require_service_scope, worker_call
from .errors import ApiError
from .user_routes import bearer, service


router = APIRouter(tags=['server'])


class AddressOperation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['prepare', 'apply', 'status', 'confirm', 'cancel']
    request_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    previous: str | None = Field(default=None, min_length=1, max_length=253)
    host: str | None = Field(default=None, min_length=1, max_length=253)


class AddressStatus(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    previous: str
    host: str
    state: Literal['preparing', 'prepared', 'applying', 'applied', 'confirmed', 'cancelling',
                   'cancelled', 'rolled_back', 'failed', 'recovery_required']
    reason: str | None
    expires_at: float
    certificate_sha256: str | None = Field(pattern=r'^[0-9a-f]{64}$')
    certificate_pem: str | None


@router.post('/server-address', response_model=AddressStatus)
def server_address(request: Request, body: AddressOperation):
    required = {'action', 'request_id'}
    if body.action == 'prepare':
        required.update(('previous', 'host'))
    if body.model_fields_set != required or body.action == 'prepare' and not (body.previous and body.host):
        raise ApiError(400, 'server_address_invalid')
    try:
        gateway = _require_service_scope()
        message = dict(action='server_address', operation=body.action, request_id=body.request_id,
                       deployment_id=gateway.deployment_id, gateway_fingerprint=gateway.fingerprint,
                       device_uid=gateway.device_uid)
        if body.action in ('prepare', 'apply'):
            management = service(request)
            with management.store.connection() as conn:
                actor = management.actor(bearer(request), gateway, conn, admin=True)
            message['account'] = sha256(actor['claims']['sub'].encode()).hexdigest()
        if body.action == 'prepare':
            message.update(previous=body.previous, host=body.host)
        return worker_call(message)
    except ApiError as error:
        if error.status_code == 403 or error.detail == 'server_address_forbidden':
            raise ApiError(403, 'server_address_forbidden') from None
        if error.detail == 'certificate_service_request_invalid':
            raise ApiError(409, 'server_address_unsupported') from None
        if error.detail.startswith('certificate_'):
            raise ApiError(503, 'server_address_unavailable') from None
        raise


def move_pending_accounts(path, source, target):
    """Conserva las altas y bajas pendientes sin modificar usuarios, permisos ni sesiones."""
    if not path.exists():
        return
    if path.is_symlink():
        raise ValueError('server_address_unsupported')
    with sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=5) as conn:
        conn.execute('PRAGMA trusted_schema=OFF')
        conn.execute('BEGIN EXCLUSIVE')
        for table in ('account_creations', 'account_deletions', 'account_cleanup', 'authority_sync'):
            conn.execute(f'UPDATE {table} SET issuer=? WHERE issuer=?', (target, source))


if __name__ == '__main__':
    move_pending_accounts(Path('/var/lib/modulinkr-api/users.sqlite'), *sys.argv[1:])
