"""Chat por usuario del Gateway. Las consultas y las confirmaciones tienen rutas distintas."""
from __future__ import annotations

from contextlib import contextmanager
import re
import sqlite3
import threading
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, SecretStr, StrictBool

import assistant_api as ai
from assistant_contract import Model
from assistant_sessions import SessionError
import lirki_agent as agent
import lirki_controls as controls
import lirki_data as data
from lirki_operations import REGISTRY, write_draft
import lirki_workflow as workflow
from lirki_store import Conversations, encoded

router = APIRouter(prefix='/api/ai/chat', route_class=ai.AssistantRoute)
_lock = threading.Lock()
_inflight = set()
WORKFLOWS = {**REGISTRY, 'write': (write_draft, ('readings.view', 'controls.write'))}


class Question(Model):
    chat: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    revision: int = Field(default=0, ge=0, le=2**31, strict=True)
    question: str = Field(min_length=1, max_length=700)
    locale: str = Field(max_length=16)
    timezone: str = Field(max_length=80, pattern=r'^[a-zA-Z0-9_+/-]+$')
    node: int = Field(default=0, ge=0, le=254, strict=True)
    chapter: int = Field(default=0, ge=0, le=21, strict=True)
    choice: int | None = Field(default=None, ge=0, le=80, strict=True)
    more: StrictBool = False
    screen: str = Field(default='', max_length=40)
    field: str = Field(default='', max_length=48)


class Decision(Model):
    chat: str = Field(pattern=r'^[a-f0-9]{32}$')
    revision: int = Field(gt=0, le=2**31, strict=True)
    confirmation: str = Field(pattern=r'^[a-zA-Z0-9_-]{43}$')
    decision: Literal['apply', 'cancel']


class Preparation(Model):
    chat: str = Field(pattern=r'^[a-f0-9]{32}$')
    revision: int = Field(gt=0, le=2**31, strict=True)
    values: dict[str, str | StrictBool | list[str]] = Field(default_factory=dict, max_length=40)
    cancel: StrictBool = False
    backup_access: SecretStr | None = None


class Equipment(Model):
    chat: str = Field(pattern=r'^[a-f0-9]{32}$')
    revision: int = Field(gt=0, le=2**31, strict=True)
    operation: Literal['usb', 'lora', 'restore']


class Execution(Decision):
    credentials: dict[str, SecretStr] = Field(default_factory=dict, max_length=4)


def chat_path():
    return ai.session_path().with_name('lirki.sqlite3')


@contextmanager
def exclusive(actor):
    with _lock:
        if actor in _inflight or len(_inflight) >= 4:
            raise SessionError('analysis_busy', 429)
        _inflight.add(actor)
    try:
        yield
    finally:
        with _lock:
            _inflight.discard(actor)


def context(request):
    access = ai.personal(request)
    admin = request.state.identity_can_manage
    level = 2 if admin else int('readings.view' in request.state.ai_permissions)
    with _lock:
        state = request.app.state
        if not hasattr(state, 'conversations'):
            state.conversations = Conversations(chat_path())
    return access, level, state.conversations, getattr(state, 'lirki_gateway', data.Gateway())


def safe_turn(turn):
    answer = turn['answer']
    hidden = {'operation', 'receipt', 'targets', 'intent', 'next_before'}
    visible = {k: v for k, v in answer.items() if k not in hidden and not k.startswith('_')}
    if answer.get('kind') == 'health':
        # El historial conserva la conexión observada, sin publicar valoraciones guardadas en el pasado.
        fields = ('kind', 'total', 'online_count', 'offline_count', 'missing_reports', 'no_fault_count')
        visible = {key: answer[key] for key in fields if key in answer}
        visible['rows'] = [{k: row[k] for k in ('origin', 'node', 'type', 'online', 'report') if k in row}
                           for row in answer.get('rows', [])]
    if answer.get('kind') == 'choice':
        visible['compare'] = answer.get('intent') in ('latest', 'statistics', 'compare')
    if answer.get('next_before') is not None:
        visible['more'] = True
    return {**turn, 'answer': visible}


