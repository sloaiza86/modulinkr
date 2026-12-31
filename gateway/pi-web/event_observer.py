"""Añade al registro central hechos del visor y de la supervisión existente."""
from concurrent.futures import Future
from contextlib import closing
import json
import logging
from math import ceil
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import threading
import time
import uuid

from certificate_timing import _describe

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pi-service'))
import operational_events as events
from sqlite_contention import gateway_connect, is_busy

try:
    from durable_queue import Inbox
except ModuleNotFoundError as error:
    if error.name != 'durable_queue':
        raise
    # En el árbol de fuentes la cola se comparte con el Servidor.
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from server.consumer.durable_queue import Inbox


LOG = logging.getLogger('modulinkr.supervision')
WRITE_WAIT = 0.025
EVENT_LIMIT = 4096
EVENT_BATCH = 8
NOTIFICATION_BATCH = 32
# La versión anterior confirmaba hasta 32 entradas con una sola marca.
LEGACY_BATCH = 32
CHECKPOINT = 'viewer.events.applied'
SLOW_SECONDS = 0.025
FILTER_GROUP = 128
INLINE_LIMIT = 16384


def database_key(path):
    info = path.stat()
    return info.st_dev, info.st_ino


class ViewerQueue:
    """La conexión de la cola no comparte el bloqueo de escritura del búfer."""

    def __init__(self, path, stream, limit):
        self.path = path
        self.key = database_key(path)
        # Una sustitución del búfer no debe importar observaciones del equipo anterior.
        prefix = str(path) + '.viewer'
        storage = Path(prefix + '.pending.sqlite')
        try:
            info = storage.lstat()
        except FileNotFoundError:
            pass
        else:
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise PermissionError('inbox_permissions')
        self.inbox = Inbox(prefix)
        try:
            self.inbox.db.execute(f'PRAGMA busy_timeout={int(WRITE_WAIT * 1000)}')
            self.pending = self.stream(stream, limit)
        except Exception:
            self.inbox.close()
            raise

    def stream(self, name, limit):
        return self.inbox.queue(f'{name}:{self.key[1]}', limit, logger=LOG)

    def close(self):
        self.inbox.close()

    def write(self, apply, operation):
        started = time.monotonic()
        cpu = time.thread_time()
        opened = acquired = applied = committed = None
        outcome = 'failed'
        try:
            with closing(gateway_connect(self.path.absolute().as_uri() + '?mode=rw',
                                         uri=True, timeout=WRITE_WAIT)) as conn:
                opened = time.monotonic()
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    acquired = time.monotonic()
                    if database_key(self.path) != self.key:
                        raise RuntimeError('supervision_database_changed')
                    apply(conn)
                    applied = time.monotonic()
                committed = time.monotonic()
            outcome = 'committed'
            return True
        except sqlite3.OperationalError as error:
            if not is_busy(error):
                raise
            outcome = 'busy'
            LOG.warning('event=supervision.busy operation=%s sqlite_errorcode=%d',
                        operation, error.sqlite_errorcode)
            return False
        finally:
            end = time.monotonic()
            if end - started >= SLOW_SECONDS:
                def elapsed(start, finish):
                    return ((finish or end) - (start or end)) * 1000
                LOG.warning('event=supervision.slow_write operation=%s outcome=%s open_ms=%.2f wait_ms=%.2f '
                            'apply_ms=%.2f commit_ms=%.2f close_ms=%.2f cpu_ms=%.2f', operation, outcome,
                            elapsed(started, opened), elapsed(opened, acquired), elapsed(acquired, applied),
                            elapsed(applied, committed), elapsed(committed, end), (time.thread_time()-cpu)*1000)


def _origin(item):
    match = re.match(r'^node\.(\d+)\.', item['key'])
    return int(match[1]) if match and 1 <= int(match[1]) <= 254 else 255


class _Read:
    """Mide también el tiempo de materializar las filas, sin registrar valores."""

    def __init__(self, resume=None):
        self.resume = resume
        self.cancel = threading.Event()
        self.sql = self.filter = 0.0
        self.checked = self.total = 0
        self.progress_at = time.monotonic()

    def select(self, conn, sql, args=()):
        if self.cancel.is_set():
            raise InterruptedError('supervision_cancelled')
        started = time.monotonic()
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            self.sql += time.monotonic() - started

    def progress(self, count):
        self.checked += count
        now = time.monotonic()
        if now - self.progress_at >= 2:
            LOG.info('event=supervision.filter_progress checked=%d total=%d sql_ms=%.2f',
                     self.checked, self.total, self.sql*1000)
            self.progress_at = now


