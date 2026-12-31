"""Recursos del host cloud, volumen de PostgreSQL y estado del consumidor."""
from contextlib import ExitStack, closing
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import threading
import time
import sys

import server_health
import service_diagnostics

from db import Db
from durable_queue import Inbox
from consumer_status import PATH
from resource_observations import insert_resource

try:
    from host_resources import HostResources
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'gateway/pi-web'))
    from host_resources import HostResources

LOG = logging.getLogger('modulinkr.monitor')
TRACE = service_diagnostics.TRACES['monitor']


def collect(volume, status_path=PATH, now=None, sampler=None):
    now = time.time() if now is None else now
    usage = shutil.disk_usage(volume)
    payload = dict(disk=dict(total=usage.total, used=usage.used, free=usage.free,
                            percent=round(usage.used * 100 / usage.total, 1),
                            checked_at=now), consumer=None)
    try:
        consumer = json.loads(Path(status_path).read_text())
        if isinstance(consumer, dict) and 0 <= now - consumer.get('checked_at', 0) <= 90:
            payload['consumer'] = consumer
    except (OSError, ValueError, TypeError):
        pass
    if sampler is not None:
        try:
            payload['resources'] = sampler.sample(volume, now)
        except (OSError, ValueError):
            LOG.warning('event=monitor.resources_unavailable')
    return payload


def publish(db, payload, observations=()):
    conn = db.conn()
    with conn.cursor() as cur:
        if payload.get('resources'):
            insert_resource(cur, 'cloud_resources', payload['resources'])
        if observations:
            # La clave temporal evita duplicados si se interrumpe el proceso después del commit.
            cur.execute('''INSERT INTO public.server_availability_observations(observed_at, available)
                           SELECT to_timestamp((item->>0)::double precision), (item->>1)::integer = 1
                           FROM jsonb_array_elements(%s::jsonb) AS item
                           ON CONFLICT (observed_at) DO NOTHING''', (json.dumps(observations),))
        cur.execute('INSERT INTO system_health(id,measured_at,payload) VALUES(1,now(),%s::jsonb) '
                    'ON CONFLICT(id) DO UPDATE SET measured_at=EXCLUDED.measured_at,payload=EXCLUDED.payload',
                    (json.dumps(payload),))
    conn.commit()


class ObservationQueue:
    def __init__(self):
        self.started = None
        self.published = []
        self.ack_started = None

    def acknowledge(self, path):
        if not self.published:
            return
        try:
            server_health.acknowledge(path, self.published)
        except sqlite3.OperationalError as error:
            if getattr(error, 'sqlite_errorcode', 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            if self.ack_started is None:
                self.ack_started = time.monotonic()
                LOG.warning('event=sqlite.busy phase=server_health_ack sqlite_errorcode=%d retry=true',
                            error.sqlite_errorcode)
            raise
        if self.ack_started is not None:
            LOG.info('event=sqlite.resumed phase=server_health_ack duration_ms=%d observations=%d',
                     (time.monotonic() - self.ack_started) * 1000, len(self.published))
            self.ack_started = None
        self.published = []

    def record(self, path, states, now):
        with ExitStack() as stack:
            try:
                inbox = stack.enter_context(closing(Inbox(path)))
                queue = inbox.queue('server_health', server_health.WINDOW // 30, logger=LOG)
                rows = queue.batch(queue.maxlen)
            except (OSError, sqlite3.Error) as error:
                LOG.error('event=monitor.inbox_unavailable type=%s', type(error).__name__)
                return server_health.record(path, states, now)
            try:
                delayed = (json.loads(data) for _, data in rows)
                result = server_health.record(path, states, now, delayed=delayed)
            except sqlite3.Error as error:
                if not queue.append((now, server_health.availability_state(states))):
                    raise RuntimeError('server_health_inbox_full') from error
                if getattr(error, 'sqlite_errorcode', 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    LOG.error('event=monitor.observation_deferred type=%s', type(error).__name__)
                    raise
                if self.started is None:
                    self.started = time.monotonic()
                    LOG.warning('event=sqlite.busy phase=server_health sqlite_errorcode=%d retry=true', error.sqlite_errorcode)
                return None
            queue.confirm(rows)
        if self.started is not None:
            LOG.info('event=sqlite.resumed phase=server_health duration_ms=%d observations=%d',
                     (time.monotonic() - self.started) * 1000, len(rows))
            self.started = None
        return result


def measure(db, volume, sampler, status_path=PATH, *, queue=None):
    payload = collect(volume, status_path, sampler=sampler)
    states = server_health.observe(db, payload['consumer'], time.time())
    payload['services'] = states
    history = status_path.parent / 'server-health.sqlite'
    observations = []
    try:
        if queue is None:
            queue = ObservationQueue()
        availability = queue.record(history, states, time.time())
        if availability is not None:
            payload['server_availability'] = availability
            if states['database'] == 'up':
                queue.acknowledge(history)
                observations = server_health.pending(history)
            server_health.publish_summary(states, availability)
    except Exception as error:
        LOG.error('event=monitor.history_failed type=%s', type(error).__name__)
    if states['database'] == 'up':
        publish(db, payload, observations)
        if observations:
            queue.published = observations
            queue.acknowledge(history)
    else:
        LOG.warning('event=monitor.database_unavailable')
    return payload


def main():
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    db = Db()
    sampler = HostResources()
    queue = ObservationQueue()
    volume = os.environ.get('MODULINKR_DATA_VOLUME')
    if not volume:
        LOG.error('event=monitor.volume_missing')
        return 2
    while not stop.is_set():
        started = time.monotonic()
        try:
            payload = measure(db, volume, sampler, queue=queue)
            if service_diagnostics.expiry('monitor'):
                TRACE.debug('event=diagnostic.monitor_cycle duration_ms=%d sampled=%s published=%s',
                            (time.monotonic() - started) * 1000, 'resources' in payload,
                            payload['services']['database'] == 'up')
        except Exception as error:
            # Si solo falta el acuse local, PostgreSQL ya confirmó el envío.
            if isinstance(error, sqlite3.Error) and queue.published:
                if getattr(error, 'sqlite_errorcode', 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    LOG.error('event=monitor.ack_failed type=%s', type(error).__name__)
            else:
                db.rollback()
                LOG.error('event=monitor.collection_failed type=%s', type(error).__name__)
        stop.wait(max(1, 30 - (time.monotonic() - started)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
