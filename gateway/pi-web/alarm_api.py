"""Comprueba por separado la consulta de alarmas y la gestión de reglas antes de acceder al Servidor."""
import json
import math
import re

from fastapi import APIRouter, HTTPException, Request

import cloud_runtime
from cloud_client import CloudError
from identity_api import COOKIE, ensure_origin, response
from keycloak_auth import AuthenticationError
from user_management_api import session_error
from user_permissions import permits


MAX_REQUEST_BYTES = 4096
VM_TIMEOUT = 25
EPISODE_ID = re.compile(r'[0-9a-f]{32}')
PREVIEW_PATH = 'alarms/preview'
RULE_FIELDS = {'id', 'revision', 'name', 'enabled', 'condition', 'pending_seconds', 'recipient_ids', 'notify_recovery'}
PREVIEW_FIELDS = {'name', 'condition', 'notify_recovery'}
MESSAGE_FIELDS = {'subject', 'body'}
CONDITION_FIELDS = {'kind', 'device_uid', 'channel_id', 'threshold', 'hysteresis', 'after_seconds', 'component', 'certificate_id'}
EPISODE_FIELDS = {'id', 'rule_id', 'opened_at', 'closed_at', 'close_reason', 'opening_reason', 'reason', 'observed_at',
                  'value', 'name', 'kind', 'condition', 'delivery_statuses', 'delivery_counts'}
DELIVERY_FIELDS = {'recipient_id', 'transition', 'state', 'reason', 'attempts', 'updated_at'}
DELIVERY_STATES = {'accepted', 'failed', 'pending', 'sending', 'retry', 'unconfirmed', 'unconfigured', 'skipped'}


def _authorize(item, path):
    view = path in ('alarms','alarms/options') or path.startswith('alarms/episodes/')
    if not permits(item.access, 'alarms.view' if view else 'alarms.manage'):
        raise HTTPException(403, 'alarm_administrator_required')


async def _body(request, path):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'alarm_json_required')
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, 'alarm_request_too_large')
        raw.extend(chunk)
    try:
        value = json.loads(raw, parse_constant=_reject_nonfinite)
    except (ValueError, RecursionError):
        raise HTTPException(400, 'alarm_request_invalid') from None
    if path == 'alarms/rules/remove':
        if (not isinstance(value, dict) or set(value) != {'id', 'revision'}
                or not isinstance(value['id'], str) or not EPISODE_ID.fullmatch(value['id'])
                or type(value['revision']) is not int or value['revision'] < 1):
            raise HTTPException(400, 'alarm_request_invalid')
        return value
    preview = path == PREVIEW_PATH
    fields = PREVIEW_FIELDS if preview else RULE_FIELDS
    if not isinstance(value, dict) or value.keys() - fields:
        raise HTTPException(400, 'alarm_request_invalid')
    condition = value.get('condition')
    if (not isinstance(condition, dict) or condition.keys() - CONDITION_FIELDS
            or any(type(item) not in (str, int, float) for item in condition.values())
            or any(type(item) is float and not math.isfinite(item) for item in condition.values())):
        raise HTTPException(400, 'alarm_request_invalid')
    if preview:
        if not isinstance(value.get('name'), str) or type(value.get('notify_recovery')) is not bool:
            raise HTTPException(400, 'alarm_request_invalid')
        return value
    recipients = value.get('recipient_ids')
    if (not isinstance(recipients, list) or any(not isinstance(item, str) for item in recipients)
            or any(type(item) not in (str, int, bool, type(None)) for key, item in value.items()
                   if key not in ('condition', 'recipient_ids'))):
        raise HTTPException(400, 'alarm_request_invalid')
    return value


def _reject_nonfinite(_):
    raise ValueError('Invalid JSON number')


def _fields(value, fields):
    if not isinstance(value, dict):
        raise CloudError('alarm_response_invalid')
    return {key: item for key, item in value.items() if key in fields}


def _rows(value, project):
    if not isinstance(value, list):
        raise CloudError('alarm_response_invalid')
    return [project(row) for row in value]


def _with_condition(row, fields):
    result = _fields(row, fields)
    result['condition'] = _fields(result.get('condition'), CONDITION_FIELDS)
    return result


def _episode(row):
    episode = _with_condition(row, EPISODE_FIELDS)
    if 'delivery_counts' in episode:
        counts = _fields(episode['delivery_counts'], DELIVERY_STATES)
        if any(type(count) is not int or count < 1 for count in counts.values()):
            raise CloudError('alarm_response_invalid')
        episode['delivery_counts'] = counts
    return episode


