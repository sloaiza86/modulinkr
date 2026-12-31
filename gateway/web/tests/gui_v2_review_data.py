"""Catálogo, topología y series deterministas de la demostración local."""
import csv
from datetime import datetime, timezone
from io import StringIO
import math
import time


DAY = 86400
IDS = (7, 8, 9, 10, 11, 12, 23)
SUPER_NODE = 23
RELAYED = (8, 9)
NAMES = ('Sensor del laboratorio', 'Estación meteorológica', 'Depósito de agua',
         'Contador eléctrico', 'Riego del invernadero', 'Bomba del taller', 'Supernodo acelerómetro')
LAB_DEVICES = [
    dict(name='Sensor ambiental', description='Temperatura y humedad del laboratorio', slave_id=1,
         reads=[
             dict(id='temp', name='Temperatura', function='read_input_registers', address=1,
                  type='int16', scale=0.1, unit='°C'),
             dict(id='humidity', name='Humedad', function='read_input_registers', address=2,
                  type='uint16', scale=0.1, unit='% HR'),
         ],
         writes=[
             dict(id='temp_adj', name='Corrección de temperatura', function='write_single_register',
                  address=259, type='int16', scale=0.1, unit='°C',
                  ui=dict(kind='number', min=-10, max=10, step=0.1)),
             dict(id='hum_adj', name='Corrección de humedad', function='write_single_register',
                  address=260, type='int16', scale=0.1, unit='% HR',
                  ui=dict(kind='number', min=-10, max=10, step=0.1)),
         ]),
    dict(name='Medidor de red', description='Potencia y energía del cuadro', slave_id=12,
         reads=[
             dict(id='power', name='Potencia activa', function='read_input_registers', address=0,
                  count=2, type='float32', byte_order='ABCD', unit='kW'),
             dict(id='energy', name='Energía acumulada', function='read_holding_registers', address=10,
                  count=2, type='uint32', byte_order='CDAB', scale=0.01, unit='kWh'),
         ],
         writes=[]),
    dict(name='Ventilación', description='Estado, modo y consigna de la ventilación',
         slave_id=24, reads=[
             dict(id='fan_on', name='Ventilación activa', function='read_coils', address=0),
             dict(id='fan_mode', name='Modo de ventilación', function='read_holding_registers',
                  address=20, type='uint16'),
             dict(id='setpoint', name='Consigna', function='read_holding_registers',
                  address=21, type='int16', scale=0.1, unit='°C'),
         ],
         writes=[
             dict(id='fan_cmd', name='Activar ventilación', function='write_single_coil', address=0,
                  ui=dict(kind='switch', read_ids=['fan_on'])),
             dict(id='mode_cmd', name='Cambiar modo', function='write_single_register', address=20,
                  type='uint16', ui=dict(kind='select', read_ids=['fan_mode'],
                                        options=[dict(value=0, label='Manual'), dict(value=1, label='Automático')])),
         ]),
]
MEASURES = (
    (('temp', 'Temperatura', '°C', 24, 2.4), ('humidity', 'Humedad', '% HR', 57, 8.0),
     ('setpoint', 'Consigna', '°C', 25, 0)),
    (('wind', 'Velocidad del viento', 'm/s', 6, 4.9), ('pressure', 'Presión', 'hPa', 1014, 9)),
    (('water', 'Nivel de agua', '%', 64, 21), ('flow', 'Caudal', 'm³/h', 9, 4)),
    (('power', 'Potencia activa', 'kW', 7.4, 3.8), ('voltage', 'Tensión', 'V', 231, 6)),
    (('soil', 'Humedad del suelo', '%', 38, 10), ('conductivity', 'Conductividad', 'µS/cm', 770, 140)),
    (('pressure', 'Presión de bombeo', 'bar', 4.1, 1.2), ('speed', 'Velocidad del motor', 'rpm', 1460, 90)),
    (('accel_x', 'Aceleración X', 'g', -0.2, 0.35), ('accel_y', 'Aceleración Y', 'g', 0.7, 0.25)),
)
def review_devices(origin):
    if origin == 7:
        return LAB_DEVICES
    index = IDS.index(origin)
    reads = [dict(id=key, name=name, unit=unit, function='read_input_registers', address=position * 2,
                  type='float32', count=2, byte_order='ABCD', scale=1)
             for position, (key, name, unit, _, _) in enumerate(MEASURES[index])]
    return [dict(name=NAMES[index], slave_id=1, reads=reads, writes=[])]


