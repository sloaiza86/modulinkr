#!/usr/bin/env python3
"""Configuración por red, disponibilidad de los nodos y actualización de firmware.

El visor encola cada solicitud en la base de datos local. El servicio del
Gateway elige la vía de transmisión y registra el avance de las operaciones.
"""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
import netstatus
import identity
import identityapi
import node_contract
import firmwaremeta
from mesh_config import configuration_result, read_public_config
from node_remote_backup import RemoteBackupError, RemoteNodeBackups, Target
from sqlite_contention import gateway_connect

LOG = logging.getLogger("modulinkr.web.ota")

DB_PATH = os.environ.get("MODULINKR_DB", "/home/practica/modulinkr_buffer.db")

# La aplicación sola, que es lo que se envía por radio. El binario de al lado
# (`nodo.bin`) lleva además gestor de arranque y tabla de particiones y solo
# sirve para flashear un Atom virgen por USB.
SERVICE_DIR = Path(__file__).resolve().parent.parent / "service"
APP_BIN = SERVICE_DIR / "nodo-app.bin"
APP_SHA = SERVICE_DIR / "nodo-app.bin.sha256"

# Tamaño del fragmento de difusión y lo que le añade el protocolo (cabecera de
# 11 B, CRC de 2 B, y el identificador y el índice que van en el payload).
FRAG_BYTES    = 160
FRAG_OVERHEAD = 64
# Ciclo de trabajo de la sub-banda de EN 300 220-1 en la que emite el gateway.
DUTY_LEGAL = 0.08


PROBE_CONFIG_WRITE = 0x01
PROBE_CONFIG_READ  = 0x02
PROBE_FIRMWARE     = 0x03
PROBE_WAIT_S     = 7.0


CONFIG_ERRORS = {
    "catalog_pending": "Falta recibir el catálogo actualizado del nodo. Su registro a través del supernodo todavía no ha terminado.",
    "mesh_no_route": "No hay una ruta reciente al nodo por LoRa ni por NB-IoT a través de un supernodo.",
    "lora_radio_unavailable": "No hay conexión con la radio LoRa del gateway. Comprueba su conexión USB.",
    "gateway_service_unavailable": "El servicio del gateway no está disponible. Comprueba su estado.",
    "lora_status_unknown": "No se pudo comprobar la conexión de la radio LoRa del gateway.",
    "node_no_response": "El nodo no responde por LoRa. Comprueba su alimentación y conexión.",
    "node_unavailable": "El nodo no está disponible para esta operación. Vuelve a comprobar su estado.",
    "node_status_unknown": "No se pudo comprobar la disponibilidad del nodo. Inténtalo de nuevo.",
    "config_read_busy": "Hay una importación de configuración en curso para este nodo. Espera a que termine.",
    "config_write_busy": "Hay un envío de configuración en curso para este nodo. Espera a que termine.",
}


def _radio_error() -> str:
    try:
        link = netstatus.gateway_link_state()
    except (OSError, sqlite3.Error):
        return "lora_status_unknown"
    if link.get("service_online") is False:
        return "gateway_service_unavailable"
    if link.get("service_online") is not True or link.get("lora_link") is None:
        return "lora_status_unknown"
    return "" if link["lora_link"] else "lora_radio_unavailable"


def _config_error(code: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=409,
                        content={"code": code, "error": CONFIG_ERRORS[code], **extra})


def _mesh_unavailable(origin: int) -> JSONResponse:
    with closing(_conn()) as c, c:
        missing = c.execute("SELECT 1 FROM identity_incidents WHERE origin=? AND kind='catalog_missing' AND active=1", (origin,)).fetchone()
    return _config_error('catalog_pending' if missing else 'mesh_no_route')


def _configuration_route(origin: int, purpose: int, mesh: bool) -> tuple | JSONResponse:
    """Elige la ruta para una lectura o un envío antes de reservar la operación."""
    route = _mesh_route(origin) if mesh else ("lora", None, None)
    if route[0] is None:
        return _mesh_unavailable(origin)
    if route[0] != "lora":
        return route

    reason = _radio_error()
    if not reason:
        with closing(_conn()) as conn:
            conflict = identity.blocked(conn, origin)
        if conflict:
            return JSONResponse(status_code=409, content={"code": "identity_conflict", "error": conflict})
        ready, reason = _probe_node_availability(origin, purpose)
        if ready:
            # La radio puede desconectarse mientras se espera la respuesta.
            disconnected = _radio_error()
            return _config_error(disconnected) if disconnected else route

    if mesh and reason in ("node_no_response", "lora_radio_unavailable", "lora_status_unknown"):
        alternate = _mesh_route(origin, prefer_cellular=True)
        if alternate[0] == "nbiot":
            return alternate
    return _config_error(reason)


def _probe_node_availability(origin: int, purpose: int) -> tuple[bool, str]:
    """Comprueba si el nodo puede atender la operación antes de encolarla.

    Una lectura reciente indica actividad, pero el nodo puede estar ocupado
    con otra configuración o una actualización de firmware.
    """
    try:
        with closing(_conn()) as c, c:
            cur = c.execute(
                """INSERT INTO node_probe (origin, para_que, created_ts, state)
                   VALUES (?, ?, ?, 'pending')""",
                (origin, purpose, time.time()))
            c.commit()
            probe_id = cur.lastrowid
    except sqlite3.Error:
        return False, "node_status_unknown"

    deadline = time.time() + PROBE_WAIT_S
    while time.time() < deadline:
        time.sleep(0.25)
        radio_error = _radio_error()
        if radio_error:
            return False, radio_error
        try:
            with closing(_conn()) as c, c:
                row = c.execute(
                    "SELECT state, listo, detail FROM node_probe WHERE id = ?",
                    (probe_id,)).fetchone()
        except sqlite3.Error:
            return False, "node_status_unknown"
        if row is None:
            return False, "node_status_unknown"
        if row[0] == "done":
            return bool(row[1]), "" if row[1] else "node_unavailable"
        if row[0] == "timeout":
            return False, "node_no_response"
    return False, _radio_error() or "node_no_response"


def _radio() -> tuple[int, int] | None:
    """Se consulta el perfil vigente antes de estimar el tiempo de transmisión."""
    import configapi
    try:
        profile = configapi.red_params()
    except (OSError, ValueError, RuntimeError) as error:
        LOG.warning("event=firmware_estimate.unavailable reason=%s retry=next_request", type(error).__name__)
        return None
    sf, bw = profile.get("sf"), profile.get("bw_khz")
    if type(sf) is not int or not 7 <= sf <= 12 or type(bw) is not int or bw not in (125, 250, 500):
        LOG.warning("event=firmware_estimate.unavailable reason=invalid_radio_profile retry=next_request")
        return None
    return sf, bw