def _missing(conn, notices, read=None, token=None):
    if not notices:
        return []
    read = read or _Read()
    started = time.monotonic()
    before = read.sql
    try:
        entries = read.select(conn, "SELECT name FROM sqlite_master WHERE name IN "
                              "('operational_events','operational_events_origin_time')")
        if read.resume is not None and read.resume[0] == token:
            _, candidates, keys, ids = read.resume
        else:
            candidates = {}
            for item in notices:
                if read.cancel.is_set():
                    raise InterruptedError('supervision_cancelled')
                uid = uuid.uuid5(uuid.NAMESPACE_OID, 'notification:' + item['id']).hex
                candidates.setdefault(uid, item)
            keys = []
            if len(candidates) > FILTER_GROUP and ('operational_events_origin_time',) in entries:
                keys = sorted((_origin(n), n['at'], uid) for uid, n in candidates.items())
            ids = []
            read.resume = token, candidates, keys, ids
        read.total += len(ids) if ids else len(candidates)
        # Se recorren juntas las páginas próximas del mismo origen. Solo se descarta
        # una coincidencia exacta. Cada consulta deja libre la lectura antes de la siguiente.
        while keys:
            group = keys[:FILTER_GROUP]
            values = ','.join('(?,?,?)' for _ in group)
            found = read.select(conn, f'WITH wanted(origin,at,id) AS (VALUES {values}) '
                'SELECT e.event_id FROM wanted w CROSS JOIN operational_events e '
                'INDEXED BY operational_events_origin_time WHERE e.origin=w.origin '
                'AND e.occurred_at=w.at AND e.event_id=w.id',
                tuple(v for key in group for v in key))
            for uid, in found:
                del candidates[uid]
            read.progress(len(found))
            del keys[:FILTER_GROUP]
            if not found and not read.checked:
                keys.clear()
        if candidates and ('operational_events',) in entries:
            # Una hora u origen distintos no convierten un ID conocido en un aviso nuevo.
            # El orden del índice evita releer páginas cuando la caché es pequeña.
            if not ids:
                ids.extend(sorted(candidates))
            while ids:
                group = ids[:FILTER_GROUP]
                marks = ','.join('?' for _ in group)
                query = f'SELECT event_id FROM operational_events WHERE event_id IN ({marks})'
                for uid, in read.select(conn, query, group):
                    del candidates[uid]
                read.progress(len(group))
                del ids[:FILTER_GROUP]
        elif ('operational_events',) not in entries:
            read.progress(len(candidates))
        read.resume = None
        return [dict(item, event_id=uid) for uid, item in candidates.items()]
    finally:
        read.filter += time.monotonic() - started - (read.sql - before)


def _marker(conn):
    row = conn.execute('SELECT signature FROM operational_checkpoints WHERE key=?', (CHECKPOINT,)).fetchone()
    return row[0] if row else None


def viewer_certificate_observation(now):
    details = _describe(os.environ.get('MODULINKR_WEB_CERT'), now, False, False)
    if details['state'] in ('not_installed', 'not_yet_valid', 'unavailable'):
        return {'kind': 'unavailable'}
    return {'kind': 'installed', 'value': int(details['not_after']), 'source_at': ceil(details['warning_at'])}