def review_device(origin, read_id):
    return next((index for index, device in enumerate(review_devices(origin))
                 if any(entry['id'] == read_id for entry in device['reads'])), None)


def review_action_device(origin, action):
    if origin == 7 and action == 'set':
        return review_device(origin, 'setpoint')
    return 0


def review_history(started):
    events = []
    for index in range(1, 126):
        origin = 7 if index % 3 else 23
        action = 'reset' if index % 2 else 'set'
        failed = origin == 7 and action == 'set' and index in (8, 50)
        stamp = started - (min(index, 30) + max(index - 30, 0) * 12) * 60
        data = dict(operation_id=index, action_key=action, device=review_action_device(origin, action),
                    state='failed' if failed else 'confirmed', name='Reiniciar contador' if index % 2 else 'Consigna',
                    kind='action' if index % 2 else 'number', unit=None if index % 2 else '°C',
                    value=1 if index % 2 else 27 if failed else 25)
        events.append(dict(event_id=f'{index:032x}', occurred_at=stamp, observed_at=stamp, origin=origin,
                           device_uid=f'{origin:012}', code='write.state', level='error' if failed else 'info',
                           source='operation', data=data))
    return events


def review_write_id(event):
    data = event['data']
    return f"write:{event['origin']}/{data['device']}//{data['action_key']}"


def write_catalog(events, nodes):
    names = {node['origin']: node['name'] for node in nodes}
    entries = {}
    for event in events:
        if not event['code'].startswith('write.'):
            continue
        data = event['data']
        origin = event['origin']
        key = review_write_id(event)
        entries.setdefault(key, dict(id=key, origin=origin, node_name=names[origin], device=data['device'],
            device_name=review_devices(origin)[data['device']]['name'], name=data['name'], unit=data.get('unit')))
    return sorted(entries.values(), key=lambda item: (item['origin'], item['name']))


def write_history(events, nodes, query):
    def instant(text):
        return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()

    lower = instant(query['start'][0])
    upper = instant(query['end'][0]), ''
    if 'before' in query:
        before, key = query['before'][0].split(',')
        upper = min(upper, (instant(before), key))
    names = {node['origin']: node['name'] for node in nodes}
    limit = min(500, max(1, int(query.get('limit', [50])[0])))
    rows = []
    for event in events:
        origin, data = event['origin'], event['data']
        at = round(event['occurred_at'], 6)
        if at < lower or (at, event['event_id']) >= upper or not event['code'].startswith('write.'):
            continue
        identifier = review_write_id(event)
        if 'series' in query and identifier not in query['series']:
            continue
        row = {key: data.get(key) for key in ('name', 'kind', 'value', 'unit', 'state', 'device', 'action_key')}
        rows.append(dict(row, event_id=event['event_id'], origin=origin, series_id=identifier, node_name=names.get(origin),
                         device_name=review_devices(origin)[data['device']]['name'],
                         requested_at=datetime.fromtimestamp(at, timezone.utc).isoformat()))
        if len(rows) > limit:
            break
    cursor = f"{rows[limit-1]['requested_at']},{rows[limit-1]['event_id']}" if len(rows) > limit else None
    return dict(writes=rows[:limit], next_cursor=cursor)


