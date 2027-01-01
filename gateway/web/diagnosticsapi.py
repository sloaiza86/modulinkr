"""Consulta autenticada del diagnóstico local del gateway."""
import heapq
import json
import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, asynccontextmanager, closing
from pathlib import Path
import sqlite3
import threading
import time
import zlib
from typing import Literal, NamedTuple
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

import operational_events
from gateway_diagnostics import BLOCK_SIZE, MAX_SEARCH_BYTES, block_is_current, excluded_blocks, indexed_blocks
from sqlite_contention import gateway_connect, is_busy

LOG = logging.getLogger('modulinkr.web.diagnostics')
DB_PATH = Path(os.environ.get('MODULINKR_DIAGNOSTIC_DB', '/var/lib/modulinkr-diagnostics/diagnostic.sqlite'))
SERVER_SERVICES = ('api', 'consumer', 'monitor', 'alarms')


_VISIBLE = """instr(message,'event=diagnostic.trace ')=0
          AND instr(message,'event=diagnostic.changed ')=0
          AND instr(message,'event=diagnostic.change_failed ')=0
          AND instr(message,'event=quarantine.deletion_confirmed ')=0"""
_PUBLIC = """CASE WHEN instr(message,' actor=')>0
              AND (instr(message,'event=lirki.action ')>0 OR instr(message,'event=lirki.equipment ')>0)
              THEN substr(message,1,instr(message,' actor=')-1) END"""
_MAX_RAW = 512 * 1024
_MAX_CACHE = 4 * 1024 * 1024
_PREFETCH = 3
# Ninguno de estos bytes forma parte de una secuencia UTF-8 válida.
_RECORD = b'\xff'
_FIELD = b'\xfe'
_refresh_lock = threading.Lock()
_projection_page = threading.Lock()
_READ_RETRIES = (0.05, 0.15, 0.4)
_startup_done = threading.Event()
_startup_done.set()


class _Block(NamedTuple):
    version: bytes
    since: float
    oldest: float
    latest: tuple[float, int]
    data: bytes


_projection: dict[int, _Block] = {}
_deferred: dict[bytes, int] = {}


class _BlockChanged(Exception):
    """El sello de la página ya no coincide con el del bloque."""


def _build(connection, block, version, since, stop):
    first = block * BLOCK_SIZE
    end = first + BLOCK_SIZE
    # Un mismo arranque suele abarcar todo el bloque.
    boots = {}
    boot_size = 0
    data = bytearray(_RECORD)
    oldest = float('inf')
    latest = None
    while first < end:
        if stop and stop.is_set():
            return None
        # Una restauración puede recuperar el sello inicial entre dos páginas.
        # Se comprueba cada una en su propia instantánea, incluso si está vacía.
        # Se alternan las páginas de los lectores en segundo plano. La compresión
        # y las consultas interactivas siguen su curso sin esperar este turno.
        with _projection_page, connection:
            connection.execute('BEGIN')
            rows = connection.execute(f'''WITH page AS (
                    SELECT id,occurred,message,source,boot,priority,
                           typeof(message)='text' AND typeof(source)='text'
                           AND typeof(boot)='text' AND length(CAST(boot AS BLOB))<=256
                           AND typeof(priority)='integer'
                           AND length(CAST(message AS BLOB))+length(CAST(source AS BLOB))<={MAX_SEARCH_BYTES} AS valid
                    FROM diagnostic_lines WHERE id>=? AND id<? AND occurred>=?
                    ORDER BY id LIMIT 64)
                SELECT id,occurred,CASE WHEN valid THEN message END,CASE WHEN valid THEN source END,
                       CASE WHEN valid THEN boot END,CASE WHEN valid THEN priority END,
                       CASE WHEN valid AND ({_VISIBLE}) THEN ({_PUBLIC}) || source ELSE '' END
                FROM page''', (first, end, since)).fetchall()
            if not block_is_current(connection, block, version):
                raise _BlockChanged
        if not rows:
            break
        for key, stamp, message, source, boot, priority, public in rows:
            if message is None or not isinstance(stamp, (float, int)) or not math.isfinite(stamp):
                return None
            oldest = min(oldest, stamp)
            if latest is None or (stamp, key) > latest:
                latest = stamp, key
            # La búsqueda admite coincidencias entre el final del mensaje y el
            # principio del servicio. Se conserva la longitud en bytes para separarlos.
            service = source.encode()
            boot_id = boot.encode()
            if boot_id not in boots:
                boot_size += len(boot_id) + bool(boots)
                boots[boot_id] = len(boots)
            header = f'{key} {stamp} {priority} {boots[boot_id]} {len(service)}'.encode()
            record = header + _FIELD + message.encode() + service
            if public is not None:
                record += _FIELD + public.encode()
            if boot_size + len(data) + len(record) + 1 > _MAX_RAW:
                return None
            data.extend(record)
            data.extend(_RECORD)
        first = rows[-1][0] + 1
        if len(rows) < 64:
            break
    if latest:
        return _Block(version, since, oldest, latest, zlib.compress(_FIELD.join(boots) + data, 4))