def _toa_ms(length: int) -> float | None:
    """Time-on-Air de una trama, con la fórmula de Semtech.

    La estimación anterior era un valor fijo de 380 ms por fragmento, que solo
    vale para un ancho de banda y además contaba el fragmento sin lo que le
    añade el protocolo.
    """
    profile = _radio()
    if profile is None:
        return None
    sf, bw = profile
    de = 1 if (sf >= 11 and bw == 125) else 0
    num = 8 * length - 4 * sf + 28 + 16
    den = 4 * (sf - 2 * de)
    nsym = 8 + (((num + den - 1) // den) * 5 if num > 0 else 0)
    return (8 + 4.25 + nsym) * (float(1 << sf) / bw)

router = APIRouter(prefix="/api/config/lora")
mesh_router = APIRouter(prefix="/api/config/mesh")


def _mesh_route(origin, prefer_cellular=False):
    import node_commands
    with closing(_conn()) as c, c:
        identityapi.require(c, origin)
        link = netstatus.gateway_link_state()
        if not prefer_cellular and link.get('lora_link') and node_commands.route(c, origin, 'lora', time.time()):
            return 'lora', None, None
        cellular = node_commands.route(c, origin, 'nbiot', time.time())
        if link.get('mqtt_connected') and cellular:
            path, publisher = cellular
            return 'nbiot', path, publisher
    return None, None, None


@mesh_router.post('/enviar')
def mesh_enviar(body: dict = Body(...)):
    return enviar(body, mesh=True)


@mesh_router.post('/leer')
def mesh_leer(body: dict = Body(...)):
    return leer(body, mesh=True)


# La configuración completa debe caber en el espacio de reensamblado del nodo.
MAX_CONFIG_BYTES = node_contract.MESH_BYTES


def _conn() -> sqlite3.Connection:
    return gateway_connect(DB_PATH, timeout=5.0)


def _request_key(body, table, origin, payload=None):
    key = body.get('request_id', uuid.uuid4().hex)
    if not isinstance(key, str) or len(key) != 32 or any(ch not in '0123456789abcdef' for ch in key):
        return None
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return key, table, origin, digest


def _original(request, conn=None):
    if request is None:
        return JSONResponse(status_code=400, content={'code': 'node_configuration_invalid'})
    if conn is None:
        try:
            with closing(_conn()) as db:
                db.execute('BEGIN')
                return _original(request, db)
        except sqlite3.Error:
            return JSONResponse(status_code=503, content={'code': 'node_configuration_status_unavailable'})
    if not conn.execute("SELECT 1 FROM sqlite_schema WHERE name='node_configuration_requests'").fetchone():
        return None
    row = conn.execute("""SELECT kind,origin,digest,job_id FROM node_configuration_requests
                          WHERE request_id=?""", (request[0],)).fetchone()
    if not row:
        return None
    if tuple(row[:3]) == request[1:]:
        result = configuration_result(conn, row[0], row[3], time.time())
        if result:
            return {'id': result['id'], 'transport': result['transport']}
    return JSONResponse(status_code=409, content={'code': 'node_configuration_operation_conflict'})


def _track(conn, request, identifier):
    conn.execute("""CREATE TABLE IF NOT EXISTS node_configuration_requests(
        request_id TEXT PRIMARY KEY, kind TEXT NOT NULL, origin INTEGER NOT NULL, digest TEXT NOT NULL,
        job_id INTEGER NOT NULL, device_uid TEXT NOT NULL, device_epoch REAL NOT NULL,
        gateway_uid TEXT NOT NULL, gateway_epoch REAL NOT NULL, UNIQUE(kind,job_id))""")
    cursor = conn.execute("""INSERT INTO node_configuration_requests
        SELECT ?,?,?,?,?,n.uid,n.first_seen,g.uid,g.first_seen FROM identity_bindings n
        JOIN identity_bindings g ON g.origin=255 WHERE n.origin=? AND n.conflict=0 AND g.conflict=0""",
        (*request, identifier, request[2]))
    if cursor.rowcount != 1:
        raise sqlite3.IntegrityError('node_configuration_identity_missing')


@router.post("/enviar")
def enviar(body: dict = Body(...), mesh: bool = False):
    """Encola el envío a un nodo por la ruta disponible."""
    origin = body.get("origin")
    config = body.get("config")
    # Si no se indica una fecha de aplicación, el nodo la aplica al recibirla.
    try:
        apply_at = int(body.get("apply_at") or 0)
    except (TypeError, ValueError):
        return JSONResponse(status_code=400,
                            content={"error": "apply_at inválido"})
    if type(origin) is not int or not 1 <= origin <= 254:
        return JSONResponse(status_code=400,
                            content={"error": "origin fuera de 1-254"})
    if not isinstance(config, str) or not config.strip():
        return JSONResponse(status_code=400,
                            content={"error": "config vacío"})

    try:
        assigned = json.loads(config)
        node_contract.validate(assigned, usb=False)
    except (ValueError, RecursionError):
        return JSONResponse(status_code=400, content={"code": "node_configuration_invalid", "error": "Configuración no válida."})
    if assigned['node']['id'] != origin:
        return JSONResponse(status_code=409,content={'error':'Para cambiar el identificador utiliza USB; las órdenes remotas conservan la asignación.'})

    request = _request_key(body, 'config_push', origin, [assigned, apply_at])
    previous = _original(request)
    if previous is not None:
        return previous
    if apply_at and apply_at <= time.time():
        return JSONResponse(status_code=400,
                            content={"error": "apply_at ya ha pasado"})

    route = _configuration_route(origin, PROBE_CONFIG_WRITE, mesh)
    if isinstance(route, JSONResponse):
        return route
    transport, path, publisher = route

    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            identityapi.require(c,origin)
            previous = _original(request, c)
            if previous is not None:
                return previous
            if identity.active_configuration_id(c, origin, 'config_read') is not None:
                return _config_error('config_write_busy')
            bound=c.execute('SELECT uid FROM identity_bindings WHERE origin=?',(origin,)).fetchone()[0]
            deployment = identityapi.deployment(c)
            gateway = c.execute('SELECT uid FROM identity_bindings WHERE origin=255').fetchone()[0]
            if assigned['node'].get('deployment_id') not in (None,'',deployment):
                return JSONResponse(status_code=409,content={'error':'La configuración pertenece a otro despliegue.'})
            assigned['node']['deployment_id']=deployment
            config=json.dumps(assigned,ensure_ascii=False,separators=(',',':'))
            limit=MAX_CONFIG_BYTES
            data=config.encode('utf-8')
            if len(data)>limit:
                return JSONResponse(status_code=400,content={'error':f'La configuración ocupa {len(data)} B; esta ruta admite {limit} B.'})
            pending_id = identity.active_configuration_id(c, origin, 'config_push')
            if pending_id is not None:
                return _config_error("config_write_busy", id=pending_id)

            cur = c.execute(
                """INSERT INTO config_push (origin, config, created_ts, state,
                                            apply_at, transport, route_json, publisher)
                   VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)""",
                (origin, config, time.time(), apply_at, transport, json.dumps(path), publisher))
            push_id = cur.lastrowid
            _track(c, request, push_id)
            remote_backup = RemoteNodeBackups(DB_PATH)
            remote_backup.register_push(push_id, Target(deployment, gateway, origin, bound), uuid.uuid4().hex, conn=c)
            c.commit()
    except RemoteBackupError as e:
        LOG.warning('event=config_push.enqueue_failed code=%s', e.code)
        return JSONResponse(status_code=503, content={'code': e.code})
    except sqlite3.Error as e:
        LOG.warning("event=config_push.enqueue_failed error=%s", e)
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})

    LOG.info("event=config_push.enqueued id=%d origin=%d bytes=%d apply_at_epoch=%d",
             push_id, origin, len(data), apply_at)
    return {"id": push_id, "bytes": len(data),
            "fragmentos": -(-len(config.encode("utf-8")) // (144 if transport == "nbiot" else 176)), "transport": transport}


@router.post("/leer")
def leer(body: dict = Body(...), mesh: bool = False):
    """Solicita al nodo su configuración completa, incluidos los parámetros que omite el catálogo."""
    origin = body.get("origin")
    if type(origin) is not int or not 1 <= origin <= 254:
        return JSONResponse(status_code=400,
                            content={"error": "origin fuera de 1-254"})
    request = _request_key(body, 'config_read', origin)
    previous = _original(request)
    if previous is not None:
        return previous
    route = _configuration_route(origin, PROBE_CONFIG_READ, mesh)
    if isinstance(route, JSONResponse):
        return route
    transport, path, publisher = route
    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            identityapi.require(c,origin)
            previous = _original(request, c)
            if previous is not None:
                return previous
            if identity.active_configuration_id(c, origin, 'config_push') is not None:
                return _config_error('config_read_busy')
            pending_id = identity.active_configuration_id(c, origin, 'config_read')
            if pending_id is not None:
                return _config_error("config_read_busy", id=pending_id)
            cur = c.execute(
                """INSERT INTO config_read (origin, created_ts, state, transport, route_json, publisher)
                   VALUES (?, ?, 'pending', ?, ?, ?)""", (origin, time.time(), transport, json.dumps(path), publisher))
            read_id = cur.lastrowid
            _track(c, request, read_id)
            c.commit()
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})

    LOG.info("event=config_read.enqueued id=%d origin=%d", read_id, origin)
    return {"id": read_id, "transport": transport}


@mesh_router.post("/leer/cancelar")
def cancel_config_read(body: dict = Body(...)):
    """Solo se retira de la cola una lectura LoRa solicitada desde la API."""
    read_id = body.get("id")
    if type(read_id) is not int or not 1 <= read_id < 2**63:
        return JSONResponse(status_code=400, content={"code": "invalid_read_id"})
    try:
        with closing(_conn()) as c, c:
            # La migración de red gestiona sus propias lecturas.
            changed = c.execute(
                """UPDATE config_read SET state='cancelled', updated_ts=?
                   WHERE id=? AND transport='lora' AND state='pending'
                     AND NOT EXISTS (SELECT 1 FROM net_migration_reparto WHERE read_id=?)""",
                (time.time(), read_id, read_id)).rowcount
            if not changed:
                row = c.execute("SELECT state, transport FROM config_read WHERE id=?", (read_id,)).fetchone()
                if row is None:
                    return JSONResponse(status_code=404, content={"code": "config_read_not_found"})
                if row != ("cancelled", "lora"):
                    return JSONResponse(status_code=409, content={"code": "config_read_not_cancellable",
                                                                  "id": read_id, "state": row[0]})
    except sqlite3.Error:
        return JSONResponse(status_code=503, content={"code": "node_configuration_status_unavailable"})
    return {"id": read_id, "state": "cancelled"}


