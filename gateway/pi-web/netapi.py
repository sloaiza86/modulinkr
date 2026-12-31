"""ModuLinkr, API de parámetros de red LoRa del gateway (visor web).

Router de la página "Configurar red LoRa": edición de los parámetros que
todo el despliegue comparte (network_id, región, frecuencia, SF, BW, TTL y
seguridad AES-CCM). Los consume el servicio del gateway, un proceso aparte
que los lee de gateway.env al arrancar; por eso guardarlos pasa por el
script privilegiado set_net.sh (regla sudoers del instalador), que reescribe
gateway.env y reinicia el servicio. Al reiniciar, el servicio reempuja los
parámetros de radio al módulo de radio LoRa (comando RADIO), así que network_id,
frecuencia, SF y BW se aplican en caliente sin reflashear (camino B).

Endpoints (auth de sesión aplicada al incluir el router):
  POST /api/net/guardar             valida y aplica (set_net.sh, reinicia)
  POST /api/net/migracion           programa el cambio coordinado (§17.8)
  GET  /api/net/migracion           estado, cuenta atrás y pase de lista
  POST /api/net/migracion/cerrar    cierra o aborta la operación

Los valores actuales para rellenar el formulario los sirve GET
/api/config/red (configapi), que ya los lee de gateway.env con get_net.sh.

Dos caminos para lo mismo, y la diferencia importa. `guardar` cambia los
parámetros AHORA: es lo correcto cuando no hay nodos que perder (un banco,
un despliegue que aún no existe) y deja incomunicado a cualquiera que siga
con los viejos. `migracion` es el procedimiento para una red viva: reparte
la configuración nueva, espera los acuses y permite buscar nodos pendientes
en el perfil anterior cuando lo pide el operador. El primero se conserva porque sigue siendo el camino sensato
cuando la red cabe en una mesa.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import closing
import sqlite3
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from backup_radio_profile import (BANDWIDTHS, RADIO_HARDWARE, REGIONS, RadioBackupError, _get_from_env, _native_profile,
                                  radio_band, read_radio_profile, validate_profile)
from cloud_client import CloudError
import equipment_registry_radio as registry_radio
from setup_state import runtime_write_access
from sqlite_contention import gateway_connect

LOG = logging.getLogger("modulinkr.web.net")

SET_NET_SH = Path("/usr/local/libexec/modulinkr-web/set_net.sh")
GET_NET_SH = Path("/usr/local/libexec/modulinkr-web/get_net.sh")
DB_PATH = os.environ.get("MODULINKR_DB", "/home/practica/modulinkr_buffer.db")

BW_KHZ = BANDWIDTHS

# Los límites acotan el plazo estimado de reparto. El vencimiento
# por sí solo no autoriza el cambio de perfil.
MIN_MIGRATION_LEAD_TIME_S = 300
MAX_MIGRATION_LEAD_TIME_S = 7 * 24 * 3600

router = APIRouter(prefix="/api/net")


def _conn() -> sqlite3.Connection:
    return gateway_connect(DB_PATH, timeout=5.0)


def _err(status: int, msg: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": msg})


def _migration_status_profile(profile: dict) -> dict:
    return {
        "network_id": profile["network_id"],
        "freq_hz": profile["freq_hz"],
        "sf": profile["sf"],
        "bw_khz": profile["bw_khz"],
        "max_ttl": profile["max_ttl"],
        "sec_key": "****" if profile.get("sec_key") else "",
    }


def _sudo_stdin(script: Path, stdin: str, timeout_s: float) -> tuple[bool, str]:
    """Ejecuta el script privilegiado con sudo no interactivo, pasando los
    pares KEY=VALUE por stdin (no por argumentos, para que la clave de red no
    asome en la lista de procesos). Devuelve (ok, salida)."""
    if not script.is_file():
        return False, f"{script.name} no está instalado"
    try:
        r = subprocess.run(["sudo", "-n", str(script)], input=stdin,
                           capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, "la operación excedió el tiempo máximo"
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0 and "password is required" in out:
        return False, ("sudo sin regla para el visor: reejecutar el "
                       "instalador (sudoers de modulinkr-web)")
    return r.returncode == 0, out


def _parse_body(body: dict) -> tuple[list[str], str | None]:
    """Normaliza y valida el cuerpo del formulario. Devuelve (lines, err):
    con err no None, lines es indefinido y el llamador responde 400. lines
    son los pares KEY=VALUE que set_net.sh reescribe en gateway.env."""
    def _int(key, lo, hi, name):
        try:
            v = int(body.get(key))
        except (TypeError, ValueError):
            return None, f"{name} inválido"
        if not (lo <= v <= hi):
            return None, f"{name} fuera de rango ({lo}-{hi})"
        return v, None

    network_id, err = _int("network_id", 1, 254, "ID de red")
    if err:
        return [], err
    freq, err = _int("frequency_hz", 100_000_000, 1_000_000_000, "frecuencia")
    if err:
        return [], err
    sf, err = _int("sf", 7, 12, "SF")
    if err:
        return [], err
    max_ttl, err = _int("max_ttl", 1, 15, "Max TTL")
    if err:
        return [], err
    try:
        bw = int(body.get("bw_khz"))
    except (TypeError, ValueError):
        return [], "BW inválido"
    if bw not in BW_KHZ:
        return [], "BW no admitido (125, 250 o 500)"
    region = str(body.get("region", "")).strip()
    if region not in REGIONS:
        return [], "región no admitida"
    try:
        radio_band(region, freq, bw)
    except RadioBackupError:
        LOG.warning('event=network_config.rejected reason=channel_out_of_band region=%s frequency_hz=%d bandwidth_khz=%d',
                    region, freq, bw)
        return [], 'setup_radio_profile_invalid'

    sec_enabled = bool(body.get("security_enabled", False))
    sec_key = str(body.get("security_key", "")).strip()
    if sec_enabled:
        if len(sec_key) != 32 or any(c not in "0123456789abcdefABCDEF" for c in sec_key):
            return [], "seguridad activa exige clave de red de 32 hex"

    lines = [
        f"MODULINKR_LORA_REGION={region}",
        f"MODULINKR_LORA_FREQ_HZ={freq}",
        f"MODULINKR_NETWORK_ID={network_id}",
        f"MODULINKR_SF={sf}",
        f"MODULINKR_BW_KHZ={bw}",
        f"MODULINKR_MAX_TTL={max_ttl}",
        f"MODULINKR_SEC_ENABLED={'1' if sec_enabled else '0'}",
    ]
    # La clave solo se reescribe si se dio una (con seguridad activa es
    # obligatoria; desactivada, en blanco conserva la vigente).
    if sec_key:
        lines.append(f"MODULINKR_SEC_KEY={sec_key}")
    return lines, None


@router.post("/guardar")
async def guardar(request: Request):
    try:
        body = json.loads((await request.body()) or b"{}")
    except json.JSONDecodeError:
        return _err(400, "body JSON inválido")
    lines, err = _parse_body(body)
    if err:
        return _err(400, err)
    return await run_in_threadpool(_guardar, body, lines)


def _registry_failure(error):
    if isinstance(error, CloudError):
        return _err(error.status, error.code)
    return _err(503, 'equipment_registry_radio_unavailable')


def _guardar(body, lines):
    try:
        with runtime_write_access(exclusive=True) as allowed:
            if not allowed:
                return _err(409, 'backup_restore_running')
            current = read_radio_profile(DB_PATH).values
            proposed = dict(line.split('=', 1) for line in lines)
            proposed.update({env: str(current[key]) for key, env in RADIO_HARDWARE.items() if key in current})
            candidate = _get_from_env(proposed)
            def desired():
                return candidate
            _settle_registry_radio()
            change = registry_radio.reserve(DB_PATH, desired)
            if change is not None:
                registry_radio.check_target(change, desired)
            ok, out = _sudo_stdin(SET_NET_SH, "\n".join(lines) + "\n", timeout_s=40)
            if ok:
                registry_radio.applied(DB_PATH, change)
    except RadioBackupError as error:
        LOG.warning('event=network_config.rejected reason=%s', error)
        return _err(409, 'setup_radio_band_mismatch' if str(error) == 'gateway_backup_radio_profile_invalid' else str(error))
    except (CloudError, OSError, sqlite3.Error, ValueError) as error:
        return _registry_failure(error)
    if not ok:
        LOG.warning("event=network_config.save_failed detail=%s", out)
        return _err(502, out)
    LOG.info("event=network_config.updated network_id=%s frequency_hz=%s sf=%s bandwidth_khz=%s",
             body.get("network_id"), body.get("frequency_hz"),
             body.get("sf"), body.get("bw_khz"))
    return {"ok": True, "output": out}


# Cambio coordinado de los parámetros de red.


def _current_network_profile() -> tuple[dict, str | None]:
    """Los parámetros que el gateway usa ahora, leídos de gateway.env.

    Es la misma fuente que rellena el formulario, y coincide con lo que el
    servicio tiene cargado siempre que no haya una operación a medias, que es
    justo lo que este endpoint se niega a permitir.
    """
    if not GET_NET_SH.is_file():
        return {}, "get_net.sh no está instalado"
    ok, txt = _sudo_stdin(GET_NET_SH, "", timeout_s=15)
    if not ok:
        return {}, f"no se pudieron leer los parámetros vigentes: {txt}"
    env = {}
    for line in txt.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    try:
        return {
            "region": env.get('MODULINKR_LORA_REGION') or 'EU868',
            "network_id": int(env["MODULINKR_NETWORK_ID"]),
            "freq_hz":    int(env["MODULINKR_LORA_FREQ_HZ"]),
            "sf":         int(env["MODULINKR_SF"]),
            "bw_khz":     int(env["MODULINKR_BW_KHZ"]),
            "max_ttl":    int(env["MODULINKR_MAX_TTL"]),
            "sec_key":    (env.get("MODULINKR_SEC_KEY", "")
                           if env.get("MODULINKR_SEC_ENABLED") == "1" else ""),
        }, None
    except (KeyError, ValueError) as e:
        return {}, f"gateway.env incompleto o ilegible ({e})"


# Lo que cuesta citar a UN nodo de clase C, en segundos: pedirle su
# configuración y devolvérsela parcheada. Medido en banco el 2-ago-2026: la
# escritura de 1506 B en ocho fragmentos con una ronda de reparación fueron
# ocho segundos, y la lectura una petición y su subida.
DISTRIBUTION_TIME_PER_NODE_S = 40
DISTRIBUTION_TIME_MULTIPLIER     = 2.0


def _estimate_distribution_lead_time_s() -> int:
    """Cuánto tarda en citarse a toda la red, en segundos.

    Se calcula y no se supone. A un nodo de clase C se le habla cuando haga
    falta, así que su cita cuesta lo que cueste leer y escribir. A uno de clase
    A solo se le puede hablar en la ventana que abre cada trama suya, de modo
    que cada paso puede costar un ciclo entero de muestreo: la misma operación
    pasa de medio minuto a diez.

    Nunca por debajo del mínimo de antelación, que además da margen a quien
    acaba de pulsar para arrepentirse.
    """
    total = 0.0
    try:
        import netstatus
        with closing(_conn()) as c, c:
            now = time.time()
            node_rows = c.execute(
                """SELECT origin FROM node_status
                    WHERE origin BETWEEN 1 AND 254 AND last_seen > ?""",
                (now - 3600,)).fetchall()
            for (origin,) in node_rows:
                estimated_seconds = DISTRIBUTION_TIME_PER_NODE_S
                cat = c.execute(
                    "SELECT catalog_json FROM node_catalog WHERE origin_id = ?",
                    (origin,)).fetchone()
                if cat and netstatus._catalog_receive_class(cat[0]) == "A":
                    sample_period_s = netstatus._observed_sample_period_s(c, origin, now) or 600
                    estimated_seconds += 2 * sample_period_s      # una lectura y una escritura
                total += estimated_seconds
    except sqlite3.Error:
        raise
    except Exception:                           # noqa: BLE001
        return MIN_MIGRATION_LEAD_TIME_S
    return max(MIN_MIGRATION_LEAD_TIME_S, int(total * DISTRIBUTION_TIME_MULTIPLIER))


@router.get("/migracion/estimacion")
def migracion_estimacion():
    """Cuándo caería el salto si se programara ahora, para enseñarlo antes."""
    estimated_seconds = _estimate_distribution_lead_time_s()
    return {"segundos": estimated_seconds, "apply_at": int(time.time()) + estimated_seconds}


@router.post("/migracion")
async def migracion_crear(request: Request):
    """Programa el cambio coordinado de parámetros de red.

    El servicio distribuye los parámetros y espera los acuses antes de
    cambiar el perfil del Gateway. El valor de `apply_at` es una estimación
    para calcular el plazo de recuperación. No sustituye a los acuses.
    """
    try:
        body = json.loads((await request.body()) or b"{}")
    except json.JSONDecodeError:
        return _err(400, "body JSON inválido")

    lines, err = _parse_body(body)     # misma validación que el camino directo
    if err:
        return _err(400, err)
    return await run_in_threadpool(_migracion_crear, body)


def _migration_lora_profile(profile, current=None):
    values = (current or _native_profile()).values
    key = profile.get('sec_key', '')
    fields = ('network_id', 'sf', 'bw_khz', 'max_ttl')
    return validate_profile({**values, **{name: profile[name] for name in fields}, 'frequency_hz': profile['freq_hz'],
                             'security_enabled': bool(key)}, key)


def _migracion_crear(body):
    try:
        with runtime_write_access(exclusive=True) as allowed:
            if not allowed:
                return _err(409, 'backup_restore_running')
            _settle_registry_radio()
            return _programar_migracion(body)
    except (CloudError, OSError, sqlite3.Error, ValueError) as error:
        return _registry_failure(error)


def _programar_migracion(body):

    # El plazo estimado sirve para calcular la ventana de recuperación.
    # Aunque se indique una hora, el cambio de perfil depende de los acuses.
    now = int(time.time())
    if body.get("apply_at"):
        try:
            apply_at = int(body["apply_at"])
        except (TypeError, ValueError):
            return _err(400, "apply_at inválido")
        if apply_at - now < MIN_MIGRATION_LEAD_TIME_S:
            return _err(400, f"el salto debe programarse con al menos "
                             f"{MIN_MIGRATION_LEAD_TIME_S // 60} minutos de "
                             f"antelación, que es lo que tarda el reparto")
        if apply_at - now > MAX_MIGRATION_LEAD_TIME_S:
            return _err(400, "el salto no puede programarse a más de una semana")
    else:
        apply_at = now + _estimate_distribution_lead_time_s()

    old_profile, err = _current_network_profile()
    if err:
        return _err(502, err)
    if old_profile.get('region', body['region']) != body['region']:
        LOG.warning('event=network_config.rejected reason=migration_region_changed')
        return _err(409, 'setup_radio_region_change')

    new_profile = dict(old_profile)
    new_profile.update({
        "network_id": int(body["network_id"]),
        "freq_hz":    int(body["frequency_hz"]),
        "sf":         int(body["sf"]),
        "bw_khz":     int(body["bw_khz"]),
        "max_ttl":    int(body["max_ttl"]),
    })
    if body.get("security_enabled"):
        security_key = str(body.get("security_key", "")).strip()
        new_profile["sec_key"] = security_key or old_profile["sec_key"]
    else:
        new_profile["sec_key"] = ""

    if new_profile == old_profile:
        return _err(400, "los parámetros nuevos son idénticos a los vigentes")

    win_s = int(body.get("recov_win_s", 15))
    per_s = int(body.get("recov_per_s", 300))
    recovery_hours = float(body.get("recov_h", 24))
    if not 5 <= win_s <= 120:
        return _err(400, "recov_win_s fuera de 5-120")
    if not win_s * 4 <= per_s <= 3600:
        return _err(400, "recov_per_s fuera de rango (al menos cuatro veces "
                         "la ventana, y como mucho una hora)")
    if not 0 < recovery_hours <= 168:
        return _err(400, "recov_h fuera de 0-168")
    recov_until = apply_at + int(recovery_hours * 3600)

    try:
        with closing(_conn()) as c, c:
            migration_row = c.execute(
                """SELECT id, state FROM net_migration
                    WHERE state IN ('programada', 'saltada')
                 ORDER BY id DESC LIMIT 1""").fetchone()
            if migration_row is not None:
                return JSONResponse(
                    status_code=409,
                    content={"error": "ya hay una operación en curso; "
                                      "ciérrala o abórtala antes de programar otra",
                             "id": migration_row[0], "state": migration_row[1]})
            change = registry_radio.reserve(DB_PATH, lambda: _migration_lora_profile(new_profile), migration=True)
            cur = c.execute(
                """INSERT INTO net_migration
                       (apply_at, old_profile, new_profile, state, recov_win_s,
                        recov_per_s, recov_until, created_ts)
                   VALUES (?, ?, ?, 'programada', ?, ?, ?, ?)""",
                (apply_at, json.dumps(old_profile), json.dumps(new_profile),
                 win_s, per_s, recov_until, time.time()))
            mig_id = cur.lastrowid
            registry_radio.scheduled(c, change, mig_id)
            # La migración y todos sus destinatarios se publican juntos.
            node_entries = [int(r[0]) for r in c.execute(
                """SELECT origin FROM node_status
                    WHERE origin BETWEEN 1 AND 254 AND last_seen > ?
                 ORDER BY origin""", (time.time() - 3600,)).fetchall()]
            for o in node_entries:
                c.execute(
                    """INSERT OR IGNORE INTO net_migration_reparto
                           (migration_id, origin, state, updated_ts)
                       VALUES (?, ?, 'pending', ?)""",
                    (mig_id, o, time.time()))
            c.commit()
    except sqlite3.Error as e:
        return _err(503, f"buffer no disponible: {e}")

    LOG.info("event=network_migration.scheduled id=%d apply_at_epoch=%d targets=%s",
             mig_id, apply_at, node_entries)
    return {"id": mig_id, "apply_at": apply_at, "recov_until": recov_until,
            "old_profile": _migration_status_profile(old_profile),
            "new_profile": _migration_status_profile(new_profile),
            "reparto": node_entries}


@router.get("/migracion")
def migracion_estado():
    """Estado de la operación viva, con lo que el panel necesita para pintarla.

    El pase de lista sale de en qué mundo se ha oído a cada nodo después del
    salto. Tres respuestas y no dos: migrado, rezagado, y sin noticias. La
    tercera es la que hay que poder distinguir para no dar por perdido a un
    nodo que solo llevaba un rato callado.
    """
    try:
        if registry_radio.pending(DB_PATH) is not None:
            with runtime_write_access(exclusive=True) as allowed:
                if allowed:
                    _settle_registry_radio()
    except (CloudError, OSError, sqlite3.Error, ValueError) as error:
        return _registry_failure(error)
    try:
        with closing(_conn()) as c, c:
            migration_row = c.execute(
                """SELECT id, apply_at, old_profile, new_profile, state,
                          recov_win_s, recov_per_s, recov_until, detail,
                          rescate_hasta
                     FROM net_migration
                    WHERE state IN ('programada', 'saltada')
                 ORDER BY id DESC LIMIT 1""").fetchone()
            if migration_row is None:
                return {"activa": False}
            mig_id = migration_row[0]
            node_sightings = c.execute(
                """SELECT node_id, profile, ts FROM net_migration_seen
                    WHERE migration_id = ? ORDER BY node_id""",
                (mig_id,)).fetchall()
            try:
                distribution_rows = [{"origin": r[0], "state": r[1], "detail": r[2]}
                           for r in c.execute(
                               """SELECT origin, state, detail
                                    FROM net_migration_reparto
                                   WHERE migration_id = ? ORDER BY origin""",
                               (mig_id,)).fetchall()]
            except sqlite3.OperationalError as error:
                if str(error) != 'no such table: net_migration_reparto':
                    raise
                distribution_rows = []
    except sqlite3.Error as e:
        return _err(503, f"buffer no disponible: {e}")

    now = int(time.time())
    apply_at, state = migration_row[1], migration_row[4]
    win_s, per_s, recov_until = migration_row[5], migration_row[6], migration_row[7]

    roll: dict[int, dict] = {}
    for node_id, profile, ts in node_sightings:
        e = roll.setdefault(int(node_id), {"node_id": int(node_id),
                                           "nuevo": None, "viejo": None})
        e[profile] = ts
    node_entries = []
    for e in roll.values():
        # Un nodo con rastro en los dos mundos migró y luego revirtió, o al
        # revés. Manda el más reciente, que es donde está ahora.
        if e["nuevo"] and (not e["viejo"] or e["nuevo"] >= e["viejo"]):
            e["estado"] = "migrado"
        elif e["viejo"]:
            e["estado"] = "rezagado"
        else:
            e["estado"] = "sin noticias"
        node_entries.append(e)

    out = {
        "activa": True, "id": mig_id, "state": state,
        "apply_at": apply_at, "faltan_s": max(0, apply_at - now),
        "old_profile": _migration_status_profile(json.loads(migration_row[2])),
        "new_profile": _migration_status_profile(json.loads(migration_row[3])),
        "recov_win_s": win_s, "recov_per_s": per_s,
        "recov_until": recov_until, "detail": migration_row[8],
        "nodos": node_entries,
        # El reparto recoge los acuses previos al cambio de perfil.
        # Las recepciones posteriores permiten comprobar qué nodos migraron.
        "reparto": distribution_rows,
        "citados": sum(1 for r in distribution_rows if r["state"] == "done"),
        "por_citar": sum(1 for r in distribution_rows
                         if r["state"] not in ("done", "failed")),
        # Solo se cuentan los rezagados confirmados. Antes del primer
        # rescate aún se desconoce el perfil de los nodos sin respuesta.
        "rezagados": [e["node_id"] for e in node_entries if e["estado"] == "rezagado"],
        "rescate_hasta": migration_row[9] or 0,
        "rescate_s": max(0, int((migration_row[9] or 0) - now)),
    }
    if state == "saltada":
        # El plazo de rescate indica el perfil solicitado. La radio puede
        # tardar en aplicarlo hasta que el servicio relea la operación.
        out["mundo"] = "viejo" if out["rescate_s"] > 0 else "nuevo"
        out["recuperacion_restante_s"] = max(0, recov_until - now)
    return out


# Cuánto se queda el gateway en los parámetros viejos al ir a por un rezagado.
#
# Tiene suelo y techo, y los dos están medidos. Por debajo no rescata: ver al
# rezagado es un beacon y su registro, un segundo, pero volver a citarlo es
# escribirle su configuración, que con ocho fragmentos y una ronda de
# reparación fueron veinte segundos en banco. Por encima rompe a los que ya
# estaban bien: a los noventa segundos sin beacon, un nodo migrado da al padre
# por perdido y se pone a buscar supernodo.
DEFAULT_RESCUE_DURATION_S     = 45
MAX_RESCUE_DURATION_S = 60


@router.post("/migracion/saltar")
def migracion_saltar(body: dict = Body(default={})):
    """Salta sin esperar a los nodos que falten por confirmar.

    El salto normal ocurre solo cuando todos han contestado "ok, salto". Si
    alguno está desenchufado, esperar indefinidamente deja al resto en el
    limbo, y seguir sin él es una decisión del operador y no del programa: el
    que se queda atrás sigue midiendo con los parámetros viejos, y luego se le
    recoge con el botón de buscar rezagados.
    """
    try:
        with closing(_conn()) as c, c:
            migration_row = c.execute(
                """SELECT id FROM net_migration
                    WHERE state = 'programada' ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            if migration_row is None:
                return _err(409, "no hay ninguna operación esperando")
            c.execute("UPDATE net_migration SET saltar_igual = 1, "
                      "updated_ts = ? WHERE id = ?", (time.time(), migration_row[0]))
            c.commit()
    except sqlite3.Error as e:
        return _err(503, f"buffer no disponible: {e}")
    LOG.warning("event=network_migration.force_switch_requested id=%d",
                migration_row[0])
    return {"id": migration_row[0], "saltar_igual": True}