def _versions(connection):
    with connection:
        connection.execute('BEGIN')
        return dict(indexed_blocks(connection))


def _read_block(uri, block, version, since, stop):
    with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as conn:
        return _build(conn, block, version, since, stop)


def refresh_projection(stop=None):
    """Actualiza en memoria los bloques cerrados que aún conservan su sello."""
    global _projection, _deferred
    with _refresh_lock:
        if not DB_PATH.is_file():
            _projection = {}
            _deferred = {}
            return False
        since = time.time() - 7 * 86400
        uri = DB_PATH.absolute().as_uri() + '?mode=ro'
        with ExitStack() as stack:
            conn = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=0.2)))
            versions = _versions(conn)
            _projection = {b: p for b, p in _projection.items()
                           if versions.get(b) == p.version and p.since <= since <= p.oldest}
            size = sum(len(p.data) for p in _projection.values())
            # De cada bloque descartado solo se conserva el tamaño necesario
            # mientras siga vigente su sello. No se vuelve a leer si no cabe.
            _deferred = {v: _deferred[v] for v in versions.values() if v in _deferred}
            pending = [b for b in sorted(versions, reverse=True)
                       if b not in _projection and _deferred.get(versions[b], 0) <= _MAX_CACHE - size]
            # Se preparan en paralelo los bloques cuando quedan al menos 16 pendientes.
            # Cada conexión verifica sus páginas. Este hilo publica los bloques
            # del más reciente al más antiguo y aplica el límite de la caché.
            ahead = {}
            pool = None
            if len(pending) >= 16:
                pool = stack.enter_context(ThreadPoolExecutor(max_workers=_PREFETCH,
                                                               thread_name_prefix='diagnostic-block'))
            for index, block in enumerate(pending):
                if stop and stop.is_set():
                    return
                version = versions[block]
                future = ahead.pop(block, None)
                if _deferred.get(version, 0) > _MAX_CACHE - size:
                    continue
                if pool and future is None:
                    for other in pending[index + 1:index + 1 + _PREFETCH]:
                        ahead[other] = pool.submit(_read_block, uri, other, versions[other], since, stop)
                try:
                    item = future.result() if future else _build(conn, block, version, since, stop)
                except _BlockChanged:
                    # Se podrá reconstruir en la siguiente pasada aunque vuelva el mismo sello.
                    continue
                except (ValueError, sqlite3.DataError):
                    item = None
                if stop and stop.is_set():
                    return
                if not item or size + len(item.data) > _MAX_CACHE:
                    _deferred[version] = len(item.data) if item else _MAX_CACHE + 1
                    continue
                _deferred.pop(version, None)
                # Cada bloque terminado se conserva si la lectura siguiente falla.
                # La consulta contrasta el sello dentro de su propia transacción.
                _projection = {**_projection, block: item}
                size += len(item.data)
            # Una escritura entre páginas invalida el bloque entero.
            current = _versions(conn)
            _projection = {b: p for b, p in _projection.items() if current.get(b) == p.version}
            return True


def _update(stop):
    if not _projection:
        _startup_done.clear()
    try:
        _refresh_loop(stop)
    finally:
        _startup_done.set()


def _waiting_for_rollback(error, attempts):
    # Solo el colector puede recuperar un diario pendiente. Los demás errores
    # de permisos o de lectura no se resuelven al renovar la conexión.
    return (getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_READONLY_ROLLBACK
            and attempts < len(_READ_RETRIES))


