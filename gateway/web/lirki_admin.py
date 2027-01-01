"""Gestión administrativa mediante los mismos contratos de las páginas de configuración."""
from __future__ import annotations

import re
import unicodedata
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from assistant_sessions import SessionError
from user_permissions import integration_permissions
from lirki_workflow import Proposal, fact, field, modes, pick


def select_record(rows, key, value):
    try:
        return next(row for row in rows if row[key] == value)
    except StopIteration:
        raise SessionError('chat_changed') from None


def users(task):
    state = task.get('/api/identity/users')
    accounts, revision = state['accounts'], state['revision']
    profiles = {p['id']:p['label'] for p in state['profiles']}
    names = {u['id']:' · '.join(filter(None,(u.get('name'),u['username']))) for u in accounts}
    op = task.action
    if op=='users':
        return task.result('details',groups=[[fact('username',names[u['id']]),fact('profile',profiles[u['profileId']]),
                            fact('enabled',u['enabled'])] for u in accounts])
    current = {}
    payload = dict(revision=revision)
    facts, private = [], ()
    if op!='user_create':
        subject = task.step([pick('account',names.items())],revision)['account']
        current = select_record(accounts,'id',subject)
        payload['subject'] = subject
        facts.append(fact('account',names[subject]))
    if op in ('user_disable','user_enable'):
        operation = 'state'
        payload['data'] = dict(enabled=op=='user_enable')
        facts.append(fact('enabled',op=='user_enable'))
        if subject==state['actorId'] and op=='user_disable':
            raise SessionError('chat_forbidden',403)
    elif op in ('user_unlock','user_sessions'):
        operation = 'unlock' if op=='user_unlock' else 'sessions'
        payload['data'] = {}
    else:
        permissions = [p for group in state['permissionGroups'] for p in group['permissions'] if p not in state.get('lockedPermissions', ('users.manage',))]
        operation = 'edit' if current else 'create'
        fields = []
        if not current:
            fields.append(field('username',limit=64))
        if op!='user_permissions':
            fields += [field('name',initial=current.get('name',''),limit=128,optional=True),
                       field('email','email',current.get('email',''),limit=254),
                       field('mobile','tel',current.get('mobile',''),limit=32)]
        if op in ('user_permissions','user_create'):
            fields += [pick('profileId',profiles.items(),current.get('profileId','')),
                       modes('factorRequirement',('inherit','required'),current.get('factorRequirement','inherit'))]
        if op=='user_permissions':
            for key in ('allow','deny'):
                initial = [p for p in permissions if current['overrides'].get(p)==key]
                fields.append(pick(key,[(p,'') for p in permissions],initial,many=True,optional=True,limit=len(permissions)))
        if not current:
            fields.append(modes('delivery', ('manual', 'email')))
            payload['requestId'] = str(UUID(task.state['request_id']))
        edits = task.step(fields,revision,facts)
        for key in ('username','name','email','mobile'):
            if key in edits:
                facts.append(fact(key,edits[key]))
        if 'profileId' in edits:
            facts.extend((fact('profile',profiles[edits['profileId']]),fact('factorRequirement',code=edits['factorRequirement'])))
        if op=='user_permissions':
            allowed, denied = edits.pop('allow'),edits.pop('deny')
            if set(allowed) & set(denied):
                raise SessionError('invalid_input',422)
            profile = select_record(state['profiles'],'id',edits['profileId'])
            if profile['administrator'] and (allowed or denied):
                raise SessionError('invalid_input',422)
            edits['overrides'] = {**{k:'allow' for k in allowed},**{k:'deny' for k in denied}}
            for key in permissions:
                if key in edits['overrides'] or key in current['overrides']:
                    facts.append(fact(key,code=edits['overrides'].get(key,'inherit')))
        if not current:
            edits.update(overrides={},photo='')
            facts.append(fact('delivery',code='manualPassword' if edits['delivery']=='manual' else 'mailInvite'))
            if edits['delivery']=='manual':
                private = ('password',)
            elif state['policy'].get('emailDelivery')!='available':
                if task.get('/api/smtp')['state'] != 'unconfigured':
                    raise SessionError('chat_no_mail', 409)
                task.require('mail_settings','inviteMail', facts=facts, binding=revision)
        keys = ('name','email','mobile','photo','username','profileId','overrides','factorRequirement')
        payload['data'] = {k:current[k] for k in keys if k in current} | edits
    def save(credentials):
        result = task.post('/api/identity/operations/'+operation,
                           dict(payload,data=payload['data'] | credentials))
        if result.get('requiresLogin'):
            return task.result('login_required')
        if operation == 'create' and not any(u['id'] == result.get('createdAccountId') for u in result.get('accounts', [])):
            result = task.post('/api/identity/operations/create_status',
                               dict(revision=revision, requestId=payload['requestId'], data={}))
        confirmed = result.get('revision',0) > revision
        if operation in ('create','edit','state'):
            target = next((u for u in result.get('accounts',[]) if
                u['id'] == (payload['subject'] if current else result.get('createdAccountId'))),None)
            confirmed = confirmed and target is not None and all(target[k]==v for k,v in payload['data'].items()
                if k in ('enabled','profileId','overrides','factorRequirement','email') or k=='username' and current)
        if confirmed and operation == 'create' and payload['data']['delivery'] == 'email':
            outcome = target.get('initialDelivery')
            if outcome in ('sent', 'failed'):
                return task.result('completed', invitation=outcome)
            return task.result('uncertain')
        return task.result('completed' if confirmed else 'uncertain')
    return Proposal(facts,save,payload,secrets=private,danger=op in ('user_disable','user_sessions','user_permissions'),
                    notice='logoutRisk' if current and operation in ('state','edit','sessions') else '')


