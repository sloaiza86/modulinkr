"""Reglas y avisos. Se preparan con las opciones vigentes de la sesión administrativa."""
from __future__ import annotations

import re

from assistant_sessions import SessionError
import lirki_data as data
from lirki_workflow import Proposal, fact, field, modes, on_screen, pick, stated_number

KINDS = ('measurement_high','measurement_low','measurement_missing','node_offline','modbus_failure',
         'gateway_offline','infrastructure_failure','firmware_failure','certificate_expiring','resource_high')
BASE = '/api/alarms'


def label(item):
    return ' · '.join(str(v) for v in (item.get('name'), item.get('username')) if v) or item['id']


def rule_facts(rule, options):
    condition = rule['condition']
    nodes = {n['device_uid']: n for n in options['nodes']}
    node = nodes.get(condition.get('device_uid'))
    channel = next((c for c in options['channels'] if c['channel_id'] == condition.get('channel_id')
                    and c['device_uid'] == condition.get('device_uid')), None)
    recipients = {r['id']: label(r) for r in options['recipients']}
    result = [fact('rule', rule['name']), fact('kind', code=condition['kind'])]
    if node:
        result.append(fact('device_uid', f"{node['origin']} · {node['name']}"))
    if channel:
        result.append(fact('channel_id', channel['name']))
    for key in ('component', 'certificate_id'):
        if key in condition:
            result.append(fact(key,code=condition[key]))
    unit = '%' if condition['kind'] == 'resource_high' else (channel or {}).get('unit')
    for key in ('threshold','hysteresis','after_seconds'):
        if key in condition:
            field_unit = 'percentage_points' if key == 'hysteresis' and condition['kind'] == 'resource_high' else unit
            result.append(fact(key, condition[key], unit='s' if key == 'after_seconds' else field_unit))
    result.extend((fact('pending_seconds', rule['pending_seconds'], unit='s'),
                   fact('recipients', ', '.join(recipients.get(key, '…') for key in rule['recipient_ids'])),
                   fact('notify_recovery',rule['notify_recovery']),fact('enabled',rule['enabled'])))
    return result


def episode_details(task, snapshot, options):
    episodes = snapshot['active'] + snapshot['history']
    if not episodes:
        return task.result('details', groups=[])
    choices = [(e['id'], e['name']) for e in episodes]
    select = pick('episode', choices)
    for entry, episode in zip(select['options'], episodes):
        entry['at'] = episode['opened_at']
    current = task.step([select])['episode']
    if not re.fullmatch('[a-f0-9]{32}', current):
        raise SessionError('chat_changed')
    episode = task.get(f'{BASE}/episodes/{current}')
    names = {r['id']: label(r) for r in options['recipients']}
    groups = [[fact('recipient',names.get(event['recipient_id'],'…')),fact('transition',code=event['transition']),
               fact('state',code=event['state']), fact('attempts',event['attempts']),fact('updated',at=event['updated_at'])]
              for event in episode['deliveries']]
    return task.result('details', facts=[fact('rule',episode['name']),fact('opened',at=episode['opened_at'])], groups=groups)


def candidates(task, options):
    targets = task.state['targets']
    if not targets:
        return []
    matches = [p for p in data.inventory(task.gateway) if p['key'] in targets and p['label']['type'] == 'read']
    if len(matches) != len(targets):
        raise SessionError('chat_changed')
    rows = []
    for point in matches:
        channels = [ch for ch in options['channels'] if ch['device_uid'] == point['node']['device_uid']
                    and ch['read_id'] == point['entry']['id'] and data.text(ch.get('unit')) == point['label']['unit']]
        if not channels:
            raise SessionError('chat_changed')
        rows.extend(channels)
    return rows