@router.get('', operation_id='listPrivateChats')
def home(request: Request, node: int = 0, preference: bool = False):
    if preference:
        return {'key': data.key_for('position', ai.personal(request).actor)}
    access, level, store, gateway = context(request)
    points = data.inventory(gateway) if level else []
    request.state.ai_recheck()
    suggestions = data.options(points, node)
    permissions = request.state.ai_permissions
    if level < 2 and 'controls.write' not in permissions:
        suggestions['action'] = None
    return dict(history=store.history(access.actor, level), suggestions=suggestions,
                provider=ai.effective_status(), readings=bool(level), admin=level == 2,
                can_configure_nodes=level == 2 or bool(level and 'nodes.configure' in permissions))


@router.get('/{chat}', operation_id='readPrivateChat')
def read(request: Request, chat: str):
    access, level, store, gateway = context(request)
    result = store.read(access.actor, level, chat)
    if level:
        for turn in result['turns']:
            if turn['answer']['kind'] in controls.PENDING:
                before = encoded(turn)
                try:
                    controls.refresh(gateway, turn['answer'], time.time())
                except (HTTPException, sqlite3.Error, OSError):
                    continue
                if before != encoded(turn):
                    store.update(access.actor, level, chat, turn, before)
    request.state.ai_recheck()
    result['turns'] = [safe_turn(t) for t in result['turns']]
    return result


def selection(body, prior, points):
    if prior.get('kind') != 'choice':
        raise SessionError('chat_changed')
    keys = prior['targets']
    if body.choice == 0:
        if len(keys) != 2 or prior['intent'] not in ('latest', 'statistics', 'compare'):
            raise SessionError('chat_changed')
        intent = 'compare'
    elif body.choice <= len(keys):
        keys = [keys[body.choice - 1]]
        intent = prior['intent']
    else:
        raise SessionError('chat_changed')
    by_key = {p['key']: p for p in points}
    if not all(key in by_key for key in keys):
        raise SessionError('chat_changed')
    return intent, [by_key[key] for key in keys], prior.get('period')


def contains_secret(value):
    return bool(re.search(r'(?i)(?:\bsk-[a-z0-9_-]{16,}|\bbearer\s+\S{8,}|-----BEGIN [\w ]*PRIVATE KEY|'
                          r'(?:api[_ -]?key|password|contraseña|contrasenya|pasahitza|contrasinal|clau|'
                          r'access_token|refresh_token|passphrase|clave (?:de )?api|clave (?:del? )?wi[\s‑-]?fi)'
                          r'\s*(?:[:=]|\b(?:es|is|és|é|da)\s+)\s*\S+|https?://[^/\s]+:[^/\s]+@)', value))


def resolve_task(task):
    try:
        return workflow.resolve(task, WORKFLOWS)
    except SessionError:
        raise
    except (OSError, sqlite3.Error, KeyError, ValueError, TypeError):
        raise SessionError('chat_data_unavailable', 503) from None


