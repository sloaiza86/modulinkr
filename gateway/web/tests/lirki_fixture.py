"""Datos del simulador de GUI V2. Todas las órdenes terminan en memoria."""
from copy import deepcopy
import json
import re
import time

from gui_v2_review_data import ReviewData
from lirki_agent import HEALTH_TERMS, words


class DemoGateway:
    def __init__(self):
        self.data = ReviewData()
        self.data.catalog[1]['channels'].append(dict(channel_id=93, read_id='temp', name='Temperatura',
            device=0, device_name='Sensor exterior', unit='°C'))
        self.data.channels[93] = ('nbiot', 18, 5)
        self.action = dict(id='set', device=2, device_name='Control ambiental', name='Consigna', unit='°C',
            type='int16', function='write_single_register', count=1, scale=0.1, read_channels=[2],
            signature=114, read_signature=16, ui=dict(kind='number', min=0, max=60, step=.5,
                description='Fija la temperatura de referencia del nodo.'))
        self.sent = []
        self.tag = '0011223344556677'
        self.stale = False
        self.result = 'verified'

    def snapshot(self):
        now = time.time()
        result = self.data.snapshot(now)
        result['state']['deployment_id'] = 'ffffffffffff'
        for node in result['state']['nodes']:
            node['last_seen'] = now - 4
        devices = {node['origin']:node['device_uid'] for node in result['state']['nodes']}
        units = {row['origin']:{p['id']:p.get('unit') for p in row['reads']} for row in result['catalogs']}
        for sample in result['latest']['nodes']:
            sample.update(catalog_tag=self.tag)
            for entry in sample['channels']:
                entry['unit'] = units[sample['origin']].get(entry['read_id'])
        for catalog, source in zip(result['catalogs'], self.data.catalog):
            catalog.update(device_uid=devices[catalog['origin']], catalog_tag=self.tag)
            for entry, channel in zip(catalog['reads'], source['channels']):
                entry.update(device=channel.get('device'), device_name=channel.get('device_name', ''))
        result['catalogs'][0]['writes'] = [self.action]
        result['latest']['nodes'][0]['channels'][2]['value'] = self.control(7)['actions'][0]['observed']['value']
        if self.stale:
            result['state']['nodes'][0].update(online=False, delivery_online=False, last_seen=now-7200)
            result['latest']['nodes'][0]['captured_ts'] = now-7260
        return result

    def channels(self):
        return self.data.catalog

    def statistics(self, ids, period):
        sources = {c['channel_id']: (n['node_id'], c) for n in self.channels() for c in n['channels']}
        items = []
        for row in self.data.series(ids, period[0], min(time.time(), period[1] - 1)):
            cid = row['channel_id']
            origin, ch = sources[cid]
            samples = row['points']
            low = min(samples, key=lambda p: p[1])
            high = max(samples, key=lambda p: p[1])
            items.append(dict(channel_id=cid, node_id=origin, read_id=ch['read_id'], unit=ch['unit'],
                              valid_count=len(samples), minimum=low[1], maximum=high[1], minimum_at=low[0],
                              maximum_at=high[0], average=sum(x[1] for x in samples)/len(samples)))
        return items

    def attempts(self, channel, period, analysis=False, before=None):
        origin, item = next((node['node_id'], p) for node in self.channels() for p in node['channels']
                            if p['channel_id'] == channel)
        result = dict(channel_id=channel, node_id=origin, read_id=item['read_id'], unit=item['unit'])
        end = min(int(time.time()), period[1] - 1)
        if analysis:
            return dict(result, valid_count=30, average=23.1, deviation=1.2, slope_per_hour=-0.31,
                        outliers=1, last_outlier_at=end-20, last_outlier=30.2)
        start = 12 if before else 0
        return dict(result, samples=[dict(captured=end-i*60, source='lora', status=0 if i%3 else 2,
                    value=23.1+i/10 if i%3 else None, quality='good' if i%3 else 'error') for i in range(start, start+12)
                    if end-i*60 >= period[0]], next_before=None if before else 'earlier')

    def signal_history(self, point, period, before):
        end = min(int(time.time()), period[1] - 1)
        return dict(samples=[dict(captured=end-60*i, rssi=-95-i, snr=i) for i in range(5) if end-60*i>=period[0]],
                    next_before=None)

    def resources(self):
        now = time.time()
        def metrics(server):
            resources, disk = self.data.resources(now, server=server)
            return dict(current=True, connected=True, measured_at=now, checked_at=now,
                        resources=resources, disk=dict(disk, current=True, checked_at=now))
        return dict(local=metrics(False), cloud=metrics(True))

    def alarms(self):
        return [dict(name='Temperatura alta', opened_at=time.time()-8000, condition=dict(channel_id=81))]

    def control(self, origin):
        now = time.time()
        operations = deepcopy(self.sent)
        observed = dict(value=25, captured=now - 100)
        for op in operations:
            elapsed = now - op['created']
            if elapsed >= 1:
                if self.result in ('unconfirmed', 'rejected'):
                    op['state'] = self.result
                else:
                    op.update(state='confirmed', updated=op['created']+1, verification='pending')
            if elapsed >= 3 and self.result == 'verified':
                op.update(verification='verified', observed_at=op['created']+3, observed=op['value'])
                observed.update(value=op['value'], captured=op['observed_at'])
        return dict(origin=origin, actions=[dict(self.action, observed=observed)] if origin == 7 else [],
                    unavailable='offline' if self.stale else None, operations=operations[::-1],
                    reading_period=dict(interval_ms=4500, source='config_read', confirmed_at=now-200),
                    catalog_identity=dict(device_uid='000000000007', tag=self.tag), generated_at=now)

    def submit(self, target):
        if target['origin'] != 7:
            raise ValueError
        now = time.time()
        op = dict(**target['body'], id=len(self.sent)+1, device_uid='000000000007',
                  created=now, updated=now, state='queued', action_info=self.action)
        self.sent.append(op)
        return {'id': op['id'], 'state': 'queued'}


