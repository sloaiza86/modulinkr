"""Consultas locales del histórico con el contrato REST del despliegue."""
from __future__ import annotations

import csv
import io
import logging
import time
import sys
from pathlib import Path
from datetime import datetime, timezone

import anyio
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from .context import connection as _conn, principal
from .errors import ApiError
from .history_gaps import separated_buckets
from .history_labels import csv_text, label_channel_devices, reading_labels
from .identities import PERMISSIONS
from .reading_queries import MAX_RANGE, QUALITY

LOG = logging.getLogger('modulinkr.api.data')
MAX_POINTS_CAP = 2000
CSV_MAX_ROWS = 500_000
QUARANTINE_REASONS = {'unknown_node', 'no_channels', 'length_mismatch', 'identity_conflict'}
router = APIRouter()

try:
    import node_locations
except ModuleNotFoundError as error:
    if error.name != 'node_locations':
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'gateway/pi-service'))
    import node_locations


@router.get('/locations')
def locations():
    conn = _conn()
    try:
        with conn, conn.cursor() as cur:
            # La posición usa el número actual y conserva la huella de su captura.
            cur.execute('''SELECT n.node_id,n.name,n.device_uid,c.location,
                p.latitude,p.longitude,p.captured_at,p.catalog_tag,
                EXISTS(SELECT 1 FROM identity_incidents i WHERE i.origin=n.node_id
                       AND i.kind='node_conflict'),
                CASE WHEN c.device_uid IS NULL THEN g.catalog_json -> 'location' END
                FROM nodes n LEFT JOIN node_location_configs c ON c.device_uid=n.device_uid AND c.origin=n.node_id
                LEFT JOIN node_locations p ON p.device_uid=n.device_uid AND p.origin=n.node_id
                LEFT JOIN identity_catalogs g ON g.device_uid=p.device_uid AND g.tag=p.catalog_tag
                WHERE n.device_uid IS NOT NULL ORDER BY n.node_id''')
            now = time.time()
            items = []
            for origin, name, uid, location, latitude, longitude, captured_at, tag, conflict, gps_location in cur.fetchall():
                position = None if captured_at is None else dict(latitude=latitude, longitude=longitude, captured_at=captured_at, catalog_tag=tag)
                result = node_locations.present_verified_location(location, position, now, conflict=conflict,
                                                                  gps_location=gps_location)
                items.append(dict(node_id=origin, device_uid=uid, name=name, **result))
            return dict(checked_at=now, nodes=items)
    except HTTPException:
        raise
    except Exception:
        LOG.exception('event=locations.query_failed')
        raise ApiError(503, 'locations_unavailable') from None
    finally:
        conn.close()


class ClosingStreamingResponse(StreamingResponse):
    def __init__(self, iterator, **kwargs):
        self.iterator = iterator
        super().__init__(iterator, **kwargs)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # El cursor debe volver al pool aunque la conexión HTTP se interrumpa tras enviar cabeceras.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(self.iterator.close)


def _quarantine_can_delete(cur):
    if 'quarantine.delete' not in PERMISSIONS.get(principal().purpose, ()):
        return False
    cur.execute("SELECT has_table_privilege(current_user, 'quarantine', 'DELETE')")
    return bool(cur.fetchone()[0])


def _quarantine_summary(cur):
    """Cuenta registros retenidos, también de orígenes todavía sin alta."""
    cur.execute(
        """SELECT q.origin, n.name, q.reason, count(*)
           FROM quarantine q LEFT JOIN nodes n ON n.node_id = q.origin
           GROUP BY q.origin, n.name, q.reason ORDER BY q.origin, q.reason""")
    nodes, reasons = {}, {}
    for origin, name, reason, count in cur.fetchall():
        node = nodes.setdefault(origin, {"origin": origin, "name": name, "count": 0})
        node["count"] += count
        reasons[reason] = reasons.get(reason, 0) + count
    return {"total": sum(reasons.values()), "node_count": len(nodes),
            "nodes": list(nodes.values()), "reasons": reasons}