@router.get("/leer/estado")
def leer_estado(id: int):
    """Estado de una lectura. Con `done`, `config` trae el JSON del nodo."""
    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN')
            row = c.execute(
                """SELECT origin, state, config, detail, created_ts, transport, updated_ts,
                            received_fragments, total_fragments
                     FROM config_read WHERE id = ?""", (id,)).fetchone()
            result = configuration_result(c, 'config_read', id, time.time())
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    if row is None or result is None:
        return JSONResponse(status_code=404,
                            content={"error": "lectura no encontrada"})
    origin, state, config, detail, created, transport, updated, received, total = row
    if state != 'done':
        config = None
    elif config is not None:
        try:
            config = read_public_config(config)
        except (ValueError, TypeError):
            result.update(outcome="unconfirmed", code="invalid")
            state, config, detail = "failed", None, "El nodo devolvió una configuración inválida."
    return {**result, "state": state, "config": config,
            "detail": result["code"], "elapsed_s": round(time.time() - created, 1),
            "transport": transport, "received_fragments": received, "total_fragments": total,
            "last_response_ago_s": max(0, round(time.time()-updated, 1)) if transport=='nbiot' and updated is not None and state not in ('failed','cancelled') else None}


# ----- Actualización de firmware por LoRa (frame-format.md `18) -----

def _firmware_nodes(available):
    nodes = netstatus.network_state().get('nodes', [])
    return [{"node_id": n['origin'], "name": n.get('name'),
             'identity_blocked':n.get('identity_blocked'),
             "installed_version": n.get('fw_version'), "available_version": available,
             "comparison": firmwaremeta.comparison(n.get('fw_version'), available),
             "online": n.get('online', False),
             "direct": n.get('parent_id') == 255 and n.get('hop_count') == 1}
            for n in nodes if 1 <= n['origin'] <= 254]


def _firmware_verification_failed(c, bid, origin):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fw_report'").fetchone():
        return False
    return bool(c.execute("""SELECT 1 FROM fw_report r JOIN fw_bcast b
        ON r.sha256=b.sha256 AND r.xfer=b.xfer
        WHERE b.id=? AND r.origin=? AND r.phase=2 AND r.cause!=15""", (bid,origin)).fetchone())


def _campaign_allows(c, bid, installing=False):
    import firmware_schedule
    try:
        return firmware_schedule.allowed(c, bid, installing)
    except ValueError:
        LOG.exception('event=firmware_campaign.guard_failed')
        return False


def _firmware_checks_busy(c):
    rows = c.execute("""SELECT b.id,b.state FROM fw_check f
        JOIN fw_bcast b ON b.id=f.bcast_id WHERE f.state IN ('pending','checking')""").fetchall()
    return any(_campaign_allows(c, bid, installing=state == 'install_req') for bid,state in rows)


def _firmware_install_status(c):
    """Instalaciones pendientes y evidencia de ejecución posterior a la orden."""
    rows = c.execute("""SELECT b.id,b.target,b.version,b.state,b.updated_ts,k.fw_version,k.t_updated
        FROM fw_bcast b LEFT JOIN node_catalog k ON k.origin_id=b.target
        WHERE b.target IS NOT NULL AND b.state IN ('install_req','installing')
        UNION ALL
        SELECT b.id,i.origin,b.version,i.state,i.updated_ts,k.fw_version,k.t_updated
        FROM fw_bcast_install i JOIN fw_bcast b ON b.id=i.bcast_id
        LEFT JOIN node_catalog k ON k.origin_id=i.origin
        WHERE i.state IN ('pending','installing')""").fetchall()
    return {(bid, origin): bool(state == 'installing' and wanted and '+' in wanted
                and wanted == running and requested is not None and reported is not None
                and reported >= requested)
            for bid,origin,wanted,state,requested,running,reported in rows
            if state == 'installing' or _campaign_allows(c, bid, installing=True)}


def _firmware_guard(origin, available):
    release = firmwaremeta.release_number(available)
    if release is None or release < (0, 0, 82):
        return JSONResponse(status_code=409, content={'error': 'La imagen no admite la identidad física de esta red. Compila y empaqueta el firmware 0.0.82 o posterior.'})
    error = _radio_error()
    if error:
        return _config_error(error)
    node = next((n for n in _firmware_nodes(available) if n['node_id']==origin),None)
    if not node or not node['online'] or not node['direct']:
        return JSONResponse(status_code=409,content={'error':'La actualización por Red Mesh requiere conexión LoRa directa al gateway.'})
    with closing(_conn()) as c, c:
        if any(target == origin for _,target in _firmware_install_status(c)):
            return JSONResponse(status_code=409, content={'error': 'Este nodo aún está pendiente de confirmar su instalación.'})
        row = c.execute('SELECT fw_version FROM node_catalog WHERE origin_id=?', (origin,)).fetchone()
    if firmwaremeta.comparison(row[0] if row else None, available) != 'different':
        return JSONResponse(status_code=409, content={
            'error': 'No hay una actualización aplicable. Vuelve a comprobar la versión del nodo.'})
    return None


def _application_image():
    from update_gateway import selected_firmware
    return selected_firmware('nodes', APP_BIN)


@router.get("/firmware")
def firmware():
    return _firmware(_application_image())


def _firmware(image_path):
    """Qué imagen hay disponible para enviar por radio.

    El sha256 se lee del archivo que genera `make_dist.sh` en vez de calcularlo
    aquí: así lo que se anuncia al nodo es exactamente lo que se empaquetó, y un
    binario copiado a medias se delata en vez de anunciarse con su hash nuevo.
    """
    import firmware_release

    sidecar = APP_SHA if image_path == APP_BIN else image_path.with_name(image_path.name + ".sha256")
    if not image_path.is_file():
        return {"disponible": False,
                "error": "no hay nodo-app.bin: generar con nodo/make_dist.sh"}
    try:
        image_size = image_path.stat().st_size
        sha = sidecar.read_text().strip() if sidecar.is_file() else ""
        with image_path.open('rb') as stream:
            data = stream.read(firmware_release.MAX_ARTIFACT_BYTES + 1)
        version = firmwaremeta.content_version(image_path, data)
    except OSError as e:
        return {"disponible": False, "error": f"no se puede leer: {e}"}
    if not version:
        return {'disponible': False, 'error': 'No se puede identificar el firmware disponible. Vuelve a empaquetarlo.'}
    if len(sha) != 64:
        return {"disponible": False,
                "error": "falta nodo-app.bin.sha256 o está mal formado"}
    if len(data) != image_size or not firmware_release.verify(data):
        return {"disponible": False, "error": "La firma de publicación del firmware no es válida o falta la clave de confianza."}
    fragment_count = -(-image_size // FRAG_BYTES)
    fragment_ms = _toa_ms(FRAG_BYTES + FRAG_OVERHEAD)
    airtime_s = fragment_count * fragment_ms / 1000.0 if fragment_ms is not None else None
    return {"disponible": True, "version": version, "bytes": image_size,
            "sha256": sha, "fragmentos": fragment_count,
            "aire_min": round(airtime_s / 60.0, 1) if airtime_s is not None else None,
            # Reloj de pared con el ciclo de trabajo de la norma, que es lo que
            # de verdad quiere saber quien va a lanzar la subida: el tiempo de
            # aire solo dice cuánto ocupa el canal, no cuánto tarda.
            "horas_8pct": round(airtime_s / (3600.0 * DUTY_LEGAL), 1) if airtime_s is not None else None,
            "nodes": _firmware_nodes(version),
            "release_notes": firmwaremeta.release_notes("node", version),
            "radio_available": not bool(_radio_error())}


@router.post("/firmware/enviar")
def firmware_enviar(body: dict = Body(...)):
    """Encola la subida de la imagen a un nodo.

    Encolar no instala nada: la subida es inocua y puede tardar horas. La orden
    de instalar es un endpoint aparte, y solo se acepta con la imagen ya arriba
    y verificada por el nodo.
    """
    origin = body.get("origin")
    hour_from = body.get("hour_from")
    hour_to = body.get("hour_to")

    if not isinstance(origin, int) or not 1 <= origin <= 254:
        return JSONResponse(status_code=400,
                            content={"error": "origin fuera de 1-254"})
    for field_name, v in (("hour_from", hour_from), ("hour_to", hour_to)):
        if v is not None and (not isinstance(v, int) or not 0 <= v <= 23):
            return JSONResponse(status_code=400,
                                content={"error": f"{field_name} fuera de 0-23"})

    image_path = _application_image()
    info = _firmware(image_path)
    if not info.get("disponible"):
        return JSONResponse(status_code=409, content={"error": info["error"]})

    guard = _firmware_guard(origin, info['version'])
    if guard is not None:
        return guard

    # Se comprueba que el binario en disco sigue siendo el del sha anunciado.
    # Es barato (medio mega) y evita mandar horas de radio de algo que el nodo
    # va a rechazar al final por no cuadrar el hash.
    try:
        actual_sha256 = hashlib.sha256(image_path.read_bytes()).hexdigest()
    except OSError as e:
        return JSONResponse(status_code=503,
                            content={"error": f"no se puede leer el binario: {e}"})
    if actual_sha256 != info["sha256"]:
        return JSONResponse(
            status_code=409,
            content={"error": "el nodo-app.bin no coincide con su .sha256: "
                              "regenerar con nodo/make_dist.sh"})

    # El envío a un nodo usa el MISMO transporte que la difusión (`20.12):
    # trozos alineados que se escriben en cualquier orden, mapa de bits en el
    # nodo y reparación al final. Lo único que cambia frente a la difusión es
    # el destinatario.
    #
    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute(
                """SELECT id, state FROM fw_bcast
                    WHERE state NOT IN ('ready','done','failed','cancelled')
                 ORDER BY id DESC LIMIT 1""").fetchone()
            if row is not None:
                return JSONResponse(
                    status_code=409,
                    content={"error": f"ya hay una transferencia de firmware en "
                                      f"curso (id {row[0]}, {row[1]})",
                             "id": row[0]})
            xfer = int.from_bytes(bytes.fromhex(info["sha256"])[:4], "little")
            cur = c.execute(
                """INSERT INTO fw_bcast (xfer, path, version, total_len, sha256,
                       block_k, block_r, state, created_ts, target)
                   VALUES (?,?,?,?,?,?,?, 'offering', ?, ?)""",
                (xfer, str(image_path), info["version"], info["bytes"],
                 info["sha256"], 128, 10, time.time(), origin))
            # La ventana horaria se guarda con la transferencia y no en el
            # formulario: quien vuelve a la página encuentra los valores por
            # defecto, no los que se usaron al lanzarla.
            c.execute("UPDATE fw_bcast SET hour_from=?, hour_to=? WHERE id=?",
                      (hour_from, hour_to, cur.lastrowid))
            c.commit()
            push_id = cur.lastrowid
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})

    LOG.info("event=firmware_push.enqueued id=%d origin=%d version=%s bytes=%d window_start=%s window_end=%s",
             push_id, origin, info["version"], info["bytes"], hour_from, hour_to)
    return {"id": push_id, "version": info["version"], "bytes": info["bytes"],
            "fragmentos": info["fragmentos"]}


