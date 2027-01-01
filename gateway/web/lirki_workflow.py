"""Tareas del chat. El modelo clasifica la petición y la aplicación prepara cada efecto."""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import re
import secrets
import time
from typing import Callable

import anyio
import httpx

from assistant_sessions import SessionError
from lirki_data import key_for
from user_permissions import authorize

LOG = logging.getLogger('modulinkr.lirki.actions')


def field(key, kind='text', initial='', *, options=None, optional=False, limit=100,
          low=None, high=None, unit=None):
    item = dict(key=key, type=kind, initial=initial, optional=optional, limit=limit)
    if options is not None:
        item['options'] = [dict(value=str(v), label=str(t) if t else '') for v, t in options]
    if low is not None:
        item['min'] = low
    if high is not None:
        item['max'] = high
    if unit:
        item['unit'] = unit
    return item


def pick(key, options, initial='', *, optional=False, many=False, limit=1, suggestion=None):
    item = field(key, 'multi' if many else 'select', initial, options=options, optional=optional, limit=limit)
    if not initial and suggestion:
        value, reason = suggestion
        if any(o['value'] == str(value) and o['label'] for o in item['options']):
            item['suggestion'] = dict(value=str(value), reason=reason)
    return item


def stated_number(question, literal, unit):
    """Descarta partes de otras cifras, identificadores y magnitudes expresadas en otra unidad."""
    if not re.fullmatch(r'[+-]?\d{1,12}(?:[.,]\d{1,8})?', literal):
        return False
    query = question.casefold()
    matches = list(re.finditer(r'(?<![\w.,+\-−])' + re.escape(literal) + r'(?!\d|[.,]\d)', query))
    if len(matches) != 1:
        return False
    match = matches[0]
    if re.search(r'(?:nodo|node|nòde|nodoa|id|#)\s*$', query[:match.start()]):
        return False
    supplied = re.match(r'\s*(°\s*[cf]\b|%|[mk]?[vaw]\b|kwh\b|hz\b|bar\b|[km]?m\s*/\s*[sh]\b|mph\b|'
                        r'kmh\b|(?:metros?|kilómetros?|kilometros?|metres?|meters?)\s+(?:por|per)\s+'
                        r'(?:segundos?|hora|segons?|seconds?|hour)\b)', query[match.end():])
    if not supplied:
        return True
    symbol = supplied[1].replace(' ', '').strip('°')
    if re.search(r'\s(?:por|per)\s', supplied[1]):
        symbol = ('km' if symbol.startswith('k') else 'm') + ('/h' if 'hor' in symbol or 'hour' in symbol else '/s')
    return symbol.replace('kmh', 'km/h') == (unit or '').casefold().replace(' ', '').strip('°')


def on_screen(task, pairs):
    node = task.state['node']
    matches = [key for key, origin in pairs if node and origin == node]
    return (matches[0], 'currentNode') if len(matches) == 1 else None


def modes(key, names, initial=''):
    return pick(key, [(name, '') for name in names], initial)


def fact(key, value=None, *, code=None, at=None, unit=None):
    result = dict(key=key)
    if code is not None:
        result['code'] = code
    elif at is not None:
        result['at'] = at
    else:
        result['value'] = value
    if unit:
        result['unit'] = unit
    return result


def normalized(fields, values):
    if not isinstance(values, dict) or set(values) != {f['key'] for f in fields}:
        raise SessionError('invalid_input', 422)
    output = {}
    for spec in fields:
        key, kind = spec['key'], spec['type']
        value = values[key]
        options = {o['value'] for o in spec.get('options', [])}
        if kind == 'multi':
            if (not isinstance(value, list) or not (0 if spec['optional'] else 1) <= len(value) <= spec['limit']
                    or not all(isinstance(v, str) and v in options for v in value) or len(value) != len(set(value))):
                raise SessionError('invalid_input', 422)
        elif kind == 'boolean':
            if type(value) is not bool:
                raise SessionError('invalid_input', 422)
        elif not isinstance(value, str) or not value.isprintable():
            raise SessionError('invalid_input', 422)
        else:
            value = value.strip()
            if value or not spec['optional']:
                if not value:
                    raise SessionError('invalid_input', 422)
                if kind == 'select':
                    if value not in options:
                        raise SessionError('chat_changed')
                elif len(value) > spec['limit']:
                    raise SessionError('invalid_input', 422)
                elif kind in ('integer', 'number'):
                    if not re.fullmatch(r'[+-]?\d{1,15}' + (r'(?:[.,]\d{1,12})?' if kind == 'number' else ''), value):
                        raise SessionError('invalid_input', 422)
                    value = int(value) if kind == 'integer' else float(value.replace(',', '.'))
                    if not math.isfinite(value) or not spec.get('min', -math.inf) <= value <= spec.get('max', math.inf):
                        raise SessionError('invalid_input', 422)
        output[key] = value
    return output


