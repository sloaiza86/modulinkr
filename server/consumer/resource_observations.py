"""Valida recursos y observaciones del despliegue antes de confirmar MQTT."""
from datetime import datetime, timezone
import json
import math
import time
import uuid
import identity_ingest


def resource_values(row):
    try:
        sample_id = str(uuid.UUID(row['sample_id']))
        timestamp = row['measured_at']
        if type(timestamp) not in (int, float) or not math.isfinite(timestamp) or not 1577836800 <= timestamp <= time.time()+300:
            raise ValueError('Fecha de recursos inválida')
        cpu, interval = row.get('cpu_pct'), row.get('cpu_interval_s')
        if (cpu is None) != (interval is None) or cpu is not None and (type(cpu) not in (int,float) or not math.isfinite(cpu) or not 0 <= cpu <= 100 or type(interval) not in (int,float) or not math.isfinite(interval) or interval <= 0):
            raise ValueError('CPU inválida')
        values = []
        for key in ('memory', 'disk'):
            total, used = row.get(key+'_total'), row.get(key+'_used')
            if (total is None) != (used is None) or total is not None and (type(total) is not int or type(used) is not int or not 0 <= used <= total or not 0 < total < 2**63):
                raise ValueError('Capacidad inválida')
            values.extend((total,used))
        return (sample_id, datetime.fromtimestamp(timestamp,timezone.utc),cpu,interval,*values)
    except (KeyError,TypeError,AttributeError,OverflowError) as error:
        raise ValueError('Muestra de recursos inválida') from error


def insert_resource(cur, table, row):
    if table not in ('cloud_resources', 'gateway_resources'):
        raise ValueError('Destino de recursos inválido')
    cur.execute('INSERT INTO '+table+'(sample_id,measured_at,cpu_pct,cpu_interval_s,memory_total,memory_used,disk_total,disk_used) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING', resource_values(row))


def process_gateway(db, payload):
    rows = payload.get('gateway_observations')
    if not isinstance(rows,list) or not 1 <= len(rows) <= 100:
        raise ValueError('Lote de observaciones inválido')
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get('resources'),dict):
            raise ValueError('Observación inválida')
        resource_values(row['resources'])
        at, until = row.get('ts'), row.get('valid_until')
        if type(at) not in (int,float) or type(until) not in (int,float) or not math.isfinite(at) or not math.isfinite(until) or not 0 < until-at <= 35.001 or at != row['resources']['measured_at']:
            raise ValueError('Vigencia de observación inválida')
        nodes = row.get('nodes')
        if not isinstance(nodes,list) or len(nodes)>254:
            raise ValueError('Población inválida')
        seen=set()
        for node in nodes:
            if not isinstance(node,dict) or 'available' not in node:
                raise ValueError('Nodo observado inválido')
            origin,uid = node.get('origin'),node.get('device_uid')
            if type(origin) is not int or not 1<=origin<=254 or origin in seen or type(node.get('available')) not in (bool,type(None)) or uid is not None and not identity_ingest.valid_uid(uid):
                raise ValueError('Nodo observado inválido')
            for field in ('last_seen', 'signal_at'):
                if field in node and (type(node[field]) is not int or not 0 < node[field] <= at):
                    raise ValueError('invalid_observation_time')
            for field in ('rssi', 'snr'):
                if field in node and ('signal_at' not in node or type(node[field]) not in (int, float)
                                      or not -1000 < node[field] < 1000):
                    raise ValueError('invalid_signal_observation')
            seen.add(origin)
    conn=identity_ingest.scoped(db,payload['deployment_id'])
    with conn.cursor() as cur:
        for row in rows:
            insert_resource(cur,'gateway_resources',row['resources'])
            cur.execute('INSERT INTO node_availability_observations(sample_id,observed_at,valid_until,nodes,expected_nodes,known_nodes,available_nodes) VALUES(%s,%s,%s,%s::jsonb,%s,%s,%s) ON CONFLICT DO NOTHING',
                        (row['resources']['sample_id'],datetime.fromtimestamp(row['ts'],timezone.utc),datetime.fromtimestamp(row['valid_until'],timezone.utc),json.dumps(row['nodes']),len(row['nodes']),sum(type(node['available']) is bool for node in row['nodes']),sum(node['available'] is True for node in row['nodes'])))
    conn.commit()