# Estados del transporte de `20 traducidos a los que el visor ya entiende.
#
# La traducción vive aquí y no en el visor a propósito: la interfaz habla de
# "en cola, enviando, lista, terminada", que es lo que le importa a quien mira,
# y no tiene por qué enterarse de que por debajo hay fases de anuncio, sondeo
# de mapas y reemisión. Si mañana el transporte gana una fase más, se traduce
# aquí y la interfaz no se entera.
TRANSFER_PROGRESS_STATES = {
    "offering":   "pending",
    "sending":    "sending",
    "polling":    "sending",
    "repairing":  "sending",
    "install_req": "committing",
    "installing": "committing",
    "ready":      "ready",
    "done":       "done",
    "failed":     "failed",
    "cancelled":  "cancelled",
}


@router.get("/firmware/estado")
def firmware_estado(id: int):
    """Progreso de una transferencia, para la barra del visor."""
    try:
        with closing(_conn()) as c, c:
            row = c.execute(
                """SELECT target, version, total_len, sent, state, detail,
                          created_ts, pass_no, hour_from, hour_to
                     FROM fw_bcast WHERE id = ?""", (id,)).fetchone()
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    if row is None:
        return JSONResponse(status_code=404,
                            content={"error": "transferencia no encontrada"})
    (target_origin, version, total, sent, state, detail, created, pass_number,
     hour_from, hour_to) = row
    pct = round(100.0 * min(sent, total) / total, 1) if total else 0.0
    if pass_number:
        detail = f"pasada {pass_number + 1}" + (f" · {detail}" if detail else "")
    return {"id": id, "origin": target_origin, "version": version,
            "total_len": total, "written": sent, "pct": pct,
            "state": TRANSFER_PROGRESS_STATES.get(state, state), "detail": detail,
            "hour_from": hour_from, "hour_to": hour_to,
            "elapsed_s": round(time.time() - created, 1)}


@router.get("/firmware/encurso")
def firmware_encurso(origin: int | None = None):
    """La subida viva, para que el visor la recupere al volver a la página.

    Sin esto, cerrar la pestaña durante una subida de horas dejaba al operador
    sin forma de ver por dónde iba: la barra solo existía mientras el navegador
    la seguía. El estado real vive en el gateway, así que basta preguntarlo.
    """
    try:
        with closing(_conn()) as c, c:
            if origin is None:
                row = c.execute(
                    """SELECT id, target FROM fw_bcast
                        WHERE target IS NOT NULL
                          AND state NOT IN ('done','failed','cancelled')
                          AND (state != 'ready' OR COALESCE(updated_ts, created_ts) > strftime('%s','now') - 86400)
                     ORDER BY id DESC LIMIT 1""").fetchone()
            else:
                row = c.execute(
                    """SELECT id, target FROM fw_bcast
                        WHERE target = ?
                          AND state NOT IN ('done','failed','cancelled')
                          AND (state != 'ready' OR COALESCE(updated_ts, created_ts) > strftime('%s','now') - 86400)
                     ORDER BY id DESC LIMIT 1""", (int(origin),)).fetchone()
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    if row is None:
        return {"activa": False}
    return {"activa": True, "id": row[0], "origin": row[1]}


@router.post("/firmware/cancelar")
def firmware_cancelar(body: dict = Body(default={})):
    """Corta la subida en curso.

    Lo recibido NO se tira: sigue escrito en la partición dormida del nodo, y
    una subida posterior de la misma imagen continúa donde esta lo dejó en vez
    de empezar de cero. Cancelar cuesta, como mucho, el fragmento en vuelo.
    """
    ident = body.get("id")
    try:
        with closing(_conn()) as c, c:
            if ident is None:
                row = c.execute(
                    """SELECT id FROM fw_bcast
                        WHERE state NOT IN ('ready','done','failed','cancelled')
                     ORDER BY id DESC LIMIT 1""").fetchone()
                if row is None:
                    return JSONResponse(status_code=404,
                                        content={"error": "no hay ninguna subida en curso"})
                ident = row[0]
            cur = c.execute(
                """UPDATE fw_bcast SET state = 'cancelled', updated_ts = ?,
                          detail = 'cancelada desde el visor'
                    WHERE id = ?
                      AND state NOT IN ('ready','done','failed','cancelled')""",
                (time.time(), int(ident)))
            c.commit()
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    if cur.rowcount == 0:
        return JSONResponse(status_code=409,
                            content={"error": "esa subida ya no estaba en curso"})
    LOG.info("event=firmware_push.cancelled id=%s source=web", ident)
    return {"ok": True, "id": ident}


