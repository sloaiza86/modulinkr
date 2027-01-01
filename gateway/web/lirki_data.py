"""Lecturas autorizadas del Gateway y del Servidor para las respuestas del chat."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math

from fastapi import HTTPException, Request

import commandapi
import dataapi
import netstatus
from assistant_sessions import SessionError
from cloud_client import CloudError


class Gateway:
    def snapshot(self):
        # La lectura y la ficha deben pertenecer al mismo equipo y a la misma versión del catálogo.
        with netstatus.read_snapshot() as db:
            catalogs = [dict(json.loads(row), origin=origin) for origin, row in db.execute(
                "SELECT origin_id, catalog_json FROM node_catalog ORDER BY origin_id")]
            return dict(state=netstatus.network_state(), catalogs=catalogs,
                        latest=netstatus.last_values(window_s=0, include_cloud=False))

    def channels(self):
        return dataapi.nodos(False, True)

    def statistics(self, ids, period):
        start, end = [datetime.fromtimestamp(t, timezone.utc).isoformat() for t in period]
        return dataapi.cloud_request('GET', 'measurements/statistics', params={
            'channels': ','.join(map(str, ids)), 'start': start, 'end': end})['series']

    def attempts(self, channel, period, analysis=False, before=None):
        start, end = [datetime.fromtimestamp(t, timezone.utc).isoformat() for t in period]
        params = dict(channel=channel, start=start, end=end, analysis=analysis, limit=12)
        if before:
            params['before'] = before
        return dataapi.cloud_request('GET', 'measurements/attempts', params=params)

    def signal_history(self, point, period, before):
        # Una observación periódica puede repetir la misma recepción directa.
        start, end = period
        with netstatus._conn() as db:
            rows = db.execute("""
                SELECT DISTINCT json_extract(n.value,'$.signal_at') AS captured,
                    json_extract(n.value,'$.rssi'), json_extract(n.value,'$.snr')
                FROM gateway_observations AS o, json_each(o.nodes) AS n
                WHERE o.ts >= ? AND o.ts < ? AND json_extract(n.value,'$.origin') = ?
                  AND json_extract(n.value,'$.device_uid') = ?
                  AND json_extract(n.value,'$.signal_at') >= ? AND json_extract(n.value,'$.signal_at') < ?
                ORDER BY captured DESC LIMIT 13
            """, (start, end+35, point['origin'], point['node']['device_uid'], start, before or end)).fetchall()
        return dict(samples=[dict(captured=t, rssi=rssi, snr=snr) for t, rssi, snr in rows[:12]],
                    next_before=rows[11][0] if len(rows) > 12 else None)

    def resources(self):
        import systemapi
        state = systemapi.supervisor.snapshot()
        return {'local':state['local'], 'cloud':state['cloud']}

    def control(self, origin):
        return commandapi.node_control(origin)

    def submit(self, target):
        headers = [(b'x-modulinkr-command', b'1')]
        for name, value in target['binding'].items():
            headers.append((('x-modulinkr-' + name).encode(), str(value).encode()))
        request = Request({'type': 'http', 'headers': headers})
        return commandapi.write_action(target['origin'], target['body'], request)


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def text(value):
    return ' '.join(value.split())[:100] if isinstance(value, str) else ''


def key_for(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


def inventory(gateway):
    try:
        snapshot = gateway.snapshot()
    except (OSError, HTTPException, json.JSONDecodeError):
        return []
    catalogs = {row['origin']: row for row in snapshot['catalogs']}
    latest = {row['origin']: row for row in snapshot['latest']['nodes']}
    points = []
    state = snapshot['state']
    service = state.get('service_online') is True and not state.get('observation_lost')
    for node in state['nodes']:
        origin = node['origin']
        if node.get('identity_blocked') or not 1 <= origin <= 254:
            continue
        catalog = catalogs.get(origin, {})
        name = text(node.get('name') or catalog.get('name')) or str(origin)
        base = dict(origin=origin, node=node)
        key = key_for(origin, node.get('device_uid'))
        label = dict(origin=origin, node=name)
        # Con la radio del Gateway caída, MQTT puede acreditar actividad, pero su silencio no prueba un fallo del nodo.
        observable = service and (state.get('lora_link') is True or
                                  (state.get('mqtt_connected') is True and node.get('delivery_online') is True))
        points.append(dict(**base, key=key, label=dict(**label, type='node'),
                           observed_at=state.get('generated_at'), observable=observable))
        tag = catalog.get('catalog_tag')
        if not tag or not node.get('device_uid') or catalog.get('device_uid') != node['device_uid']:
            continue
        sample = latest.get(origin, {})
        if sample.get('catalog_tag') != tag:
            sample = {}
        for direction in ('read', 'write'):
            for index, entry in enumerate(catalog.get(direction + 's', [])):
                if not entry.get('id'):
                    continue
                item = dict(**label, type=direction, name=text(entry.get('name') or entry.get('id')),
                            device=text(entry.get('device_name')), unit=text(entry.get('unit')))
                points.append(dict(**base, key=key_for(key, tag, direction, index, entry), label=item,
                                   entry=entry, index=index, sample=sample, tag=tag))
    return points


def options(points, origin):
    reading, action, pair, first = None, None, [], {}
    for point in sorted(points, key=lambda p: p['origin'] != origin):
        label = point['label']
        if label['type'] == 'write':
            action = action or label
        if label['type'] == 'read':
            reading = reading or label
            if label['unit'] and not pair:
                other = first.setdefault((label['name'].casefold(), label['unit']), label)
                if other['origin'] != label['origin'] and other['node'] != label['node']:
                    pair = [other, label]
        if pair and action:
            break
    return dict(reading=reading, pair=pair, action=action)


def reading(point, now):
    sample, entry, node = point['sample'], point['entry'], point['node']
    index = point['index']
    channels = sample.get('channels', [])
    current = channels[index] if index < len(channels) else {}
    value = current.get('value')
    captured = sample.get('captured_ts') or sample.get('t_last')
    previous_age = current.get('value_ago_s')
    if number(previous_age):
        captured = now - previous_age
    if (current.get('read_id') != entry['id'] or text(current.get('unit')) != text(entry.get('unit'))
            or not number(value) or not number(captured)
            or not 0 < captured <= now or (current.get('st_code') and not number(previous_age))):
        captured, value = None, None
    online = bool(node.get('delivery_online', node.get('online')))
    stale = bool(captured and (not online or number(previous_age) or now - captured >= (node.get('datos_s') or 0)))
    return dict(**point['label'], value=value, captured=captured, stale=stale, online=online,
                status=current.get('st_code'), source=sample.get('source'), seen=node.get('last_seen') or None)


def channels_for(gateway, points):
    catalog = {row['node_id']: row['channels'] for row in gateway.channels()}
    ids = []
    for point in points:
        entry = point['entry']
        matches = [c['channel_id'] for c in catalog.get(point['origin'], [])
                   if not c.get('previous') and c['read_id'] == entry['id']
                   and text(c.get('unit')) == text(entry.get('unit'))
                   and (c.get('device') is None or entry.get('device') is None or c['device'] == entry['device'])]
        if len(matches) != 1 or matches[0] in ids:
            raise SessionError('chat_data_unavailable', 503)
        ids.append(matches[0])
    return ids


def history(gateway, points, period, graph):
    if not 1 <= len(points) <= 4:
        raise SessionError('chat_selection', 422)
    ids = channels_for(gateway, points)
    series = {row['channel_id']: row for row in gateway.statistics(ids, period)}
    rows = []
    for cid, point in zip(ids, points):
        item = series.get(cid)
        if (not item or item['node_id'] != point['origin'] or item['read_id'] != point['entry']['id']
                or text(item.get('unit')) != point['label']['unit']):
            raise SessionError('chat_data_unavailable', 503)
        rows.append({**point['label'], **item})
    return dict(kind='statistics', rows=rows, channels=ids, period=period, graph=graph)


def alarms(request, gateway, points=None):
    if not request.state.identity_can_manage and 'alarms.view' not in request.state.ai_permissions:
        return []
    try:
        active = request.state.ai_alarms()
        if points is not None:
            if not active:
                return []
            matches = dict(zip(channels_for(gateway, points), (p['node'].get('device_uid') for p in points)))
            active = [item for item in active if item['condition'].get('channel_id') in matches and
                      item['condition'].get('device_uid') in (None, matches[item['condition']['channel_id']])]
        return [dict(name=text(row.get('name')), opened=row.get('opened_at')) for row in active[:25]]
    except (CloudError, HTTPException, SessionError, OSError):
        if points is None:
            raise SessionError('chat_data_unavailable', 503) from None
        return []


def resources(local, now, *, server=False):
    raw, disk = local.get('resources') or {}, local.get('disk') or {}
    def fresh(at):
        return number(at) and 0 <= now - at <= 90
    if server and not (local.get('connected') is True and local.get('current') is True
                       and fresh(local.get('checked_at')) and fresh(local.get('measured_at'))):
        return {}
    def percentage(used, total):
        if number(used) and number(total) and total > 0 and 0 <= used <= total:
            return 100 * used / total
    result = {}
    if fresh(raw.get('measured_at')):
        cpu = raw.get('cpu_pct')
        if number(cpu) and 0 <= cpu <= 100:
            result['cpu'] = cpu
        result['memory'] = percentage(raw.get('memory_used'), raw.get('memory_total'))
    if local.get('current') and disk.get('current') and fresh(disk.get('checked_at')):
        result['storage'] = percentage(disk.get('used'), disk.get('total'))
        if result['storage'] is None and number(disk.get('percent')) and 0 <= disk['percent'] <= 100:
            result['storage'] = disk['percent']
    return {k: v for k, v in result.items() if v is not None}


def point_page(gateway, point, mode, period, before=None):
    if mode == 'signal_history':
        page = gateway.signal_history(point, period, before)
        return dict(kind=mode, rows=[point['label']], period=period, **page)
    channel = channels_for(gateway, [point])[0]
    result = gateway.attempts(channel, period, analysis=mode == 'trend', before=before)
    if (result.get('channel_id') != channel or result.get('node_id') != point['origin']
            or result.get('read_id') != point['entry']['id']
            or text(result.get('unit')) != point['label']['unit']):
        raise SessionError('chat_changed')
    answer = dict(kind=mode, rows=[point['label']], period=period, channels=[channel])
    if mode == 'trend':
        answer['analysis'] = {key: result.get(key) for key in
            ('valid_count','average','deviation','slope_per_hour','outliers','last_outlier_at','last_outlier')}
    else:
        answer.update(samples=result['samples'], next_before=result.get('next_before'))
    return answer


def catalog(points, origins=(), offset=0):
    items, keys = [], []
    for point in points:
        if origins and point['origin'] not in origins:
            continue
        keys.append(point['key'])
        entry = point.get('entry') or {}
        row = dict(**point['label'], entry_id=entry.get('id'), device_id=entry.get('device'))
        if row['type'] == 'write':
            ui = entry.get('ui') or {}
            row.update(minimum=ui.get('min'), maximum=ui.get('max'), step=ui.get('step'),
                       options=[dict(label=text(o.get('label')), value=o.get('value')) for o in ui.get('options', [])])
        items.append(row)
    return dict(kind='catalog', rows=items[offset:offset+16], total=len(items), _catalog=key_for(keys),
                next_before=offset+16 if len(items) > offset+16 else None)


def topology(points, now):
    rows = []
    for point in points:
        node = point['node']
        routes = [dict(path=r['path'], source=r['source'], at=r['at'], current=r.get('until', 0) > now)
                  for r in node.get('observed_routes', []) if r.get('path') and r.get('at') and r['at'] <= now]
        rows.append(dict(**point['label'], online=node.get('delivery_online'), routes=routes,
                         parent=node.get('parent_id'), hops=node.get('hop_count'),
                         seen=node.get('last_activity_at') or node.get('last_seen')))
    return dict(kind='topology', rows=rows)


def _node_report(point):
    """Proyecta el último informe sin asignar gravedad ni confundir intentos con arranques."""
    node = point['node']
    source = node.get('health')
    if not isinstance(source, dict) or node.get('identity_verified') is False:
        return None

    now = point['observed_at']
    age = source.get('ago_s')
    report = {}
    if number(now) and number(age) and 0 <= age < now:
        report['reported_at'] = now - age

    for key in ('fault', 'radio_boots_observed', 'reboots', 'probes', 'reinits', 'resets'):
        count = source.get(key)
        if type(count) is int and count >= 0:
            report[key] = count

    # Se conserva el inicio de cada contador. El último informe no es una serie de eventos.
    event = source.get('radio_recovery')
    timestamps = {key: source.get(key) for key in ('radio_boots_since', 'counters_since', 'radio_link_recovered_at')}
    if isinstance(event, dict):
        timestamps['attempted_at'] = event.get('attempted_at')
    end = report.get('reported_at', now)
    for key, stamp in timestamps.items():
        if number(end) and number(stamp) and 0 < stamp <= end:
            report[key] = stamp
    return report if report.keys() - {'reported_at', 'counters_since', 'radio_boots_since'} else None


def health(points):
    rows = []
    online_count = offline_count = missing_reports = no_fault_count = 0
    for point in points:
        node = point['node']
        online = node.get('delivery_online', node.get('online'))
        if not point['observable'] or type(online) is not bool:
            online = None
        online_count += online is True
        offline_count += online is False
        report = _node_report(point)
        if not report:
            missing_reports += 1
        elif report.get('fault') == 0:
            no_fault_count += 1
        # En una consulta de red se agrupan las conexiones y se detallan los hechos registrados.
        events = report and any(report.get(key) for key in (
            'fault', 'radio_boots_observed', 'reboots', 'probes', 'reinits', 'resets', 'attempted_at',
            'radio_link_recovered_at'))
        if len(points) == 1 or online is False or events:
            rows.append(dict(**point['label'], online=online, report=report))
    return dict(kind='health', total=len(points), online_count=online_count, offline_count=offline_count,
                missing_reports=missing_reports, no_fault_count=no_fault_count, rows=rows)


def network(points, signal):
    rows = []
    for point in points:
        node = point['node']
        row = dict(**point['label'], online=node.get('delivery_online', node.get('online')),
                   seen=node.get('last_activity_at') or node.get('last_seen') or None)
        if signal:
            row.update(rssi=node.get('rssi'), snr=node.get('snr'), signal_at=node.get('signal_at'))
        rows.append(row)
    return rows
