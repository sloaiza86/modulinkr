"""Evalúa las condiciones de alarma con evidencia del despliegue conservada en la VM."""
import math
import sqlite3

import psycopg2
from cryptography import x509

from . import certificate_inventory as certs
from .alarm_store import AlarmObservation
from .errors import ApiError
from .identities import gateway_uid_for_deployment
from .resource_history import RESOURCE_COLUMNS


GATEWAY_COMPONENTS = {
    'gateway_radio': 'gateway.radio.state',
    'gateway_mqtt': 'gateway.mqtt.state',
    'gateway_database': 'gateway.database.state',
    'gateway_communications': 'communications.state',
}
COMPONENTS = (*GATEWAY_COMPONENTS, 'consumer_mqtt', 'consumer_storage')
RESOURCES = {f'{equipment}_{metric}': (table, expression)
             for equipment, table in (('gateway', 'gateway_resources'), ('server', 'public.cloud_resources'))
             for metric, expression in RESOURCE_COLUMNS.items()}
CERTIFICATES = (*certs.SERVER_KINDS, 'consumer_mqtt', 'gateway_api', 'gateway_mqtt',
                'gateway_probe_mqtt', 'viewer_https')


def observation(matched, reason, timestamp=None, value=None):
    return AlarmObservation(matched, reason, int(timestamp) if timestamp is not None else None, value)


def heartbeat(cur, now):
    cur.execute('''SELECT extract(epoch FROM observed_at),extract(epoch FROM valid_until),nodes
                   FROM node_availability_observations WHERE observed_at<=to_timestamp(%s)
                   ORDER BY observed_at DESC,sample_id DESC LIMIT 1''', (now,))
    return cur.fetchone()


def availability(nodes, uid):
    return next((node['available'] for node in nodes if node.get('device_uid') == uid), None)


def consumer_status(cur, now, max_age=90):
    cur.execute('SELECT extract(epoch FROM measured_at),payload FROM public.system_health WHERE id=1')
    row = cur.fetchone()
    if not row or not 0 <= now - float(row[0]) <= max_age:
        return None
    status = row[1].get('consumer')
    if not isinstance(status, dict) or type(status.get('checked_at')) not in (int, float):
        return None
    return status if 0 <= now - status['checked_at'] <= max_age else None


def gateway_offline(cur, condition, now):
    beat = heartbeat(cur, now)
    if not beat:
        return observation(None, 'gateway_never_observed')
    at, until, _ = beat
    if now <= float(until):
        return observation(False, 'gateway_observed', at)
    status = consumer_status(cur, now)
    if not status or status.get('mqtt_connected') is not True or status.get('write_error') is not False:
        return observation(None, 'gateway_observation_unavailable', at)
    grace = condition.get('after_seconds', 90)
    started = status.get('started_at')
    if now - float(at) < grace or type(started) in (int, float) and now - started < grace:
        return observation(None, 'gateway_observation_pending', at)
    return observation(True, 'gateway_observation_missing', at)


def current_assignment(cur, uid, channel=None):
    # Una reactivación conserva los canales y el histórico. La alarma solo
    # puede utilizar observaciones obtenidas desde esa reactivación.
    cur.execute('''SELECT coalesce(latest.changed_at,0),extract(epoch FROM c.active_from)
                   FROM nodes n LEFT JOIN channels c ON c.node_id=n.node_id
                       AND c.channel_id=%s AND c.active_to IS NULL
                   LEFT JOIN LATERAL (
                       SELECT active,changed_at FROM modulinkr_configuration.node_activation_changes
                       WHERE deployment_id=substring(current_schema() FROM 4) AND device_uid=n.device_uid
                       ORDER BY changed_at DESC,change_id DESC LIMIT 1
                   ) latest ON true
                   WHERE n.device_uid=%s AND latest.active IS DISTINCT FROM false''', (channel, uid))
    return cur.fetchone()


