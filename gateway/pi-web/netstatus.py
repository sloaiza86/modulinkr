#!/usr/bin/env python3
"""ModuLinkr, acceso de solo lectura al buffer.db del gateway (visor web).

El visor no comparte proceso ni sockets con el servicio del gateway: lee
su SQLite en modo read-only (URI mode=ro). WAL permite lectores
concurrentes con el escritor sin bloquearse. La conexión se abre por
petición: barata a la escala de un panel local y evita cursores rancios.

Fuentes (pi-web/README.md §3):
  node_status   última trama oída por nodo, RSSI/SNR, padre, hop
  node_catalog  nombre y firmware anunciados en el NODE_REGISTER
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pi-service"))

import identity
from buffer import BUFFER_ORIGINS
from sqlite_contention import gateway_connect

# Misma variable y default que gateway_service.py: en el Pi instalado la
# fija /etc/modulinkr/gateway.env (GW_HOME/modulinkr_buffer.db).
DB_PATH = os.environ.get("MODULINKR_DB", "/home/practica/modulinkr_buffer.db")

# El heartbeat del firmware actual tiene un periodo de 60 s. Se tolera
# una pérdida completa y 15 s de margen, incluso sin historial de arranque.
ONLINE_S = 135.0
MODEM_STATUS_S = 135.0
DELIVERY_MIN_S = 45.0
DELIVERY_MARGIN_S = 15.0

# Frescura del latido de estado del servicio (gateway_status). Más corto
# que ONLINE_S: gobierna el veredicto de "servicio caído". Debe cubrir
# varios periodos del latido del servicio (MODULINKR_HEARTBEAT_S, 3 s).
HEARTBEAT_S = float(os.environ.get("MODULINKR_WEB_HEARTBEAT_S", "15"))

GATEWAY_ID = 255


# Fallo que el nodo declara en su NODE_HEALTH (§16.1).
HL_FAULT_NAMES = {0: "ninguno", 1: "transmisor mudo", 2: "receptor mudo"}

# Causa del último arranque, con los códigos de esp_reset_reason_t. Los nombres
# son los mismos que imprime el nodo por el puerto serie, para que quien mire
# la pantalla y quien mire el log estén hablando de lo mismo.
HL_RESET_NAMES = {
    1: "encendido", 2: "reset externo", 3: "software", 4: "panico",
    5: "watchdog de interrupcion", 6: "watchdog de tarea", 7: "watchdog",
    9: "brownout", 10: "sdio", 8: "deep sleep",
}

MB_DEBUG_NAMES = {
    0: "off",
    1: "errors_last",
    2: "errors_each",
    3: "all_last",
    4: "all_each",
}


_READ_CONN = ContextVar("network_read_connection", default=None)


@contextmanager
def _conn():
    shared = _READ_CONN.get()
    if shared is not None:
        yield shared
        return
    c = gateway_connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=2.0)
    try:
        yield c
    finally:
        c.close()


@contextmanager
def read_snapshot():
    """Conserva una sola versión de las rutas, la identidad y el catálogo durante cada consulta."""
    shared = _READ_CONN.get()
    if shared is not None:
        yield shared
        return
    with _conn() as c:
        c.execute("BEGIN")
        token = _READ_CONN.set(c)
        try:
            yield c
        finally:
            _READ_CONN.reset(token)
            c.rollback()


def snapshot(*, include_series: bool = False) -> dict:
    """La supervisión y el visor consultan los valores actuales. La API puede incluir la última hora."""
    with read_snapshot():
        state = network_state()
        latest = last_values(include_cloud=False, include_series=include_series)
        return {"state": state, "latest": latest, "catalogs": catalogs()}


def database_missing(error):
    # Un error de permisos o una ruta ocupada no acreditan que falte el búfer.
    if getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_CANTOPEN:
        try:
            Path(DB_PATH).lstat()
        except FileNotFoundError:
            return True
        except OSError:
            pass
    return False


def _optional_schema(error):
    # Algunas tablas aún no existen mientras arranca el servicio de radio.
    if not database_missing(error) and not str(error).startswith(('no such table: ', 'no such column: ')):
        raise error


def _catalog_schemas(catalog_json) -> str:
    """Declara el contrato del catálogo; vacío indica registro incompleto."""
    if not catalog_json:
        return ""
    try:
        return json.loads(catalog_json).get("schemas", "") or ""
    except (ValueError, AttributeError):
        return ""


def _observed_sample_period_s(conn, origin: int, now: float) -> float | None:
    """Intervalo de muestreo observado de un nodo, en segundos.

    Sale de las diferencias entre los `ts` de sus últimas muestras, con la
    MEDIANA y no la media: un hueco por una entrega perdida inflaría el
    promedio y haría creer que el nodo va más lento de lo que va. Es el mismo
    criterio con el que el gateway dimensiona las ventanas de silencio.

    Se combinan capturas distintas de ambas vías. La hora de recepción no
    participa, porque una descarga del buffer puede entregar horas de datos
    en una sola ráfaga.
    """
    try:
        rows = conn.execute(
            "SELECT DISTINCT ts FROM buffer WHERE origin_id = ? AND ts > 0 AND ts <= ? ORDER BY ts DESC LIMIT 8",
            (origin, now)).fetchall()
        try:
            rows += conn.execute(
                "SELECT captured_ts FROM nbiot_captures WHERE origin = ? AND captured_ts <= ? ORDER BY captured_ts DESC LIMIT 8",
                (origin, now)).fetchall()
        except sqlite3.OperationalError as error:
            _optional_schema(error)
    except sqlite3.OperationalError as error:
        _optional_schema(error)
        return None
    captures = sorted({r[0] for r in rows}, reverse=True)[:8]
    if len(captures) < 3:
        return None
    deltas = sorted(a - b for a, b in zip(captures, captures[1:]) if a > b)
    return float(deltas[len(deltas) // 2]) if deltas else None


def _data_staleness_threshold_s(period_s: float | None) -> float:
    """Dos capturas esperadas y un margen de entrega, sin techo artificial."""
    return DELIVERY_MIN_S if period_s is None else max(
        DELIVERY_MIN_S, 2 * period_s + DELIVERY_MARGIN_S)


def _catalog_receive_class(catalog_json: str) -> str:
    """Clase declarada: A o C. Un registro incompleto conserva valor vacío."""
    if not catalog_json:
        return ""
    try:
        value=json.loads(catalog_json).get("class", "")
        return value if value in ("A", "C") else ""
    except (ValueError, AttributeError):
        return ""


def duty_by_origin(window_s: float = 3600.0) -> dict:
    """Duty cycle por transmisor en la ventana (v3.1, EN 300 220-1): suma
    de deltas positivos del contador tx_ms entre reportes consecutivos
    dividida por el tiempo cubierto. Delta negativo = reinicio del nodo,
    abre segmento nuevo. Incluye al gateway (origen 255), que se reporta
    a sí mismo con la cadencia del beacon."""
    t0 = time.time() - window_s
    try:
        with _conn() as c:
            # Se acota la lectura por hora antes de agrupar por origen. Si coinciden
            # las marcas de tiempo, el orden de llegada distingue los reinicios.
            rows = c.execute(
                """WITH recent AS (
                       SELECT origin, t_recv, rowid AS arrival, tx_ms FROM node_airtime
                       WHERE t_recv >= ? ORDER BY t_recv, rowid
                   ), increments AS (
                       SELECT origin, t_recv, tx_ms - LAG(tx_ms) OVER (
                           PARTITION BY origin ORDER BY t_recv, arrival
                       ) AS delta FROM recent
                   )
                   SELECT origin, MIN(t_recv), MAX(t_recv),
                          SUM(CASE WHEN delta > 0 THEN delta ELSE 0 END)
                   FROM increments GROUP BY origin""",
                (t0,)).fetchall()
    except sqlite3.OperationalError as error:
        _optional_schema(error)
        # Sin la tabla de reportes no hay evidencia para calcular el duty.
        return {}
    return {origin: total / ((last - first) * 1000.0) if last > first else None
            for origin, first, last, total in rows}


def radio_present():
    """Se distingue la presencia USB durante el alta de un perfil operativo confirmado."""
    state = gateway_link_state()
    if state['lora_link'] is True:
        return True
    if state.get('service_online') is not True:
        return False
    try:
        with _conn() as connection:
            row = connection.execute('SELECT ts FROM radio_identity WHERE id=1').fetchone()
        return bool(row and 0 <= time.time() - row[0] <= 60)
    except sqlite3.OperationalError as error:
        _optional_schema(error)
        return False
    except TypeError:
        return False


def gateway_link_state() -> dict:
    """Estado de los enlaces del gateway (LoRa y MQTT) desde el latido que
    el servicio escribe en gateway_status. Si el latido no se refresca
    dentro de HEARTBEAT_S, el servicio se da por caído y ambos enlaces por
    abajo. Sin tabla o sin reporte se conserva el estado desconocido,
    que no acredita disponibilidad del servicio ni de los enlaces."""
    now = time.time()
    unknown = {"service_online": None, "lora_link": None,
               "mqtt_enabled": None, "mqtt_connected": None,
               "status_ago_s": None, "service_until": 0}
    try:
        with _conn() as c:
            row = c.execute(
                """SELECT t_updated, lora_link, mqtt_enabled, mqtt_connected
                   FROM gateway_status WHERE id = 1""").fetchone()
    except sqlite3.OperationalError as error:
        _optional_schema(error)
        return unknown
    if row is None:
        return unknown
    t_updated, lora, mqtt_en, mqtt_up = row
    fresh = (now - t_updated) <= HEARTBEAT_S
    return {
        "service_online": fresh,
        "lora_link":      bool(lora) if fresh else False,
        "mqtt_enabled":   bool(mqtt_en),
        "mqtt_connected": bool(mqtt_up) if fresh else False,
        "status_ago_s":   round(now - t_updated, 1),
        "service_until": t_updated + HEARTBEAT_S,
    }


ACTIVE_FIRMWARE_SESSION_STATES = ("offering", "sending", "polling", "repairing",
                  "install_req", "installing", "pending", "committing")


def _active_firmware_sessions(conn) -> dict:
    """Nodos con una sesión de firmware abierta, y en qué fase va cada uno.

    Es una ventana de mantenimiento, en el sentido corriente del término en
    supervisión: durante una intervención declarada sobre un equipo se sigue
    midiendo y guardando todo, lo que se suspende es la alarma. Aquí hace
    falta porque durante la sesión el nodo calla sus tramas de diagnóstico
    para no perder fragmentos con su propia voz, de modo que la falta de
    noticias es el comportamiento correcto y no un fallo que avisar.

    Devuelve `{origen: fase}`. La clave 0 significa toda la red, que es el
    caso de una difusión sin destinatario concreto.
    """
    firmware_sessions: dict = {}
    for table, col in (("fw_bcast", "target"),):
        try:
            rows = conn.execute(
                f"SELECT {col}, state FROM {table} "
                f"WHERE state IN ({','.join('?' * len(ACTIVE_FIRMWARE_SESSION_STATES))}) "
                f"ORDER BY id",
                ACTIVE_FIRMWARE_SESSION_STATES).fetchall()
        except sqlite3.OperationalError as error:
            _optional_schema(error)
            continue        # Almacenamiento todavía sin inicializar.
        for destination, session_state in rows:
            firmware_sessions[0 if destination is None else int(destination)] = session_state
    return firmware_sessions


@read_snapshot()
def network_state() -> dict:
    """Estado por nodo para /api/red: node_status enriquecido con el
    nombre y firmware del catálogo, el veredicto online/offline y el duty
    cycle de la última hora medido en cada transmisor."""
    now = time.time()
    duty = duty_by_origin()
    # Las columnas de salud las crea la migración del SERVICIO del gateway, que
    # es otro proceso y se reinicia por separado. Pedirlas sin más hacía que
    # toda la consulta fallara si el visor se reiniciaba primero, y el visor sin
    # lista de nodos parece una red sin nodos: el 2-ago-2026 dio la impresión de
    # que ninguno se registraba. Una pantalla no puede depender de en qué orden
    # se reinicien dos servicios, así que si las columnas no están todavía se
    # pide lo de siempre y la salud sale vacía.
    HEALTH_STATUS_COLUMNS = ("s.hl_fault, s.hl_reset_reason, s.hl_boots, s.hl_probes, "
                  "s.hl_reinits, s.hl_resets, s.hl_reboots, s.hl_updated")
    base = """SELECT ids.origin, COALESCE(s.last_seen, 0), s.last_frame_type, s.rssi,
                      s.snr, s.parent_id, s.hop_count,
                      k.node_name, k.fw_version, k.catalog_json,
                      s.nbiot_flags, s.nbiot_csq, s.nbiot_updated, s.mqtt_seen,
                      s.mb_debug, s.mb_debug_updated{extra}
               FROM (SELECT origin FROM node_status
                     UNION SELECT origin FROM nbiot_last) ids
               LEFT JOIN node_status s ON s.origin = ids.origin
               LEFT JOIN node_catalog k ON k.origin_id = ids.origin
               ORDER BY ids.origin"""
    with _conn() as c:
        has_health_status = True
        try:
            rows = c.execute(base.format(extra=",\n" + HEALTH_STATUS_COLUMNS)).fetchall()
        except sqlite3.OperationalError as error:
            _optional_schema(error)
            has_health_status = False
            rows = c.execute(base.format(extra="")).fetchall()
        try:
            parent_times = dict(c.execute("SELECT origin,parent_updated FROM node_status"))
        except sqlite3.OperationalError as error:
            _optional_schema(error)
            parent_times = {}
        try:
            signal_times = dict(c.execute("SELECT origin,signal_at FROM node_status"))
        except sqlite3.OperationalError as error:
            _optional_schema(error)
            signal_times = {}
        try:
            radio_health = {row[0]: row[1:] for row in c.execute(
                """SELECT s.origin, s.hl_radio_boots_observed, s.hl_radio_boots_since,
                          s.hl_radio_link_recovered_at, s.hl_radio_recovery
                   FROM node_status s JOIN identity_bindings i ON i.origin = s.origin
                   WHERE i.conflict = 0 AND i.uid = s.hl_device_uid AND i.boot = s.hl_boot_id"""
            )}
        except sqlite3.OperationalError as error:
            _optional_schema(error)
            # El visor también arranca antes de que el servicio de radio migre la base.
            radio_health = {}
        firmware_sessions = _active_firmware_sessions(c)
        periods = {r[0]: _observed_sample_period_s(c, r[0], now) for r in rows}
    nodes = [
        {
            "origin":     r[0],
            "name":       r[7],
            "fw_version": r[8],
            # Un registro incompleto no acredita el formato de configuración.
            "schemas":    _catalog_schemas(r[9]),
            # Clase (v4.0, §21): 'C' escucha siempre, 'A' solo tras hablar.
            # Decide la latencia de bajada y si la difusión le alcanza.
            "class":      _catalog_receive_class(r[9]),
            "last_seen":  r[1],
            "ago_s":      round(now - r[1], 1),
            # El umbral es de ESTE nodo, medido sobre su propio ritmo. Viaja
            # al visor para que la pantalla juzgue la frescura del dato con el
            # mismo criterio y no con una constante suya.
            "online_s":   ONLINE_S,
            "online":     0 <= now - r[1] < ONLINE_S,
            # Umbral para la última medida, que va contra el ritmo de muestreo
            # y no contra el del latido: son dos preguntas distintas.
            "datos_s":    _data_staleness_threshold_s(periods[r[0]]),
            "sample_period_s": periods[r[0]],
            "last_frame": r[2],
            "rssi":       r[3],
            "snr":        r[4],
            "signal_at":  signal_times.get(r[0]),
            "parent_id":  r[5],
            "parent_updated": parent_times.get(r[0]) or 0,
            "hop_count":  r[6],
            "duty_1h":    duty.get(r[0]),
            # Estado NB-IoT/MQTT del supernodo (frame-format.md §6): None si
            # el nodo nunca lo reportó (no es supernodo o aún no se oyó su
            # heartbeat con estado). nbiot_ago_s da la frescura del dato.
            "nbiot_flags": r[10],
            "nbiot_seen": r[12],
            "mqtt_seen": r[13],
            "nbiot_csq":   r[11],
            "nbiot_ago_s": None if r[12] is None else round(now - r[12], 1),
            # Actividad del supernodo en el broker cloud (visto por la
            # suscripción del gateway): fuente primaria del chip NB-IoT/MQTT,
            # más veraz que el heartbeat y sobrevive a la caída del LoRa.
            "mqtt_ago_s":  None if r[13] is None else round(now - r[13], 1),
            # Modo de depuración Modbus vigente en el nodo (NODE_HEALTH, v3.4).
            # None si el nodo aún no ha reportado ninguna. Lo usa la pestaña de
            # tramas Modbus para decir qué modo está activo, incluido `off`.
            "mb_debug":       r[14],
            "mb_debug_name":  MB_DEBUG_NAMES.get(r[14]),
            "mb_debug_ago_s": None if r[15] is None else round(now - r[15], 1),
            # Ventana de mantenimiento: fase de la sesión de firmware abierta
            # sobre este nodo, o None. Con sesión abierta el visor no da por
            # caído al nodo, dice que se está actualizando.
            "fw_session":     firmware_sessions.get(r[0]) or firmware_sessions.get(0),
            # Salud del nodo (NODE_HEALTH, §16.1). None mientras no llegue el
            # primero, que solo se emite al arrancar y tras una recuperación
            # de radio: un nodo estable puede tardar en reportar, y eso no es
            # lo mismo que reportar ceros.
            "health": None if not has_health_status or r[23] is None else {
                "fault":        r[16],
                "fault_name":   HL_FAULT_NAMES.get(r[16], "desconocido"),
                "reset_reason": r[17],
                "reset_name":   HL_RESET_NAMES.get(r[17], "desconocida"),
                "boots":        r[18],
                # Sondeos, reinicializaciones de radio, ATZ y reinicios del
                # nodo: los cuatro peldaños de la escalera de recuperación, de
                # menos a más agresivo.
                "probes":       r[19],
                "reinits":      r[20],
                "resets":       r[21],
                "reboots":      r[22],
                "ago_s":        round(now - r[23], 1),
            },
        }
        for r in rows
    ]

    try:
        with _conn() as c:
            since = dict(c.execute("SELECT origin, hl_counters_since FROM node_status"))
        for node in nodes:
            if node.get('health'):
                node['health']['counters_since'] = since.get(node['origin'], 0)
    except sqlite3.OperationalError as error:
        _optional_schema(error)

    for node in nodes:
        health = node['health']
        if health is None:
            continue
        observed, started, recovered, event = radio_health.get(node['origin'], (None, None, None, None))
        health.update(radio_boots_observed=observed, radio_boots_since=started,
                      radio_link_recovered_at=recovered)
        if event:
            try:
                health['radio_recovery'] = json.loads(event)
            except (TypeError, ValueError):
                pass

    link = gateway_link_state()
    _delivery_state(nodes, now, link)

    # El reporte de aire conserva la actividad LoRa del gateway. El latido
    # del servicio distingue la radio desconectada del proceso detenido.
    gw_last = None
    try:
        with _conn() as c:
            row = c.execute(
                "SELECT MAX(t_recv) FROM node_airtime WHERE origin = ?",
                (GATEWAY_ID,)).fetchone()
        gw_last = row[0] if row else None
    except sqlite3.OperationalError as error:
        _optional_schema(error)
    gw_ago = round(now - gw_last, 1) if gw_last is not None else None
    with _conn() as c:
        try:
            bindings={r[0]:r for r in c.execute('SELECT origin,uid,boot,conflict FROM identity_bindings')}
        except sqlite3.OperationalError as error:
            _optional_schema(error)
            bindings={}
        for node in nodes:
            binding=bindings.get(node['origin'])
            node['device_uid']=binding[1] if binding else None
            node['identity_verified']=bool(binding and binding[2] and not binding[3])
            node['identity_blocked']=identity.blocked(c,node['origin'])
        root=bindings.get(255)
        identities=dict(bindings=[],sightings=[],incidents=[])
        try:
            identities['bindings']=[dict(origin=r[0],device_uid=r[1],boot_id=r[2],conflict=bool(r[3])) for r in bindings.values()]
            identities['sightings']=[dict(origin=r[0],device_uid=r[1],last_seen=r[2]) for r in c.execute('SELECT origin,uid,last_seen FROM identity_sightings')]
            identities['incidents']=[dict(kind=r[0],origin=r[1],detail=r[2]) for r in c.execute('SELECT kind,origin,detail FROM identity_incidents WHERE active=1')]
        except sqlite3.OperationalError as error:
            _optional_schema(error)
    metrics = None
    with _conn() as c:
        try:
            row = c.execute('SELECT ts,duty_pct,online_lora,online_nbiot,online_total FROM gateway_metrics ORDER BY id DESC LIMIT 1').fetchone()
            if row:
                metrics = dict(zip(('ts','duty_pct','online_lora','online_nbiot','online_total'),row))
        except sqlite3.OperationalError as error:
            _optional_schema(error)
    return {"gateway_metrics":metrics, "identity":identities,"deployment_id":root[1] if root else None,
            "gateway_name":os.environ.get('MODULINKR_GATEWAY_NAME', '').strip()[:80] or None,"nodes": nodes, "generated_at": now,
            "gateway_duty_1h": metrics["duty_pct"]/100 if metrics else duty.get(GATEWAY_ID),
            "gateway_online": None if gw_ago is None else gw_ago <= ONLINE_S,
            "gateway_ago_s": gw_ago,
            **link}


def _delivery_state(nodes: list[dict], now: float, link: dict) -> None:
    """Genera evidencia con plazos; la interfaz solo proyecta su caducidad."""
    with _conn() as c:
        deliveries = {r[0]: r[1:] for r in c.execute(
            "SELECT origin, captured_ts, recv_ts, via_publisher FROM nbiot_last")}
    by_id = {n["origin"]: n for n in nodes}
    service_until = link.get("service_until", 0)
    radio_until = service_until if link["lora_link"] is True else 0
    observer_until = service_until if link["mqtt_connected"] is True else 0
    publisher_windows = {}
    for origin, (_, _, publisher) in deliveries.items():
        n = by_id.get(origin)
        if n and n["sample_period_s"] is not None:
            publisher_windows.setdefault(publisher, []).append(n["datos_s"])

    for n in nodes:
        origin = n["origin"]
        n["role"] = "supernode" if any(n.get(k) is not None for k in (
            "nbiot_flags", "nbiot_csq", "mqtt_ago_s")) else "node"
        n["lora_until"] = min(n["last_seen"] + n["online_s"], radio_until) if n["last_seen"] else 0
        hb_at = n["nbiot_seen"] or 0
        pub_at = n["mqtt_seen"] or 0
        pub_window = min(publisher_windows.get(origin, [n["datos_s"]]))
        pub_until = pub_at + pub_window if pub_at else 0
        hb_until = hb_at + MODEM_STATUS_S if hb_at else 0
        flags = n["nbiot_flags"]
        n["modem_options"] = {}
        for field in ("nbiot", "mqtt"):
            options = []
            if hb_at and flags is not None:
                reg_unknown = bool(flags & 0x08)
                reg = bool(flags & 0x01)
                unknown = reg_unknown or (field == "mqtt" and bool(flags & 0x04))
                state = "unknown" if unknown else "up" if reg and (field == "nbiot" or flags & 0x02) else "down"
                options.append({"state": state, "at": hb_at,
                                "until": min(hb_until, radio_until), "source": "heartbeat"})
            # Un diagnóstico posterior no se borra al caducar: tampoco debe
            # reaparecer una publicación anterior como si lo contradijera.
            if pub_at and (not hb_at or pub_at > hb_at or (options and options[0]["state"] == "up")):
                options.append({"state": "up", "at": pub_at,
                                "until": min(pub_until, observer_until), "source": "publication"})
            options.sort(key=lambda o: o["at"], reverse=True)
            n["modem_options"][field] = options
        n["cellular_observable"] = observer_until > now
        n["observer_until"] = observer_until
        n["publication_until"] = min(pub_until, observer_until)
        # Un fallo explícito posterior invalida el camino, aunque la muestra
        # siga siendo reciente y se conserve para su consulta.
        n["cellular_blocked"] = bool(hb_at >= pub_at and flags is not None
            and not flags & 0x08 and (not flags & 0x01 or
                (not flags & 0x04 and not flags & 0x02)))
        d = deliveries.get(origin)
        n["via_publisher"] = d[2] if d else None
        n["delivery_ago_s"] = round(now - d[1], 1) if d else None
        n["capture_ago_s"] = round(now - d[0], 1) if d else None
        n["capture_at"] = d[0] if d else 0
        n["delivery_until"] = min(d[0] + n["datos_s"], d[1] + n["datos_s"], observer_until) if d and 0 < d[0] <= now else 0
        n["last_activity_at"] = max(n["last_seen"], pub_at, n["capture_at"])
        n["historical_transport"] = "lora"
        if d and d[1] > max(n["last_seen"], pub_at):
            n["historical_transport"] = "nbiot" if d[2] == origin else "relay"
        elif pub_at > n["last_seen"]:
            n["historical_transport"] = "nbiot"

    def lora_deadline(n):
        seen, deadline = set(), radio_until
        while n and n["origin"] not in seen:
            seen.add(n["origin"])
            deadline = min(deadline, n["lora_until"], n["parent_updated"] + ONLINE_S if n["parent_updated"] else 0)
            if n["parent_id"] == GATEWAY_ID:
                return deadline
            n = by_id.get(n["parent_id"])
        return 0

    try:
        with _conn() as c:
            observed = c.execute("SELECT origin,source,publisher,observed_at,path_json,captured_ts,seq FROM delivery_routes").fetchall()
    except sqlite3.OperationalError as error:
        _optional_schema(error)
        observed = []
    for n in nodes:
        n["observed_routes"] = []
    for origin, source, publisher, at, encoded, captured_ts, seq in observed:
        n = by_id.get(origin)
        if not n:
            continue
        try:
            path = json.loads(encoded)
        except (ValueError, TypeError):
            continue
        if not isinstance(path, list) or not path or path[0] != origin or path[-1] != publisher:
            continue
        until = min(at + (ONLINE_S if source == "lora" else n["datos_s"]), radio_until if source == "lora" else observer_until)
        if source == "nbiot" and by_id.get(publisher, {}).get("cellular_blocked"):
            until = 0
        n["observed_routes"].append({"source": source, "path": path, "at": at, "until": until, "captured_ts": captured_ts, "seq": seq})

    for n in nodes:
        # La conectividad conserva evidencia LoRa reciente aunque la última
        # medida use otra ruta. La topología mantiene el recorrido de esa medida.
        n["lora_route_until"] = max(lora_deadline(n), max(
            (r["until"] for r in n["observed_routes"] if r["source"] == "lora"), default=0))
        n["observed_routes"] = latest_sample_routes(n["observed_routes"])
        if n["observed_routes"]:
            n["route_options"] = [{"transport": "lora" if r["source"] == "lora" else ("nbiot" if r["path"][-1] == n["origin"] else "relay"),
                "publisher": r["path"][-1], "until": r["until"]} for r in n["observed_routes"]]
            last = max(n["observed_routes"], key=lambda r: r["at"])
            n["historical_transport"] = "lora" if last["source"] == "lora" else ("nbiot" if last["path"][-1] == n["origin"] else "relay")
            n["via_publisher"] = last["path"][-1] if last["source"] == "nbiot" else None
            continue
        routes = [{"transport": "lora", "until": max(lora_deadline(n), max((r["until"] for r in n["observed_routes"] if r["source"] == "lora"), default=0))}]
        publisher = by_id.get(n["via_publisher"])
        if publisher and not publisher["cellular_blocked"]:
            routes.append({"transport": "nbiot" if publisher is n else "relay", "publisher": publisher["origin"],
                           "until": min(n["delivery_until"], publisher["observer_until"])})
        if not n["cellular_blocked"] and n["role"] == "supernode":
            modem = n["modem_options"]["mqtt"]
            until = max((o["until"] for o in modem if o["state"] == "up"), default=0)
            routes.append({"transport": "nbiot", "until": until})
        n["route_options"] = routes
    for n in nodes:
        for r in n["observed_routes"]:
            for hop in r["path"][1:-1]:
                relay = by_id.get(hop)
                if not relay:
                    continue
                transport = "lora" if r["source"] == "lora" else "relay"
                relay["route_options"].append({"transport": transport, "until": r["until"], "publisher": r["path"][-1]})
                relay["traced_activity"] = True
                if transport == "relay" and not relay.get("via_publisher"):
                    relay["via_publisher"] = r["path"][-1]
                relay["last_activity_at"] = max(relay["last_activity_at"], r["at"])
    project_state({"nodes": nodes}, now)


def latest_sample_routes(routes):
    """Una entrega atrasada no sustituye el recorrido de una muestra nueva."""
    if not routes:
        return []
    best = routes[0]
    for r in routes[1:]:
        ts, previous = r.get("captured_ts", r["at"]), best.get("captured_ts", best["at"])
        delta = (r.get("seq", 0) - best.get("seq", 0)) % 65536
        if ts > previous or (ts == previous and 0 < delta < 32768):
            best = r
    return [r for r in routes if (r.get("captured_ts", r["at"]), r.get("seq", 0)) ==
            (best.get("captured_ts", best["at"]), best.get("seq", 0))]


def visible_routes(routes, now, connected=True):
    selected = latest_sample_routes(routes)
    active = [r for r in selected if connected and r["until"] > now]
    return active or ([max(selected, key=lambda r: r["at"])] if selected else [])


def project_state(state: dict, now: float) -> dict:
    """Selecciona evidencia vigente; no renueva ningún plazo por silencio."""
    for n in state["nodes"]:
        active = next((o for o in n["route_options"] if o["until"] > now), None)
        n["transport"] = active["transport"] if active else n["historical_transport"]
        n["delivery_online"] = active is not None
        if active and active.get("publisher") is not None:
            n["via_publisher"] = active["publisher"]
        n["lora_route_online"] = n.get("lora_route_until", 0) > now or any(o["transport"] == "lora" and o["until"] > now for o in n["route_options"])
        n["online"] = n["lora_until"] > now
        n["cellular_delivery_recent"] = any(o["transport"] != "lora" and o["until"] > now for o in n["route_options"])
        for field, options in n["modem_options"].items():
            option = next((o for o in options if o["until"] > now), None)
            n[field + "_state"] = option["state"] if option else "unknown"
        n["mqtt_recent"] = any(o["state"] == "up" and o["until"] > now and o["source"] == "publication"
                               for o in n["modem_options"]["mqtt"])
    relays = {hop for n in state["nodes"] for r in n.get("observed_routes", [])
              if r["source"] == "nbiot" and r["until"] > now for hop in r["path"][1:]}
    relays.update(n["via_publisher"] for n in state["nodes"] if n["delivery_online"] and n["transport"] == "relay")
    for n in state["nodes"]:
        n["relay_active"] = n["origin"] in relays
    return state


def topology(state: dict = None) -> dict:
    """Representa rutas observadas y entregas celulares sin inventar saltos."""
    state = network_state() if state is None else state
    nodes = state["nodes"]
    graph_nodes = [{"id": GATEWAY_ID, "label": "Gateway", "role": "gateway",
                    "online": state["service_online"] is True}]
    edges = {}
    now = state.get("generated_at", time.time())
    def add_edge(a, b, transport, online, relation, at=0):
        key = (a, b)
        edge = {"from": a, "to": b, "transport": transport, "online": online,
                "relation": relation, "observed_at": at}
        old = edges.get(key)
        if old is None or (online, at) > (old["online"], old["observed_at"]):
            edges[key] = edge
    for n in nodes:
        graph_nodes.append({"id": n["origin"], "label": n["name"] or f"nodo {n['origin']}",
            "role": n["role"], "online": n["delivery_online"],
            "cellular_observable": n["cellular_observable"],
            "mqtt_state": n["mqtt_state"], "nbiot_state": n["nbiot_state"],
            "lora_online": n["lora_route_online"], "transport": n["transport"],
            "via_publisher": n["via_publisher"], "rssi": n["rssi"], "hop": n["hop_count"]})
        for r in visible_routes(n.get("observed_routes", []), now, not state.get("observation_lost")):
            path = r["path"]
            online = not state.get("observation_lost", False) and r["until"] > now
            if not online and n["delivery_online"]:
                continue
            for a, b in zip(path, path[1:]):
                add_edge(a, b, "lora" if r["source"] == "lora" else "relay", online, "observed", r["at"])
            if r["source"] == "nbiot":
                add_edge(path[-1], "cellular", "nbiot", online, "observed", r["at"])
        if not n.get("observed_routes") and not n.get("traced_activity"):
            if n["transport"] == "relay":
                add_edge(n["origin"], n["via_publisher"], "relay", n["delivery_online"], "delivery")
            elif n["parent_id"] not in (None, 0, n["origin"]):
                add_edge(n["origin"], n["parent_id"], "lora", False, "declared")
        if not n.get("observed_routes") and not n.get("traced_activity") and n["transport"] in ("relay", "nbiot"):
            publisher = n["via_publisher"] if n["transport"] == "relay" else n["origin"]
            add_edge(publisher, "cellular", "nbiot", n["delivery_online"], "publication")
    known = {n["id"] for n in graph_nodes}
    for edge in edges.values():
        for origin in (edge["from"], edge["to"]):
            if origin not in known:
                graph_nodes.append({"id": origin, "label": "Red celular" if origin == "cellular" else f"nodo {origin}",
                    "role": "cellular" if origin == "cellular" else "node", "online": edge["online"]})
                known.add(origin)
    active_ids = {origin for e in edges.values() if e["online"] for origin in (e["from"], e["to"])}
    for n in graph_nodes:
        if n["id"] in active_ids:
            n["online"] = True
    return {"nodes": graph_nodes, "edges": list(edges.values())}


# Estados Modbus del nibble bajo del byte st (frame-format.md §3.1). El 0
# (ok) no aparece: solo se decodifican fallos.
MODBUS_STATUS = {
    0x1: "timeout",
    0x2: "crc_error",
    0x3: "exception",
    0x4: "invalid_response",
    0x5: "short_response",
    0x6: "not_initialized",
    0x7: "invalid_value",
}


def _reads_row(data) -> tuple[list, list]:
    """(valores, estados) de una fila reads_json. v3.2: puede ser la lista
    plana de siempre (todo ok, estados vacíos) o el objeto {"v": [...],
    "st": [...]} cuando hubo estados Modbus distintos de ok; una lectura
    fallida es null."""
    if isinstance(data, dict):
        return data.get("v", []), data.get("st") or []
    return data, []


def _catalog_reads() -> dict:
    """Definiciones de reads por nodo (id y unidad, en orden de posición),
    para etiquetar los valores planos de reads_json."""
    with _conn() as c:
        rows = c.execute(
            "SELECT origin_id, catalog_json FROM node_catalog").fetchall()
    return {r[0]: json.loads(r[1]).get("reads", []) for r in rows}


def _channels_simple(vals: list, sts: list, defs: list) -> list:
    """Canales etiquetados a partir de valores y estados, sin rescate del
    último valor bueno (para el dato NB-IoT, que ya es el más fresco que hay).
    Mismo formato que produce last_values para las tarjetas."""
    channels = []
    for i, v in enumerate(vals):
        d = defs[i] if i < len(defs) else {}
        ch = {"read_id": d.get("id") or f"canal {i}",
              "unit": d.get("unit"), "value": v, "serie": []}
        b = sts[i] if i < len(sts) else 0
        if b:
            ch["st_code"] = b & 0x0F
            ch["st_name"] = MODBUS_STATUS.get(b & 0x0F, "error")
            ch["st_exc"]  = (b >> 4) & 0x0F
        channels.append(ch)
    return channels


def _sample_definitions(current):
    @cache
    def inactive(uid):
        with _conn() as c:
            return identity.inactive_device(c, uid)

    # La identidad y el catálogo se consultan una vez por lectura del resumen.
    @cache
    def binding_for(origin):
        with _conn() as c:
            return c.execute('SELECT uid, boot FROM identity_bindings WHERE origin=?', (origin,)).fetchone()

    @cache
    def reads_for(uid, tag):
        with _conn() as c:
            row = c.execute('SELECT catalog_json FROM identity_catalogs WHERE uid=? AND tag=?', (uid, tag)).fetchone()
        return json.loads(row[0]).get('reads', []) if row else []

    def resolve(origin, payload):
        tag = payload.get('catalog_tag') if isinstance(payload, dict) else None
        if not tag:
            try:
                binding = binding_for(origin)
                if binding and binding[1]:
                    return [], 'unverified'
            except sqlite3.OperationalError as error:
                _optional_schema(error)
            return current.get(origin, []), None
        binding = binding_for(origin)
        uid = payload.get('device_uid')
        if uid and inactive(uid):
            return [], 'unverified'
        if binding and binding[0] != uid:
            return [], 'unverified'
        return reads_for(uid, tag), tag

    return resolve


def last_values(window_s: float = 3600.0, include_cloud: bool = True, *,
                include_series: bool = True) -> dict:
    """Últimos valores por nodo para las tarjetas de /api/red/ultimos.

    Fuente: filas del buffer con reads_json (telemetría ya parseada por el
    gateway). Por nodo se devuelve la última muestra (aunque quede fuera
    de la ventana) y, si se solicita, la serie por hora de recepción.
    """
    now = time.time()
    sample_definition = _sample_definitions(_catalog_reads())
    with _conn() as c:
        # El índice por origen y captura permite saltar al siguiente origen
        # y buscar su última muestra sin ordenar todo el historial.
        last_rows = c.execute(
            BUFFER_ORIGINS + """
               SELECT b.origin_id, b.device_uid, b.reads_json, b.ts
               FROM origins o LEFT JOIN identity_bindings i ON i.origin = o.origin
               JOIN buffer b ON b.rowid = (
                   SELECT rowid FROM buffer
                   WHERE origin_id = o.origin AND reads_json IS NOT NULL AND ts > 0 AND ts <= ?
                     AND (i.uid IS NULL OR device_uid = i.uid OR (i.boot = 0 AND device_uid = ''))
                   ORDER BY ts DESC, boot_id DESC, t_recv DESC, seq DESC LIMIT 1
               ) ORDER BY o.origin""", (now,)).fetchall()
        # El índice de entrega empieza por el estado de publicación. La ventana
        # incluye las dos colas y sigue la recepción incluso en entregas tardías.
        win_rows = c.execute(
            """SELECT origin_id, t_recv, reads_json FROM buffer
               WHERE published IN (0, 1) AND t_recv >= ? AND reads_json IS NOT NULL
                 AND ts > 0 AND ts <= ?
               ORDER BY origin_id, t_recv, ts DESC, rowid""",
            (now - window_s, now)).fetchall() if include_series else ()

    nodes: dict[int, dict] = {}
    for origin, uid, rj, captured_ts in last_rows:
        payload = json.loads(rj)
        vals, sts = _reads_row(payload)
        defs, tag = sample_definition(origin, payload)
        if tag=='unverified': continue
        channels = []
        pending_nodes = []  # posiciones falladas: buscarles el último valor bueno
        for i, v in enumerate(vals):
            d = defs[i] if i < len(defs) else {}
            ch = {"read_id": d.get("id") or f"canal {i}",
                  "unit": d.get("unit"),
                  "value": v,
                  "serie": []}
            # v3.2: estado Modbus de la última muestra, solo si no es ok.
            b = sts[i] if i < len(sts) else 0
            if b:
                ch["st_code"] = b & 0x0F
                ch["st_name"] = MODBUS_STATUS.get(b & 0x0F, "error")
                ch["st_exc"]  = (b >> 4) & 0x0F
            if v is None:
                pending_nodes.append(i)
            channels.append(ch)

        # Se deja de leer el historial al recuperar el último valor válido de cada canal.
        if pending_nodes:
            with _conn() as c:
                prev = c.execute(
                    """SELECT ts, reads_json FROM buffer
                       WHERE origin_id = ? AND device_uid = ? AND reads_json IS NOT NULL
                         AND ts > 0 AND ts <= ?
                       ORDER BY ts DESC, boot_id DESC, t_recv DESC, seq DESC LIMIT 1000""",
                    (origin, uid, captured_ts))
                for tp, rjp in prev:
                    if not pending_nodes:
                        break
                    previous = json.loads(rjp)
                    previous_tag = previous.get("catalog_tag") if isinstance(previous, dict) else None
                    if previous_tag != tag:
                        continue
                    vp = _reads_row(previous)[0]
                    for i in list(pending_nodes):
                        if i < len(vp) and vp[i] is not None:
                            channels[i]["value"] = vp[i]
                            channels[i]["value_ago_s"] = round(now - tp, 1)
                            pending_nodes.remove(i)

        # Sensor caído más que la retención del buffer: todas las filas
        # locales son null y el valor bueno solo existe en el histórico
        # cloud. dataapi lo sirve con cache TTL (5 min) para que el sondeo
        # de 5 s no toque la VM cada vez; sin Internet devuelve vacío y el
        # canal queda con el motivo en texto.
        if pending_nodes and include_cloud and tag is None:
            try:
                from dataapi import last_good_cloud
                cloud = last_good_cloud(origin)
            except Exception:                        # noqa: BLE001
                cloud = {}
            for i in list(pending_nodes):
                got = cloud.get(channels[i]["read_id"])
                if got:
                    channels[i]["value"] = got[1]
                    channels[i]["value_ago_s"] = round(now - got[0], 1)
                    pending_nodes.remove(i)

        nodes[origin] = {"origin": origin,"catalog_tag":tag, "t_last": captured_ts,
                         "captured_ts": captured_ts,
                         "ago_s": round(now - captured_ts, 1), "channels": channels}

    for origin, t, rj in win_rows:
        node = nodes.get(origin)
        if node is None:
            continue
        payload = json.loads(rj)
        _, tag = sample_definition(origin, payload)
        if tag != node.get("catalog_tag"):
            continue
        for i, v in enumerate(_reads_row(payload)[0]):
            if i < len(node["channels"]):
                node["channels"][i]["serie"].append([round(t, 1), v])

    # La captura permite comparar ambas vías sin que una entrega tardía
    # reemplace una medida más reciente ni rejuvenezca datos almacenados.
    with _conn() as c:
        nb_rows = c.execute(
            "SELECT origin, captured_ts, recv_ts, reads_json, via_publisher FROM nbiot_last"
        ).fetchall()
    for origin, cap_ts, recv_ts, rj, publisher in nb_rows:
        if rj is None or not 0 < cap_ts <= now:
            continue  # sin dato NB-IoT, o también vencido
        lora = nodes.get(origin)
        if lora is not None and lora["captured_ts"] >= cap_ts:
            continue
        payload = json.loads(rj)
        vals, sts = _reads_row(payload)
        defs, tag = sample_definition(origin, payload)
        if tag=='unverified': continue
        nodes[origin] = {"origin": origin, "t_last": cap_ts,
                         "ago_s": round(now - cap_ts, 1), "via_nbiot": True,
                         "via_publisher": publisher, "captured_ts": cap_ts,
                         "catalog_tag":tag,
              "channels": _channels_simple(vals, sts, defs)}

    return {"window_s": window_s if include_series else 0, "nodes": list(nodes.values())}


def catalogs() -> list[dict]:
    """Catálogo anunciado por nodo (para el selector del módulo de datos
    y como ficha en la vista de red)."""
    with _conn() as c:
        rows = c.execute(
            """SELECT origin_id, node_name, fw_version, catalog_json
               FROM node_catalog ORDER BY origin_id""").fetchall()
    out = []
    for r in rows:
        cat = json.loads(r[3])
        out.append({"origin": r[0], "name": r[1], "fw_version": r[2],
                    "reads": cat.get("reads", []),
                    "writes": cat.get("writes", []),
                    "schemas": cat.get("schemas", ""),
                    "write_capable": cat.get("write_capable", False)})
    return out
