"""Preparación y seguimiento de escrituras del chat mediante el control existente."""
from __future__ import annotations

import math
import re
import time

from fastapi import HTTPException

from commandapi import ACTIVE, validate_value
from lirki_data import key_for, number, text
from lirki_workflow import stated_number

PENDING = ('sent', 'waiting')
SWITCHES = {
    True: {'on', 'activar', 'activa', 'enciende', 'turn on', 'encén', 'acende', 'piztu', 'aktibatu', 'aluga'},
    False: {'off', 'desactivar', 'desactiva', 'apaga', 'turn off', 'apagalo', 'itzali', 'desaktibatu', 'atua'},
}


def requested_value(action, literal, question):
    ui = action.get('ui') or {}
    literal = literal.strip().casefold()
    query = question.casefold()
    if not literal or not re.search(r'(?<!\w)' + re.escape(literal) + r'(?!\w)', query):
        raise ValueError
    if ui.get('kind') == 'action':
        if literal != text(action.get('name')).casefold():
            raise ValueError
        return ui['value']
    if action.get('function') in ('write_single_coil', 'write_multiple_coils'):
        if action.get('count') == 1:
            for value, words in SWITCHES.items():
                if literal in words:
                    return value
        raise ValueError
    if ui.get('kind') == 'select':
        for option in ui.get('options', []):
            if literal == option['label'].casefold():
                return option['value']
    if not stated_number(question, literal, action.get('unit')):
        raise ValueError
    return float(literal.replace(',', '.'))


def binding(control, action):
    identity = control['catalog_identity']
    return {'device-uid': identity.get('device_uid'), 'catalog-tag': identity.get('tag'),
            'action-signature': action.get('signature'), 'read-signature': action.get('read_signature', 0)}


def lookup(control, entry):
    return next((a for a in control['actions'] if a['id'] == entry['id']
                 and a.get('device') == entry.get('device')), None)


def fingerprint(action):
    return key_for({k: v for k, v in action.items() if k not in ('observed', 'display_name')})


def occupied(control):
    return any(op['state'] in ACTIVE for op in control['operations'])


def prepare(gateway, point, question, literal, allowed, propose, *, selected=None):
    control = gateway.control(point['origin'])
    action = lookup(control, point['entry'])
    if (not action or control.get('unavailable_reason') == 'identity' or
            fingerprint(action) != fingerprint(point['entry']) or
            control['catalog_identity'].get('tag') != point['tag'] or
            control['catalog_identity']['device_uid'] != point['node'].get('device_uid')):
        return {'kind': 'blocked'}, None
    ui = action.get('ui') or {}
    observed = action.get('observed') or {}
    details = dict(**point['label'], description=text(ui.get('description') or action.get('description')),
                   observed=observed.get('value'), captured=observed.get('captured'),
                   mode=ui.get('kind', 'switch' if 'coil' in action['function'] else 'number'),
                   options=ui.get('options', []), minimum=ui.get('min'), maximum=ui.get('max'), step=ui.get('step'))
    answer = dict(kind='write_info', control=details)
    if not propose:
        return answer, None
    if not allowed:
        return {**answer, 'kind': 'forbidden'}, None
    if control['unavailable'] or occupied(control):
        return {**answer, 'kind': 'blocked'}, None
    try:
        value = requested_value(action, literal, question) if selected is None else selected
        validate_value(action, value)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return {**answer, 'kind': 'invalid_value'}, None
    target = dict(origin=point['origin'], binding=binding(control, action), fingerprint=fingerprint(action),
                  body=dict(device=action['device'], action=action['id'], value=value))
    if any(v is None or v == '' for v in target['binding'].values()):
        return {**answer, 'kind': 'blocked'}, None
    return {**answer, 'kind': 'preview', 'requested': value}, target


def confirm(gateway, target, answer, recheck):
    state = gateway.control(target['origin'])
    body = target['body']
    action = lookup(state, dict(id=body['action'], device=body['device']))
    if (not action or state['unavailable'] or occupied(state) or binding(state, action) != target['binding']
            or fingerprint(action) != target['fingerprint']):
        answer['kind'] = 'blocked'
        return
    try:
        validate_value(action, body['value'])
        recheck()
        result = gateway.submit(target)
    except (ValueError, HTTPException, ArithmeticError):
        answer['kind'] = 'blocked'
        return
    answer.update(kind='sent', sent=time.time(), operation=result['id'],
                  receipt=key_for(target['binding']['device-uid'], body['device'], body['action']))


def refresh(gateway, answer, now):
    if answer['kind'] not in PENDING:
        return
    state = gateway.control(answer['control']['origin'])
    operation = next((op for op in state['operations'] if op['id'] == answer['operation']
                      and key_for(op['device_uid'], op['device'], op['action']) == answer['receipt']
                      and op['value'] == answer['requested']), None)
    if not operation:
        answer['kind'] = 'unverified' if answer.get('accepted') else 'unconfirmed'
        return
    answer['sent'] = operation['created']
    status = operation['state']
    if status in ACTIVE:
        return
    if status != 'confirmed':
        answer['kind'] = 'rejected' if status in ('rejected', 'error') else 'unconfirmed'
        return
    accepted = operation['updated']
    answer.update(accepted=accepted, kind='unverified')
    verification = operation['verification']
    measured = operation.get('observed_at')
    observed = operation.get('observed')
    expected = answer['requested']
    if type(expected) is bool and isinstance(observed, list) and len(observed) == 1:
        observed = observed[0]
    if isinstance(expected, list):
        matches = (isinstance(observed, list) and len(observed) == len(expected) > 0
                   and all(type(bit) is bool and bit is wanted for bit, wanted in zip(observed, expected)))
    else:
        matches = (type(observed) is bool and observed is expected) or (
            number(observed) and number(expected) and math.isclose(observed, expected, rel_tol=2e-7, abs_tol=1e-5))
    if verification == 'verified' and matches and number(measured) and accepted < measured <= now:
        answer.update(kind='verified', measured=measured, observed=observed)
        return
    if answer['control'].get('mode') == 'action' and verification == 'unavailable':
        answer['kind'] = 'executed'
        return
    period = (state.get('reading_period') or {}).get('interval_ms')
    wait = min(30, max(5, period / 1000)) if number(period) else 30
    if verification == 'pending' and now < accepted + wait:
        answer['kind'] = 'waiting'
    if verification == 'different' and number(measured) and accepted < measured <= now:
        answer['kind'] = 'different'
        answer['control'].update(observed=observed, captured=measured)
