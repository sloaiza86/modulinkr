"""Consultas de puntos de lectura reutilizables por los asistentes del despliegue."""
from dataclasses import dataclass

from .external_mqtt import catalog_points, catalog_rows

MAX_RANGE = 31 * 86400
MAX_RESULTS = 200


class QueryError(ValueError):
    """El código permite corregir la petición sin revelar datos de otro cliente."""


@dataclass(frozen=True)
class ReadAccess:
    points: frozenset[str]
    allow_history: bool


def reading_points(cursor):
    return catalog_points(catalog_rows(cursor), readings_only=True)


# El último intento fallido ha de conservarse aunque carezca de valor numérico.
# El índice en read_statuses pertenece al catálogo exacto de la muestra.
SAMPLES = """
    SELECT s.sample_id, s.ts, s.source, v.value,
           CASE WHEN jsonb_typeof(s.read_statuses -> %(position)s) = 'number'
                     AND (s.read_statuses ->> %(position)s) ~ '^[0-9]{1,3}$'
                THEN (s.read_statuses ->> %(position)s)::integer END AS status
    FROM samples s LEFT JOIN sample_values v
        ON v.sample_id = s.sample_id AND v.channel_id = %(channel_id)s
    WHERE s.origin = %(origin)s AND s.device_uid = %(device_uid)s
      AND s.catalog_tag = %(catalog_tag)s AND s.ts <= CURRENT_TIMESTAMP
"""
QUALITY = """
    SELECT *, CASE WHEN value IS NULL OR NOT (value > '-Infinity'::real AND value < 'Infinity'::real)
                       THEN 'error'
                   WHEN status IS NULL OR status > 255 THEN 'unknown'
                   WHEN (status & 15) <> 0 THEN 'error'
                   ELSE 'good' END AS quality
    FROM samples_in_scope
"""
ROWS = """
    SELECT sample_id, extract(epoch FROM ts)::bigint, source, status, quality,
           CASE WHEN quality = 'good' THEN value END,
           extract(epoch FROM CURRENT_TIMESTAMP)::bigint
    FROM readings ORDER BY ts DESC, sample_id DESC LIMIT %(count)s
"""
SUMMARY = """
    SELECT count(*), count(*) FILTER (WHERE quality = 'good'),
           min(value) FILTER (WHERE quality = 'good'),
           max(value) FILTER (WHERE quality = 'good'),
           avg(value::double precision) FILTER (WHERE quality = 'good')
    FROM readings
"""


class ReadingQueries:
    """Usa una misma instantánea para resolver el catálogo y consultar las muestras."""

    def __init__(self, cursor, access: ReadAccess):
        self.cursor = cursor
        self.access = access
        self.points = {k: v for k, v in reading_points(cursor).items() if k in access.points}

    def list_nodes(self):
        nodes = {p['origin']: p['node_name'] for p in self.points.values()}
        return {'nodes': [dict(node_id=node, name=name) for node, name in sorted(nodes.items())]}

    def _network(self, node_id, signal):
        nodes = {p['origin']: p for p in self.points.values() if node_id is None or node_id == p['origin']}
        if node_id is not None and not nodes:
            raise QueryError('node_unavailable')
        result = []
        if nodes:
            self.cursor.execute("""SELECT extract(epoch FROM CURRENT_TIMESTAMP)::bigint,
                    extract(epoch FROM observed_at)::bigint, valid_until >= CURRENT_TIMESTAMP, nodes
                FROM node_availability_observations WHERE observed_at <= CURRENT_TIMESTAMP
                ORDER BY observed_at DESC, sample_id DESC LIMIT 1""")
            now, at, current, observations = self.cursor.fetchone() or (None, None, False, [])
            observed = {(row.get('origin'), row.get('device_uid')): row for row in observations}
            for origin, point in sorted(nodes.items()):
                # Un número reutilizado por otro equipo no da acceso a sus observaciones.
                entry = observed.get((origin, point['device_uid']), {})
                row = dict(node_id=origin, name=point['node_name'], observed_at=at if entry else None,
                           observation_current=bool(current and entry))
                if signal:
                    seen = entry.get('signal_at')
                    valid = type(seen) is int and 0 < seen <= at
                    row.update(captured_at=seen if valid else None, age_seconds=now-seen if valid else None,
                               rssi_dbm=entry.get('rssi') if valid else None,
                               snr_db=entry.get('snr') if valid else None)
                else:
                    value = entry.get('available') if current else None
                    row.update(state='online' if value is True else 'offline' if value is False else 'unknown',
                               last_seen=entry.get('last_seen'))
                result.append(row)
        return result

    def get_network_status(self, node_id=None):
        rows = self._network(node_id, False)
        totals = {state: sum(row['state'] == state for row in rows) for state in ('online', 'offline', 'unknown')}
        return dict(nodes=rows, total=len(rows), **totals)

    def get_lora_signal(self, node_id=None):
        return dict(nodes=self._network(node_id, True))

    def list_points(self, node_id=None):
        return {'points': [dict(point_key=p['key'], node_id=p['origin'], device=p['device'],
                                device_name=p['device_name'], reading_id=p['entry_id'],
                                name=p['name'], unit=p['unit'])
                           for p in self.points.values() if node_id is None or node_id == p['origin']]}

    def get_latest_reading(self, point_key):
        return self._query(point_key, 'latest')

    def get_measurement_history(self, point_key, start, end, limit=100, before=None):
        return self._query(point_key, 'history', start, end, limit, before)

    def get_measurement_statistics(self, point_key, start, end):
        return self._query(point_key, 'statistics', start, end)

    def _query(self, key, mode, start=None, end=None, limit=1, before=None):
        point = self.points.get(key)
        if not point:
            raise QueryError('point_unavailable')
        result = dict(point_key=key, unit=point['unit'])
        sql = SAMPLES
        params = dict(point)
        if mode != 'latest':
            if not self.access.allow_history:
                raise QueryError('history_forbidden')
            if (type(start) is not int or type(end) is not int or not 0 <= start < end <= 4294967296
                    or end - start > MAX_RANGE):
                raise QueryError('invalid_time_range')
            params.update(start=start, end=end)
            result.update(start=start, end=end)
            sql += ' AND s.ts >= to_timestamp(%(start)s) AND s.ts < to_timestamp(%(end)s)'
        if mode == 'history':
            if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
                raise QueryError('invalid_limit')
            if before is not None:
                if (len(before) != 2 or any(type(v) is not int for v in before)
                        or not start <= before[0] < end or not 0 < before[1] < 2**63):
                    raise QueryError('invalid_cursor')
                params.update(ts=before[0], row=before[1])
                sql += ' AND (s.ts,s.sample_id) < (to_timestamp(%(ts)s),%(row)s)'
        params['count'] = limit + 1 if mode == 'history' else 1
        query = 'WITH samples_in_scope AS (' + sql + '), readings AS (' + QUALITY + ')'
        self.cursor.execute(query + (SUMMARY if mode == 'statistics' else ROWS), params)
        if mode == 'statistics':
            total, valid, low, high, mean = self.cursor.fetchone()
            return dict(result, sample_count=total, valid_count=valid, minimum=low, maximum=high, average=mean)
        rows = self.cursor.fetchall()
        values = [dict(captured_at=ts, age_seconds=now-ts, source=source, status=status,
                       quality=quality, value=value) for _, ts, source, status, quality, value, now in rows[:limit]]
        if mode == 'latest':
            return dict(result, reading=values[0] if values else None)
        next_page = [rows[limit-1][1], rows[limit-1][0]] if len(rows) > limit else None
        return dict(result, readings=values, next_before=next_page)