def node_offline(cur, condition, now):
    uid = condition['device_uid']
    assignment = current_assignment(cur, uid)
    if not assignment:
        return observation(None, 'node_state_unknown')
    since = assignment[0]
    beat = heartbeat(cur, now)
    if not beat or float(beat[1]) < now:
        return observation(None, 'gateway_observation_unavailable', beat[0] if beat else None)
    last, _, nodes = beat
    state = availability(nodes, uid)
    if state is None or float(last) < since:
        return observation(None, 'node_state_unknown', last)
    if state:
        return observation(False, 'node_online', last)
    start = now - condition.get('after_seconds', 60)
    # Una observación desconocida o un hueco de cobertura interrumpe la espera.
    cur.execute('''SELECT extract(epoch FROM observed_at),extract(epoch FROM valid_until),
                     (SELECT n->'available' FROM jsonb_array_elements(nodes) n WHERE n->>'device_uid'=%s LIMIT 1)
                   FROM node_availability_observations
                   WHERE observed_at<=to_timestamp(%s) AND observed_at>=to_timestamp(%s)
                   ORDER BY observed_at DESC,sample_id DESC''', (uid, now, max(since, start - 35)))
    covered = now
    for at, until, available in cur.fetchall():
        if available is not False or float(until) < covered:
            break
        covered = float(at)
        if covered <= start:
            return observation(True, 'node_offline', last)
    return observation(None, 'node_offline_pending', last)


def measurement(cur, condition, now, active):
    uid, channel, kind = condition['device_uid'], condition['channel_id'], condition['kind']
    current = current_assignment(cur, uid, channel)
    if not current or current[1] is None:
        return observation(None, 'measurement_channel_unavailable')
    since, active_from = current
    age = condition.get('after_seconds', 300)
    if kind == 'measurement_missing':
        cur.execute('''SELECT extract(epoch FROM s.ts) FROM sample_values v JOIN samples s USING(sample_id)
                       WHERE v.channel_id=%s AND s.device_uid=%s
                         AND s.ts BETWEEN to_timestamp(%s) AND to_timestamp(%s)
                       ORDER BY s.ts DESC,s.sample_id DESC LIMIT 1''', (channel, uid, since, now))
        latest = cur.fetchone()
        at = float(latest[0] if latest else max(since, active_from))
        if at > now:
            return observation(None, 'measurement_time_unknown')
        if now - at < age:
            return observation(False, 'measurement_received', at) if latest else observation(None, 'measurement_pending', at)
        beat = heartbeat(cur, now)
        if not beat or float(beat[1]) < now or availability(beat[2], uid) is not True:
            return observation(None, 'measurement_source_unavailable', at)
        return observation(True, 'measurement_missing', at)
    cur.execute('''SELECT extract(epoch FROM s.ts),v.value
                   FROM samples s JOIN identity_catalogs k ON k.device_uid=s.device_uid AND k.tag=s.catalog_tag
                   LEFT JOIN sample_values v ON v.sample_id=s.sample_id AND v.channel_id=%s
                   WHERE s.device_uid=%s AND %s=ANY(k.channel_ids)
                     AND s.ts BETWEEN to_timestamp(%s) AND to_timestamp(%s)
                   ORDER BY s.ts DESC,s.sample_id DESC LIMIT 1''', (channel, uid, channel, since, now))
    row = cur.fetchone()
    if not row or now - float(row[0]) >= age:
        return observation(None, 'measurement_stale', row[0] if row else None)
    at, value = row
    if value is None or not math.isfinite(value):
        return observation(None, 'measurement_value_unknown', at)
    threshold = condition['threshold']
    hysteresis = condition.get('hysteresis', 0) if active else 0
    if kind == 'measurement_high':
        matched = value > threshold - hysteresis
    else:
        matched = value < threshold + hysteresis
    return observation(matched, kind if matched else 'measurement_in_range', at, value)