GATEWAY_METRICS = (
    (-1, 'duty_pct', 'Duty cycle, última hora', '%', 3.2, 1.2),
    (-2, 'online_lora', 'Nodos en línea por LoRa', 'nodos', 4, 0),
    (-3, 'online_nbiot', 'Nodos en línea por NB-IoT', 'nodos', 3, 0),
    (-4, 'online_total', 'Nodos en línea, total', 'nodos', 7, 0),
    (-5, 'cpu', 'CPU', '%', 62, 25),
    (-6, 'memory', 'Memoria', '%', 72, 18),
    (-7, 'storage', 'Almacenamiento', '%', 57, 9),
    (-8, 'availability', 'Disponibilidad', '%', 100, 0),
    (-12, 'coverage', 'Cobertura de monitorización', '%', 100, 0),
)
SERVER_METRICS = (
    (-9, 'cpu', 'CPU', '%', 39, 23), (-10, 'memory', 'Memoria', '%', 58, 13),
    (-11, 'storage', 'Almacenamiento', '%', 47, 11),
    (-13, 'availability', 'Disponibilidad', '%', 100, 0),
    (-14, 'coverage', 'Cobertura de monitorización', '%', 100, 0),
)

GATEWAY_DIAGNOSTICS = (
    ('INFO', 'modulinkr.gateway', 'telemetry.received', 'transport=lora rssi=-67 snr=7.5'),
    ('DEBUG', 'modulinkr.gateway', 'ack.sent', 'transport=lora status=ok'),
    ('INFO', 'modulinkr.mqtt', 'telemetry.published', 'samples=2 status=ok'),
    ('INFO', 'modulinkr.gateway', 'modbus.frame', 'modbus-debug function=04 status=ok'),
    ('WARN', 'modulinkr.gateway', 'telemetry.delayed', 'transport=lora wait_ms=900'),
    ('ERROR', 'modulinkr.mqtt', 'publish.timeout', 'retry=scheduled'),
)
MODBUS_DIAGNOSTICS = (
    ('DEBUG', 'request.sent', 'function=04 address=1 count=2'),
    ('INFO', 'frame.received', 'function=04 status=ok latency_ms=42'),
    ('INFO', 'frame.received', 'function=03 status=ok latency_ms=51'),
    ('WARN', 'frame.retry', 'function=04 status=timeout retry=1'),
    ('ERROR', 'frame.failed', 'function=03 exception=02'),
    ('INFO', 'frame.received', 'function=01 status=ok latency_ms=33'),
)


