"""Persiste eventos inmutables por identidad de despliegue sin duplicar entregas."""
import json
import math
import re
import time
from datetime import datetime, timezone

FIELDS = frozenset(('operation_id', 'action_key', 'action_fingerprint', 'device',
    'state', 'previous', 'current', 'transport', 'publisher', 'path', 'value',
    'modbus_status', 'exception', 'reason', 'planned', 'boot_id', 'session',
    'name', 'node_name', 'kind', 'unit', 'version', 'config_hash', 'source_at'))
NESTED_FIELDS = frozenset(('fault','reset_reason','boots','probes','reinits','resets','reboots',
    'counters_since','transport','publisher','path','report_id','phase','cause','missing','total'))

def safe_details(value):
    if isinstance(value, dict):
        return not (set(value) - NESTED_FIELDS) and all(safe_details(item) for item in value.values())
    if isinstance(value, list):
        return all(safe_details(item) for item in value)
    return value is None or type(value) in (str, int, float, bool)

CODE = re.compile(r'^[a-z][a-z0-9_.-]{0,95}$')


def parse_events(payload, now=None):
    now = time.time() if now is None else now
    rows = payload.get('operational_events')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError('Lote de eventos inválido')
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Evento inválido')
        identifier, uid = row.get('event_id'), row.get('device_uid')
        at, observed = row.get('occurred_at'), row.get('observed_at')
        origin, code, source, level = (row.get(key) for key in ('origin', 'code', 'source', 'level'))
        details = row.get('data')
        if (not isinstance(identifier, str) or not re.fullmatch('[0-9a-f]{32}', identifier)
                or type(origin) is not int or not 1 <= origin <= 255
                or uid is not None and (not isinstance(uid, str) or not re.fullmatch('[0-9a-f]{12}', uid))
                or any(type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= now + 300 for value in (at, observed))
                or any(not isinstance(value, str) or not CODE.fullmatch(value) for value in (code, source))
                or level not in ('info', 'warning', 'error', 'debug') or not isinstance(details, dict)
                or set(details) - FIELDS or not all(safe_details(value) for value in details.values())):
            raise ValueError('Metadatos de evento inválidos')
        blob = json.dumps(details, allow_nan=False, ensure_ascii=False)
        if len(blob.encode()) > 16384:
            raise ValueError('Evento demasiado grande')
        result.append((identifier, datetime.fromtimestamp(at, timezone.utc),
                       datetime.fromtimestamp(observed, timezone.utc), origin, uid, code, level, source, blob))
    return result


def process(db, payload):
    import identity_ingest
    values = parse_events(payload)
    conn = identity_ingest.scoped(db, payload['deployment_id'])
    with conn.cursor() as cur:
        cur.execute('SELECT public.ensure_modulinkr_events(%s)', (payload['deployment_id'],))
        cur.executemany('INSERT INTO operational_events '
            '(event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data) '
            'VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT(event_id) DO NOTHING', values)
    conn.commit()