def edit_rule(task, options, existing):
    old = (existing or {}).get('condition', {})
    kinds = {'alarm_high':'measurement_high', 'alarm_low':'measurement_low'}
    kind = kinds.get(task.action)
    if not kind:
        kind = task.step([modes('kind', KINDS, old.get('kind',''))],existing)['kind']
    nodes = {node['device_uid']:f"{node['origin']} · {node['name']}" for node in options['nodes']}
    condition = dict(kind=kind)
    fields = []
    unit = ''
    if kind.startswith('measurement_'):
        matches = candidates(task, options) if not existing else []
        available = matches or options['channels']
        choices = [(ch['channel_id'], ' · '.join(filter(None, (nodes.get(ch['device_uid']),ch['name'],ch['unit']))))
                   for ch in available]
        if len(matches) == 1:
            channel = matches[0]
        else:
            selected = str(old.get('channel_id') or '')
            origins = {node['device_uid']: node['origin'] for node in options['nodes']}
            suggestion = on_screen(task, ((c['channel_id'],origins.get(c['device_uid'])) for c in available))
            key = task.step([pick('channel_id', choices, selected, suggestion=suggestion)],available)['channel_id']
            channel = next(ch for ch in available if str(ch['channel_id']) == key)
        condition.update(channel_id=channel['channel_id'], device_uid=channel['device_uid'])
        unit = channel.get('unit') or ''
        if kind != 'measurement_missing':
            literal = task.state['literal']
            threshold = str(old.get('threshold', literal if stated_number(task.state['question'], literal, unit) else ''))
            fields.extend((field('threshold','number',threshold,unit=unit),
                           field('hysteresis','number',str(old.get('hysteresis',0)),low=0,unit=unit)))
    elif kind in ('node_offline','modbus_failure','firmware_failure'):
        suggestion = on_screen(task, ((n['device_uid'],n['origin']) for n in options['nodes']))
        fields.append(pick('device_uid',nodes.items(),old.get('device_uid',''),
                           optional=kind=='firmware_failure',suggestion=suggestion))
    elif kind == 'resource_high':
        fields.extend((modes('component',options['resources'],old.get('component','')),
                       field('threshold','number',str(old.get('threshold','')),low=0,unit='%'),
                       field('hysteresis','number',str(old.get('hysteresis',0)),low=0,unit='percentage_points')))
    elif kind == 'infrastructure_failure':
        fields.append(modes('component',options['components'],old.get('component','')))
    elif kind == 'certificate_expiring':
        fields.append(modes('certificate_id',options['certificates'],old.get('certificate_id','')))
    if kind in ('node_offline','gateway_offline','measurement_missing'):
        fields.append(field('after_seconds','integer',str(old.get('after_seconds','')),low=1,high=604800,optional=True))
    prev = existing or {}
    options_by_id = {r['id']:label(r) for r in options['recipients']}
    if not options_by_id:
        raise SessionError('chat_no_recipients',409)
    self_id = task.access.owner[0]
    recipients = prev.get('recipient_ids', [])
    name = prev.get('name','')
    hints = [fact('kind',code=kind)]
    if condition.get('channel_id'):
        hints.append(fact('channel_id',f"{nodes[channel['device_uid']]} · {channel['name']}"))
        if not name:
            name = channel['name'].strip()[:100]
    fields.extend((field('rule',initial=name),field('pending_seconds','integer',str(prev.get('pending_seconds',0)),low=0,high=86400),
                   pick('recipients',options_by_id.items(),[r for r in recipients if r in options_by_id],many=True,limit=20,
                        suggestion=(self_id, 'ownEmail') if not existing else None),
                   field('notify_recovery','boolean',prev.get('notify_recovery',True)),
                   field('enabled','boolean',prev.get('enabled',True))))
    values = task.step(fields,[existing,condition],hints)
    if kind == 'resource_high' and not values['hysteresis'] <= values['threshold'] < 100:
        raise SessionError('invalid_input', 422)
    for key in ('threshold','hysteresis','after_seconds','device_uid','component','certificate_id'):
        if key in values and values[key] != '':
            condition[key] = values[key]
    result = dict(name=values['rule'], condition=condition, recipient_ids=values['recipients'],
                  enabled=values['enabled'],notify_recovery=values['notify_recovery'],
                  pending_seconds=values['pending_seconds'],revision=prev.get('revision',0))
    if existing:
        result.update(id=prev['id'])
    return result


