"""Contratos de gestión protegidos por identidad TLS y sesión humana."""
import json
import re
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from .context import current_gateway, principal
from .errors import ApiError
from .user_history import load_history

router = APIRouter(prefix='/identity')


def service(request):
    value = request.app.state.user_management
    if value is None:
        raise ApiError(503,'user_management_unconfigured')
    return value


def bearer(request):
    values = request.headers.getlist('authorization')
    if len(values) != 1 or not values[0].startswith('Bearer '):
        raise ApiError(401,'user_identity_required')
    return values[0][7:]


async def body(request):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>3_100_000:
            raise ApiError(413,'user_request_too_large')
    try:
        return json.loads(raw)
    except (ValueError,UnicodeError):
        raise ApiError(400,'user_request_invalid') from None


@router.get('/security')
def identity_security(request: Request):
    return service(request).security_context(bearer(request),principal())


@router.get('/access')
def identity_access(request: Request):
    return service(request).access(bearer(request),principal())


@router.post('/viewer-address')
def viewer_address(request: Request, body: dict):
    from . import mcp_connect, mcp_registration, viewer_address as addresses
    gateway = current_gateway()
    management = service(request)
    with management.store.connection() as conn:
        actor = management.actor(bearer(request), gateway, conn, admin=True)
    client = actor['claims']['azp']
    settings = management.provider.settings
    binding = settings.gateway_clients[client]
    if set(body) != {'action', 'previous', 'candidate'} or body['action'] not in ('verify', 'cancel', 'confirm'):
        raise ApiError(400, 'viewer_address_invalid')
    try:
        previous = addresses.validate(body['previous'])
        candidate = addresses.validate(body['candidate'])
    except ValueError:
        raise ApiError(400, 'viewer_address_invalid') from None
    target = candidate if body['action'] == 'confirm' else previous
    if binding['origin'] not in (previous, target) or previous == candidate:
        raise ApiError(409, 'viewer_address_mismatch')
    try:
        result = mcp_registration.exchange(dict(mode='viewer_address', issuer=settings.issuer, client=client,
                                                deployment=gateway.deployment_id, **body))
    except (OSError, ValueError):
        raise ApiError(503, 'viewer_address_unavailable') from None
    if result != {'origin': target}:
        raise ApiError(503, 'viewer_address_unavailable')
    if body['action'] == 'confirm':
        binding['origin'] = target
        mcp_connect.update_viewer(request.app.state.database, settings, confirm=gateway.deployment_id)
    return result


@router.get('/me')
def identity_me(request: Request):
    return service(request).read(bearer(request),principal())


@router.get('/users')
def identity_users(request: Request):
    return service(request).read(bearer(request),principal(),directory=True)


@router.post('/report-access')
async def report_access(request: Request):
    gateway = await run_in_threadpool(current_gateway)
    value = await body(request)
    if (not isinstance(value, dict) or set(value) != {'actor'} or not isinstance(value['actor'], str)
            or not re.fullmatch('[a-f0-9]{64}:[a-f0-9]{64}', value['actor'])):
        raise ApiError(400, 'user_request_invalid')
    return dict(allowed=await run_in_threadpool(service(request).report_access, gateway, value['actor']))


@router.get('/account-cleanup')
def account_cleanup(request: Request):
    return service(request).cleanup(current_gateway())


@router.post('/account-cleanup')
async def confirm_account_cleanup(request: Request):
    gateway = await run_in_threadpool(current_gateway)
    value = await body(request)
    if not isinstance(value, dict) or set(value) != {'id'} or not isinstance(value['id'], str):
        raise ApiError(400, 'user_request_invalid')
    return await run_in_threadpool(service(request).cleanup, gateway, value['id'])


@router.get('/history')
def identity_history(request: Request):
    return load_history(service(request), bearer(request), principal())


@router.get('/users/{subject}/photo')
def identity_photo(subject: str, request: Request):
    return service(request).photo(bearer(request),principal(),subject)


@router.get('/users/{subject}/login-lock')
def identity_login_lock(subject: str, request: Request):
    return service(request).login_lock(bearer(request), principal(), subject)


@router.post('/operations/{operation}')
async def identity_operation(operation: str, request: Request):
    value = await body(request)
    if not isinstance(value,dict) or set(value)-{'revision','data','requestId','subject'}:
        raise ApiError(400,'user_request_invalid')
    subject = value.pop('subject',None)
    return await run_in_threadpool(service(request).mutate,bearer(request),principal(),operation,value,subject)


@router.get('/recovery-policy/{client_id}')
def identity_recovery_policy(client_id: str, request: Request):
    return service(request).recovery_policy(principal(),client_id)


from fastapi import BackgroundTasks


@router.post('/recovery')
async def identity_recovery(request: Request, background: BackgroundTasks):
    value = await body(request)
    from . import user_validation as check
    check.fields(value, ('clientId','email','bucket'), ('clientId','email','bucket'))
    client_id = check.text(value['clientId'],64,'user_request_invalid')
    check.text(value['email'],254,'user_request_invalid')
    check.text(value['bucket'],64,'user_request_invalid')
    service(request).recovery_policy(principal(),client_id)
    background.add_task(service(request).recover,principal(),value)
    return {'accepted':True}