def _read_quarantine(origin=0, reason="", limit=50, offset=0, summary_only=False):
    if reason and reason not in QUARANTINE_REASONS:
        raise ApiError(400, "quarantine_reason_invalid")
    conn = _conn()
    try:
        # Una misma instantánea evita mezclar recuentos con una materialización concurrente.
        conn.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with conn, conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = '5s'")
            result = _quarantine_summary(cur)
            result["can_delete"] = _quarantine_can_delete(cur)
            if not summary_only:
                where = "(%s = 0 OR q.origin = %s) AND (%s = '' OR q.reason = %s)"
                filters = (origin, origin, reason, reason)
                cur.execute("SELECT count(*) FROM quarantine q WHERE " + where, filters)
                count = cur.fetchone()[0]
                offset = min(offset, ((count - 1) // limit) * limit) if count else 0
                cur.execute(
                    """SELECT q.quarantine_id, q.origin, n.name, q.ts, q.seq,
                              q.source, q.v, q.reason, q.received_at
                       FROM quarantine q LEFT JOIN nodes n ON n.node_id = q.origin
                       WHERE """ + where + " ORDER BY q.ts DESC, q.quarantine_id DESC LIMIT %s OFFSET %s",
                    (*filters, limit, offset))
                result.update(filtered_count=count, offset=offset, limit=limit, items=[
                    {"id": str(qid), "origin": nid, "name": name,
                     "ts": _catalog_date(ts), "seq": seq, "source": source,
                     "values": values, "reason": reason,
                     "received_at": _catalog_date(received)}
                    for qid, nid, name, ts, seq, source, values, reason, received in cur.fetchall()])
            result["checked_at"] = datetime.now(timezone.utc).isoformat()
            return result
    except HTTPException:
        raise
    except Exception:
        LOG.exception("event=quarantine.query_failed")
        raise ApiError(503, "quarantine_unavailable") from None
    finally:
        conn.close()


@router.get("/quarantine/summary")
def quarantine_summary():
    return _read_quarantine(summary_only=True)


@router.get("/quarantine/records")
def quarantine_records(origin: int = Query(0, ge=0, le=254), reason: str = "",
               limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=10_000_000)):
    return _read_quarantine(origin, reason, limit, offset)


def _parse_range(start: str, end: str) -> tuple[datetime, datetime]:
    """Rango en ISO 8601 (el frontend manda UTC). Valida orden y formato."""
    try:
        t0 = datetime.fromisoformat(start.replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError as e:
        raise ApiError(400, "time_range_invalid") from e
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=timezone.utc)
    if t1.tzinfo is None:
        t1 = t1.replace(tzinfo=timezone.utc)
    if t1 <= t0:
        raise ApiError(400, "time_range_invalid")
    return t0, t1


def _parse_channels(channels: str) -> list[int]:
    try:
        ids = [int(x) for x in channels.split(",") if x.strip()]
    except ValueError as e:
        raise ApiError(400, "channels_invalid") from e
    # Tope pensado para el modo "por medida" del visor (una medida en
    # muchos nodos a la vez); por encima, ni el gráfico se lee ni tiene
    # sentido la consulta.
    if not ids or len(ids) > 50 or any(value == 0 or abs(value) > 9223372036854775807 for value in ids):
        raise ApiError(400, "channels_invalid")
    return ids


def _catalog_date(value):
    return value.isoformat() if value is not None else None


def _replacement_lineage(cur, node_ids):
    if not node_ids:
        return {}, []
    cur.execute(
        """WITH physical AS (
               SELECT origin AS node_id, retired_uid AS previous_uid, replacement_uid AS device_uid,
                      cutoff_at AS confirmed_at, replacement_id AS position
               FROM identity_node_replacements WHERE origin = ANY(%s::smallint[])
           ), revisions AS (
               SELECT node_id, revision, device_uid, credentials_complete, created_at,
                      lag(revision) OVER ordered AS previous_revision,
                      lag(device_uid) OVER ordered AS previous_uid
               FROM modulinkr_configuration.node_config_revisions
               WHERE deployment_id = %s AND node_id = ANY(%s::smallint[])
                 AND NOT EXISTS (SELECT 1 FROM physical WHERE physical.node_id = node_config_revisions.node_id)
                 AND NOT EXISTS (SELECT 1 FROM modulinkr_configuration.node_activation_changes h
                    WHERE h.deployment_id=node_config_revisions.deployment_id
                      AND h.node_id=node_config_revisions.node_id AND NOT h.active
                      AND h.changed_at <= extract(epoch FROM node_config_revisions.created_at) + 1)
               WINDOW ordered AS (PARTITION BY node_id ORDER BY revision)
           ), confirmed AS (
               SELECT node_id, previous_uid, device_uid, confirmed_at, position FROM physical
               UNION ALL
               SELECT node_id, previous_uid, device_uid, created_at, revision
               FROM revisions
               WHERE credentials_complete AND previous_revision = revision - 1 AND previous_uid <> device_uid
           )
           SELECT node_id, previous_uid, device_uid, confirmed_at FROM confirmed
           ORDER BY node_id, position""",
        (sorted(node_ids), principal().deployment_id, sorted(node_ids)))
    replacements = cur.fetchall()
    roots = {}

    def root(key):
        while roots[key] != key:
            roots[key] = roots[roots[key]]
            key = roots[key]
        return key

    for node_id, previous_uid, uid, _ in replacements:
        previous, current = (node_id, previous_uid), (node_id, uid)
        roots.setdefault(previous, previous)
        roots.setdefault(current, current)
        roots[root(current)] = root(previous)
    return {key: root(key)[1] for key in roots}, replacements


def _unify_channels(cur, channels):
    channels_by_id = {channel["channel_id"]: channel for channel in channels}
    if not channels_by_id:
        return []
    cur.execute(
        """SELECT device_uid, origin, channel_ids, catalog_json->'reads'
           FROM identity_catalogs WHERE channel_ids && %s::bigint[]""",
        (list(channels_by_id),))
    fields = ("device", "slave_id", "function", "address", "count", "type", "byte_order", "scale", "offset")
    definitions = {}
    ambiguous = set()
    matching_origin = set()
    documented = set()
    simultaneous = []
    for uid, origin, assigned_channels, reads in cur.fetchall():
        simultaneous.append(assigned_channels)
        for position, channel_id in enumerate(assigned_channels):
            stored = channels_by_id.get(channel_id)
            if stored is None:
                continue
            reading = reads[position] if isinstance(reads, list) and position < len(reads) else None
            # Una renumeración conserva el canal. Se exige un catálogo del número actual
            # y que todos los demás acrediten el mismo equipo y la misma lectura.
            if origin == stored["node_id"]:
                matching_origin.add(channel_id)
            if not uid or not isinstance(reading, dict):
                ambiguous.add(channel_id)
                continue
            descriptor = tuple(reading.get(field) for field in fields)
            definition = uid, descriptor
            if (reading.get("id") == stored["read_id"] and reading.get("name") == stored["name"]
                    and all(type(reading.get(field)) is int for field in
                            ("device", "slave_id", "function", "address", "count", "byte_order"))
                    and isinstance(reading.get("type"), str)
                    and all(type(reading.get(field)) in (float, int) for field in ("scale", "offset"))):
                documented.add(channel_id)
            if any(value is not None and type(value) not in (int, float, str) for value in descriptor):
                ambiguous.add(channel_id)
            elif definitions.setdefault(channel_id, definition) != definition:
                ambiguous.add(channel_id)

    ambiguous.update(channels_by_id.keys() - matching_origin)
    nodes_with_multiple_devices = set()
    first_devices = {}
    for channel_id, (uid, descriptor) in definitions.items():
        if channel_id not in ambiguous and None not in descriptor:
            node_id = channels_by_id[channel_id]["node_id"]
            if first_devices.setdefault(node_id, uid) != uid:
                nodes_with_multiple_devices.add(node_id)
    lineage, replacements = _replacement_lineage(cur, nodes_with_multiple_devices)
    replacements_by_node = {}
    for node_id, _, uid, when in replacements:
        replacements_by_node.setdefault(node_id, []).append((uid, when))

    keys = {}
    for channel in channels:
        node_id, cid = channel["node_id"], channel["channel_id"]
        if cid in ambiguous:
            continue
        uid, descriptor = definitions[cid]
        unit = {"C": "°C", "%RH": "% HR"}.get(channel["unit"], channel["unit"])
        complete = None not in descriptor
        identity = lineage.get((node_id, uid), uid) if complete else uid
        key = (node_id, unit, identity, descriptor)
        # Los catálogos incompletos conservan la coincidencia estricta de nombre e identificador.
        keys[cid] = key if cid in documented else (*key, channel["read_id"], channel["name"])

    # Si dos lecturas compartieron registro, solo se unen las versiones del mismo
    # identificador. Si también coincidió el identificador, no se puede atribuir la serie.
    simultaneous.append([c["channel_id"] for c in channels if not c["previous"]])
    shared = set()
    indistinguishable = set()
    for assigned in simultaneous:
        seen = {}
        for cid in assigned:
            key = keys.get(cid)
            if key is None:
                continue
            read_id = channels_by_id[cid]["read_id"]
            if key in seen:
                shared.add(key)
                if read_id in seen[key]:
                    indistinguishable.add((key, read_id))
            seen.setdefault(key, set()).add(read_id)

    groups = {}
    for channel in channels:
        cid = channel["channel_id"]
        key = keys.get(cid)
        if key in shared:
            key = (key, channel["read_id"])
        if key is None or key in indistinguishable:
            key = (cid,)
        groups.setdefault(key, []).append(channel)

    result = []
    for members in groups.values():
        representative = max(members, key=lambda c: (
            not c["previous"], datetime.fromisoformat(c["active_from"]), c["channel_id"]))
        channel = dict(representative)
        channel["channel_ids"] = [c["channel_id"] for c in members]
        channel["active_from"] = min((c["active_from"] for c in members),
                                     key=lambda value: datetime.fromisoformat(value))
        if channel["previous"]:
            channel["active_to"] = max((c["active_to"] for c in members),
                                       key=lambda value: datetime.fromisoformat(value))
        if len(members) > 1:
            devices = {definitions[c["channel_id"]][0] for c in members}
            if len(devices) > 1:
                recorded = {when for uid, when in replacements_by_node[channel["node_id"]] if uid in devices}
                channel["replacement_confirmations"] = [_catalog_date(when) for when in sorted(recorded)]
        result.append(channel)
    return result


def _resolve_channels(cur, ids, unify):
    cur.execute(
        """SELECT c.channel_id, c.node_id, c.read_id, c.name, c.unit,
                  c.active_from, c.active_to FROM channels c
           WHERE c.channel_id = ANY(%s)
           ORDER BY c.active_from DESC, c.channel_id DESC""", (ids,))
    selected = cur.fetchall()
    found = {row[0] for row in selected}
    for cid in ids:
        if cid not in found:
            raise ApiError(404, "channel_not_found")
    rows = selected
    if unify:
        cur.execute(
            """SELECT DISTINCT c.channel_id, c.node_id, c.read_id, c.name, c.unit,
                      c.active_from, c.active_to
               FROM channels c JOIN channels selected
                 ON c.node_id = selected.node_id
                AND CASE c.unit WHEN %s THEN %s WHEN %s THEN %s ELSE c.unit END
                    IS NOT DISTINCT FROM
                    CASE selected.unit WHEN %s THEN %s WHEN %s THEN %s ELSE selected.unit END
               WHERE selected.channel_id = ANY(%s)
               ORDER BY c.active_from DESC, c.channel_id DESC""",
            ("C", "°C", "%RH", "% HR", "C", "°C", "%RH", "% HR", ids))
        rows = cur.fetchall()
    channels = [{"channel_id": cid, "node_id": nid, "read_id": rid,
                 "name": name, "unit": unit, "active_from": _catalog_date(start),
                 "active_to": _catalog_date(end), "previous": end is not None,
                 "channel_ids": [cid]}
                for cid, nid, rid, name, unit, start, end in rows]
    channels = _unify_channels(cur, channels) if unify else channels
    aliases = {cid: channel for channel in channels for cid in channel["channel_ids"]}
    result = []
    seen = set()
    for cid in ids:
        channel = aliases[cid]
        if channel["channel_id"] not in seen:
            result.append(channel)
            seen.add(channel["channel_id"])
    return result


GATEWAY_CHANNELS = (
    (-1, 'duty_pct', 'Duty cycle del gateway, última hora', '%'),
    (-2, 'online_lora', 'Nodos en línea por LoRa', 'nodos'),
    (-3, 'online_nbiot', 'Nodos en línea por NB-IoT', 'nodos'),
    (-4, 'online_total', 'Nodos en línea, total', 'nodos'),
    (-5, 'cpu', 'CPU del gateway', '%'),
    (-6, 'memory', 'Memoria del gateway', '%'),
    (-7, 'storage', 'Almacenamiento del gateway', '%'),
    (-8, 'availability', 'Disponibilidad de los nodos', '%'),
    (-12, 'coverage', 'Cobertura de monitorización del Gateway', '%'),
)


# El cero identifica al Servidor en el selector y deja libres los 254 números de nodo.
SERVER_CHANNELS = (
    (-9, 'cpu', 'CPU del Servidor', '%'),
    (-10, 'memory', 'Memoria del Servidor', '%'),
    (-11, 'storage', 'Almacenamiento del Servidor', '%'),
    (-13, 'availability', 'Disponibilidad del Servidor', '%'),
    (-14, 'coverage', 'Cobertura de monitorización del Servidor', '%'),
)


def _equipment_channels(node_id):
    metrics = SERVER_CHANNELS if node_id == 0 else GATEWAY_CHANNELS
    return [dict(channel_id=cid,channel_ids=[cid],node_id=node_id,read_id=rid,
                 name=name,unit=unit,active_from=None,active_to=None,previous=False,
                 interpolation='step') for cid,rid,name,unit in metrics]


def _activity_series(cur, ids, t0, t1, maximum):
    start = t0.timestamp()
    end = min(t1.timestamp(), time.time())
    # El estado anterior y los cambios simultáneos se ordenan antes de
    # situar el estado inicial en el límite izquierdo de la gráfica.
    # Si no caben todas las muestras se omiten las repeticiones de cada contador.
    # Solo se agrupan las series que aún exceden el límite. Por tramo se reservan
    # hasta cuatro puntos para la primera muestra, la última y los dos extremos.
    cur.execute("""WITH events AS (
        (SELECT * FROM gateway_metrics WHERE ts < %s AND %s ORDER BY ts DESC,event_id DESC LIMIT 1)
        UNION ALL
        SELECT * FROM gateway_metrics WHERE ts >= %s AND ts < %s
    ), ordered AS (
        SELECT greatest(extract(epoch FROM ts)::float8, %s) AS at,
               row_number() OVER w AS pos, duty_pct, online_lora, online_nbiot, online_total,
               online_lora IS DISTINCT FROM lag(online_lora) OVER w AS lora_change,
               online_nbiot IS DISTINCT FROM lag(online_nbiot) OVER w AS nbiot_change,
               online_total IS DISTINCT FROM lag(online_total) OVER w AS total_change
        FROM events WINDOW w AS (ORDER BY ts,event_id)
    ), sizes AS (
        SELECT *, %s - (max(at) OVER () < %s)::int AS budget, count(*) OVER () AS samples,
               count(*) FILTER (WHERE lora_change) OVER () AS lora_count,
               count(*) FILTER (WHERE nbiot_change) OVER () AS nbiot_count,
               count(*) FILTER (WHERE total_change) OVER () AS total_count
        FROM ordered
    ), points AS (
        SELECT channel, at, pos, value, budget,
               CASE WHEN samples <= budget OR changes <= budget THEN pos
                    ELSE least(budget / 4 - 1, floor((at - %s) / %s * (budget / 4))::bigint) END AS band
        FROM sizes CROSS JOIN LATERAL (VALUES
            (-1, duty_pct, true, samples),
            (-2, online_lora, lora_change, lora_count),
            (-3, online_nbiot, nbiot_change, nbiot_count),
            (-4, online_total, total_change, total_count)
        ) AS metric(channel,value,changed,changes)
        WHERE channel = ANY(%s::int[]) AND (samples <= budget OR changed)
    )
    SELECT channel, budget, min(ARRAY[pos,at,value]), max(ARRAY[pos,at,value]),
           min(ARRAY[value,pos,at]), max(ARRAY[value,pos,at])
    FROM points GROUP BY channel,budget,band""",
        (t0, start <= end, t0, t1, start, maximum, end, start, (t1 - t0).total_seconds(), ids))
    # La ordenación por posición o por valor conserva cada muestra completa.
    # Si un extremo coincide con un límite del tramo solo se emite una vez.
    chosen = {key: {} for key in ids}
    rows = cur.fetchall()
    extend = bool(rows) and rows[0][1] < maximum
    for key, _, first, last, low, high in rows:
        for pos, at, value in (first, last):
            chosen[key][pos] = [at, value, 0, 0]
        for value, pos, at in (low, high):
            chosen[key][pos] = [at, value, 0, 0]
    result = {}
    for key, samples in chosen.items():
        points = [samples[pos] for pos in sorted(samples)]
        if points and extend:
            points.append([end, points[-1][1], 0, 0])
        result[key] = points
    return result


def _equipment_series(cur, ids, t0, t1, resource_points=2000):
    selected = [c for node in (255, 0) for c in _equipment_channels(node) if c['channel_id'] in ids]
    if len(selected)!=len(set(ids)):
        raise ApiError(404,'gateway_metric_unknown')
    metric_ids = [c['channel_id'] for c in selected if c['channel_id'] >= -4]
    activity = _activity_series(cur, metric_ids, t0, t1, resource_points) if metric_ids else {}
    result=[]
    observations = {}
    for channel in selected:
        if channel['channel_id'] < -4:
            server = channel['node_id'] == 0
            if channel['read_id'] in ('availability','coverage'):
                from .availability_history import node_availability, server_availability
                if server not in observations:
                    query = server_availability if server else node_availability
                    observations[server] = query(cur, t0.timestamp(), t1.timestamp(), 96)
                field = 'coverage' if channel['read_id'] == 'coverage' else 'percentage'
                points = [[bar['startMs']/1000, bar[field], 0, 0] for bar in observations[server]['bars']]
            else:
                from .resource_history import resource_series
                observed = resource_series(cur, channel['read_id'], t0.timestamp(), t1.timestamp(), 'cloud' if server else 'gateway', resource_points)
                points = [[point['timestamp']/1000, point['value'], 0, 0] for point in observed['points']]
            result.append(dict(channel,bucket_s=0,points=points,source_points={('server' if server else 'gateway'): points}))
            continue
        points = activity[channel['channel_id']]
        result.append(dict(channel,bucket_s=0,points=points,source_points={'gateway':points}))
    return result


@router.get("/catalog/nodes")
def catalog_nodes(include_previous: bool = False, unify: bool = False):
    """Catálogo almacenado, con fechas para distinguir series anteriores."""
    with _conn() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT n.node_id, n.name,
                      c.channel_id, c.read_id, c.name, c.unit,
                      c.active_from, c.active_to
               FROM nodes n
               JOIN channels c ON c.node_id = n.node_id
               WHERE (%s OR c.active_to IS NULL)
               ORDER BY n.node_id, c.position, c.active_from DESC, c.channel_id DESC""",
            (include_previous or unify,))
        out: dict[int, dict] = {}
        for nid, nname, cid, rid, rname, unit, start, end in cur.fetchall():
            node = out.setdefault(nid, {"node_id": nid, "name": nname,
                                        "channels": []})
            node["channels"].append({"channel_id": cid, "read_id": rid,
                                     "name": rname, "unit": unit,
                                     "active_from": _catalog_date(start),
                                     "active_to": _catalog_date(end),
                                     "previous": end is not None})
        if unify:
            channels = [dict(channel, node_id=node["node_id"])
                        for node in out.values() for channel in node["channels"]]
            grouped = _unify_channels(cur, channels)
            # El selector de gráficas necesita saber si alguna versión tuvo valores,
            # aunque estén fuera del periodo visible. Se conserva el catálogo completo.
            previous = [entry for entry in grouped if include_previous and entry["previous"]]
            if previous:
                ids = [cid for entry in previous for cid in entry["channel_ids"]]
                cur.execute("""SELECT c.channel_id FROM channels c
                               WHERE c.channel_id = ANY(%s) AND EXISTS (
                                   SELECT 1 FROM sample_values v WHERE v.channel_id = c.channel_id
                               )""", (ids,))
                with_values = {cid for cid, in cur.fetchall()}
                for entry in previous:
                    entry["has_values"] = not with_values.isdisjoint(entry["channel_ids"])
            for node in out.values():
                node["channels"].clear()
            for channel in grouped:
                nid = channel.pop("node_id")
                if include_previous or not channel["previous"]:
                    out[nid]["channels"].append(channel)
        catalog = label_channel_devices(cur, out.values())
        for node in catalog:
            node["previous"] = all(c["previous"] for c in node["channels"])
        return catalog + [
            dict(node_id=node, name=label, channels=_equipment_channels(node), previous=False)
            for node, label in ((255, 'Gateway'), (0, 'Servidor'))]


def _preview_buckets(cur, channels, t0, t1, source, bucket_s):
    aliases = {alias: channel["channel_id"] for channel in channels for alias in channel["channel_ids"]}
    cur.execute('''SELECT a.series_id, floor(extract(epoch FROM s.ts) / %s) * %s AS t,
                          avg(v.value), count(*) FILTER (WHERE s.source = 'lora'),
                          count(*) FILTER (WHERE s.source = 'nbiot'), NULL, NULL
                   FROM samples s JOIN sample_values v USING (sample_id)
                   JOIN unnest(%s::bigint[], %s::bigint[]) AS a(channel_id, series_id) USING (channel_id)
                   WHERE s.ts >= %s AND s.ts < %s AND (%s = 'all' OR s.source = %s)
                   GROUP BY a.series_id, t ORDER BY a.series_id, t''',
                (bucket_s, bucket_s, list(aliases), list(aliases.values()), t0, t1, source, source))
    buckets = {}
    for series_id, *row in cur.fetchall():
        buckets.setdefault(series_id, []).append(row)
    return buckets


@router.get("/measurements/series")
def series(channels: str = Query(..., min_length=1, max_length=1050), start: str = Query(...),
           end: str = Query(...), max_points: int = Query(800, ge=10, le=2000), source: str = "all",
           unify: bool = False, include_sources: bool = True):
    """Limita cada curva sin promediar los cambios de estado del Gateway."""
    if source not in ("all", "lora", "nbiot"):
        raise ApiError(400, "source_invalid")
    requested_channel_ids = _parse_channels(channels)
    t0, t1 = _parse_range(start, end)
    max_points = max(10, min(max_points, MAX_POINTS_CAP))
    bucket_s = max(1, int((t1 - t0).total_seconds() / max_points))

    result = []
    with _conn() as conn, conn.cursor() as cur:
        equipment_metric_ids = [channel_id for channel_id in requested_channel_ids if channel_id < 0]
        if equipment_metric_ids:
            result.extend(_equipment_series(cur, equipment_metric_ids, t0, t1, resource_points=max_points))
            if not include_sources:
                for item in result:
                    item.pop('source_points')
        measurement_channel_ids = [channel_id for channel_id in requested_channel_ids if channel_id > 0]
        channels = _resolve_channels(cur, measurement_channel_ids, unify) if measurement_channel_ids else []
        previews = _preview_buckets(cur, channels, t0, t1, source, bucket_s) if channels and not include_sources else {}
        for channel in channels:
            if include_sources:
                cur.execute(
                    """SELECT floor(extract(epoch FROM s.ts) / %s) * %s AS t,
                              avg(v.value),
                              count(*) FILTER (WHERE s.source = 'lora'),
                              count(*) FILTER (WHERE s.source = 'nbiot'),
                              avg(v.value) FILTER (WHERE s.source = 'lora'),
                              avg(v.value) FILTER (WHERE s.source = 'nbiot')
                       FROM sample_values v
                       JOIN samples s ON s.sample_id = v.sample_id
                       WHERE v.channel_id = ANY(%s) AND s.ts >= %s AND s.ts < %s
                         AND (%s = 'all' OR s.source = %s)
                       GROUP BY 1 ORDER BY 1""",
                    (bucket_s, bucket_s, channel["channel_ids"], t0, t1, source, source))
            raw = cur.fetchall() if include_sources else previews.get(channel["channel_id"], ())
            rows = separated_buckets(raw, bucket_s)
            resolution = bucket_s
            if len(rows) > max_points:
                from .history_gaps import compact_buckets
                rows, resolution = compact_buckets(rows, bucket_s, max_points)
            # La primera franja puede empezar antes de la ventana solicitada.
            lower = t0.timestamp()
            points = [[max(int(timestamp), lower), round(mean_value, 6) if mean_value is not None else None,
                       lora_sample_count, nbiot_sample_count]
                      for timestamp, mean_value, lora_sample_count, nbiot_sample_count, _, _ in rows]
            item = {"channel_id": channel["channel_id"], "node_id": channel["node_id"],
                    "read_id": channel["read_id"], "unit": channel["unit"], "channel_ids": channel["channel_ids"],
                    "bucket_s": resolution, "points": points}
            if "replacement_confirmations" in channel:
                item["replacement_confirmations"] = channel["replacement_confirmations"]
            if include_sources:
                item["source_points"] = {
                    "lora": [[max(int(timestamp), lower), round(lora_mean_value, 6) if lora_mean_value is not None else None,
                              lora_sample_count, 0]
                             for timestamp, _, lora_sample_count, _, lora_mean_value, _ in rows],
                    "nbiot": [[max(int(timestamp), lower), round(nbiot_mean_value, 6) if nbiot_mean_value is not None else None,
                               0, nbiot_sample_count]
                              for timestamp, _, _, nbiot_sample_count, _, nbiot_mean_value in rows],
                }
            result.append(item)
    return {"start": t0.isoformat(), "end": t1.isoformat(),
            "series": result}


@router.get("/measurements/attempts")
def attempts(channel: int = Query(..., gt=0, le=2**53-1), start: str = Query(...), end: str = Query(...),
             before: str | None = Query(None, max_length=36), limit: int = Query(20, ge=1, le=200),
             analysis: bool = False):
    """Recupera intentos sin agrupar, incluidos los que no produjeron valor."""
    t0, t1 = _parse_range(start, end)
    if (t1 - t0).total_seconds() > MAX_RANGE:
        raise ApiError(400, "time_range_invalid")
    if before is not None:
        try:
            last, sample = map(int, before.split(':'))
            if analysis or not t0.timestamp() <= last < t1.timestamp() or not 0 < sample < 2**63:
                raise ValueError
        except ValueError:
            raise ApiError(400, "invalid_cursor") from None
    with _conn() as conn, conn.cursor() as cur:
        target = _resolve_channels(cur, [channel], True)[0]
        if target['channel_id'] != channel:
            raise ApiError(409, 'channel_changed')
        # El canal sigue al equipo cuando cambia de número. Cada intento conserva el origen de su catálogo.
        params = [target['channel_ids'], t0, t1]
        sql = """
            WITH samples_in_scope AS (
                SELECT s.sample_id, s.ts, s.source, v.value,
                       CASE WHEN jsonb_typeof(s.read_statuses -> p.idx) = 'number'
                            AND (s.read_statuses ->> p.idx) ~ '^[0-9]{1,3}$'
                       THEN (s.read_statuses ->> p.idx)::integer END AS status
                FROM identity_catalogs c
                JOIN samples s ON (s.device_uid,s.catalog_tag,s.origin) = (c.device_uid,c.tag,c.origin)
                CROSS JOIN LATERAL (
                    SELECT cid, (pos-1)::int AS idx
                    FROM unnest(c.channel_ids) WITH ORDINALITY AS channels(cid,pos) WHERE cid=ANY(%s)
                ) p
                LEFT JOIN sample_values v ON v.sample_id=s.sample_id AND v.channel_id=p.cid
                WHERE s.ts >= %s AND s.ts < %s AND s.ts <= CURRENT_TIMESTAMP"""
        if before is not None:
            sql += " AND (s.ts,s.sample_id) < (to_timestamp(%s),%s)"
            params.extend((last, sample))
        sql += "), readings AS (" + QUALITY + ") "
        result = {key: target[key] for key in ('channel_id', 'node_id', 'read_id', 'unit')}
        if analysis:
            # La pendiente utiliza la hora de captura. El criterio de tres desviaciones es descriptivo.
            cur.execute(sql + """
                , valid AS (SELECT ts,value::double precision AS x FROM readings WHERE quality='good'),
                summary AS (SELECT count(*) AS n, avg(x) AS mean, stddev_pop(x) AS deviation,
                            regr_slope(x,extract(epoch FROM ts)::double precision)*3600 AS slope FROM valid),
                outliers AS (SELECT ts,x FROM valid,summary
                             WHERE n>=10 AND deviation>0 AND abs(x-mean)>3*deviation)
                SELECT n,mean,deviation,slope,(SELECT count(*) FROM outliers),
                       (SELECT max(ts) FROM outliers),
                       (SELECT x FROM outliers ORDER BY ts DESC,x DESC LIMIT 1) FROM summary""", tuple(params))
            count, mean, deviation, slope, outliers, at, value = cur.fetchone()
            return dict(result, valid_count=count, average=mean, deviation=deviation, slope_per_hour=slope,
                        outliers=outliers if count >= 10 else None, last_outlier_at=at.timestamp() if at else None,
                        last_outlier=value)
        cur.execute(sql + """
            SELECT sample_id,ts,source,status,quality,CASE WHEN quality='good' THEN value END
            FROM readings ORDER BY ts DESC,sample_id DESC LIMIT %s""", (*params, limit+1))
        rows = cur.fetchall()
        items = [dict(captured=at.timestamp(), source=source, status=status, quality=quality, value=value)
                 for _, at, source, status, quality, value in rows[:limit]]
        return dict(result, samples=items, next_before=f'{int(rows[limit-1][1].timestamp())}:{rows[limit-1][0]}'
                    if len(rows) > limit else None)


@router.get("/measurements/statistics")
def statistics(channels: str = Query(..., min_length=1, max_length=100),
               start: str = Query(...), end: str = Query(...)):
    """Calcula los extremos y la media de las muestras válidas antes de agrupar la gráfica."""
    ids = _parse_channels(channels)
    if len(ids) > 4 or any(cid < 1 for cid in ids) or len(set(ids)) != len(ids):
        raise ApiError(400, "channels_invalid")
    t0, t1 = _parse_range(start, end)
    if (t1 - t0).total_seconds() > MAX_RANGE:
        raise ApiError(400, "time_range_invalid")
    results = []
    with _conn() as conn, conn.cursor() as cur:
        for channel in _resolve_channels(cur, ids, True):
            # La posición de la lectura puede cambiar al sustituir el catálogo.
            cur.execute("""
                WITH samples_in_scope AS (
                    SELECT s.ts, v.value,
                           CASE WHEN jsonb_typeof(s.read_statuses -> p.idx) = 'number'
                                  AND (s.read_statuses ->> p.idx) ~ '^[0-9]{1,3}$'
                                THEN (s.read_statuses ->> p.idx)::integer END AS status
                    FROM sample_values v
                    JOIN samples s ON s.sample_id = v.sample_id
                    JOIN identity_catalogs c ON (c.device_uid,c.tag,c.origin) =
                                                (s.device_uid,s.catalog_tag,s.origin)
                    CROSS JOIN LATERAL (SELECT array_position(c.channel_ids, v.channel_id) - 1 AS idx) p
                    WHERE v.channel_id = ANY(%s) AND s.ts >= %s AND s.ts < %s
                      AND s.ts <= CURRENT_TIMESTAMP
                ), readings AS (""" + QUALITY + """),
                valid AS (SELECT ts, value FROM readings WHERE quality = 'good'),
                stats AS (SELECT count(*) AS n, min(value) AS lo, max(value) AS hi,
                                 avg(value::double precision) AS mean FROM valid)
                SELECT n, lo, hi, mean,
                       (SELECT min(ts) FROM valid WHERE value = lo),
                       (SELECT min(ts) FROM valid WHERE value = hi)
                FROM stats""", (channel["channel_ids"], t0, t1))
            count, low, high, mean, low_at, high_at = cur.fetchone()
            results.append(dict(channel_id=channel["channel_id"], node_id=channel["node_id"],
                                read_id=channel["read_id"], unit=channel["unit"], valid_count=count,
                                minimum=low, maximum=high, average=mean,
                                minimum_at=low_at.timestamp() if low_at else None,
                                maximum_at=high_at.timestamp() if high_at else None))
    return {"series": results}


@router.get("/measurements/export")
def export_csv(channels: str = Query(..., min_length=1, max_length=1050), start: str = Query(...),
               end: str = Query(...), source: str = "all", unify: bool = False):
    """Exporta las lecturas originales y las franjas de disponibilidad en una sola instantánea."""
    from contextlib import closing

    if source not in ("all", "lora", "nbiot"):
        raise ApiError(400, "source_invalid")
    ids = _parse_channels(channels)
    t0, t1 = _parse_range(start, end)
    measurements = [cid for cid in ids if cid > 0]
    equipment = {cid for cid in ids if cid < 0}
    selected = [item for node in (255, 0) for item in _equipment_channels(node)
                if item['channel_id'] in equipment]
    if len(selected) != len(equipment):
        raise ApiError(404, 'gateway_metric_unknown')
    activity = [item for item in selected if item['channel_id'] >= -4]
    resources = [item for item in selected if item['read_id'] in ('cpu', 'memory', 'storage')]
    availability = [item['channel_id'] for item in selected if item['read_id'] in ('availability', 'coverage')]
    fetch_rows = min(5000, CSV_MAX_ROWS)

    def rows(conn, metrics, resolved_channel_ids, labels):
        # Se conserva el orden por indicador y por evento, sin prolongar estados ni reducir la serie.
        for item in activity:
            column = item['read_id']
            with conn.cursor(name='csv_activity') as cur:
                cur.itersize = fetch_rows
                cur.execute(f"""SELECT ts, {column} FROM gateway_metrics
                                WHERE ts >= %s AND ts < %s ORDER BY ts, event_id""", (t0, t1))
                for timestamp, value in cur:
                    yield [timestamp.astimezone(timezone.utc).isoformat(), 'Gateway', '', item['name'],
                           item['unit'], float(value), 'gateway', 255, column, '', '']
        for metric in metrics:
            server = metric['node_id'] == 0
            for timestamp, value, _, _ in metric['points']:
                yield [datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
                       'Servidor' if server else 'Gateway', '', metric['name'], metric['unit'], value, 'server' if server else 'gateway',
                       metric['node_id'], metric['read_id'], '', '']
        if resources:
            from .resource_history import resource_samples
            yield from resource_samples(conn, resources, t0, t1)
        if not resolved_channel_ids:
            return
        with conn.cursor(name="csv_export") as cur:
            cur.itersize = fetch_rows
            cur.execute(
                """SELECT s.ts, s.origin, c.read_id, c.unit, v.value, s.source,
                          c.channel_id, c.name, c.active_from, c.active_to, s.device_uid, s.catalog_tag
                   FROM sample_values v
                   JOIN samples s  ON s.sample_id  = v.sample_id
                   JOIN channels c ON c.channel_id = v.channel_id
                   WHERE v.channel_id = ANY(%s)
                     AND s.ts >= %s AND s.ts < %s
                     AND (%s = 'all' OR s.source = %s)
                   ORDER BY s.ts, s.origin, c.position, s.sample_id, c.channel_id""",
                (resolved_channel_ids, t0, t1, source, source))
            for timestamp, origin, read_id, unit, value, source_name, channel, name, begin, finish, uid, tag in cur:
                node, device, measure = labels.get((uid, tag, origin, channel), ('', '', ''))
                yield [timestamp.isoformat(), csv_text(node or str(origin)), csv_text(device),
                       csv_text(measure or name or read_id), csv_text(unit),
                       repr(float(value)) if value is not None else "", source_name,
                       origin, csv_text(read_id), _catalog_date(begin), _catalog_date(finish)]

    def generate():
        with _conn() as conn:
            conn.set_session(readonly=True, isolation_level='REPEATABLE READ')
            with conn.cursor() as cur:
                groups = _resolve_channels(cur, measurements, unify) if measurements else []
                resolved = list(dict.fromkeys(cid for group in groups for cid in group['channel_ids']))
                labels = reading_labels(cur, resolved)
                metrics = _equipment_series(cur, availability, t0, t1) if availability else []
            yield
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(["ts", "node", "device", "measure", "unit", "value", "via",
                             "node_id", "read_id", "active_from", "active_to"])
            with closing(rows(conn, metrics, resolved, labels)) as records:
                for row in records:
                    writer.writerow(row)
                    if buffer.tell() >= 64_000:
                        yield buffer.getvalue()
                        buffer.seek(0)
                        buffer.truncate()
            if buffer.tell():
                yield buffer.getvalue()

    # Se valida antes de enviar las cabeceras. El cierre del generador libera también una descarga sin iniciar.
    stream = generate()
    next(stream)
    filename = f"modulinkr_{t0:%Y%m%d_%H%M}_{t1:%Y%m%d_%H%M}.csv"
    return ClosingStreamingResponse(
        stream, media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get('/availability')
def gateway_availability(start: str, end: str, points: int = Query(96, ge=1, le=2000), equipment: str = 'gateway'):
    from .availability_history import node_availability, server_availability
    if equipment not in ('gateway', 'cloud'):
        raise ApiError(400, 'resource_unknown')
    query = server_availability if equipment == 'cloud' else node_availability
    start,end = _parse_range(start,end)
    conn=None
    try:
        conn=_conn()
        with conn.cursor() as cur:
            cur.execute('SET LOCAL statement_timeout=10000')
            return query(cur,start.timestamp(),end.timestamp(),points)
    except HTTPException:
        raise
    except ValueError as error:
        raise ApiError(400, "query_invalid") from error
    except Exception as error:
        raise ApiError(503,'availability_unavailable') from error
    finally:
        if conn is not None: conn.close()


@router.get('/resources')
def gateway_resources(metric: str, start: str, end: str, equipment: str = 'gateway', points: int = Query(2000, ge=16, le=2000)):
    from .resource_history import resource_series
    if metric not in ('cpu','memory','storage') or equipment not in ('gateway','cloud'):
        raise ApiError(400,'resource_unknown')
    start,end = _parse_range(start,end)
    conn=None
    try:
        conn=_conn()
        with conn.cursor() as cur:
            cur.execute('SET LOCAL statement_timeout=10000')
            return resource_series(cur,metric,start.timestamp(),end.timestamp(),equipment,points)
    except HTTPException:
        raise
    except ValueError as error:
        raise ApiError(400, "query_invalid") from error
    except Exception as error:
        raise ApiError(503,'resources_unavailable') from error
    finally:
        if conn is not None: conn.close()


@router.get('/measurements/last-values')
def last_values(node_id: int = Query(..., ge=1, le=254)):
    result = {}
    with _conn() as conn, conn.cursor() as cur:
        cur.execute('SELECT channel_id, read_id FROM channels WHERE node_id=%s AND active_to IS NULL ORDER BY position', (node_id,))
        for channel_id, read_id in cur.fetchall():
            cur.execute('''SELECT extract(epoch FROM s.ts), v.value FROM sample_values v
                JOIN samples s ON s.sample_id=v.sample_id
                WHERE v.channel_id=%s AND s.ts IS NOT NULL
                ORDER BY s.ts DESC, s.boot_id DESC NULLS LAST, s.seq DESC, v.sample_id DESC
                LIMIT 1''', (channel_id,))
            row = cur.fetchone()
            if row is not None:
                result[read_id] = [float(row[0]), float(row[1]) if row[1] is not None else None]
    return result