@router.post("/firmware/instalar")
def firmware_instalar(body: dict = Body(...)):
    """Marca una subida completa como lista para instalar.

    El visor no habla por radio: deja la intención en la tabla y el servicio del
    gateway emite el FW_INSTALL en su siguiente vuelta, que es el mismo patrón
    del resto del canal.
    """
    push_id = body.get("id")
    if not isinstance(push_id, int):
        return JSONResponse(status_code=400, content={"error": "falta id"})
    status = firmware_difusion()
    candidate = next((n for n in status['nodos'] if n.get('job_id') == push_id and not n.get('broadcast')), None)
    if not candidate or not candidate.get('can_install'):
        return JSONResponse(status_code=409, content={'error':'Comprueba la recepción y el estado del nodo antes de instalar.'})
    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute("SELECT state, target, version FROM fw_bcast WHERE id = ?",
                             (push_id,)).fetchone()
            if row is None:
                return JSONResponse(status_code=404,
                                    content={"error": "no encontrada"})
            if row[1] is None:
                return JSONResponse(
                    status_code=409,
                    content={"error": "eso es una difusión, no un envío a un "
                                      "nodo: la orden de instalar va nodo a nodo."})
            if _ota_busy(c) or not _campaign_allows(c, push_id, installing=True):
                return JSONResponse(status_code=409, content={'error':'Hay otra operación usando la radio.'})
            if c.execute('SELECT 1 FROM fw_bcast WHERE id>? AND (target=? OR target IS NULL)',(push_id,row[1])).fetchone():
                return JSONResponse(status_code=409,content={'error':'Hay una operación posterior para este nodo.'})
            guard = _firmware_guard(row[1], row[2])
            if guard is not None:
                return guard
            if row[0] not in ("ready", "failed", "cancelled"):
                return JSONResponse(
                    status_code=409,
                    content={"error": f"la imagen no está lista (estado: {row[0]}). "
                                      "Solo se instala lo que el nodo ya tiene "
                                      "entero y verificado."})
            if _firmware_verification_failed(c,push_id,row[1]):
                return JSONResponse(status_code=409, content={'error': 'El nodo informó un fallo al verificar la imagen. Vuelve a enviarla.'})
            fragment_map = c.execute(
                "SELECT missing FROM fw_bcast_map WHERE bcast_id=? AND node_id=?",
                (push_id, row[1])).fetchone()
            if fragment_map is None or fragment_map[0] != 0:
                detail = ("El nodo no ha confirmado la recepción completa." if fragment_map is None
                          else f"Al nodo le faltan {fragment_map[0]} fragmentos.")
                return JSONResponse(status_code=409, content={"error": detail})
            c.execute(
                "UPDATE fw_bcast SET state = 'install_req', updated_ts = ? "
                "WHERE id = ?", (time.time(), push_id))
            c.commit()
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    LOG.info("event=firmware_push.install_requested id=%d", push_id)
    return {"id": push_id, "state": "install_req"}


@router.post("/silencio")
def silencio(body: dict = Body(...)):
    """Solicita una ventana de silencio independiente de la pausa de muestreo."""
    duration_s = body.get("duracion_s")
    if type(duration_s) is not int or not 1 <= duration_s <= 900:
        return JSONResponse(status_code=400,
                            content={"error": "duracion_s fuera de 1-900"})
    try:
        with closing(_conn()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                """SELECT id FROM quiet_req WHERE state IN ('pending','running')
                    ORDER BY id DESC LIMIT 1""").fetchone()
            if row is not None:
                return JSONResponse(
                    status_code=409,
                    content={"error": "ya hay una ventana en curso o pedida",
                             "id": row[0]})
            cur = c.execute(
                """INSERT INTO quiet_req (duration_s, created_ts)
                   VALUES (?, ?)""", (duration_s, time.time()))
            c.commit()
            req_id = cur.lastrowid
    except sqlite3.Error:
        LOG.warning("event=quiet_window.request_failed reason=storage_unavailable")
        return JSONResponse(status_code=503, content={"error": "No se pudo registrar la solicitud de silencio."})
    LOG.info("event=quiet_window.requested id=%d duration_s=%d", req_id, duration_s)
    return {"id": req_id, "duracion_s": duration_s}


@router.get("/silencio/estado")
def silencio_estado(id: int):
    try:
        with closing(_conn()) as c, c:
            row = c.execute(
                """SELECT duration_s, state, detail, created_ts, updated_ts
                     FROM quiet_req WHERE id = ?""", (id,)).fetchone()
    except sqlite3.Error:
        LOG.warning("event=quiet_window.status_failed id=%d reason=storage_unavailable", id)
        return JSONResponse(status_code=503, content={"error": "No se pudo consultar la solicitud de silencio."})
    if row is None:
        return JSONResponse(status_code=404, content={"error": "no encontrada"})
    duration_s, state, detail, created, updated = row
    end = updated if state in ("done", "failed") and updated is not None else time.time()
    return {"id": id, "duracion_s": duration_s, "state": state, "detail": detail,
            "elapsed_s": round(max(0, end - created), 1)}


@router.post("/firmware/difundir")
def firmware_difundir(body: dict = Body(default={})):
    """Lanza una difusión de la imagen a TODA la red (spec `20).

    A diferencia de la subida individual, aquí no se elige nodo: se emite una
    vez y la recoge quien esté escuchando. El coste deja de depender de cuántos
    nodos haya, que es justamente el motivo de que exista.

    No instala nada. Al terminar, la imagen está escrita y verificada en la
    partición dormida de cada nodo que la completó, y la orden de instalar
    sigue siendo la de siempre, nodo a nodo.
    """
    image_path = _application_image()
    info = _firmware(image_path)
    if not info.get("disponible"):
        return JSONResponse(status_code=409, content={"error": info["error"]})
    error = _radio_error()
    if error:
        return _config_error(error)
    if not any(n['online'] and n['direct'] and n['comparison'] == 'different'
               for n in info.get('nodes', [])):
        return JSONResponse(status_code=409, content={'error': 'No hay nodos conectados directamente que necesiten este firmware.'})
    try:
        actual_sha256 = hashlib.sha256(image_path.read_bytes()).hexdigest()
    except OSError as e:
        return JSONResponse(status_code=503,
                            content={"error": f"no se puede leer el binario: {e}"})
    if actual_sha256 != info["sha256"]:
        return JSONResponse(
            status_code=409,
            content={"error": "el nodo-app.bin no coincide con su .sha256: "
                              "regenerar con nodo/make_dist.sh"})

    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            from firmware_campaigns import broadcast_downgrade
            if broadcast_downgrade(c, info['version']):
                return JSONResponse(status_code=409, content={'error': 'downgrade_blocked'})
            row = c.execute(
                """SELECT id, state FROM fw_bcast
                    WHERE state NOT IN ('ready','done','failed','cancelled')
                 ORDER BY id DESC LIMIT 1""").fetchone()
            if row is not None:
                return JSONResponse(
                    status_code=409,
                    content={"error": "ya hay una difusión en curso",
                             "id": row[0], "state": row[1]})
            xfer = int.from_bytes(bytes.fromhex(actual_sha256)[:4], "little")
            cur = c.execute(
                """INSERT INTO fw_bcast (xfer, path, version, total_len,
                       sha256, block_k, block_r, state, created_ts)
                   VALUES (?,?,?,?,?,?,?, 'offering', ?)""",
                (xfer, str(image_path), info["version"], info["bytes"], actual_sha256,
                 128, 10, time.time()))
            c.commit()
            bid = cur.lastrowid
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    LOG.info("event=firmware_broadcast.enqueued id=%d version=%s bytes=%d",
             bid, info["version"], info["bytes"])
    return {"id": bid, "version": info["version"], "bytes": info["bytes"]}


@router.post("/firmware/seleccion")
def firmware_seleccion(body: dict = Body(...)):
    allow_duty_override = body.get('allow_duty_override', False)
    if type(allow_duty_override) is not bool:
        return JSONResponse(status_code=400, content={'error': 'El permiso de duty cycle debe ser booleano.'})
    if allow_duty_override:
        return JSONResponse(status_code=400, content={'code': 'campaign_fast_mode_unavailable'})
    auto_install = body.get('auto_install', False)
    if type(auto_install) is not bool:
        return JSONResponse(status_code=400, content={'error':'La instalación automática debe ser activada o desactivada.'})
    origins = body.get('origins')
    if (not isinstance(origins, list) or not origins or len(origins) > 254
            or any(type(n) is not int or not 1 <= n <= 254 for n in origins)
            or len(set(origins)) != len(origins)):
        return JSONResponse(status_code=400, content={'error': 'Selecciona uno o varios nodos válidos.'})
    image_path = _application_image()
    info = _firmware(image_path)
    if not info.get('disponible'):
        return JSONResponse(status_code=409, content={'error': info.get('error')})
    error = _radio_error()
    if error:
        return _config_error(error)
    if body.get('expected_version') != info['version']:
        return JSONResponse(status_code=409, content={'error': 'El firmware disponible ha cambiado. Recarga la página y comprueba la versión.'})
    eligible = {n['node_id'] for n in info['nodes'] if n['online'] and n['direct'] and n['comparison'] == 'different' and not n.get('identity_blocked')}
    if not set(origins) <= eligible:
        return JSONResponse(status_code=409, content={'error': 'La selección ha cambiado: comprueba la conexión y la versión de los nodos.'})
    try:
        if hashlib.sha256(image_path.read_bytes()).hexdigest() != info['sha256']:
            return JSONResponse(status_code=409, content={'error': 'El archivo de firmware no supera la comprobación de integridad.'})
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            busy = c.execute("SELECT 1 FROM fw_bcast WHERE state NOT IN ('ready','install_req','installing','done','failed','cancelled')").fetchone()
            pending = _firmware_install_status(c)
            busy_check = c.execute("SELECT 1 FROM fw_check WHERE state IN ('pending','checking') LIMIT 1").fetchone()
            if busy or busy_check or any(not running for running in pending.values()) or any(origin in origins for _,origin in pending):
                return JSONResponse(status_code=409, content={'error': 'Espera a que termine el envío o la instalación en curso.'})
            ids = []
            xfer = int.from_bytes(bytes.fromhex(info['sha256'])[:4], 'little')
            for origin in origins:
                guard = _firmware_guard(origin, info['version'])
                if guard is not None:
                    c.rollback()
                    return guard
                cur = c.execute("""INSERT INTO fw_bcast
                    (xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,target,auto_install,allow_duty_override)
                    VALUES (?,?,?,?,?,128,10,'offering',?,?,?,?)""",
                    (xfer, str(image_path), info['version'], info['bytes'], info['sha256'], time.time(), origin, int(auto_install), int(allow_duty_override)))
                ids.append(cur.lastrowid)
            c.commit()
    except (OSError, sqlite3.Error) as error:
        LOG.warning('event=firmware_selection.failed error=%s', error)
        return JSONResponse(status_code=503, content={'error': 'No se pudo guardar el envío en el gateway.'})
    return {'ids': ids, 'version': info['version'], 'origins': origins}