@router.post("/migracion/rescatar")
def migracion_rescatar(body: dict = Body(default={})):
    """Solicita el rescate de los nodos pendientes con el perfil anterior.

    Al indicar «cortar» se cancela la solicitud. El servicio recupera el
    perfil nuevo cuando procesa la cancelación.
    """
    try:
        duration_s = int(body.get("segundos") or DEFAULT_RESCUE_DURATION_S)
    except (TypeError, ValueError):
        return _err(400, "segundos inválido")
    if not 10 <= duration_s <= MAX_RESCUE_DURATION_S:
        return _err(400, f"segundos fuera de 10-{MAX_RESCUE_DURATION_S}: por debajo no "
                         f"da tiempo a citar al rezagado, y por encima los "
                         f"nodos que ya migraron dan al gateway por perdido")
    stop_rescue = bool(body.get("cortar"))
    try:
        with closing(_conn()) as c, c:
            migration_row = c.execute(
                """SELECT id, state FROM net_migration
                    WHERE state = 'saltada' ORDER BY id DESC LIMIT 1""").fetchone()
            if migration_row is None:
                return _err(409, "no hay ninguna operación ya saltada")
            rescue_until = 0.0 if stop_rescue else time.time() + duration_s
            c.execute("UPDATE net_migration SET rescate_hasta = ?, "
                      "updated_ts = ? WHERE id = ?",
                      (rescue_until, time.time(), migration_row[0]))
            c.commit()
    except sqlite3.Error as e:
        return _err(503, f"buffer no disponible: {e}")
    LOG.info("event=network_migration.rescue id=%d detail=%s", migration_row[0],
             "cortado" if stop_rescue else f"durante {duration_s} s")
    return {"id": migration_row[0], "rescate_hasta": rescue_until,
            "segundos": 0 if stop_rescue else duration_s}


