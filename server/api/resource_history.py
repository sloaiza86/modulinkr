"""Consulta muestras de recursos con extremos originales y cortes de cobertura."""


RESOURCE_COLUMNS = {
    'cpu': 'cpu_pct',
    'memory': '100.0*memory_used/NULLIF(memory_total,0)',
    'storage': '100.0*disk_used/NULLIF(disk_total,0)',
}


def resource_samples(conn, channels, start, end):
    """Exporta las observaciones originales sin reducirlas a la resolución de la gráfica."""
    for node, table, source, name in ((255, 'gateway_resources', 'gateway', 'Gateway'),
                                      (0, 'public.cloud_resources', 'server', 'Servidor')):
        selected = [item for item in channels if item['node_id'] == node]
        if not selected:
            continue
        columns = ','.join(RESOURCE_COLUMNS[item['read_id']] for item in selected)
        with conn.cursor(name=f'csv_{source}') as cur:
            cur.itersize = 2000
            cur.execute(f"""SELECT measured_at,{columns} FROM {table}
                WHERE measured_at >= %s AND measured_at < %s ORDER BY measured_at, sample_id""", (start, end))
            for timestamp, *values in cur:
                for channel, value in zip(selected, values):
                    yield [timestamp.isoformat(), name, '', channel['name'], channel['unit'],
                           repr(float(value)) if value is not None else '', source, node, channel['read_id'], '', '']


def resource_series(cur, metric, start, end, source='gateway', maximum=2000):
    if metric not in RESOURCE_COLUMNS or source not in ('gateway','cloud') or not 0 < end-start <= 10*366*86400 or not 10 <= maximum <= 2000:
        raise ValueError('resource_query_invalid')
    table='gateway_resources' if source=='gateway' else 'public.cloud_resources'
    expression=RESOURCE_COLUMNS[metric]
    cur.execute('''WITH samples AS (
        SELECT sample_id,extract(epoch FROM measured_at)::double precision at,'''+expression+''' value
        FROM '''+table+''' WHERE measured_at>=to_timestamp(%s) AND measured_at<to_timestamp(%s)),
      previous AS (SELECT *,lag(at) OVER(ORDER BY at,sample_id) prev_at,lag(value) OVER(ORDER BY at,sample_id) prev_value FROM samples),
      groups AS (SELECT *,sum(CASE WHEN value IS NULL OR prev_value IS NULL OR at-prev_at>90 THEN 1 ELSE 0 END)
        OVER(ORDER BY at,sample_id) segment FROM previous),
      sizes AS (SELECT *,count(*) OVER () samples,max(segment) OVER () - 1 gaps,%s::int budget FROM groups),
      bands AS (SELECT *,
        CASE WHEN 4+5*gaps<=budget THEN segment ELSE 0 END section,
        CASE WHEN 4+5*gaps<=budget THEN (budget-5*gaps)/4 ELSE (budget+1)/8 END parts
        FROM sizes),
      buckets AS (SELECT *,least(parts-1,floor((at-%s)/%s*parts)) bucket FROM bands),
      ranked AS (SELECT *,
        row_number() OVER(PARTITION BY bucket,section ORDER BY value NULLS LAST,at,sample_id) low,
        row_number() OVER(PARTITION BY bucket,section ORDER BY value DESC NULLS LAST,at,sample_id) high,
        row_number() OVER(PARTITION BY bucket,section ORDER BY at,sample_id) first,
        row_number() OVER(PARTITION BY bucket,section ORDER BY at DESC,sample_id DESC) last
        FROM buckets)
      SELECT at,value,segment FROM ranked WHERE samples+gaps<=budget OR low=1 OR high=1 OR first=1 OR last=1
      ORDER BY at,sample_id''', (start,end,maximum,start,end-start))
    # Cada corte puede dividir una franja en dos y añade un separador.
    # Si hay demasiados cortes, se reserva un separador entre cada par de
    # muestras retenidas y se comprueba su tramo original antes de unirlas.
    rows=cur.fetchall()
    points=[]
    previous=None
    for at,value,segment in rows:
        at=float(at)*1000
        if previous is not None and segment!=previous[1] and at>previous[0]:
            points.append(dict(timestamp=(at+previous[0])/2,value=None))
        points.append(dict(timestamp=at,value=float(value) if value is not None else None))
        previous=(at,segment)
    return dict(points=points,source=source,unit='%',representation='minmax-original')
