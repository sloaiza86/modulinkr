"""Operaciones permitidas desde el hilo, con destino y efecto resueltos por el Gateway."""
from __future__ import annotations

import re
import secrets

from assistant_sessions import SessionError
import lirki_admin as admin
import lirki_alarms as alarms
import lirki_data as data
import lirki_controls as controls
import lirki_reports as reports
from lirki_workflow import Proposal, fact, field, modes, on_screen, pick


def description(label):
    return ' · '.join(filter(None, (str(label['origin']), label['node'], label.get('device'),
                                    label.get('name'), label.get('unit'))))


def select_point(task, kind, key, eligible=None):
    points = [p for p in data.inventory(task.gateway)
              if p['label']['type'] == kind and p['node'].get('device_uid')
              and (eligible is None or p['origin'] in eligible)]
    matches = [p for p in points if p['key'] in task.state['targets']]
    if len(matches) != len(task.state['targets']):
        raise SessionError('chat_changed')
    if len(matches) == 1:
        return matches[0]
    candidates = matches or points
    options = [(p['key'], description(p['label'])) for p in candidates]
    suggestion = on_screen(task, ((p['key'], p['origin']) for p in candidates))
    selected = task.step([pick(key, options, suggestion=suggestion)])[key]
    return admin.select_record(points, 'key', selected)


def write_draft(task):
    point = select_point(task, 'write', 'write')
    action = point['entry']
    ui = action.get('ui') or {}
    literal = task.state['literal']
    value = None
    count = action.get('count')
    grouped = action.get('function') == 'write_multiple_coils' and type(count) is int and count > 1
    if not literal or grouped:
        facts = [fact('write', description(point['label']))]
        for attr, key in (('min', 'minimum'), ('max', 'maximum'), ('step', 'step')):
            if attr in ui:
                facts.append(fact(key, ui[attr], unit=point['label']['unit']))
        if grouped and ui.get('kind') != 'action':
            # Se confirma la secuencia completa, sin deducir estados de las palabras del usuario.
            if count > 125:
                return dict(kind='invalid_value')
            facts.append(fact('quantityBits',count))
            sequence = task.step([field('coils',limit=4*count)], point['key'], facts)['coils'].split()
            if len(sequence) != count or any(bit not in ('0','1') for bit in sequence):
                raise SessionError('invalid_input',422)
            value = [bit == '1' for bit in sequence]
        elif ui.get('kind') == 'action':
            value = ui['value']
        elif ui.get('kind') == 'select':
            options = [(i, o['label']) for i, o in enumerate(ui['options'])]
            choice = task.step([pick('requested', options)], point['key'], facts)['requested']
            value = ui['options'][int(choice)]['value']
        elif 'coil' in action['function']:
            if action.get('count') != 1:
                return dict(kind='invalid_value')
            choice = task.step([modes('requested', ('on', 'off'))], point['key'], facts)['requested']
            value = choice == 'on'
        else:
            spec = field('requested', 'number', low=ui.get('min'), high=ui.get('max'), unit=point['label']['unit'])
            value = task.step([spec], point['key'], facts)['requested']
    result, target = controls.prepare(task.gateway, point, task.state['question'], literal, True, True, selected=value)
    return dict(result, targets=[point['key']], _control_target=target)