class NeedInput(Exception):
    def __init__(self, fields, signature, facts):
        self.fields, self.signature, self.facts = fields, signature, facts


class Prerequisite(Exception):
    def __init__(self, state):
        self.state = state


@dataclass
class Proposal:
    facts: list
    perform: Callable
    binding: object
    secrets: tuple = ()
    danger: bool = False
    notice: str = ''


class LocalService:
    """Reutiliza autenticación, permisos y bloqueos de las rutas internas, sin conexiones HTTP salientes."""
    def __init__(self, request):
        self.request = request

    async def _invoke(self, method, path, body, extra):
        request = self.request
        headers = {key: request.headers[key] for key in ('cookie', 'origin', 'x-modulinkr-csrf', 'sec-fetch-site')
                   if key in request.headers}
        if extra:
            headers.update(extra)
        transport = httpx.ASGITransport(app=request.app, client=request.scope.get('client') or ('127.0.0.1', 0))
        async with httpx.AsyncClient(transport=transport, base_url=request.state.identity_origin,
                                     follow_redirects=False, trust_env=False) as client:
            try:
                response = await client.request(method, path, headers=headers, json=body)
            except (httpx.HTTPError, OSError, RuntimeError):
                raise SessionError('chat_data_unavailable', 503) from None
        if response.status_code in (401, 403):
            raise SessionError('chat_forbidden', 403)
        if not response.is_success:
            if response.status_code == 409:
                raise SessionError('chat_changed', 409)
            if method == 'POST' and response.status_code in (400, 422):
                raise SessionError('invalid_input', response.status_code)
            raise SessionError('chat_data_unavailable', 503)
        result = response.json()
        if not isinstance(result, dict):
            raise SessionError('chat_data_unavailable', 503)
        return result

    def call(self, method, path, body, headers):
        return anyio.from_thread.run(self._invoke, method, path, body, headers)


class Task:
    def __init__(self, request, gateway, store, access, state):
        self.request, self.gateway, self.store, self.access = request, gateway, store, access
        self.service = getattr(gateway, 'service', None) or LocalService(request)
        self.state, self.action = state, state['action']
        self.stage = 0
        self.writing = False
        self.sent = False
        self.acknowledged = False

    @property
    def actor(self):
        return self.access.actor

    @property
    def admin(self):
        return self.request.state.identity_can_manage

    def guard(self, method, path):
        self.request.state.ai_recheck()
        if not re.fullmatch(r'/api/[A-Za-z0-9_/-]+', path) or path.startswith('/api/ai/'):
            raise SessionError('invalid_input', 422)
        # El chat no puede mantener el acceso si el operador cambia la red del propio Gateway.
        if path.startswith(('/api/wifi', '/api/conexiones/red')):
            raise SessionError('chat_forbidden', 403)
        authorize(method, path, {'canManage': self.admin, 'permissions': self.request.state.ai_permissions})

    def get(self, path):
        self.guard('GET', path)
        return self.service.call('GET', path, None, {})

    def post(self, path, body, headers=None):
        if not self.writing:
            raise SessionError('chat_forbidden', 403)
        self.guard('POST', path)
        self.sent = True
        result = self.service.call('POST', path, body, headers or {})
        self.acknowledged = True
        return result

    def step(self, fields, binding=None, facts=None):
        # El destino, las opciones ofrecidas y la versión se vuelven a resolver en cada paso.
        if any(f['type'] in ('select', 'multi') and not f['options'] and not f['optional'] for f in fields):
            raise SessionError('chat_no_options', 409)
        signature = key_for(self.action, fields, binding, facts)
        if self.stage == len(self.state['steps']):
            raise NeedInput(fields, signature, facts or [])
        step = self.state['steps'][self.stage]
        self.stage += 1
        if not secrets.compare_digest(step['signature'], signature):
            raise SessionError('chat_changed')
        return normalized(fields, step['values'])

    def require(self, action, field_key, *, alternative=None, facts=None, binding=None, component=''):
        # La petición original se conserva en la sesión. Cada paso tiene su propia confirmación.
        if self.state.get('parent') or self.state.get('resumed'):
            raise SessionError('chat_changed')
        choices = [action] + ([alternative] if alternative else [])
        selected = self.step([modes(field_key, choices)], binding, facts)[field_key]
        if selected == alternative:
            return
        original = dict(self.state, steps=self.state['steps'][:self.stage - 1], resumed=action)
        child = dict(self.state, action=action, steps=[], targets=[], literal='', component=component,
                     parent=original, request_id=secrets.token_hex(16))
        raise Prerequisite(child)

    def result(self, kind, **values):
        return dict(kind=kind, action=self.action, **values)