def resource_high(cur, condition, now, active):
    table, expression = RESOURCES[condition['component']]
    cur.execute(f'''SELECT extract(epoch FROM measured_at),({expression})::double precision
                    FROM {table} WHERE measured_at<=to_timestamp(%s)
                    ORDER BY measured_at DESC,sample_id DESC LIMIT 1''', (now,))
    row = cur.fetchone()
    if not row or now - float(row[0]) > 90:
        return observation(None, 'resource_stale', row[0] if row else None)
    at, value = row
    if value is None or not 0 <= value <= 100:
        return observation(None, 'resource_value_unknown', at)
    limit = condition['threshold'] - (condition.get('hysteresis', 0) if active else 0)
    matched = value > limit
    return observation(matched, 'resource_high' if matched else 'resource_in_range', at, value)


def infrastructure(cur, condition, now):
    component = condition['component']
    if component in GATEWAY_COMPONENTS:
        beat = heartbeat(cur, now)
        if not beat or float(beat[1]) < now:
            return observation(None, 'gateway_observation_unavailable', beat[0] if beat else None)
        cur.execute('''SELECT extract(epoch FROM occurred_at),data->'current' FROM operational_events
                       WHERE code=%s AND origin=255 AND occurred_at<=to_timestamp(%s)
                       ORDER BY occurred_at DESC,event_id DESC LIMIT 1''', (GATEWAY_COMPONENTS[component], now))
        row = cur.fetchone()
        if not row or type(row[1]) is not bool:
            return observation(None, 'infrastructure_state_unknown', row[0] if row else None)
        return observation(not row[1], 'infrastructure_failure' if not row[1] else 'infrastructure_healthy', row[0])
    status = consumer_status(cur, now, condition.get('after_seconds', 90))
    if not status:
        return observation(None, 'consumer_observation_unavailable')
    field = {'consumer_mqtt': 'mqtt_connected', 'consumer_storage': 'write_error'}[component]
    value = status.get(field)
    if type(value) is not bool:
        return observation(None, 'consumer_observation_unavailable', status['checked_at'])
    failed = not value if component == 'consumer_mqtt' else value
    return observation(failed, 'infrastructure_failure' if failed else 'infrastructure_healthy', status['checked_at'])


def modbus_failure(cur, condition, now):
    uid = condition['device_uid']
    beat = heartbeat(cur, now)
    if not beat or float(beat[1]) < now or availability(beat[2], uid) is not True:
        return observation(None, 'modbus_source_unavailable', beat[0] if beat else None)
    cur.execute('''SELECT extract(epoch FROM occurred_at),code FROM operational_events
                   WHERE device_uid=%s AND code IN ('notification.opened','notification.resolved')
                     AND source='supervision.notification' AND data->>'reason'=concat('node.',origin,'.modbus')
                     AND occurred_at<=to_timestamp(%s) ORDER BY occurred_at DESC,event_id DESC LIMIT 1''', (uid, now))
    row = cur.fetchone()
    if not row:
        return observation(None, 'modbus_state_unknown')
    failed = row[1] == 'notification.opened'
    return observation(failed, 'modbus_failure' if failed else 'modbus_recovered', row[0])