def diagnostic_line(source, index, stamp, origin):
    timestamp = datetime.fromtimestamp(stamp, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    if source == 'modbus':
        level, event, detail = MODBUS_DIAGNOSTICS[index % len(MODBUS_DIAGNOSTICS)]
        component = 'modulinkr.gateway'
        detail = f'modbus-debug {detail}'
    else:
        level, component, event, detail = GATEWAY_DIAGNOSTICS[index % len(GATEWAY_DIAGNOSTICS)]
    return f'{timestamp} {level} {component} event={event} origin={origin} seq={index + 1} {detail}'


class ReviewData:
    def __init__(self, now=None):
        self.started = time.time() if now is None else now
        self.nodes = [
            dict(origin=origin, node_id=origin, device_uid=f'{origin:012x}', name=name,
                 role='supernode' if origin == SUPER_NODE else 'node',
                 online=True, fw_version='0.0.144', parent_id=SUPER_NODE if origin in RELAYED else 255,
                 hop_count=2 if origin in RELAYED else 1,
                 transport='relay' if origin in RELAYED else 'nbiot' if origin == SUPER_NODE else 'lora')
            for origin, name in zip(IDS, NAMES, strict=True)
        ]
        self.channels = {}
        self.catalog = []
        for index, (node, measures) in enumerate(zip(self.nodes, MEASURES, strict=True)):
            rows = [(81 + index * 10 + offset, *measure) for offset, measure in enumerate(measures)]
            source = 'lora' if node['transport'] == 'lora' else 'nbiot'
            self.add_catalog(node['origin'], node['name'], source, rows)
        self.add_catalog(255, 'Gateway', 'gateway', GATEWAY_METRICS)
        self.add_catalog(0, 'Servidor', 'server', SERVER_METRICS)

    def add_catalog(self, origin, name, source, rows):
        channels = []
        for channel_id, read_id, label, unit, baseline, amplitude in rows:
            item = dict(channel_id=channel_id, read_id=read_id, name=label, unit=unit)
            if origin in IDS:
                index = review_device(origin, read_id)
                if index is not None:
                    item.update(device=index, device_name=review_devices(origin)[index]['name'])
            channels.append(item)
            self.channels[channel_id] = (source, baseline, amplitude)
        self.catalog.append(dict(node_id=origin, name=name, channels=channels))

    def online_count(self, stamp):
        slot = int((stamp - self.started) // 900)
        return 5 if slot % 529 == 496 else 6 if slot % 173 in (152, 153) else 7

    def value(self, channel_id, stamp):
        if channel_id == -2:
            return 4 - (self.online_count(stamp) < 7)
        if channel_id == -3:
            return 3 - (self.online_count(stamp) < 6)
        if channel_id == -4:
            return self.online_count(stamp)
        if channel_id == -8:
            return round(100 * self.online_count(stamp) / len(IDS), 2)
        _, base, amplitude = self.channels[channel_id]
        days = (stamp - self.started) / DAY
        cycles = .6 * math.sin(days * math.tau + channel_id) + .3 * math.sin(days * math.tau / 5)
        cycles += .1 * math.cos(days * math.tau * 13 + channel_id)
        return round(base + amplitude * cycles, 2)

    def range(self, query, now):
        def iso(key, default):
            values = query.get(key)
            return datetime.fromisoformat(values[0].replace('Z', '+00:00')).timestamp() if values else default

        start = max(self.started - 30 * DAY, iso('desde', now - DAY))
        return start, min(now, iso('hasta', now))

    def source_at(self, channel_id, stamp):
        if channel_id in (81, 82, 83) and self.started - 19800 <= stamp < self.started - 14400:
            return 'nbiot'
        return self.channels[channel_id][0]

    def series(self, channel_ids, start, end):
        width = max(0, end - start)
        step = max(60, int(math.ceil(width / 959)))
        timestamps = list(range(math.ceil(start), math.floor(end) + 1, step))
        if timestamps and timestamps[-1] < end:
            timestamps.append(end)
        result = []
        for channel_id in channel_ids:
            if channel_id not in self.channels:
                continue
            if channel_id in (-8, -12, -13, -14):
                report = self.availability(start, end, server=channel_id in (-13, -14))
                field = 'coverage' if channel_id in (-12, -14) else 'percentage'
                points = [[bar['startMs']/1000, bar[field]] for bar in report['bars']]
            else:
                points = [[stamp, self.value(channel_id, stamp)] for stamp in timestamps]
            sources = {}
            previous = None
            for stamp, value in points:
                source = self.source_at(channel_id, stamp)
                if previous and source != previous:
                    sources[previous].append([stamp, None])
                sources.setdefault(source, []).append([stamp, value])
                previous = source
            result.append(dict(channel_id=channel_id, points=points, bucket_s=step, source_points=sources))
        return result

    def server_availability(self, start, end):
        # El ejemplo diario de la ficha incluye 7344 s sin monitorización y 8 s sin servicio.
        def elapsed(at, offset, duration):
            days, remainder = divmod(at - self.started - offset, DAY)
            return days * duration + min(remainder, duration)

        bars = []
        for i in range(96):
            left = start + i*(end-start)/96
            right = start + (i+1)*(end-start)/96
            gap = elapsed(right, 14400, 7344) - elapsed(left, 14400, 7344)
            down = elapsed(right, 50400, 8) - elapsed(left, 50400, 8)
            covered = right - left - gap
            bars.append(dict(startMs=left*1000, endMs=right*1000, coveredSeconds=covered,
                             availableSeconds=covered-down, coverage=100*covered/(right-left),
                             percentage=100*(covered-down)/covered if covered else None,
                             state='unknown' if not covered else 'available' if not down else
                                   'unavailable' if down == covered else 'interrupted'))
        covered = sum(bar['coveredSeconds'] for bar in bars)
        up = sum(bar['availableSeconds'] for bar in bars)
        return dict(percentage=100*up/covered if covered else None, bars=bars, coverage=100*covered/(end-start),
                    periodSeconds=end-start, coveredSeconds=covered)

    def availability(self, start, end, server=False):
        if end <= start:
            return dict(percentage=None, coverage=None, bars=[])
        if server:
            return self.server_availability(start, end)
        step = math.ceil((end-start)/96)
        count = len(IDS)
        bars = []
        observed = 0
        for offset in range(0, math.ceil(end-start), step):
            left = start + offset
            right = min(left+step, end)
            if right <= left:
                continue
            available = 0
            boundary = left
            while boundary < right:
                next_sample = min(right, boundary + 900)
                online = self.online_count(boundary)
                available += online * (next_sample-boundary)
                boundary = next_sample
            expected = count * (right-left)
            observed += available
            percentage = round(100 * available / expected, 2)
            bars.append(dict(startMs=left*1000, endMs=right*1000, percentage=percentage,
                             coverage=100, state='available' if percentage == 100 else 'unavailable' if percentage == 0 else 'interrupted',
                             availableNodeSeconds=available, expectedNodeSeconds=expected, coveredSeconds=right-left))
        return dict(percentage=round(100 * observed / (count*(end-start)), 2), coverage=100, bars=bars,
                    periodSeconds=end-start, coveredSeconds=sum(bar['coveredSeconds'] for bar in bars))

    def node_health(self, origin, now):
        # Los contadores y los eventos conservan su fecha mientras el simulador esté en marcha.
        reference = int(self.started)
        since = reference - 1500 if origin == 9 else reference - 7 * DAY
        report = dict(fault=0, reset_reason=1, boots=1, probes=0, reinits=0, resets=0, reboots=0,
                      counters_since=since, ago_s=now - reference + 120,
                      radio_boots_observed=0, radio_boots_since=since, radio_link_recovered_at=None)
        if origin == 9:
            report.update(fault=2, probes=6, reinits=3, resets=3, radio_boots_observed=3,
                          radio_recovery=dict(attempted_at=reference-210, verified_at=reference-200,
                                              cause='rx_silent', reset='boot_observed'),
                          radio_link_recovered_at=reference-150)
        return report

    def snapshot(self, now):
        nodes = []
        catalogs = []
        latest = []
        for node, record in zip(self.nodes, self.catalog, strict=False):
            origin = node['origin']
            transport = node['transport']
            source = 'lora' if transport == 'lora' else 'nbiot'
            hops = [origin, node['parent_id']] if transport != 'nbiot' else [origin]
            modem = dict(nbiot_state='up', mqtt_state='up', nbiot_csq=19, nbiot_ago_s=4, mqtt_ago_s=4,
                         relay_active=True) if origin == SUPER_NODE else {}
            nodes.append(dict(node, delivery_online=True, lora_route_online=transport == 'lora',
                              last_activity_at=now-4, datos_s=60, via_publisher=SUPER_NODE if transport == 'relay' else None,
                              rssi=-54-origin, snr=9.5-origin/12, health=self.node_health(origin, now), **modem,
                              observed_routes=[dict(source=source, path=hops, at=now-4, until=now+135)]))
            catalogs.append(dict(origin=origin, reads=[
                dict(id=channel['read_id'], name=channel['name'], unit=channel['unit']) for channel in record['channels']]))
            latest.append(dict(origin=origin, captured_ts=now-4, channels=[
                dict(read_id=channel['read_id'], value=self.value(channel['channel_id'], now-4))
                for channel in record['channels']]))
        return dict(state=dict(nodes=nodes, generated_at=now, service_online=True, lora_link=True,
                               mqtt_connected=True, gateway_duty_1h=self.value(-1, now)/100),
                    catalogs=catalogs, latest=dict(nodes=latest))

    def topology(self):
        endpoints = [dict(id=255, label='Gateway', role='gateway', online=True),
                     dict(id='cellular', label='Red celular', role='cellular', online=True)]
        nodes = [dict(id=node['origin'], label=node['name'], role=node['role'], online=True,
                      transport=node['transport'], cellular_observable=True,
                      lora_online=node['transport'] == 'lora',
                      via_publisher=SUPER_NODE if node['origin'] in RELAYED else None,
                      nbiot_state='up' if node['origin'] == SUPER_NODE else 'unknown',
                      mqtt_state='up' if node['origin'] == SUPER_NODE else 'unknown')
                 for node in self.nodes]
        edges = [
            {'from': node['origin'], 'to': 'cellular' if node['origin'] == SUPER_NODE else node['parent_id'],
             'transport': node['transport'], 'online': True, 'relation': 'observed'}
            for node in self.nodes
        ]
        return dict(nodes=endpoints + nodes, edges=edges)

    def locations(self, now):
        return dict(checked_at=now, nodes=[
            dict(node_id=node['origin'], device_uid=node['device_uid'], name=node['name'], status='fixed',
                 latitude=37.381 + .002 * index, longitude=-5.998 + .003 * (index % 3), captured_at=now)
            for index, node in enumerate(self.nodes)])

    def resources(self, now, server=False):
        cpu, memory, storage = (-9, -10, -11) if server else (-5, -6, -7)
        cores, memory_total, disk_total = (8, 64*10**9, 1000*10**9) if server else (4, 32*10**9, 500*10**9)
        memory_used = round(memory_total*self.value(memory, now)/100)
        disk_percent = self.value(storage, now)
        return (dict(measured_at=now, cpu_pct=self.value(cpu, now), cpu_cores=cores,
                     load_avg_1m=round((1.3 if server else 3.7) + .4 * math.sin((now-self.started)/60), 2), memory_total=memory_total, memory_used=memory_used),
                dict(total=disk_total, used=round(disk_total*disk_percent/100), percent=disk_percent))

    def readings_response(self, path, query, now):
        start, end = self.range(query, now)
        if path == '/api/datos/gateway/disponibilidad':
            return self.availability(start, end, server=query.get('equipo') == ['cloud'])
        if path == '/api/datos/gateway/recursos':
            metric = query.get('metrica', ['cpu'])[0]
            metrics = SERVER_METRICS if query.get('equipo') == ['cloud'] else GATEWAY_METRICS
            channel_id = next((row[0] for row in metrics if row[1] == metric), None)
            data = self.series([channel_id], start, end)
            return dict(points=[dict(timestamp=stamp*1000, value=value) for stamp, value in data[0]['points']] if data else [])
        channels = [int(value) for value in query.get('channels', [''])[0].split(',') if value.lstrip('-').isdigit()][:50]
        data = self.series(channels, start, end)
        if path == '/api/datos/csv':
            output = StringIO()
            table = csv.writer(output)
            table.writerow(['ts', 'node', 'device', 'measure', 'unit', 'value', 'via',
                            'node_id', 'read_id', 'active_from', 'active_to'])
            catalog = {ch['channel_id']: (node, ch) for node in self.catalog for ch in node['channels']}
            for row in data:
                node, channel = catalog[row['channel_id']]
                origin = node['node_id']
                device = channel.get('device_name', '')
                for stamp, value in row['points']:
                    table.writerow([datetime.fromtimestamp(stamp, timezone.utc).isoformat(), node['name'], device,
                                    channel['name'], channel['unit'], value, self.source_at(row['channel_id'], stamp),
                                    origin, channel['read_id'], '', ''])
            return output.getvalue()
        return dict(series=data)