def private_report(task):
    if task.action == 'reports':
        return task.result('reports', reports=[{k: v for k, v in row.items() if k != 'id'}
                           for row in reports.summaries(task.store, task.actor)])
    if task.action == 'report_remove':
        rows = reports.summaries(task.store, task.actor, False)
        options = pick('report', [(r['id'], description(r['label'])) for r in rows])
        for option, row in zip(options['options'], rows):
            option.update(at=row['due'], code=row['frequency'])
        key = task.step([options])['report']
        row = admin.select_record(rows, 'id', key)
        facts = [fact('channel_id', description(row['label'])), fact('frequency', code=row['frequency']),
                 fact('timezone', row['zone']), fact('due', at=row['due'])]
        return Proposal(facts, lambda _: reports.remove(task.store, task.actor, key), row, danger=True,
                        notice='removeReports')
    point = select_point(task, 'read', 'channel_id')
    facts = [fact('channel_id', description(point['label'])), fact('timezone', task.state['zone'])]
    values = task.step([modes('frequency', ('daily', 'weekly'), 'daily'),
                        field('hour', 'integer', '8', low=0, high=23)], point['key'], facts)
    facts += [fact('frequency', code=values['frequency']), fact('hour', f"{values['hour']:02d}:00")]
    due = reports.scheduled_at(task.store, task.actor, point, values['frequency'], task.state['zone'], values['hour'])
    if due:
        return task.result('existing', facts=facts, due=due)
    def create(_):
        return dict(reports.schedule(task.store, task.actor, point, values['frequency'], task.state['zone'],
                                     values['hour']), facts=facts)
    return Proposal(facts, create, [point['key'], values], notice='privateReport')


def enqueue(task, path, body, facts, notice, binding=None, headers=None, danger=True):
    task.guard('POST', path)
    def submit(_):
        result = task.post(path, body, headers)
        if result.get('ok') is False or result.get('error'):
            return task.result('uncertain')
        return task.result('queued', facts=facts)
    return Proposal(facts, submit, [path, body, binding], danger=danger, notice=notice)


def restart(task):
    choices = []
    permissions = task.request.state.ai_permissions
    if task.admin or 'gateway.restart' in permissions:
        choices += ['gateway', 'communications', 'web']
    if task.admin or 'nodes.restart' in permissions:
        choices.append('node')
    if not choices:
        raise SessionError('chat_forbidden', 403)
    selected = task.step([modes('component', choices, 'node' if task.state['targets'] and 'node' in choices else '')])
    component = selected['component']
    facts = [fact('component', code=component)]
    binding = None
    if component == 'node':
        point = select_point(task, 'node', 'device_uid')
        path = f"/api/mantenimiento/nodos/{point['origin']}/restart"
        binding = point['key']
        facts.append(fact('device_uid', description(point['label'])))
    else:
        path = '/api/mantenimiento/reiniciar/' + component
    return enqueue(task, path, {}, facts, 'restart_' + component, binding, {'X-Modulinkr-Maintenance': '1'})


def version_facts(row):
    facts = [fact('component', code=row['component']), fact('installed', ', '.join(row['installed'])),
             fact('available', row.get('available')), fact('newer', row['newer'])]
    if isinstance(row.get('downloaded'), bool):
        facts.append(fact('downloaded', row['downloaded']))
    for blocker in row.get('blocked_by', ()):
        facts.append(fact('blocked_by', code=blocker))
    return facts


