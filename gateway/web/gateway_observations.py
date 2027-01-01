"""Captura recursos y el estado ya clasificado de los nodos para cloud."""
import json
import math
import sqlite3
from pathlib import Path

from event_observer import LOG, ViewerQueue, database_key
from gateway_metrics import initialize_observations as initialize
from host_resources import HostResources

INTERVAL_S = 30
VALIDITY_S = 35
SAMPLE_LIMIT = 512
SAMPLE_BATCH = 8


def display_counts(snapshot):
    """Misma unión de orígenes y mismo criterio de observación que en Resumen de red."""
    state = (snapshot or {}).get('state', {})
    if (state.get('observation_lost') is True or state.get('service_online') is not True
            or state.get('lora_link') is False and state.get('mqtt_connected') is not True):
        return None, None
    origins = {}
    for group in (state.get('nodes', []), snapshot.get('catalogs', []), state.get('identity', {}).get('bindings', [])):
        for row in group:
            origin = row.get('origin')
            if type(origin) is int and 1 <= origin <= 254:
                origins.setdefault(origin, row.get('delivery_online'))
    if any(type(value) is not bool for value in origins.values()):
        return None, None
    return sum(origins.values()), len(origins)


def node_observation(node, observable, now):
    """Solo una señal del salto directo tiene fecha propia. Se omiten los datos desconocidos."""
    def valid(value):
        return type(value) in (int, float) and math.isfinite(value)

    row = dict(origin=node['origin'], device_uid=node.get('device_uid'), available=None)
    if node.get('identity_blocked'):
        return row
    if observable and type(node.get('delivery_online')) is bool:
        row['available'] = node['delivery_online']
    seen = node.get('last_activity_at') or node.get('last_seen')
    if valid(seen) and 0 < seen <= now:
        row['last_seen'] = int(seen)
    at = node.get('signal_at')
    if valid(at) and 0 < at <= now:
        for key in ('rssi', 'snr'):
            value = node.get(key)
            if valid(value) and -1000 < value < 1000:
                row[key] = round(value, 3)
                row['signal_at'] = int(at)
    return row


class GatewayObservations:
    def __init__(self):
        self.resources = HostResources()
        self.last_at = None
        self.display = None
        self.display_at = None
        self.latest_resources = None
        self.queue = None
        self.counter = None

    def close(self):
        if self.queue is not None:
            self.queue.close()
            self.queue = self.counter = None

    def _open(self, path):
        self.close()
        queue = ViewerQueue(path, 'viewer.samples', SAMPLE_LIMIT)
        try:
            counter = queue.stream('viewer.display', 4)
            # El último registro de cada cola permite recuperar la cadencia sin leer todas las muestras.
            tail = []
            with queue.inbox.lock:
                for stream in (queue.pending, counter):
                    if stream:
                        tail.append(queue.inbox.db.execute(
                            'SELECT id,payload FROM pending WHERE stream=? ORDER BY id DESC LIMIT 1',
                            (stream.name,)).fetchone())
            last = json.loads(max(tail)[1]) if tail else None
        except Exception:
            queue.close()
            raise
        self.queue, self.counter = queue, counter
        self.last_at = last.get('last_at', last['at']) if last else None
        self.display = tuple(last['display']) if last else None
        self.display_at = last['at'] if last else None

    def sample(self, volume, now, force=False):
        if self.latest_resources is None or (force and self.latest_resources['measured_at'] != now) or not 0 <= now-self.latest_resources['measured_at'] < INTERVAL_S or (self.latest_resources.get('cpu_pct') is None and now > self.latest_resources['measured_at']):
            self.latest_resources = self.resources.sample(volume, now)
        return self.latest_resources

    def record(self, path, snapshot, now):
        path = Path(path)
        if not math.isfinite(now) or now < 1577836800 or not path.is_file():
            return None
        if self.queue is None or self.queue.path != path or self.queue.key != database_key(path):
            self._open(path)
        display = display_counts(snapshot)
        due = self.last_at is None or not 0 <= now-self.last_at < INTERVAL_S
        sample = None
        if due:
            state = (snapshot or {}).get('state', {})
            observable = state.get('service_online') is True and not state.get('observation_lost') and (
                state.get('lora_link') is True or state.get('mqtt_connected') is True)
            nodes = [node_observation(n, observable, now)
                     for n in state.get('nodes', []) if type(n.get('origin')) is int and 1 <= n['origin'] <= 254]
            sample = dict(at=now, display=display, resources=self.sample(path.parent, now, force=True), nodes=nodes)
        changed = due or display != self.display
        pending = self.queue.pending
        waiting = bool(pending or self.counter)
        if not waiting and not changed:
            return None
        failed = None
        deferred = waiting
        if changed and not waiting:
            try:
                deferred = not self.queue.write(
                    lambda conn: self._store(conn, [sample] if due else [], now, display),
                    'sample_record' if due else 'display_record')
            except sqlite3.Error as error:
                # Se conserva la muestra original antes de comunicar el fallo al supervisor.
                deferred, failed = True, error
        if changed and deferred:
            if due:
                if not pending.append(sample):
                    if not waiting or not self._flush() or not pending.append(sample):
                        raise RuntimeError('supervision_sample_queue_full')
            else:
                # Se guarda el sustituto antes de retirar el anterior, incluso tras un corte.
                old = self.counter.batch(2)
                if len(old) == 2:
                    self.counter.confirm(old[:-1])
                    old = old[-1:]
                if not self.counter.append(dict(at=now, display=display, last_at=self.last_at)):
                    raise RuntimeError('supervision_display_queue_full')
                self.counter.confirm(old)
            if not waiting:
                LOG.warning('event=supervision.observations_deferred')
        if due:
            self.last_at = now
        if changed:
            self.display, self.display_at = display, now
        if failed is not None:
            raise failed
        if waiting:
            self._flush()
        return sample['resources'] if due else None

    def _flush(self):
        pending = self.queue.pending
        rows = pending.batch(SAMPLE_BATCH)
        counts = self.counter.batch(2)
        samples = [json.loads(payload) for _, payload in rows]
        if self.queue.write(lambda conn: self._store(conn, samples, self.display_at, self.display),
                            'observations_replay'):
            # Una muestra posterior ya contiene el recuento. Si se corta entre ambas
            # retiradas, tiene que quedar pendiente el dato más reciente de los dos.
            if rows and counts and rows[-1][0] > counts[-1][0]:
                self.counter.confirm(counts)
                counts = []
            pending.confirm(rows)
            if not pending:
                self.counter.confirm(counts)
                LOG.info('event=supervision.observations_recovered')
            return True
        return False

    @staticmethod
    def _store(conn, samples, at, display):
        if samples:
            initialize(conn)
        for sample in samples:
            resources, ts = sample['resources'], sample['at']
            conn.execute('INSERT INTO gateway_observations(sample_id,ts,valid_until,resources,nodes) '
                         'VALUES(?,?,?,?,?) ON CONFLICT(sample_id) DO NOTHING',
                         (resources['sample_id'], ts, ts+VALIDITY_S, json.dumps(resources), json.dumps(sample['nodes'])))
        conn.execute('INSERT INTO gateway_display_status VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET '
                     'observed_at=excluded.observed_at, online=excluded.online, total=excluded.total '
                     'WHERE excluded.observed_at IS NOT gateway_display_status.observed_at OR '
                     'excluded.online IS NOT gateway_display_status.online OR excluded.total IS NOT gateway_display_status.total',
                     (at, *display))
