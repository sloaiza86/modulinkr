#!/usr/bin/env python3
"""ModuLinkr, servicio del gateway (lado Pi).

El servicio se comunica con el módulo de radio LoRa por USB
según el enlace de frame-format.md §11:

  - Radio a Pi: líneas "[rx] #N len=L rssi=X snr=Y hex=..." con cada trama
    LoRa recibida del aire.
  - Pi a la radio: líneas "TX <id> <hex>" con cada trama que el Pi quiere emitir.

Responsabilidades del servicio:

  1. Validar las tramas de los nodos con protocol.parse_frame y comprobar
     a qué salto y destino se dirigen.
  2. Confirmar con ACK OK las muestras de TELEMETRY bajo custodia local.
     El acuse acredita que el Gateway tiene la muestra. HEARTBEAT actualiza
     el diagnóstico del nodo sin solicitar un acuse.
  3. Emitir el BEACON raíz del árbol de rutas con la hora del Gateway.
     Mientras el reloj esté sin sincronizar o la fecha sea anterior a 2025,
     se emite epoch=0 para que los nodos ignoren la hora.
  4. Llevar el contador de seq descendente del gateway (compartido por ACK,
     BEACON y WELCOME).
  5. Reensamblar los fragmentos de NODE_REGISTER y comprobar la identidad
     antes de guardar el catálogo. WELCOME comunica el resultado del
     registro y la hora del Gateway (frame-format.md §5).

Config por variables de entorno (con valores por defecto), sin tocar
código:
  MODULINKR_PORT        (default /dev/ttyUSB0)
  MODULINKR_BAUD        (default 115200)
  MODULINKR_NETWORK_ID  (default 1)     debe coincidir con los nodos
  MODULINKR_MAX_TTL     (default 4)
  MODULINKR_BEACON_S    (default 30)
  MODULINKR_DB          (default /home/practica/modulinkr_buffer.db)
  MODULINKR_BUFFER_HOURS  (objetivo de custodia, 24 horas por defecto)
  MODULINKR_BUFFER_MAX    (límite fijo opcional en lugar del cálculo automático)
  MODULINKR_STATS_S     (default 60)      periodo del reporte STATS
  MODULINKR_HEARTBEAT_S (default 3)       periodo del latido de estado (visor)
  MODULINKR_OLED_S      (default 5)       periodo del empuje de estado a la
                                          pantalla OLED del módulo de radio LoRa
  MODULINKR_WEB_SETTINGS                 ruta del JSON de preferencias de
                                          instalación, compartida con el visor
  MODULINKR_NETWORK_NAME (sin default)    nombre de la red ModuLinkr que
                                          muestra la pantalla; vacío usa
                                          "net <network_id>"
  MODULINKR_ACK_WINDOW_S (default 1.0)    ventana de supresión de ACK dup
  MODULINKR_SEC_ENABLED (default 0)       seguridad v2.2 (frame-format §14)
  MODULINKR_SEC_KEY     (sin default)     clave de red, 32 caracteres hex;
                                          obligatoria con SEC_ENABLED=1 y
                                          DEBE coincidir con security.key
                                          del config de todos los nodos.
                                          Requiere `pip install cryptography`
                                          en el venv del servicio.

Pensado para correr bajo systemd con reinicio automático: como el beacon
depende de este proceso, un cuelgue derriba el árbol de rutas hasta que
systemd lo relanza.
"""

from __future__ import annotations

import node_maintenance
import node_commands
import raw_commands
import mesh_config
import gateway_metrics
import maintenance
import radio_rx_parser
import wifi_recovery_client
import setup_state
import setup_radio
import operational_events
import backup_radio_profile
import gateway_recovery_exchange
from gateway_recovery_link import RadioRecovery, Transmission as GatewayRecoveryTransmission
from update_catalog import UpdateError, check_node_requirements
import sqlite3
import collections
from collections.abc import Callable
from dataclasses import dataclass, field, replace
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import re
import secrets
import network_profile
import subprocess
import sys
import time

import serial

import protocol
from buffer import GatewayBuffer
from sqlite_contention import DatabaseTurns, TransactionRecoveryError, is_busy, rollback_owned, transaction
from mqtt_publisher import MqttPublisher
from identity import WireIdentity, operations_blocked as identity_blocked, incident as identity_incident, quarantine as identity_quarantine
from identity import pending_address_change
import identity as node_identity
import node_replacement_radio
from replacement_radio_exchange import FRAME_NODE_REPLACEMENT


LOG = logging.getLogger("modulinkr.gateway")
_SCHEDULED_CAMPAIGNS_SQL = "SELECT campaign_id FROM firmware_campaigns WHERE state='scheduled'"

# Umbral de plausibilidad del reloj de sistema: por debajo de esto (1-ene-2025)
# se asume que el Pi arrancó sin NTP y se emite epoch=0 (los nodos lo ignoran).
MIN_VALID_EPOCH = 1735689600


# ----- Reloj de sistema: sincronizado, no solo plausible -----
#
# La plausibilidad no basta y costó una red caída el 1-ago-2026. El Pi no lleva
# reloj de batería: al arrancar restaura la hora del último apagado, que son
# horas atrás pero perfectamente posteriores a 2025. Con solo el umbral, el
# gateway repartió esa hora falsa en su primer beacon, un nodo la adoptó, y
# veinte segundos después el NTP corrigió el Pi doce horas de golpe. A partir
# de ahí toda trama del gateway llegaba al nodo con un sello de tiempo doce
# horas por delante y el nodo la descartaba por rancia, incluido el beacon, que
# era lo único capaz de corregirle la hora. El nodo quedó encerrado hasta que
# se reinició a mano, y la telemetría de ese rato se publicó fechada doce horas
# antes.
#
# La pregunta correcta no es si la hora es creíble, sino si alguien la está
# disciplinando. Eso lo responde el kernel: adjtimex(2) con modes=0 devuelve
# TIME_ERROR mientras el bit STA_UNSYNC esté puesto, que es exactamente lo que
# lee `timedatectl` en su línea "System clock synchronized". Vale igual con
# systemd-timesyncd que con chrony, y no depende de ficheros de estado.
#
# Sin sincronizar se emite epoch=0 y el sec_ts cae al salt de sesión, que los
# nodos ya eximen de la comprobación de frescura (§14.4): el mecanismo estaba,
# solo no se estaba activando en este caso.

_TIME_ERROR = 5      # sys/timex.h: el reloj no está sincronizado
_libc = None


def _clock_synced() -> bool:
    """True si el kernel considera el reloj disciplinado por NTP.

    Ante cualquier problema para preguntárselo se responde False: emitir
    epoch=0 de más solo retrasa la hora de los nodos unos segundos, mientras
    que repartir una hora falsa de menos deja la red encerrada.
    """
    global _libc
    try:
        if _libc is None:
            import ctypes
            import ctypes.util
            _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6",
                                use_errno=True)
        # struct timex a ceros: modes=0 hace la llamada de solo lectura, que no
        # exige privilegios. El buffer va holgado a propósito, porque el tamaño
        # de la estructura cambia entre arquitecturas y el kernel solo escribe
        # los bytes que le corresponden.
        import ctypes
        buf = ctypes.create_string_buffer(512)
        rc = _libc.adjtimex(buf)
        return rc >= 0 and rc != _TIME_ERROR
    except Exception:
        return False

REGISTER_CATALOG_BYTES = 2048
REGISTER_FRAGMENT_BYTES = protocol.IDENTITY_MAX_PAYLOAD - 2
REGISTER_MAX_FRAGMENTS = (REGISTER_CATALOG_BYTES + REGISTER_FRAGMENT_BYTES - 1) // REGISTER_FRAGMENT_BYTES
# Se acota la memoria por origen sin mezclar rondas simultáneas.
REGISTER_PENDING_ROUNDS_PER_ORIGIN = 4
REGISTER_BACKOFF_S = 60.5  # Espera máxima de la ronda del Atom, incluido el jitter.
REGISTER_CAD_RETRIES = 3  # Reintentos locales de PSEND tras BUSY en el Atom.


@dataclass
class CatalogRegistration:
    total: int
    deadline: float
    idle_deadline: float
    fragments: dict[int, bytes] = field(default_factory=dict)
    size: int = 0


@dataclass
class CompletedRegistration:
    identity: tuple[str, int, str]
    fragments: tuple[bytes, ...]
    expires: float
    retry_after: float

# ----- Envío de configuración por LoRa (frame-format.md §17) -----
# Tamaño de fragmento con margen para el sobre de seguridad: el payload útil
# con seguridad activa son 184 B y la cabecera del CONFIG_PUSH ocupa 8.
CFG_FRAG_BYTES = 176
# Espera antes de dar por perdidos los fragmentos sin confirmar y reenviarlos.
#
# Se dimensiona sobre el ritmo real de envío: con ráfaga, una ronda entera de
# fragmentos sale en una o dos ventanas, así que esperar diez segundos por los
# ACK que falten solo alarga la transferencia. Cuatro segundos cubren de sobra
# el ACK medido en banco (unos 220 ms) más el ciclo del nodo.
CFG_ACK_WAIT_S = 4.0
# Tope de fragmentos seguidos dentro de una misma ventana de silencio.
#
# Es un techo, no la cifra que se usa: cuántos caben de verdad se calcula en
# cada transferencia a partir del tiempo de aire. El techo existe porque el
# límite real no es el aire sino lo que tarde el nodo en procesar cada
# fragmento. Subirlo exige medirlo en banco antes.
CFG_BURST_MAX = 4
# Suelo de la guarda entre fragmentos de una misma ráfaga.
#
# La guarda no es un margen de cortesía: es el hueco en el que el nodo confirma.
# El nodo emite un CONFIG_ACK por cada fragmento y no puede recibir mientras
# transmite, así que si el siguiente fragmento sale antes de que esa
# confirmación termine, se pierde. Por eso la guarda se deriva del tiempo de
# aire del propio CONFIG_ACK (al doble) y no de una constante: a SF7 son 57 ms,
# pero a SF12 son 1483 y cualquier número fijo se quedaría corto.
#
# Este suelo cubre también la granularidad del bucle principal. El plazo
# de lectura serie limita la espera sin datos y la guarda conserva su
# margen para el ACK y el cambio de sentido de la radio.
CFG_BURST_GUARD_MIN_S = 0.15
# Margen sobre el reenvío de un relay, cuando el nodo no es vecino directo.
#
# El hueco entre dos tramas tiene que cubrir lo que el relay tarda en oír una y
# en volver a emitirla, que son dos tiempos de aire; esto es lo que se suma por
# el procesado intermedio. Ver _ritmo_hacia.
CFG_RELAY_GUARD_S = 0.05
# Ancho de la ventana de escucha del nodo, contado desde que se le oye y ya
# descontada la espera de CFG_QUIET_DELAY_S. Conservador frente al intervalo de
# envío por defecto (5 s): si el despliegue lo bajara, un fragmento tardío
# caería sobre la siguiente emisión del nodo y se perdería, cosa que el mapa del
# CONFIG_ACK detecta y la ronda siguiente repara.
CFG_WINDOW_S = 2.5
# Rondas de reenvío antes de abandonar. Cada ronda reenvía solo lo que el
# mapa del CONFIG_ACK marca como ausente, así que convergen rápido.
CFG_MAX_ROUNDS = 3

# Margen sobre el tiempo que una operación necesita en el mejor de los casos.
#
# Toda operación nace con fecha de caducidad, porque los topes por intentos no
# bastan: una operación que no llega a intentar nada tampoco llega a agotarlos,
# y se queda viva ocupando su canal. Pero el plazo NO es una constante, se
# deriva de lo que esa operación tarda de verdad (ver _operation_timeout_s).
#
# Una lectura de configuración a un nodo de clase C son cinco peticiones
# separadas 20 s, o sea menos de dos minutos. Darle quince, como si fuera una
# imagen de medio mega, no es prudencia: es no haber hecho la cuenta.
OPERATION_TIMEOUT_MULTIPLIER = 2.0

# Suelo, para que un cálculo pequeño no deje un plazo ridículo.
MIN_OPERATION_TIMEOUT_S = 60.0

# Cuánto se espera la respuesta a un sondeo (§22). La ida y vuelta son unos
# 50 ms a SF7 y 250 kHz; el resto es margen para un relay por medio y para que
# el nodo termine lo que estuviera haciendo.
PROBE_TIMEOUT_S = 6.0

# Plazo para que el nodo mande el resultado de aplicar una configuración. Con
# escritura aplazada el nodo puede tardar lo que diga apply_at, así que el
# plazo es generoso; lo que no puede es no vencer nunca.
CONFIG_RESULT_TIMEOUT_S = 900.0
# Espera tras oír una trama del nodo antes de mandarle un fragmento.
#
# Enviar a ciegas hacía que los fragmentos cayeran encima del ciclo de envío
# del nodo, que no puede recibir mientras transmite ni durante la vuelta a
# escucha. Y como el espaciado por ciclo de trabajo (3,7 s) y el ciclo del
# nodo (5 s) baten entre sí, la colisión no era un accidente aislado sino
# periódica: en banco el mismo fragmento se perdió tres veces seguidas
# mientras los demás pasaban a la primera (31-jul-2026).
#
# Oír una trama del nodo es la señal de que acaba de terminar su ciclo. Este
# margen cubre además la trama de depuración Modbus que sale detrás.
CFG_QUIET_DELAY_S = 1.5
# Lectura del config de un nodo (spec §17.6). El nodo sube sus fragmentos a su
# propio ritmo. Se vuelve a pedir lo que falta tras una pausa sin fragmentos nuevos.
CFG_GET_RETRY_S  = 20.0
CFG_GET_MAX_TRIES = 5

# ----- Difusión de firmware (spec §20) -----
#
# El margen del anuncio sigue el mismo criterio que el de la ventana de
# silencio: tiene que recorrer la malla entera antes de que empiece a salir
# imagen, porque un nodo que se pierda el anuncio no participa en la pasada.
BCAST_OFFER_LEAD_S  = 30.0
BCAST_OFFER_EVERY_S = 5.0

# La separación reserva recepción para una subida con inicio asíncrono y su
# ACK, con al menos tanto tiempo de escucha como de emisión de firmware.
BCAST_GAP_UPLINK_BYTES = protocol.IDENTITY_OVERHEAD + 40   # telemetría típica
BCAST_GAP_MARGIN_SYM   = 8                            # CAD + decisión

# Separación solicitada para banco, en segundos. Se respeta siempre el
# mínimo de recepción calculado aunque se solicite un valor menor.
FORCED_BROADCAST_GAP_S = float(os.environ.get("MODULINKR_BCAST_GAP_S", "0"))

# Espera por el mapa de un nodo. Son dos tramas con su hueco, más el camino de
# vuelta si va por un relay.
BCAST_POLL_WAIT_S = 30.0

# Plazo para que el nodo dé su veredicto tras la orden de instalar. La ventana
# de prueba del nodo son cuatro minutos, así que a los diez está decidido de
# una manera o de otra, y lo que quede en `installing` es un aviso perdido.
BROADCAST_INSTALL_RESULT_TIMEOUT_S = 600.0

# A quién se le pregunta: los nodos oídos en la última media hora. Preguntar a
# uno que lleva días sin aparecer solo gasta el plazo de espera.
BCAST_NODE_SEEN_S = 1800.0

# Tope de pasadas. Si quedan huecos, se informa de los nodos que necesitan
# una nueva entrega dirigida con el transporte de §20.
BCAST_MAX_PASSES = 6

# Ofertas sin respuesta antes de abandonar, solo cuando va dirigida a un nodo.
# En difusión no se espera respuesta de nadie, así que no aplica.
BCAST_OFFER_MAX_TRIES = 6

# Rondas de preguntas antes de dar por perdida una entrega.
#
# Preguntar una sola vez y rendirse convierte una trama perdida en una entrega
# fallida, y con la imagen ya emitida entera eso es tirar horas de aire por un
# mapa que no llegó. Tres rondas cuestan segundos.
BROADCAST_POLL_ROUNDS = 3

# Hueco que se deja tras cada beacon antes de seguir emitiendo a granel.
#
# Los nodos repiten el beacon para extender la malla, y repetirlo es
# transmitir, y transmitir es no oír. Medido el 1-ago-2026: cada racha de
# huecos de la subida empezaba entre 0,76 y 0,92 s después de un beacon, sin
# una sola excepción, y en medio estaba siempre el eco del nodo. Un fragmento
# perdido por beacon, uno cada treinta segundos, y con él los seis o siete que
# el emisor manda de más antes de enterarse.
#
# El gateway sabe exactamente cuándo emite un beacon, así que le basta con
# apartarse. Medio segundo cada treinta es un 1,7 % del tiempo y evita
# alrededor de un 10 % de reenvíos.
BEACON_ECHO_HOLE_S = 0.6
# Margen de aire que la subida de firmware NO puede tocar, en porcentaje del
# presupuesto del gateway.
#
# Es lo que separa "el firmware convive con la red" de "el firmware la asfixia".
# La telemetría, los ACK y los beacons no piden permiso al presupuesto porque no
# pueden esperar; el firmware sí, y se para dejando este colchón para ellos. Con
# el 8 % de techo y un tercio reservado quedan unos 190 s de aire por hora para
# la imagen, que sobre 15,7 minutos de aire total son unas cinco horas.
FW_RESERVE_PCT = 0.33
# ----- Ventana de silencio (frame-format.md §19) -----
# Margen entre programar la ventana y su comienzo. Da tiempo a que el anuncio
# recorra la malla, incluidos los nodos a más de un salto, antes de que a nadie
# le toque callarse: si callaran los cercanos y los lejanos no, se tendría la
# mitad del coste sin la mitad del beneficio.
QUIET_LEAD_S = 20.0
# Cada cuánto se repite el anuncio durante ese margen. No hay confirmación, así
# que la única defensa contra un anuncio perdido es repetirlo; una trama de
# 24 B cada pocos segundos es barata.
QUIET_ANNOUNCE_S = 4.0
# Tope de una ventana. El mismo criterio que el nodo aplica por su cuenta: ni
# un error ni un gateway confundido pueden dejar la red muda mucho rato.
QUIET_MAX_S = 900
# Muestras que la outbox del nodo puede retener sin pisar ninguna, dejando el
# margen con el que el propio nodo rompe el silencio (32 de capacidad menos 4
# de colchón). Multiplicado por el intervalo de muestreo da lo que la red
# aguanta callada.
QUIET_USABLE_OUTBOX_SLOTS = 28
# Intervalo que se supone cuando no hay historia con la que medirlo. Es el del
# banco, el más rápido plausible: equivocarse por corto solo cuesta repetir la
# ventana, mientras que equivocarse por largo tira medidas.
DEFAULT_QUIET_TELEMETRY_INTERVAL_S = 5.0

# Plazo de lectura sin bytes disponibles en el USB del módulo de radio LoRa.
SERIAL_IDLE_TIMEOUT_S = 0.05
RADIO_POLL_INTERVAL_S = 0.1
RADIO_CHECKPOINT_INTERVAL_S = 0.5
RADIO_BACKLOG_CHECKPOINT_INTERVAL_S = 5.0

# Frontera entre tráfico de control y tráfico a granel, en bytes. Un fragmento
# de difusión son 231 B; el beacon, el ACK y el WELCOME no llegan a 100.
TX_CONTROL_MAX_B = 100

# Guarda tras el aire de cada trama, antes de dejar salir la siguiente. Cubre
# lo que el receptor del nodo tarda en volver a escuchar después de recibir:
# una trama que salga pegada a la anterior cae dentro de ese instante y se
# pierde entera, que es lo que le pasaba a todos los beacons emitidos durante
# una difusión.
TX_RECEIVE_GUARD_S = 0.06
RADIO_COMPLETION_GRACE_S = 0.25
RADIO_REPLY_TTL_S = 12.0
RADIO_REPLY_LIMIT = 64
RADIO_PROFILE_REPLY_S = 2.0
SERIAL_STARTUP_CONFIG = Path("/etc/modulinkr/serial_startup.json")
SERIAL_STARTUP_DEFAULT_S = 5
SERIAL_STARTUP_MAX_S = 20
RADIO_CDC_WAIT_S = 3
STARTUP_REPLY_RE = re.compile(
    rf"\[startup\] id={radio_rx_parser.OPERATION_ID} status={radio_rx_parser.RESULT_CODE} delay_s=([0-9]{{1,2}})")


def load_serial_startup_delay():
    try:
        with SERIAL_STARTUP_CONFIG.open(encoding="utf-8") as stream:
            config = json.load(stream)
        delay = config.get("serial_startup_delay_s") if isinstance(config, dict) else None
        if type(delay) is int and 0 <= delay <= SERIAL_STARTUP_MAX_S:
            return delay
        reason = "invalid_delay"
    except FileNotFoundError:
        return SERIAL_STARTUP_DEFAULT_S
    except (OSError, ValueError, RecursionError) as error:
        reason = type(error).__name__
    LOG.warning("event=radio.startup_config_invalid reason=%s default_s=%d", reason, SERIAL_STARTUP_DEFAULT_S)
    return SERIAL_STARTUP_DEFAULT_S


@dataclass
class SerialStartup:
    first_profile: bool = True
    operation_id: str | None = None
    delay_s: int = SERIAL_STARTUP_DEFAULT_S
    deadline: float | None = None
    replied: bool = False

    def send_once(self, port):
        if self.operation_id is not None:
            return
        self.delay_s = load_serial_startup_delay()
        self.operation_id = secrets.token_hex(8)
        line = f"STARTUP {self.operation_id} {self.delay_s}\n".encode("ascii")
        if port.write(line) != len(line):
            raise OSError("short_radio_startup_write")
        self.deadline = time.monotonic() + RADIO_REPLY_TTL_S

    def expire(self, now):
        if self.deadline is not None and now >= self.deadline:
            self.deadline = None
            LOG.warning("event=radio.startup_delay_timeout operation_id=%s delay_s=%d",
                        self.operation_id, self.delay_s)

    def confirm(self, operation_id, status, actual):
        if self.replied or operation_id != self.operation_id:
            return
        if not -32768 <= status <= 32767 or not 0 <= actual <= SERIAL_STARTUP_MAX_S:
            return
        self.deadline = None
        self.replied = True
        if status == 0 and actual == self.delay_s:
            LOG.info("event=radio.startup_delay_confirmed operation_id=%s delay_s=%d", operation_id, actual)
        else:
            LOG.warning("event=radio.startup_delay_unconfirmed operation_id=%s status=%d requested_s=%d delay_s=%d",
                        operation_id, status, self.delay_s, actual)


@dataclass
class RadioTx:
    operation_id: str
    length: int
    earliest: float
    sent: Callable[[], None] | None


@dataclass
class RadioReply:
    frame: bytes
    uid: str | None
    expires: float
    confirmed: dict | None
    sent: Callable[[], None] | None


class DutyBudget:
    """Aire consumido por el gateway en una ventana deslizante de una hora.

    La norma (EN 300 220-1) limita el porcentaje de tiempo que un transmisor
    ocupa el aire medido sobre una hora, no la separación entre dos tramas
    consecutivas. Frenar tras cada trama respeta el límite en todo instante,
    pero desperdicia el presupuesto acumulado: la transferencia medida en banco
    el 31-jul-2026 gastó 1,9 s de los 360 disponibles y tardó 28 en entregar
    cinco fragmentos.

    Esta clase lleva la cuenta real. Cada transmisión se anota con su tiempo de
    aire y caduca sola al salir de la ventana.

    El techo por defecto es del 8 % y no del 10 % normativo. Los dos puntos de
    margen quedan para lo que no puede esperar (beacon, ACK y WELCOME), que
    consulta el presupuesto pero nunca se frena por él: el que cede es siempre
    el tráfico a granel.
    """

    def __init__(self, limit_pct: float = 8.0, window_s: float = 3600.0):
        self.window_s = window_s
        self.limit_ms = window_s * 1000.0 * limit_pct / 100.0
        self._ev: collections.deque = collections.deque()   # (t, toa_ms)
        self._used_ms = 0.0

    def _prune(self, now: float) -> None:
        while self._ev and now - self._ev[0][0] > self.window_s:
            self._used_ms -= self._ev.popleft()[1]
        if self._used_ms < 0.0:          # deriva por coma flotante
            self._used_ms = 0.0

    def add(self, now: float, toa_ms: float) -> None:
        self._prune(now)
        self._ev.append((now, toa_ms))
        self._used_ms += toa_ms

    def used_ms(self, now: float) -> float:
        self._prune(now)
        return self._used_ms

    def used_pct(self, now: float) -> float:
        return 100.0 * self.used_ms(now) / (self.window_s * 1000.0)

    def fits(self, now: float, toa_ms: float, headroom_ms: float = 0.0) -> bool:
        """Si cabe una trama más dejando `headroom_ms` sin tocar.

        El margen reservado es lo que permite que un consumidor de baja
        prioridad (el firmware por LoRa, cuando exista) se pare antes de
        agotar el presupuesto y deje aire a la telemetría.
        """
        return self.used_ms(now) + toa_ms <= self.limit_ms - headroom_ms


def _radio_storage_error(error):
    # La recuperación de radio y las copias de configuración convierten el error en ValueError.
    if isinstance(error, ValueError) and isinstance(error.__context__, sqlite3.Error):
        return error.__context__
    return error