def point_fields(items, write=True):
    fields = []
    for direction,key in (('read','read_points'),('write','write_points')):
        if direction=='write' and not write:
            continue
        choices = [(p['key'],' · '.join(str(v) for v in (p['origin'], p['node_name'], p['device_name'],
                    p['name'], p['unit'],p.get('entry_id')) if v not in (None,''))) for p in items
                   if p['direction']==direction and p.get('state','available')=='available']
        if choices:
            fields.append(pick(key,choices,[p['key'] for p in items if p.get('selected') and p['direction']==direction],
                               many=True,optional=True,limit=256))
    return fields


def selected_points(fields,values,facts):
    reads, writes = values.pop('read_points',[]), values.pop('write_points',[])
    labels = {opt['value']:opt['label'] for field in fields for opt in field.get('options',[])}
    for key, selected in (('read_points',reads),('write_points',writes)):
        if selected:
            facts.append(fact(key,', '.join(labels[k] for k in selected)))
    return reads,writes


def integration_request(question):
    """Solo se propone un estado para una orden directa que identifica una única integración."""
    if '?' in question or '¿' in question:
        return None, None
    phrase = ''.join(c for c in unicodedata.normalize('NFKD', question.casefold()) if not unicodedata.combining(c))
    phrase = re.sub(r'\bbacnet\s*/\s*ip\b', 'bacnet', phrase)
    phrase = ' '.join(re.findall(r'\w+', phrase))
    courtesy = r'(?:por favor|please|si us plau|sisplau|mesedez)'
    phrase = re.sub(f'^{courtesy} | {courtesy}$', '', phrase)
    activate = r'activa|activar|habilita|habilitar|enable|activate|turn on|switch on|aktibatu|gaitu'
    deactivate = r'desactiva|desactivar|deshabilita|deshabilitar|disable|deactivate|turn off|switch off|desaktibatu|desgaitu'
    subject = (r'(?:(?:el|la|o|the|er|eth|l) )?(?:(?:integracion|integracio|servidor) (?:de )?)?'
               r'(?:(?:external|kanpoko) )?(mqtt|mcp|bacnet)a?(?: externo| extern| external| integration| server)?')
    match = re.fullmatch(f'({activate}|{deactivate}) {subject}', phrase)
    if match:
        return match[2], bool(re.fullmatch(activate, match[1]))
    match = re.fullmatch(f'{subject} (aktibatu|gaitu|desaktibatu|desgaitu)', phrase)
    if match:
        return match[1], bool(re.fullmatch(activate, match[2]))
    return None, None