def answer(request, body, previous, gateway, level, access, store):
    if not body.more and body.choice is None:
        local = agent.network_help(body)
        if local:
            return local, 0, None
    now = time.time()
    points = data.inventory(gateway) if level else []
    prior = previous.get('answer', {})
    literal = ''
    before = None
    if body.more:
        intent, before = prior.get('kind'), prior.get('next_before')
        if (not level or body.choice is not None or before is None or
                intent not in ('catalog', 'samples', 'signal_history')):
            raise SessionError('chat_changed')
        keys = set(prior['targets'])
        chosen = [p for p in points if p['key'] in keys]
        if len(chosen) != len(keys):
            raise SessionError('chat_changed')
        period = prior.get('period')
    elif body.choice is not None:
        intent, chosen, period = selection(body, prior, points)
    else:
        message, index = agent.prompt(body, points, previous, now)
        config, key = ai.provider.active()
        request.state.ai_recheck()
        try:
            plan = agent.route(config, key, message)
        except ai.ProviderCallError:
            raise SessionError('chat_failed', 503) from None
        request.state.ai_recheck()
        intent = plan['intent']
        if intent == 'manual' or ((intent in REGISTRY or intent == 'propose') and agent.informative(body.question)):
            if intent != 'manual':
                plan = dict(chapter=body.chapter or plan['chapter'], passages=[])
            return agent.help_result(plan, message), 0, None
        if intent in ('other', 'missing'):
            return {'kind': intent}, 0, None
        required = {'alarms': 'alarms.view', 'export': 'data.export'}.get(intent)
        if not level or (required and level < 2 and required not in request.state.ai_permissions):
            return {'kind': 'forbidden'}, 0, None
        if intent == 'resources':
            state, now = gateway.resources(), time.time()
            return dict(kind=intent, values=data.resources(state['local'], now),
                        server_values=data.resources(state['cloud'], now, server=True)), 1, None
        if intent == 'alarms':
            return dict(kind=intent, alarms=data.alarms(request, gateway)), level, None
        ids = list(dict.fromkeys(plan['targets']))
        literal = plan['literal']
        if intent in REGISTRY or intent == 'propose':
            if intent == 'propose' and level < 2 and 'controls.write' not in request.state.ai_permissions:
                return {'kind': 'forbidden'}, 1, None
            expected = ('write' if intent == 'propose' else
                        'read' if intent in ('alarm_create', 'alarm_high', 'alarm_low', 'schedule_report') else
                        'node' if intent in ('node_edit', 'restart', 'device_config', 'node_transfer', 'node_install')
                        else None)
            chosen = []
            if expected and ids:
                if any(i not in index or index[i]['label']['type'] != expected for i in ids):
                    return {'kind': 'missing'}, 1, None
                chosen = agent.disambiguate([index[i] for i in ids], points, body, prior.get('targets', []), critical=True)
                if not chosen:
                    return {'kind': 'missing'}, 1, None
            state = workflow.start('write' if intent == 'propose' else intent, body, access,
                                   [p['key'] for p in chosen], literal)
            return resolve_task(workflow.Task(request, gateway, store, access, state))
        expected = ('node' if intent in ('signal', 'nodes', 'health', 'catalog', 'topology', 'signal_history') else
                    'write' if intent == 'write_info' else 'read')
        if not ids and expected == 'node':
            chosen = [p for p in data.inventory(gateway) if p['label']['type'] == expected]
            if intent == 'health':
                if not chosen:
                    return data.health([]), 1, None
                chosen = agent.disambiguate(chosen, chosen, body, prior.get('targets', []))
        else:
            if not ids or any(i not in index or index[i]['label']['type'] != expected for i in ids):
                return {'kind': 'missing'}, 1, None
            # Tras la espera del proveedor se comprueba que cada identidad y cada definición siguen vigentes.
            fresh = {p['key']: p for p in data.inventory(gateway)}
            if not all(index[i]['key'] in fresh for i in ids):
                raise SessionError('chat_changed')
            chosen = [fresh[index[i]['key']] for i in ids]
            if intent not in ('compare', 'export') or len(chosen) == 1:
                chosen = agent.disambiguate(chosen, fresh.values(), body, prior.get('targets', []))
        if not chosen:
            return {'kind': 'missing'}, 1, None
        timed = ('statistics', 'compare', 'samples', 'signal_history', 'trend', 'export')
        period = agent.period(plan, body.timezone, now, prior.get('period')) if intent in timed else None
        single = expected != 'node' and intent not in ('compare', 'export') or intent == 'signal_history'
        if len(chosen) > 1 and (single or intent == 'export' and len(ids) == 1):
            candidates = chosen[:80]
            return dict(kind='choice', rows=[p['label'] for p in candidates], period=period,
                        targets=[p['key'] for p in candidates], intent=intent), 1, None
        if intent in ('compare', 'export') and len(chosen) > 4:
            return dict(kind='choice', rows=[p['label'] for p in chosen], period=period,
                        targets=[p['key'] for p in chosen], intent='statistics' if intent == 'compare' else intent), 1, None
    target = None
    required = 1
    if intent in ('nodes', 'signal'):
        result = dict(kind=intent, rows=data.network(chosen, intent == 'signal'))
    elif intent == 'health':
        result = data.health(chosen)
        # Una pregunta posterior sobre el equipo señalado debe conservar ese destino.
        if result['rows']:
            visible = {row['origin'] for row in result['rows']}
            chosen = [p for p in chosen if p['origin'] in visible]
    elif intent == 'topology':
        result = data.topology(chosen, now)
    elif intent == 'catalog':
        current = data.inventory(gateway)
        keys = {p['key'] for p in chosen}
        if not keys.issubset({p['key'] for p in current}):
            raise SessionError('chat_changed')
        result = data.catalog(current, [p['origin'] for p in chosen], before or 0)
        if before and result['_catalog'] != prior.get('_catalog'):
            raise SessionError('chat_changed')
    elif intent in ('trend', 'samples', 'signal_history'):
        result = data.point_page(gateway, chosen[0], intent, period, before)
        if before and result.get('channels') != prior.get('channels'):
            raise SessionError('chat_changed')
    elif intent == 'export':
        if level < 2 and 'data.export' not in request.state.ai_permissions:
            return {'kind': 'forbidden'}, 0, None
        result = dict(kind='export', channels=data.channels_for(gateway, chosen),
                      rows=[p['label'] for p in chosen], period=period)
    elif intent in ('statistics', 'compare'):
        period = period or agent.period({'period': 'today'}, body.timezone, now, None)
        result = data.history(gateway, chosen, period, intent == 'compare')
    elif intent == 'latest':
        rows = [data.reading(p, time.time()) for p in chosen]
        active = data.alarms(request, gateway, chosen) if any(r['stale'] for r in rows) else []
        required = level if active else 1
        result = dict(kind='latest', rows=rows, alarms=active)
    else:
        result, target = controls.prepare(gateway, chosen[0], body.question, '', False, False)
    result['targets'] = [p['key'] for p in chosen]
    return result, required, target