def _preview_message(value):
    message = _fields(value, MESSAGE_FIELDS)
    if message.keys() != MESSAGE_FIELDS or any(not isinstance(item, str) for item in message.values()):
        raise CloudError('alarm_response_invalid')
    return message


def _public(result, path):
    if not isinstance(result, dict):
        raise CloudError('alarm_response_invalid')
    if path == 'alarms':
        smtp = result.get('smtp_state')
        if smtp not in ('configured', 'unconfigured', 'unavailable'):
            raise CloudError('alarm_response_invalid')
        return dict(rules=_rows(result.get('rules'), lambda row: _with_condition(row, RULE_FIELDS)), smtp_state=smtp,
                    active=_rows(result.get('active'), _episode), history=_rows(result.get('history'), _episode))
    if path == 'alarms/options':
        def text(value):
            if not isinstance(value, str):
                raise CloudError('alarm_response_invalid')
            return value

        return dict(nodes=_rows(result.get('nodes'), lambda row: _fields(row, {'device_uid', 'origin', 'name'})),
                    channels=_rows(result.get('channels'), lambda row: _fields(row, {'device_uid', 'channel_id', 'read_id', 'name', 'unit'})),
                    components=_rows(result.get('components'), text), certificates=_rows(result.get('certificates'), text),
                    resources=_rows(result.get('resources'), text),
                    recipients=_rows(result.get('recipients'), lambda row: _fields(row, {'id', 'name', 'username'})))
    if path == 'alarms/rules/remove':
        return _fields(result, {'id', 'removed'})
    if path == 'alarms/rules':
        return _with_condition(result, RULE_FIELDS)
    if path == PREVIEW_PATH:
        if 'recovered' not in result:
            raise CloudError('alarm_response_invalid')
        return dict(opened=_preview_message(result.get('opened')),
                    recovered=_preview_message(result['recovered']) if result['recovered'] is not None else None)
    return dict(_episode(result),
                deliveries=_rows(result.get('deliveries'), lambda row: _fields(row, DELIVERY_FIELDS)))


def _proxy(manager, sid, item, method, path, value, csrf):
    with item.lock:
        if not manager.is_current(sid, item):
            raise AuthenticationError('identity_session_expired')
        _authorize(item, path)
        if method == 'POST':
            manager.verify_csrf(item, csrf)
        result = cloud_runtime.request(method, path, body=value, bearer=item.adapter.tokens['access_token'],
                                       timeout=VM_TIMEOUT)
        public = _public(result, path)
        if not permits(item.access, 'alarms.manage'):
            if path == 'alarms':
                public['rules'] = []
            elif path == 'alarms/options':
                public['recipients'] = []
            else:
                public['deliveries'] = []
    return response(public)


def router_for(get_manager):
    router = APIRouter(prefix='/api/alarms')

    async def forward(request, path):
        manager = get_manager()
        if manager is None:
            raise HTTPException(503, 'identity_configuration_required')
        if request.query_params:
            raise HTTPException(400, 'alarm_request_invalid')
        if request.method == 'POST' or request.headers.get('origin'):
            ensure_origin(request, manager)
        elif request.headers.get('sec-fetch-site') not in (None, 'same-origin'):
            raise HTTPException(403, 'identity_origin_invalid')
        sid = request.cookies.get(COOKIE)
        csrf = request.headers.get('x-modulinkr-csrf')
        try:
            item = await manager.require_async(sid)
            _authorize(item, path)
            value = None
            if request.method == 'POST':
                manager.verify_csrf(item, csrf)
                value = await _body(request, path)
            return await manager.run_identity(_proxy, manager, sid, item, request.method, path, value, csrf)
        except AuthenticationError as error:
            raise session_error(error) from None
        except CloudError as error:
            raise HTTPException(error.status, error.code) from None

    @router.get('')
    async def alarm_snapshot(request: Request):
        return await forward(request, 'alarms')

    @router.get('/options')
    async def alarm_options(request: Request):
        return await forward(request, 'alarms/options')

    @router.get('/episodes/{identifier}')
    async def alarm_episode(identifier: str, request: Request):
        if not EPISODE_ID.fullmatch(identifier):
            raise HTTPException(400, 'alarm_episode_invalid')
        return await forward(request, f'alarms/episodes/{identifier}')

    @router.post('/rules')
    async def alarm_rule(request: Request):
        return await forward(request, 'alarms/rules')

    @router.post('/rules/remove')
    async def remove_alarm_rule(request: Request):
        return await forward(request, 'alarms/rules/remove')

    @router.post('/preview')
    async def alarm_preview(request: Request):
        return await forward(request, PREVIEW_PATH)

    return router