def _refresh_loop(stop):
    # La espera se hace fuera de la transacción y del bloqueo de actualización.
    attempts = 0
    failure = None
    startup = iter((1, 1, 2, 4, 8))
    while not stop.is_set():
        try:
            ready = refresh_projection(stop)
        except Exception as error:
            details = type(error).__name__, getattr(error, 'sqlite_errorcode', None)
            if is_busy(error) or _waiting_for_rollback(error, attempts):
                if not attempts:
                    LOG.info('event=diagnostic.projection_busy type=%s code=%s', *details)
                if attempts == len(_READ_RETRIES):
                    LOG.warning('event=diagnostic.projection_delayed type=%s code=%s', *details)
                delay = _READ_RETRIES[attempts] if attempts < len(_READ_RETRIES) else 1
                attempts += 1
            else:
                if failure != details:
                    LOG.warning('event=diagnostic.projection_failed type=%s code=%s', *details)
                failure = details
                attempts = 0
                delay = 30
        else:
            if stop.is_set():
                return
            if ready and (attempts or failure):
                LOG.info('event=diagnostic.projection_recovered retries=%d', attempts)
                attempts = 0
                failure = None
            # Se da margen al colector para publicar los primeros sellos.
            # Si no hay bloques cerrados se vuelve a la cadencia habitual.
            delay = 30 if _projection else next(startup, 30)
        if delay == 30:
            _startup_done.set()
            startup = iter(())
        stop.wait(delay)