@router.post("/migracion/cerrar")
def migracion_cerrar(body: dict = Body(default={})):
    """Termina la operación. Con `abortar`, antes del salto; sin él, después.

    Cerrar tras el salto escribe los parámetros nuevos en gateway.env, que es
    lo que convierte el cambio en el estado normal de la instalación: a partir
    de ahí un reinicio del servicio arranca ya en el mundo nuevo sin depender
    de que quede rastro de la operación.

    Al abortar se detiene el reparto. Una configuración que el nodo ya
    haya recibido puede haberse aplicado antes de la cancelación.
    """
    abort_migration = bool(body.get("abortar", False))
    try:
        with runtime_write_access(exclusive=True) as allowed:
            if not allowed:
                return _err(409, 'backup_restore_running')
            return _cerrar_migracion(abort_migration)
    except (CloudError, OSError, sqlite3.Error, ValueError) as error:
        return _registry_failure(error)


def _cerrar_migracion(abort_migration):
    try:
        with closing(_conn()) as c, c:
            migration_row = c.execute(
                """SELECT id, state, new_profile FROM net_migration
                    WHERE state IN ('programada', 'saltada')
                 ORDER BY id DESC LIMIT 1""").fetchone()
            if migration_row is None:
                return _err(404, "no hay ninguna operación en curso")
            mig_id, state, new_profile_json = migration_row
            if abort_migration and state == "saltada":
                return _err(409, "el salto ya se ejecutó: la operación se "
                                 "cierra, no se aborta")
            change = registry_radio.pending(DB_PATH)
            new_profile = json.loads(new_profile_json)
            if change is None and not abort_migration:
                change = registry_radio.reserve(DB_PATH, lambda: _migration_lora_profile(new_profile), migration=True)
                change = registry_radio.scheduled(c, change, mig_id)
            if change is not None:
                if change.migration_id != mig_id:
                    raise CloudError('equipment_registry_radio_pending', 409)
                registry_radio.check_target(change, lambda: _migration_lora_profile(new_profile))
                if abort_migration:
                    registry_radio.aborted(c, change)
            if abort_migration:
                # El bloqueo exclusivo cubre la cancelación y las dos colas. El número
                # de nodo por sí solo también coincidiría con operaciones ajenas.
                for table, field, active in (
                    ("config_read", "read_id", ("pending", "asking", "reading", "receiving")),
                    ("config_push", "push_id", ("pending", "sending", "committing")),
                ):
                    placeholders = ",".join("?" for _ in active)
                    c.execute(f"""UPDATE {table} SET state='failed', detail='network_migration_aborted', updated_ts=?
                                   WHERE state IN ({placeholders}) AND id IN (
                                       SELECT {field} FROM net_migration_reparto WHERE migration_id=?)""",
                              (time.time(), *active, mig_id))
            c.execute(
                """UPDATE net_migration SET state = ?, detail = ?, updated_ts = ?
                    WHERE id = ?""",
                ("abortada" if abort_migration else "cerrada",
                 "abortada desde el visor antes del salto" if abort_migration
                 else "cerrada desde el visor",
                 time.time(), mig_id))
            c.commit()
    except sqlite3.Error as e:
        return _err(503, f"buffer no disponible: {e}")

    if abort_migration:
        LOG.info("event=network_migration.aborted id=%d state=before_switch", mig_id)
        return {"ok": True, "id": mig_id, "state": "abortada"}

    ok, out = _write_migration_configuration(new_profile)
    if not ok:
        LOG.warning("event=network_migration.closed id=%d gateway_config_updated=false detail=%s",
                    mig_id, out)
        return _err(502, f"operación cerrada, pero gateway.env no se pudo "
                         f"actualizar: {out}. El servicio sigue en los "
                         f"parámetros nuevos hasta que se reinicie.")
    registry_radio.applied(DB_PATH, change)
    LOG.info("event=network_migration.closed id=%d gateway_config_updated=true", mig_id)
    return {"ok": True, "id": mig_id, "state": "cerrada", "output": out}


