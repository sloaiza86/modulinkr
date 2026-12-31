#!/usr/bin/env python3
"""Adaptación del contrato local del visor a la API HTTPS autenticada de la VM."""
from __future__ import annotations

import hashlib
import base64
import gzip
import hmac
import logging
import threading
import time
import secrets

import anyio
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

import cloud_runtime
from cloud_client import CloudError
from gui_v2 import accepts_gzip

LOG = logging.getLogger('modulinkr.data')
router = APIRouter(prefix='/api/datos')
MAX_POINTS_CAP = 2000
QUARANTINE_REASONS = {'unknown_node', 'no_channels', 'length_mismatch', 'identity_conflict'}
_review_key = secrets.token_bytes(32)


def api_error(error):
    # La identidad mTLS pertenece al Gateway; su rechazo no cierra la sesión del navegador.
    status = 503 if error.status == 401 or error.code in ('client_certificate_not_authorized', 'certificate_revoked') else error.status
    return HTTPException(status, {'code': error.code})


def cloud_request(method, path, **options):
    try:
        return cloud_runtime.request(method, path, **options)
    except CloudError as error:
        raise api_error(error) from None


@router.get('/locations')
def node_locations():
    return cloud_request('GET', 'locations')


def _quarantine_actor(request):
    if not getattr(getattr(request, 'state', None), 'identity_subject', None):
        raise HTTPException(403, {'code': 'operator_session_required'})
    if request.headers.get('x-modulinkr-quarantine') != '1':
        raise HTTPException(403, {'code': 'quarantine_review_required'})
    cookie = request.cookies.get('modulinkr_s', '')
    if not cookie:
        raise HTTPException(403, {'code': 'operator_session_required'})
    return hashlib.sha256(cookie.encode()).hexdigest()


def _deletion_body(body):
    if not isinstance(body, dict):
        raise HTTPException(400, {'code': 'quarantine_scope_invalid'})
    scope = body.get('scope')
    if scope == 'selected' and set(body) == {'scope', 'ids'}:
        ids = body['ids']
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 50 or
                any(not isinstance(value, str) or not value.isascii() or not value.isdigit()
                    or not 1 <= len(value) <= 19 or not 0 < int(value) <= 9223372036854775807 for value in ids)):
            raise HTTPException(400, {'code': 'quarantine_ids_invalid'})
        return body
    if scope == 'filtered' and set(body) == {'scope', 'origin', 'motivo'}:
        origin, reason = body['origin'], body['motivo']
        if (type(origin) is not int or not 0 <= origin <= 254 or not isinstance(reason, str)
                or reason and reason not in QUARANTINE_REASONS or not (origin or reason)):
            raise HTTPException(400, {'code': 'quarantine_filter_invalid'})
        return dict(scope=scope, origin=origin, reason=reason)
    if scope == 'all' and set(body) == {'scope'}:
        return body
    raise HTTPException(400, {'code': 'quarantine_scope_invalid'})