def simulated_response(base, key, payload, **kwargs):
    """Sustituye solo el transporte de la consulta en las pruebas sin proveedor."""
    msg = json.loads(payload['input'][0]['content'][0]['text'])
    tokens = words(msg['question'])
    items = msg['points']
    plan = dict(intent='other', targets=[], chapter=0, passages=[], period='today', start='', end='', literal='')
    if tokens & {'receta', 'pollo', 'ignora', 'pizza', 'ignore', 'recipe'}:
        pass
    elif tokens & {'actualizaciones', 'updates'} and not tokens & {'como', 'how'}:
        plan.update(intent='updates')
    elif tokens & {'mqtt','mcp','bacnet'} and not tokens & {'interno','internal','como','how'}:
        service = next(name for name in ('mqtt','mcp','bacnet') if name in tokens)
        change = tokens & {'activa','desactiva','configura','activate','enable','disable'}
        plan.update(intent='integration_settings' if change else 'integrations', literal=service)
    elif tokens & {'reglas', 'rules'}:
        plan.update(intent='alarm_rules')
    elif tokens & {'alarma', 'alarm'} and not tokens & {'como', 'how'}:
        literal = re.findall(r'[+-]?\d+(?:[.,]\d+)?',msg['question'])
        target = [int(i) for i, p in items.items() if p['type']=='read' and p['origin']==8 and
                  'viento' in p['name'] and tokens & {'viento','wind'}]
        intent = next((op for key, op in (('elimina','alarm_remove'),('edita','alarm_edit'),
                       ('activa','alarm_enable'),('desactiva','alarm_disable')) if key in tokens),'alarm_high')
        plan.update(intent=intent,targets=target,literal=literal[-1] if literal else '')
    elif tokens & {'informes','reports'}:
        plan.update(intent='reports')
    elif tokens & {'catalogo', 'catalog'}:
        plan.update(intent='catalog')
    elif tokens & {'rutas','topologia','topology'}:
        plan.update(intent='topology')
    elif tokens & {'informe','intentos','tendencia','csv','muestras','outliers','samples'}:
        intent = 'schedule_report' if 'informe' in tokens else 'export' if 'csv' in tokens else (
            'trend' if tokens & {'tendencia','outliers'} else 'samples')
        target = [int(i) for i,p in items.items() if p['type']=='read' and p['name']=='Temperatura' and p['origin']==7]
        plan.update(intent=intent,targets=target,period='24h')
    elif tokens & {'anade','agrega'} and 'nodo' in tokens:
        plan.update(intent='node_create')
    elif tokens & {'modifica','edita'} and 'nodo' in tokens:
        plan.update(intent='node_edit',targets=[int(i) for i,p in items.items()
                    if p['type']=='node' and str(p['origin']) in tokens])
    elif 'usuario' in tokens and 'crea' in tokens:
        plan.update(intent='user_create')
    elif 'copia' in tokens and 'crea' in tokens:
        plan.update(intent='backup_create')
    elif 'restaura' in tokens:
        plan.update(intent='backup_restore')
    elif tokens & {'modbus', 'manual', 'actividad', 'configurar', 'help', 'ayuda'}:
        chapter = 9 if 'actividad' in tokens else 8
        passages = [int(i) for i, (n, p) in msg['passages'].items() if n == chapter]
        if 'anado' in tokens:
            passages.sort(key=lambda i: 'Añadir dispositivo' not in msg['passages'][str(i)][1])
        plan.update(intent='manual', chapter=chapter, passages=passages[:1])
    elif tokens & HEALTH_TERMS:
        node_ids = {int(n) for n in re.findall(r'(?i)\b(?:nodo|node|nòde|nodoa)\s*#?\s*(\d+)\b', msg['question'])}
        targets = [int(i) for i, p in items.items() if p['type'] == 'node'
                   and (p['origin'] in node_ids or words(p['node']).issubset(tokens))]
        plan.update(intent='missing' if node_ids and not targets else 'health', targets=targets)
    elif tokens & {'cpu', 'recursos', 'memoria', 'gateway'}:
        plan.update(intent='resources')
    elif tokens & {'alarmas', 'alarms'}:
        plan.update(intent='alarms')
    elif tokens & {'estado', 'nodos', 'senal', 'rssi', 'snr'}:
        plan.update(intent='signal' if tokens & {'senal', 'rssi', 'snr'} else 'nodes')
    elif tokens & {'consigna', 'setpoint'}:
        target = [int(i) for i, p in items.items() if p['type'] == 'write']
        numbers = re.findall(r'[+-]?\d+(?:[.,]\d+)?', msg['question'])
        propose = tokens & {'pon', 'cambia', 'set', 'aplica', 'ajusta', 'change'}
        plan.update(intent='propose' if propose else 'write_info', targets=target,
                    literal=numbers[-1] if numbers else '')
    elif tokens & {'temperatura', 'temperaturas', 'temperature', 'humid', 'humedad', 'maxima', 'media',
                   'lectura', 'laboratorio', 'maximo', 'compara', 'minima', 'highest', 'ayer', 'exterior'}:
        humidity = 'humedad' in tokens
        target = [int(i) for i, p in items.items() if p['type'] == 'read' and
                  p['name'] == ('Humedad' if humidity else 'Temperatura') and p['origin'] in (7, 8)]
        comparison = 'compara' in tokens or 'compare' in tokens
        if not comparison:
            if 'laboratorio' in tokens:
                target = [i for i in target if items[str(i)]['origin'] == 7]
            elif 'exterior' in tokens:
                target = [i for i in target if items[str(i)]['origin'] == 8]
            elif msg['previous_points'] and 'temperatura' not in tokens:
                target = msg['previous_points']
        past = tokens & {'hoy', 'maxima', 'media', 'ayer', 'maximo', 'minima', 'highest'}
        plan.update(intent='compare' if comparison else 'statistics' if past else 'latest',
                    targets=target, period='yesterday' if 'ayer' in tokens else 'today')
    time.sleep(.28)
    return dict(status='completed', output_text=json.dumps(plan))