@router.post('/ask', operation_id='askLirki')
def ask(request: Request, body: Question = ai.read_body(Question, 8192)):
    access, level, store, gateway = context(request)
    body.question = body.question.strip()
    if not body.question or body.locale not in agent.LANGUAGES:
        raise SessionError('invalid_input', 422)
    if contains_secret(body.question):
        raise SessionError('chat_secret', 422)
    with exclusive(access.actor):
        previous = store.read(access.actor, level, body.chat, body.revision)['turns'][-1] if body.chat else {}
        try:
            result, required, target = answer(request, body, previous, gateway, level, access, store)
        except (SessionError, HTTPException, sqlite3.Error, OSError) as exc:
            if isinstance(exc, SessionError) and exc.code != 'chat_data_unavailable':
                raise
            if isinstance(exc, HTTPException) and exc.status_code in (401, 403):
                raise
            # La consulta ya se envió. El fallo de la fuente queda en el hilo sin repetir la petición.
            result, required, target = dict(kind='failed', notice='chat_data_unavailable'), level, None
        request.state.ai_recheck()
        if access.closed:
            raise HTTPException(401, 'identity_session_required')
        turn = dict(question=body.question, answer=result)
        reply = store.append(access.actor, level, access.owner[1], body.chat, body.revision, turn, required, target)
        return {**reply, 'turn': safe_turn(turn)}


@router.post('/decision', operation_id='decideLirkiWrite')
def decide(request: Request, body: Decision = ai.read_body(Decision, 1024)):
    access, level, store, gateway = context(request)
    cancel = body.decision == 'cancel'
    if (not level or (level < 2 and 'controls.write' not in request.state.ai_permissions)
            or request.headers.getlist('x-modulinkr-command') != ['1']):
        raise SessionError('chat_forbidden', 403)
    with exclusive(access.actor):
        turn, target = store.consume(access.actor, level, access.owner[1], body.chat, body.revision,
                                     body.confirmation, cancel)
        if not cancel:
            before = encoded(turn)
            try:
                controls.confirm(gateway, target, turn['answer'], request.state.ai_recheck)
            except (HTTPException, OSError, sqlite3.Error):
                turn['answer']['kind'] = 'blocked'
            store.update(access.actor, level, body.chat, turn, before)
        return safe_turn(turn)


@router.post('/prepare', operation_id='completeLirkiDraft')
def prepare(request: Request, body: Preparation = ai.read_body(Preparation, 65536)):
    access, level, store, gateway = context(request)
    if not level:
        raise SessionError('chat_forbidden', 403)
    with exclusive(access.actor):
        turn = store.read(access.actor, level, body.chat, body.revision)['turns'][-1]
        draft = store.draft(access.actor, level, access.owner[1], body.chat, body.revision)
        state = draft['state']
        if body.cancel:
            result, required, target = dict(kind='cancelled', action=state['action']), 0, None
        else:
            if any(contains_secret(value) for value in body.values.values() if isinstance(value, str)):
                raise SessionError('chat_secret', 422)
            if body.backup_access is not None:
                identifier = body.backup_access.get_secret_value()
                if (state['action'] != 'backup_create' or set(body.values) != {'host'}
                        or not re.fullmatch('[a-f0-9]{32}', identifier)):
                    raise SessionError('invalid_input', 422)
                state['backup_proof'] = data.key_for(identifier)
            state['steps'].append(dict(signature=draft['signature'], values=body.values))
            task = workflow.Task(request, gateway, store, access, state)
            result, required, target = resolve_task(task)
        request.state.ai_recheck()
        turn['answer'] = result
        reply = store.append(access.actor, level, access.owner[1], body.chat, body.revision,
                             turn, required, target, replace=True)
        return {**reply, 'turn': safe_turn(turn)}