def alarms(task):
    state = task.get(BASE)
    op = task.action
    if op=='alarm_history':
        return task.result('details',groups=[[fact('rule',episode['name']),fact('opened',at=episode['opened_at']),
                      fact('ended',at=episode['closed_at']),fact('reason',code=episode['close_reason'])]
                      + [fact('state',code=status) for status in episode.get('delivery_statuses',())]
                      for episode in state['history']])
    options = task.get(BASE+'/options')
    if op=='deliveries':
        return episode_details(task,state,options)
    if op=='alarm_rules':
        return task.result('details',groups=[rule_facts(rule,options) for rule in state['rules']])
    rule = None
    if op in ('alarm_edit','alarm_remove','alarm_enable','alarm_disable'):
        choices = [(r['id'],r['name']) for r in state['rules']]
        selected = task.step([pick('rule',choices)],[(r['id'],r['revision']) for r in state['rules']])['rule']
        rule = next(r for r in state['rules'] if r['id']==selected)
    if op=='alarm_remove':
        body = dict(id=rule['id'],revision=rule['revision'])
        def remove(_):
            reply = task.post(BASE+'/rules/remove',body)
            verified = (reply.get('removed') is True and reply.get('id')==body['id']
                        and not any(r['id']==body['id'] for r in task.get(BASE)['rules']))
            return task.result('completed' if verified else 'uncertain')
        return Proposal(rule_facts(rule,options),remove,body,danger=True,notice='keepHistory')
    if op in ('alarm_enable','alarm_disable'):
        body = dict(rule,enabled=op=='alarm_enable')
    else:
        body = edit_rule(task,options,rule)
    if body['enabled'] and not set(body['recipient_ids']) <= {r['id'] for r in options['recipients']}:
        raise SessionError('chat_no_recipients',409)
    facts = rule_facts(body,options)
    if not rule and any(
            all(r.get(key) == value for key, value in body.items() if key not in ('revision','recipient_ids'))
            and set(r['recipient_ids']) == set(body['recipient_ids']) for r in state['rules']):
        return task.result('existing', facts=facts)
    if body['enabled'] and state['smtp_state'] == 'unconfigured':
        task.require('mail_settings', 'alarmMail', alternative='withoutMail', facts=facts, binding=body)
    def save(_):
        saved = task.post(BASE+'/rules',body)
        live = next((r for r in task.get(BASE)['rules'] if r['id']==saved.get('id')),None)
        if (not live or live!=saved or any(live.get(k)!=v for k,v in body.items() if k!='revision')):
            return task.result('uncertain')
        return task.result('completed',facts=rule_facts(live,options))
    notice = {'unconfigured':'noMail', 'unavailable':'mailUnknown'}.get(state['smtp_state'], '')
    return Proposal(facts,save,body,notice=notice if body['enabled'] else '')


def mail(task):
    state = task.get('/api/smtp')
    current = state['settings']
    revision = state['revision']
    if task.action == 'mail_test':
        if state['state'] != 'configured':
            task.require('mail_settings', 'testMail', binding=revision)
        values = task.step([field('recipient','email',limit=254)],revision)
        def send(_):
            result = task.post('/api/smtp/test',dict(values,revision=revision,request_id=task.state['request_id']))
            return task.result('mail_accepted' if result.get('state')=='accepted' else 'uncertain')
        return Proposal([fact('recipient',values['recipient']),fact('host',current['host'])],send,revision)
    fields = [field('host',initial=current['host'],limit=253),
              field('port','integer',str(current['port']),low=1,high=65535),
              modes('security',('starttls','tls'),current['security']),
              field('sender_address','email',current['sender_address'],limit=254),
              field('sender_name',initial=current['sender_name'],optional=True,limit=128),
              field('username',initial=current['username'],optional=True,limit=254)]
    if current['password_configured']:
        fields.append(field('replacePassword','boolean',False))
    values = task.step(fields,revision)
    change = values.pop('replacePassword',False) or any(
        current[key] != values[key] for key in ('username', 'host', 'port', 'security'))
    needs_password = values['username'] and (change or not current['password_configured'])
    def save(credentials):
        saved = task.post('/api/smtp',dict(values,revision=revision,**credentials))
        matches = saved['state']=='configured' and all(saved['settings'].get(k)==v for k,v in values.items())
        return task.result('completed' if matches else 'uncertain')
    facts = [fact(key, code=value) if key == 'security' else fact(key, value) for key, value in values.items()]
    return Proposal(facts, save, [revision, values], secrets=('password',) if needs_password else ())