class EventObserver:
    def __init__(self, path):
        self.path = Path(path)
        self.session = os.environ.get('INVOCATION_ID') or uuid.uuid4().hex
        self.database = None
        self.notifications = set()
        self.viewer_certificate = None
        self.maintenance_stamp = None
        self.maintenance_pending = False
        self.queue = None
        self.states = {}
        self._batch = None
        self._reader = self._resume = None
        self._progress = False

    def close(self):
        self._resume = None
        if self._reader is not None:
            self._reader[0].cancel.set()
            self._reader = None
        if self.queue is not None:
            self.queue.close()
            self.queue = None
            self._batch = None

    def _read(self, operation, prepare, key, read):
        started = time.monotonic()
        cpu = time.thread_time()
        opened = None
        try:
            with closing(gateway_connect(self.path.absolute().as_uri() + '?mode=ro',
                                         uri=True, timeout=WRITE_WAIT)) as conn:
                opened = time.monotonic()
                if database_key(self.path) != key:
                    raise RuntimeError('supervision_database_changed')
                return prepare(conn, read)
        except sqlite3.OperationalError as error:
            if not is_busy(error):
                raise
            LOG.warning('event=supervision.busy operation=%s sqlite_errorcode=%d',
                        operation, error.sqlite_errorcode)
            return None
        finally:
            end = time.monotonic()
            if end - started >= SLOW_SECONDS or read.total > FILTER_GROUP:
                LOG.log(logging.WARNING if end-started >= SLOW_SECONDS else logging.INFO,
                        'event=supervision.slow_read operation=%s duration_ms=%.2f cpu_ms=%.2f open_ms=%.2f '
                        'filter_ms=%.2f sql_ms=%.2f checked=%d total=%d', operation, (end-started)*1000,
                        (time.thread_time()-cpu)*1000, ((opened or end)-started)*1000,
                        read.filter*1000, read.sql*1000, read.checked, read.total)

    def record(self, snapshot, cloud, notifications, now):
        self._progress = False
        if not self.path.is_file():
            return
        database = database_key(self.path)
        if self.queue is None or self.queue.key != database:
            self.close()
            self.queue = ViewerQueue(self.path, 'viewer.events', EVENT_LIMIT)
        first = database != self.database
        seen = set() if first else self.notifications
        states = {} if first else self.states.copy()
        changes = {}
        for key, value in (('gateway.service', (snapshot or {}).get('state', {}).get('service_online')),
                           ('gateway.database', cloud.get('connected') if cloud.get('configured') else None)):
            if type(value) is bool and states.get(key) != value:
                changes[key] = states[key] = value
        certificate = viewer_certificate_observation(now)
        fresh = [{k: n[k] for k in ('id', 'key', 'title', 'at', 'severity', 'kind') if k in n}
                 for n in notifications if n['id'] not in seen]
        pending = self.queue.pending
        waiting = bool(pending)
        if fresh and first and waiting:
            # Una entrada sin confirmar conserva la primera hora de observación.
            queued = {n['id'] for _, raw in pending.batch(EVENT_LIMIT)
                      for n in json.loads(raw)['notifications']}
            fresh = [n for n in fresh if n['id'] not in queued]
        deferred = False
        failed = None
        if fresh and not waiting and len(fresh) <= NOTIFICATION_BATCH:
            try:
                missing = self._read('notification_filter', lambda conn, read: _missing(conn, fresh, read),
                                     self.queue.key, _Read())
            except sqlite3.Error as error:
                missing, failed = None, error
            if missing is None:
                deferred = True
            else:
                fresh = missing
        bulk = len(fresh) > NOTIFICATION_BATCH
        if first or changes or fresh or certificate != self.viewer_certificate:
            item = dict(at=now, states=changes, notifications=fresh, session=self.session if first else None,
                        certificate=certificate if first or certificate != self.viewer_certificate else None)
            operation = 'events_startup' if first else 'events_record'
            if not (waiting or bulk or deferred):
                try:
                    deferred = not self.queue.write(lambda conn: self._apply(conn, item), operation)
                except sqlite3.Error as error:
                    # Se conserva la observación antes de comunicar el fallo al supervisor.
                    deferred, failed = True, error
            if waiting or bulk or deferred:
                item['token'] = uuid.uuid4().hex
                if not pending.append(item):
                    if not waiting or not self._flush() or not pending.append(item):
                        raise RuntimeError('supervision_event_queue_full')
                if not waiting and not bulk:
                    LOG.warning('event=supervision.events_deferred')
        self.database = database
        self.notifications = {entry['id'] for entry in notifications}
        self.viewer_certificate = certificate
        self.states = states
        if failed is not None:
            raise failed
        if waiting or (bulk and not deferred):
            self._progress = self._flush()

    @staticmethod
    def _prepare(conn, read, rows):
        items = [json.loads(payload) for _, payload in rows]
        saved = None
        if read.select(conn, "SELECT 1 FROM sqlite_master WHERE name='operational_checkpoints'"):
            marker = read.select(conn, 'SELECT signature FROM operational_checkpoints WHERE key=?', (CHECKPOINT,))
            saved = marker[0][0] if marker else None
        # Tras un corte puede faltar la retirada de todo un lote de la versión anterior.
        start = next((i + 1 for i, item in enumerate(items) if item['token'] == saved), 0)
        batch = []
        included = set()
        for item in items[start:start+EVENT_BATCH]:
            if saved == item['token'] + ':partial':
                item.update(session=None, states={})
            if batch and len(item['notifications']) > NOTIFICATION_BATCH:
                break
            item['notifications'] = _missing(conn, item['notifications'], read, item['token'])
            item['notifications'] = [n for n in item['notifications'] if n['event_id'] not in included]
            included.update(n['event_id'] for n in item['notifications'])
            if batch and len(included) > NOTIFICATION_BATCH:
                break
            batch.append(item)
            if len(included) >= NOTIFICATION_BATCH:
                break
        return rows[:start], (rows[start:start+len(batch)], batch, saved)

    def _prepare_rows(self, rows):
        # El lector trabaja sobre una copia de la cabecera ya guardada. Solo el
        # supervisor confirma la cola y escribe en el búfer, en orden de captura.
        key = self.queue.key
        read = _Read(self._resume)
        self._resume = None

        def prepare(conn, metrics):
            return self._prepare(conn, metrics, rows)

        if (sum(len(payload) for _, payload in rows) <= INLINE_LIMIT
                and sum(payload.count(b'"id":') for _, payload in rows) <= FILTER_GROUP):
            return self._read('events_prepare', prepare, key, read)
        result = Future()

        def run():
            try:
                result.set_result(self._read('notification_filter', prepare, key, read))
            except Exception as error:
                result.set_exception(error)

        threading.Thread(target=run, name='viewer-notification-filter', daemon=True).start()
        self._reader = read, result
        return None

    def _flush(self):
        pending = self.queue.pending
        if not pending:
            return False
        if self._batch is None:
            if self._reader is None:
                prepared = self._prepare_rows(pending.batch(max(LEGACY_BATCH, EVENT_BATCH)))
                if self._reader is not None:
                    return True
            else:
                read, result = self._reader
                if not result.done():
                    return True
                self._reader = None
                prepared = result.result()
                if prepared is None:
                    self._resume = read.resume
            if prepared is None:
                return False
            if database_key(self.path) != self.queue.key:
                raise RuntimeError('supervision_database_changed')
            confirmed, batch = prepared
            if confirmed:
                pending.confirm(confirmed)
            self._batch = batch
        rows, items, saved = self._batch
        if not rows:
            self._batch = None
            return True
        # Una entrada antigua puede contener todo el historial. Se confirma el inicio una
        # sola vez y el certificado al final. Los identificadores permiten reanudar sin
        # depender de la posición de los avisos ya registrados.
        notices = items[0]['notifications']
        partial = len(notices) > NOTIFICATION_BATCH
        batch = [dict(items[0], notifications=notices[:NOTIFICATION_BATCH], certificate=None)] if partial else items
        marker = items[-1]['token'] + (':partial' if partial else '')

        def apply(conn):
            events.initialize(conn)
            if _marker(conn) != saved:
                raise RuntimeError('supervision_checkpoint_changed')
            for item in batch:
                self._apply(conn, item)
            if marker != saved:
                conn.execute('INSERT OR REPLACE INTO operational_checkpoints VALUES(?,?,?)',
                             (CHECKPOINT, marker, items[-1]['at']))

        self._batch = None
        operation = 'events_replay_startup' if batch[0]['session'] else 'events_replay'
        if not self.queue.write(apply, operation):
            # El turno no se obtuvo o se deshizo. Se conserva el filtro hasta
            # comprobar de nuevo la marca en la transacción siguiente.
            if partial or any(len(raw) > INLINE_LIMIT for _, raw in rows):
                self._batch = rows, items, saved
            return False
        if partial:
            items[0].update(session=None, states={}, notifications=notices[NOTIFICATION_BATCH:])
            self._batch = rows, items, marker
        else:
            pending.confirm(rows)
        if not pending:
            LOG.info('event=supervision.events_recovered')
        return True

    def drain(self, stop, seconds):
        # Se cede el turno entre lotes. Tras un bloqueo se espera al siguiente sondeo.
        deadline = time.monotonic() + seconds
        while self._progress and self.queue is not None and self.queue.pending and time.monotonic() < deadline:
            if stop.wait(0.025 if self._reader else 0.005):
                break
            self._progress = self._flush()

    @staticmethod
    def _apply(conn, record):
        now = record['at']
        if record['session']:
            events.install_operation_triggers(conn)
            events.runtime_started(conn, 'web', now=now, session=record['session'])
        for key, value in record['states'].items():
            service = key == 'gateway.service'
            # El orden de captura prevalece si se atrasa el reloj. El evento conserva su hora real.
            previous = conn.execute('SELECT source_at FROM operational_checkpoints WHERE key=?', (key,)).fetchone()
            events.observe(conn, key, value, code='communications.state' if service else 'gateway.database.state',
                           source_at=max(now, previous[0]) if previous else now, occurred_at=now, observed_at=now,
                           initial=True, level='warning' if not service and not value else 'info')
        for item in record['notifications']:
            code = 'notification.' + item.get('kind', 'event')
            origin = _origin(item)
            events.append(conn, code, source='supervision.notification',
                origin=origin, device_uid=events.historical_uid(conn, origin, item['at']),
                event_id=item['event_id'],
                occurred_at=item['at'], observed_at=now,
                level='error' if item['severity'] == 'critical' else 'warning' if item['severity'] == 'warning' else 'info',
                data=dict(reason=item['key'], name=item['title'], state=item.get('kind', 'event')))
        if record['certificate'] is not None:
            events.append(conn, 'viewer.certificate.observed', source='supervision.certificate',
                          origin=255, data=record['certificate'], observed_at=now)

    def maintenance(self):
        if not events.MAINTENANCE_STATE.is_file() or not self.path.is_file():
            return
        stamp = database_key(self.path), events.MAINTENANCE_STATE.stat().st_mtime_ns
        if stamp == self.maintenance_stamp and not self.maintenance_pending:
            return
        import maintenanceapi
        operation = maintenanceapi.run('status').get('operation')
        if operation and not record_maintenance(self.path, operation):
            return
        self.maintenance_stamp = stamp
        self.maintenance_pending = bool(operation and operation.get('state') == 'pending')