def _ota_busy(c):
    rows = c.execute("SELECT id,state FROM fw_bcast WHERE state NOT IN ('ready','failed','cancelled','done','installing')").fetchall()
    return (any(_campaign_allows(c, bid, installing=state == 'install_req') for bid,state in rows)
            or _firmware_checks_busy(c)
            or any(not value for value in _firmware_install_status(c).values()))


# Los registros persistidos conservan el detalle original. Solo se clasifica el estado
# cuando se conoce el significado completo del mensaje.
_FIRMWARE_DETAIL_CODES = {
    'Envío solicitado': 'requested',
    'Instalación solicitada': 'install_requested',
    'orden enviada al nodo': 'command_sent',
    'Instalación automática activada': 'auto_enabled',
    'Instalación automática solicitada': 'auto_requested',
    'Instalación automática desactivada': 'auto_disabled',
    'Comprobación de recepción solicitada': 'check_requested',
    'El nodo no ha confirmado la recepción completa.': 'not_confirmed',
    'El nodo no confirmó la instalación.': 'install_unconfirmed',
    'Envío cancelado desde el visor': 'cancelled',
    'Envío en curso': 'in_progress',
    'firmware_release_signature_invalid': 'signature_invalid',
    'La imagen no supera la verificación.': 'verification_failed',
}


def _firmware_result_code(detail, outcome=None):
    if outcome in ('complete', 'incomplete', 'no_response', 'verification_failed', 'verification_pending'):
        return {'complete': 'receipt_confirmed', 'incomplete': 'receipt_partial'}.get(outcome, outcome)
    return _FIRMWARE_DETAIL_CODES.get(detail)


def _ota_project_node(c, node, job, report, active, busy_install):
    association = c.execute('SELECT campaign_id FROM firmware_campaign_jobs WHERE bcast_id=?', (job['id'],)).fetchone() if job and c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='firmware_campaign_jobs'").fetchone() else None
    node['campaign_id'] = association[0] if association else None
    """Presenta evidencias y acciones sin confundir inventario con una operación."""
    origin = node['node_id']
    node.update(can_check=False, can_disable_auto=False, history=[], operation=None,
                primary_action=None, blocked_reason=None, blocked_reason_code=None)
    checks_busy = _firmware_checks_busy(c)
    if checks_busy:
        node['can_send'] = node['can_install'] = False
    if not job:
        node['summary_code'], node['summary'] = (
            ('available', 'Actualización disponible') if node['can_send'] else ('idle', 'Sin operación de actualización')
        )
    else:
        events = [dict(r) for r in c.execute("""SELECT e.*,b.version FROM fw_event e
            JOIN fw_bcast b ON b.id=e.bcast_id WHERE e.origin=? OR (e.origin IS NULL AND b.target IS NULL)
            ORDER BY e.id DESC LIMIT 100""", (origin,))]
        for event in events:
            event['status_code'] = _firmware_result_code(event['detail'], event['kind'])
        node['history'] = events
        check = c.execute('SELECT * FROM fw_check WHERE bcast_id=? AND origin=? ORDER BY id DESC LIMIT 1', (job['id'],origin)).fetchone()
        check = dict(check) if check else None
        matching = report and report['sha256'] == job['sha256'] and report['xfer'] == job['xfer']
        verification = c.execute("""SELECT cause,ts FROM fw_event WHERE bcast_id=? AND origin=?
            AND kind='report' AND phase=2 ORDER BY id DESC LIMIT 1""", (job['id'],origin)).fetchone()
        if matching and report['phase'] == 2:
            verification = report
        verified = bool(verification and verification['cause'] == 15)
        verified_at = verification['ts'] if verified else None
        if not matching:
            node['report_text'] = None
        state = node['operation_state'] or job['state']
        maprow = c.execute('SELECT missing,ts FROM fw_bcast_map WHERE bcast_id=? AND node_id=?',(job['id'],origin)).fetchone()
        missing = maprow['missing'] if maprow else None
        terminal = state in ('failed','cancelled')
        uncertain = bool(terminal and (not check or check['result'] != 'complete'
            or (check['updated_ts'] or 0) < (job['updated_ts'] or job['created_ts'])))
        if check and check['state'] in ('pending','checking'):
            summary_code, summary = 'checking', 'Comprobando recepción'
        elif check and check['result'] == 'no_response' and state not in ('install_req','installing','done'):
            summary_code, summary = 'no_response', 'Recepción sin confirmar: falta respuesta del nodo'
        elif verification and not verified and state not in ('pending','install_req','installing','done'):
            summary_code, summary = 'verification_failed', 'Verificación fallida; volver a enviar la imagen'
        elif node['boot_pending']:
            summary_code, summary = 'boot_pending', 'En ejecución; pendiente de confirmación de arranque'
        elif state in ('pending','install_req'):
            summary_code, summary = 'preparing_install', 'Comprobando antes de instalar'
        elif state == 'installing':
            summary_code, summary = 'awaiting_boot', 'Instalación solicitada; esperando arranque'
        elif state == 'done':
            summary_code, summary = 'installed', 'Instalación confirmada'
        elif state == 'sending':
            summary_code, summary = 'sending', f"Enviando: {node.get('progress',0)} % emitido; recepción pendiente"
        elif state == 'repairing':
            summary_code, summary = 'repairing', 'Reenviando fragmentos pendientes'
        elif state in ('queued','offering','polling'):
            summary_code, summary = {
                'queued': ('queued', 'En cola'),
                'offering': ('offering', 'Preparando envío'),
                'polling': ('checking', 'Comprobando recepción'),
            }[state]
        elif missing is not None and missing > 0:
            summary_code, summary = 'incomplete', f'Envío incompleto: faltan {missing} fragmentos'
        elif terminal and uncertain:
            summary_code, summary = 'interrupted', 'Operación detenida; comprobar recepción'
        elif node['received'] and verified:
            summary_code, summary = 'ready', 'Listo para instalar'
        elif node['received']:
            summary_code, summary = 'verification_pending', 'Recepción completa; verificación pendiente'
        else:
            summary_code, summary = 'unconfirmed', 'Recepción sin confirmar'
        node['summary_code'], node['summary'] = summary_code, summary
        node['can_install'] = bool(node['can_install'] and not uncertain and verified)
        eligible = (node['online'] and not active and not busy_install and not checks_busy
                    and not any(target == origin for _,target in _firmware_install_status(c)))
        node['can_check'] = bool(eligible and not (verification and not verified) and state in ('ready','failed','cancelled') and node['comparison']=='different')
        node['can_check'] = node['can_check'] and _campaign_allows(c, job['id'])
        node['can_install'] = node['can_install'] and _campaign_allows(c, job['id'], installing=True)
        node['can_disable_auto'] = bool(job['auto_install'] and job['state'] not in ('install_req','installing','done','failed','cancelled'))
        installation_code, installation = {
            'done': ('installed', 'Instalación confirmada'),
            'installing': ('boot_pending', 'Confirmación de arranque pendiente'),
            'pending': ('preparing_install', 'Comprobación previa en curso'),
            'install_req': ('preparing_install', 'Comprobación previa en curso'),
            'failed': ('install_unconfirmed', 'Sin confirmación de instalación; ver detalle'),
        }.get(state, ('not_requested', 'No solicitada'))
        latest_check = (check and (check['updated_ts'] or 0) > (job['updated_ts'] or job['created_ts'])
                        and state not in ('installing', 'done'))
        last_result = check['detail'] if latest_check else node.get('detail')
        result_code = _firmware_result_code(last_result, check['result'] if latest_check else None)
        if not latest_check and job['state'] == 'ready' and state == 'failed' and missing:
            result_code = 'incomplete'
        node['operation'] = {'id':job['id'], 'version':job['version'], 'state':state,
            'auto_install':bool(job['auto_install']), 'allow_duty_override':bool(job['allow_duty_override']), 'created_at':job['created_ts'],
            'updated_at':job['updated_ts'], 'detail':node.get('detail'),
            'last_result':last_result, 'last_result_code':result_code,
            'received':missing==0, 'missing':missing, 'received_at':maprow['ts'] if maprow else None,
            'verified':verified, 'verified_at':verified_at,
            'check':check, 'report_text':node.get('report_text'), 'report_at':report['ts'] if matching else None,
            'installation_code': installation_code, 'installation': installation}
    if not node['direct']:
        node['can_send']=node['can_install']=node['can_check']=False
        node['blocked_reason_code'], node['blocked_reason'] = 'direct_required', 'La actualización por Red Mesh requiere conexión LoRa directa al gateway.'
    elif not node['online']:
        node['blocked_reason_code'], node['blocked_reason'] = 'offline', 'El nodo no está conectado. Se conserva la última información recibida.'
    elif active and (not job or active['id'] != job['id']):
        node['blocked_reason_code'], node['blocked_reason'] = 'transfer_busy', 'Hay un envío en curso; espera a que termine.'
    elif busy_install and not node['boot_pending']:
        node['blocked_reason_code'], node['blocked_reason'] = 'restart_pending', 'Se está esperando el regreso de un nodo tras instalar.'
    if job and node['comparison'] != 'different' and node.get('operation_state') == 'failed':
        node['blocked_reason_code'], node['blocked_reason'] = 'check_version', 'El nodo no anuncia una versión anterior a esta imagen. Revisa el diagnóstico de arranque en el detalle.'
    if not node['can_send'] and not node['blocked_reason']:
        node['blocked_reason'] = {
            'current': 'El nodo ya tiene la versión de la imagen disponible.',
            'older': 'La imagen disponible es anterior a la instalada. No se permite enviar una versión anterior.',
            'unknown': 'No se pudo confirmar la versión instalada del nodo.',
            'unavailable': 'No hay una imagen válida disponible para actualizar el nodo.',
        }.get(node['comparison'])
        if node['blocked_reason']:
            node['blocked_reason_code'] = 'version_' + node['comparison']
    if node['can_install']:
        node['primary_action'] = 'install'
    elif node['can_check'] and (not node.get('missing') or not node['can_send']):
        node['primary_action'] = 'check'
    elif node['can_send']:
        node['primary_action'] = 'send'


