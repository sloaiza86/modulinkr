import asyncio
import base64
from dataclasses import dataclass, field, replace
import hmac
import logging
from pathlib import Path
import re
from time import monotonic, time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from backup_radio_profile import LoRaProfile, read_radio_profile, restore_radio_profile
from cloud_client import CloudError, CloudSettings
import cloud_runtime
import gateway_recovery_exchange as exchange
from gateway_recovery_link import RadioRecovery, RestoreIntent
from keycloak_auth import AuthenticationError
import netstatus
import setup_state
from user_management_api import session_error


ENROLLMENTS = 'devices/gateway-recovery-enrollments'
AUTHORITY = 'node-replacement-tickets/authority'
NO_STORE = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
CLOUD_TIMEOUT = 5
MAX_SIGNATURES = 8
MAX_OBSERVATIONS = 16
INVITATION_RETRY_SECONDS = 15
RETRYABLE_INVITATION_ERRORS = {'backup_restore_running', 'gateway_recovery_radio_unavailable',
    'gateway_recovery_storage_unavailable', 'gateway_backup_radio_configuration_unavailable',
    'gateway_backup_radio_unavailable', 'gateway_backup_radio_profile_unconfirmed', 'gateway_backup_radio_migration_active'}
OBSERVATION_FIELDS = ('node_id', 'device_uid', 'boot_id', 'ts', 'seq')
LOG = logging.getLogger('modulinkr.gateway_recovery')


class GatewayRecoveryError(ValueError):
    pass


@dataclass(frozen=True)
class RecoveryScope:
    deployment: str
    gateway: str
    connection_id: str
    configuration: CloudSettings


def _scope():
    configuration = cloud_runtime.settings()
    gateway = cloud_runtime.gateway_uid()
    return RecoveryScope(configuration.deployment_id or gateway, gateway, cloud_runtime.connection_id(configuration), configuration)


def _check_scope(scope):
    if _scope() != scope:
        raise GatewayRecoveryError('gateway_recovery_identity_changed')


