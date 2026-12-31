"""Persistencia idempotente de cambios del gateway en su despliegue."""
import time
from datetime import datetime, timezone
import identity_ingest


def process(db, payload):
    if 'operational_events' in payload:
        from operational_events_ingest import process
        return process(db, payload)
    if 'gateway_observations' in payload:
        from resource_observations import process_gateway
        return process_gateway(db, payload)
    rows = payload.get('gateway_metrics')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError('Lote de métricas inválido')
    values = []
    latest_ts = time.time() + 300
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('gateway_metric_invalid')
        event_id, ts, duty = (row.get(k) for k in ('id','ts','duty_pct'))
        counts = [row.get(k) for k in ('online_lora','online_nbiot','online_total')]
        if (type(event_id) is not int or not 1 <= event_id <= 0x7FFFFFFFFFFFFFFF
                or type(ts) not in (int, float) or not 1577836800 <= ts <= latest_ts
                or type(duty) not in (int, float) or not 0 <= duty <= 100
                or any(type(n) is not int or not 0<=n<=254 for n in counts)
                or not max(counts[:2])<=counts[2]<=sum(counts[:2])):
            raise ValueError('Métrica de gateway inválida')
        values.append((event_id,datetime.fromtimestamp(ts,timezone.utc),duty,*counts))
    conn=identity_ingest.scoped(db,payload['deployment_id'])
    with conn.cursor() as cur:
        cur.executemany('INSERT INTO gateway_metrics(event_id,ts,duty_pct,online_lora,online_nbiot,online_total) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',values)
    conn.commit()