def firmware_failure(cur, rule, now, active):
    condition = rule['condition']
    uid = condition.get('device_uid')
    since = rule['enabled_at']
    # Solo una confirmación identificable puede cerrar un intento fallido.
    cur.execute('''WITH failures AS (
            SELECT * FROM operational_events WHERE code IN
              ('firmware.usb.failed','firmware.campaign.incident','firmware.campaign.blocked')
              AND (%s::text IS NULL OR device_uid=%s) AND occurred_at BETWEEN to_timestamp(%s) AND to_timestamp(%s)
        ), attempts AS (
            SELECT f.occurred_at,r.closed FROM failures f LEFT JOIN LATERAL (
                SELECT max(e.occurred_at) closed FROM operational_events e
                WHERE e.occurred_at>f.occurred_at AND e.occurred_at<=to_timestamp(%s) AND (
                    (f.code='firmware.usb.failed' AND e.code='firmware.usb.confirmed' AND e.device_uid=f.device_uid
                        AND (f.data->>'version' IS NULL OR e.data->>'version'=f.data->>'version'))
                    OR (f.code='firmware.campaign.incident' AND (
                        (e.code IN ('firmware.campaign.completed','firmware.campaign.cancelled','firmware.campaign.deleted')
                         AND e.data->>'operation_id'=f.data->>'operation_id')
                        OR (e.code='notification.resolved' AND e.source='supervision.notification'
                            AND e.data->>'reason'='firmware.incident.'||f.event_id))))
                ) r ON TRUE
        ) SELECT extract(epoch FROM max(occurred_at) FILTER(WHERE closed IS NULL)),
                 extract(epoch FROM max(closed)) FROM attempts''', (uid, uid, since, now, now))
    failure, closed = cur.fetchone()
    if failure is not None:
        return observation(True, 'firmware_failure', failure)
    if closed is not None:
        return observation(False, 'firmware_incident_closed', closed)
    if active:
        return observation(None, 'firmware_resolution_unknown')
    return observation(False, 'firmware_no_recent_failure', now)