@asynccontextmanager
async def _lifespan(app):
    global _projection
    stop = threading.Event()
    worker = threading.Thread(target=_update, args=(stop,), name='diagnostic-projection', daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        await run_in_threadpool(worker.join)
        _projection = {}
        _deferred.clear()


router = APIRouter(prefix='/api/logs/diagnostico', lifespan=_lifespan)


class Detail(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    service: Literal['gateway', 'web', 'wifi', 'bacnet', 'api', 'consumer', 'monitor', 'alarms']
    enabled: bool


def trace_request(status, elapsed_ms, write):
    import netstatus
    operational_events.diagnostic_trace(netstatus.DB_PATH, 'web', status=status, duration_ms=elapsed_ms, write=write)


def remote_services(token, change):
    import cloud_runtime
    from cloud_client import CloudError
    remote = bool(change and change.service in SERVER_SERVICES)
    try:
        result = cloud_runtime.request('POST' if remote else 'GET', 'diagnostics/services', bearer=token,
                                       body=change.model_dump() if remote else None, timeout=4)
        rows = result['services']
        if not isinstance(rows, list) or len(rows) != len(SERVER_SERVICES):
            raise ValueError()
        for row in rows:
            if (not isinstance(row, dict) or set(row) != {'service', 'enabled', 'expires_at'}
                    or type(row['enabled']) is not bool
                    or (type(row['expires_at']) is not int if row['enabled'] else row['expires_at'] is not None)):
                raise ValueError()
        if {row['service'] for row in rows} != set(SERVER_SERVICES):
            raise ValueError()
        return rows
    except CloudError as error:
        if remote:
            raise HTTPException(error.status, error.code) from None
    except (ValueError, KeyError, TypeError):
        if remote:
            raise HTTPException(503, 'diagnostic_services_unavailable') from None
    return []


def services(request, change=None):
    import netstatus
    token = getattr(request.state, 'diagnostic_bearer', None)
    if not token or not getattr(request.state, 'diagnostics_advanced', getattr(request.state, 'identity_can_manage', False)):
        raise HTTPException(403, 'diagnostic_administrator_required')
    local = bool(change and change.service in operational_events.DETAIL_FIELDS)
    changed = False
    try:
        path = Path(netstatus.DB_PATH).absolute().as_uri() + ('?mode=rw' if local else '?mode=ro')
        with closing(gateway_connect(path, uri=True, timeout=2)) as conn, conn:
            if local:
                conn.execute('BEGIN IMMEDIATE')
                changed = operational_events.set_detail(conn, change.service, change.enabled)
            rows = []
            for name in operational_events.DETAIL_FIELDS:
                expiry = operational_events.detail_expiry(conn, name)
                rows.append(dict(service=name, enabled=expiry is not None, expires_at=expiry))
    except (sqlite3.Error, OSError) as error:
        if local:
            LOG.warning('event=diagnostic.change_failed actor=%s service=%s enabled=%s type=%s',
                        request.state.identity_subject, change.service, change.enabled, type(error).__name__)
        raise HTTPException(503, 'diagnostic_services_unavailable') from None
    if changed:
        LOG.info('event=diagnostic.changed actor=%s service=%s enabled=%s',
                 request.state.identity_subject, change.service, change.enabled)
    remote = remote_services(token, change)
    return dict(services=rows+remote, server_available=bool(remote))


@router.get('/services')
def detail_status(request: Request):
    return services(request)


@router.post('/services')
def change_detail(request: Request, body: Detail):
    return services(request, body)


def _search(connection, params, *, older=False, limit=500, ranges=None):
    source = 'diagnostic_lines'
    scope = 'WHERE occurred>=:since'
    if older:
        source = 'diagnostic_lines NOT INDEXED'
        if 'cutoff' in params:
            scope += ' AND (occurred,diagnostic_lines.id) <= (:cutoff,:last_id)'
        if ranges is not None:
            params = dict(params, ranges=json.dumps(ranges))
            source = 'json_each(:ranges) AS span CROSS JOIN diagnostic_lines NOT INDEXED'
            scope += " AND diagnostic_lines.id BETWEEN json_extract(span.value,'$[0]') AND json_extract(span.value,'$[1]')"
    elif 'cutoff' in params:
        scope = 'WHERE (occurred,id) > (:cutoff,:last_id)'
    # Para cifras y signos se evita convertir a minúsculas cada registro.
    term = params['search']
    match = ('instr(body || source,:search)' if term.lower() == term.upper()
             else 'instr(lower(body || source),lower(:search))')
    # La búsqueda se aplica al texto autorizado. La visibilidad de la línea
    # se comprueba sobre el mensaje original, incluso si se ocultó el actor.
    return connection.execute(f'''WITH visible AS (
        SELECT diagnostic_lines.id, occurred, source, boot, priority, message,
               CASE WHEN :admin THEN message ELSE coalesce(({_PUBLIC}),message) END AS body
        FROM {source} {scope})
        SELECT id,occurred,source,boot,priority,body AS message FROM visible
        WHERE {match}>0 AND (:admin OR ({_VISIBLE}))
        ORDER BY occurred DESC,id DESC LIMIT :limit''', dict(params, limit=limit)).fetchall()


def _gaps(blocks):
    first = -(1 << 63)
    for block in sorted(blocks):
        start = block * BLOCK_SIZE
        if first < start:
            yield first, start - 1
        first = start + BLOCK_SIZE
    yield first, (1 << 63) - 1


def _order(row):
    return row['occurred'], row['id']


def _matches(data, term, admin):
    first = data.index(_RECORD)
    boots = data[:first].split(_FIELD)
    if first == len(data) - 1 or not data.endswith(_RECORD):
        raise ValueError()
    # Como lower() de SQLite, bytes.lower() solo convierte las letras ASCII.
    # El original conserva las mayúsculas y todos los bytes de la respuesta.
    folded = data if term.upper() == term else data.lower()
    pos = folded.find(term, first + 1)
    while pos >= 0:
        start = data.rfind(_RECORD, 0, pos) + 1
        end = data.index(_RECORD, pos)
        fields = data[start:end].split(_FIELD)
        if len(fields) not in (2, 3):
            raise ValueError()
        # Sin variante pública se usa el original. Una variante vacía oculta
        # la fila entera. Ni el identificador de arranque ni la cabecera se buscan.
        text = fields[1] if admin else fields[-1]
        if term in text.lower():
            key, stamp, priority, boot, size = fields[0].split()
            index = int(boot)
            split = len(text) - int(size)
            if not 0 <= split <= len(text) or not 0 <= index < len(boots):
                raise ValueError()
            yield dict(id=int(key), occurred=float(stamp), source=text[split:].decode(),
                       boot=boots[index].decode(), priority=int(priority), message=text[:split].decode())
        pos = folded.find(term, end + 1)


def _merge(blocks, rows, params, limit):
    # La fecha y el identificador determinan un orden único entre intervalos disjuntos.
    best = [(_order(row), row) for row in rows]
    heapq.heapify(best)
    cutoff = params['cutoff'], params['last_id']
    term = params['search'].encode().lower()
    for block in sorted(blocks.values(), key=lambda p: p.latest, reverse=True):
        if len(best) == limit and best[0][0] >= block.latest:
            break
        for row in _matches(zlib.decompress(block.data), term, params['admin']):
            order = _order(row)
            if order[0] >= params['since'] and order <= cutoff:
                if len(best) < limit:
                    heapq.heappush(best, (order, row))
                elif order > best[0][0]:
                    heapq.heapreplace(best, (order, row))
    return [row for _, row in sorted(best, reverse=True)]


def _scan_pages(connection, params, candidates):
    """Libera al colector entre páginas. Solo se reúnen resultados de bloques sellados."""
    matches = []
    scanned = {}
    page_size = 256
    for block, version in candidates.items():
        cached = _projection.get(block)
        if cached and cached.version == version and cached.since <= params['since']:
            continue
        start = block * BLOCK_SIZE
        rows = []
        for first in range(start, start + BLOCK_SIZE, page_size):
            with connection:
                connection.execute('BEGIN')
                if not block_is_current(connection, block, version):
                    break
                rows.extend(_search(connection, params, older=True, ranges=[(first, first + page_size - 1)]))
        else:
            scanned[block] = version
            if rows:
                matches = heapq.nlargest(500, matches + rows, key=_order)
    return scanned, matches


def _read_lines(connection, search, admin, *, wait_for_startup=True):
    params = dict(since=time.time()-7*86400, search=search, admin=admin)
    return _snapshot(connection, params, wait_for_startup)


def _snapshot(connection, params, wait_for_startup, prepared=None):
    search = params['search']
    candidates = []
    # La lectura solo puede usar bloques publicados antes de abrir su instantánea.
    cache = _projection
    connection.execute('BEGIN')
    boundary = connection.execute('''SELECT occurred,id FROM diagnostic_lines WHERE occurred>=:since
                                     ORDER BY occurred DESC,id DESC LIMIT 1 OFFSET 1024''', params).fetchone()
    if not boundary:
        return _search(connection, params)
    params.update(cutoff=boundary[0], last_id=boundary[1])
    rows = _search(connection, params)
    limit = 500 - len(rows)
    if not limit:
        return rows
    blocks = {}
    covered = set()
    if search:
        versions = {}
        try:
            versions = dict(indexed_blocks(connection))
            blocks = {b: p for b, p in cache.items() if versions.get(b) == p.version and p.since <= params['since']}
            covered.update(blocks)
            excluded = excluded_blocks(connection, versions, search)
            covered.update(excluded)
            for block in excluded:
                blocks.pop(block, None)
        except sqlite3.Error:
            # La búsqueda directa cubre cualquier intervalo sin un filtro válido.
            pass
        if wait_for_startup and not versions and not _startup_done.is_set():
            # El colector necesita escribir los sellos. Se libera la lectura antes de
            # esperar y se repite la consulta una sola vez en una instantánea nueva.
            connection.commit()
            _startup_done.wait(2)
            return _read_lines(connection, search, params['admin'], wait_for_startup=False)

        # La poda suele invalidar el primer bloque. Se lee al final junto al
        # bloque abierto, los registros recientes y cualquier intervalo sin sello.
        if prepared is None and len(versions) - len(covered) > 2:
            oldest = min(versions)
            missing = {b: v for b, v in versions.items() if b not in covered and b != oldest}
            connection.commit()
            base = {k: params[k] for k in ('since', 'search', 'admin')}
            results = _scan_pages(connection, base, missing)
            return _snapshot(connection, base, False, results)
        if prepared:
            scanned, matches = prepared
            # El límite es global. Si cambia un sello, también podrían cambiar
            # las 500 primeras coincidencias y se descarta todo el resultado previo.
            if all(versions.get(b) == v for b, v in scanned.items()):
                covered.update(scanned)
                for b in scanned:
                    blocks.pop(b, None)
                cutoff = params['cutoff'], params['last_id']
                candidates = [r for r in matches if _order(r) <= cutoff]
    if not covered:
        return rows + _search(connection, params, older=True, limit=limit)

    gaps = _search(connection, params, older=True, limit=limit, ranges=list(_gaps(covered)))
    # Los bloques son inmutables. Una vez leídos los intervalos restantes se
    # libera al escritor antes de descomprimir y ordenar los resultados.
    connection.commit()
    try:
        if candidates:
            gaps = heapq.nlargest(limit, gaps + candidates, key=_order)
        return rows + _merge(blocks, gaps, params, limit)
    except (zlib.error, ValueError, TypeError, MemoryError):
        # La instantánea anterior ya terminó. Se repite la búsqueda entera.
        return _search(connection, dict(since=params['since'], search=search, admin=params['admin']))


@router.get('')
def lines(request: Request, search: str = Query('', max_length=200)):
    if not DB_PATH.is_file():
        return JSONResponse(status_code=503, content={'error': 'diagnostics_unavailable'})
    admin = bool(getattr(request.state, 'diagnostics_advanced', getattr(request.state, 'identity_can_manage', False)))
    uri = DB_PATH.absolute().as_uri() + '?mode=ro'
    for attempt in range(len(_READ_RETRIES) + 1):
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection, connection:
                connection.row_factory = sqlite3.Row
                rows = _read_lines(connection, search, admin)
            return {'lines': [{k: row[k] for k in row.keys() if k != 'id'} for row in rows]}
        except sqlite3.Error as error:
            # Se espera con la conexión cerrada y se repite la consulta entera.
            if not _waiting_for_rollback(error, attempt):
                break
            time.sleep(_READ_RETRIES[attempt])
    return JSONResponse(status_code=503, content={'error': 'diagnostics_read_failed'})