@router.post('/equipment', operation_id='confirmLirkiEquipment')
def equipment(request: Request, body: Equipment = ai.read_body(Equipment, 1024)):
    # El navegador conserva el fichero y las claves de la conexión. Aquí se vuelve a comprobar
    # la sesión, la identidad del equipo elegido y el acceso antes de usar el flujo nativo.
    access, level, store, gateway = context(request)
    if not level or request.headers.getlist('x-modulinkr-command') != ['1']:
        raise SessionError('chat_forbidden', 403)
    with exclusive(access.actor):
        draft = store.draft(access.actor, level, access.owner[1], body.chat, body.revision)
        task = workflow.Task(request, gateway, store, access, draft['state'])
        expected = 'restore' if body.operation == 'restore' else 'editor'
        result, _, _ = resolve_task(task)
        if result.get('kind') != expected or result.get('_signature') != draft['signature']:
            raise SessionError('chat_changed')
        if expected == 'editor':
            radio = body.operation == 'lora'
            if radio and not result['_live']['origin']:
                raise SessionError('chat_changed')
            task.guard('POST', '/api/config/mesh/enviar' if radio else '/api/identidad/configurar')
        request.state.ai_recheck()
        store.claim_equipment(access.actor, level, access.owner[1], body.chat, body.revision, draft['signature'])
        workflow.LOG.info('event=lirki.equipment action=%s operation=%s actor=%s',
                          task.action, body.operation, access.log_actor)
        return dict(confirmed=True)


@router.post('/execute', operation_id='decideLirkiAction')
def execute_action(request: Request, body: Execution = ai.read_body(Execution, 16384)):
    access, level, store, gateway = context(request)
    cancel = body.decision == 'cancel'
    if not level or request.headers.getlist('x-modulinkr-command') != ['1']:
        raise SessionError('chat_forbidden', 403)
    with exclusive(access.actor):
        request.state.ai_recheck()
        turn, target = store.consume(access.actor, level, access.owner[1], body.chat, body.revision,
                                     body.confirmation, cancel, workflow=True)
        disclosure = None
        if not cancel:
            before = encoded(turn)
            task = workflow.Task(request, gateway, store, access, target['workflow'])
            try:
                result = workflow.execute(task, REGISTRY, target['stamp'],
                                          {k: v.get_secret_value() for k, v in body.credentials.items()})
                # Solo se entrega una vez, en la respuesta a quien acaba de crear el acceso.
                disclosure = result.pop('_disclosure', None)
            except (HTTPException, SessionError, OSError, sqlite3.Error, KeyError, ValueError, TypeError) as error:
                rejected = ((isinstance(error, SessionError) and error.status in (400, 401, 403, 409, 422))
                            or (isinstance(error, HTTPException) and 400 <= error.status_code < 500))
                uncertain = task.sent and (not rejected or task.acknowledged)
                result = task.result('uncertain' if uncertain else 'not_applied')
                workflow.LOG.warning('event=lirki.action action=%s result=%s type=%s actor=%s',
                                     task.action, result['kind'], type(error).__name__, access.log_actor)
            turn['answer'] = result
            store.update(access.actor, level, body.chat, turn, before)
            parent = task.state.get('parent')
            if parent and result['kind'] == 'completed':
                try:
                    pending = workflow.Task(request, gateway, store, access, parent)
                    answer, required, next_target = resolve_task(pending)
                    request.state.ai_recheck()
                    resumed = dict(turn, answer=answer, prerequisite=task.action)
                    reply = store.append(access.actor, level, access.owner[1], body.chat, body.revision,
                                         resumed, required, next_target, replace=True)
                    return {**reply, 'turn': safe_turn(resumed)}
                except (HTTPException, SessionError, OSError, sqlite3.Error):
                    # Se informa del cambio ya verificado aunque no se pueda recuperar el borrador.
                    previous = encoded(turn)
                    result['resume_failed'] = True
                    store.update(access.actor, level, body.chat, turn, previous)
        return dict(turn=safe_turn(turn), disclosure=disclosure)