def _write_migration_configuration(new_profile):
    lines = [
        f"MODULINKR_LORA_FREQ_HZ={new_profile['freq_hz']}",
        f"MODULINKR_NETWORK_ID={new_profile['network_id']}",
        f"MODULINKR_SF={new_profile['sf']}",
        f"MODULINKR_BW_KHZ={new_profile['bw_khz']}",
        f"MODULINKR_MAX_TTL={new_profile['max_ttl']}",
        f"MODULINKR_SEC_ENABLED={'1' if new_profile.get('sec_key') else '0'}",
    ]
    if new_profile.get("sec_key"):
        lines.append(f"MODULINKR_SEC_KEY={new_profile['sec_key']}")
    return _sudo_stdin(SET_NET_SH, "\n".join(lines) + "\n", timeout_s=40)


def _settle_registry_radio():
    change = registry_radio.pending(DB_PATH)
    if change is None:
        return
    if change.migration_id is not None and change.confirmed_after is None:
        with closing(_conn()) as c, c:
            row = c.execute('SELECT state, new_profile FROM net_migration WHERE id=?', (change.migration_id,)).fetchone()
        if row is None or row[0] != 'cerrada':
            return
        profile = json.loads(row[1])
        current = _native_profile()
        target = _migration_lora_profile(profile, current)
        registry_radio.check_target(change, lambda: target)
        # Una escritura ya aplicada puede seguir pendiente de registro en SQLite.
        if not current.equivalent(target) and not _write_migration_configuration(profile)[0]:
            raise CloudError('equipment_registry_radio_configuration_pending', 503)
        registry_radio.applied(DB_PATH, change)
    registry_radio.settle(DB_PATH)


def _resume_registry_radio(check_initial=False):
    with runtime_write_access(exclusive=True) as allowed:
        if allowed:
            try:
                _settle_registry_radio()
                change = registry_radio.pending(DB_PATH)
                if check_initial or change is not None and change.initial and change.confirmed_after is None:
                    registry_radio.publish_initial_profile(DB_PATH)
            except (CloudError, OSError, sqlite3.Error, ValueError) as error:
                LOG.debug('event=equipment_registry_radio_pending type=%s', type(error).__name__)


async def run_registry_radio_worker(is_ready):
    next_initial_check = 0.0
    while True:
        if is_ready():
            now = time.monotonic()
            check_initial = now >= next_initial_check
            await run_in_threadpool(_resume_registry_radio, check_initial)
            if check_initial:
                next_initial_check = now + 120
        await asyncio.sleep(10)