def _review_signature(token, target, actor):
    value = hmac.new(_review_key, (token + '.' + target + '.' + actor).encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


@router.post('/cuarentena/borrado/preparar')
def preparar_borrado_cuarentena(body: dict, request: Request):
    actor = _quarantine_actor(request)
    configuration = cloud_runtime.settings()
    target = cloud_runtime.connection_id(configuration)[:32]
    result = cloud_request('POST', 'quarantine/deletion-plans',
                           body=_deletion_body(body), actor=actor, configuration=configuration)
    token = result['token']
    if not isinstance(token, str) or not 32 <= len(token) <= 43 or '.' in token:
        raise HTTPException(503, {'code': 'api_response_invalid'})
    return {**result, 'token': token + '.' + target + '.' + _review_signature(token, target, actor)}


@router.post('/cuarentena/borrado/confirmar')
def confirmar_borrado_cuarentena(body: dict, request: Request):
    actor = _quarantine_actor(request)
    if set(body) != {'token'} or not isinstance(body['token'], str) or not 1 <= len(body['token']) <= 128:
        raise HTTPException(400, {'code': 'quarantine_confirmation_invalid'})
    parts = body['token'].split('.')
    if len(parts) != 3 or not body['token'].isascii() or not hmac.compare_digest(parts[2], _review_signature(parts[0], parts[1], actor)):
        raise HTTPException(409, {'code': 'deletion_plan_expired_or_used'})
    configuration = cloud_runtime.settings()
    if parts[1] != cloud_runtime.connection_id(configuration)[:32]:
        raise HTTPException(409, {'code': 'quarantine_target_changed'})
    result = cloud_request('POST', 'quarantine/deletion-plans/confirm', body={'token': parts[0]},
                           actor=actor, configuration=configuration)
    if isinstance(result, dict) and all(type(result.get(key)) is int for key in ('reviewed', 'deleted', 'skipped')):
        reviewed, deleted, skipped = result['reviewed'], result['deleted'], result['skipped']
        if 0 <= deleted <= reviewed and reviewed == deleted + skipped:
            LOG.info('event=quarantine.deletion_confirmed actor=%s reviewed=%d deleted=%d',
                     request.state.identity_subject, reviewed, deleted)
    return result


def _read_quarantine(origin=0, reason='', limit=50, offset=0, summary_only=False):
    if reason and reason not in QUARANTINE_REASONS:
        raise HTTPException(400, {'code': 'quarantine_reason_invalid'})
    result = cloud_request('GET', 'quarantine/summary' if summary_only else 'quarantine/records',
                           params=None if summary_only else dict(origin=origin, reason=reason, limit=limit, offset=offset))
    return result


@router.get('/cuarentena/resumen')
def cuarentena_resumen():
    return _read_quarantine(summary_only=True)


@router.get('/cuarentena')
def cuarentena(origin: int = Query(0, ge=0, le=254), motivo: str = '',
               limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=10_000_000)):
    return _read_quarantine(origin, motivo, limit, offset)


_LGV_TTL_S = 300.0
_lgv_cache = {}
_lgv_lock = threading.Lock()


def clear_cache():
    with _lgv_lock:
        _lgv_cache.clear()


def last_good_cloud(node_id: int) -> dict:
    """Conserva también el resultado vacío para no repetir esperas en cada sondeo."""
    if type(node_id) is not int or not 1 <= node_id <= 254:
        return {}
    now = time.monotonic()
    try:
        configuration = cloud_runtime.settings()
        key = (cloud_runtime.connection_id(configuration), cloud_runtime.gateway_uid(), node_id)
    except CloudError:
        return {}
    with _lgv_lock:
        hit = _lgv_cache.get(key)
        if hit is not None and now - hit[0] < _LGV_TTL_S:
            return hit[1]
    try:
        result = cloud_runtime.request('GET', 'measurements/last-values', params={'node_id': node_id}, timeout=5, configuration=configuration)
        if not isinstance(result, dict):
            raise CloudError('api_response_invalid')
    except CloudError as error:
        LOG.warning('event=api.last_values_failed origin=%d code=%s', node_id, error.code)
        result = {}
    with _lgv_lock:
        for entry in list(_lgv_cache):
            if now - _lgv_cache[entry][0] >= _LGV_TTL_S:
                del _lgv_cache[entry]
        _lgv_cache[key] = (now, result)
    return result


@router.get('/nodos')
def nodos(incluir_anteriores: bool = False, unificar: bool = False):
    return cloud_request('GET', 'catalog/nodes', params={'include_previous': incluir_anteriores, 'unify': unificar})


def measurement_response(request: Request, payload):
    headers = {'Vary': 'Accept-Encoding'}
    response = JSONResponse(payload, headers=headers)
    if len(response.body) >= 2048 and accepts_gzip(request):
        body = gzip.compress(response.body, compresslevel=1, mtime=0)
        if len(body) < len(response.body):
            return Response(body, media_type='application/json', headers={**headers, 'Content-Encoding': 'gzip'})
    return response


@router.get('/series')
def series(request: Request, channels: str = Query(...), desde: str = Query(...), hasta: str = Query(...),
           max_puntos: int = Query(800), via: str = 'all', unificar: bool = False, include_sources: bool = True):
    params = dict(channels=channels, start=desde, end=hasta, max_points=max(10, min(max_puntos, MAX_POINTS_CAP)),
                  source=via, unify=unificar)
    if not include_sources:
        params['include_sources'] = False
    result = cloud_request('GET', 'measurements/series', params=params)
    return measurement_response(request, {'desde': result['start'], 'hasta': result['end'], 'series': result['series']})