def updates(task):
    base = '/api/updates'
    if task.action == 'update_check':
        def check(_):
            status = task.post(base + '/check', {})
            return task.result('details', groups=[version_facts(row) for row in status['components']])
        return Proposal([fact('component', code='system')], check, base)
    if task.action == 'node_install':
        return node_firmware(task, True)
    status = task.get(base)
    if task.action == 'updates':
        return task.result('details', groups=[version_facts(row) for row in status['components']])
    if not task.admin and not {'updates.install', 'updates.gateway', 'firmware.install'}.intersection(task.request.state.ai_permissions):
        raise SessionError('chat_forbidden', 403)
    install = task.action == 'update_install'
    components = {}
    fixed = task.state.get('component')
    for row in status['components']:
        name = row['component']
        if name not in ('server', 'gateway', 'radio', 'nodes') or not row['newer'] or not row['sha256']:
            continue
        if name == 'server' and not status.get('server_managed'):
            continue
        if not task.admin:
            grants = task.request.state.ai_permissions
            if name in ('server', 'gateway') and 'updates.install' not in grants:
                if name != 'gateway' or 'updates.gateway' not in grants:
                    continue
            if name in ('nodes', 'radio') and 'firmware.install' not in grants:
                continue
            if name == 'radio' and 'gateway.configure' not in grants:
                continue
        if not isinstance(row.get('downloaded'), bool) or not row.get('available'):
            continue
        if row.get('blocked_by') or install and name == 'nodes':
            continue
        if not install and row.get('downloaded') is not False:
            continue
        components[name] = row
    if fixed:
        if fixed not in components or components[fixed]['sha256'] != task.state['package']:
            raise SessionError('chat_changed')
        name = fixed
    else:
        values = task.step([modes('component', list(components))],
                           {name: row['sha256'] for name, row in components.items()})
        name = values['component']
    row = components[name]
    facts = version_facts(row)
    if install and row.get('downloaded') is False:
        task.state['package'] = row['sha256']
        task.require('update_prepare', 'downloadFirst', component=name, facts=facts,
                     binding=row['sha256'])
    if not install:
        def download(_):
            reply = task.post(base + '/prepare/' + name, dict(sha256=row['sha256']))
            verified = any(r.get('component') == name and r.get('sha256') == row['sha256']
                           and r.get('downloaded') is True for r in reply.get('components', []))
            return task.result('completed' if verified else 'queued',
                               facts=version_facts(dict(row, downloaded=verified)))
        return Proposal(facts, download, [name, row['sha256']], notice='prepareOnly')
    if install and name == 'radio':
        current = task.get('/api/radio/estado')
        if (not current['connected'] or current['updating'] or not current['update_available']
                or current['available_version'] != row['available'] or current['available_image_id'] != row['sha256']):
            raise SessionError('chat_changed')
        body = dict(expected_version=row['available'], expected_image_id=row['sha256'], recovery=False)
        return enqueue(task, '/api/radio/firmware/update', body, facts, 'update_radio')
    path = base + '/install/' + name
    return enqueue(task, path, dict(sha256=row['sha256']), facts, 'update_' + name)


def node_firmware(task, install=False):
    base = '/api/config/lora/firmware'
    rows = task.get(base + '/difusion')['nodos']
    allowed = {r['node_id']: r for r in rows if r.get('can_install' if install else 'can_send')}
    point = select_point(task, 'node', 'device_uid', allowed)
    origin = point['origin']
    row = allowed[origin]
    body = dict(origin=origin)
    facts = [fact('device_uid', description(point['label'])), fact('installed', row.get('installed_version'))]
    if install:
        if not row['operation'].get('verified') or not row.get('job_id'):
            raise SessionError('chat_changed')
        path = base + ('/difusion/instalar' if row.get('broadcast') else '/instalar')
        body['id'] = row['job_id']
        facts.append(fact('available', row['operation']['version']))
        return enqueue(task, path, body, facts, 'update_node', point['key'])
    info = task.get(base)
    if not info.get('disponible') or not info.get('radio_available') or not info.get('sha256'):
        raise SessionError('chat_changed')
    facts.append(fact('available', info['version']))
    return enqueue(task, base + '/enviar', body, facts, 'transferOnly', [point['key'], info['sha256']], danger=False)


def backup_rows(rows):
    return [{key: row.get(key) for key in ('backup_id', 'component', 'created_at', 'size_bytes', 'encrypted')}
            for row in rows if re.fullmatch('[a-f0-9]{32}', row.get('backup_id', ''))]