def bacnet(task, requested):
    live = task.get('/api/bacnet')
    current = live['settings']
    revision = live['revision']
    initial = current['instance']
    enabled = current['enabled'] if requested is None else requested
    fields = [field('enabled','boolean',enabled),field('name',initial=current['name'],limit=64),
              field('instance','integer',str(initial) if initial is not None else '',low=0,high=4194302,optional=True),
              field('udp_port','integer',str(current['udp_port']),low=1024,high=65535),
              field('restrict_write_peers','boolean',current['restrict_write_peers']),
              field('write_peers',initial=', '.join(current['write_peers']),limit=300,optional=True)]
    configure = task.admin or 'integrations.bacnet.configure' in task.request.state.ai_permissions
    toggle = task.admin or 'integrations.bacnet.toggle' in task.request.state.ai_permissions
    if not task.admin:
        fields = (fields[:1] if toggle else []) + (fields[1:4] if configure else [])
    if configure:
        fields.extend(point_fields(live['points'], task.admin))
    values = task.step(fields,revision)
    facts = [fact('integration','BACnet/IP')]
    reads,writes = selected_points(fields,values,facts)
    facts.extend(fact(k,v) for k,v in values.items())
    if not task.admin:
        writes = [p['key'] for p in live['points'] if p['direction']=='write' and p['selected']]
        if not configure:
            reads = [p['key'] for p in live['points'] if p['direction']=='read' and p['selected']]
        if writes and values.get('enabled', current['enabled']) and not current['enabled']:
            raise SessionError('chat_forbidden', 403)
        values = current | values
    if values['instance']=='':
        if values['enabled']:
            raise SessionError('invalid_input',422)
        values['instance'] = None
    if task.admin:
        values['write_peers'] = [ip.strip() for ip in values['write_peers'].split(',') if ip.strip()]
    if values['enabled'] and writes and values['restrict_write_peers'] and not values['write_peers']:
        raise SessionError('invalid_input',422)
    body = dict(revision=revision,settings=current | values,selected=reads+writes)
    def save(_):
        result = task.post('/api/bacnet',body)
        valid = (result['settings']==body['settings'] and
                 {p['key'] for p in result['points'] if p['selected']}==set(body['selected']))
        return task.result('completed' if valid else 'uncertain')
    return Proposal(facts,save,body,danger=bool(writes) or not values['enabled'])