@router.post('/firmware/comprobar')
def firmware_comprobar(body: dict = Body(...)):
    if type(body.get('id')) is not int or type(body.get('origin')) is not int:
        return JSONResponse(status_code=400,content={'error':'Operación y nodo no válidos.'})
    data = firmware_difusion()
    node = next((n for n in data['nodos'] if n['node_id']==body.get('origin') and n['job_id']==body.get('id')), None)
    if not node or not node['can_check']:
        return JSONResponse(status_code=409,content={'error':'La comprobación no está disponible para esta operación.'})
    with closing(_conn()) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if (_ota_busy(c) or not _campaign_allows(c, body['id'])
                or c.execute('SELECT 1 FROM fw_bcast WHERE id>? AND (target=? OR target IS NULL)',(body['id'],body['origin'])).fetchone()):
            return JSONResponse(status_code=409,content={'error':'La operación ha cambiado. Actualiza el estado.'})
        c.execute('INSERT INTO fw_check(bcast_id,origin,created_ts) VALUES(?,?,?)',(body['id'],body['origin'],time.time()))
    return {'ok':True}


@router.post('/firmware/automatico/desactivar')
def firmware_auto_desactivar(body: dict = Body(...)):
    if type(body.get('id')) is not int or type(body.get('origin')) is not int:
        return JSONResponse(status_code=400,content={'error':'Operación y nodo no válidos.'})
    with closing(_conn()) as c, c:
        c.execute('BEGIN IMMEDIATE')
        cur = c.execute("""UPDATE fw_bcast SET auto_install=0 WHERE id=? AND target=?
            AND auto_install=1 AND state NOT IN ('install_req','installing','done','failed','cancelled')""",(body.get('id'),body.get('origin')))
        if not cur.rowcount:
            return JSONResponse(status_code=409,content={'error':'La instalación automática ya no se puede desactivar en esta operación.'})
    return {'ok':True}


@router.get("/firmware/difusion")
def firmware_difusion():
    available = firmwaremeta.image_version(_application_image())
    nodes = _firmware_nodes(available)
    now = time.time()
    with closing(_conn()) as c, c:
        c.row_factory = sqlite3.Row
        jobs = [dict(r) for r in c.execute('SELECT * FROM fw_bcast ORDER BY id DESC')]
        active_jobs = [j for j in jobs if j['state'] not in ('ready','install_req','installing','done','failed','cancelled')
                       and _campaign_allows(c, j['id'])]
        active = min(active_jobs, key=lambda j: j['id']) if active_jobs else None
        installs = {(r['bcast_id'], r['origin']): dict(r) for r in c.execute('SELECT * FROM fw_bcast_install ORDER BY id')}
        pending = _firmware_install_status(c)
        busy_install = any(not running for running in pending.values())
        catalog = {r['origin_id']: r['t_updated'] for r in c.execute('SELECT origin_id,t_updated FROM node_catalog')}
        reports = {}
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fw_report'").fetchone():
            reports = {r['origin']: dict(r) for r in c.execute('SELECT * FROM fw_report')}
        causes = {0: 'Instalación confirmada', 1: 'No hay una imagen instalable',
                  2: 'La imagen no coincide con su hash', 3: 'No se pudo seleccionar la imagen de arranque',
                  4: 'Arranque revertido a la imagen anterior', 5: 'Arranque de la nueva imagen pendiente',
                  6: 'Recepción sin actividad durante 10 minutos', 7: 'Error al escribir la memoria flash',
                  8: 'Error al borrar la memoria flash', 9: 'Memoria RAM insuficiente',
                  10: 'No se pudo guardar el estado', 11: 'Oferta de firmware no válida',
                  12: 'No se pudo confirmar la imagen de arranque', 13: 'Error al leer la memoria flash',
                  14: 'No se pudo calcular el hash', 15: 'Imagen verificada',
                  16: 'Arrancó la imagen anterior; la nueva no quedó activa',
                  17: 'La imagen nueva no logró registrarse en la red durante la prueba',
                  18: 'Instalación cancelada: la radio no confirmó que estaba preparada para reiniciar. La imagen recibida se conserva.',
                  19: 'La firma de publicación del firmware no es válida o falta la clave de confianza.'}
        phases = {1: 'Recepción', 2: 'Verificación', 3: 'Instalación', 4: 'Arranque'}
        shown = []
        for node in nodes:
            origin = node['node_id']
            job = next((j for j in jobs if j['target'] in (None, origin)), None)
            node['running_observed_at'] = catalog.get(origin)
            report = reports.get(origin)
            node['firmware_report'] = report
            node['report_text'] = None
            if report:
                node['report_text'] = f"{phases.get(report['phase'], 'Firmware')}: {causes.get(report['cause'], 'Resultado desconocido')}"
                if report['total']:
                    node['report_text'] += f". Faltan {report['missing']} de {report['total']} fragmentos"
            node.update(operation_state=None, received=False, missing=None, can_install=False, job_id=None, boot_pending=False)
            own_pending = any(target == origin for _,target in pending)
            if job:
                shown.append(job)
                node['job_id'] = job['id']
                node['broadcast'] = job['target'] is None
                node['operation_version'] = job['version']
                node['comparison'] = firmwaremeta.comparison(node['installed_version'], job['version'])
                mapping = c.execute('SELECT missing FROM fw_bcast_map WHERE bcast_id=? AND node_id=?', (job['id'],origin)).fetchone()
                node['missing'] = mapping[0] if mapping else None
                node['received'] = node['missing'] == 0
                inst = installs.get((job['id'],origin), {})
                state = inst.get('state') if job['target'] is None else job['state']
                node['operation_state'] = 'queued' if state == 'offering' and active and job['id'] != active['id'] else state
                node['detail'] = inst.get('detail') or job['detail']
                node['boot_pending'] = pending.get((job['id'],origin), False)
                # Una fila antigua marcada ready no sustituye al mapa del nodo.
                if job['state'] == 'ready' and not node['received'] and state not in ('pending','installing','done'):
                    node['operation_state'] = 'failed'
                    node['detail'] = (f"Faltan {node['missing']} fragmentos."
                                      if node['missing'] is not None
                                      else 'El nodo no ha confirmado la recepción completa.')
                node['progress'] = round(100 * min(job['sent'] or 0, job['total_len']) / job['total_len']) if job['total_len'] else 0
                node['can_install'] = bool((job['state'] in ('ready','failed','cancelled') or (job['target'] is None and job['state'] == 'done')) and node['received']
                    and node['comparison'] == 'different' and node['online'] and not active and not busy_install and not own_pending
                    and inst.get('state') not in ('pending','installing','done'))
            if job and report and report['sha256'] == job['sha256'] and report['xfer'] == job['xfer'] and report['phase'] == 2 and report['cause'] != 15:
                node['can_install'] = False
                node['received'] = False
            node['can_send'] = bool(node['online'] and firmwaremeta.comparison(node['installed_version'], available) == 'different'
                and (not node['received'] or node['operation_state'] in ('failed','cancelled') or (job and job['version'] != available))
                and not active and not busy_install and not own_pending)
            _ota_project_node(c, node, job, report, active, busy_install)
    radio_available = not bool(_radio_error())
    for node in nodes:
        with closing(_conn()) as c, c:
            identity_code, identity_reason = __import__('identity').blocking_reason(c, node['node_id'])
        node['identity_blocked']=identity_reason
        node['can_send'] = node['can_send'] and radio_available and not identity_reason
        node['can_install'] = node['can_install'] and not identity_reason
        if identity_reason:
            node['summary_code'] = node['blocked_reason_code'] = identity_code
            node['summary'] = node['blocked_reason'] = identity_reason
        node['can_install'] = node['can_install'] and radio_available
        node['can_check'] = node['can_check'] and radio_available
        if not radio_available:
            node['primary_action'] = None
            node['blocked_reason_code'] = 'radio_unavailable'
            node['blocked_reason'] = 'La radio del gateway no está disponible.'
    return {'id': active['id'] if active else shown[0]['id'] if shown else None,
            'activa': bool(active), 'radio_available': radio_available,
            'state': active['state'] if active else None, 'version': available,
            'elapsed_s': max(0, now - active['created_ts']) if active else None,
            'waiting_for_restart': sorted({origin for (_,origin),running in pending.items() if not running}),
            'nodos': nodes, 'can_start': any(n['can_send'] for n in nodes),
            'release_notes': firmwaremeta.release_notes('node', available)}


