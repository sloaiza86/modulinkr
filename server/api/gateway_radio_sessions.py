"""Reserva durable de sesiones de radio para el Gateway vigente."""

from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .errors import ApiError
from .identities import enrollment_authorizer, gateway_uid_for_deployment, valid_uid


MAX_BOOT = 0xFFFFFFFF
BLOCK_SIZE = 256
ID_PATTERN = r'^[0-9a-f]{32}$'
UID_PATTERN = r'^[0-9a-f]{12}$'
INVALID = 'gateway_radio_sessions_request_invalid'
CONTINUITY = 'gateway_radio_sessions_continuity_required'
CONFLICT = 'gateway_radio_sessions_request_conflict'
EXHAUSTED = 'gateway_radio_sessions_exhausted'


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    installation_id: str = Field(pattern=ID_PATTERN)
    request_id: str = Field(pattern=ID_PATTERN)
    minimum_boot: int = Field(ge=1, le=MAX_BOOT)


class GatewaySessionRequest(SessionRequest):
    mode: Literal['continue'] = 'continue'


class ServerRestoreSessionRequest(SessionRequest):
    deployment_id: str = Field(pattern=UID_PATTERN)
    device_uid: str = Field(pattern=UID_PATTERN)
    mode: Literal['restore']


def parse_restore(raw):
    try:
        return ServerRestoreSessionRequest.model_validate_json(raw)
    except ValidationError:
        raise ApiError(422, INVALID) from None


def _require_active(registry, deployment, device_uid, gateway):
    if gateway_uid_for_deployment(registry, deployment) != device_uid:
        raise ApiError(403, 'gateway_identity_retired')
    if gateway is not None:
        if enrollment_authorizer(registry, deployment, gateway.fingerprint) != device_uid:
            raise ApiError(403, 'gateway_identity_retired')
    elif not registry.execute('''SELECT 1 FROM certificates WHERE deployment_id=? AND device_uid=?
        AND purpose='gateway_api' AND revoked_at IS NULL LIMIT 1''', (deployment, device_uid)).fetchone():
        raise ApiError(403, 'gateway_identity_retired')


def _require_bootstrap(registry, deployment, device_uid, mode):
    if mode == 'restore':
        raise ApiError(409, CONTINUITY)
    latest = registry.execute('''SELECT previous_device_uid,device_uid FROM gateway_replacements
        WHERE deployment_id=? AND state='activated' ORDER BY rowid DESC LIMIT 1''', (deployment,)).fetchone()
    if latest is not None and latest['previous_device_uid'] == latest['device_uid'] == device_uid:
        raise ApiError(409, CONTINUITY)


def configured_writer(settings, deployment):
    from .equipment_registry_writer import load_equipment_registry_writer

    try:
        return load_equipment_registry_writer(Path(settings.registry_path).parent / 'registry-custody-writers', deployment)
    except (OSError, ValueError):
        raise ApiError(503, 'gateway_radio_sessions_unavailable') from None


def _restored_known_gateway(conn, deployment, device_uid):
    if conn.execute('''SELECT 1 FROM sqlite_schema WHERE type='table' AND name='equipment_recovery_activations' ''').fetchone():
        row = conn.execute('SELECT receipt FROM equipment_recovery_activations WHERE deployment_id=?',
                           (deployment,)).fetchone()
        if row is not None:
            receipt = json.loads(row[0])
            if not isinstance(receipt, dict) or receipt.get('deployment_id') != deployment:
                raise ApiError(409, CONTINUITY)
            return (receipt.get('gateway_uid') == device_uid and (receipt.get('gateway_uid_is_new') is False
                    or receipt.get('previous_gateway_uid') == device_uid))
    return False


def _scope_requires_custody(conn, deployment, device_uid):
    exists = conn.execute('''SELECT 1 FROM sqlite_schema WHERE type='table'
        AND name='gateway_radio_session_custody' ''').fetchone()
    if exists and conn.execute('''SELECT 1 FROM gateway_radio_session_custody
            WHERE deployment_id=? AND device_uid=?''', (deployment, device_uid)).fetchone():
        return True
    return _restored_known_gateway(conn, deployment, device_uid)


def _existing_reservation(conn, scope, request):
    existing = conn.execute('''SELECT installation_id,mode,minimum_boot,first_boot,last_boot
        FROM gateway_radio_session_reservations WHERE deployment_id=? AND device_uid=? AND request_id=?''',
                            (*scope, request.request_id)).fetchone()
    if existing is None:
        return None
    if tuple(existing)[:3] != (request.installation_id, request.mode, request.minimum_boot):
        raise ApiError(409, CONFLICT)
    return existing['first_boot'], existing['last_boot']