def _decoded(value, length):
    if not isinstance(value, str) or len(value) != 4 * ((length + 2) // 3):
        raise CloudError('gateway_recovery_response_invalid')
    try:
        decoded = base64.b64decode(value, validate=True)
    except ValueError:
        raise CloudError('gateway_recovery_response_invalid') from None
    if len(decoded) != length or base64.b64encode(decoded).decode('ascii') != value:
        raise CloudError('gateway_recovery_response_invalid')
    return decoded


def _request_invitation(scope, operation, bearer):
    with cloud_runtime.lease(scope.configuration) as client:
        _check_scope(scope)
        reply = client.request('POST', f'{ENROLLMENTS}/invitation', body={'operation_id': operation},
                               bearer=bearer, timeout=CLOUD_TIMEOUT)
        fields = {'invitation', 'generation', 'previous_gateway_uid', 'committed_radio_key_sha256'}
        if not isinstance(reply, dict) or reply.keys() not in (fields, fields | {'previous_profile_sha256'}):
            raise CloudError('gateway_recovery_response_invalid')
        committed_digest = reply['committed_radio_key_sha256']
        if committed_digest is not None and (not isinstance(committed_digest, str)
                                             or not re.fullmatch(r'[0-9a-f]{64}', committed_digest)):
            raise CloudError('gateway_recovery_response_invalid')
        previous_profile = reply.get('previous_profile_sha256')
        if 'previous_profile_sha256' in reply and (not isinstance(previous_profile, str)
                or not re.fullmatch(r'[0-9a-f]{64}', previous_profile) or previous_profile == '0' * 64):
            raise CloudError('gateway_recovery_response_invalid')
        wire = _decoded(reply['invitation'], exchange.INVITATION_BYTES)
        _check_scope(scope)
        public = client.request('GET', AUTHORITY, timeout=CLOUD_TIMEOUT)
    key = public.get('public_key') if isinstance(public, dict) else None
    if (not isinstance(key, str) or not re.fullmatch(r'04[0-9a-f]{128}', key)
            or public.get('deployment_id') != scope.deployment):
        raise CloudError('gateway_recovery_authority_response_invalid')
    authority = bytes.fromhex(key)
    try:
        invitation = exchange.verify_invitation(wire, authority, now=int(time()))
    except ValueError:
        raise CloudError('gateway_recovery_response_invalid') from None
    if ((invitation.deployment, invitation.gateway, invitation.operation) != (scope.deployment, scope.gateway, operation)
            or type(reply['generation']) is not int or invitation.generation != reply['generation']
            or invitation.previous_gateway != reply['previous_gateway_uid']):
        raise CloudError('gateway_recovery_response_invalid')
    return wire, invitation, authority, bytes.fromhex(committed_digest) if committed_digest is not None else None, previous_profile


def _operating_profile(database):
    profile = read_radio_profile(database)
    if (not profile.values['security_enabled'] or not re.fullmatch(r'[0-9a-fA-F]{32}', profile.key)
            or not any(bytes.fromhex(profile.key)) or netstatus.gateway_link_state().get('lora_link') is not True):
        raise GatewayRecoveryError('gateway_recovery_profile_invalid')
    return profile


def start(operation, bearer, validate_session, *, intent=None):
    if not exchange.valid_operation(operation):
        raise GatewayRecoveryError('gateway_recovery_request_invalid')
    database = Path(netstatus.DB_PATH)
    with setup_state.runtime_write_access(exclusive=True) as allowed:
        if not allowed:
            raise GatewayRecoveryError('backup_restore_running')
        scope = _scope()
        manager = RadioRecovery(database)
        persisted = manager.restore_intent()
        if intent is None and persisted is not None and (persisted.resume_only or persisted.profile_sha256 is not None):
            intent = persisted
        if intent is not None:
            if persisted != intent:
                return None
            if (intent.operation_id, intent.deployment, intent.gateway) != (operation, scope.deployment, scope.gateway):
                raise GatewayRecoveryError('gateway_recovery_identity_changed')
        profile = _operating_profile(database)
        current_key = bytes.fromhex(profile.key)
        protected = intent is not None and intent.profile_sha256 is not None
        if protected:
            from setup_backup_restore import completed_setup_restore

            if not completed_setup_restore(intent.job_id):
                raise GatewayRecoveryError('gateway_recovery_profile_invalid')
        if not protected and intent is not None and intent.started and manager.invitation_active(
                scope.gateway, operation, current_key):
            return manager.status(scope.gateway)
        wire, invitation, authority, committed_digest, previous_profile = _request_invitation(scope, operation, bearer)
        if intent is not None and invitation.previous_gateway != intent.previous_gateway:
            raise GatewayRecoveryError('gateway_recovery_identity_changed')
        profile_options = {}
        if protected or previous_profile is not None:
            if not protected or (invitation.generation, previous_profile) != (intent.expected_generation, intent.profile_sha256):
                raise GatewayRecoveryError('gateway_recovery_profile_invalid')
            profile_options = dict(expected_previous_profile_sha256=previous_profile, radio_profile_values=profile.values)
        validate_session()
        _check_scope(scope)
        if not _operating_profile(database).equivalent(profile):
            raise GatewayRecoveryError('gateway_recovery_profile_changed')
        key = manager.stage(wire, authority, current_key, deployment=scope.deployment, gateway=scope.gateway,
                            committed_key_digest=committed_digest, resume_only=intent is not None and intent.resume_only,
                            **profile_options)
        validate_session()
        restore_radio_profile(LoRaProfile(profile.values, key.hex()), database=database,
                              previous_uid=invitation.previous_gateway, device_uid=scope.gateway)
        _check_scope(scope)
        if intent is not None:
            manager.mark_restore_started(intent)
        return manager.status(scope.gateway)


def status():
    return RadioRecovery(Path(netstatus.DB_PATH)).status(cloud_runtime.gateway_uid())


def _restorable_intent(radio):
    from setup_backup_restore import completed_setup_restore

    intent = radio.restore_intent()
    return intent if intent is not None and completed_setup_restore(intent.job_id) else None


@dataclass
class _InvitationResume:
    manager: object
    sid: str = field(repr=False)
    intent: RestoreIntent
    due: float


class RestoreInvitationResume:
    def __init__(self, get_identity):
        self.get_identity = get_identity
        self.candidate = None

    def clear(self):
        self.candidate = None

    def _active_session(self, manager, sid):
        if self.get_identity() is not manager:
            raise AuthenticationError('identity_session_expired')
        item = manager.find(sid, authenticated=True, cleanup_expired=False)
        if item.access is None:
            roles = item.adapter.claims.get('realm_access', {}).get('roles', [])
            if 'modulinkr-admin' not in roles:
                raise AuthenticationError('identity_access_denied')
        elif not item.access.get('canManage'):
            raise AuthenticationError('identity_access_denied')
        return item

    async def signed_in(self, _get_identity, manager, sid):
        radio = RadioRecovery(Path(netstatus.DB_PATH))
        try:
            self._active_session(manager, sid)
            intent = await run_in_threadpool(_restorable_intent, radio)
            if intent is None:
                return
            self._active_session(manager, sid)
        except AuthenticationError:
            return
        except (OSError, ValueError) as error:
            LOG.warning('event=gateway_recovery.restore_start_failed type=%s', type(error).__name__)
            return
        previous = self.candidate
        scope = replace(intent, started=False)
        if previous is not None and previous.intent == scope:
            try:
                self._active_session(previous.manager, previous.sid)
            except AuthenticationError:
                pass
            else:
                return
        self.candidate = _InvitationResume(manager, sid, scope, monotonic())
        await self.retry_due()

    async def retry_due(self):
        candidate = self.candidate
        if candidate is None or monotonic() < candidate.due:
            return
        candidate.due = float('inf')
        try:
            candidate.due = await self._renew(candidate)
        except AuthenticationError:
            if self.candidate is candidate:
                self.clear()
        except (CloudError, OSError, ValueError) as error:
            if self.candidate is not candidate:
                return
            retryable = (isinstance(error, OSError) or str(error) in RETRYABLE_INVITATION_ERRORS
                         or isinstance(error, CloudError) and (error.status in (408, 429) or 500 <= error.status < 600))
            LOG.warning('event=gateway_recovery.restore_start_failed type=%s', type(error).__name__)
            if retryable:
                candidate.due = monotonic() + INVITATION_RETRY_SECONDS
            else:
                self.clear()

    async def _renew(self, candidate):
        manager, sid = candidate.manager, candidate.sid
        self._active_session(manager, sid)
        radio = RadioRecovery(Path(netstatus.DB_PATH))
        intent = await run_in_threadpool(_restorable_intent, radio)
        if intent is None or replace(intent, started=False) != candidate.intent:
            raise AuthenticationError('identity_session_expired')
        status = await run_in_threadpool(radio.status, intent.gateway)
        if (intent.started and status['state'] == 'recovering' and status.get('operation_id') == intent.operation_id
                and (intent.expected_generation is None or status.get('generation') == intent.expected_generation)):
            return monotonic() + max(1, status['expires_at'] - time())
        if (await run_in_threadpool(netstatus.gateway_link_state)).get('lora_link') is not True:
            raise GatewayRecoveryError('gateway_recovery_radio_unavailable')
        item = await manager.require_async(sid)

        def validate():
            if (self.candidate is not candidate or self.get_identity() is not manager
                    or not manager.is_current(sid, item) or not (item.access or {}).get('canManage')):
                raise AuthenticationError('identity_session_expired')

        def execute():
            with item.lock:
                validate()
                bearer = item.adapter.tokens.get('access_token')
            if not isinstance(bearer, str) or not bearer:
                raise AuthenticationError('identity_session_expired')
            return start(intent.operation_id, bearer, validate, intent=intent)

        result = await manager.run_identity(execute)
        if result is None:
            raise AuthenticationError('identity_session_expired')
        return monotonic() + max(1, result['expires_at'] - time())


def _request_signature(scope, pending):
    invitation, challenge = pending.invitation, pending.challenge
    if ((invitation.deployment, invitation.gateway) != (scope.deployment, scope.gateway)
            or challenge.operation != invitation.operation or invitation.expires <= int(time())):
        raise GatewayRecoveryError('gateway_recovery_invitation_invalid')
    fields = dict(device_uid=challenge.device_uid, previous_gateway_uid=challenge.previous_gateway,
                  operation_id=challenge.operation, previous_generation=challenge.previous_generation,
                  boot_id=challenge.boot, nonce=challenge.nonce.hex(), radio_key=pending.radio_key.hex())
    with cloud_runtime.lease(scope.configuration) as client:
        _check_scope(scope)
        value = client.request('POST', f'{ENROLLMENTS}/{challenge.node_id}/transition', body=fields, timeout=CLOUD_TIMEOUT)
    if (not isinstance(value, dict) or value.keys() != {'ticket', 'envelope', 'generation'}
            or type(value['generation']) is not int or value['generation'] != invitation.generation):
        raise CloudError('gateway_recovery_response_invalid')
    return _decoded(value['ticket'], exchange.TICKET_BYTES), _decoded(value['envelope'], exchange.ENVELOPE_BYTES)


def deliver_signatures():
    database = Path(netstatus.DB_PATH)
    with setup_state.runtime_write_access() as allowed:
        if not allowed:
            return 0
        scope = _scope()
        manager = RadioRecovery(database)
        pending = manager.pending(scope.gateway, limit=MAX_SIGNATURES)
        if not pending:
            return 0
        active_key = bytes.fromhex(_operating_profile(database).key)
        completed = 0
        for request in pending:
            if _scope() != scope:
                break
            if not hmac.compare_digest(active_key, request.radio_key):
                continue
            try:
                ticket, envelope = _request_signature(scope, request)
                if _scope() != scope or not hmac.compare_digest(
                        bytes.fromhex(_operating_profile(database).key), request.radio_key):
                    break
                if manager.accept_signature(request, ticket, envelope):
                    completed += 1
            except (CloudError, ValueError):
                if _scope() != scope:
                    break
                manager.defer_signature(request)
        return completed


def _confirmed_observations(reply, operation, generation, samples):
    if (not isinstance(reply, dict) or reply.keys() != {'operation_id', 'generation', 'confirmed'}
            or reply['operation_id'] != operation or type(reply['generation']) is not int
            or reply['generation'] != generation or not isinstance(reply['confirmed'], list)
            or len(reply['confirmed']) > len(samples)):
        raise CloudError('gateway_recovery_response_invalid')
    requested = {sample['node_id']: sample for sample in samples}
    confirmed = []
    for row in reply['confirmed']:
        if not isinstance(row, dict) or row.keys() != set(OBSERVATION_FIELDS) or type(row['node_id']) is not int:
            raise CloudError('gateway_recovery_response_invalid')
        original = requested.pop(row['node_id'], None)
        if original is None or any(type(row[key]) is not type(original[key]) or row[key] != original[key]
                                   for key in OBSERVATION_FIELDS):
            raise CloudError('gateway_recovery_response_invalid')
        confirmed.append(original)
    return confirmed, list(requested.values())


def deliver_observations():
    with setup_state.runtime_write_access() as allowed:
        if not allowed:
            return 0
        scope = _scope()
        manager = RadioRecovery(Path(netstatus.DB_PATH))
        pending = manager.pending_observations(scope.gateway, limit=MAX_OBSERVATIONS)
        if not pending:
            return 0
        operation = pending[0].operation_id
        current = manager.status(scope.gateway)
        if current.get('operation_id') != operation or any(item.operation_id != operation for item in pending):
            return 0
        samples = [{key: getattr(item, key) for key in OBSERVATION_FIELDS} for item in pending]
        try:
            with cloud_runtime.lease(scope.configuration) as client:
                _check_scope(scope)
                reply = client.request('POST', f'{ENROLLMENTS}/observations',
                                       body={'operation_id': operation, 'samples': samples}, timeout=CLOUD_TIMEOUT)
            confirmed, unconfirmed = _confirmed_observations(reply, operation, current['generation'], samples)
        except CloudError:
            confirmed, unconfirmed = [], samples
        if _scope() != scope:
            return 0
        if unconfirmed:
            manager.defer_observations(scope.gateway, operation, unconfirmed)
        return manager.confirm_observations(scope.gateway, operation, confirmed) if confirmed else 0


async def run_worker(ready, resume):
    next_observation = 0
    while True:
        interval = 1
        if ready():
            await resume.retry_due()
            try:
                if await run_in_threadpool(deliver_signatures) == MAX_SIGNATURES:
                    interval = 0.1
            except (CloudError, OSError, ValueError):
                interval = 2
            if monotonic() >= next_observation:
                next_observation = monotonic() + 5
                try:
                    await run_in_threadpool(deliver_observations)
                except (CloudError, OSError, ValueError):
                    pass
        await asyncio.sleep(interval)


def _http_error(error):
    if isinstance(error, CloudError):
        return HTTPException(error.status, error.code, headers=NO_STORE)
    if isinstance(error, OSError):
        return HTTPException(503, 'gateway_recovery_storage_unavailable', headers=NO_STORE)
    code = str(error)
    if not re.fullmatch(r'(?:gateway_recovery_|gateway_backup_radio_|backup_)[a-z0-9_]{1,65}', code):
        code = 'gateway_recovery_unavailable'
    if code == 'backup_session_expired':
        number = 401
    elif code == 'gateway_recovery_request_invalid':
        number = 422
    elif code == 'gateway_recovery_storage_unavailable':
        number = 503
    else:
        number = 409
    return HTTPException(number, code, headers=NO_STORE)


def register_admin_routes(router, owner_for, get_identity, read_body):
    @router.get('/gateway-recovery')
    async def gateway_recovery_status(request: Request):
        await owner_for(request)
        try:
            result = await run_in_threadpool(status)
        except (CloudError, OSError, ValueError) as error:
            raise _http_error(error) from None
        return JSONResponse(result, headers=NO_STORE)

    @router.post('/gateway-recovery')
    async def begin_gateway_recovery(request: Request):
        manager, sid, item = await owner_for(request, session=True)
        body = await read_body(request, {'operation_id'}, limit=2048)

        def validate():
            if get_identity() is not manager or not manager.is_current(sid, item) or not (item.access or {}).get('canManage'):
                raise AuthenticationError('identity_session_expired')
            manager.verify_csrf(item, request.headers.get('x-modulinkr-csrf'))

        def execute():
            with item.lock:
                validate()
                bearer = item.adapter.tokens.get('access_token')
                if not isinstance(bearer, str) or not bearer:
                    raise AuthenticationError('identity_session_expired')
                return start(body['operation_id'], bearer, validate)

        try:
            result = await manager.run_identity(execute)
        except AuthenticationError as error:
            raise session_error(error) from None
        except (CloudError, OSError, ValueError) as error:
            raise _http_error(error) from None
        return JSONResponse(result, headers=NO_STORE)