@router.get('/writes/catalog')
def write_catalog(start: str, end: str):
    return cloud_request('GET', 'measurements/writes/catalog', params=dict(start=start, end=end))


@router.get('/writes')
def write_history(start: str, end: str, before: str | None = Query(None, max_length=80),
                  limit: int = Query(50, ge=1, le=500), series: list[str] | None = Query(None, max_length=128)):
    params = dict(start=start, end=end, limit=limit)
    if series is not None:
        params['series'] = series
    if before is not None:
        params['before'] = before
    return cloud_request('GET', 'measurements/writes', params=params)


CSV_STREAM_TYPE = 'application/vnd.modulinkr.csv-stream'


class CloudCsvResponse(StreamingResponse):
    def __init__(self, params):
        self.params = params
        super().__init__(iter(()), media_type='text/csv')

    async def __call__(self, scope, receive, send):
        # El resultado se abre antes de las cabeceras para conservar errores HTTP verificables.
        with anyio.CancelScope(shield=True):
            client_context = cloud_runtime.lease()
            try:
                client = await anyio.to_thread.run_sync(client_context.__enter__)
                export_context = client.export(self.params)
                try:
                    response = await anyio.to_thread.run_sync(export_context.__enter__)
                except BaseException:
                    await anyio.to_thread.run_sync(lambda: client_context.__exit__(None, None, None))
                    raise
            except CloudError as error:
                raise api_error(error) from None
        try:
            framed = 'headers' in scope and Request(scope).headers.getlist('accept') == [CSV_STREAM_TYPE]
            self.body_iterator = self._chunks(response, framed=framed)
            if framed:
                self.headers['Content-Type'] = CSV_STREAM_TYPE
                self.headers['Cache-Control'] = 'no-store'
                self.headers['Vary'] = 'Accept'
            else:
                self.headers['Content-Type'] = 'text/csv; charset=utf-8'
                disposition = response.headers.get('content-disposition', '')
                if disposition.startswith('attachment; filename="modulinkr_') and len(disposition) < 160 and '\n' not in disposition and '\r' not in disposition:
                    self.headers['Content-Disposition'] = disposition
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await anyio.to_thread.run_sync(lambda: export_context.__exit__(None, None, None))
                finally:
                    await anyio.to_thread.run_sync(lambda: client_context.__exit__(None, None, None))

    async def _chunks(self, response, *, framed=False):
        size = 0
        iterator = response.iter_bytes()
        sentinel = object()
        # Las versiones anteriores del Servidor indicaban el recorte en la última fila con HTTP 200.
        truncated = b'\r\n# truncado en,500000,filas,,,,,,,,\r\n'
        tail = b''
        while True:
            chunk = await anyio.to_thread.run_sync(lambda: next(iterator, sentinel))
            if chunk is sentinel:
                break
            tail = (tail + chunk[-len(truncated):])[-len(truncated):]
            size += len(chunk)
            yield chunk
        if tail == truncated or not tail.endswith(b'\n'):
            raise CloudError('api_response_invalid')
        if framed:
            # WebKit puede dar por terminada una descarga interrumpida incluso al final de una fila.
            yield f'\x00MLCSV1:{size:016x}\x00'.encode('ascii')


@router.get('/csv')
def export_csv(channels: str = Query(...), desde: str = Query(...), hasta: str = Query(...),
               via: str = 'all', unificar: bool = False):
    return CloudCsvResponse(dict(channels=channels, start=desde, end=hasta, source=via, unify=unificar))


@router.get('/gateway/disponibilidad')
def gateway_availability(desde: str, hasta: str, puntos: int = Query(96, ge=1, le=2000), equipo: str = 'gateway'):
    return cloud_request('GET', 'availability', params=dict(start=desde, end=hasta, points=puntos, equipment=equipo))


@router.get('/gateway/recursos')
def gateway_resources(metrica: str, desde: str, hasta: str, equipo: str = 'gateway', puntos: int = Query(2000, ge=16, le=2000)):
    return cloud_request('GET', 'resources', params=dict(metric=metrica, start=desde, end=hasta, equipment=equipo, points=puntos))