class AlarmSources:
    def __init__(self, database, registry, settings):
        self.database = database
        self.registry = registry
        self.settings = settings

    def choices(self, deployment):
        with self.database.connection(deployment) as conn, conn.cursor() as cur:
            cur.execute('SELECT device_uid,node_id,name FROM nodes WHERE device_uid IS NOT NULL ORDER BY node_id')
            nodes = [dict(device_uid=uid, origin=origin, name=name) for uid, origin, name in cur.fetchall()]
            cur.execute('''SELECT c.channel_id,n.device_uid,c.read_id,c.name,c.unit FROM channels c JOIN nodes n
                ON n.node_id=c.node_id WHERE c.active_to IS NULL AND n.device_uid IS NOT NULL ORDER BY n.node_id,c.position''')
            channels = [dict(channel_id=ch, device_uid=uid, read_id=rid, name=name, unit=unit)
                        for ch, uid, rid, name, unit in cur.fetchall()]
        with self.registry.connection() as conn:
            supernodes = conn.execute("""SELECT device_uid FROM mqtt_bindings WHERE deployment_id=?
                AND purpose='supernode_mqtt' ORDER BY device_uid""", (deployment,)).fetchall()
        return dict(nodes=nodes, channels=channels, components=list(COMPONENTS), resources=list(RESOURCES),
                    certificates=[*CERTIFICATES, *('supernode_mqtt:' + row[0] for row in supernodes)])

    def notification_target(self, deployment, condition):
        uid = condition.get('device_uid')
        certificate = condition.get('certificate_id', '')
        if not uid and certificate.startswith('supernode_mqtt:'):
            uid = certificate.partition(':')[2]
        if not uid:
            return {}
        try:
            with self.database.connection(deployment) as conn, conn.cursor() as cur:
                cur.execute('''SELECT n.node_id,n.name,c.name,c.unit FROM nodes n LEFT JOIN channels c
                    ON c.node_id=n.node_id AND c.channel_id=%s WHERE n.device_uid=%s''',
                    (condition.get('channel_id'), uid))
                row = cur.fetchone()
        except (ApiError, psycopg2.Error, OSError):
            return {}
        return dict(zip(('origin', 'node', 'reading', 'unit'), row, strict=True)) if row else {}

    def observe(self, deployment, rule, now, active):
        condition = rule['condition']
        kind = condition['kind']
        try:
            if kind == 'certificate_expiring':
                return self._certificate(deployment, condition, now)
            with self.database.connection(deployment) as conn, conn.cursor() as cur:
                if kind.startswith('measurement_'):
                    return measurement(cur, condition, now, active)
                if kind == 'resource_high':
                    return resource_high(cur, condition, now, active)
                if kind == 'firmware_failure':
                    return firmware_failure(cur, rule, now, active)
                source = {'node_offline': node_offline, 'gateway_offline': gateway_offline,
                          'modbus_failure': modbus_failure, 'infrastructure_failure': infrastructure}[kind]
                return source(cur, condition, now)
        except (ApiError, psycopg2.Error, sqlite3.Error, OSError):
            return observation(None, 'alarm_source_unavailable')

    def _certificate(self, deployment, condition, now):
        kind, _, target = condition['certificate_id'].partition(':')
        if kind == 'viewer_https':
            with self.database.connection(deployment) as conn, conn.cursor() as cur:
                cur.execute("""SELECT extract(epoch FROM occurred_at),data FROM operational_events
                    WHERE code='viewer.certificate.observed' AND source='supervision.certificate'
                      AND origin=255 AND occurred_at<=to_timestamp(%s)
                    ORDER BY occurred_at DESC,event_id DESC LIMIT 1""", (now,))
                row = cur.fetchone()
            at, data = row if row else (None, {})
            end, warning = data.get('value'), data.get('source_at')
            if (data.get('kind') != 'installed' or type(end) is not int or type(warning) is not int
                    or not 0 < warning <= end):
                return observation(None, 'viewer_certificate_installation_unknown', at)
            matched = now >= warning
            return observation(matched, 'installed_certificate_expiring' if matched else 'installed_certificate_valid',
                               at, end)
        if kind in certs.SERVER_KINDS or kind == 'consumer_mqtt':
            manifest = self.settings.certificate_inventory_file
            sources, error = certs.load_sources(manifest, deployment)
            if manifest == certs.MANUAL_INVENTORY_FILE and error == 'certificate_inventory_unconfigured':
                sources, error = certs.load_sources(certs.AUTO_INVENTORY_FILE, deployment)
            source = sources.get(kind)
            if source is None and kind in certs.DEFAULT_LOCAL_SOURCES and error in (None, 'certificate_inventory_unconfigured'):
                with self.registry.connection() as conn:
                    rows = conn.execute("""SELECT DISTINCT deployment_id FROM certificates WHERE purpose='gateway_api'
                                        AND revoked_at IS NULL AND expires_at>? LIMIT 2""", (now,)).fetchall()
                if len(rows) == 1 and rows[0][0] == deployment:
                    source = certs.DEFAULT_LOCAL_SOURCES[kind]
            leaf, _ = certs.source_leaf(source)
            if leaf is None:
                return observation(None, 'certificate_source_unavailable')
            evidence = 'installed'
        else:
            with self.registry.connection() as conn:
                uid = target if kind == 'supernode_mqtt' else gateway_uid_for_deployment(conn, deployment)
                row = conn.execute('''SELECT certificate,fingerprint FROM certificates WHERE deployment_id=? AND device_uid=?
                    AND purpose=? AND revoked_at IS NULL ORDER BY rowid DESC LIMIT 1''', (deployment, uid, kind)).fetchone()
            if row is None:
                return observation(None, 'certificate_source_unavailable')
            try:
                leaf = certs.parse_leaf(row[0])
            except (ValueError, TypeError):
                return observation(None, 'certificate_source_unavailable')
            evidence = 'issued'
        try:
            details = certs.leaf_details(leaf, now)
        except (ValueError, TypeError, x509.DuplicateExtension):
            return observation(None, 'certificate_source_unavailable')
        if evidence == 'issued' and row[1] != details['fingerprint']:
            return observation(None, 'certificate_source_unavailable')
        if details['state'] == 'not_yet_valid':
            return observation(None, 'certificate_not_yet_valid', now)
        warning = (details['not_after'] - condition['after_seconds'] if condition.get('after_seconds')
                   else details['warning_at'])
        matched = now >= warning
        return observation(matched, evidence + ('_certificate_expiring' if matched else '_certificate_valid'),
                           now, details['not_after'])