def integrations(task):
    op = task.action
    choices = ['mqtt','mcp']
    if op in ('access_create','access_revoke','integrations'):
        choices.append('database')
    if op in ('integration_settings','integrations'):
        choices.append('bacnet')
    if not task.admin:
        grants = task.request.state.ai_permissions
        def permitted(service):
            if service == 'bacnet':
                return 'integrations.bacnet.view' in grants and (op == 'integrations' or
                    bool({'integrations.bacnet.toggle', 'integrations.bacnet.configure'}.intersection(grants)))
            operation = {'integration_settings':'settings', 'access_create':'clients', 'access_revoke':'revoke'}.get(op)
            return set(integration_permissions(service, operation)).issubset(grants)
        choices = [service for service in choices if permitted(service)]
        if not choices:
            raise SessionError('chat_forbidden', 403)
    target, requested = integration_request(task.state['question']) if op == 'integration_settings' else (None, None)
    selected = target or task.state['literal'].lower()
    fixed = task.state.get('component') if op == 'integration_settings' else None
    if (fixed or target) and (fixed or target) not in choices:
        raise SessionError('chat_forbidden', 403)
    service = fixed or task.step([modes('integration',choices,selected if selected in choices else '')])['integration']
    if service != target:
        requested = None
    if service=='bacnet':
        if op=='integrations':
            status = task.get('/api/bacnet')
            return task.result('details',facts=[fact('integration','BACnet/IP'),fact('enabled',status['settings']['enabled']),
                    fact('name',status['settings']['name']),fact('instance',status['settings']['instance']),
                    fact('udp_port',status['settings']['udp_port'])])
        return bacnet(task, requested)
    base = '/api/integrations/'+service
    status = task.get(base)
    facts = [fact('integration',code=service)]
    clients = {c['client_id']:c['name'] for c in status['clients']}
    if op=='integrations':
        return task.result('details',facts=facts+[fact('enabled',status['enabled'])],
                           groups=[[fact('access',value)] for value in clients.values()])
    if op != 'access_revoke' and not status.get('configured' if service=='mcp' else 'available'):
        raise SessionError('chat_no_options',409)
    if op=='integration_settings':
        if fixed and status['enabled']:
            raise SessionError('chat_changed')
        initial = status['enabled'] if requested is None else requested
        enabled = True if fixed else task.step([field('enabled','boolean',initial)],status['enabled'],facts)['enabled']
        if not task.admin and enabled and (status.get('has_writes') or any(c.get('write_points') for c in status['clients'])):
            raise SessionError('chat_forbidden', 403)
        if task.admin or f'integrations.{service}.credentials' in task.request.state.ai_permissions:
            facts.append(fact('registered',len(clients)))
        def set_enabled(_):
            reply = task.post(base+'/settings',dict(enabled=enabled))
            return task.result('completed' if reply.get('enabled') is enabled else 'uncertain')
        return Proposal(facts+[fact('enabled',enabled)],set_enabled,[service,status['enabled'],enabled,clients],
                        danger=not enabled,notice='enableExisting' if enabled and clients else '')
    if op=='access_revoke':
        key = task.step([pick('access',clients.items())],status['clients'],facts)['access']
        if not re.fullmatch('[a-z][a-z0-9_]{0,62}',key):
            raise SessionError('invalid_input',422)
        def revoke(_):
            reply = task.post(base+'/clients/'+key+'/revoke',{})
            return task.result('completed' if not any(c['client_id']==key for c in reply['clients']) else 'uncertain')
        return Proposal(facts+[fact('access',clients[key])],revoke,key,danger=True)
    fields = [field('name',limit=64)]
    body = {}
    can_write = task.admin
    if service=='mcp':
        directory = task.get(base+'/directory')
        applications = {app['oauth_client_id']:app for app in directory['applications']}
        app = task.step([pick('application',[(k,v['name']) for k,v in applications.items()])],applications,facts)
        selected_app = applications[app['application']]
        body.update(oauth_client_id=app['application'],subject=selected_app['subject'])
        can_write = task.admin and selected_app['allow_writes']
        facts.append(fact('application',selected_app['name']))
        accounts = {a['subject']:a['username'] for a in directory['accounts']}
        if body['subject'] is None:
            fields.append(pick('account',accounts.items()))
        fields.append(field('allow_history','boolean',False))
    if service=='database':
        fields.append(field('public_key',limit=8192))
    else:
        fields.extend(point_fields(status['points'],can_write))
    values = task.step(fields,facts=facts)
    facts.append(fact('name',values['name']))
    if 'account' in values:
        body['subject'] = values.pop('account')
        facts.append(fact('account',accounts[body['subject']]))
    if service!='database':
        reads,writes = selected_points(fields,values,facts)
        if not reads and (not writes or values.get('allow_history')):
            raise SessionError('invalid_input',422)
        body.update(read_points=reads,write_points=writes)
        if service=='mcp':
            facts.append(fact('allow_history',values['allow_history']))
    else:
        facts.append(fact('public_key',values['public_key']))
    body.update(values)
    if (service in ('mcp','mqtt') and not status['enabled'] and
            (task.admin or f'integrations.{service}.toggle' in task.request.state.ai_permissions
             and not status.get('has_writes'))):
        task.require('integration_settings','disabledService',alternative='keepDisabled',
                     facts=facts,binding=body,component=service)
        facts.append(fact('enabled',False))
    def create(_):
        response = task.post(base+'/clients',body)
        client = response['client_id']
        if not any(item['client_id']==client for item in response['status']['clients']):
            return task.result('uncertain')
        return task.result('completed', _disclosure=dict(username=client,password=response['password'])
                           if service!='mcp' else None)
    return Proposal(facts,create,[service,body],danger=bool(body.get('write_points')) or service=='database',
                    notice='networkScope' if service=='mcp' and body.get('read_points') else '')


def proxy(task):
    path = '/api/conexiones/proxy'
    current = task.get(path)
    mode = task.step([modes('proxyMode', ('direct', 'manual'), current['mode'])], current)['proxyMode']
    values = {k:current[k] for k in ('revision','host','port','username','bypass')}
    values['mode'] = mode
    facts = [fact('proxyMode',code=mode)]
    credentials = ()
    if mode == 'manual':
        fields = [field('proxyHost',initial=current['host'],limit=253),
                  field('port','integer',str(current['port'] or ''),low=1,high=65535),
                  field('proxyUser',initial=current['username'],optional=True,limit=254),
                  field('bypass',initial=', '.join(current['bypass']),optional=True,limit=2048)]
        if current['password_configured']:
            fields.append(field('replacePassword','boolean',False))
        details = task.step(fields,current['revision'])
        values.update(host=details['proxyHost'],port=details['port'],username=details['proxyUser'],
                      bypass=[token.strip() for token in details['bypass'].split(',') if token.strip()])
        changed = any(values[k] != current[k] for k in ('username','port','host'))
        if values['username'] and (not current['password_configured'] or changed or details.get('replacePassword')):
            credentials = ('password',)
        facts.extend(fact(key,value) for key,value in details.items() if value and key!='replacePassword')
    from proxy_settings import ProxySettings
    try:
        candidate = ProxySettings(**values)
    except ValueError:
        raise SessionError('invalid_input',422) from None
    def save(secrets):
        # La ruta de guardado comprueba antes los destinos del Gateway con la nueva configuración.
        reply = task.post(path,dict(values,**secrets))
        verified = reply['revision'] == current['revision'] + 1 and all(
            reply[k] == (list(v) if k == 'bypass' else v)
            for k,v in candidate.connection_settings().items() if k != 'revision')
        return task.result('completed' if verified else 'uncertain', facts=facts)
    return Proposal(facts,save,values,secrets=credentials,danger=True,notice='connectionRisk')