def _local_floor(conn, scope):
    return conn.execute('''SELECT MAX(last_boot) FROM gateway_radio_session_reservations
        WHERE deployment_id=? AND device_uid=?''', scope).fetchone()[0]


def _insert(conn, scope, request, bounds):
    conn.execute('''INSERT INTO gateway_radio_session_reservations
        (deployment_id,device_uid,request_id,installation_id,mode,minimum_boot,first_boot,last_boot)
        VALUES(?,?,?,?,?,?,?,?)''', (*scope, request.request_id, request.installation_id, request.mode,
                                    request.minimum_boot, *bounds))


def _create_custody_tables(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS gateway_radio_session_custody(
        deployment_id TEXT NOT NULL, device_uid TEXT NOT NULL, PRIMARY KEY(deployment_id,device_uid))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS gateway_radio_session_custody_requests(
        deployment_id TEXT NOT NULL, device_uid TEXT NOT NULL, request_id TEXT NOT NULL,
        installation_id TEXT NOT NULL, mode TEXT NOT NULL, minimum_boot INTEGER NOT NULL,
        protected_mode TEXT NOT NULL CHECK(protected_mode IN ('normal','restore')),
        PRIMARY KEY(deployment_id,device_uid,request_id))''')


def _custody_plan(conn, scope, request_id):
    return conn.execute('''SELECT installation_id,mode,minimum_boot,protected_mode
        FROM gateway_radio_session_custody_requests WHERE deployment_id=? AND device_uid=? AND request_id=?''',
                        (*scope, request_id)).fetchone()


def _protected_floor_covers_local(conn, scope):
    floor = _local_floor(conn, scope)
    return floor is not None and conn.execute('''SELECT 1 FROM gateway_radio_session_reservations r
        JOIN gateway_radio_session_custody_requests c USING (deployment_id,device_uid,request_id,
                                                             installation_id,mode,minimum_boot)
        WHERE r.deployment_id=? AND r.device_uid=? AND r.last_boot>=? LIMIT 1''', (*scope, floor)).fetchone() is not None


def ensure_protected_floor(registry, gateway, writer, operation_id):
    """Ancla los bloques existentes en custodia sin entregar otro bloque al Gateway."""
    gateway.require('device.enroll')
    scope = gateway.deployment_id, gateway.device_uid
    if (not all(valid_uid(value) for value in scope) or not isinstance(operation_id, str)
            or not re.fullmatch(ID_PATTERN, operation_id) or operation_id == '0' * 32):
        raise ApiError(422, INVALID)
    if writer is None:
        return False
    request_id = sha256(b'ModuLinkr gateway radio protected publication floor v1\0' +
                        b''.join(bytes.fromhex(value) for value in (*scope, operation_id))).hexdigest()[:32]
    try:
        with registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _require_active(conn, *scope, gateway)
            latest = conn.execute('''SELECT installation_id,last_boot FROM gateway_radio_session_reservations
                WHERE deployment_id=? AND device_uid=? ORDER BY last_boot DESC LIMIT 1''', scope).fetchone()
            if latest is None:
                return False
            _create_custody_tables(conn)
            if _protected_floor_covers_local(conn, scope):
                return True
            planned = _custody_plan(conn, scope, request_id)
            if planned is None:
                installation_id, minimum_boot = latest
                if minimum_boot == MAX_BOOT:
                    raise ApiError(409, EXHAUSTED)
                conn.execute('INSERT OR IGNORE INTO gateway_radio_session_custody VALUES (?,?)', scope)
                # La cota y la instalación se fijan antes de pedir el bloque al custodio.
                conn.execute('INSERT INTO gateway_radio_session_custody_requests VALUES (?,?,?,?,?,?,?)',
                             (*scope, request_id, installation_id, 'continue', minimum_boot, 'normal'))
            else:
                installation_id, mode, minimum_boot, protected_mode = planned
                if (mode, protected_mode) != ('continue', 'normal'):
                    raise ApiError(409, CONFLICT)
            request = GatewaySessionRequest(installation_id=installation_id, request_id=request_id,
                                            minimum_boot=minimum_boot)
        reserve(registry, request, gateway=gateway, writer=writer)
        with registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _require_active(conn, *scope, gateway)
            return _protected_floor_covers_local(conn, scope)
    except (sqlite3.Error, ValueError):
        raise ApiError(503, 'gateway_radio_sessions_unavailable') from None


def _reserve_protected(registry, scope, request, gateway, writer):
    with registry.connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        _require_active(conn, *scope, gateway)
        existing = _existing_reservation(conn, scope, request)
        if existing is not None:
            return existing
        floor = _local_floor(conn, scope)
        _create_custody_tables(conn)
        conn.execute('INSERT OR IGNORE INTO gateway_radio_session_custody VALUES (?,?)', scope)
        planned = _custody_plan(conn, scope, request.request_id)
        operation = request.installation_id, request.mode, request.minimum_boot
        if planned is not None:
            if tuple(planned)[:3] != operation:
                raise ApiError(409, CONFLICT)
            protected_mode = planned['protected_mode']
        else:
            requires_floor = request.mode == 'restore' or _restored_known_gateway(conn, *scope) and floor is None
            if floor is None and not requires_floor:
                try:
                    _require_bootstrap(conn, *scope, request.mode)
                except ApiError as error:
                    if error.detail != CONTINUITY:
                        raise
                    requires_floor = True
            protected_mode = 'restore' if requires_floor else 'normal'
            conn.execute('INSERT INTO gateway_radio_session_custody_requests VALUES (?,?,?,?,?,?,?)',
                         (*scope, request.request_id, *operation, protected_mode))

    deployment, device_uid = scope
    expected = dict(deployment_id=deployment, device_uid=device_uid, installation_id=request.installation_id,
                    request_id=request.request_id)
    try:
        result = writer.reserve_radio_sessions(**expected, mode=protected_mode, minimum_boot=request.minimum_boot,
                                                known_local_floor=0 if protected_mode == 'restore' else floor or 0)
    except (OSError, ValueError):
        raise ApiError(409, CONTINUITY) from None
    if (type(result) is not dict or result.keys() != expected.keys() | {'first_boot', 'last_boot', 'floor_known'}
            or any(result[name] != value for name, value in expected.items()) or result['floor_known'] is not True
            or type(result['first_boot']) is not int or type(result['last_boot']) is not int
            or not request.minimum_boot < result['first_boot'] <= result['last_boot'] <= MAX_BOOT
            or result['last_boot'] - result['first_boot'] >= BLOCK_SIZE):
        raise ApiError(409, CONTINUITY)
    bounds = result['first_boot'], result['last_boot']
    with registry.connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        _require_active(conn, *scope, gateway)
        existing = _existing_reservation(conn, scope, request)
        if existing is not None:
            if existing != bounds:
                raise ApiError(409, CONFLICT)
        else:
            _insert(conn, scope, request, bounds)
    return bounds


def reserve(registry, request, *, gateway=None, writer=None):
    if gateway is None:
        if not isinstance(request, ServerRestoreSessionRequest):
            raise ApiError(422, INVALID)
        deployment, device_uid = request.deployment_id, request.device_uid
    else:
        if not isinstance(request, GatewaySessionRequest):
            raise ApiError(422, INVALID)
        gateway.require('device.enroll')
        deployment, device_uid = gateway.deployment_id, gateway.device_uid
    if (not valid_uid(deployment) or not valid_uid(device_uid)
            or request.installation_id == '0' * 32 or request.request_id == '0' * 32):
        raise ApiError(422, INVALID)

    scope = deployment, device_uid
    try:
        if writer is not None:
            first, last = _reserve_protected(registry, scope, request, gateway, writer)
        else:
            with registry.connection() as conn:
                conn.execute('BEGIN IMMEDIATE')
                _require_active(conn, *scope, gateway)
                existing = _existing_reservation(conn, scope, request)
                if existing is not None:
                    first, last = existing
                else:
                    if _scope_requires_custody(conn, *scope):
                        raise ApiError(409, CONTINUITY)
                    previous = _local_floor(conn, scope)
                    if previous is None:
                        _require_bootstrap(conn, *scope, request.mode)
                    floor = max(request.minimum_boot, previous or 0)
                    if floor == MAX_BOOT:
                        raise ApiError(409, EXHAUSTED)
                    first, last = floor + 1, min(floor + BLOCK_SIZE, MAX_BOOT)
                    _insert(conn, scope, request, (first, last))
    except (sqlite3.Error, ValueError):
        raise ApiError(503, 'gateway_radio_sessions_unavailable') from None

    return {'deployment_id': deployment, 'device_uid': device_uid, 'installation_id': request.installation_id,
            'request_id': request.request_id, 'first_boot': first, 'last_boot': last}