def start(action, body, access, targets=(), literal=''):
    return dict(action=action, steps=[], created=time.time(), owner=key_for(access.owner[1].hex()),
                zone=body.timezone, locale=body.locale, node=body.node, targets=list(targets),
                literal=literal if literal and literal.casefold() in body.question.casefold() else '',
                question=body.question, request_id=secrets.token_hex(16))


def resolve(task, registry, *, committing=False):
    state = task.state
    if (task.action not in registry or not secrets.compare_digest(state['owner'], key_for(task.access.owner[1].hex()))
            or time.time()-state['created'] > 1800):
        raise SessionError('chat_expired')
    task.request.state.ai_recheck()
    handler, permissions = registry[task.action]
    if not task.admin and (permissions is None or
            not set(permissions).issubset(task.request.state.ai_permissions)):
        raise SessionError('chat_forbidden', 403)
    # Un cambio de perfil no debe exponer las propuestas administrativas de la sesión anterior.
    required = 2 if task.admin and (permissions is None or task.action.startswith(('alarm_', 'access_', 'integration', 'backup', 'deliveries'))) else 1
    try:
        proposal = handler(task)
    except Prerequisite as step:
        if committing or task.stage != len(state['steps']):
            raise SessionError('chat_changed') from None
        child = Task(task.request, task.gateway, task.store, task.access, step.state)
        return resolve(child, registry)
    except NeedInput as step:
        if committing or task.stage >= 6:
            raise SessionError('chat_changed') from None
        return task.result('form', _workflow=state, _signature=step.signature, facts=step.facts,
                           _live=dict(fields=step.fields)), required, None
    if task.stage != len(state['steps']):
        raise SessionError('chat_changed')
    if not isinstance(proposal, Proposal):
        if proposal['kind'] in ('editor', 'restore'):
            proposal['_workflow'] = state
            proposal['_signature'] = key_for(proposal['kind'], proposal['_live'])
        if committing:
            raise SessionError('chat_changed')
        return proposal, required, proposal.pop('_control_target', None)
    shown = task.result('review', facts=proposal.facts, danger=proposal.danger,
                        notice=proposal.notice, secrets=list(proposal.secrets))
    stamp = key_for(task.action, proposal.binding, shown)
    if committing:
        return stamp, proposal
    return shown, required, dict(workflow=state, stamp=stamp)


def execute(task, registry, stamp, credentials):
    current, proposal = resolve(task, registry, committing=True)
    if (not secrets.compare_digest(current, stamp) or set(credentials) != set(proposal.secrets)
            or any(not v or len(v.encode()) > 4096 for v in credentials.values())):
        raise SessionError('chat_changed')
    task.request.state.ai_recheck()
    task.writing = True
    result = proposal.perform(credentials)
    result['action'] = task.action
    LOG.info('event=lirki.action action=%s result=%s actor=%s', task.action, result['kind'], task.access.log_actor)
    return result