def backups(task):
    base = '/api/backups'
    state = task.get(base)
    server = state.get('server') or {}
    defaults = {k: server.get(k) for k in ('host', 'address', 'mode', 'source_available')} if server else None
    if task.action == 'backups':
        return task.result('backups', backups=backup_rows(state['backups']))
    if task.action == 'backup_restore':
        # La carga del fichero y la comprobación SSH requieren el navegador de esta sesión.
        return task.result('restore', _live=dict(server=defaults))
    name = task.step([modes('component', ['gateway', 'server'])])['component']
    facts = [fact('component', code=name), fact('encrypted', True)]
    temporary = name == 'server' and not server.get('source_available')
    if temporary:
        host = task.step([dict(field('host', 'ssh', limit=253), server=defaults)], facts=facts)['host']
        if not task.state.get('backup_proof'):
            raise SessionError('invalid_input', 422)
        facts.append(fact('host', host))
    elif name == 'server':
        facts.append(fact('host', server['address']))
    pending = name == 'gateway' and state.get('gateway_has_pending_node_configurations')
    def create(credentials):
        access = credentials.get('access_id')
        if temporary and not secrets.compare_digest(task.state['backup_proof'], data.key_for(access)):
            raise SessionError('chat_changed')
        value = task.post(base + '/create', dict(component=name, access_id=access, passphrase=credentials['passphrase']))
        rows = [r for r in backup_rows(task.get(base)['backups']) if r['component'] == name and
                r['backup_id'] == value.get('backup_id') and r['encrypted']]
        if len(rows) != 1:
            return task.result('uncertain')
        if name == 'server':
            fingerprint = value.get('backup_fingerprint')
            if not isinstance(fingerprint, str) or not re.fullmatch('[a-fA-F0-9]{64}',fingerprint):
                return task.result('uncertain',backups=rows)
            return task.result('backups',backups=rows,_disclosure=dict(backup_fingerprint=fingerprint))
        return task.result('backups', backups=rows)
    return Proposal(facts, create, [name, defaults if name == 'server' else pending, task.state.get('backup_proof')],
                    secrets=('passphrase', 'access_id') if temporary else ('passphrase',),
                    notice='pendingNodes' if pending else 'protectBackup')


def editor(task):
    node = None if task.action == 'node_create' else select_point(task, 'node', 'device_uid')
    # La identidad y el contenido del catálogo no se copian al historial ni se entregan al modelo.
    return task.result('editor', facts=[fact('device_uid', description(node['label']))] if node else [],
                       _live=dict(origin=node['origin'] if node else None,
                                  identity=node['node']['device_uid'] if node else None,
                                  radio=task.admin or 'lora.configure' in task.request.state.ai_permissions))


# None exige la sesión administrativa. Las rutas llamadas vuelven a aplicar sus propios permisos.
READ = ('readings.view',)
REGISTRY = {
    'alarm_history': (alarms.alarms, ('alarms.view',)),
    **{op: (alarms.alarms, ('alarms.manage',)) for op in ('alarm_rules', 'deliveries', 'alarm_create',
       'alarm_high', 'alarm_low', 'alarm_enable', 'alarm_disable', 'alarm_remove', 'alarm_edit')},
    **{op: (alarms.mail, None) for op in ('mail_settings', 'mail_test')},
    **{op: (admin.users, None) for op in ('users', 'user_create', 'user_edit', 'user_permissions',
       'user_enable', 'user_disable', 'user_sessions', 'user_unlock')},
    **{op: (admin.integrations, READ) for op in ('integrations', 'integration_settings', 'access_create', 'access_revoke')},
    **{op: (admin.settings, ('gateway.configure',)) for op in ('gateway_settings', 'server_settings')},
    **{op: (admin.communications, ('gateway.configure',)) for op in ('mqtt_settings', 'radio_settings')},
    'proxy_settings': (admin.proxy, ('gateway.configure',)),
    **{op: (private_report, READ) for op in ('reports', 'schedule_report', 'report_remove')},
    **{op: (backups, ('backups.create',)) for op in ('backups', 'backup_create')},
    'backup_restore': (backups, None),
    **{op: (editor, ('nodes.configure',)) for op in ('node_create', 'node_edit', 'device_config')},
    'restart': (restart, READ),
    'updates': (updates, READ),
    'update_check': (updates, READ),
    'update_prepare': (updates, READ),
    'update_install': (updates, READ),
    'node_transfer': (node_firmware, ('firmware.install',)),
    'node_install': (updates, ('firmware.install',)),
}