class GatewayService:
    def __init__(self):
        self.port     = os.environ.get("MODULINKR_PORT", "/dev/ttyUSB0")
        self.baud     = int(os.environ.get("MODULINKR_BAUD", "115200"))
        self.net_id   = int(os.environ.get("MODULINKR_NETWORK_ID", "1"))
        self.max_ttl  = int(os.environ.get("MODULINKR_MAX_TTL", "4"))
        self.beacon_s = float(os.environ.get("MODULINKR_BEACON_S", "30"))
        self.db_path  = os.environ.get(
            "MODULINKR_DB", "/home/practica/modulinkr_buffer.db")
        self.gateway_recovery = None
        self.web_settings_path = Path(os.environ.get("MODULINKR_WEB_SETTINGS")
                                      or Path(self.db_path).parent / "modulinkr_web_settings.json")
        fixed_capacity = os.environ.get("MODULINKR_BUFFER_MAX")
        self.buf_max = int(fixed_capacity) if fixed_capacity is not None else None
        self.buffer_hours = int(os.environ.get("MODULINKR_BUFFER_HOURS", "24"))
        if self.buffer_hours < 1 or self.buf_max is not None and self.buf_max < 1:
            raise ValueError("buffer_capacity_invalid")
        # Parámetros de radio para el ToA propio (v3.1): los mismos que el
        # despliegue usa en los nodos (node-config transport.lora).
        self.sf       = int(os.environ.get("MODULINKR_SF", "7"))
        self.bw_khz   = int(os.environ.get("MODULINKR_BW_KHZ", "125"))
        # Frecuencia que el Pi empuja al módulo de radio LoRa (comando RADIO, camino B).
        # Fuente de verdad en gateway.env, editable desde el visor.
        self.freq_hz  = int(os.environ.get("MODULINKR_LORA_FREQ_HZ", "869525000"))
        self._portable_radio_region = os.environ.get("MODULINKR_LORA_REGION", "EU868")
        self._portable_radio_generation = secrets.token_hex(16)
        self._portable_radio_request = None
        self._portable_radio_report = None
        self._portable_radio_error = False
        self._portable_radio_next_poll = 0.0
        self._portable_radio_enabled = backup_radio_profile.is_compose()
        self._portable_radio_loaded = not self._portable_radio_enabled
        self._radio_band = os.environ.get("MODULINKR_LORA_BAND")
        power = os.environ.get("MODULINKR_TX_POWER_DBM", "10" if self._radio_band is None else "")
        self._radio_tx_dbm = int(power) if re.fullmatch(r"[0-9]{1,2}", power) else 0
        identity = Path(os.environ.get("MODULINKR_IDENTITY_CONFIG") or setup_state.DEFAULT_IDENTITY)
        setup = self._portable_radio_enabled or bool(os.environ.get("MODULINKR_SETUP_ORIGIN"))
        self._radio_setup_pending = self._radio_band == "UNCONFIRMED" or (setup and not identity.is_file())

        self.gw_seq   = 0               # contador downlink (ACK + BEACON)
        self.gw_tx_ms = 0               # aire propio acumulado (ms, v3.1)
        self.radio_tx_available_at     = 0.0       # monotonic hasta el que el aire está ocupado
        self._radio_completion = None
        self._radio_profile = None
        self._replacement_radio_profile_initialized = False
        self._radio_rx_ready = False
        self._pending_radio_profile = None
        self._radio_profile_retry_at = 0.0
        self._profile_warnings = set()
        self._reported_radio_link = None
        self._serial_startup = SerialStartup()
        self._oled_recovery_active = False
        self._oled_restart_id = None
        self._oled_restart_checked_at = float('-inf')
        self._oled_restart_sent_at = None
        self._oled_restart_acknowledged = False
        self._welcome_relay_s = 0.0
        self._beacon_after_welcome = 0.0
        self._radio_writes = {}
        self._radio_checkpoint_at = float('-inf')
        self._radio_checkpoint_changes = -1
        self._radio_checkpoint_error = None
        self._radio_turns = DatabaseTurns()
        self._radio_acks = {}
        self._radio_replies = {}
        self._beacon_requested = False
        self._cfg_ver_chk   = 0.0       # freno del barrido de veredictos de config
        self._migration_last_distribution_check   = 0.0       # freno del reparto de la migración
        self._migration_last_reload_s    = 0         # última relectura de la fila de migración
        self._migration_last_scan_s    = 0         # última búsqueda de una migración nueva
        self._bcast_inst2_chk = 0.0     # freno de la instalación de difusión
        self._probe_chk     = 0.0       # freno del sondeo de disponibilidad
        self._probe_req     = 0         # identificador de la última pregunta
        self._pending_probes = {}      # respuestas pendientes por nodo y solicitud
        self.radio_tx_commands   = 0         # órdenes escritas al módulo de radio LoRa
        self.radio_control_tx_commands = 0         # de ellas, tráfico de control
        self.radio_reported_tx_total = 0        # total que el módulo de radio LoRa dice haber emitido
        self.radio_control_frames  = 0        # de ellas, tráfico de control
        self.radio_tx_errors      = 0        # emisiones que el módulo de radio LoRa rechazó
        # Presupuesto de aire en ventana deslizante. El acumulado de arriba
        # sigue siendo el que se reporta (es monótono, y así lo espera el
        # visor); este es el que decide si se puede transmitir ahora.
        self.duty = DutyBudget(
            float(os.environ.get("MODULINKR_DUTY_PCT", "8.0")))
        self.ser: serial.Serial | None = None
        self.buf: GatewayBuffer | None = None
        self.mb_debug: dict = {}      # origin -> modo de depuración Modbus
        self.cfg_tx: dict | None = None   # transferencia de config en curso
        self.cfg_rx: dict | None = None   # lectura de config en curso
        self.quiet: dict | None = None    # ventana de silencio programada
        self.bcast: dict | None = None    # difusión de firmware en curso
        self.bcast_img: bytes | None = None
        self.mqtt: MqttPublisher | None = None

        # Cambio de parámetros de red (§17.8). `mig` es la operación viva y
        # `migration_radio_profile` dice en cuál de los dos juegos de parámetros está la
        # radio ahora mismo, que durante la recuperación va cambiando.
        self.mig: dict | None = None
        self.migration_radio_profile = "nuevo"
        self._bcast_inst_chk = 0.0

        # Instante hasta el que no se emite tráfico a granel, para dejar sitio
        # al eco del beacon (ver BEACON_ECHO_HOLE_S).
        self.bulk_tx_available_at = 0.0
        self._campaign_incident_at = 0.0
        self._campaign_database_busy = False
        self._campaign_errors_pending: dict[str, tuple[float, float]] = {}

        # Periodo del drenado del buffer hacia el broker cloud (segundos).
        self.drain_s = float(os.environ.get("MODULINKR_MQTT_DRAIN_S", "2.0"))

        # Seguridad de la interfaz aire (v2.2, frame-format.md §14).
        # Ajuste de TODA la red: con ON aquí y OFF en un nodo (o claves
        # distintas) las tramas de ese nodo fallan el MIC y se descartan.
        sec_enabled = os.environ.get("MODULINKR_SEC_ENABLED", "0") == "1"
        self.sec_key: bytes | None = None
        if sec_enabled:
            key_hex = os.environ.get("MODULINKR_SEC_KEY", "")
            if len(key_hex) != 2 * protocol.KEY_BYTES:
                raise SystemExit(
                    "MODULINKR_SEC_ENABLED=1 requires MODULINKR_SEC_KEY with "
                    f"{2 * protocol.KEY_BYTES} hexadecimal characters (rule 15 in "
                    "node-config.md)")
            try:
                self.sec_key = bytes.fromhex(key_hex)
            except ValueError:
                raise SystemExit("MODULINKR_SEC_KEY is not valid hexadecimal")
        # Salt de sesión para el sec_ts sin hora (spec §14.4): rango
        # [1, SEC_SALT_MAX), regenerado en cada arranque del servicio.
        self.sec_salt = random.randrange(1, protocol.SEC_SALT_MAX)

        # Última respuesta del kernel sobre si el reloj está sincronizado, solo
        # para anotar el cambio de estado una vez y no en cada beacon.
        self._clock_synced_prev: bool | None = None

        # Ventana de recuperación del cambio de parámetros de red (§17.8).
        #
        # Los quince segundos salen de lo que tarda un rezagado en volver: se
        # emite un beacon al entrar en los viejos, el nodo lo oye, adopta padre
        # y se registra, que son un par de segundos con margen de sobra. Los
        # cinco minutos de periodo salen del otro lado de la balanza: mientras
        # el gateway escucha en los viejos no oye a los que ya migraron, y un
        # 5 % del tiempo es una fracción que los reintentos de esos nodos
        # absorben sin que se pierda una sola medida.
        self.mig_recov_win_s = int(os.environ.get("MODULINKR_MIG_RECOV_WIN_S", "15"))
        self.mig_recov_per_s = int(os.environ.get("MODULINKR_MIG_RECOV_PER_S", "300"))
        self.mig_recov_h     = float(os.environ.get("MODULINKR_MIG_RECOV_H", "24"))

        # Periodo del reporte de estadísticas de tráfico (segundos).
        self.stats_s = float(os.environ.get("MODULINKR_STATS_S", "60"))

        # Periodo del latido de estado hacia el visor (segundos). Corto:
        # su frescura es lo que le da al visor un veredicto rápido de
        # "servicio caído". La caída del enlace LoRa no espera a este
        # periodo, se escribe en el acto al fallar el puerto.
        self.hb_s = float(os.environ.get("MODULINKR_HEARTBEAT_S", "3"))

        # Estado empujado a la pantalla OLED del módulo de radio LoRa (SSID, IP, nombre de
        # red y conteo de nodos). Periodo del empuje y umbral de "en línea"
        # (el mismo default que el visor, MODULINKR_WEB_ONLINE_S).
        self.oled_s   = float(os.environ.get("MODULINKR_OLED_S", "5"))
        # Etiqueta de red ya compuesta que el módulo de radio LoRa dibuja tal cual en la
        # OLED (el módulo de radio LoRa ya no antepone texto). Con nombre fijado:
        # "Red Modulinkr: <nombre> - ID: <id>"; sin nombre: "ID de Red
        # Modulinkr: <id>".
        self._net_name = os.environ.get("MODULINKR_NETWORK_NAME", "").strip()
        self._refresh_network_label()

        # Ventana de supresión de ACK duplicado (mac.md §4.2). Si la misma
        # (origin, seq) llega dos veces dentro de esta ventana, es multi-
        # camino (directo + relay), no un reintento: se confirma una sola
        # vez. Un reintento real llega tras el timeout del nodo (segundos)
        # y sí se reconfirma. En segundos.
        self.ack_window_s = float(os.environ.get("MODULINKR_ACK_WINDOW_S", "1.0"))
        self.recent_acks: dict[tuple[int, int], float] = {}

        self.reg_partial: dict[tuple[int, str, int, str], CatalogRegistration] = {}
        self.reg_completed: dict[int, CompletedRegistration] = {}
        self.identity: Optional[WireIdentity] = None

        # Contadores de diagnóstico y de tráfico (para el análisis MAC).
        self.n_rx        = 0   # líneas [rx] parseadas
        self.n_reg       = 0   # NODE_REGISTER completos procesados
        self.n_welcome   = 0   # WELCOME emitidos
        self.n_ack       = 0   # ACKs emitidos
        self.n_acksup    = 0   # ACKs suprimidos por ventana (multi-camino)
        self.n_dup       = 0   # (origin, seq) ya en buffer
        self.n_beacon    = 0   # beacons emitidos
        self.n_drop      = 0   # descartadas por CRC/schema/tamaño
        self.n_micfail   = 0   # sobres con MIC inválido (v2.2, security ON)
        self.n_overheard = 0   # oídas de refilón (hop_dst != gateway): no van dirigidas a él
        self.n_notconf   = 0   # tipo no confirmable (ACK, BEACON, SN_*) o dest != gateway

    # ----- Emisión hacia el módulo de radio LoRa -----

    def _identity_operations_blocked(self):
        if not getattr(self,'identity',None): return
        connection=self.buf.conn
        from sqlite_contention import transaction
        with transaction(connection):
            for request,version in connection.execute("SELECT id,version FROM fw_bcast WHERE state NOT IN ('done','failed','cancelled')").fetchall():
                match=re.match(r'^(\d+)\.(\d+)\.(\d+)(?:[-+]|$)',version or '')
                if not match or tuple(map(int,match.groups()))<(0,0,82):
                    connection.execute("UPDATE fw_bcast SET state='failed',detail=? WHERE id=?",
                                       ('La imagen no admite la identidad física del protocolo 4.0.',request))
                    connection.execute("UPDATE fw_bcast_install SET state='failed',detail=? WHERE bcast_id=? AND state IN ('pending','installing')",
                                       ('La imagen no admite la identidad física del protocolo 4.0.',request))
                    if self.bcast and self.bcast.get('op',{}).get('id')==request: self.bcast=None
            definitions=(('modbus_commands','origin',"state IN ('queued','sent','accepted')",'unconfirmed','detail'),
                ('node_maintenance','origin',"state IN ('queued','sent','accepted')",'failed','detail'),
                ('config_push','origin',"state IN ('pending','sending','committing')",'failed','detail'),
                ('config_read','origin',"state IN ('pending','asking','reading','receiving')",'failed','detail'),
                ('fw_bcast','target',"state NOT IN ('ready','done','failed','cancelled')",'failed','detail'),
                ('fw_bcast_install','origin',"state IN ('pending','installing')",'failed','detail'))
            for table,column,active,terminal,detail in definitions:
                for request,origin in connection.execute(f'SELECT id,{column} FROM {table} WHERE {active}').fetchall():
                    reason=identity_blocked(connection,origin if origin else 255)
                    if reason:
                        connection.execute(f'UPDATE {table} SET state=?,{detail}=? WHERE id=?',(terminal,reason,request))
        if self.cfg_tx and identity_blocked(connection,self.cfg_tx['origin']): self.cfg_tx=None
        if self.cfg_rx and identity_blocked(connection,self.cfg_rx['origin']): self.cfg_rx=None
        if self.bcast:
            origin=self.bcast.get('op',{}).get('target') or 255
            if identity_blocked(connection,origin): self.bcast=None

    def _fence_replaced_node_operations(self):
        if self.buf is None:
            return
        conn = self.buf.conn
        detail = node_identity.REPLACED_NODE_OPERATION_DETAIL

        def retired(table, identifier):
            return conn.execute(f"SELECT 1 FROM {table} WHERE id=? AND detail IN (?, 'network_migration_aborted')",
                                (identifier, detail)).fetchone() is not None

        if self.cfg_tx and retired('config_push', self.cfg_tx['push_id']):
            self.cfg_tx = None
        if self.cfg_rx and not self.cfg_rx.get('backup') and retired('config_read', self.cfg_rx['read_id']):
            self.cfg_rx = None
        if self.bcast and retired('fw_bcast', self.bcast['op']['id']):
            self.bcast = None
            self.bcast_img = None
        for key in list(self._pending_probes):
            if retired('node_probe', self._pending_probes[key]['id']):
                del self._pending_probes[key]
        operations = getattr(self, '_cellular_config', {})
        for table, identifier in list(operations):
            if table != mesh_config.BACKUP_QUEUE and retired(table, identifier):
                del operations[table, identifier]
        checks = getattr(self, '_install_image_checks', {})
        for bcast_id, origin in list(checks):
            row = conn.execute('''SELECT detail FROM fw_check WHERE bcast_id=? AND origin=?
                ORDER BY id DESC LIMIT 1''', (bcast_id, origin)).fetchone()
            if row == (detail,):
                del checks[bcast_id, origin]

    def _desired_radio_profile(self):
        if (not self._portable_radio_loaded
                or self._radio_setup_pending and self._radio_band is None
                or not 2 <= self._radio_tx_dbm <= 22 or not 1 <= self.net_id <= 254
                or not 7 <= self.sf <= 12):
            return None
        try:
            band = backup_radio_profile.radio_band(self._portable_radio_region, self.freq_hz, self.bw_khz)
        except ValueError:
            return None
        if self._radio_band is not None and self._radio_band != band:
            return None
        return self.net_id, self.freq_hz, self.sf, self.bw_khz, self._radio_tx_dbm, band

    def _rotate_replacement_radio_profile(self):
        if self.buf is not None:
            with self.buf.conn:
                node_replacement_radio.rotate_profile(self.buf.conn)
            self._replacement_radio_profile_initialized = True

    def radio_link_ready(self) -> bool:
        return (self.ser is not None and self._radio_rx_ready and self._radio_profile is not None
                and self._radio_profile == self._desired_radio_profile())

    def radio_tx_ready(self) -> bool:
        return (self.radio_link_ready() and time.monotonic() >= self.radio_tx_available_at
                and not self._radio_acks and not self._radio_replies)

    def _queue_radio_reply(self, frame, key, *, confirmed=None, sent=None):
        dest = frame[protocol.OFF_DEST_ID]
        identity = getattr(self, 'identity', None)
        try:
            uid = protocol.identity_frame_destination(frame, identity) if identity else None
        except ValueError as exc:
            LOG.warning("event=identity.tx_blocked reason=%s", exc)
            return False
        if confirmed and uid and uid != confirmed.get('device_uid'):
            return False
        queue = self._radio_acks if frame[protocol.OFF_FRAME_TYPE] == protocol.FRAME_ACK else self._radio_replies
        if key not in queue and len(queue) >= RADIO_REPLY_LIMIT:
            LOG.warning("event=radio.reply_dropped reason=queue_full type=%d dest=%d",
                        frame[protocol.OFF_FRAME_TYPE], dest)
            return False
        queue[key] = RadioReply(frame, uid, time.monotonic() + RADIO_REPLY_TTL_S, confirmed, sent)
        return True

    def _reply_pending(self, queue, key, now):
        reply = queue.get(key)
        if reply is None:
            return False
        if reply.expires > now:
            return True
        del queue[key]
        if queue is self._radio_acks:
            origin, _, _, _, ack_seq = key
            LOG.warning("event=ack.queue_expired dest=%s ack_seq=%d queued_ms=%d",
                        protocol.addr_name(origin), ack_seq,
                        int((now - reply.expires + RADIO_REPLY_TTL_S) * 1000))
        return False

    def _flush_radio_replies(self):
        now = time.monotonic()
        self._expire_radio_completion(now)
        if (not (self._radio_acks or self._radio_replies) or not self.radio_link_ready()
                or now < self.radio_tx_available_at):
            return
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                return
            for queue in (self._radio_acks, self._radio_replies):
                while queue:
                    key = next(iter(queue))
                    if not self._reply_pending(queue, key, now):
                        continue
                    reply = queue.pop(key)
                    if reply.uid is not None:
                        try:
                            uid = protocol.identity_frame_destination(reply.frame, self.identity)
                        except ValueError:
                            continue
                        if uid != reply.uid:
                            continue
                    if self._tx(reply.frame, confirmed=reply.confirmed, reply=True, sent=reply.sent):
                        return

    def _save_radio_event(self, name, write):
        # Solo se repite la anotación. Reprocesar la línea USB repetiría sus efectos.
        def store():
            try:
                write()
            except ValueError as error:
                cause = _radio_storage_error(error)
                if cause is error:
                    raise
                raise cause from None

        self._radio_writes[name] = store
        self._retry_radio_event(name)

    def _retry_radio_event(self, name):
        try:
            if not self._radio_turns.run(name, self._radio_writes[name], retry_io=True):
                return
        except (ValueError, sqlite3.Error) as error:
            self._radio_turns.cancel(name)
            LOG.warning('event=radio.write_failed phase=%s sqlite_errorcode=%s retry=false',
                        name, getattr(error, 'sqlite_errorcode', None))
        del self._radio_writes[name]

    def _flush_node_replacement_radio(self):
        if 'replacement_receipt' in self._radio_writes or self.identity is None or not self.radio_tx_ready():
            return
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                return
            conn = self.buf.conn
            transmission = node_replacement_radio.next_transmission(conn)
            if transmission is None:
                return

            def record(operation):
                stamp = int(time.time())

                def write():
                    with conn:
                        operation(conn, transmission, now=stamp)

                self._save_radio_event('replacement_receipt', write)

            if self._tx(None, reply=True, sent=lambda: record(node_replacement_radio.mark_transmitted),
                        provisional=transmission):
                record(node_replacement_radio.defer_transmission)

    def _gateway_recovery_key_ready(self, *, receiving=False):
        manager = getattr(self, 'gateway_recovery', None)
        if manager is None or self.identity is None:
            return True
        try:
            return manager.operational_key_ready(self.buf.conn, self.identity.uid, self.sec_key)
        except (ValueError, sqlite3.Error) as error:
            cause = _radio_storage_error(error)
            if receiving and is_busy(cause):
                raise cause
            return False

    def _flush_gateway_recovery_radio(self):
        if 'recovery_receipt' in self._radio_writes:
            return
        manager = self.gateway_recovery
        if manager is None or self.identity is None or not self.radio_tx_ready():
            return
        with setup_state.runtime_write_access() as allowed:
            if not allowed or not self._gateway_recovery_key_ready():
                return
            conn = self.buf.conn
            try:
                transmission = manager.next_transmission(conn, self.identity.uid, self.sec_key)
            except (ValueError, sqlite3.Error) as error:
                cause = _radio_storage_error(error)
                LOG.warning('event=radio.recovery_read_failed sqlite_errorcode=%s',
                            getattr(cause, 'sqlite_errorcode', None))
                return
            if transmission is not None:
                def sent():
                    receipt = replace(transmission, key=b'')
                    self._save_radio_event('recovery_receipt', lambda: manager.note_sent(conn, receipt))
                self._tx(None, reply=True, sent=sent, recovery=transmission)

    def _finish_welcome_relay(self, tx_end):
        if self._welcome_relay_s:
            self._beacon_after_welcome = max(self._beacon_after_welcome,
                                              tx_end + self._welcome_relay_s)
            self._welcome_relay_s = 0.0

    def _expire_radio_completion(self, now):
        pending = self._radio_completion
        if pending is not None and now >= self.radio_tx_available_at:
            self._finish_welcome_relay(self.radio_tx_available_at)
            self._radio_completion = None
            LOG.warning("event=radio.tx_completion_timeout operation_id=%s bytes=%d",
                        pending.operation_id, pending.length)

    def _set_radio_rx_state(self, status):
        ready = status == 0
        if ready and self._radio_profile is not None:
            self._profile_warnings.clear()
        self._radio_profile_retry_at = 0.0 if ready else time.monotonic() + RADIO_PROFILE_REPLY_S
        if ready != self._radio_rx_ready:
            LOG.log(logging.INFO if ready else logging.WARNING,
                    "event=radio.rx_state ready=%s status=%d", str(ready).lower(), status)
        self._radio_rx_ready = ready

    def _complete_radio_tx(self, operation_id, length, tx_status, rx_status, total):
        pending = self._radio_completion
        if pending is None or (operation_id, length) != (pending.operation_id, pending.length):
            return
        self._radio_completion = None
        self.radio_tx_available_at = max(pending.earliest, time.monotonic() + TX_RECEIVE_GUARD_S)
        self._set_radio_rx_state(rx_status)
        self.radio_reported_tx_total = total
        if tx_status != 0:
            if tx_status == radio_rx_parser.RADIO_NOT_READY and rx_status == 0:
                # Escuchar mientras se rechaza el TX indica que falta confirmar el perfil.
                self._radio_profile = None
                self._radio_rx_ready = False
            self.radio_tx_errors += 1
            self._welcome_relay_s = 0.0
            LOG.warning("event=radio.tx_failed operation_id=%s bytes=%d tx_status=%d rx_status=%d",
                        operation_id, length, tx_status, rx_status)
            return
        if length < TX_CONTROL_MAX_B:
            self.radio_control_frames += 1
        LOG.debug("event=radio.tx_confirmed operation_id=%s bytes=%d rx_status=%d total=%d",
                  operation_id, length, rx_status, total)
        self._finish_welcome_relay(self.radio_tx_available_at - TX_RECEIVE_GUARD_S)
        if pending.sent is not None and self._radio_profile is not None and self._radio_profile == self._desired_radio_profile():
            pending.sent()

    def _tx(self, frame: bytes | None, *, latest_start: float | None = None,
            confirmed: dict | None = None, reply: bool = False,
            expected_destination_uid: str | None = None,
            sent: Callable[[], None] | None = None,
            provisional: node_replacement_radio.Transmission | None = None,
            recovery: GatewayRecoveryTransmission | None = None) -> bool:
        """Escribe al USB si hay turno. False indica que no se escribió."""
        if not (self.radio_link_ready() if reply else self.radio_tx_ready()):
            return False
        if recovery is not None:
            if frame is not None or provisional is not None or self.identity is None or self.gateway_recovery is None:
                return False
            try:
                if self.gateway_recovery.next_transmission(self.buf.conn, self.identity.uid, self.sec_key) != recovery:
                    return False
                frame = gateway_recovery_exchange.build_downlink(
                    self.identity, self.net_id, self._next_gw_seq(), self.max_ttl, recovery.phase,
                    recovery.operation, recovery.body, recovery.key, self._gw_sec_ts(), request=recovery.request)
            except (ValueError, sqlite3.Error) as error:
                LOG.warning('event=radio.recovery_frame_unavailable sqlite_errorcode=%s',
                            getattr(_radio_storage_error(error), 'sqlite_errorcode', None))
                return False
        elif not self._gateway_recovery_key_ready():
            return False
        elif provisional is not None:
            if frame is not None or self.identity is None:
                return False
            try:
                frame = node_replacement_radio.wrap_transmission(
                    self.identity, provisional, self.net_id, self._next_gw_seq(), self.max_ttl,
                    self.sec_key, self._gw_sec_ts())
            except ValueError:
                return False
        elif frame is None:
            return False
        elif expected_destination_uid is not None and not getattr(self, 'identity', None):
            return False
        elif getattr(self, 'identity', None):
            self._identity_operations_blocked()
            try:
                frame = protocol.identity_frame(frame, self.identity, self.sec_key, confirmed,
                                                expected_destination_uid=expected_destination_uid)
            except ValueError as exc:
                LOG.warning('event=identity.tx_blocked reason=%s', exc)
                return False

        if not protocol.OVERHEAD <= len(frame) <= radio_rx_parser.MAX_FRAME_BYTES:
            return False
        operation_id = secrets.token_hex(8)
        line = f"TX {operation_id} {frame.hex().upper()}\n".encode("ascii")
        now = time.monotonic()
        if now < self.radio_tx_available_at or (latest_start is not None and now >= latest_start):
            return False
        self._expire_radio_completion(now)
        toa = protocol.toa_ms(len(frame), self.sf, self.bw_khz)
        serial_s = len(line) * 10 / self.baud
        # El puerto y la radio siguen reservados hasta el final previsto y su guarda.
        earliest = now + serial_s + toa / 1000.0 + TX_RECEIVE_GUARD_S
        self.radio_tx_available_at = earliest + RADIO_COMPLETION_GRACE_S
        self._radio_completion = RadioTx(operation_id, len(frame), earliest, sent)
        if self.ser.write(line) != len(line):
            raise OSError("short_radio_write")
        if (len(frame) > protocol.OFF_TTL and frame[protocol.OFF_FRAME_TYPE] == protocol.FRAME_WELCOME
                and frame[protocol.OFF_TTL] and frame[protocol.OFF_HOP_DST] != frame[protocol.OFF_DEST_ID]
                and protocol.toa_ms(protocol.IDENTITY_OVERHEAD + protocol.IDENTITY_MAX_PAYLOAD,
                                    self.sf, self.bw_khz) > 1000):
            # El último salto del registro identifica al relé que debe reenviar el WELCOME.
            # Se reserva el aire de un reenvío, 32 símbolos para CAD y 250 ms de giro.
            cad_ms = ((32 << self.sf) + self.bw_khz - 1) // self.bw_khz
            self._welcome_relay_s = (toa + cad_ms + 250) / 1000
        self.gw_tx_ms += toa
        self.duty.add(now, toa)
        self.radio_tx_commands += 1
        if len(frame) < TX_CONTROL_MAX_B:
            self.radio_control_tx_commands += 1
        gateway_metrics.record(self, toa)
        return True

    def _next_gw_seq(self) -> int:
        self.gw_seq = (self.gw_seq + 1) & 0xFFFF
        return self.gw_seq

    def _clock_ok(self) -> bool:
        """Reloj utilizable para repartir hora: sincronizado y plausible.

        Las dos condiciones, no una. La sincronización es la que importa (ver
        _clock_synced arriba); el umbral se conserva porque no cuesta nada y
        cubre el caso de un NTP que sincronice contra una fuente absurda.
        """
        ok = _clock_synced() and int(time.time()) >= MIN_VALID_EPOCH
        if ok != self._clock_synced_prev:
            self._clock_synced_prev = ok
            if ok:
                LOG.info("event=clock.synchronized epoch=%d action=distribute_time",
                         int(time.time()))
            else:
                LOG.warning("event=clock.unsynchronized beacon_epoch=0 "
                            "security_salt=true action=wait_for_ntp_sync")
        return ok

    def _gw_epoch(self) -> int:
        """Hora del gateway para beacon y WELCOME. 0 mientras el reloj no esté
        sincronizado por NTP (frame-format.md §7.2 y §13.3)."""
        return int(time.time()) if self._clock_ok() else 0

    def _gw_sec_ts(self) -> int:
        """sec_ts del sobre v2.2 (spec §14.4): hora del gateway, o el salt
        de sesión si el reloj no está sincronizado (los nodos eximen de
        frescura los sec_ts en rango de salt)."""
        return int(time.time()) if self._clock_ok() else self.sec_salt

    def send_beacon(self) -> bool:
        now = time.monotonic()
        self._expire_radio_completion(now)
        if now < self._beacon_after_welcome:
            self._beacon_requested = True
            return False
        seq = self._next_gw_seq()
        epoch = self._gw_epoch()
        frame = protocol.build_beacon(seq, self.net_id, self.max_ttl, epoch,
                                      self.sec_key, self._gw_sec_ts())
        if self._tx(frame) is False:
            self._beacon_requested = True
            return False
        self._beacon_requested = False
        self.n_beacon += 1
        # Se aparta para que quepa el eco de los nodos sin pisar un fragmento.
        self.bulk_tx_available_at = time.monotonic() + BEACON_ECHO_HOLE_S
        LOG.info("event=beacon.sent seq=%d ttl=%d epoch=%d (total=%d)",
                 seq, self.max_ttl, epoch, self.n_beacon)
        return True

    def send_welcome(self, dest_id: int, hop_dst: int, status: int) -> None:
        seq = self._next_gw_seq()
        epoch = self._gw_epoch()
        frame = protocol.build_welcome(
            dest_id, hop_dst, epoch, status, seq, self.net_id, self.max_ttl,
            self.sec_key, self._gw_sec_ts())
        def sent():
            self.n_welcome += 1
            LOG.info("event=welcome.sent dest=%s status=%s epoch=%d via_hop=%s gw_seq=%d",
                     protocol.addr_name(dest_id),
                     protocol.ACK_STATUS_NAMES.get(status, hex(status)),
                     epoch, protocol.addr_name(hop_dst), seq)

        self._queue_radio_reply(frame, (protocol.FRAME_WELCOME, dest_id), sent=sent)

    # ----- Envío de configuración por LoRa (frame-format.md §17) -----

    def config_start(self, push_id: int, origin: int, text: str,
                     apply_at: int = 0) -> None:
        """Prepara una transferencia. El identificador son los 4 primeros
        bytes del sha256, así que dos envíos del mismo contenido comparten
        identificador y el nodo puede reanudar en vez de empezar de cero."""
        try:
            requires_confidentiality = mesh_config.has_credentials(text)
        except (ValueError, TypeError):
            self.buf.config_push_state(push_id, "failed", "Configuración inválida.")
            return
        if requires_confidentiality and not self.sec_key:
            self.buf.config_push_state(push_id, "failed", mesh_config.UNPROTECTED_CREDENTIALS)
            return
        data = text.encode("utf-8")
        sha = hashlib.sha256(data).digest()
        chunks = [data[i:i + CFG_FRAG_BYTES]
                  for i in range(0, len(data), CFG_FRAG_BYTES)]
        if not chunks or len(chunks) > 32:
            self.buf.config_push_state(
                push_id, "failed",
                f"config de {len(data)} B: {len(chunks)} fragmentos, tope 32")
            return

        # Separación entre fragmentos de una misma ráfaga: el tiempo de aire de
        # la trama más el hueco que el nodo necesita para confirmarla. No lleva
        # el factor diez del ciclo de trabajo porque ese límite es horario y lo
        # vigila `self.duty`, que es quien frena cuando el presupuesto se agota.
        toa = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + 8 + CFG_FRAG_BYTES,
                              self.sf, self.bw_khz)
        toa_ack = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + 9, self.sf, self.bw_khz)
        ack_guard_s = max(CFG_BURST_GUARD_MIN_S, 2 * toa_ack / 1000.0)
        # Cuántos caben de verdad en la ventana de escucha del nodo, y con qué
        # separación. Con un factor de dispersión alto no cabe ni uno entero, y
        # entonces se manda uno por ventana igualmente: es el único modo de
        # avanzar, y la trama que se solape la repara el mapa.
        gap_s, burst_max, has_relay = self._config_pacing_to_node(origin, toa, ack_guard_s)
        self.cfg_tx = {
            "push_id": push_id, "origin": origin,
            "requires_confidentiality": requires_confidentiality,
            "xfer": int.from_bytes(sha[:4], "little"),
            "sha": sha, "total_len": len(data), "chunks": chunks,
            "pending": set(range(len(chunks))),
            "phase": "sending", "next_ms": 0.0,
            "toa_ms": toa,
            "gap_s": gap_s,
            "burst": 0, "burst_max": burst_max,
            "rounds": 0,
            # Hora del salto (§17.7). Viaja hasta el COMMIT y no antes: los
            # fragmentos son el texto y nada más, así que reintentarlos no
            # arrastra la cita. Cero es "aplicar al recibir", el camino de
            # siempre.
            "apply_at": int(apply_at or 0),
            # Fecha de caducidad, derivada del trabajo: emitir todos los
            # fragmentos con su hueco, y hasta tres rondas de reparación
            # esperando confirmación (ver _operation_timeout_s).
            "vence": time.monotonic() + self._operation_timeout_s(
                origin,
                len(chunks) * gap_s * (1 + CFG_MAX_ROUNDS)
                + CFG_MAX_ROUNDS * CFG_ACK_WAIT_S),
        }
        self.buf.config_push_state(push_id, "sending",
                                   f"{len(chunks)} fragmentos, {len(data)} B")
        LOG.info("event=config_push.started origin=%d bytes=%d fragments=%d "
                 "airtime_s=%.2f fragments_per_window=%d%s transfer_id=%08X",
                 origin, len(data), len(chunks), gap_s, burst_max,
                 f" (via relay {self._config_hop(origin)})" if has_relay else "",
                 self.cfg_tx["xfer"])

    def probe_tick(self, now: float) -> None:
        """Emite los sondeos encolados y registra en qué etapa vencen."""
        if getattr(self,'_firmware_network_busy',False):
            return
        if self.buf is None:
            return
        if now - self._probe_chk < 0.5:
            return
        self._probe_chk = now
        try:
            expired = self.buf.expire_probes(PROBE_TIMEOUT_S)
            pend = self.buf.probe_next()
        except sqlite3.Error as error:
            if not is_busy(error):
                raise
            LOG.warning("event=node.poll_deferred sqlite_errorcode=%d", error.sqlite_errorcode)
            return
        if expired:
            keys_by_id = {probe["id"]: key for key, probe in self._pending_probes.items()}
            for probe_id, origin, state in expired:
                key = keys_by_id.get(probe_id)
                probe = self._pending_probes.pop(key, None)
                phase = "queued" if state == "pending" else "tx_unconfirmed"
                if probe and probe["tx_confirmed"]:
                    phase = "awaiting_response"
                LOG.info("event=node.poll_timeout probe_id=%d origin=%d phase=%s",
                         probe_id, origin, phase)
        self._pending_probes = {key: value for key, value in self._pending_probes.items()
                                if now - value["started_at"] < PROBE_TIMEOUT_S}
        if pend is None:
            return
        self._probe_req = (self._probe_req + 1) & 0xFFFF
        probe_id, origin, purpose = pend["id"], pend["origin"], pend["para_que"]
        request_id = self._probe_req
        key = (origin, request_id)
        probe = {"id": probe_id, "origin": origin, "started_at": now, "tx_confirmed": False}

        def confirm_tx():
            if self._pending_probes.get(key) is probe:
                probe["tx_confirmed"] = True
                LOG.info("event=node.poll_tx_confirmed probe_id=%d origin=%d request_id=%d",
                         probe_id, origin, request_id)

        frame = protocol.build_node_ping(
                origin, self._config_hop(origin), request_id, purpose,
                self._next_gw_seq(), self.net_id, self.max_ttl,
                self.sec_key, self._gw_sec_ts())
        # Se reserva antes de entregar la trama. Solo un rechazo explícito permite devolver el turno.
        if self.buf.probe_state(probe_id, "asking") is False:
            return
        if self._tx(frame, sent=confirm_tx) is False:
            self.buf.probe_state(probe_id, "pending")
            return
        self._pending_probes[key] = probe
        LOG.info("event=node.poll_submitted probe_id=%d origin=%d request_id=%d purpose=%d",
                 probe_id, origin, request_id, purpose)

    def probe_on_pong(self, parsed: dict) -> None:
        """Respuesta del nodo al sondeo."""
        if self.buf is None:
            return
        key = (parsed["origin_id"], parsed.get("probe_req"))
        v = self._pending_probes.get(key)
        if v is None:
            return
        is_ready = bool(parsed.get("probe_ready"))
        reason_code = parsed.get("probe_motivo", 0)
        recorded = self.buf.probe_state(
            v["id"], "done", 1 if is_ready else 0, reason_code,
            "puede" if is_ready else parsed.get("probe_motivo_name", "ocupado"))
        del self._pending_probes[key]
        if recorded is False:
            return
        LOG.info("event=node.poll_result probe_id=%d origin=%d request_id=%d result=%s reason=%d",
                 v["id"], v["origin"], parsed["probe_req"], "ready" if is_ready else "busy", reason_code)

    def _operation_timeout_s(self, origin: int, expected_work_s: float) -> float:
        """Fecha de caducidad de una operación, derivada de lo que tarda.

        `trabajo_s` es lo que costaría en el mejor de los casos, contando sus
        reintentos: para una lectura, las peticiones por su espera; para una
        escritura, los fragmentos por su hueco más las rondas de reparación.

        A eso se le aplica un margen, y para un nodo de clase A se le suma su
        propio ritmo. La diferencia entre las dos clases no es un detalle: a un
        nodo de clase C se le habla cuando haga falta, así que su plazo lo fija
        la propia operación; a uno de clase A solo se le puede hablar en la
        ventana que abre cada una de sus tramas, de modo que cada reintento
        puede costar un ciclo entero de muestreo. Con muestreo cada diez
        minutos, la misma operación pasa de dos minutos a casi una hora, y las
        dos cifras son correctas para su caso.
        """
        timeout_s = expected_work_s * OPERATION_TIMEOUT_MULTIPLIER
        if self._node_receive_class(origin) == "A":
            telemetry_interval_s = None
            if self.buf is not None:
                try:
                    telemetry_interval_s = self.buf.telemetry_interval_s()
                except Exception:              # noqa: BLE001
                    telemetry_interval_s = None
            timeout_s += (telemetry_interval_s or 600.0) * OPERATION_TIMEOUT_MULTIPLIER
        return max(MIN_OPERATION_TIMEOUT_S, timeout_s)

    def _node_receive_class(self, origin: int) -> str:
        """Clase del nodo (§21), 'A' o 'C'. La declara en su catálogo al
        registrarse; ante la duda, 'C', que es lo que era todo nodo antes de
        que el campo existiera y lo que son los nodos alimentados de red."""
        try:
            cat = self.buf.catalog_get(origin)
            return (cat or {}).get("class", "C") or "C"
        except Exception:                            # noqa: BLE001
            return "C"

    def _can_transmit_to_node(self, t: dict, now: float) -> bool:
        """Si se le puede hablar a este nodo AHORA MISMO.

        Aquí está la corrección del 1-ago-2026, y conviene el porqué entero.

        La regla anterior era una sola: transmitir solo dentro de una ventana
        corta abierta tras oír al nodo. Parecía prudente ("una radio que
        transmite no recibe") pero confundía dos cosas. El nodo NO deja de
        escuchar entre sus tramas: su módulo está en recepción continua. Lo que
        la ventana evitaba era chocar con la trama del propio nodo, y para eso
        era una herramienta burda, porque restringía al 50 % del tiempo cuando
        el nodo está libre el 92 %.

        El efecto secundario era grave: convertía la cadencia de SUBIDA del
        nodo en el techo de la de BAJADA. Con muestreo cada diez minutos, una
        imagen de medio mega pasaba de horas a días, y un comando de escritura
        a un Modbus remoto habría tardado diez minutos en salir.

        Ahora la decisión sale de la clase declarada (§21):

          clase C  se le habla cuando haga falta. La latencia de bajada es el
                   vuelo de una trama.
          clase A  se mantiene la ventana tras oírle, que es lo único posible
                   si de verdad no escucha el resto del tiempo.
        """
        if self._node_receive_class(t["origin"]) != "A":
            return True
        last_heard_at = t.get("heard_ms", 0.0)
        if last_heard_at == 0.0 or now < last_heard_at + CFG_QUIET_DELAY_S:
            return False
        return now <= last_heard_at + CFG_QUIET_DELAY_S + CFG_WINDOW_S

    def _gap_with_jitter(self, gap_s: float) -> float:
        """Separación entre tramas, con un pequeño desorden.

        El batimiento es real y está medido: el 31-jul-2026, con dos ritmos
        periódicos enganchados, el MISMO fragmento se perdió tres veces
        seguidas mientras los demás pasaban a la primera. Dos procesos
        periódicos que baten producen colisiones repetidas, no aleatorias, y
        reintentar no ayuda porque el siguiente intento cae en el mismo sitio.

        La respuesta no es adivinar cuándo hablará el nodo sino desordenar el
        ritmo propio lo justo para que no puedan engancharse. Es lo mismo que
        hace Ethernet con su espera aleatoria y lo que LoRaWAN obliga en los
        reintentos. Un 20 % basta: no cuesta apenas aire y rompe el ciclo.
        """
        return gap_s * (1.0 + random.random() * 0.2)

    def _config_hop(self, origin: int) -> int:
        """Vecino por el que bajar hacia el nodo. El gateway solo conoce el
        salto directo; los relays intermedios resuelven el resto con la ruta
        inversa que aprendieron del uplink (spec §2.4)."""
        try:
            return self.buf.hop_for(origin)
        except Exception:                            # noqa: BLE001
            return origin

    def _config_pacing_to_node(self, origin: int, toa_ms: int,
                     ack_guard_s: float) -> tuple[float, int, bool]:
        """Separación entre tramas y cuántas caben, según haya relay o no.

        Devuelve (separación en segundos, tramas por ventana, hay relay).

        Un relay que está reenviando no puede recibir. Con la separación
        pensada para un vecino directo, la segunda trama de la ráfaga cae
        encima del reenvío de la primera:

            gateway manda F1   t=0,00 a 0,38
            relay reenvia F1   t=0,40 a 0,78
            gateway manda F2   t=0,53 a 0,91   <- el relay esta transmitiendo

        Se pierde una de cada dos, medido: el doble de tramas al aire para
        entregar lo mismo.

        La solución no es acortar la ráfaga sino ensanchar el hueco. Si el
        gateway espera a que el relay termine de reenviar, no se pierde
        ninguna, y como la ventana se aprovecha mejor sale además más rápido
        que mandando de una en una. Sobre 2485 fragmentos, medido en
        simulación con reloj entero:

            burst 4, separación 0,53 s   4957 tramas   31,4 min de aire   1,7 h
            burst 1, separación 0,53 s   2485 tramas   15,7 min de aire   3,4 h
            burst 4, separación 0,83 s   2485 tramas   15,7 min de aire   0,9 h

        Es decir, ir por un relay deja de costar nada: mismo aire y mismo
        tiempo que un vecino directo.

        El hueco que hace falta es el tiempo de aire dos veces, lo que el
        relay tarda en oír la trama y en volver a emitirla, más un margen.

        Se distingue por la ruta: `hop_for` devuelve el propio nodo cuando es
        vecino directo del gateway, y el identificador del relay cuando no.
        """
        has_relay = self._config_hop(origin) != origin
        gap_s = toa_ms / 1000.0 + ack_guard_s
        if has_relay:
            gap_s = max(gap_s, 2 * toa_ms / 1000.0 + CFG_RELAY_GUARD_S)
        frames_per_window = max(1, min(CFG_BURST_MAX, int(CFG_WINDOW_S / gap_s)))
        return gap_s, frames_per_window, has_relay

    def config_tick(self, now: float) -> None:
        """Avanza la transferencia en curso, o arranca la siguiente de la
        cola. Se llama desde el bucle principal, con el puerto ya abierto."""
        if getattr(self,'_firmware_network_busy',False):
            return
        if self.buf is None:
            return
        if self.cfg_tx is None:
            if any(key[0] != mesh_config.BACKUP_QUEUE for key in getattr(self, '_cellular_config', {})):
                return
            self._expire_config_result_wait(now)
            pend = self.buf.config_push_next()
            if pend is not None:
                mesh_config.preempt_cellular_backup(self)
                if self.cfg_rx and self.cfg_rx.get('backup'):
                    self.config_read_finish('failed', '')
                self.config_start(pend["id"], pend["origin"], pend["config"],
                                  pend.get("apply_at", 0))
            return

        t = self.cfg_tx
        if "pending_commit_detail" in t:
            self.buf.config_push_state(t["push_id"], "committing", t["pending_commit_detail"])
            del t["pending_commit_detail"]
            return
        if t.get("requires_confidentiality") and not self.sec_key:
            self.config_finish("failed", mesh_config.UNPROTECTED_CREDENTIALS)
            return

        # Plazo absoluto, antes que nada (ver _operation_timeout_s). Las rondas y los
        # reintentos solo cuentan lo que se llega a intentar; esto cuenta el
        # tiempo, que corre igual aunque no se intente nada.
        if now > t.get("vence", now + MIN_OPERATION_TIMEOUT_S):
            self.config_finish("failed", "sin completar dentro de su plazo")
            return

        if not t["pending"] and t["phase"] != "committing":
            apply_at = t.get('apply_at', 0)
            payload = protocol.config_commit_payload(t['xfer'], t['total_len'], t['sha'], apply_at)
            try:
                from node_remote_backup import radio_preparation
                with radio_preparation():
                    suffix, uid = mesh_config.tracked_commit(self, t['push_id'], t['origin'], payload)
            except (ValueError, sqlite3.Error) as error:
                cause = _radio_storage_error(error)
                if is_busy(cause):
                    raise cause
                self.config_finish('failed', mesh_config.BACKUP_PREPARATION_FAILED)
                return
            frame = protocol.build_config_commit(
                t["origin"], self._config_hop(t["origin"]), t["xfer"],
                t["total_len"], t["sha"], self._next_gw_seq(),
                self.net_id, self.max_ttl, self.sec_key, self._gw_sec_ts(),
                apply_at=apply_at, backup_suffix=suffix)
            destination = {'expected_destination_uid': uid} if uid is not None else {}
            if self._tx(frame, **destination) is False:
                return
            t["phase"] = "committing"
            result_detail = "todos los fragmentos entregados"
            if t.get("apply_at"):
                result_detail += f", a aplicar en epoch {t['apply_at']}"
            # La orden ya salió por radio. Solo queda registrar el envío.
            t["pending_commit_detail"] = result_detail
            self.buf.config_push_state(t["push_id"], "committing", result_detail)
            del t["pending_commit_detail"]
            LOG.info("event=config.commit origin=%d xfer=%08X len=%d apply_at=%d",
                     t["origin"], t["xfer"], t["total_len"],
                     t.get("apply_at", 0))
            return

        # Espera de las confirmaciones que falten. No transmite nada, así que
        # no depende de la ventana de escucha del nodo y se mide con el reloj
        # real en vez de acumulando el espaciado, que con ráfaga ya no guarda
        # relación con el tiempo transcurrido.
        if t["phase"] == "waiting":
            if now < t["wait_until"]:
                return
            t["rounds"] += 1
            if t["rounds"] > CFG_MAX_ROUNDS:
                self.config_finish("failed",
                                   f"faltan {len(t['pending'])} fragmentos "
                                   f"tras {CFG_MAX_ROUNDS} rondas")
                return
            LOG.info("event=config_push.round origin=%d round=%d missing=%s",
                     t["origin"], t["rounds"], sorted(t["pending"]))
            t["phase"] = "sending"
            t["sent_all"] = set()
            return

        if t["phase"] != "sending":
            return                       # committing: manda config_on_result

        if now < t["next_ms"]:
            return
        # Cuándo se le puede hablar: lo decide su clase (§21). Con clase C,
        # siempre. Con clase A, solo en la ventana tras oírle.
        if not self._can_transmit_to_node(t, now):
            return

        # El tope de ráfaga es cosa de la clase A y solo de ella.
        #
        # A un nodo de clase A se le habla dentro de la ventana que abre cada
        # una de sus tramas, y el tope evita llenarla entera. La comparación va
        # contra CUÁNDO SE LE OYÓ y no contra el instante exacto de la última
        # trama, porque un ciclo del nodo emite varias (la telemetría y la de
        # depuración Modbus) y cada una movería la marca: la cuenta se
        # reiniciaría dos o tres veces dentro de la misma ventana y el tope
        # dejaría de tener efecto. Dos tramas separadas por menos de lo que
        # dura una ventana pertenecen al mismo ciclo.
        #
        # A un nodo de clase C no se le aplica, y aplicárselo lo dejaba mudo:
        # como no hay ventanas, su marca de "oído" no avanza, la cuenta no se
        # reinicia nunca y la transferencia se paraba para siempre al llegar al
        # tope. Su freno son el presupuesto de aire y la separación entre
        # tramas, que ya están más abajo.
        if self._node_receive_class(t["origin"]) == "A":
            last_heard_at = t.get("heard_ms", 0.0)
            if last_heard_at - t.get("burst_at", -1e9) > CFG_WINDOW_S:
                t["burst_at"] = last_heard_at
                t["burst"] = 0
            if t["burst"] >= t["burst_max"]:
                return

        # Presupuesto de aire. Aquí es donde se respeta el ciclo de trabajo,
        # que es un límite horario, en vez de frenando tras cada trama.
        if not self.duty.fits(now, t["toa_ms"]):
            if not t.get("duty_avisado"):
                t["duty_avisado"] = True
                LOG.warning("event=config_push.paused origin=%d reason=duty_cycle used_pct=%.1f",
                            t["origin"], self.duty.used_pct(now))
            t["next_ms"] = now + 30.0
            return
        t["duty_avisado"] = False

        # Los que faltan por confirmar Y aún no se han mandado en esta ronda.
        # Elegir solo por "pendientes" reenviaba el mismo fragmento una y otra
        # vez, porque un fragmento no sale de pendientes hasta que llega su
        # CONFIG_ACK y ese ACK tarda más que el intervalo entre envíos: medido
        # en banco, 8 tramas al aire para entregar 5 (31-jul-2026).
        unacknowledged_fragments = t["pending"] - t.get("sent_all", set())
        if not unacknowledged_fragments:
            # Todo mandado en esta ronda: a esperar los ACK que falten.
            t["phase"] = "waiting"
            t["wait_until"] = now + CFG_ACK_WAIT_S
            return

        idx = min(unacknowledged_fragments)
        chunk = t["chunks"][idx]
        frame = protocol.build_config_push(
            t["origin"], self._config_hop(t["origin"]), t["xfer"],
            idx, len(t["chunks"]), idx * CFG_FRAG_BYTES, chunk,
            self._next_gw_seq(), self.net_id, self.max_ttl,
            self.sec_key, self._gw_sec_ts())
        if self._tx(frame) is False:
            return
        t["burst"] += 1
        LOG.info("event=config_push.fragment origin=%d fragment=%d total=%d bytes=%d window_fragment=%d window_total=%d",
                 t["origin"], idx, len(t["chunks"]), len(chunk),
                 t["burst"], t["burst_max"])
        # No se retira de pendientes al enviarlo: lo retira el mapa del
        # CONFIG_ACK, que es la única prueba de que llegó.
        t["next_ms"] = now + self._gap_with_jitter(t["gap_s"])
        t["sent_all"] = t.get("sent_all", set()) | {idx}

    # ----- Lectura del config de un nodo (spec §17.6) -----

    def config_read_start(self, read_id: int, origin: int) -> None:
        """Arranca una lectura. El identificador de petición se deriva del
        instante, así que dos lecturas seguidas del mismo nodo no se
        confunden entre sí."""
        # La API puede retirar la lectura entre la consulta de la cola y este punto.
        with self.buf.conn as conn:
            claimed = conn.execute(
                """UPDATE config_read SET state='reading', detail='pidiendo al nodo', updated_ts=?
                   WHERE id=? AND origin=? AND transport='lora' AND state='pending'""",
                (time.time(), read_id, origin)).rowcount
        if not claimed:
            return
        mesh_config.preempt_cellular_backup(self)
        self.cfg_rx = {
            "read_id": read_id, "origin": origin,
            "req": int(time.time()) & 0xFFFFFFFF,
            "frags": {}, "total": 0, "tries": 0, "next_ms": 0.0,
            # Cinco peticiones separadas por su espera es lo que cuesta en el
            # peor caso normal; el plazo sale de ahí (ver _operation_timeout_s).
            "vence": time.monotonic() + self._operation_timeout_s(
                origin, CFG_GET_MAX_TRIES * CFG_GET_RETRY_S),
        }
        LOG.info("event=config_read.started origin=%d request_id=%08X",
                 origin, self.cfg_rx["req"])

    def config_read_tick(self, now: float) -> None:
        """Pide, espera y reintenta. Igual que en la escritura, se transmite
        dentro de la ventana de silencio del nodo."""
        if getattr(self,'_firmware_network_busy',False):
            return
        if self.buf is None:
            return
        if self.cfg_rx is None:
            operations = getattr(self, '_cellular_config', {})
            if any(key[0] != mesh_config.BACKUP_QUEUE for key in operations):
                return
            pend = self.buf.config_read_next()
            if pend is not None:
                self.config_read_start(pend["id"], pend["origin"])
            elif not operations and not any(getattr(self, name, None) for name in ('cfg_tx', 'bcast', 'mig', 'quiet')):
                job = mesh_config.backup_due(self, 'lora', now)
                if job:
                    origin = job[0].node_id
                    self.cfg_rx = dict(backup=job, origin=origin, req=secrets.randbits(32) or 1, frags={}, total=0,
                        tries=0, next_ms=0, vence=now + self._operation_timeout_s(origin, CFG_GET_MAX_TRIES * CFG_GET_RETRY_S))
            return

        r = self.cfg_rx
        backup = r.get('backup')
        if backup and now >= r.get('priority_check', 0):
            r['priority_check'] = now + 1
            if (self.buf.config_read_next() is not None
                    or any(getattr(self, name, None) for name in ('cfg_tx', 'bcast', 'mig', 'quiet'))
                    or not mesh_config.backup_current(self, backup)):
                self.config_read_finish('failed', '')
                return
        # Plazo absoluto, lo primero. Los topes por intentos no bastan: si la
        # operación nunca llega a intentar nada, tampoco llega nunca a
        # agotarlos. Aquí pasaba con un nodo al que todavía no se había oído,
        # que dejaba la lectura viva para siempre y el visor contestando "ya
        # hay una lectura en curso" a cualquier intento posterior.
        if now > r.get("vence", now + MIN_OPERATION_TIMEOUT_S):
            self.config_read_finish("failed",
                                    "sin completar dentro de su plazo")
            return
        if now < r["next_ms"]:
            return
        # Cuándo se le puede hablar lo decide su clase, igual que en la
        # escritura. La ventana solo existe para la clase A; aplicársela a un
        # nodo de clase C, cuya marca de "oído" puede no existir todavía,
        # bloqueaba la lectura entera antes de empezar.
        if not self._can_transmit_to_node(r, now):
            return
        if self._node_receive_class(r["origin"]) == "A":
            last_heard_at = r.get("heard_ms", 0.0)
            if now > last_heard_at + CFG_QUIET_DELAY_S + CFG_GET_RETRY_S:
                return

        if r["tries"] >= CFG_GET_MAX_TRIES:
            self.config_read_finish("failed",
                                    f"el nodo no completó la subida en "
                                    f"{CFG_GET_MAX_TRIES} peticiones")
            return

        # Mapa de lo que YA se tiene: el nodo sube solo el resto.
        mask = 0
        for idx in r["frags"]:
            mask |= 1 << idx
        query = None
        if backup:
            try:
                from node_remote_backup import radio_preparation
                with radio_preparation():
                    query = mesh_config.backup_query(self, backup, r['req'], mask)
                if query is None:
                    raise ValueError('config_backup_query_unavailable')
            except (ValueError, sqlite3.Error) as error:
                cause = _radio_storage_error(error)
                if is_busy(cause):
                    raise cause
                self.config_read_finish('failed', '')
                return
        frame = protocol.build_config_get(
            r["origin"], self._config_hop(r["origin"]), r["req"], mask,
            self._next_gw_seq(), self.net_id, self.max_ttl,
            self.sec_key, self._gw_sec_ts(), backup_query=query)
        destination = {'expected_destination_uid': backup[0].device_uid} if backup else {}
        if self._tx(frame, **destination) is False:
            if backup:
                r['next_ms'] = now + 1
            return
        r["tries"] += 1
        r["next_ms"] = now + CFG_GET_RETRY_S
        if not backup:
            LOG.info("event=config_read.request origin=%d attempt=%d fragments_received=%d",
                     r["origin"], r["tries"], len(r["frags"]))

    def config_on_data(self, parsed: dict) -> None:
        """Un fragmento del config que sube el nodo."""
        r = self.cfg_rx
        if (r is None or not r["tries"] or parsed["origin_id"] != r["origin"]
                or parsed["cfg_req"] != r["req"]):
            return
        backup = r.get('backup')
        if backup and parsed.get('device_uid') != backup[0].device_uid:
            return
        # Los duplicados no aplazan el reintento. El plazo total de la lectura se mantiene.
        if parsed["cfg_idx"] not in r["frags"]:
            r["next_ms"] = time.monotonic() + CFG_GET_RETRY_S
        if backup:
            try:
                sealed = mesh_config.add_backup_fragment(r, parsed['cfg_idx'], parsed['cfg_total'],
                    parsed['cfg_offset'], parsed['cfg_chunk'], CFG_FRAG_BYTES)
            except ValueError:
                self.config_read_finish('failed', '')
            else:
                if sealed is not None:
                    self.cfg_rx = None
                    mesh_config.finish_backup_query(self, backup, r['req'], sealed)
            return
        if (not 1 <= parsed["cfg_total"] <= 32 or not 0 <= parsed["cfg_idx"] < parsed["cfg_total"]
                or r["total"] not in (0, parsed["cfg_total"])):
            self.config_read_finish("failed", "Recuento de fragmentos de configuración inválido")
            return
        r["total"] = parsed["cfg_total"]
        r["frags"][parsed["cfg_idx"]] = (parsed["cfg_offset"],
                                         bytes(parsed["cfg_chunk"]))
        self.buf.config_read_progress(r["read_id"], len(r["frags"]), r["total"])
        LOG.info("event=config_read.fragment origin=%s fragment=%d total=%d bytes=%d",
                 protocol.addr_name(parsed["origin_id"]),
                 parsed["cfg_idx"], r["total"], len(parsed["cfg_chunk"]))

        if r["total"] == 0 or len(r["frags"]) < r["total"]:
            return

        # Completo: se ensambla por desplazamiento, no por orden de llegada.
        tam = max(off + len(ch) for off, ch in r["frags"].values())
        buf = bytearray(tam)
        for off, ch in r["frags"].values():
            buf[off:off + len(ch)] = ch
        config_text = bytes(buf).decode("utf-8", errors="replace")

        # La integridad de cada trama ya la garantizan su CRC16 y su MIC, así
        # que aquí basta con comprobar que el conjunto es un JSON entero: si
        # faltara o sobrara algo, no parsearía.
        try:
            config_text = mesh_config.read_public_config(config_text)
        except ValueError:
            self.config_read_finish("failed", "El nodo devolvió una configuración inválida.")
            return
        self.config_read_finish("done", f"{tam} B en {r['total']} fragmentos",
                                config=config_text)

    def config_read_finish(self, state: str, detail: str,
                           config: str | None = None) -> None:
        if self.cfg_rx is None:
            return
        if backup := self.cfg_rx.get('backup'):
            request_id = self.cfg_rx['req']
            self.cfg_rx = None
            mesh_config.finish_backup_query(self, backup, request_id)
            return
        self.buf.config_read_state(self.cfg_rx["read_id"], state,
                                   config=config, detail=detail)
        LOG.info("event=config_read.completed origin=%d state=%s detail=%s",
                 self.cfg_rx["origin"], state, detail)
        self.cfg_rx = None

    # ----- Ventana de silencio (frame-format.md §19) -----

    def quiet_start(self, duration_s: int, lead_time_s: float = QUIET_LEAD_S) -> dict:
        """Fija el plazo de silencio con margen para transmitir el anuncio por varios saltos."""
        duration_s = int(duration_s)
        if not 1 <= duration_s <= QUIET_MAX_S:
            return {"error": f"duración fuera de 1-{QUIET_MAX_S} s"}
        if not self._clock_ok():
            return {"error": "el gateway no tiene hora sincronizada"}
        wall_now = int(time.time())

        # Durante esta ventana se siguen tomando muestras. El plazo se limita por
        # el intervalo observado para evitar que se llene la cola de los nodos.
        telemetry_interval_s = None
        if self.buf is not None:
            try:
                telemetry_interval_s = self.buf.telemetry_interval_s()
            except Exception:                        # noqa: BLE001
                telemetry_interval_s = None
        if telemetry_interval_s is None:
            telemetry_interval_s = DEFAULT_QUIET_TELEMETRY_INTERVAL_S
        max_quiet_duration_s = int(QUIET_USABLE_OUTBOX_SLOTS * telemetry_interval_s)
        if duration_s > max_quiet_duration_s:
            LOG.info("event=quiet_window.clamped requested_s=%d applied_s=%d "
                     "sample_period_s=%.0f",
                     duration_s, max_quiet_duration_s, telemetry_interval_s)
            duration_s = max(1, max_quiet_duration_s)

        self.quiet = {
            "desde": wall_now + int(lead_time_s),
            "dur": duration_s,
            "next_ms": 0.0,
            "anuncios": 0,
        }
        LOG.info("event=quiet_window.scheduled duration_s=%d starts_in_s=%.0f",
                 duration_s, lead_time_s)
        return {"desde": self.quiet["desde"], "duracion_s": duration_s,
                "empieza_en_s": int(lead_time_s)}

    def _begin_quiet_request(self) -> None:
        request = self.buf.quiet_req_next()
        if request is None:
            return
        identifier = request["id"]
        if request["state"] == "running":
            # Tras un reinicio no consta qué nodos recibieron el anuncio. Se
            # respeta el plazo máximo original sin volver a emitir la orden.
            deadline = request["updated_ts"] + QUIET_LEAD_S + request["duration_s"]
            if self._clock_ok() and time.time() >= deadline:
                self.buf.quiet_req_state(identifier, "failed", "Se interrumpió el seguimiento de la ventana.")
                LOG.warning("event=quiet_window.failed id=%d reason=interrupted", identifier)
            return
        result = self.quiet_start(request["duration_s"])
        if "error" in result:
            self.buf.quiet_req_state(identifier, "failed", result["error"])
            LOG.warning("event=quiet_window.failed id=%d reason=not_scheduled", identifier)
            return
        self.quiet["request_id"] = identifier
        try:
            self.buf.quiet_req_state(
                identifier, "running",
                f"{result['duracion_s']} s, empieza en {result['empieza_en_s']} s")
        except sqlite3.Error:
            # Todavía no se ha emitido el primer anuncio.
            self.quiet = None
            raise

    def quiet_tick(self, now: float) -> None:
        """Repite el anuncio antes del inicio y cierra la solicitud al terminar el plazo."""
        busy = getattr(self, "_firmware_network_busy", False)
        if self.quiet is None and self.buf is not None and not busy:
            self._begin_quiet_request()
        if self.quiet is None:
            return
        wall_now = int(time.time())
        if wall_now >= self.quiet["desde"] + self.quiet["dur"]:
            identifier = self.quiet.get("request_id")
            announcements = self.quiet["anuncios"]
            if identifier is not None:
                if announcements:
                    self.buf.quiet_req_state(identifier, "done")
                else:
                    self.buf.quiet_req_state(identifier, "failed", "No se pudo transmitir el anuncio.")
            if announcements:
                LOG.info("event=quiet_window.completed id=%s announcements=%d", identifier, announcements)
            else:
                LOG.warning("event=quiet_window.failed id=%s reason=no_announcement", identifier)
            self.quiet = None
            return
        if busy or wall_now >= self.quiet["desde"]:
            return
        if now < self.quiet["next_ms"]:
            return

        frame = protocol.build_quiet(
            self.quiet["desde"], self.quiet["dur"], self._next_gw_seq(),
            self.net_id, self.max_ttl, self.sec_key, self._gw_sec_ts())
        if self._tx(frame) is False:
            return
        self.quiet["anuncios"] += 1
        self.quiet["next_ms"] = now + QUIET_ANNOUNCE_S

    def _firmware_transfer_window_open(self, t: dict) -> bool:
        """Si la hora local cae dentro de la ventana de la tarea.

        Sin ventana definida, siempre. Con `hour_from` mayor que `hour_to` la
        ventana cruza medianoche, que es el caso normal de una actualización
        nocturna (de 23 a 6).
        """
        window_start_hour, window_end_hour = t.get("hour_from"), t.get("hour_to")
        if window_start_hour is None or window_end_hour is None or window_start_hour == window_end_hour:
            return True
        h = time.localtime().tm_hour
        return window_start_hour <= h < window_end_hour if window_start_hour < window_end_hour else (h >= window_start_hour or h < window_end_hour)

    # ----- Difusión de firmware (spec §20) -----
    #
    # La máquina tiene cuatro estados y el orden importa:
    #
    #   offering   se anuncia repetido durante un margen, para que el anuncio
    #              recorra la malla antes de que empiece a salir imagen.
    #   sending    se emite bloque a bloque: K originales y luego R mezclas.
    #   polling    se pregunta a cada nodo, de uno en uno, qué le falta.
    #   repairing  se reemite la unión de los huecos, y se vuelve a preguntar.
    #
    # De polling se sale a repairing si falta algo, o a done si no. El bucle
    # entre los dos es lo que garantiza que la transferencia termina, porque
    # ninguna cantidad de corrección lo garantiza por sí sola (§20.5).

    def bcast_start(self, op: dict, now: float) -> None:
        import firmware_release

        try:
            with open(op["path"], "rb") as fh:
                self.bcast_img = fh.read(firmware_release.MAX_ARTIFACT_BYTES + 1)
        except OSError as e:
            self.buf.bcast_state(op["id"], "failed", f"no se pudo leer: {e}")
            return
        if len(self.bcast_img) != op["total_len"] or hashlib.sha256(self.bcast_img).hexdigest() != op["sha256"]:
            self.buf.bcast_state(op["id"], "failed", "el binario no coincide con la imagen encolada")
            self.bcast_img = None
            return
        if not firmware_release.verify(self.bcast_img):
            self.buf.bcast_state(op["id"], "failed", "firmware_release_signature_invalid")
            self.bcast_img = None
            return

        F = protocol.BCAST_FRAG_BYTES
        n_orig = (op["total_len"] + F - 1) // F
        target_origin = op.get("target")
        self.bcast = {
            "op": op,
            # A quién va. None es toda la red; un identificador, a ese nodo.
            "dest": target_origin if target_origin else protocol.ADDR_BROADCAST,
            "hop":  self._config_hop(target_origin) if target_origin else protocol.ADDR_BROADCAST,
            # Con destino concreto se espera su aceptación antes de emitir
            # la imagen. El nodo responde antes de recibir los fragmentos.
            "acept": target_origin is None,
            "ofertas": 0,
            "n_orig": n_orig,
            "n_blocks": (n_orig + op["block_k"] - 1) // op["block_k"],
            "toa_ms": protocol.toa_ms((protocol.SEC_OVERHEAD if self.sec_key else protocol.OVERHEAD) + 6 + F,
                                      self.sf, self.bw_khz),
            "cola": [],          # índices por emitir en esta pasada
            "next_ms": 0.0,
            "hasta": now + BCAST_OFFER_LEAD_S,
            "poll": [],          # nodos por preguntar
            "poll_hasta": 0.0,
        }
        self.bcast["gap_s"] = self._bcast_gap_s(self.bcast["toa_ms"])
        self.bcast["base_gap_s"] = self.bcast["gap_s"]
        self.bcast["pace_auto"] = FORCED_BROADCAST_GAP_S <= 0
        # Marca para medir la pasada: órdenes escritas y emisiones confirmadas
        # por el módulo de radio LoRa al empezar. La diferencia entre los dos incrementos al
        # cerrar dice cuántas órdenes no llegaron a salir por antena.
        self.bcast["marca_ord"] = self.radio_tx_commands
        self.bcast["marca_air"] = self.radio_reported_tx_total
        self.bcast["marca_ord_c"] = self.radio_control_tx_commands
        self.bcast["marca_air_c"] = self.radio_control_frames
        self.bcast["t0"] = now
        # Primera pasada: la imagen entera, originales y mezclas, en el orden
        # en que el nodo los espera (bloque a bloque, para que solo tenga que
        # tener abierto uno cada vez).
        self.bcast["cola"] = self._full_broadcast_queue()
        # El estado se escribe en los DOS sitios. `op` es la fila tal como
        # estaba en la base al recogerla, y `bcast_tick` decide qué hacer
        # mirando `op["state"]`, no la base. Actualizar solo la base dejaba la
        # memoria con el estado viejo, y si ese estado no era ninguna de las
        # fases conocidas el tick no encontraba rama: ni emitía, ni contaba
        # ofertas, ni llegaba nunca a rendirse, y la operación se quedaba
        # ocupando el canal en silencio.
        op["state"] = "offering"
        self.buf.bcast_state(op["id"], "offering",
                             f"anunciando durante {BCAST_OFFER_LEAD_S:.0f} s")
        LOG.info("event=firmware_broadcast.started id=%d version=%s bytes=%d source_fragments=%d blocks=%d",
                 op["id"], op["version"], op["total_len"], n_orig,
                 self.bcast["n_blocks"])
        # El hueco se registra porque ahora es un valor calculado y no una
        # constante: sin verlo en el log no hay forma de saber con qué separación
        # corrió una tanda, que es justo el número que se está midiendo.
        LOG.info("event=firmware_broadcast.timing id=%d airtime_ms=%d gap_ms=%.0f%s",
                 op["id"], self.bcast["toa_ms"], self.bcast["gap_s"] * 1000.0,
                 " (forzado)" if FORCED_BROADCAST_GAP_S > 0 else "")

    def _bcast_gap_s(self, toa_frag_ms: int) -> float:
        """Separación entre inicios de fragmentos, incluida la ventana RX."""
        uplink_ms = protocol.toa_ms(BCAST_GAP_UPLINK_BYTES, self.sf, self.bw_khz)
        ack_ms = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + 3, self.sf, self.bw_khz)
        tsym_ms = float(1 << self.sf) / self.bw_khz
        receive_window_ms = max(toa_frag_ms, 2 * uplink_ms + ack_ms +
                         TX_RECEIVE_GUARD_S * 1000 + BCAST_GAP_MARGIN_SYM * tsym_ms)
        minimum = (toa_frag_ms + receive_window_ms) / 1000.0
        return max(minimum, FORCED_BROADCAST_GAP_S)

    def _full_broadcast_queue(self) -> list:
        b = self.bcast
        op, n = b["op"], b["n_orig"]
        K, R = op["block_k"], op["block_r"]
        fragment_queue = []
        for blk in range(b["n_blocks"]):
            for j in range(K):
                i = blk * K + j
                if i < n:
                    fragment_queue.append(i)
            for p in range(R):
                fragment_queue.append(n + blk * R + p)
        return fragment_queue

    def _bcast_payload(self, index: int) -> bytes:
        """Los bytes del fragmento `index`, original o mezcla."""
        b = self.bcast
        op, n, F = b["op"], b["n_orig"], protocol.BCAST_FRAG_BYTES
        if index < n:
            return self.bcast_img[index * F:(index + 1) * F]
        p = index - n
        blk, pi = p // op["block_r"], p % op["block_r"]
        # Las mezclas de un bloque se calculan una vez y se guardan mientras
        # ese bloque se emite: recalcularlas por fragmento serían 128 XOR de
        # 160 bytes por trama, y el Pi Zero no va sobrado.
        if b.get("par_blk") != blk:
            b["par_blk"] = blk
            b["par"] = protocol.bcast_parity(self.bcast_img, blk, op["xfer"],
                                             op["block_k"], op["block_r"])
        return b["par"][pi]

    def campaign_allows(self, bid, installing=False):
        import firmware_schedule
        import firmware_network
        try:
            if firmware_network.owns(self.buf.conn,bid):
                return False
            return firmware_schedule.allowed(self.buf.conn, bid, installing)
        except (ValueError, sqlite3.Error):
            LOG.exception('event=firmware_campaign.guard_failed')
            return False

    def bcast_tick(self, now: float) -> None:
        if getattr(self, '_firmware_network_busy', False):
            return
        if getattr(self, '_cellular_config', None):
            return
        if self.buf is None:
            return
        self._identity_operations_blocked()
        if self.bcast is None:
            # La entrega anterior conserva el turno hasta solicitar su instalación.
            if self.buf.conn.execute(
                    "SELECT 1 FROM fw_bcast WHERE state='ready' AND auto_install=1 LIMIT 1").fetchone():
                self.ota_auto_tick()
            if self.buf.ota_blocks_radio(lambda bid: self.campaign_allows(bid, installing=True)) or self.ota_check_jobs():
                return
            op = self.buf.bcast_active(self.campaign_allows)
            if op is not None:
                if self.campaign_allows(op["id"]):
                    self.bcast_start(op, now)
            return

        broadcast = self.bcast
        op = broadcast["op"]

        # El visor registra la cancelación en la base de datos. Se consulta
        # incluso fuera de la ventana para liberar la radio a tiempo.
        if now - broadcast.get("chk", 0.0) >= 5.0:
            storage_row = self.buf.conn.execute(
                "SELECT state FROM fw_bcast WHERE id = ?",
                (op["id"],)).fetchone()
            broadcast["chk"] = now
            if storage_row is not None and storage_row[0] == "cancelled":
                LOG.info("event=firmware_broadcast.cancelled id=%d source=web", op["id"])
                self.bcast = None
                self.bcast_img = None
                return

        if not self.campaign_allows(op["id"]):
            # Al recuperar la conexión se consulta el mapa del nodo antes
            # de reparar. La espera no consume el plazo de radio.
            self.bcast = None
            self.bcast_img = None
            return

        # La pausa programada conserva el progreso y el turno de la imagen.
        if not self._firmware_transfer_window_open(op):
            if not broadcast.get("fuera_avisado"):
                broadcast["fuera_avisado"] = True
                LOG.info("event=firmware_broadcast.paused id=%d reason=outside_window "
                         "window_start=%02d:00 window_end=%02d:00", op["id"],
                         op["hour_from"], op["hour_to"])
                self.buf.bcast_state(
                    op["id"], op["state"],
                    f"esperando a la ventana de {op['hour_from']:02d}:00 "
                    f"a {op['hour_to']:02d}:00")
            return
        if broadcast.get("fuera_avisado"):
            broadcast["fuera_avisado"] = False
            LOG.info("event=firmware_broadcast.resumed id=%d reason=inside_window", op["id"])

        state = op["state"]

        if state == "offering":
            self._advance_broadcast_offer(broadcast, now)
            return
        if state in ("sending", "repairing"):
            self._send_broadcast_fragment(broadcast, now)
            return
        if state == "polling":
            self._poll_broadcast(broadcast, now)
            return

        # Una fase desconocida no debe bloquear el resto de la cola.
        LOG.warning("event=firmware_broadcast.released id=%d reason=unknown_state state=%s",
                    op["id"], state)
        self.buf.bcast_state(op["id"], "failed",
                             f"estado interno inesperado: {state}")
        self.bcast = None
        self.bcast_img = None

    def _advance_broadcast_offer(self, broadcast: dict, now: float) -> None:
        op = broadcast["op"]
        # La difusión abierta espera a que el anuncio recorra la malla.
        # Una oferta dirigida necesita la aceptación del destinatario.
        directed = broadcast["dest"] != protocol.ADDR_BROADCAST

        if directed and broadcast["acept"]:
            is_ready = True
        elif directed:
            if broadcast["ofertas"] >= BCAST_OFFER_MAX_TRIES:
                self.buf.bcast_state(op["id"], "failed",
                                     f"el nodo {broadcast['dest']} no respondió a "
                                     f"{BCAST_OFFER_MAX_TRIES} ofertas")
                self.bcast = None
                self.bcast_img = None
                return
            is_ready = False
        else:
            is_ready = now >= broadcast["hasta"]

        if is_ready and directed and not broadcast.get("mapa_inicial"):
            broadcast["mapa_inicial"] = True
            broadcast["consulta_inicial"] = True
            broadcast["cola"] = []
            op["state"] = "sending"
            return

        if is_ready:
            op["state"] = "sending"
            self.buf.bcast_state(op["id"], "sending",
                                 f"pasada {op['pass_no'] + 1}")
            return

        if now < broadcast["next_ms"]:
            return
        if self._tx(protocol.build_fw_bcast_offer(
                op["xfer"], op["total_len"], bytes.fromhex(op["sha256"]),
                op["version"], self._next_gw_seq(), self.net_id, self.max_ttl,
                self.sec_key, self._gw_sec_ts(),
                op["block_k"], op["block_r"], broadcast["dest"], broadcast["hop"])) is False:
            return
        broadcast["next_ms"] = now + BCAST_OFFER_EVERY_S
        broadcast["ofertas"] += 1

    def _send_broadcast_fragment(self, broadcast: dict, now: float) -> None:
        op = broadcast["op"]
        state = op["state"]
        if not broadcast["cola"]:
            self.buf.bcast_maps_clear(op["id"])
            broadcast["mapa_rx"] = {}
            broadcast["poll"] = [op["target"]] if op.get("target") else self._broadcast_nodes()
            # Un nodo sin respuesta también cuenta al evaluar la pasada.
            broadcast["preguntados"] = list(broadcast["poll"])
            broadcast["poll_hasta"] = 0.0
            op["state"] = "polling"
            self.buf.bcast_state(op["id"], "polling",
                                 f"preguntando a {len(broadcast['poll'])} nodo(s)")
            return
        if now < broadcast["next_ms"]:
            return
        # Tras un acuse o un anuncio, el receptor necesita tiempo para volver a escuchar.
        if now < self.radio_tx_available_at:
            return
        # La difusión reserva tiempo de aire para BEACON, ACK y WELCOME.
        reserved_airtime_ms = self.duty.limit_ms * FW_RESERVE_PCT
        # La difusión ordinaria nunca dispone de una reserva confirmada de toda la red.
        if not self.duty.fits(
                now, broadcast["toa_ms"], headroom_ms=reserved_airtime_ms):
            broadcast["budget_waiting"] = True
            if now >= broadcast.get("budget_status_at", 0):
                self.buf.bcast_state(op["id"], state,
                    f"Esperando presupuesto de radio; quedan {len(broadcast['cola'])} fragmentos por emitir en esta pasada")
                broadcast["budget_status_at"] = now + 5.0
            broadcast["next_ms"] = now + 1.0
            return
        if now < self.bulk_tx_available_at:
            return      # hueco del eco del beacon
        index = broadcast["cola"][0]
        if self._tx(protocol.build_fw_bcast_data(
                op["xfer"], index, self._bcast_payload(index),
                self._next_gw_seq(), self.net_id, self.max_ttl,
                self.sec_key, self._gw_sec_ts(), broadcast["dest"], broadcast["hop"])) is False:
            return
        broadcast["cola"].pop(0)
        if index < broadcast["n_orig"]:
            broadcast["sent_originals"] = broadcast.get("sent_originals", 0) + 1
        # La espera solo comienza si la radio acepta el envío.
        broadcast["next_ms"] = time.monotonic() + broadcast["gap_s"]
        broadcast["hechos"] = broadcast.get("hechos", 0) + 1
        resumed = broadcast.pop("budget_waiting", False)
        if resumed and state == "sending":
            self.buf.bcast_state(op["id"], state, "Envío en curso")
        if state == "repairing" and (resumed or now >= broadcast.get("progress_at", 0) or not broadcast["cola"]):
            total = broadcast.get("repair_total", len(broadcast["cola"]) + 1)
            self.buf.bcast_state(op["id"], "repairing",
                f"Pasada {op.get('pass_no', 0) + 1}: reenviados {total - len(broadcast['cola'])} "
                f"de {total} fragmentos; recepción pendiente de comprobar")
            broadcast["progress_at"] = now + 5.0
        if state == "sending" and (broadcast["hechos"] % 32 == 0 or not broadcast["cola"]):
            self.buf.bcast_progress(
                op["id"], min(op["total_len"],
                              broadcast.get("sent_originals", 0) * protocol.BCAST_FRAG_BYTES))

    def _poll_broadcast(self, broadcast: dict, now: float) -> None:
        op = broadcast["op"]
        if broadcast["poll"] and now >= broadcast["poll_hasta"]:
            node_origin = broadcast["poll"][0]
            if self._tx(protocol.build_fw_bcast_poll(
                    node_origin, self._config_hop(node_origin), op["xfer"],
                    self._next_gw_seq(), self.net_id, self.max_ttl,
                    self.sec_key, self._gw_sec_ts())) is False:
                return
            broadcast["poll"].pop(0)
            broadcast["poll_hasta"] = now + BCAST_POLL_WAIT_S
            return
        if broadcast["poll"] or now < broadcast["poll_hasta"]:
            return
        self._finish_broadcast_pass(now)

    def _broadcast_nodes(self) -> list:
        """A quién se le pregunta: los nodos vistos por radio últimamente."""
        storage_rows = self.buf.conn.execute(
            """SELECT s.origin FROM node_status s
                LEFT JOIN node_catalog k ON k.origin_id=s.origin
                WHERE s.origin BETWEEN 1 AND 254
                  AND (k.fw_version IS NULL OR k.fw_version != ?)
                  AND last_seen > ? ORDER BY origin""",
            (self.bcast["op"]["version"] if self.bcast else "",
             time.time() - BCAST_NODE_SEEN_S,)).fetchall()
        return [int(f[0]) for f in storage_rows]

    def _bcast_balance(self, now: float) -> None:
        """Qué se ordenó, qué salió por antena y cuánto se tardó.

        Las tres cifras juntas, porque por separado no dicen nada. Si las
        órdenes y las emisiones cuadran, lo que se pierda se pierde en el aire
        o en el nodo; si no cuadran, el enlace con el módulo de radio LoRa es el cuello de
        botella y el hueco entre tramas está por debajo de lo que aguanta.
        """
        b = self.bcast
        if b is None or "marca_ord" not in b:
            return
        ordered_frames = self.radio_tx_commands - b["marca_ord"]
        transmitted_frames  = self.radio_reported_tx_total - b["marca_air"]
        ordered_control_frames     = self.radio_control_tx_commands - b["marca_ord_c"]
        transmitted_control_frames     = self.radio_control_frames - b["marca_air_c"]
        elapsed_s  = now - b["t0"]
        LOG.info("event=firmware_broadcast.summary id=%d commands_written=%d commands_sent=%d "
                 "commands_pending=%d elapsed_s=%.0f ms_per_command=%.0f",
                 b["op"]["id"], ordered_frames, transmitted_frames, ordered_frames - transmitted_frames,
                 elapsed_s, 1000.0 * elapsed_s / max(ordered_frames, 1))
        # Y el desglose que decide el caso del beacon perdido: si el control se
        # escribe y no sale, el problema es el enlace con el módulo de radio LoRa; si sale y
        # el nodo no lo oye, el problema está en el aire o en el receptor.
        LOG.info("event=firmware_broadcast.control_summary id=%d commands_written=%d "
                 "commands_sent=%d commands_pending=%d",
                 b["op"]["id"], ordered_control_frames, transmitted_control_frames, ordered_control_frames - transmitted_control_frames)
        b["marca_ord"] = self.radio_tx_commands
        b["marca_air"] = self.radio_reported_tx_total
        b["marca_ord_c"] = self.radio_control_tx_commands
        b["marca_air_c"] = self.radio_control_frames
        b["t0"] = now

    def _finish_broadcast_pass(self, now: float) -> None:
        """Junta los mapas y decide: reemitir la unión, o dar por terminado."""
        b, op = self.bcast, self.bcast["op"]
        self._bcast_balance(now)
        fragment_maps = self.buf.bcast_maps(op["id"])
        n = b["n_orig"]
        union = set()
        for m in fragment_maps:
            bits = m["bits"]
            for i in range(n):
                if i >> 3 >= len(bits) or not ((bits[i >> 3] >> (i & 7)) & 1):
                    union.add(i)

        initial_pass = b.get("consulta_inicial", False)
        pass_number = op["pass_no"] + (0 if initial_pass else 1)
        if not fragment_maps:
            # Nadie ha contestado. Antes de dar por perdida una imagen que ya
            # está emitida entera, se vuelve a preguntar: lo que falta puede ser
            # solo la trama del mapa, no la entrega.
            b["rondas"] = b.get("rondas", 0) + 1
            if b["rondas"] < BROADCAST_POLL_ROUNDS:
                LOG.info("event=firmware_broadcast.map_retry id=%d round=%d total_rounds=%d",
                         op["id"], b["rondas"] + 1, BROADCAST_POLL_ROUNDS)
                b["poll"] = ([op["target"]] if op.get("target")
                             else self._broadcast_nodes())
                b["poll_hasta"] = 0.0
                return
            if initial_pass:
                b["consulta_inicial"] = False
                b["rondas"] = 0
                b["cola"] = self._full_broadcast_queue()
                b["next_ms"] = 0.0
                op["state"] = "sending"
                self.buf.bcast_state(op["id"], "sending", "sin mapa inicial; envío completo")
                return
            self.buf.bcast_state(op["id"], "failed",
                                 f"ningún nodo respondió al mapa tras "
                                 f"{BROADCAST_POLL_ROUNDS} rondas")
            self.bcast = None
            self.bcast_img = None
            LOG.warning("event=firmware_broadcast.abandoned id=%d reason=no_responses", op["id"])
            return
        b["rondas"] = 0
        b["consulta_inicial"] = False
        if initial_pass and len(union) == n:
            b["cola"] = self._full_broadcast_queue()
            b["next_ms"] = 0.0
            op["state"] = "sending"
            self.buf.bcast_state(op["id"], "sending", "recepción nueva; envío completo")
            return
        self.buf.bcast_progress(op["id"], op["total_len"])
        if initial_pass:
            LOG.info("event=firmware_broadcast.resume_map id=%d missing=%d total=%d",
                     op["id"], len(union), n)

        # Quién fue preguntado y no dijo nada. No es lo mismo que un nodo con
        # huecos, y no se puede tratar igual: de uno que contesta se sabe qué
        # le falta y se le reemite; de uno callado no se sabe nada, ni siquiera
        # si llegó a enterarse del anuncio.
        #
        # Antes ni se miraba. La unión de lo que falta se calculaba solo sobre
        # los mapas recibidos, así que un nodo silencioso no contaba como
        # incompleto: desaparecía de la cuenta y la difusión se declaraba un
        # éxito. Con un solo nodo era invisible; se vio el 2-ago-2026 a la
        # primera difusión con dos, cuando el supernodo no contestó y la
        # operación se cerró como "completa en 1 nodo(s)".
        respondieron = {m["node_id"] for m in fragment_maps}
        silent_nodes = [x for x in b.get("preguntados", []) if x not in respondieron]

        if not union and not silent_nodes:
            self.buf.bcast_state(op["id"], "ready",
                                 f"{len(fragment_maps)} nodo(s) con la imagen completa",
                                 pass_no=pass_number)
            self.bcast = None
            self.bcast_img = None
            LOG.info("event=firmware_broadcast.complete id=%d nodes=%d passes=%d",
                     op["id"], len(fragment_maps), pass_number)
            return

        if not union and silent_nodes:
            # Los que contestaron la tienen entera, así que reemitir no
            # arreglaría nada: lo que falta no es imagen, es respuesta. Se
            # cierra diciendo a quién hay que mirar, en vez de callarlo.
            silent_node_list = ", ".join(str(x) for x in silent_nodes)
            self.buf.bcast_state(
                op["id"], "ready",
                f"{len(fragment_maps)} nodo(s) con la imagen completa; "
                f"sin respuesta de: {silent_node_list}", pass_no=pass_number)
            self.bcast = None
            self.bcast_img = None
            LOG.warning("event=firmware_broadcast.partial id=%d complete_nodes=%d "
                        "nodes_without_map=%d missing_nodes=%s",
                        op["id"], len(fragment_maps), len(silent_nodes), silent_node_list)
            return
        if pass_number >= BCAST_MAX_PASSES:
            complete_nodes = sum(1 for m in fragment_maps if m['missing'] == 0)
            result_state = "ready" if op.get("target") is None and complete_nodes else "failed"
            self.buf.bcast_state(
                op["id"], result_state,
                f"{len(union)} fragmento(s) sin entregar tras {pass_number} pasadas; "
                f"los nodos incompletos necesitan entrega individual",
                pass_no=pass_number)
            LOG.warning("event=firmware_broadcast.incomplete id=%d missing_fragments=%d passes=%d complete_nodes=%d",
                        op["id"], len(union), pass_number, complete_nodes)
            self.bcast = None
            self.bcast_img = None
            return

        sent = b.pop("sent_originals", 0)
        if op.get("target") and b.get("pace_auto", True) and sent and len(union) / sent > 0.20:
            base_gap = b.get("base_gap_s", b["gap_s"])
            b["gap_s"] = min(base_gap * 4, b["gap_s"] * 1.5)
            LOG.info("event=firmware_broadcast.pacing id=%d missing=%d sent=%d gap_ms=%.0f",
                     op["id"], len(union), sent, b["gap_s"] * 1000)

        # Reparación: solo originales. Una mezcla perdida no se echa de menos,
        # se sustituye por el original que iba a rellenar (§20.9).
        b["cola"] = sorted(union)
        b["repair_total"] = len(union)
        b["progress_at"] = 0.0
        b["next_ms"] = 0.0
        op["pass_no"] = pass_number
        op["state"] = "repairing"
        self.buf.bcast_state(op["id"], "repairing",
                             f"pasada {pass_number + 1}: {len(union)} fragmento(s)",
                             pass_no=pass_number)
        LOG.info("event=firmware_broadcast.retransmit id=%d missing_fragments=%d nodes=%d",
                 op["id"], len(union), len(fragment_maps))

    def ota_check_jobs(self):
        """Conserva las consultas en espera sin reservarles el turno de radio."""
        rows = self.buf.conn.execute("""SELECT c.id,c.bcast_id,c.origin,b.xfer,b.state,
                EXISTS(SELECT 1 FROM fw_bcast_install i WHERE i.bcast_id=b.id
                       AND i.origin=c.origin AND i.state IN ('pending','installing'))
            FROM fw_check c JOIN fw_bcast b ON b.id=c.bcast_id
            WHERE c.state IN ('pending','checking') ORDER BY c.id""").fetchall()
        eligible = []
        for row in rows:
            if self.campaign_allows(row[1], installing=row[4] == 'install_req'):
                eligible.append(row)
            else:
                # Al reanudar se consulta un mapa nuevo. La espera no consume
                # reintentos ni reutiliza una comprobación anterior a la pausa.
                getattr(self, '_install_image_checks', {}).pop((row[1], row[2]), None)
        return eligible

    def ota_check_tick(self, now: float) -> None:
        if getattr(self,'_firmware_network_busy',False):
            return
        row = next((row for row in self.ota_check_jobs()
                    if row[4] not in ('install_req','installing') and not row[5]), None)
        if row is None:
            return
        self._install_image_ready(row[1], row[2], row[3], now)

    def ota_auto_tick(self) -> None:
        if (self.buf.ota_blocks_radio(lambda bid: self.campaign_allows(bid, installing=True))
                or getattr(self, 'bcast', None) is not None or self.ota_check_jobs()):
            return
        # No se reserva el turno de escritura si no hay ninguna instalación que atender.
        if not self.buf.conn.execute("""SELECT 1 FROM fw_bcast WHERE auto_install=1
                AND state IN ('ready','failed','cancelled','done') LIMIT 1""").fetchone():
            return
        # El permiso corresponde a una sola operación y se consume al enviar la orden.
        with self.buf.conn:
            self.buf.conn.execute("""UPDATE fw_bcast SET auto_install=0
                WHERE auto_install=1 AND state IN ('failed','cancelled','done')""")
            rows = self.buf.conn.execute("""SELECT b.id FROM fw_bcast b
                JOIN fw_bcast_map m ON m.bcast_id=b.id AND m.node_id=b.target
                WHERE b.state='ready' AND b.auto_install=1 AND m.missing=0 AND m.ts>=b.created_ts
                  AND NOT EXISTS(SELECT 1 FROM fw_bcast newer WHERE newer.id>b.id
                      AND newer.target=b.target)
                ORDER BY b.id""").fetchall()
            row = next((row for row in rows if self.campaign_allows(row[0], installing=True)), None)
            if row:
                self.buf.conn.execute("""UPDATE fw_bcast SET state='install_req',updated_ts=?,
                    detail='Comprobación automática de recepción y verificación antes de instalar'
                    WHERE id=? AND state='ready' AND auto_install=1""", (time.time(),row[0]))

    def _install_image_ready(self, bid, origin, xfer, now):
        checks = getattr(self, '_install_image_checks', None)
        if checks is None:
            checks = self._install_image_checks = {}
        key = (bid, origin)
        state = self.buf.conn.execute('SELECT state FROM fw_bcast WHERE id=?', (bid,)).fetchone()
        if not state or not self.campaign_allows(bid, installing=state[0] == 'install_req'):
            checks.pop(key, None)
            return None
        failed = self.buf.conn.execute("""SELECT 1 FROM fw_report r JOIN fw_bcast b
            ON r.sha256=b.sha256 AND r.xfer=b.xfer
            WHERE b.id=? AND r.origin=? AND r.phase=2 AND r.cause!=15""", (bid,origin)).fetchone()
        if failed:
            checks.pop(key,None)
            with self.buf.conn:
                self.buf.conn.execute("""INSERT INTO fw_check(bcast_id,origin,state,created_ts,updated_ts)
                    SELECT ?,?,'checking',?,? WHERE NOT EXISTS(SELECT 1 FROM fw_check
                        WHERE bcast_id=? AND origin=? AND state IN ('pending','checking'))""",
                    (bid,origin,time.time(),time.time(),bid,origin))
            self._ota_check_finish(bid, origin, 'verification_failed', 'La imagen no supera la verificación.')
            return False
        check = checks.get(key)
        if check is None:
            if self._tx(protocol.build_fw_bcast_poll(
                    origin, self._config_hop(origin), xfer, self._next_gw_seq(),
                    self.net_id, self.max_ttl, self.sec_key, self._gw_sec_ts())) is False:
                return None
            with self.buf.conn:
                self.buf.conn.execute("""INSERT INTO fw_check(bcast_id,origin,state,created_ts,updated_ts)
                    SELECT ?,?,'checking',?,? WHERE NOT EXISTS(SELECT 1 FROM fw_check
                        WHERE bcast_id=? AND origin=? AND state IN ('pending','checking'))""",
                    (bid,origin,time.time(),time.time(),bid,origin))
                self.buf.conn.execute("UPDATE fw_check SET state='checking' WHERE bcast_id=? AND origin=? AND state='pending'",(bid,origin))
            row = self.buf.conn.execute(
                "SELECT total_len FROM fw_bcast WHERE id=?", (bid,)).fetchone()
            check = checks[key] = {'xfer': xfer, 'start': now, 'parts': {},
                                   'count': (row[0] + 159) // 160, 'result': None, 'attempts': 1}
            return None
        result = check['result']
        automatic = self.buf.conn.execute(
            "SELECT auto_install FROM fw_bcast WHERE id=?", (bid,)).fetchone()[0]
        verified = self.buf.conn.execute("""SELECT 1 FROM fw_report r JOIN fw_bcast b
            ON r.xfer=b.xfer AND r.sha256=b.sha256
            WHERE b.id=? AND r.origin=? AND r.phase=2 AND r.cause=15""", (bid,origin)).fetchone()
        waiting_verification = result is True and automatic and not verified
        if result is None or waiting_verification:
            if now - check['start'] < BCAST_POLL_WAIT_S:
                return None
            if check['attempts'] < BROADCAST_POLL_ROUNDS:
                # Se conservan las partes válidas del mapa entre consultas.
                if self._tx(protocol.build_fw_bcast_poll(
                        origin, self._config_hop(origin), xfer, self._next_gw_seq(),
                        self.net_id, self.max_ttl, self.sec_key, self._gw_sec_ts())) is False:
                    return None
                check['attempts'] += 1
                check['start'] = now
                with self.buf.conn:
                    self.buf.conn.execute("""UPDATE fw_check SET detail=?,updated_ts=?
                        WHERE bcast_id=? AND origin=? AND state='checking'""",
                        (f"Comprobación automática: consulta {check['attempts']} de {BROADCAST_POLL_ROUNDS}.",
                         time.time(),bid,origin))
                LOG.info('event=firmware_broadcast.check_retry id=%d origin=%d attempt=%d',
                         bid,origin,check['attempts'])
                return None
        del checks[key]
        outcome = ('verification_pending' if waiting_verification else 'complete' if result is True
                   else 'incomplete' if result is False else 'no_response')
        detail = {'complete':'Recepción completa confirmada por el nodo.',
                  'incomplete':'El nodo confirma que faltan fragmentos. Se puede reanudar el envío.',
                  'verification_pending':'Recepción completa, pero no llegó la confirmación de verificación tras las consultas automáticas.',
                  'no_response':f'El nodo no completó el mapa tras {BROADCAST_POLL_ROUNDS} consultas automáticas. Se conserva el envío para volver a comprobarlo.'}[outcome]
        self._ota_check_finish(bid, origin, outcome, detail)
        return outcome == 'complete'

    def _ota_check_finish(self, bid, origin, result, detail):
        with self.buf.conn:
            self.buf.conn.execute("""UPDATE fw_check SET state=?,result=?,detail=?,updated_ts=?
                WHERE bcast_id=? AND origin=? AND state IN ('pending','checking')""",
                ('done' if result == 'complete' else 'failed',result,detail,time.time(),bid,origin))
        LOG.info('event=firmware_broadcast.check_result id=%d origin=%d result=%s', bid,origin,result)

    def _ota_check_detail(self, bid, origin):
        row = self.buf.conn.execute('SELECT detail FROM fw_check WHERE bcast_id=? AND origin=? ORDER BY id DESC LIMIT 1', (bid,origin)).fetchone()
        return row[0] if row else 'La imagen no supera la comprobación previa a instalar.'

    def _install_image_map(self, parsed):
        p = parsed['payload']
        if len(p) < 7:
            return
        xfer = int.from_bytes(p[:4], 'little')
        part, parts = p[4], p[5]
        if not parts or part >= parts:
            return
        for (bid, origin), check in getattr(self, '_install_image_checks', {}).items():
            if origin != parsed['origin_id'] or xfer != check['xfer']:
                continue
            nbytes = (check['count'] + 7) // 8
            if (parts != (nbytes + 159) // 160
                    or len(p[6:]) != min(160, nbytes - part * 160)):
                continue
            if check.get('expected_parts', parts) != parts:
                continue
            check['expected_parts'] = parts
            check['parts'][part] = bytes(p[6:])
            if len(check['parts']) != parts:
                continue
            bits = b''.join(check['parts'][i] for i in range(parts))
            missing = sum(1 for i in range(check['count'])
                          if i >> 3 >= len(bits) or not (bits[i >> 3] & (1 << (i & 7))))
            check['result'] = missing == 0
            self.buf.bcast_map_set(bid, origin, bits, missing)

    def bcast_install_tick(self, now: float) -> None:
        """Atiende la orden de instalar de un envío dirigido (§20.12).

        La orden viaja por la tabla, como en §18: el visor no habla por radio.
        Y la trama es la misma FW_INSTALL, porque instalar es instalar venga la
        imagen por donde venga: dos transportes, un solo camino de instalación.
        """
        if getattr(self,'_firmware_network_busy',False):
            return
        if self.buf is None:
            return
        self._identity_operations_blocked()
        if now - self._bcast_inst_chk < 2.0:
            return
        self._bcast_inst_chk = now
        self.ota_check_tick(now)
        self.ota_auto_tick()
        rows = self.buf.conn.execute(
            """SELECT id, xfer, sha256, target FROM fw_bcast
                WHERE state = 'install_req' AND target IS NOT NULL
             ORDER BY id DESC""").fetchall()
        storage_row = next((row for row in rows if self.campaign_allows(row[0], installing=True)), None)
        self._expire_broadcast_install(now)
        if storage_row is None:
            return
        bid, xfer, sha_hex, target_origin = storage_row
        if not self.campaign_allows(bid, installing=True):
            return
        ready = self._install_image_ready(bid, target_origin, xfer, now)
        if ready is None:
            return
        if not ready:
            with self.buf.conn:
                self.buf.conn.execute("UPDATE fw_bcast SET auto_install=0 WHERE id=?", (bid,))
            self.buf.bcast_state(bid, "failed", self._ota_check_detail(bid, target_origin))
            return
        try:
            check_node_requirements(self.buf.conn, sha_hex)
        except (UpdateError, OSError, ValueError):
            self.buf.bcast_state(bid, 'failed', 'update_dependency_required')
            return
        frame = protocol.build_fw_install(
                target_origin, self._config_hop(target_origin), xfer, bytes.fromhex(sha_hex),
                self._next_gw_seq(), self.net_id, self.max_ttl,
                self.sec_key, self._gw_sec_ts())
        if not self.buf.reserve_install(bid):
            return
        accepted = self._tx(frame) is not False
        self.buf.finish_install_dispatch(bid, accepted)
        if not accepted:
            return
        LOG.info("event=firmware_broadcast.install_sent id=%d origin=%d transfer_id=%08X",
                 bid, target_origin, xfer)

    def _expire_broadcast_install(self, now: float) -> None:
        """Conserva la confirmación pendiente si la imagen nueva está ejecutándose.

        Un registro posterior permite liberar otros nodos desde la API, pero
        no sustituye el veredicto de arranque. Sin ese registro, el plazo
        cierra la operación como fallida para permitir un intento nuevo.
        """
        storage_rows = self.buf.conn.execute(
            """SELECT b.id, b.target, b.version, k.fw_version, k.t_updated, b.updated_ts
                 FROM fw_bcast b
                 LEFT JOIN node_catalog k ON k.origin_id = b.target
                WHERE b.state = 'installing'
                  AND b.updated_ts < ?""",
            (time.time() - BROADCAST_INSTALL_RESULT_TIMEOUT_S,)).fetchall()
        for bid, target_origin, requested_version, reported_version, reported, requested in storage_rows:
            ok = bool(requested_version and "+" in requested_version and requested_version == reported_version
                      and reported is not None and requested is not None and reported >= requested)
            if ok:
                continue
            self.buf.bcast_state(bid, "failed",
                f"sin veredicto del nodo tras {BROADCAST_INSTALL_RESULT_TIMEOUT_S:.0f} s")
            LOG.warning("event=firmware_broadcast.verdict_timeout id=%d origin=%d "
                        "reported_version=%s requested_version=%s", bid, target_origin,
                        reported_version or "?", requested_version or "?")

    def campaign_broadcast_install_tick(self, now: float) -> None:
        """Manda la orden de instalar una imagen difundida, nodo a nodo.

        La difusión no tiene destinatario, así que su instalación no cabe en su
        propia fila: son N instalaciones sobre la misma imagen, cada una con su
        reinicio y su veredicto. La trama es la misma FW_INSTALL de siempre,
        porque instalar es instalar venga la imagen por donde venga.
        """
        if getattr(self,'_firmware_network_busy',False):
            return
        if self.buf is None or now - self._bcast_inst2_chk < 2.0:
            return
        self._bcast_inst2_chk = now
        expired = self.buf.conn.execute(
            """SELECT i.id, b.version, k.fw_version, k.t_updated, i.updated_ts
               FROM fw_bcast_install i JOIN fw_bcast b ON b.id=i.bcast_id
               LEFT JOIN node_catalog k ON k.origin_id=i.origin
               WHERE i.state='installing' AND i.updated_ts < ?""",
            (time.time() - BROADCAST_INSTALL_RESULT_TIMEOUT_S,)).fetchall()
        for iid, wanted, running, reported, requested in expired:
            ok = bool(wanted and '+' in wanted and wanted == running
                      and reported is not None and requested is not None and reported >= requested)
            if not ok:
                self.buf.bcast_install_state(iid, 'failed', 'El nodo no confirmó la instalación.')
        storage_row = self.buf.bcast_install_next()
        if storage_row is None:
            return
        ready = self._install_image_ready(storage_row['bcast_id'], storage_row['origin'], storage_row['xfer'], now)
        if ready is None:
            return
        if not ready:
            self.buf.bcast_install_state(storage_row['id'], 'failed',
                self._ota_check_detail(storage_row['bcast_id'], storage_row['origin']))
            return
        try:
            check_node_requirements(self.buf.conn, storage_row['sha256'])
        except (UpdateError, OSError, ValueError):
            self.buf.bcast_install_state(storage_row['id'], 'failed', 'update_dependency_required')
            return
        frame = protocol.build_fw_install(
                storage_row["origin"], self._config_hop(storage_row["origin"]), storage_row["xfer"],
                bytes.fromhex(storage_row["sha256"]), self._next_gw_seq(), self.net_id,
                self.max_ttl, self.sec_key, self._gw_sec_ts())
        if not self.buf.reserve_install(storage_row["id"], campaign=True):
            return
        accepted = self._tx(frame) is not False
        self.buf.finish_install_dispatch(storage_row["id"], accepted, campaign=True)
        if not accepted:
            return
        LOG.info("event=firmware_broadcast.install_sent version=%s origin=%d transfer_id=%08X",
                 storage_row["version"], storage_row["origin"], storage_row["xfer"])

    def _record_install_rejection(self, parsed):
        """Un rechazo corresponde a la instalación en curso al recibir la trama."""
        if self.buf is None or parsed.get('fw_status') in (protocol.FW_INSTALLING, protocol.FW_CONFIRMED):
            return
        origin, transfer = parsed['origin_id'], parsed['fw_xfer']
        received = getattr(self, '_radio_received_at', None) or time.time()
        uid, boot = parsed.get('device_uid'), parsed.get('boot_id')
        detail = 'Instalación rechazada: ' + (parsed.get('fw_detail') or '')
        network = self.net_id
        conn = self.buf.conn
        target = None

        def record():
            nonlocal target
            if network != self.net_id:
                return
            if target is None:
                # Si se bloquea la lectura, se descarta cualquier orden posterior a la recepción.
                target = conn.execute("""SELECT i.id,b.id,b.sha256,i.updated_ts
                    FROM fw_bcast_install i JOIN fw_bcast b ON b.id=i.bcast_id
                    WHERE i.origin=? AND b.xfer=? AND i.state='installing'
                    ORDER BY i.id DESC LIMIT 1""", (origin, transfer)).fetchone()
                if target is None:
                    target = conn.execute("""SELECT NULL,id,sha256,updated_ts FROM fw_bcast
                        WHERE target=? AND xfer=? AND state='installing'
                        ORDER BY id DESC LIMIT 1""", (origin, transfer)).fetchone()
            if target is None:
                return
            install, broadcast, digest, started = target
            if started is None or started > received:
                return
            conn.execute('BEGIN IMMEDIATE')
            with conn:
                if uid and not conn.execute("""SELECT 1 FROM identity_bindings
                        WHERE origin=? AND uid=? AND boot=? AND conflict=0""", (origin, uid, boot)).fetchone():
                    return
                if install is not None:
                    changed = conn.execute("""UPDATE fw_bcast_install SET state='failed',detail=?,updated_ts=?
                        WHERE id=? AND origin=? AND state='installing' AND updated_ts=? AND bcast_id=?
                        AND EXISTS(SELECT 1 FROM fw_bcast WHERE id=? AND xfer=? AND sha256=?)""",
                        (detail, received, install, origin, started, broadcast, broadcast, transfer, digest)).rowcount
                else:
                    changed = conn.execute("""UPDATE fw_bcast SET state='failed',detail=?,updated_ts=?
                        WHERE id=? AND target=? AND state='installing' AND updated_ts=? AND xfer=? AND sha256=?""",
                        (detail, received, broadcast, origin, started, transfer, digest)).rowcount
            if changed:
                LOG.info('event=firmware_broadcast.verdict id=%d origin=%d', broadcast, origin)

        self._save_radio_event(f'install_rejection_{origin}_{transfer}', record)

    def firmware_report(self, parsed: dict) -> None:
        if self.buf is None:
            return
        origin = parsed['origin_id']

        def acknowledge():
            hop = parsed.get('hop_src') or self._config_hop(origin)
            frame = protocol.build_fw_report_ack(origin,hop,
                parsed['fw_report_id'],parsed['fw_xfer'],self._next_gw_seq(),self.net_id,
                self.max_ttl,self.sec_key,self._gw_sec_ts())
            self._queue_radio_reply(frame, (protocol.FRAME_FW_REPORT_ACK, origin,
                                           parsed['fw_report_id'], parsed['fw_xfer']))

        previous = self.buf.conn.execute('SELECT report_id,xfer,sha256 FROM fw_report WHERE origin=?',(origin,)).fetchone()
        seen = self.buf.conn.execute("""SELECT 1 FROM fw_event e JOIN fw_bcast b ON b.id=e.bcast_id
            WHERE e.origin=? AND e.report_id=? AND b.xfer=? AND b.sha256=? LIMIT 1""",
            (origin,parsed['fw_report_id'],parsed['fw_xfer'],parsed['fw_sha256'])).fetchone()
        stale = previous and previous[1:] == (parsed['fw_xfer'],parsed['fw_sha256']) and (
            (parsed['fw_report_id'] - previous[0]) & 0xFFFFFFFF) >= 0x80000000
        duplicate = previous and previous == (parsed['fw_report_id'],parsed['fw_xfer'],parsed['fw_sha256'])
        if seen or stale or duplicate:
            acknowledge()
            return
        with self.buf.conn:
            self.buf.conn.execute("""INSERT OR IGNORE INTO fw_event
                (bcast_id,origin,ts,source,kind,report_id,phase,cause,missing,total)
                SELECT b.id,?,?,'node','report',?,?,?,?,? FROM fw_bcast b
                WHERE b.xfer=? AND b.sha256=? AND (b.target=? OR b.target IS NULL)
                  AND NOT EXISTS(SELECT 1 FROM fw_event e WHERE e.origin=? AND e.report_id=?
                                 AND e.phase=? AND e.cause=?)
                ORDER BY b.id DESC LIMIT 1""",
                (origin,time.time(),parsed['fw_report_id'],parsed['fw_phase'],parsed['fw_cause'],
                 parsed['fw_missing'],parsed['fw_total'],parsed['fw_xfer'],parsed['fw_sha256'],origin,
                 origin,parsed['fw_report_id'],parsed['fw_phase'],parsed['fw_cause']))
            self.buf.conn.execute("""INSERT INTO fw_report
                (origin,report_id,xfer,sha256,phase,cause,missing,total,ts)
                VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(origin) DO UPDATE SET
                report_id=excluded.report_id,xfer=excluded.xfer,sha256=excluded.sha256,
                phase=excluded.phase,cause=excluded.cause,missing=excluded.missing,
                total=excluded.total,ts=CASE WHEN fw_report.report_id=excluded.report_id AND fw_report.xfer=excluded.xfer
                    AND fw_report.sha256=excluded.sha256 THEN fw_report.ts ELSE excluded.ts END""",
                (origin,parsed['fw_report_id'],parsed['fw_xfer'],parsed['fw_sha256'],
                 parsed['fw_phase'],parsed['fw_cause'],parsed['fw_missing'],parsed['fw_total'],time.time()))
            # El hash completo vincula el veredicto con la imagen instalada.
            terminal = (parsed['fw_phase'] == 4 and parsed['fw_cause'] in (0,4,12,16,17)) or parsed['fw_phase'] == 3
            if terminal:
                state = 'done' if parsed['fw_cause'] == 0 else 'failed'
                detail = ('Instalación confirmada' if state == 'done' else
                          'Instalación cancelada: la radio no confirmó que estaba preparada para reiniciar. Se conserva la imagen recibida.' if parsed['fw_cause'] == 18 else
                          f"Fallo comunicado por el nodo: fase {parsed['fw_phase']}, código {parsed['fw_cause']}")
                self.buf.conn.execute("""UPDATE fw_bcast SET state=?,detail=?,updated_ts=?
                    WHERE target=? AND xfer=? AND sha256=? AND state='installing'""",
                    (state,detail,time.time(),origin,parsed['fw_xfer'],parsed['fw_sha256']))
                self.buf.conn.execute("""UPDATE fw_bcast_install SET state=?,detail=?
                    WHERE origin=? AND state='installing' AND bcast_id IN
                    (SELECT id FROM fw_bcast WHERE xfer=? AND sha256=?)""",
                    (state,detail,origin,parsed['fw_xfer'],parsed['fw_sha256']))
        acknowledge()
        LOG.info('event=firmware_report.received origin=%d report=%d phase=%d cause=%d missing=%d total=%d',
                 origin,parsed['fw_report_id'],parsed['fw_phase'],parsed['fw_cause'],
                 parsed['fw_missing'],parsed['fw_total'])

    def bcast_on_status(self, parsed: dict) -> bool:
        """Respuesta del nodo a una oferta dirigida (§20.12).

        Devuelve si se procesó un estado válido para la oferta.
        """
        b = self.bcast
        if b is None or b["dest"] == protocol.ADDR_BROADCAST:
            return False
        if parsed.get("fw_xfer") != b["op"]["xfer"]:
            return False
        if parsed["origin_id"] != b["dest"]:
            return False

        status = parsed["fw_state"]
        if status == protocol.FW_REJECTED:
            self.buf.bcast_state(b["op"]["id"], "failed",
                                 f"el nodo {b['dest']} rechazó la imagen")
            LOG.info("event=firmware_broadcast.offer_rejected id=%d origin=%d",
                     b["op"]["id"], b["dest"])
            self.bcast = None
            self.bcast_img = None
            return True
        if status == protocol.FW_ERROR:
            self.buf.bcast_state(b["op"]["id"], "failed",
                                 f"el nodo {b['dest']} no pudo prepararse")
            self.bcast = None
            self.bcast_img = None
            return True
        if status != protocol.FW_ACCEPTED:
            return False

        if not b["acept"]:
            b["acept"] = True
            LOG.info("event=firmware_broadcast.offer_accepted id=%d origin=%d",
                     b["op"]["id"], b["dest"])
        return True

    def bcast_on_map(self, parsed: dict) -> None:
        """Un trozo del mapa de un nodo (§20.9)."""
        if self.buf is None:
            return
        self._install_image_map(parsed)
        if self.bcast is None:
            return
        p = parsed["payload"]
        if len(p) < 7:
            return
        xfer = int.from_bytes(p[0:4], "little")
        if xfer != self.bcast["op"]["xfer"]:
            return
        part, parts, bits = p[4], p[5], bytes(p[6:])
        source_origin = parsed["origin_id"]
        nbytes = (self.bcast["n_orig"] + 7) // 8
        expected_parts = (nbytes + 159) // 160
        if (parts != expected_parts or part >= parts
                or len(bits) != min(160, nbytes - part * 160)
                or source_origin not in self.bcast.get("preguntados", [])):
            return

        assembled_chunks = self.bcast.setdefault("mapa_rx", {}).setdefault(source_origin, {})
        assembled_chunks[part] = bits
        if len(assembled_chunks) < parts:
            return

        assembled_payload = b"".join(assembled_chunks[i] for i in sorted(assembled_chunks))
        n = self.bcast["n_orig"]
        pending_items = sum(1 for i in range(n)
                     if i >> 3 >= len(assembled_payload)
                     or not ((assembled_payload[i >> 3] >> (i & 7)) & 1))
        self.buf.bcast_map_set(self.bcast["op"]["id"], source_origin, assembled_payload, pending_items)
        del self.bcast["mapa_rx"][source_origin]
        LOG.info("event=firmware_broadcast.map_received origin=%d missing=%d total=%d",
                 source_origin, pending_items, n)
        # Contestó antes de que venciera su espera: se pasa al siguiente sin
        # gastar el resto del plazo, que con veinte nodos son minutos.
        self.bcast["poll_hasta"] = 0.0

    def config_on_ack(self, parsed: dict) -> None:
        """Mapa de fragmentos recibidos. Un solo mapa dice exactamente qué
        reenviar, sin confirmar fragmento a fragmento."""
        t = self.cfg_tx
        if (t is None or parsed["origin_id"] != t["origin"]
                or parsed["cfg_xfer"] != t["xfer"] or t["phase"] not in ("sending", "waiting")):
            return
        total = len(t["chunks"])
        mask = parsed["cfg_mask"]
        if parsed["cfg_total"] != total or mask >> total:
            return
        t["pending"] = {i for i in range(total) if not (mask >> i) & 1}
        LOG.info("event=config_push.ack origin=%s bitmap=%08X missing=%s",
                 protocol.addr_name(parsed["origin_id"]), mask,
                 sorted(t["pending"]) or "nada")

    def config_on_result(self, parsed: dict) -> None:
        """Veredicto del nodo. Cierra la transferencia en los dos sentidos."""
        origin, identifier, status = parsed["origin_id"], parsed["cfg_xfer"], parsed["cfg_status"]
        if status not in protocol.CFG_RESULT_NAMES:
            return
        detail = f"{parsed['cfg_status_name']}: {parsed['cfg_detail']}"
        read = self.cfg_rx
        if read and read["tries"] and origin == read["origin"] and identifier == read["req"] and status != 0:
            if not read.get('backup'):
                self.config_read_finish("failed", detail)
            return
        t = self.cfg_tx
        if (t is None or t["phase"] != "committing"
                or origin != t["origin"] or identifier != t["xfer"]):
            return
        detail = detail.strip(": ")
        LOG.info("event=config_result.received origin=%s result=%s",
                 protocol.addr_name(origin), detail)
        self.config_finish("done" if status == 0 else "failed", detail)

    def _expire_config_result_wait(self, now: float) -> None:
        """Cierra un envío de configuración que se quedó sin veredicto.

        `committing` significa que los fragmentos llegaron y falta el resultado
        que manda el nodo tras aplicarlos. Si ese resultado se pierde, la fila
        se queda ahí, y como el visor no deja encolar otra al mismo nodo
        mientras haya una viva, bloquea el canal de configuración de ese nodo.
        La misma regla que en el resto del sistema: ningún estado es terminal
        por silencio.

        Con su freno: esto se llama desde el bucle principal, que gira cientos
        de veces por segundo, y sin freno era una consulta a la base en cada
        vuelta. El servicio se quedaba sin tiempo para lo que sí corre prisa, y
        llegaba tarde al WELCOME de un registro y a las confirmaciones del
        canal de configuración. Cada medio minuto sobra para algo que vence a
        los quince.
        """
        if now - self._cfg_ver_chk < 30.0:
            return
        self._cfg_ver_chk = now
        storage_rows = self.buf.conn.execute(
            """SELECT id, origin FROM config_push
                WHERE state = 'committing' AND updated_ts < ?""",
            (time.time() - CONFIG_RESULT_TIMEOUT_S,)).fetchall()
        for pid, source_origin in storage_rows:
            self.buf.config_push_state(
                pid, "failed",
                f"sin resultado del nodo tras {CONFIG_RESULT_TIMEOUT_S:.0f} s")
            LOG.warning("event=config_push.closed id=%d origin=%d reason=result_timeout",
                        pid, source_origin)

    def config_finish(self, state: str, detail: str) -> None:
        if self.cfg_tx is None:
            return
        self.buf.config_push_state(self.cfg_tx["push_id"], state, detail)
        LOG.info("event=config_push.completed origin=%d state=%s detail=%s",
                 self.cfg_tx["origin"], state, detail)
        self.cfg_tx = None

    def send_ack(self, origin_id: int, hop_dst: int, ack_seq: int,
                 status: int, confirmed=None) -> None:
        identity = confirmed or {}
        key = (origin_id, identity.get("device_uid"), identity.get("boot_id"),
               identity.get("ts"), ack_seq)
        seq = self._next_gw_seq()
        frame = protocol.build_ack(
            origin_id, hop_dst, ack_seq, status, seq, self.net_id, self.max_ttl,
            self.sec_key, self._gw_sec_ts())

        def sent():
            self._radio_acks.pop(key, None)
            self.recent_acks[key] = time.monotonic()
            self.n_ack += 1
            LOG.info("event=ack.sent dest=%s ack_seq=%d status=%s via_hop=%s gw_seq=%d",
                     protocol.addr_name(origin_id), ack_seq,
                     protocol.ACK_STATUS_NAMES.get(status, hex(status)),
                     protocol.addr_name(hop_dst), seq)

        self._queue_radio_reply(frame, key, confirmed=confirmed, sent=sent)

    # ----- Recepción desde el módulo de radio LoRa -----

    def handle_rx_line(self, line: str) -> None:
        if line.startswith('[oled]'):
            match = re.fullmatch(r"\[oled\] id=([0-9a-f]{16}) state=restarting", line)
            if (match and self._oled_restart_id and match[1] == self._oled_restart_id[:16]
                    and self._oled_restart_sent_at is not None and not self._oled_restart_acknowledged
                    and maintenance.display_request() == self._oled_restart_id):
                self._oled_restart_acknowledged = True
                try:
                    maintenance.write_receipt(self._oled_restart_id)
                    LOG.info('event=display.restart_confirmed operation_id=%s', self._oled_restart_id)
                except OSError as error:
                    LOG.warning('event=display.restart_receipt_failed operation_id=%s errno=%s',
                                self._oled_restart_id, error.errno)
            return
        if line == '[wifi] retry':
            reply = wifi_recovery_client.request('retry')
            accepted = bool(reply and reply.get('accepted') is True)
            reason = 'requested' if accepted else 'control_unavailable' if reply is None else 'not_in_hotspot'
            LOG.log(logging.INFO if reply is not None else logging.WARNING,
                    'event=wifi.recovery.prg accepted=%s reason=%s', str(accepted).lower(), reason)
            return
        banner = re.fullmatch(r"ModuLinkr/gateway-radio\s+v([0-9A-Za-z.+-]{1,32})", line.strip())
        identity = banner or re.fullmatch(r"\[fw\] version=([0-9A-Za-z.+-]{1,32})", line)
        if identity:
            if banner:
                # Al arrancar, el banner precede al acuse del RADIO que ya puede estar en el USB.
                self._reset_radio_link(keep_pending_profile=self._serial_startup.operation_id is None)
            if self.buf is not None:
                record = (identity.group(1), self.port, time.time())

                def write():
                    with self.buf.conn:
                        self.buf.conn.execute("INSERT OR REPLACE INTO radio_identity VALUES (1, ?, ?, ?)", record)

                self._save_radio_event('radio_identity', write)
            return
        tx_reply = radio_rx_parser.RADIO_TX_RE.fullmatch(line)
        if tx_reply:
            operation_id, length, tx, rx, total = tx_reply.groups()
            if all(-32768 <= int(code) <= 32767 for code in (tx, rx)) and int(total) <= 0xFFFFFFFF:
                self._complete_radio_tx(operation_id, int(length), int(tx), int(rx), int(total))
            return
        profile_reply = radio_rx_parser.RADIO_PROFILE_RE.fullmatch(line)
        if profile_reply:
            operation_id, net_id, freq, sf, bw, status, rx, valid, power, band = profile_reply.groups()
            if all(-32768 <= int(code) <= 32767 for code in (status, rx)):
                applied = (int(net_id), int(freq), int(sf), int(bw), int(power), band)
                self._confirm_radio_profile(operation_id, applied, int(status), int(rx), valid == "1")
            return
        pending = self._pending_radio_profile
        if pending and line.startswith(f"[radio] id={pending[0]} "):
            self._warn_radio_profile("event=radio.profile_reply_invalid operation_id=%s", pending[0])
            return
        startup_reply = STARTUP_REPLY_RE.fullmatch(line)
        if startup_reply:
            self._serial_startup.confirm(startup_reply[1], int(startup_reply[2]), int(startup_reply[3]))
            return
        rx_state = radio_rx_parser.RADIO_RX_STATE_RE.fullmatch(line)
        if rx_state:
            status = int(rx_state[1])
            if self._radio_profile is not None and -32768 <= status <= 32767:
                self._set_radio_rx_state(status)
            return
        reception = radio_rx_parser.parse_rx(line)
        if reception is None:
            rx_error = radio_rx_parser.RADIO_RX_ERROR_RE.fullmatch(line)
            if rx_error:
                status_text, errors_text = rx_error.groups()
                errors = int(errors_text)
                if errors <= 0xFFFFFFFF:
                    if status_text is None:
                        LOG.warning("event=radio.rx_error reason=invalid_phy_crc errors=%d", errors)
                    else:
                        status = int(status_text)
                        if -32768 <= status <= 32767:
                            LOG.warning("event=radio.rx_error reason=driver_error status=%d errors=%d",
                                        status, errors)
                return
            diagnostic = re.fullmatch(
                r"(\S+)\s+(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(radio\.\S+)\s+(event=.+)", line)
            if diagnostic:
                stamp, level, component, message = diagnostic.groups()
                LOG.log(getattr(logging, level), "%s source_time=%s source_component=%s",
                        message, stamp, component)
            elif line.startswith("[rx] #"):
                LOG.debug("event=radio.frame_rejected reason=invalid_serial_frame")
            return

        with setup_state.runtime_write_access() as allowed:
            if allowed:
                self._fence_replaced_node_operations()
                self._handle_node_frame(*reception)

    def _handle_node_frame(self, frame: bytes, rssi: float, snr: float) -> None:
        if self._radio_profile is None or self._radio_profile != self._desired_radio_profile():
            return
        self.n_rx += 1

        if frame[protocol.OFF_NETWORK_ID] != self.net_id:
            return
        if frame[protocol.OFF_FRAME_TYPE] == protocol.FRAME_GATEWAY_RECOVERY:
            if (self.gateway_recovery is not None and self.identity is not None
                    and self._gateway_recovery_key_ready(receiving=True)):
                try:
                    self.gateway_recovery.receive(self.buf.conn, frame, self.net_id, self.identity.uid, self.sec_key)
                except (ValueError, sqlite3.Error) as error:
                    cause = _radio_storage_error(error)
                    if is_busy(cause):
                        raise cause
                    LOG.warning('event=gateway_recovery.receive_unavailable sqlite_errorcode=%s retry=false',
                                getattr(cause, 'sqlite_errorcode', None))
            return
        if not self._gateway_recovery_key_ready(receiving=True):
            return
        if frame[protocol.OFF_FRAME_TYPE] == FRAME_NODE_REPLACEMENT:
            if self.identity is not None:
                if not self._replacement_radio_profile_initialized:
                    self._rotate_replacement_radio_profile()
                node_replacement_radio.receive(self.buf.conn, frame, self.net_id, self.identity.uid, self.sec_key)
            return

        parsed = protocol.parse_frame(frame, self.sec_key)

        if "error" in parsed:
            if (parsed.get("frame_type") == protocol.FRAME_NODE_REGISTER and
                    self._registration_for_gateway(parsed)):
                self._reject_registration(parsed, "invalid_catalog_fragment")
            # Una trama que no supera la validación se descarta sin acuse.
            self.n_drop += 1
            if parsed.get("mic_fail"):
                self.n_micfail += 1
                LOG.warning("event=frame.dropped reason=invalid_mic origin=%s seq=%s mic_failures=%d",
                            protocol.addr_name(parsed.get("origin_id", 0)),
                            parsed.get("seq", "?"), self.n_micfail)
            else:
                LOG.warning("event=frame.dropped reason=%s bytes=%d", parsed["error_code"], len(frame))
            return

        if parsed["frame_type"] == protocol.FRAME_NODE_REGISTER:
            if parsed["hop_dst"] != protocol.ADDR_GATEWAY:
                self.n_overheard += 1
            elif parsed["dest_id"] != protocol.ADDR_GATEWAY:
                self.n_notconf += 1
            elif self._registration_for_gateway(parsed):
                self._handle_register(parsed, reception=(rssi, snr))
            else:
                self.n_drop += 1
            return

        if getattr(self, 'identity', None) and not self.identity.accept(parsed):
            self.n_drop += 1
            return

        # El visor reconstruye la topología también con las tramas que
        # se oyen mientras se dirigen a otro salto de la malla.
        self._update_node_status(parsed, rssi, snr)

        # El destinatario final puede ser el Gateway aunque el salto
        # actual corresponda a otro nodo. En ese caso no se envía un acuse.
        if parsed["hop_dst"] != protocol.ADDR_GATEWAY:
            self.n_overheard += 1
            LOG.debug("event=frame.overheard hop_dst=%s origin=%s seq=%d",
                      protocol.addr_name(parsed["hop_dst"]),
                      protocol.addr_name(parsed["origin_id"]), parsed["seq"])
            return

        self._dispatch_node_frame(parsed, rssi, snr)

    def _dispatch_node_frame(self, parsed: dict, rssi: float, snr: float) -> None:
        frame_type = parsed["frame_type"]
        if frame_type == protocol.FRAME_ALARM and parsed.get('payload', b'')[:1] == b'\x01':
            with transaction(self.buf.conn):
                identity_incident(self.buf.conn, 'clock_rollback', parsed['origin_id'],
                                  'El reloj retrocedió; se reservó una sesión nueva para conservar la identidad de las muestras.')
            return

        # El diagnóstico de Modbus se registra localmente y no requiere acuse.
        if frame_type == protocol.FRAME_MODBUS_DEBUG:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                mode = protocol.MB_DEBUG_NAMES.get(
                    self.mb_debug.get(parsed["origin_id"]), "?")
                LOG.info("event=modbus.frame modbus-debug origin=%s mode=%s device=%d status=%s exception=%d "
                         "request=%s response=%s purged=%s purged_total=%d resyncs=%d",
                         protocol.addr_name(parsed["origin_id"]), mode,
                         parsed["mb_dev"], parsed["mb_status_name"],
                         parsed["mb_exception"],
                         bytes(parsed["mb_req"]).hex().upper(),
                         bytes(parsed["mb_resp"]).hex().upper() or "-",
                         bytes(parsed["mb_purged"]).hex().upper() or "-",
                         parsed["mb_purged_total"], parsed["mb_resync_total"])
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_MODBUS_RAW_READY:
            if (parsed['dest_id'] == protocol.ADDR_GATEWAY and self.buf is not None
                    and raw_commands.ready(self, parsed['origin_id'], parsed['payload'])):
                self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None))
            return
        if frame_type == protocol.FRAME_MODBUS_RAW_RESULT:
            raw_commands.receive(self, parsed['origin_id'], parsed['raw_fragment'], 'lora', path=parsed['raw_path'])
            return
        if frame_type == protocol.FRAME_MODBUS_WRITE_RESULT:
            if parsed['dest_id'] == protocol.ADDR_GATEWAY and self.buf is not None:
                node_commands.receive(self, parsed['origin_id'], parsed['write_result'], 'lora',
                                      target_uid=parsed.get('device_uid'))
            return

        if frame_type == protocol.FRAME_FW_NETWORK_RESULT:
            if parsed['dest_id'] == protocol.ADDR_GATEWAY and self.buf is not None:
                import firmware_network
                if firmware_network.receive(self, parsed['payload'], 'lora', origin=parsed['origin_id']):
                    self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None), preserve_current=True)
            return

        if frame_type == protocol.FRAME_NODE_MAINTENANCE_RESULT:
            if parsed['dest_id'] == protocol.ADDR_GATEWAY and self.buf is not None:
                node_maintenance.receive(self, parsed)
            return

        if frame_type == protocol.FRAME_NODE_HEALTH:
            self._handle_node_health(parsed)
            return

        # La propia transferencia de configuración interpreta los mapas
        # de fragmentos y el resultado. No se genera un acuse adicional.
        if frame_type == protocol.FRAME_CONFIG_ACK:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self.config_on_ack(parsed)
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_CONFIG_DATA:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self.config_on_data(parsed)
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_CONFIG_RESULT:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self.config_on_result(parsed)
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_FW_STATUS:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                if self.bcast_on_status(parsed):
                    self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None), preserve_current=True)
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_FW_REPORT:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self.firmware_report(parsed)
            return

        if frame_type == protocol.FRAME_FW_RESULT:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self._record_install_rejection(parsed)
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_FW_BCAST_MAP:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self.bcast_on_map(parsed)
            else:
                self.n_notconf += 1
            return

        if frame_type == protocol.FRAME_NODE_PONG:
            if parsed["dest_id"] == protocol.ADDR_GATEWAY:
                self.probe_on_pong(parsed)
            else:
                self.n_notconf += 1
            return

        if frame_type not in (protocol.FRAME_TELEMETRY, protocol.FRAME_HEARTBEAT):
            self.n_notconf += 1
            LOG.debug("event=frame.unconfirmed reason=type type=%s origin=%s seq=%d",
                      parsed["frame_type_name"],
                      protocol.addr_name(parsed["origin_id"]), parsed["seq"])
            return
        if parsed["dest_id"] != protocol.ADDR_GATEWAY:
            self.n_notconf += 1
            LOG.debug("event=frame.not_for_gateway destination=%s",
                      protocol.addr_name(parsed["dest_id"]))
            return

        if frame_type == protocol.FRAME_TELEMETRY:
            self._handle_telemetry(parsed, rssi, snr)
        else:
            self._handle_heartbeat(parsed, rssi, snr)

    def _handle_node_health(self, parsed: dict) -> None:
        if parsed["dest_id"] != protocol.ADDR_GATEWAY:
            self.n_notconf += 1
            return
        if self.buf is not None and not self.buf.set_health(
            parsed["origin_id"], parsed["hl_fault"], parsed["hl_reset_reason"],
            parsed["hl_boots"], parsed["hl_probes"], parsed["hl_reinits"],
            parsed["hl_resets"], parsed["hl_reboots"], parsed["hl_counters_since"], wire=parsed,
            deployment_id=self.mqtt.deployment if self.mqtt is not None else None,
        ):
            return
        LOG.info("event=node_health.received origin=%s fault=%s boots=%d "
                 "reset=%d l1=%d l2=%d l3=%d l4=%d "
                 "psend=%d done=%d rx=%d mb_debug=%s",
                 protocol.addr_name(parsed["origin_id"]),
                 parsed["hl_fault_name"], parsed["hl_boots"],
                 parsed["hl_reset_reason"],
                 parsed["hl_probes"], parsed["hl_reinits"],
                 parsed["hl_resets"], parsed["hl_reboots"],
                 parsed["hl_tx_psend"], parsed["hl_tx_done"],
                 parsed["hl_rx_valid"], parsed["hl_mb_debug_name"])
        recovery = parsed.get('hl_radio_recovery')
        if recovery:
            LOG.info('event=node_health.radio_recovery origin=%s cause=%s reset=%s '
                     'attempted_at=%d verified_at=%d', protocol.addr_name(parsed['origin_id']),
                     recovery['cause'], recovery['reset'], recovery['attempted_at'],
                     recovery['verified_at'])
        # Si la traza está desactivada, el visor solo puede conocer el modo
        # de depuración por el informe de estado del nodo.
        self.mb_debug[parsed["origin_id"]] = parsed["hl_mb_debug"]
        if self.buf is not None:
            self.buf.set_mb_debug(parsed["origin_id"],
                                  parsed["hl_mb_debug"])
        if self.mqtt is not None:
            self.mqtt.drain_health()

    def _handle_heartbeat(self, parsed: dict, rssi: float, snr: float) -> None:
        self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None))
        tx_ms = parsed.get("tx_ms")
        if tx_ms is not None:
            self.buf.airtime_report(parsed["origin_id"], tx_ms)
        # Solo el supernodo comunica el estado de NB-IoT y MQTT.
        nb_flags = parsed.get("nb_flags")
        if nb_flags is not None:
            self.buf.nbiot_update(parsed["origin_id"], nb_flags,
                                  parsed.get("nb_csq", 0xFF))
        LOG.info("event=heartbeat.received origin=%s seq=%d tx_ms=%s nb=%s rssi=%.1f snr=%.1f",
                 protocol.addr_name(parsed["origin_id"]), parsed["seq"],
                 tx_ms if tx_ms is not None else "-",
                 f"0x{nb_flags:02X}" if nb_flags is not None else "-",
                 rssi, snr)

    def _handle_telemetry(self, parsed: dict, rssi: float, snr: float) -> None:
        # El resultado de rechazo identifica la misma captura recibida.
        if parsed.get("ts_zero"):
            self.n_drop += 1
            LOG.warning("event=telemetry.dropped reason=invalid_timestamp "
                        "origin=%s seq=%d suspected_cause=firmware_or_clock",
                        protocol.addr_name(parsed["origin_id"]),
                        parsed["seq"])
            self.send_ack(parsed["origin_id"], parsed["hop_src"],
                          parsed["seq"], protocol.ACK_DECODE_ERROR, parsed)
            return

        # Un duplicado ya está bajo custodia. El acuse anterior pudo perderse.
        if not parsed.get("path") and parsed["hop_src"] == parsed["origin_id"]:
            parsed["path"] = [parsed["origin_id"], protocol.ADDR_GATEWAY]
        is_new = self.buf.accept(parsed, rssi, snr)
        if is_new is None:
            return
        if is_new and getattr(self, 'gateway_recovery', None) is not None and self.identity is not None:
            try:
                receipt = self.gateway_recovery.sample_receipt(self.buf.conn, self.identity.uid,
                    parsed['origin_id'], parsed['device_uid'], parsed['boot_id'], parsed['ts'], parsed['seq'],
                    self.sec_key, getattr(self, '_radio_received_at', None))
                if receipt is not None:
                    def record():
                        if self.identity is not None and not self.gateway_recovery.store_sample_receipt(
                                self.buf.conn, receipt, self.identity.uid, self.sec_key):
                            LOG.info('event=gateway_recovery.observation_superseded origin=%d', receipt.sample.node_id)

                    self._save_radio_event(f'recovery_sample_{receipt.sample.node_id}', record)
            except (ValueError, sqlite3.Error) as error:
                LOG.warning('event=gateway_recovery.sample_receipt_failed origin=%d sqlite_errorcode=%s retry=false',
                            parsed['origin_id'], getattr(_radio_storage_error(error), 'sqlite_errorcode', None))
        self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None),
                                         confirm_catalog=is_new and bool(self.sec_key))
        if not is_new:
            self.n_dup += 1
            LOG.info("event=telemetry.duplicate origin=%s ts=%d seq=%d duplicates=%d",
                     protocol.addr_name(parsed["origin_id"]),
                     parsed.get("ts", 0), parsed["seq"], self.n_dup)

        reads = parsed.get("reads")
        if reads is not None and LOG.isEnabledFor(logging.DEBUG):
            failed = sum(bool(status) for status in parsed.get("st") or ())
            LOG.debug("event=telemetry.received origin=%s seq=%d readings=%d failed=%d duplicate=%s",
                      protocol.addr_name(parsed["origin_id"]), parsed["seq"], len(reads), failed,
                      "false" if is_new else "true")

        # El filtro se aplica después de la custodia. Durante la ventana
        # se suprimen las copias que llegan por otras rutas. Al vencer,
        # se vuelve a responder a los reintentos del nodo.
        key = (parsed["origin_id"], parsed.get("device_uid"), parsed.get("boot_id"), parsed.get("ts"), parsed["seq"])
        now = time.monotonic()
        last = self.recent_acks.get(key)
        if self._reply_pending(self._radio_acks, key, now) or (last is not None and (now - last) < self.ack_window_s):
            self.n_acksup += 1
            LOG.debug("event=ack.suppressed reason=multipath origin=%s seq=%d age_ms=%d",
                      protocol.addr_name(parsed["origin_id"]), parsed["seq"],
                      int((now - last) * 1000) if last is not None else 0)
            return

        self.send_ack(parsed["origin_id"], parsed["hop_src"],
                      parsed["seq"], protocol.ACK_OK, parsed)

    def _update_node_status(self, parsed: dict, rssi: float,
                            snr: float) -> None:
        """Alimenta node_status con una trama válida (visor web).

        Dos identidades por trama: hop_src es quien TRANSMITIÓ este salto
        (vivo ahora, el RSSI/SNR es suyo) y origin_id quien CREÓ la trama
        (vivo también, pero el RSSI no le pertenece si llegó relayada).
        En los ecos de BEACON el emisor anuncia además su parent_id y
        hop_count (spec §7.2): es la fuente de la topología."""
        ft = parsed["frame_type_name"]

        hs = parsed["hop_src"]
        origin = parsed["origin_id"]
        if 1 <= hs <= 254:
            parent = hop = None
            if parsed["frame_type"] == protocol.FRAME_BEACON:
                parent = parsed.get("parent")
                hop    = parsed.get("hop_count")
            self.buf.status_update(hs, ft, rssi=rssi, snr=snr,
                                   parent_id=parent, hop_count=hop,
                                   relayed_origin=origin if origin != hs and 1 <= origin <= 254 else None)
        elif 1 <= origin <= 254:
            self.buf.status_update(origin, ft)

        # Pase de lista de la migración: se anota sobre el nodo que CAPTURÓ la
        # trama, no sobre el vecino que la reenvió. Oírle vale como prueba de
        # en qué mundo vive aunque venga por un relay, porque toda la cadena
        # comparte el mismo network_id y la misma clave: si la trama ha llegado
        # descifrable hasta aquí, su origen está en estos parámetros.
        if 1 <= origin <= 254:
            self.migration_note_rx(origin)

        # Marca de "acabo de oír a este nodo", que abre la ventana de silencio
        # en la que sí escucha (ver CFG_QUIET_DELAY_S).
        if self.cfg_tx is not None and origin == self.cfg_tx["origin"]:
            self.cfg_tx["heard_ms"] = time.monotonic()
        if self.cfg_rx is not None and origin == self.cfg_rx["origin"]:
            self.cfg_rx["heard_ms"] = time.monotonic()

    # ----- Registro de nodos (v2.1, frame-format.md §13) -----

    def _expire_registrations(self, now: float) -> None:
        for origin, saved in list(self.reg_completed.items()):
            if now >= saved.expires:
                del self.reg_completed[origin]
        for scope, part in list(self.reg_partial.items()):
            if now >= min(part.idle_deadline, part.deadline):
                del self.reg_partial[scope]
                LOG.info("event=register.expired origin=%d received=%d total=%d",
                         scope[0], len(part.fragments), part.total)

    def _register_idle_s(self, origin: int, hop_src: int, total: int) -> float:
        # Sin catálogo previo puede faltar la ruta completa. El último salto distingue
        # la entrega directa del recorrido con relés, para el que se reserva el TTL del perfil.
        hops = 1 if origin == hop_src else min(16, max(2, self.max_ttl + 1))
        overhead = protocol.IDENTITY_HEADER_BYTES + 2 + (8 if self.sec_key else 0)
        airtime_s = protocol.toa_ms(overhead + protocol.IDENTITY_MAX_PAYLOAD, self.sf, self.bw_khz) / 1000
        welcome_s = protocol.toa_ms(overhead + 5, self.sf, self.bw_khz) / 1000
        # La guarda del RAK ante un DONE ausente es el doble del tiempo de aire más 500 ms.
        # En recuperación, el Atom espera el WELCOME y vuelve a evaluar el registro a 1 Hz.
        gap_s = max(1.0, 0.5 + welcome_s)
        tx_result_s = 2 * airtime_s + 0.5
        round_s = total * (1 + gap_s + hops * tx_result_s)
        max_wire_ms = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + protocol.IDENTITY_MAX_PAYLOAD, self.sf, self.bw_khz)
        if max_wire_ms > 1000:
            # BUSY puede llegar antes de vencer la guarda local de cada PSEND. En un
            # perfil lento, cada uno de sus tres reintentos espera hasta 1,5 tramas máximas.
            cad_backoff_s = (max_wire_ms + max_wire_ms // 2) / 1000
            tx_series_s = tx_result_s + REGISTER_CAD_RETRIES * (tx_result_s + cad_backoff_s)
            # Cada salto paga su emisión. La espera de la ronda de recuperación añade
            # el margen de reenvío del Atom y la vuelta del WELCOME por todos los enlaces.
            gap_s = (hops - 1) * 1.5 + hops * (0.5 + welcome_s)
            round_s = total * (1 + gap_s + hops * tx_series_s)
            # Se permite un fallo local completo adicional por ronda. El mismo índice
            # vuelve a ser elegible tras 1 s y el registro se revisa una vez por segundo.
            round_s += tx_series_s + 2
        return REGISTER_BACKOFF_S + round_s

    def _welcome_replay_gap_s(self) -> float:
        overhead = protocol.IDENTITY_HEADER_BYTES + 2 + (8 if self.sec_key else 0)
        welcome_s = protocol.toa_ms(overhead + 5, self.sf, self.bw_khz) / 1000
        # La respuesta recorre como mínimo dos saltos con una guarda de 500 ms por salto.
        return max(self.ack_window_s, 2 * (0.5 + welcome_s))

    def _registration_for_gateway(self, parsed: dict) -> bool:
        if (not parsed.get("identity_verified") or not 1 <= parsed["origin_id"] <= 254 or
                not 1 <= parsed["hop_src"] <= 254 or parsed["hop_dst"] != protocol.ADDR_GATEWAY or
                parsed["dest_id"] != protocol.ADDR_GATEWAY):
            return False
        if (parsed["origin_id"] == parsed["hop_src"] and
                (parsed["device_uid"], parsed["boot_id"]) != (parsed["tx_uid"], parsed["tx_boot"])):
            return False
        if self.identity is not None and parsed["dest_uid"] != self.identity.uid:
            identity_quarantine(self.buf.conn, parsed, "wrong_gateway")
            return False
        return True

    def _reject_registration(self, parsed: dict, error: str) -> None:
        origin = parsed["origin_id"]
        scope = origin, parsed["device_uid"], parsed["boot_id"], parsed["catalog_tag"]
        part = self.reg_partial.pop(scope, None)
        evidence = dict(parsed, catalog_error=error)
        if part is not None:
            evidence["catalog_fragments"] = [
                dict(index=index, total=part.total, sha256=hashlib.sha256(fragment).hexdigest())
                for index, fragment in sorted(part.fragments.items())]
        identity_quarantine(self.buf.conn, evidence, "catalog_conflict")
        LOG.warning("event=register.fragment_rejected origin=%d index=%s reason=%s",
                    origin, parsed.get("frag_idx"), error)

    def _accept_registration_identity(self, parsed: dict) -> bool:
        if self.identity is not None and not self.identity.accept(parsed):
            self.n_drop += 1
            return False
        return True

    def _handle_register(self, parsed: dict, *, reception: tuple[float, float] | None = None) -> None:
        """Procesa un fragmento de NODE_REGISTER. Con el catálogo completo:
        decodifica, guarda en node_catalog y responde WELCOME. Idempotente:
        un re-registro (reinicio del nodo, WELCOME perdido) actualiza el
        catálogo y se responde igual."""
        origin  = parsed["origin_id"]
        hop_src = parsed["hop_src"]
        idx     = parsed["frag_idx"]
        total   = parsed["frag_total"]
        now     = time.monotonic()
        self._expire_registrations(now)
        fragment = parsed["catalog_frag"]
        if not parsed.get("identity_verified") or not 1 <= origin <= 254:
            return
        key = (parsed["device_uid"], parsed["boot_id"], parsed["catalog_tag"])
        scope = origin, *key
        if (node_identity.node_replacement_candidate(self.buf.conn, key[0])
                or node_identity.node_replacement_candidate(self.buf.conn, parsed.get('tx_uid'))):
            return
        assignment = pending_address_change(self.buf.conn, origin)
        if assignment and (assignment[1] != key[0] or key[1] <= assignment[3]):
            return
        if not 0 <= idx < total <= REGISTER_MAX_FRAGMENTS or not 1 <= len(fragment) <= REGISTER_FRAGMENT_BYTES:
            self._reject_registration(parsed, "invalid_catalog_fragment")
            return
        part = self.reg_partial.get(scope)
        pending = [other for other in self.reg_partial if other[0] == origin]
        if any(other[1] == key[0] and other[2] > key[1] for other in pending):
            return
        saved = self.reg_completed.get(origin)
        if saved and saved.identity == key:
            replay = part is None and origin != hop_src
            if replay and now < saved.retry_after:
                return
            # Otro transporte puede haber reemplazado el catálogo mientras el origen espera WELCOME.
            if assignment:
                current_key = assignment[1], assignment[4], assignment[5]
            else:
                catalog = self.buf.catalog_get(origin) or {}
                current_key = catalog.get("device_uid"), catalog.get("boot_id"), catalog.get("catalog_tag")
            if current_key != key:
                return
            if replay and len(saved.fragments) == total and saved.fragments[idx] == fragment:
                trusted_replay = (self.identity is not None and self.identity.candidate_transmitter(parsed) if assignment
                                  else self._accept_registration_identity(parsed))
                if trusted_replay:
                    saved.retry_after = now + self._welcome_replay_gap_s()
                    if reception is not None and not assignment:
                        self._update_node_status(parsed, *reception)
                        self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None))
                    self.send_welcome(origin, hop_src, protocol.ACK_OK)
                return
        if part is None:
            if self.buf.catalog_registration_state(origin, *key) != "current":
                return
            if len(pending) >= REGISTER_PENDING_ROUNDS_PER_ORIGIN:
                obsolete = [other for other in pending if other[1] == key[0] and other[2] < key[1]]
                if not obsolete:
                    LOG.warning("event=register.fragment_rejected origin=%d index=%d reason=too_many_pending_rounds", origin, idx)
                    return
                del self.reg_partial[min(obsolete, key=lambda other: other[2])]
            idle_s = self._register_idle_s(origin, hop_src, total)
            part = CatalogRegistration(total, now + 2 * idle_s, now + idle_s)
            self.reg_partial[scope] = part
        if part.total != total:
            self._reject_registration(parsed, "conflicting_catalog_fragment_total")
            return
        if idx in part.fragments:
            if part.fragments[idx] != fragment:
                self._reject_registration(parsed, "conflicting_catalog_fragment_data")
            return
        if part.size + len(fragment) > REGISTER_CATALOG_BYTES:
            self._reject_registration(parsed, "catalog_too_large")
            return
        part.fragments[idx] = bytes(fragment)
        part.size += len(fragment)
        part.idle_deadline = now + self._register_idle_s(origin, hop_src, total)
        if len(part.fragments) < total:
            LOG.info("event=register.fragment fragment=%d total=%d origin=%s state=waiting",
                     idx + 1, total, protocol.addr_name(origin))
            return

        # Durante esta ronda el supernodo pudo entregar un catálogo más reciente por MQTT.
        state = self.buf.catalog_registration_state(origin, *key)
        if state == "conflicting":
            self._reject_registration(parsed, "catalog_session_conflict")
            return
        blob = b"".join(part.fragments[i] for i in range(total))
        if hashlib.sha256(blob).hexdigest()[:16] != key[2]:
            with transaction(self.buf.conn):
                if state == "current":
                    identity_incident(self.buf.conn,'catalog_mismatch',origin,'La huella del catálogo no coincide con el registro recibido.')
                self._reject_registration(parsed, "catalog_hash_mismatch")
            return
        catalog = protocol.parse_catalog(blob)

        if "error" in catalog:
            self._reject_registration(parsed, catalog["error"])
            if state == "current":
                self.n_reg += 1
                if self.identity is not None:
                    try:
                        destination = self.identity.destination(origin)
                    except ValueError:
                        destination = None
                    if destination == key[0]:
                        self.send_welcome(origin, hop_src, protocol.ACK_DECODE_ERROR)
            return

        if catalog.get('catalog_node') != origin:
            with transaction(self.buf.conn):
                if state == "current":
                    identity_incident(self.buf.conn,'catalog_mismatch',origin,'La dirección del catálogo no coincide con el origen del registro.')
                self._reject_registration(parsed, "catalog_origin_mismatch")
            return
        del self.reg_partial[scope]
        catalog.update(device_uid=key[0], boot_id=key[1], catalog_tag=key[2])
        if assignment:
            if self.identity is None:
                return
            with self.buf.conn:
                if not self.identity.candidate_catalog(parsed, catalog):
                    return
        elif not self._accept_registration_identity(parsed) or not self.buf.catalog_upsert(origin, catalog):
            return
        for other in pending:
            if other != scope and other[1] == key[0] and other[2] <= key[1]:
                self.reg_partial.pop(other, None)
        if reception is not None and not assignment:
            self._update_node_status(parsed, *reception)
            self.buf.learn_lora_return_route(parsed, getattr(self, "_radio_received_at", None))
        self.reg_completed.pop(origin, None)
        if (origin != hop_src and
                protocol.toa_ms(protocol.IDENTITY_OVERHEAD + protocol.IDENTITY_MAX_PAYLOAD, self.sf, self.bw_khz) > 1000):
            fragments = tuple(part.fragments[i] for i in range(total))
            self.reg_completed[origin] = CompletedRegistration(
                key, fragments, part.idle_deadline, now + self._welcome_replay_gap_s())
        self.n_reg += 1
        reads_fmt = ", ".join(
            f"{r['id']}[{r['unit']}]" if r['unit'] else r['id']
            for r in catalog["reads"])
        writes_fmt = ", ".join(w['id'] for w in catalog["writes"]) or "-"
        LOG.info("event=register.completed origin=%s fw=%s name=%r reads=[%s] writes=[%s]",
                 protocol.addr_name(origin), catalog["fw_version"],
                 catalog["node_name"], reads_fmt, writes_fmt)
        self.send_welcome(origin, hop_src, protocol.ACK_OK)

    # ----- Reporte de estadísticas de tráfico (para el análisis MAC) -----

    def report_stats(self) -> None:
        # Poda de recent_acks: las entradas más viejas que la ventana ya no
        # pueden suprimir nada, así que se descartan para acotar memoria.
        now = time.monotonic()
        self.recent_acks = {
            k: t for k, t in self.recent_acks.items()
            if (now - t) < self.ack_window_s
        }
        mqtt_up  = self.mqtt.connected if self.mqtt is not None else False
        pub_tel  = self.mqtt.n_pub_tel if self.mqtt is not None else 0
        pub_cat  = self.mqtt.n_pub_cat if self.mqtt is not None else 0
        pub_hlt  = self.mqtt.n_pub_hlt if self.mqtt is not None else 0
        pending  = self.buf.pending_publish() if self.buf is not None else -1
        LOG.info(
            "event=service.stats rx=%d ack=%d acksup=%d dup=%d beacon=%d reg=%d welcome=%d "
            "overheard=%d notconf=%d drop=%d micfail=%d buffer=%d "
            "mqtt=%s pub_tel=%d pub_cat=%d pub_hlt=%d pending=%d",
            self.n_rx, self.n_ack, self.n_acksup, self.n_dup, self.n_beacon,
            self.n_reg, self.n_welcome,
            self.n_overheard, self.n_notconf, self.n_drop, self.n_micfail,
            self.buf.count() if self.buf is not None else -1,
            "up" if mqtt_up else "down", pub_tel, pub_cat, pub_hlt, pending,
        )

    # ----- Estado hacia el visor -----

    def _open_serial(self) -> bool:
        """Abre el puerto del módulo de radio LoRa. True si quedó abierto; False si el
        puerto no está o falla (el módulo de radio LoRa no está conectado todavía). No
        lanza: el bucle reintenta hasta que la radio aparece."""
        try:
            # Una espera de SQLite no debe dejar un puerto abierto a medio inicializar.
            if self.buf.conn.execute("SELECT 1 FROM radio_identity LIMIT 1").fetchone():
                with transaction(self.buf.conn):
                    self.buf.conn.execute("DELETE FROM radio_identity")
            self.ser = serial.Serial(self.port, self.baud, timeout=SERIAL_IDLE_TIMEOUT_S)
            self._radio_open_failure = None
            self._serial_startup = SerialStartup()
            self._oled_restart_sent_at = None
            self._oled_restart_acknowledged = False
            return True
        except (serial.SerialException, OSError) as error:
            now = time.monotonic()
            reason = (type(error).__name__, error.errno)
            previous = getattr(self, '_radio_open_failure', None)
            attempts = previous[2] + 1 if previous else 1
            if not previous or reason != previous[1] or now - previous[0] >= 60:
                LOG.warning("event=radio.open_failed type=%s errno=%s attempts=%d retry=true",
                            *reason, attempts)
                last_warning = now
            else:
                last_warning = previous[0]
            self._radio_open_failure = (last_warning, reason, attempts)
            self.ser = None
            return False

    def _heartbeat(self, lora_link: bool) -> None:
        """Escribe el latido de estado al buffer. mqtt_enabled y
        mqtt_connected salen del publicador; lora_link lo pasa el llamador
        según tenga o no el puerto del módulo de radio LoRa abierto y operativo."""
        self._expire_registrations(time.monotonic())
        mqtt_en = bool(self.mqtt and self.mqtt.enabled)
        mqtt_up = bool(self.mqtt and self.mqtt.connected)
        self.buf.status_heartbeat(lora_link, mqtt_en, mqtt_up)
        self._reported_radio_link = lora_link
        gateway_metrics.record(self)
        operational_events.diagnostic_trace(self.buf.conn, 'gateway', radio_ready=lora_link,
            mqtt_connected=mqtt_up, received=self.n_rx, dropped=self.n_drop, acknowledged=self.n_ack)

    # ----- Estado hacia la pantalla OLED del módulo de radio LoRa -----

    @staticmethod
    def _wifi_ssid() -> str:
        """SSID del WiFi al que está asociado el gateway, o "" si no hay
        (cableado, sin asociar o herramienta ausente). No requiere root."""
        try:
            r = subprocess.run(["iwgetid", "-r"], capture_output=True,
                               text=True, timeout=2)
            ssid = r.stdout.strip()
            if r.returncode == 0 and ssid:
                return ssid
        except (OSError, subprocess.SubprocessError):
            pass
        # Respaldo con NetworkManager: la línea activa da el SSID.
        try:
            r = subprocess.run(["nmcli", "-t", "-f", "ACTIVE,SSID",
                                "dev", "wifi"], capture_output=True,
                               text=True, timeout=2)
            for line in r.stdout.splitlines():
                if line.startswith("yes:"):
                    return line.split(":", 1)[1]
        except (OSError, subprocess.SubprocessError):
            pass
        return ""

    @staticmethod
    def _lan_ips():
        return network_profile.connected_addresses()

    def _oled_origin(self, primary):
        if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
            from bacnet_points import host_network_snapshot
            interfaces = host_network_snapshot(self.db_path, time.time())
            if interfaces is None:
                # La red privada del contenedor no identifica las interfaces del equipo.
                return primary
            addresses = setup_state.physical_addresses(interfaces)
        else:
            addresses = self._lan_ips()
        return setup_state.display_origin(primary, addresses)

    def _node_counts(self) -> tuple[int, int] | None:
        """Lee el último recuento vigente de la misma instantánea que usa el visor."""
        if self.buf is None:
            return None
        try:
            row = self.buf.conn.execute(
                'SELECT online,total,observed_at FROM gateway_display_status WHERE id=1').fetchone()
            if row and row[0] is not None and 0 <= time.time() - row[2] <= gateway_metrics.DISPLAY_VALIDITY_S:
                return row[0], row[1]
        except sqlite3.Error as error:
            LOG.warning('event=radio.display_status_unavailable sqlite_errorcode=%s',
                        getattr(error, 'sqlite_errorcode', None))
        return None

    def _oled_operating(self, address: str) -> bytes:
        counts = self._node_counts()
        fields = '-' if counts is None else f'{counts[0]} {counts[1]}'
        return f'OLED_ACCESS {address} {fields}\n'.encode('ascii')

    def _record_wifi_display(self, phase, result):
        if self.buf is not None:
            operational_events.diagnostic_trace(self.buf.conn, 'wifi', available=phase != 'unavailable',
                connected=phase == 'connected', hotspot=phase == 'hotspot', reconnecting=phase == 'reconnecting',
                display_sent=result == 'sent')
        state = (phase, result)
        if getattr(self, '_wifi_display_state', None) == state:
            return
        self._wifi_display_state = state
        LOG.log(logging.INFO if result == 'sent' and phase != 'unavailable' else logging.WARNING,
                'event=wifi.recovery.display_state phase=%s result=%s', phase, result)

    def _update_restart_display(self, now):
        if now - self._oled_restart_checked_at >= 0.5:
            self._oled_restart_checked_at = now
            operation_id = maintenance.display_request()
            if operation_id != self._oled_restart_id:
                self._oled_restart_id = operation_id
                self._oled_restart_sent_at = None
                self._oled_restart_acknowledged = False
        if not self._oled_restart_id:
            return False
        if not self._oled_restart_acknowledged and (self._oled_restart_sent_at is None or now - self._oled_restart_sent_at >= 1):
            line = f'OLED_RESTART {self._oled_restart_id[:16]}\n'.encode('ascii')
            if self.ser.write(line) != len(line):
                raise OSError('short_radio_oled_restart_write')
            self._oled_restart_sent_at = now
        return True

    def _oled_locale(self) -> str:
        try:
            settings = json.loads(self.web_settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return protocol.OLED_DEFAULT_LOCALE
        locale = settings.get("locale") if isinstance(settings, dict) else None
        return locale if protocol.valid_oled_locale(locale) else protocol.OLED_DEFAULT_LOCALE

    def _oled_access(self):
        current = setup_state.configured()
        if current is not None:
            state, primary, _ = current
            address = self._oled_origin(primary)
            if not address:
                return b'OLED_ACCESS -\n'
            try:
                pending, active = state.display_status()
            except (setup_state.SetupError, OSError, sqlite3.Error) as error:
                LOG.warning('event=radio.setup_display_unavailable sqlite_errorcode=%s',
                            getattr(error, 'sqlite_errorcode', None))
                pending, active = None, False
            if pending is not None:
                code, remaining = pending
                return f'OLED_SETUP {address} {code} {remaining}\n'.encode('ascii')
            if active:
                return f'OLED_INSTALLING {address}\n'.encode('ascii')
            return self._oled_operating(address)

        identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or setup_state.DEFAULT_IDENTITY)
        try:
            address = self._oled_origin(setup_state.https_origin(json.loads(identity.read_text(encoding='utf-8'))['public_origin']))
            if not address:
                return b'OLED_ACCESS -\n'
        except (OSError, ValueError, KeyError, TypeError):
            return b'OLED_ACCESS -\n'
        return self._oled_operating(address)

    def push_oled(self) -> None:
        """Envía el idioma y el acceso web que corresponde al estado del Gateway."""
        if self.ser is None or self._update_restart_display(time.monotonic()):
            return
        wifi_status = wifi_recovery_client.request('status')
        phase = 'unavailable'
        if isinstance(wifi_status, dict) and wifi_status.get('phase') in wifi_recovery_client.PHASES:
            phase = wifi_status['phase']
            self._oled_recovery_active = phase in ('hotspot', 'reconnecting')
            try:
                with transaction(self.buf.conn):
                    operational_events.observe(self.buf.conn, 'gateway.wifi.recovery', phase,
                                               code='gateway.wifi.recovery', source='gateway',
                                               data={'state': phase}, initial=True)
            except sqlite3.Error as error:
                LOG.warning("event=wifi.recovery.log_unavailable sqlite_errorcode=%s",
                            getattr(error, 'sqlite_errorcode', None))
        status = (b'OLED_WIFI_CONNECTING\n' if phase == 'reconnecting' else
                  wifi_recovery_client.hotspot_line(wifi_status, os.environ.get('MODULINKR_WEB_PORT', '443')))
        # Sin confirmación del fin de la recuperación se deja caducar la pantalla de la radio.
        if not status and not self._oled_recovery_active:
            status = self._oled_access()
        update = f'OLED_LOCALE {self._oled_locale()}\n'.encode('ascii') + status if status else None
        if self._update_restart_display(time.monotonic()):
            return
        if update is None:
            self._record_wifi_display(phase, 'deferred')
            return
        try:
            if self.ser.write(update) != len(update):
                raise OSError('short_radio_oled_status_write')
            self._record_wifi_display(phase, 'sent')
        except (serial.SerialException, OSError):
            # El bucle principal detecta la desconexión en su lectura y
            # vuelve a la fase de reapertura; aquí no se propaga.
            self._record_wifi_display(phase, 'write_failed')

    # ----- Cambio de parámetros de red (§17.8, fase C3 del plan) -----

    def radio_profile(self) -> dict:
        """Los parámetros de radio vigentes, tal como se guardan y comparan."""
        return {
            "network_id": self.net_id,
            "freq_hz":    self.freq_hz,
            "sf":         self.sf,
            "bw_khz":     self.bw_khz,
            "max_ttl":    self.max_ttl,
            "sec_key":    self.sec_key.hex() if self.sec_key else "",
        }

    def _apply_profile(self, prof: dict) -> None:
        """Solicita a la radio un juego de parámetros.

        Se reasignan los atributos que ya usaba todo el servicio en vez de
        introducir un objeto de perfil: el resto del código los lee por su
        nombre y hereda el cambio sin tocar una línea. El bucle es de un solo
        hilo, así que el cambio es atómico desde el punto de vista de cualquier
        trama, que se construye entera dentro de una vuelta.

        La clave entra aquí junto a la frecuencia a propósito. Cambiarla es
        tan incomunicante como cambiar el canal, así que pertenece al mismo
        salto y a la misma vuelta atrás: separarlas daría un estado en el que
        el gateway escucha en el canal correcto y no entiende nada.
        """
        key_hex = prof.get("sec_key") or ""
        profile = (int(prof["network_id"]), int(prof["freq_hz"]), int(prof["sf"]),
                   int(prof["bw_khz"]), bytes.fromhex(key_hex) if key_hex else None)
        if profile != (self.net_id, self.freq_hz, self.sf, self.bw_khz, self.sec_key):
            if self._replacement_radio_profile_initialized:
                self._rotate_replacement_radio_profile()
            self._beacon_after_welcome = 0.0
            self._welcome_relay_s = 0.0
            self._radio_acks.clear()
            self._radio_replies.clear()
            self.reg_partial.clear()
            self.reg_completed.clear()
        self.net_id, self.freq_hz, self.sf, self.bw_khz, self.sec_key = profile
        self.max_ttl = int(prof["max_ttl"])
        self._refresh_network_label()
        self.push_radio()

    def _refresh_network_label(self):
        self.net_label = (f"Red Modulinkr: {self._net_name} - ID: {self.net_id}"
                          if self._net_name else f"ID de Red Modulinkr: {self.net_id}")

    def _report_portable_radio(self, generation, profile, ready):
        report = (generation, profile, ready)
        if report != self._portable_radio_report:
            backup_radio_profile.report_profile(self.db_path, profile, self.identity.uid, generation, ready)
            self._portable_radio_report = report

    def _portable_radio_tick(self, now):
        if not self._portable_radio_enabled or now < self._portable_radio_next_poll:
            return
        self._portable_radio_next_poll = now + 1.0
        try:
            if self.mig is not None or backup_radio_profile.migration_active(self.buf.conn):
                return
            self._portable_radio_loaded = False
            request = backup_radio_profile.requested_profile(self.db_path)
            if request is not None:
                desired, profile = request
                if desired['device_uid'] != self.identity.uid:
                    raise ValueError('gateway_radio_identity_mismatch')
                if desired['generation'] != self._portable_radio_request:
                    if desired.get('radio_sessions_reserved') and not self.identity.refresh_reservation():
                        raise ValueError('gateway_radio_sessions_unavailable')
                    self._portable_radio_region = profile.values['region']
                    self._radio_band = profile.values.get('band')
                    self._radio_tx_dbm = profile.values.get('tx_power_dbm', 10)
                    self._apply_profile(profile.service_profile())
                    self._portable_radio_generation = desired['generation']
                    self._portable_radio_request = desired['generation']
            elif self._portable_radio_request is not None:
                raise ValueError('gateway_radio_profile_missing')
            values = self.radio_profile()
            key = values.pop('sec_key')
            values['frequency_hz'] = values.pop('freq_hz')
            values.update(region=self._portable_radio_region, security_enabled=bool(key))
            if self._radio_band in ('HF', 'LF'):
                values.update(band=self._radio_band, tx_power_dbm=self._radio_tx_dbm)
            profile = backup_radio_profile.validate_profile(values, key)
            if request and not request[1].equivalent(profile):
                raise ValueError('gateway_radio_generation_mismatch')
            self._portable_radio_loaded = request is not None or not self._radio_setup_pending
            self._report_portable_radio(self._portable_radio_generation, profile, self.radio_link_ready())
            self._portable_radio_error = False
        except (OSError, sqlite3.Error, ValueError) as error:
            if isinstance(error, sqlite3.Error):
                LOG.warning('event=radio.profile_unavailable sqlite_errorcode=%s',
                            getattr(error, 'sqlite_errorcode', None))
            self._portable_radio_loaded = False
            if self._portable_radio_report and self._portable_radio_report[2]:
                generation, previous, _ = self._portable_radio_report
                try:
                    self._report_portable_radio(generation, previous, False)
                except (OSError, ValueError):
                    pass
            if not self._portable_radio_error:
                LOG.warning("event=radio.recovery_profile_unavailable")
            self._portable_radio_error = True

    def migration_load(self) -> None:
        """Restaura solo el salto confirmado. El reparto conserva sus acuses al reiniciar."""
        self.mig = self.buf.migration_active()
        if self.mig is not None and self.mig["state"] == "saltada":
            self._apply_profile(self.mig["new_profile"])
            self.migration_radio_profile = "nuevo"
            LOG.warning("event=network_migration.resumed id=%d state=recovering "
                        "recovery_until_epoch=%d",
                        self.mig["id"], self.mig["recov_until"])

    def _migration_current(self) -> bool:
        # Se consulta dentro del mismo bloqueo de ejecución que protege el
        # envío o el salto. Un cierre puede preceder a otra operación.
        current = self.buf.migration_active()
        if current is None or current["id"] != self.mig["id"]:
            if self.migration_radio_profile == "viejo":
                self._apply_profile(self.mig["new_profile"])
                self.migration_radio_profile = "nuevo"
            self.mig = None
            self._migration_last_scan_s = 0
            return False
        self.mig = current
        return True

    @staticmethod
    def _patch_network_profile(config_text: str, network_profile: dict) -> str:
        """Mete los parámetros de red nuevos en el config de un nodo.

        Se parchea SU config, campo a campo, en vez de mandarle uno fabricado
        aquí. El gateway no sabe lo que lleva dentro un nodo (qué lee, con qué
        función Modbus, con qué escala), y un config inventado con lo poco que
        sabe sería válido, el nodo lo aplicaría y se quedaría vivo, en línea y
        midiendo nada.
        """
        cfg = json.loads(config_text)
        # Las rutas son las que lee el nodo, ni una más: `transport.lora` y
        # `transport.mesh` (node-config.md, y config.cpp que es quien manda).
        #
        # La primera versión escribía en un `lora` de primer nivel, que el nodo
        # ignora por completo. El resultado fue el peor posible: el nodo
        # aceptaba la configuración, contestaba que la aplicaba, reiniciaba, y
        # arrancaba con la radio de antes. Todo parecía ir bien y el cambio no
        # ocurría. El TTL pertenece al bloque compartido transport.lora.
        tr = cfg.setdefault("transport", {})
        lora = tr.setdefault("lora", {})
        lora["frequency_hz"] = int(network_profile["freq_hz"])
        lora["sf"]           = int(network_profile["sf"])
        lora["bw_khz"]       = int(network_profile["bw_khz"])
        lora["network_id"]   = int(network_profile["network_id"])
        # La seguridad cuelga de transport.lora, no de mesh.
        key_name = network_profile.get("sec_key") or ""
        seg = lora.setdefault("security", {})
        seg["enabled"] = bool(key_name)
        if key_name:
            seg["key"] = key_name
        else:
            seg.pop("key", None)
        lora["max_ttl"] = int(network_profile["max_ttl"])
        tr.setdefault("mesh", {}).pop("max_ttl", None)
        # Y se limpia el bloque de primer nivel que dejó aquella versión: es
        # basura que el nodo arrastra en su config y que solo confunde a quien
        # lo lea.
        cfg.pop("lora", None)
        cfg.pop("mesh", None)
        return json.dumps(cfg, ensure_ascii=False, indent=2)

    def migration_distribution_tick(self, now: float) -> None:
        """Reparte la configuración nueva a cada nodo, sin intervención.

        Encadena tres piezas que ya existían sueltas: leer el config del nodo,
        actualizar los parámetros de red y devolverle su configuración.
        Antes esto era trabajo del operador, nodo por nodo, que en una red de
        veinte son veinte ocasiones de teclear mal un número y perder un nodo
        hasta la siguiente visita.

        Va de uno en uno porque los canales de lectura y de escritura son de
        uno en uno: no es una limitación de aquí, es la del medio.
        """
        if self.buf is None or self.mig is None:
            return
        if self.mig["state"] != "programada":
            return
        if now - self._migration_last_distribution_check < 3.0:
            return
        self._migration_last_distribution_check = now
        if not self._migration_current():
            return

        storage_rows = self.buf.list_migration_distribution(self.mig["id"])

        for f in storage_rows:
            if f["state"] in ("done", "failed"):
                continue

            if f["state"] == "leyendo":
                storage_row = self.buf.conn.execute(
                    "SELECT state, config, detail FROM config_read WHERE id = ?",
                    (f["read_id"],)).fetchone()
                if storage_row is None or storage_row[0] in ("pending", "reading"):
                    return            # se espera, y no se toca a nadie más
                if storage_row[0] != "done" or not storage_row[1]:
                    self.buf.update_migration_distribution(
                        self.mig["id"], f["origin"], "failed",
                        detail=f"no se pudo leer su config: {storage_row[2] or storage_row[0]}")
                    continue
                try:
                    updated_config = self._patch_network_profile(storage_row[1], self.mig["new_profile"])
                except (ValueError, KeyError, TypeError) as e:
                    self.buf.update_migration_distribution(self.mig["id"], f["origin"], "failed",
                                           detail=f"config ilegible: {e}")
                    continue
                # Sin cita: `apply_at` a cero es "aplícalo ya". El nodo valida,
                # guarda, CONTESTA y entonces reinicia, con un segundo y medio
                # de margen para que su respuesta salga por aire antes de que
                # su radio cambie de parámetros. Eso es lo que permite prescindir
                # de una hora acordada: el "ok, salto" llega por los parámetros
                # viejos, que es donde el gateway sigue escuchando.
                with transaction(self.buf.conn):
                    cur = self.buf.conn.execute(
                        """INSERT INTO config_push (origin, config, created_ts,
                                                    state, apply_at)
                           VALUES (?, ?, ?, 'pending', 0)""",
                        (f["origin"], updated_config, time.time()))
                    self.buf.update_migration_distribution(self.mig["id"], f["origin"], "enviando",
                                           push_id=cur.lastrowid,
                                           detail="config parcheada, enviando")
                return

            if f["state"] == "enviando":
                storage_row = self.buf.conn.execute(
                    "SELECT state, detail FROM config_push WHERE id = ?",
                    (f["push_id"],)).fetchone()
                if storage_row is None or storage_row[0] in ("pending", "sending",
                                               "committing"):
                    return
                ok = storage_row[0] == "done"
                self.buf.update_migration_distribution(
                    self.mig["id"], f["origin"], "done" if ok else "failed",
                    detail=("citado para el salto" if ok
                            else f"no se pudo enviar: {storage_row[1] or storage_row[0]}"))
                continue

            # pendiente: se le pide su config, si los canales están libres
            if self.cfg_rx is not None or self.cfg_tx is not None:
                return
            with transaction(self.buf.conn):
                cur = self.buf.conn.execute(
                    """INSERT INTO config_read (origin, created_ts, state)
                       VALUES (?, ?, 'pending')""", (f["origin"], time.time()))
                self.buf.update_migration_distribution(self.mig["id"], f["origin"], "leyendo",
                                       read_id=cur.lastrowid,
                                       detail="leyendo su config")
            LOG.info("event=network_migration.distributing id=%d origin=%d", self.mig["id"],
                     f["origin"])
            return

    def _migration_distribution_counts(self) -> tuple:
        """Cuántos nodos han confirmado el salto y cuántos faltan."""
        if self.buf is None or self.mig is None:
            return 0, 0
        storage_rows = self.buf.list_migration_distribution(self.mig["id"])
        ready_nodes = sum(1 for f in storage_rows if f["state"] == "done")
        pending_items = sum(1 for f in storage_rows if f["state"] != "done")
        return ready_nodes, pending_items

    def migration_tick(self, now_mono: float) -> None:
        """Cambia de perfil tras el reparto y atiende las solicitudes de rescate."""
        if self.mig is None:
            # Una operación programada con el servicio ya en marcha hay que
            # verla. Antes solo se leía al arrancar, así que programarla desde
            # el visor no hacía nada: ni reparto, ni salto, y el panel se
            # quedaba en "citados 0 de N" sin que nada lo explicara. Se mira
            # cada pocos segundos, que para algo que se programa con minutos
            # de antelación sobra.
            if int(time.time()) - self._migration_last_scan_s < 5:
                return
            self._migration_last_scan_s = int(time.time())
            self.mig = self.buf.migration_active() if self.buf else None
            if self.mig is None:
                return
            LOG.warning("event=network_migration.loaded id=%d state=scheduled apply_at_epoch=%d",
                        self.mig["id"], self.mig["apply_at"])

        wall_now = int(time.time())

        # Se relee la fila cada pocos segundos porque el botón de rescate lo
        # pulsa el visor, que no habla por radio: deja la petición en la base.
        if wall_now - self._migration_last_reload_s >= 3:
            self._migration_last_reload_s = wall_now
            if not self._migration_current():
                return

        # El cierre se recoge incluso si se ha perdido la hora de confianza.
        if not self._clock_ok():
            return

        if self.mig["state"] == "programada":
            # El gateway salta cuando TODOS han dicho que saltan, no a una hora.
            #
            # Se defendió mucho la cita a hora fija, contra este caso: que el
            # "ok, salto" de un nodo se pierda, el nodo salte y el gateway no,
            # y queden en mundos distintos sin poder oírse. Pero ese nodo no se
            # queda huérfano: aplicar un config y no conseguir registrarse en
            # cuatro minutos lo revierte SOLO, y vuelve a los parámetros viejos
            # donde el gateway sigue estando. La red de seguridad ya existía y
            # es mejor que la cita, porque no depende de que nadie acierte una
            # hora por adelantado.
            ready_nodes, pending_items = self._migration_distribution_counts()
            if pending_items and not self.mig.get("saltar_igual"):
                return
            if not ready_nodes or not self._migration_current():
                return
            self._apply_profile(self.mig["new_profile"])
            self.migration_radio_profile = "nuevo"
            self.buf.migration_state(self.mig["id"], "saltada",
                                     f"salto solicitado en epoch {wall_now}")
            self.mig["state"] = "saltada"
            LOG.warning("event=network_migration.switch_requested id=%d "
                        "network_id=%d freq=%d sf=%d bw=%d",
                        self.mig["id"], self.net_id, self.freq_hz,
                        self.sf, self.bw_khz)
            return

        # Cierre por vencimiento del plazo de recuperación. Los que no hayan
        # vuelto para entonces necesitan cable, y eso lo dice el visor con
        # nombres; aquí solo se deja de gastar aire en esperarlos.
        if wall_now >= self.mig["recov_until"]:
            if self.migration_radio_profile != "nuevo":
                self._apply_profile(self.mig["new_profile"])
                self.migration_radio_profile = "nuevo"
            self.buf.migration_state(self.mig["id"], "cerrada",
                                     "vencido el plazo de recuperación")
            LOG.warning("event=network_migration.recovery_completed id=%d",
                        self.mig["id"])
            self.mig = None
            return

        # Ir a buscar rezagados solo cuando alguien lo pide, y quedarse el
        # tiempo que el rescate necesita.
        #
        # Antes esto era una alternancia automática: quince segundos en los
        # parámetros viejos cada cinco minutos durante 24 horas. Dos cosas
        # estaban mal. Mientras el gateway está en los viejos NO OYE a los
        # nodos que sí saltaron, así que la red buena se quedaba sorda el 5 %
        # del tiempo para atender a nadie. Y quince segundos daban para VER al
        # rezagado, no para rescatarlo: verlo es un beacon y un registro, un
        # segundo; volver a citarlo es escribirle su configuración, veinte.
        #
        # El plazo de arriba lo pone quien pulsa el botón, con la duración
        # calculada en _plazo_rescate. Y tiene techo: pasados noventa segundos
        # sin beacon, los nodos que ya migraron dan al padre por perdido y se
        # ponen a buscar supernodo, o sea que un rescate largo rompe a los que
        # estaban bien para atender al que no.
        rescue_until = self.mig.get("rescate_hasta") or 0
        active_profile_name = "viejo" if rescue_until and wall_now < rescue_until else "nuevo"
        if active_profile_name == self.migration_radio_profile:
            return

        self.migration_radio_profile = active_profile_name
        self._apply_profile(self.mig["old_profile"] if active_profile_name == "viejo"
                            else self.mig["new_profile"])
        if active_profile_name == "viejo":
            # Beacon inmediato al entrar: esperar al periódico desperdiciaría
            # media ventana. El rezagado está escuchando sin padre, así que
            # este beacon es exactamente lo que necesita para volver.
            self.send_beacon()
        LOG.info("event=network_migration.radio_requested id=%d parameter_set=%s%s",
                 self.mig["id"], "old" if active_profile_name == "viejo" else "new",
                 f" rescue_until_epoch={int(rescue_until)}" if active_profile_name == "viejo"
                 else "")

    def migration_note_rx(self, origin: int) -> None:
        """Anota en el pase de lista a quién se oye, y en qué mundo."""
        if self.mig is None or self.mig["state"] != "saltada":
            return
        if 1 <= origin <= 254:
            self.buf.migration_seen(self.mig["id"], origin, self.migration_radio_profile)

    def _reset_radio_link(self, *, keep_pending_profile=False):
        self._profile_warnings.clear()
        self._radio_profile = None
        if not keep_pending_profile:
            self._pending_radio_profile = None
        self._radio_profile_retry_at = 0.0
        self._radio_rx_ready = False
        self._finish_welcome_relay(self.radio_tx_available_at)
        self._radio_completion = None

    def _warn_radio_profile(self, message, *args):
        if message not in self._profile_warnings:
            self._profile_warnings.add(message)
            LOG.warning(message, *args)

    def _confirm_radio_profile(self, operation_id, applied, status, rx_status, valid):
        pending = self._pending_radio_profile
        if pending is None or operation_id != pending[0] or time.monotonic() >= pending[2]:
            return
        self._pending_radio_profile = None
        if valid and status == 0 and applied == pending[1] == self._desired_radio_profile():
            self._radio_profile = applied
            self._radio_profile_retry_at = 0.0
            self._set_radio_rx_state(rx_status)
            if rx_status == 0:
                LOG.info("event=radio.profile_confirmed network_id=%d freq_hz=%d sf=%d bw_khz=%d tx_dbm=%d band=%s",
                         *applied)
            else:
                self._warn_radio_profile("event=radio.profile_receive_failed operation_id=%s status=%d",
                                         operation_id, rx_status)
            self._serial_startup.send_once(self.ser)
            return
        self._radio_profile_retry_at = time.monotonic() + RADIO_PROFILE_REPLY_S
        self._warn_radio_profile("event=radio.profile_unconfirmed operation_id=%s status=%d rx_status=%d valid=%s "
                                 "network_id=%d freq_hz=%d sf=%d bw_khz=%d tx_dbm=%d band=%s",
                                 operation_id, status, rx_status, str(valid).lower(), *applied)

    def push_radio(self) -> None:
        """Solicita el perfil y espera el acuse sin bloquear el bucle."""
        if self.ser is None:
            return
        now = time.monotonic()
        self._serial_startup.expire(now)
        desired = self._desired_radio_profile()
        if desired is None:
            if self._portable_radio_loaded and not (self._radio_setup_pending and self._radio_band in (None, 'UNCONFIRMED')):
                self._warn_radio_profile("event=radio.profile_invalid")
            self._pending_radio_profile = None
            self._radio_profile = None
            self._radio_rx_ready = False
            return
        pending = self._pending_radio_profile
        if pending is not None and pending[1] == desired:
            if now < pending[2]:
                return
            self._pending_radio_profile = None
            self._warn_radio_profile("event=radio.profile_timeout operation_id=%s", pending[0])
        if now < max(self.radio_tx_available_at, self._radio_profile_retry_at) or self.radio_link_ready():
            return
        operation_id = secrets.token_hex(8)
        net_id, freq, sf, bw, power, band = desired
        line = f"RADIO {operation_id} {net_id} {freq} {sf} {bw} {power} {band}\n".encode("ascii")
        self._radio_profile = None
        self._radio_rx_ready = False
        if self.ser.write(line) != len(line):
            raise OSError("short_radio_profile_write")
        deadline = now + RADIO_PROFILE_REPLY_S
        if self._serial_startup.first_profile:
            deadline += SERIAL_STARTUP_MAX_S + RADIO_CDC_WAIT_S
            self._serial_startup.first_profile = False
        self._pending_radio_profile = (operation_id, desired, deadline)

    # ----- Bucle principal -----

    def _note_campaign_database_busy(self, error, phase, *, conn=None, campaign_ids=()):
        error_code = getattr(error, 'sqlite_errorcode', 0)
        if not is_busy(error):
            return False
        now = time.time()
        if conn is not None:
            rollback_owned(conn)
            # Se comprueba si cambió la campaña entre la primera lectura y el bloqueo.
            conn.execute('PRAGMA busy_timeout=0')
            try:
                campaign_ids = tuple(cid for (cid,) in conn.execute(_SCHEDULED_CAMPAIGNS_SQL))
            except sqlite3.Error as read_error:
                if not is_busy(read_error):
                    raise
        for campaign_id in campaign_ids:
            first, last = self._campaign_errors_pending.get(campaign_id, (now, now))
            self._campaign_errors_pending[campaign_id] = (min(first, now), max(last, now))
        if not self._campaign_database_busy:
            LOG.warning('event=firmware_campaign.database_busy phase=%s campaign_count=%d sqlite_errorcode=%d',
                        phase, len(campaign_ids), error_code)
        self._campaign_database_busy = True
        return True

    def _run_campaign_tick(self, campaign_images):
        import firmware_incidents
        import firmware_network
        import firmware_schedule

        conn = self.buf.conn
        if conn.in_transaction:
            raise sqlite3.OperationalError('campaign_transaction_active')
        previous_timeout = conn.execute('PRAGMA busy_timeout').fetchone()[0]
        # Se limita la espera de SQLite solo durante el turno de la campaña.
        conn.execute('PRAGMA busy_timeout=25')
        scheduled = ()
        already_reserved = getattr(self, '_firmware_network_busy', False)
        try:
            try:
                scheduled = tuple(cid for (cid,) in conn.execute(_SCHEDULED_CAMPAIGNS_SQL))
                firmware_network.tick(self, campaign_images)
                firmware_schedule.tick(conn, campaign_images)
            except (ValueError, OSError, sqlite3.Error) as error:
                if self._note_campaign_database_busy(error, 'scheduling', conn=conn, campaign_ids=scheduled):
                    # Si falló el acceso a la base, se conserva la reserva previa hasta el siguiente turno.
                    if already_reserved:
                        self._firmware_network_busy = True
                    return
                LOG.exception('event=firmware_campaign.tick_failed')
                try:
                    with conn:
                        firmware_incidents.execution_error(conn, time.time())
                except sqlite3.Error as storage_error:
                    if self._note_campaign_database_busy(storage_error, 'incident_storage', conn=conn, campaign_ids=scheduled):
                        return
                    LOG.exception('event=firmware_campaign.incident_storage_failed')
            else:
                try:
                    now = time.time()
                    with conn:
                        for cid, (first, last) in self._campaign_errors_pending.items():
                            firmware_incidents.record_scheduling_contention(conn, cid, first, last)
                        recovered = self._campaign_errors_pending.keys() | {
                            cid for (cid,) in conn.execute(_SCHEDULED_CAMPAIGNS_SQL)
                        }
                        for cid in recovered:
                            firmware_incidents.resolve(conn, cid, '', now, codes={'execution_failed'})
                    self._campaign_errors_pending.clear()
                except sqlite3.Error as storage_error:
                    if self._note_campaign_database_busy(storage_error, 'incident_recovery'):
                        return
                    LOG.exception('event=firmware_campaign.incident_storage_failed')

            if time.monotonic() - self._campaign_incident_at >= 5:
                self._campaign_incident_at = time.monotonic()
                try:
                    with conn:
                        firmware_incidents.poll(conn, campaign_images, service=self)
                except (ValueError, OSError, sqlite3.Error) as poll_error:
                    if self._note_campaign_database_busy(poll_error, 'incident_poll'):
                        return
                    LOG.exception('event=firmware_campaign.incident_poll_failed')
            self._campaign_database_busy = False
        except TransactionRecoveryError as error:
            if error.connection is conn:
                previous_timeout = None
            raise
        finally:
            if previous_timeout is not None:
                conn.execute(f'PRAGMA busy_timeout={previous_timeout}')

    def _record_radio_disconnect(self):
        self._radio_writes.pop('radio_identity', None)
        self._radio_turns.cancel('radio_identity')
        with self.buf.conn:
            self.buf.conn.execute("DELETE FROM radio_identity")

    def _checkpoint_radio(self, now, backlog):
        """Consolida el WAL entre turnos sin esperar a que termine una lectura."""
        interval = RADIO_BACKLOG_CHECKPOINT_INTERVAL_S if backlog else RADIO_CHECKPOINT_INTERVAL_S
        if now - self._radio_checkpoint_at < interval:
            return
        conn = self.buf.conn
        if conn.in_transaction or self._radio_checkpoint_changes == conn.total_changes:
            return
        self._radio_checkpoint_at = now
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                return
            try:
                busy, pages, saved = conn.execute('PRAGMA main.wal_checkpoint(PASSIVE)').fetchone()
            except sqlite3.Error as error:
                code = getattr(error, 'sqlite_errorcode', sqlite3.SQLITE_ERROR)
                if self._radio_checkpoint_error != code:
                    self._radio_checkpoint_error = code
                    LOG.warning('event=radio.checkpoint_failed sqlite_errorcode=%s retry=true', code)
            else:
                # Si una copia conserva su lectura, se reintenta aunque no lleguen más tramas.
                if not busy and saved == pages:
                    self._radio_checkpoint_changes = conn.total_changes
                    if self._radio_checkpoint_error is not None:
                        LOG.info('event=radio.checkpoint_resumed')
                        self._radio_checkpoint_error = None

    def _read_radio(self, reader, pending, turns, *, drain=True):
        # Se conserva el orden de las tramas. Los acuses del puerto no esperan
        # a que termine una escritura de otra conexión.
        # Después de reiniciar, una trama guardada se valida con el perfil activo.
        def receive(line, received_at):
            self._radio_received_at = received_at
            try:
                self.handle_rx_line(line)
            finally:
                self._radio_received_at = None

        ready = pending and self.radio_link_ready()
        if ready and drain:
            with setup_state.runtime_write_access() as allowed:
                if allowed:
                    # Se deja sitio para otra ráfaga sin monopolizar el servicio al bajar la ocupación.
                    depth = len(pending)
                    if depth > pending.maxlen // 2:
                        limit = 64
                    elif depth > pending.maxlen // 4:
                        limit = 32
                    else:
                        limit = 16
                    for item in pending.drain(limit):
                        line, received_at = (item, None) if isinstance(item, str) else item
                        if not turns.run('radio_receive', receive, line, received_at):
                            break
        lines = reader.read(SERIAL_IDLE_TIMEOUT_S if drain else 0)
        read_at = time.monotonic()
        for line, received_at in lines:
            if not line.startswith('[rx] #'):
                # Cada acuse es independiente, incluso durante la espera de un aviso de versión.
                try:
                    self.handle_rx_line(line)
                except sqlite3.Error as error:
                    turns.defer('radio_status', error)
                else:
                    turns.complete('radio_status')
                continue
            if not pending and turns.run('radio_receive', receive, line, received_at):
                continue
            try:
                if pending.append((line, received_at)):
                    continue
            except sqlite3.Error as error:
                LOG.error('event=radio.storage_failed code=%s', getattr(error, 'sqlite_errorname', 'unknown'))
            self.n_drop += 1
        return read_at

    def _drain_runtime_controls(self, run_campaign_timers):
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                return
            self._fence_replaced_node_operations()
            run_campaign_timers()
            self.mqtt.drain_commands(self)
            mesh_config.tick(self)
            node_commands.tick(self)
            raw_commands.tick(self)

    def _advance_radio_controls(self, now):
        with setup_state.runtime_write_access() as allowed:
            if not allowed:
                return
            # El reparto de la migración precede al resto de la cola.
            self._fence_replaced_node_operations()
            self.migration_distribution_tick(now)
            if self.migration_radio_profile != "nuevo":
                return
            # El sondeo corto permite encolar las operaciones largas.
            node_maintenance.tick(self, now)
            self.probe_tick(now)
            self.quiet_tick(now)
            self.config_tick(now)
            self.config_read_tick(now)
            # La orden de instalar precede a la difusión de la misma imagen.
            self.bcast_install_tick(now)
            self.campaign_broadcast_install_tick(now)
            self.bcast_tick(now)

    def _prepare_storage(self):
        import firmware_campaigns
        import node_remote_backup
        with self.buf.conn:
            self.buf.conn.execute("DELETE FROM radio_identity")
            self.buf.conn.execute("UPDATE gateway_status SET lora_link=0 WHERE id=1")
            node_remote_backup.ensure_schema(self.buf.conn)
        if self.buf_max is None:
            self.buf.adjust_capacity(self.buffer_hours)
        with self.buf.conn:
            firmware_campaigns.initialize(self.buf.conn)

    def run(self) -> int:
        turns = DatabaseTurns()
        self.buf = turns.initialize(GatewayBuffer, self.db_path, self.buf_max)
        turns.connection = self.buf.conn
        turns.initialize(self._prepare_storage)
        turns.initialize(self._rotate_replacement_radio_profile)
        self.identity = WireIdentity(self.buf.conn)
        next_capacity_check = time.monotonic() + 60
        campaign_tick_at = 0.0
        campaign_images = Path(os.environ.get('MODULINKR_FIRMWARE_IMAGES', str(Path(self.db_path).parent / 'firmware-images')))
        epoch_now, monotonic_now = time.time(), time.monotonic()
        for ts,toa in self.buf.conn.execute('SELECT ts,toa_ms FROM gateway_airtime WHERE ts>? ORDER BY ts',(epoch_now-3600,)):
            self.duty.add(monotonic_now-(epoch_now-ts),toa)

        # Modo de depuración Modbus por nodo, para etiquetar cada línea de
        # modbus-debug sin consultar la base de datos por trama. Se siembra
        # con lo último guardado: el NODE_HEALTH que lo trae solo se emite al
        # arrancar el nodo, así que sin esta siembra el servicio quedaría
        # ciego hasta el siguiente arranque de cada nodo.
        self.mb_debug = self.buf.mb_debug_all()
        if self.mb_debug:
            LOG.info("event=modbus_debug.state_loaded nodes=%d",
                     len(self.mb_debug))

        # Antes del primer beacon se recupera el perfil de un salto ya realizado.
        self.migration_load()
        LOG.info("event=service.started buffer=%s buffer_max=%d network_id=%d beacon_interval_s=%.0f stats_interval_s=%.0f",
                 self.db_path, self.buf.max_entries, self.net_id, self.beacon_s, self.stats_s)
        LOG.info("event=radio_security.configured version=2.2 mode=%s",
                 "aes-ccm" if self.sec_key else "plaintext")

        # Publicador MQTT hacia el broker cloud. Drena el buffer (telemetría
        # y catálogos) marcando published=1 solo tras el PUBACK. Si no hay
        # host configurado arranca deshabilitado y las muestras se acumulan.
        self.mqtt = MqttPublisher(self.buf)
        self.mqtt.start()
        from node_remote_backup import RemoteNodeBackups

        self.remote_backups = RemoteNodeBackups(self.db_path)
        self.gateway_recovery = RadioRecovery(self.db_path)

        # Primer beacon al arrancar, luego cada beacon_s.
        last_beacon = 0.0
        last_stats  = time.monotonic()
        last_drain  = 0.0
        last_hb     = 0.0
        last_oled   = 0.0
        serial_reader = None
        pending_rx = self.buf.inbox.queue(f'radio:{self.net_id}', 256, logger=LOG)
        pending_routes = turns.initialize(lambda: self.buf.pending_routes)

        def record_disconnect():
            if not turns.run('radio_disconnect', self._record_radio_disconnect, retry_io=True):
                return False
            turns.run('heartbeat', self._heartbeat, False)
            return True

        def release_setup_port():
            nonlocal serial_reader
            if serial_reader is not None:
                serial_reader.close()
                serial_reader = None
            if self.ser is not None:
                self.ser.close()
                self.ser = None
            self._reset_radio_link()
            record_disconnect()

        def poll_radio_if_due():
            nonlocal last_read
            # Entre tareas se atiende un bloque del puerto sin repetir el vaciado.
            # Con más de media cola ocupada se deja espacio antes de volver a leer.
            if (time.monotonic() - last_read >= RADIO_POLL_INTERVAL_S
                    and self.mig is None and not self.buf.conn.in_transaction
                    and len(pending_rx) <= pending_rx.maxlen // 2):
                last_read = self._read_radio(serial_reader, pending_rx, turns, drain=False)
                self._flush_radio_replies()

        def run_campaign_timers():
            nonlocal campaign_tick_at
            now = time.monotonic()
            # La confirmación de la radio incluye el tiempo de transmisión y la guarda de recepción.
            if now - campaign_tick_at >= 1 or (getattr(self, '_firmware_fast_pending', False)
                                                and now >= self.radio_tx_available_at):
                campaign_tick_at = now
                self._firmware_fast_pending = False
                self._run_campaign_tick(campaign_images)

        try:
            # El hilo de radio debe volver a leer el puerto aunque otra conexión esté escribiendo.
            self.buf.conn.execute('PRAGMA busy_timeout=25')
            # Se conserva la sincronización FULL de cada escritura. El trabajo acumulado
            # durante una copia se atiende entre turnos y en esta misma conexión.
            self.buf.conn.execute('PRAGMA wal_autocheckpoint=0')
            setup = setup_state.configured()
            next_setup_check = 0.0
            while True:
                active = self.buf.conn.in_transaction
                try:
                    if setup and not active and time.monotonic() >= next_setup_check:
                        next_setup_check = time.monotonic() + 1
                        setup = setup_state.configured()
                        if setup:
                            try:
                                setup_radio.process(setup[0], self.port, release_setup_port)
                            except (OSError, sqlite3.Error, setup_state.SetupError) as error:
                                LOG.warning('event=setup.radio_unavailable type=%s', type(error).__name__)
                    self._checkpoint_radio(time.monotonic(), len(pending_rx) >= 32)
                    self._portable_radio_tick(time.monotonic())
                    if pending_routes or self._radio_writes:
                        with setup_state.runtime_write_access() as allowed:
                            if allowed:
                                for name in tuple(self._radio_writes):
                                    self._retry_radio_event(name)
                                if pending_routes:
                                    try:
                                        turns.run('lora_return_routes', self.buf.flush_lora_return_routes, self.net_id)
                                    except sqlite3.Error as error:
                                        # Se conserva la cola hasta que se repare el almacén y se reinicie el servicio.
                                        LOG.error('event=route.recovery_failed sqlite_errorcode=%s retry=false',
                                                  getattr(error, 'sqlite_errorcode', None))
                                        pending_routes = None
                    # Fase sin radio: el módulo de radio LoRa no está (desenchufado o aún no
                    # abierto). El servicio no muere por eso: sigue latiendo con
                    # lora abajo (el visor lo ve al instante), drena lo pendiente
                    # al broker y reintenta abrir el puerto una vez por segundo.
                    if self.ser is None:
                        reported = 'radio_disconnect' in turns.waits and record_disconnect()
                        if 'radio_disconnect' in turns.waits or not self._open_serial():
                            if not reported:
                                turns.run('heartbeat', self._heartbeat, False)
                            now = time.monotonic()
                            # El camino NB-IoT importa sobre todo aquí (sin radio):
                            # es cuando los nodos entregan por failover.
                            turns.run('mqtt_receive', self.mqtt.drain_nbiot)
                            turns.run('controls', self._drain_runtime_controls, run_campaign_timers)
                            if now - last_drain >= self.drain_s:
                                last_drain = now
                                turns.run('publish', self.mqtt.drain)
                            turns.complete('runtime')
                            time.sleep(1.0)
                            continue
                        LOG.info("event=radio.opened port=%s baud=%d", self.port, self.baud)
                        self._reset_radio_link()
                        last_beacon = 0.0   # beacon inmediato al recuperar la radio
                        last_oled   = 0.0   # y estado inmediato a la pantalla

                    if serial_reader is None:
                        serial_reader = radio_rx_parser.SerialPortReader(self.ser)
                    had_restart = self._oled_restart_id is not None
                    restarting = self._update_restart_display(time.monotonic())
                    if had_restart and not restarting:
                        last_oled = float('-inf')
                    last_read = self._read_radio(serial_reader, pending_rx, turns)
                    # Cambiar de perfil descarta las respuestas pendientes del perfil anterior.
                    with setup_state.runtime_write_access() as allowed:
                        if allowed:
                            self.migration_tick(time.monotonic())
                    self.push_radio()
                    self._flush_radio_replies()
                    self._flush_node_replacement_radio()
                    self._flush_gateway_recovery_radio()
                    poll_radio_if_due()
                    now = time.monotonic()
                    turns.run('mqtt_receive', self.mqtt.drain_nbiot)
                    poll_radio_if_due()
                    if not pending_rx:
                        turns.run('controls', self._drain_runtime_controls, run_campaign_timers)
                        poll_radio_if_due()
                    # El beacon espera a que el aire quede libre. No se toca
                    # `last_beacon`, así que se reintenta en la vuelta
                    # siguiente y sale con unos milisegundos de retraso en vez
                    # de salir pegado a un fragmento y perderse.
                    beacon_due = self._beacon_requested or now - last_beacon >= self.beacon_s
                    if beacon_due and self.radio_tx_ready():
                        with setup_state.runtime_write_access() as allowed:
                            if allowed and self.send_beacon():
                                last_beacon = time.monotonic()
                                self.buf.airtime_report(protocol.ADDR_GATEWAY, self.gw_tx_ms)
                    if self.buf_max is None and now >= next_capacity_check:
                        next_capacity_check = now + 60
                        self.buf.adjust_capacity(self.buffer_hours)
                    if now - last_stats >= self.stats_s:
                        last_stats = now
                        self.report_stats()
                    poll_radio_if_due()
                    if now - last_drain >= self.drain_s:
                        last_drain = now
                        turns.run('publish', self.mqtt.drain)
                        poll_radio_if_due()
                    if not pending_rx:
                        turns.run('radio_controls', self._advance_radio_controls, time.monotonic())
                        poll_radio_if_due()
                    lora_link = self.radio_link_ready()
                    if lora_link != self._reported_radio_link or now - last_hb >= self.hb_s:
                        if turns.run('heartbeat', self._heartbeat, lora_link):
                            last_hb = now
                    if not restarting and now - last_oled >= self.oled_s:
                        poll_radio_if_due()
                        last_oled = now
                        self.ser.write(b"FW?\n")
                        self.push_oled()

                    turns.complete('runtime')
                except sqlite3.Error as error:
                    if not active:
                        rollback_owned(self.buf.conn)
                    turns.defer('runtime', error)
                    time.sleep(0.05)
                except (serial.SerialException, OSError) as e:
                    # módulo de radio LoRa desconectado (lectura o TX del beacon): se delata
                    # en el acto en el estado (lora abajo) y se cierra el
                    # puerto para volver a la fase de reintento de apertura.
                    # OSError cubre el ENODEV/ENXIO que asoma cuando el
                    # /dev/ttyUSB* se evapora en pleno acceso.
                    if self.ser is None:
                        raise
                    LOG.warning("event=radio.disconnected type=%s errno=%s retry=true", type(e).__name__, e.errno)
                    if serial_reader is not None:
                        serial_reader.close()
                        serial_reader = None
                    record_disconnect()
                    try:
                        self.ser.close()
                    except Exception:                    # noqa: BLE001
                        pass
                    self.ser = None
                    self._radio_acks.clear()
                    self._radio_replies.clear()
                    self._reset_radio_link()
        except KeyboardInterrupt:
            LOG.info("event=service.stopping reason=keyboard_interrupt")
            self.report_stats()
            return 0
        finally:
            if serial_reader is not None:
                serial_reader.close()
            try:
                if self.mqtt is not None:
                    self.mqtt.stop()
                if self.buf is not None:
                    self.buf.close()
            finally:
                if self.ser is not None:
                    self.ser.close()


def main() -> int:
    level = logging.DEBUG if "-v" in sys.argv else logging.INFO
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(
        level=level,
        format="%(asctime)sZ %(levelname)-8s %(name)-24s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    return GatewayService().run()


if __name__ == "__main__":
    sys.exit(main())