@router.post("/firmware/difusion/cancelar")
def firmware_difusion_cancelar(body: dict = Body(default={})):
    if not isinstance(body, dict):
        body = {}
    try:
        with closing(_conn()) as c, c:
            cur = c.execute("""UPDATE fw_bcast SET state='cancelled', auto_install=0, updated_ts=?, detail='Envío cancelado desde el visor'
                WHERE state NOT IN ('ready','install_req','installing','done','failed','cancelled')
                  AND (? IS NULL OR (id=? AND (target=? OR target IS NULL)))""", (time.time(),body.get('id'),body.get('id'),body.get('origin')))
            c.commit()
    except sqlite3.Error:
        return JSONResponse(status_code=503, content={'error': 'No se pudo cancelar el envío.'})
    if cur.rowcount == 0:
        return JSONResponse(status_code=404, content={'error': 'No hay un envío en curso.'})
    return {'ok': True}


@router.get("/estado")
def estado(id: int):
    """Estado de un envío encolado, para que el visor siga el progreso."""
    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN')
            row = c.execute(
                """SELECT origin, state, detail, created_ts, updated_ts, transport
                     FROM config_push WHERE id = ?""", (id,)).fetchone()
            result = configuration_result(c, 'config_push', id, time.time())
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})

    if row is None or result is None:
        return JSONResponse(status_code=404, content={"error": "envío no encontrado"})

    origin, state, detail, created, updated, transport = row
    return {**result, "state": state, "detail": result["code"],
            "created_ts": created, "updated_ts": updated,
            "transport": transport,
            "last_response_ago_s": max(0, round(time.time()-updated, 1)) if transport=='nbiot' and updated is not None and state not in ('failed','cancelled') else None,
            "elapsed_s": round(time.time() - created, 1)}


def _last_configuration(conn, origin, table, now):
    row = conn.execute(f"SELECT max(id) FROM {table} WHERE origin=?", (origin,)).fetchone()
    return configuration_result(conn, table, row[0], now) if row[0] else None


@router.get("/ultima")
def ultima(origin: int):
    """Se consulta la última lectura y el último envío del nodo en la misma transacción."""
    try:
        with closing(_conn()) as conn:
            conn.execute('BEGIN')
            now = time.time()
            return {"origin": origin,
                    "envio": _last_configuration(conn, origin, "config_push", now),
                    "lectura": _last_configuration(conn, origin, "config_read", now)}
    except sqlite3.Error:
        LOG.warning('event=node_configuration.status_unavailable origin=%d', origin)
        return JSONResponse(status_code=503, content={'error': 'node_configuration_status_unavailable'})


@router.post("/firmware/difusion/instalar")
def difusion_instalar(body: dict = Body(...)):
    """Instala en UN nodo la imagen que le llegó por difusión.

    Nodo a nodo y no de golpe, por el mismo motivo por el que la subida
    individual también lo hace así: subir es inocuo y puede correr de noche,
    instalar reinicia el nodo y deja la red sin él durante el arranque. Que
    sean veinte nodos no cambia eso, lo multiplica.

    Se exige que ese nodo haya confirmado la imagen entera. Instalar sobre un
    mapa incompleto es pedirle al nodo que arranque algo que no tiene.
    """
    origin = body.get("origin")
    if not isinstance(origin, int) or not 1 <= origin <= 254:
        return JSONResponse(status_code=400,
                            content={"error": "origin fuera de 1-254"})
    candidate = next((n for n in firmware_difusion()['nodos'] if n['node_id']==origin
                      and n.get('job_id')==body.get('id') and n.get('can_install')), None)
    if not candidate:
        return JSONResponse(status_code=409,content={'error':'Comprueba la recepción antes de instalar.'})
    try:
        with closing(_conn()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            if _ota_busy(c):
                return JSONResponse(status_code=409,content={'error':'Hay otra operación usando la radio.'})
            row = c.execute(
                """SELECT id, state, version FROM fw_bcast
                    WHERE target IS NULL AND id=?""", (body.get("id"),)).fetchone()
            if row is None:
                return JSONResponse(status_code=404,
                                    content={"error": "no hay ninguna difusión"})
            bcast_id, state, version = row
            if state not in ("ready", "done", "failed", "cancelled"):
                return JSONResponse(
                    status_code=409,
                    content={"error": f"la difusión no ha terminado "
                                      f"(estado: {state})"})
            guard = _firmware_guard(origin, version)
            if guard is not None:
                return guard
            if _firmware_verification_failed(c,bcast_id,origin):
                return JSONResponse(status_code=409, content={'error': 'El nodo informó un fallo al verificar la imagen. Vuelve a enviarla.'})
            existing = c.execute("SELECT id FROM fw_bcast_install WHERE bcast_id=? AND origin=? AND state IN ('pending','installing')", (bcast_id, origin)).fetchone()
            if existing:
                return JSONResponse(status_code=409, content={'error': 'La instalación de este nodo ya está en curso.'})
            fragment_map = c.execute(
                """SELECT missing FROM fw_bcast_map
                    WHERE bcast_id = ? AND node_id = ?""",
                (bcast_id, origin)).fetchone()
            if fragment_map is None:
                return JSONResponse(
                    status_code=409,
                    content={"error": f"el nodo {origin} nunca dijo qué "
                                      f"recibió, así que no se sabe si la "
                                      f"tiene entera"})
            if fragment_map[0]:
                return JSONResponse(
                    status_code=409,
                    content={"error": f"al nodo {origin} le faltan {fragment_map[0]} "
                                      f"fragmentos: no se instala una imagen "
                                      f"incompleta"})
            c.execute(
                """INSERT INTO fw_bcast_install (bcast_id, origin, created_ts,
                                                 state)
                   VALUES (?, ?, ?, 'pending')""",
                (bcast_id, origin, time.time()))
            c.commit()
    except sqlite3.Error as e:
        return JSONResponse(status_code=503,
                            content={"error": f"buffer no disponible: {e}"})
    LOG.info("event=firmware_broadcast.install_requested origin=%d", origin)
    return {"origin": origin, "version": version, "state": "pending"}