def record_maintenance(path, operation):
    """Se reintenta solo el registro de la operación que el sistema ya guardó."""
    phases = {'pending': 'requested', 'completed': 'confirmed', 'timeout': 'unconfirmed'}
    target, state = operation['target'], operation['state']
    if target not in ('web', 'communications', 'gateway') or state not in phases:
        raise ValueError('maintenance_operation_invalid')
    requested = operation['requested_at']
    ids = {key: uuid.uuid5(uuid.NAMESPACE_OID, 'maintenance:' + operation['id'] + ':' + stage).hex
           for key, stage in phases.items()}
    try:
        with closing(gateway_connect(Path(path).absolute().as_uri() + '?mode=rw',
                                     uri=True, timeout=WRITE_WAIT)) as conn, conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='operational_events'").fetchone():
                events.initialize(conn)
            known = {row[0] for row in conn.execute(
                'SELECT event_id FROM operational_events WHERE event_id IN (?,?,?)', tuple(ids.values()))}
            # La petición puede seguir pendiente de registro al reiniciarse el
            # visor. El archivo conserva la hora y el identificador originales.
            stages = ('pending',) if state == 'pending' else ('pending', state)
            for key in stages:
                if ids[key] in known or (key == 'timeout' and ids['completed'] in known):
                    continue
                events.append(conn, target + '.restart.' + phases[key], source='web.operation',
                              event_id=ids[key], occurred_at=requested if key == 'pending' else None,
                              data=dict(operation_id=operation['id'], state=key, source_at=requested))
    except sqlite3.OperationalError as error:
        if not is_busy(error):
            raise
        LOG.warning('event=supervision.busy operation=maintenance_record sqlite_errorcode=%d',
                    error.sqlite_errorcode)
        return False
    return True


def record_action(path, code, *, origin=255, data=None, event_id=None, occurred_at=None, device_uid=events.AUTO_UID):
    if not Path(path).is_file():
        raise RuntimeError('No se puede acceder al registro de operaciones del gateway.')
    with closing(gateway_connect(path, timeout=2)) as conn, conn:
        events.initialize(conn)
        return events.append(conn, code, origin=origin, source='web.operation', data=data, event_id=event_id, occurred_at=occurred_at, device_uid=device_uid)