def communications(task):
    if task.action == 'radio_settings':
        current = task.get('/api/radio/estado')
        ports = [(p['port'],p['port']) for p in current['ports']]
        body = task.step([pick('radioPort', ports, current.get('port') or '')],current.get('port'))
        port = body['radioPort']
        def connect(_):
            reply = task.post('/api/radio/puerto',dict(port=port))
            verified = reply.get('ok') and reply.get('port')==port
            return task.result('completed' if verified else 'uncertain',facts=[fact('radioPort',port)])
        return Proposal([fact('radioPort',port)],connect,port,danger=True,notice='restart_communications')
    current = task.get('/api/mqtt/estado')
    config = current['config']
    identity = current['identity'].get('fingerprint')
    values = task.step([field('broker',initial=config['host'],limit=253),
                        field('port','integer',str(config['port']),low=1,high=65535)],[config,identity])
    body = dict(host=values['broker'],port=values['port'])
    facts = [fact('broker',body['host']),fact('port',str(body['port']))]
    if not re.fullmatch('[A-Za-z0-9.:-]{1,253}',body['host']):
        raise SessionError('invalid_input',422)
    def save(_):
        probe = task.post('/api/mqtt/probar',body)
        if not (identity and probe.get('ok') and probe.get('state')=='verified' and probe.get('fingerprint')==identity):
            return task.result('not_applied')
        task.request.state.ai_recheck()
        reply = task.post('/api/mqtt/guardar',body)
        saved = task.get('/api/mqtt/estado')['config']
        verified = reply.get('ok') and all(saved[k]==v for k,v in body.items())
        return task.result('completed' if verified else 'uncertain',facts=facts)
    return Proposal(facts,save,body,danger=True,notice='connectionRisk')


def settings(task):
    if task.action=='gateway_settings':
        path = '/api/ajustes'
        current = task.get(path)
        fields = [modes('locale',('es','en','ca','ca-valencia','eu','gl','oc-aranes'),current['locale']),
                  field('timezone',initial=current['timezone'])]
        values = task.step(fields,current)
        if values['timezone'] != 'auto':
            try:
                ZoneInfo(values['timezone'])
            except (ZoneInfoNotFoundError,ValueError):
                raise SessionError('invalid_input',422) from None
        def save(_):
            reply = task.post(path,values)
            return task.result('completed' if all(reply.get(k)==v for k,v in values.items()) else 'uncertain')
        return Proposal([fact('locale',code=values['locale']),fact('timezone',values['timezone'])],save,values)
    path = '/api/cloud/connection'
    current = task.get(path)
    values = task.step([field('url','url',current['config']['url'],limit=512)],current['connection_id'])
    from urllib.parse import urlsplit
    path_info = urlsplit(values['url'])
    if path_info.scheme!='https' or not path_info.hostname or path_info.username or path_info.password or path_info.query or path_info.fragment:
        raise SessionError('invalid_input',422)
    def save(_):
        if task.post(path+'/test',values).get('ok') is not True:
            return task.result('not_applied')
        if task.get(path)['connection_id'] != current['connection_id']:
            return task.result('not_applied')
        reply = task.post(path,values)
        confirmed = reply.get('ok') and task.get(path)['config']['url'].rstrip('/')==values['url'].rstrip('/')
        return task.result('completed' if confirmed else 'uncertain')
    return Proposal([fact('url',values['url'])],save,values,danger=True,notice='connectionRisk')
