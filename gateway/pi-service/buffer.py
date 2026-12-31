#!/usr/bin/env python3
"""Custodia local de tramas y operaciones del Gateway.

El acuse al nodo confirma que SQLite conserva la muestra. La entrega al
Servidor se registra por separado tras el acuse MQTT. Al agotar la capacidad
se retiran primero las muestras publicadas. Si se pierde una pendiente, se
registra el descarte. El histórico permanente se consulta en el Servidor.

La clave de captura incluye el origen, la identidad física, el arranque,
la hora de captura y la secuencia. Los datos internos sin identidad se
conservan aparte y no se publican.
"""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import identity
import node_locations
import modbus_raw
import protocol
from functools import wraps
from sqlite_contention import gateway_connect, is_busy, transaction
import time
from typing import NamedTuple, Optional


LOG = logging.getLogger('modulinkr.routes')
LORA_RETURN_HOP_TTL_S = 600
LORA_COMMAND_ROUTE_TTL_S = 135


# Se salta al primer registro de cada origen por el índice de captura. El coste
# depende del número de nodos, incluso tras restaurar un histórico extenso.
BUFFER_ORIGINS = """WITH RECURSIVE origins(origin) AS (
    SELECT MIN(origin_id) FROM buffer
    UNION ALL
    SELECT (SELECT MIN(origin_id) FROM buffer WHERE origin_id > origin)
    FROM origins WHERE origin IS NOT NULL
)"""


def _count_samples(conn):
    return conn.execute('''SELECT (SELECT count(*) FROM buffer),
                                  (SELECT count(*) FROM buffer WHERE published=0)''').fetchone()


def buffer_totals(conn):
    """Devuelve el total y las pendientes de la misma instantánea del búfer."""
    try:
        row = conn.execute('SELECT total,pending FROM buffer_counts WHERE id=1').fetchone()
    except sqlite3.OperationalError as error:
        # Durante la actualización el visor puede abrir antes que el servicio de radio.
        if str(error) != 'no such table: buffer_counts':
            raise
        row = None
    return row if row is not None else _count_samples(conn)


def _initialize_counts(conn):
    # Las capturas, los acuses, la retirada y la restauración actualizan los
    # contadores en su propia transacción, incluso desde otra conexión.
    changes = {
        'insert': ('INSERT', 'total=total+1,pending=pending+(NEW.published=0)'),
        'delete': ('DELETE', 'total=total-1,pending=pending-(OLD.published=0)'),
        'publish': ('UPDATE OF published', 'pending=pending+(NEW.published=0)-(OLD.published=0)'),
    }
    installed = {name for name, in conn.execute("""SELECT name FROM sqlite_master WHERE
        (type='trigger' AND tbl_name='buffer') OR (type='table' AND name='buffer_counts')""")}
    if ('buffer_counts' in installed and all('buffer_count_' + name in installed for name in changes)
            and conn.execute('SELECT 1 FROM buffer_counts WHERE id=1').fetchone()):
        return
    # El recuento inicial no reserva el turno de escritura. Si cambia la base
    # antes de publicar la instantánea, se reintenta el arranque completo.
    with conn:
        conn.execute('BEGIN')
        total, pending = _count_samples(conn)
        conn.execute('''CREATE TABLE IF NOT EXISTS buffer_counts(
            id INTEGER PRIMARY KEY CHECK(id=1), total INTEGER NOT NULL,
            pending INTEGER NOT NULL CHECK(pending BETWEEN 0 AND total))''')
        conn.execute('''INSERT INTO buffer_counts VALUES(1,?,?)
            ON CONFLICT(id) DO UPDATE SET total=excluded.total,pending=excluded.pending''', (total, pending))
        for name, (event, update) in changes.items():
            conn.execute(f'''CREATE TRIGGER IF NOT EXISTS buffer_count_{name} AFTER {event} ON buffer
                BEGIN UPDATE buffer_counts SET {update} WHERE id=1; END''')


class LoraReturnEvidence(NamedTuple):
    hop: int
    device_uid: str
    device_boot: int
    hop_uid: str
    hop_boot: int
    observed_at: float
    tx_counter: int
    path_json: Optional[str]
    path_at: Optional[float]
    captured_ts: Optional[int]
    capture_seq: Optional[int]


def _route_binding(conn, origin):
    row = conn.execute(
        'SELECT uid,boot FROM identity_bindings WHERE origin=? AND conflict=0', (origin,)
    ).fetchone()
    return tuple(row) if row else None


def _lora_return_evidence(conn, origin):
    row = conn.execute('''SELECT hop,device_uid,device_boot,hop_uid,hop_boot,observed_at,
        tx_counter,path_json,path_at,captured_ts,capture_seq
        FROM lora_return_routes WHERE origin=?''', (origin,)).fetchone()
    return LoraReturnEvidence(*row) if row else None


def _route_evidence_valid(conn, origin, row, now, lifetime):
    if row is None or not 0 <= now - row.observed_at < lifetime:
        return False
    return (_route_binding(conn, origin) == (row.device_uid, row.device_boot)
            and _route_binding(conn, row.hop) == (row.hop_uid, row.hop_boot)
            and not identity.blocked(conn, origin)
            and not identity.blocked(conn, row.hop))


def lora_return_path(conn, origin, now):
    row = _lora_return_evidence(conn, origin)
    if not _route_evidence_valid(conn, origin, row, now, LORA_COMMAND_ROUTE_TTL_S):
        return None, None
    if row.hop == origin:
        return origin, [255, origin]
    if not row.path_json or not 0 <= now - row.path_at < LORA_COMMAND_ROUTE_TTL_S:
        return row.hop, None
    path = json.loads(row.path_json)
    if any(identity.blocked(conn, relay) for relay in path[1:-1]):
        return None, None
    return row.hop, list(reversed(path))


def _sample_digest(tag, values, statuses, *, lora=False):
    """Compara el contenido a la precisión float32 que comparten ambos medios."""
    if not isinstance(values, list) or not 1 <= len(values) <= 8:
        raise ValueError('invalid_sample_values')
    if statuses is None or statuses == []:
        statuses = [0] * len(values)
    if (not isinstance(statuses, list) or len(statuses) != len(values)
            or any(type(status) is not int or not 0 <= status <= 255 for status in statuses)):
        raise ValueError('invalid_sample_statuses')
    canonical = []
    for value in values:
        if value is None or (lora and type(value) is float and not math.isfinite(value)):
            canonical.append(None)
            continue
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError('invalid_sample_value')
        rounded = struct.unpack('<f', struct.pack('<f', value))[0]
        if rounded == 0 and value != 0:
            raise ValueError('sample_underflow')
        canonical.append(rounded or 0.0)
    data = json.dumps((tag, canonical, statuses), separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(data.encode()).digest()


def _catalog_recovery_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS mqtt_catalog_recoveries (
        operation_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, certificate_fingerprint TEXT NOT NULL,
        host TEXT NOT NULL, port INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending'
    )''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS mqtt_catalog_recoveries_pending
        ON mqtt_catalog_recoveries(deployment_id) WHERE state='pending' ''')
    conn.execute('''CREATE TABLE IF NOT EXISTS mqtt_inplace_catalog_recoveries (
        operation_id TEXT NOT NULL, origin INTEGER NOT NULL, uid TEXT NOT NULL, tag TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending', PRIMARY KEY(operation_id,origin,uid,tag)
    )''')
    conn.execute('''CREATE INDEX IF NOT EXISTS mqtt_inplace_catalog_recoveries_scope
        ON mqtt_inplace_catalog_recoveries(origin,uid,tag)''')


def stage_catalog_recovery(database: Path, operation_id, deployment_id, fingerprint, host, port):
    if (not re.fullmatch(r'[0-9a-f]{32}', operation_id) or not identity.valid_uid(deployment_id)
            or not re.fullmatch(r'[0-9a-f]{64}', fingerprint) or not isinstance(host, str)
            or not re.fullmatch(r'[A-Za-z0-9.:-]{1,253}', host) or type(port) is not int or not 1 <= port <= 65535):
        raise ValueError('invalid_catalog_recovery')
    if database.is_symlink() or not database.is_file():
        raise OSError('invalid_catalog_recovery_database')
    target = deployment_id, fingerprint, host, port
    with closing(gateway_connect(database.absolute().as_uri() + '?mode=rw', uri=True, timeout=5)) as conn, conn:
        _catalog_recovery_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        existing = conn.execute('''SELECT deployment_id,certificate_fingerprint,host,port,state
            FROM mqtt_catalog_recoveries WHERE operation_id=?''', (operation_id,)).fetchone()
        if existing is not None:
            if existing[:4] != target or existing[4] == 'superseded':
                raise ValueError('catalog_recovery_operation_conflict')
            return
        conn.execute('''UPDATE mqtt_catalog_recoveries SET state='superseded'
            WHERE deployment_id=? AND state='pending' ''', (deployment_id,))
        conn.execute('''INSERT INTO mqtt_catalog_recoveries
            (operation_id,deployment_id,certificate_fingerprint,host,port) VALUES(?,?,?,?,?)''',
                     (operation_id, *target))


def _inplace_catalog_recovery_db(database, operation_id):
    if not re.fullmatch(r'[0-9a-f]{32}', operation_id):
        raise ValueError('invalid_catalog_recovery')
    if database.is_symlink() or not database.is_file():
        raise OSError('invalid_catalog_recovery_database')
    return gateway_connect(database.absolute().as_uri() + '?mode=rw', uri=True, timeout=5)


def stage_inplace_catalog_recovery(database: Path, operation_id, deployment_id):
    if not identity.valid_uid(deployment_id):
        raise ValueError('invalid_catalog_recovery')
    with closing(_inplace_catalog_recovery_db(database, operation_id)) as conn, conn:
        _catalog_recovery_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT 1 FROM mqtt_inplace_catalog_recoveries WHERE operation_id=? LIMIT 1',
                        (operation_id,)).fetchone():
            return
        # Dos equipos con el mismo número y catálogo comparten un solo mensaje retenido.
        conn.execute('''INSERT INTO mqtt_inplace_catalog_recoveries(operation_id,origin,uid,tag)
            SELECT ?,c.origin,c.uid,c.tag FROM identity_catalogs AS c
            WHERE (c.published=1 OR EXISTS (SELECT 1 FROM mqtt_inplace_catalog_recoveries AS earlier
                WHERE earlier.origin=c.origin AND earlier.uid=c.uid AND earlier.tag=c.tag AND earlier.state<>'consumed'))
            AND EXISTS (SELECT 1 FROM buffer AS b WHERE b.published=0
                AND b.origin_id=c.origin AND b.device_uid=c.uid AND b.catalog_tag=c.tag)
            AND EXISTS (SELECT 1 FROM identity_catalogs AS other
                WHERE other.origin=c.origin AND other.tag=c.tag AND other.uid<>c.uid)
            AND EXISTS (SELECT 1 FROM identity_bindings AS binding
                WHERE binding.origin=c.origin AND binding.uid<>c.uid AND binding.conflict=0)
            AND EXISTS (SELECT 1 FROM identity_node_replacements AS r
                WHERE r.origin=c.origin AND r.previous_uid=c.uid AND r.deployment_id=?
                AND r.state='applied' AND r.resolution_id IS NOT NULL)''',
                     (operation_id, deployment_id))


def arm_inplace_catalog_recovery(database: Path, operation_id):
    with closing(_inplace_catalog_recovery_db(database, operation_id)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        # La restauración confirmada sustituye esperas previas de los mismos catálogos.
        conn.execute('''UPDATE mqtt_inplace_catalog_recoveries AS earlier SET state='consumed'
            WHERE earlier.state<>'consumed' AND EXISTS (SELECT 1 FROM mqtt_inplace_catalog_recoveries AS restored
                WHERE restored.operation_id=? AND restored.state='pending' AND earlier.rowid<restored.rowid
                AND restored.origin=earlier.origin AND restored.uid=earlier.uid AND restored.tag=earlier.tag)''',
                     (operation_id,))
        conn.execute('''UPDATE identity_catalogs AS c SET published=0 WHERE EXISTS (
            SELECT 1 FROM mqtt_inplace_catalog_recoveries AS recovery
            WHERE recovery.operation_id=? AND recovery.state='pending' AND recovery.origin=c.origin
            AND recovery.uid=c.uid AND recovery.tag=c.tag)''', (operation_id,))
        conn.execute('''UPDATE mqtt_inplace_catalog_recoveries SET state='armed'
            WHERE operation_id=? AND state='pending' ''', (operation_id,))


class _BufferSchema:
    """Prepara las tablas y actualiza las instalaciones existentes en el orden de sus dependencias."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def initialize(self, max_entries: int | None) -> None:
        self._delivery(max_entries)
        self._measurements()
        self._network_status()
        self._node_operations()
        self._network_migration()
        self._firmware()
        self._upgrade_operations()
        self.conn.commit()
        _initialize_counts(self.conn)

    def _delivery(self, max_entries: int | None) -> None:
        _catalog_recovery_schema(self.conn)
        # Un acuse tardío no puede reutilizar el identificador de una fila retirada.
        self.conn.execute("""CREATE TABLE IF NOT EXISTS mqtt_health_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT, origin INTEGER NOT NULL CHECK(origin BETWEEN 1 AND 254),
            deployment_id TEXT NOT NULL, gateway_uid TEXT NOT NULL, payload TEXT NOT NULL)""")
        self.conn.execute("""CREATE INDEX IF NOT EXISTS mqtt_health_by_origin
            ON mqtt_health_outbox(origin)""")
        self.conn.execute("""CREATE INDEX IF NOT EXISTS mqtt_health_by_gateway
            ON mqtt_health_outbox(deployment_id, gateway_uid, origin)""")
        self.conn.execute('CREATE TABLE IF NOT EXISTS buffer_runtime '
                          '(id INTEGER PRIMARY KEY, capacity INTEGER NOT NULL, '
                          'dropped INTEGER NOT NULL DEFAULT 0, last_drop REAL)')
        self.conn.execute('INSERT INTO buffer_runtime(id,capacity) VALUES(1,COALESCE(?,1000)) '
                          'ON CONFLICT(id) DO UPDATE SET capacity=excluded.capacity WHERE ? IS NOT NULL',
                          (max_entries, max_entries))
        self.conn.execute("""CREATE TABLE IF NOT EXISTS modbus_commands (
            id INTEGER PRIMARY KEY, origin INTEGER NOT NULL, device INTEGER NOT NULL,
            device_uid TEXT, publisher_uid TEXT,
            action TEXT NOT NULL, value_json TEXT NOT NULL, body BLOB NOT NULL,
            action_json TEXT NOT NULL DEFAULT '{}',
            state TEXT NOT NULL DEFAULT 'queued', created REAL NOT NULL, expires INTEGER NOT NULL,
            sent_at REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
            transport TEXT NOT NULL DEFAULT '', publisher INTEGER, path_json TEXT NOT NULL DEFAULT '[]',
            detail TEXT NOT NULL DEFAULT '', modbus_status INTEGER, exception INTEGER,
            updated REAL NOT NULL DEFAULT 0)""")
        if 'action_json' not in {r[1] for r in self.conn.execute('PRAGMA table_info(modbus_commands)')}:
            self.conn.execute("ALTER TABLE modbus_commands ADD COLUMN action_json TEXT NOT NULL DEFAULT '{}' ")
        command_columns = {r[1] for r in self.conn.execute('PRAGMA table_info(modbus_commands)')}
        if 'device_uid' not in command_columns:
            for trigger in ('log_modbus_commands_insert', 'log_modbus_commands_update', 'log_write_verified'):
                self.conn.execute(f'DROP TRIGGER IF EXISTS {trigger}')
        for column, kind in (('verified_ts', 'REAL'), ('verified_value_json', 'TEXT'),
                             ('verified_boot_id', 'INTEGER'), ('verified_seq', 'INTEGER'),
                             ('verification_conflict', 'INTEGER NOT NULL DEFAULT 0'),
                             ('device_uid', 'TEXT'), ('publisher_uid', 'TEXT')):
            if column not in command_columns:
                self.conn.execute(f'ALTER TABLE modbus_commands ADD COLUMN {column} {kind}')
        self.conn.execute("""CREATE INDEX IF NOT EXISTS modbus_sent_by_device
                             ON modbus_commands(device_uid, id) WHERE attempts>0""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS node_maintenance (
            id INTEGER PRIMARY KEY, origin INTEGER NOT NULL, action INTEGER NOT NULL,
            state TEXT NOT NULL DEFAULT 'queued', created REAL NOT NULL,
            expires INTEGER NOT NULL, sent_at REAL NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '')""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS delivery_routes (
            origin INTEGER NOT NULL, source TEXT NOT NULL, publisher INTEGER NOT NULL,
            captured_ts INTEGER NOT NULL, seq INTEGER NOT NULL, observed_at REAL NOT NULL,
            received_at REAL NOT NULL, path_json TEXT NOT NULL,
            PRIMARY KEY(origin, source))""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS lora_return_routes (
            origin INTEGER PRIMARY KEY, hop INTEGER NOT NULL,
            device_uid TEXT NOT NULL, device_boot INTEGER NOT NULL,
            hop_uid TEXT NOT NULL, hop_boot INTEGER NOT NULL, observed_at REAL NOT NULL,
            tx_counter INTEGER NOT NULL, path_json TEXT, path_at REAL,
            captured_ts INTEGER, capture_seq INTEGER)""")
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS nbiot_sample_evidence (
                origin INTEGER NOT NULL, device_uid TEXT NOT NULL, boot_id INTEGER NOT NULL,
                ts INTEGER NOT NULL, seq INTEGER NOT NULL, digest BLOB NOT NULL,
                PRIMARY KEY(origin, device_uid, boot_id, ts, seq));
            CREATE TABLE IF NOT EXISTS sample_identity_conflicts (
                origin INTEGER NOT NULL, device_uid TEXT NOT NULL, boot_id INTEGER NOT NULL,
                ts INTEGER NOT NULL, seq INTEGER NOT NULL, detected_at REAL NOT NULL,
                PRIMARY KEY(origin, device_uid, boot_id, ts, seq));
        """)

    def _measurements(self) -> None:
        identity.init(self.conn)
        self.conn.execute('''CREATE INDEX IF NOT EXISTS identity_catalogs_pending
            ON identity_catalogs(published) WHERE published=0''')
        node_locations.initialize_sqlite(self.conn)
        modbus_raw.initialize(self.conn)
        self._migrate_v20_if_needed()
        self._migrate_identity_buffer()
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS buffer (
                origin_id      INTEGER NOT NULL,
                device_uid TEXT NOT NULL DEFAULT '',
                boot_id INTEGER NOT NULL DEFAULT 0,
                catalog_tag TEXT NOT NULL DEFAULT '',
                ts             INTEGER NOT NULL,
                seq            INTEGER NOT NULL,
                t_recv         REAL    NOT NULL,
                schema_version INTEGER,
                frame_type     INTEGER,
                payload        BLOB,
                reads_json     TEXT,
                rssi           REAL,
                snr            REAL,
                hop_src        INTEGER,
                ttl            INTEGER,
                published      INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (origin_id, device_uid, boot_id, ts, seq)
            )
        """)
        if self.conn.execute('SELECT 1 FROM identity_bindings WHERE origin=255').fetchone():
            # La consulta inicial evita dos recorridos con el turno de escritura ocupado
            # cuando todas las muestras ya tienen identidad física.
            if self.conn.execute(BUFFER_ORIGINS + """
                    SELECT 1 FROM origins WHERE EXISTS (
                        SELECT 1 FROM buffer WHERE origin_id=origin AND device_uid=''
                    ) LIMIT 1""").fetchone():
                with self.conn:
                    self.conn.execute('CREATE TABLE IF NOT EXISTS buffer_development_archive AS SELECT * FROM buffer WHERE 0')
                    self.conn.execute("INSERT INTO buffer_development_archive SELECT * FROM buffer WHERE device_uid=''")
                    self.conn.execute("DELETE FROM buffer WHERE device_uid=''")
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS node_catalog (
                origin_id    INTEGER PRIMARY KEY,
                fw_version   TEXT,
                node_name    TEXT,
                catalog_json TEXT NOT NULL,
                t_updated    REAL NOT NULL,
                published    INTEGER NOT NULL DEFAULT 0
            )
        """)
        if self.conn.execute('SELECT 1 FROM identity_bindings WHERE origin=255').fetchone():
            internal=[]
            for origin,blob in self.conn.execute('SELECT origin_id,catalog_json FROM node_catalog'):
                try: uid=json.loads(blob).get('device_uid')
                except (ValueError,AttributeError): continue
                if not identity.valid_uid(uid): internal.append(origin)
            if internal:
                self.conn.execute('CREATE TABLE IF NOT EXISTS catalog_development_archive AS SELECT * FROM node_catalog WHERE 0')
                for origin in internal:
                    self.conn.execute('INSERT INTO catalog_development_archive SELECT * FROM node_catalog WHERE origin_id=?',(origin,))
                    self.conn.execute('DELETE FROM node_catalog WHERE origin_id=?',(origin,))
        self.conn.execute('CREATE INDEX IF NOT EXISTS buffer_delivery_order ON buffer(published DESC, t_recv)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS buffer_capture_time ON buffer(origin_id, ts DESC)')
        self.conn.execute('''CREATE INDEX IF NOT EXISTS buffer_catalog_capture
            ON buffer(origin_id, device_uid, catalog_tag, ts DESC)''')

    def _network_status(self) -> None:
        # El tiempo de emisión se obtiene de la diferencia entre dos contadores.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS node_airtime (
                origin  INTEGER NOT NULL,
                t_recv  REAL    NOT NULL,
                tx_ms   INTEGER NOT NULL
            )
        """)
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS node_airtime_by_origin
                ON node_airtime (origin, t_recv)
        """)
        # La lectura de la última hora y la poda abarcan todos los orígenes.
        self.conn.execute('CREATE INDEX IF NOT EXISTS node_airtime_by_time ON node_airtime(t_recv)')
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS node_status (
                origin          INTEGER PRIMARY KEY,
                last_seen       REAL    NOT NULL,
                last_frame_type TEXT,
                rssi            REAL,
                snr             REAL,
                parent_id       INTEGER,
                hop_count       INTEGER,
                nbiot_flags     INTEGER,
                nbiot_csq       INTEGER,
                nbiot_updated   REAL,
                mqtt_seen       REAL,
                last_hop_src    INTEGER
            )
        """)
        # Las muestras recibidas por NB-IoT ya están en el Servidor y no se vuelven a publicar.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS nbiot_last (
                origin          INTEGER PRIMARY KEY,
                captured_ts     INTEGER,
                recv_ts         REAL    NOT NULL,
                reads_json      TEXT,
                via_publisher   INTEGER
            )
        """)
        # Capturas distintas para aprender la cadencia celular sin confundir
        # una descarga del buffer con un aumento de la frecuencia de muestreo.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS nbiot_captures (
                origin INTEGER NOT NULL,
                captured_ts INTEGER NOT NULL,
                PRIMARY KEY (origin, captured_ts)
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS gateway_status (
                id             INTEGER PRIMARY KEY CHECK (id = 1),
                t_updated      REAL    NOT NULL,
                lora_link      INTEGER NOT NULL,
                mqtt_enabled   INTEGER NOT NULL,
                mqtt_connected INTEGER NOT NULL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS radio_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version TEXT NOT NULL, port TEXT NOT NULL, ts REAL NOT NULL
            )
        """)

    def _node_operations(self) -> None:
        # Cada nodo confirma por separado la instalación de una imagen difundida.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS fw_bcast_install (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                bcast_id    INTEGER NOT NULL,
                origin      INTEGER NOT NULL,
                created_ts  REAL    NOT NULL,
                state       TEXT    NOT NULL DEFAULT 'pending',
                detail      TEXT,
                updated_ts  REAL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS node_probe (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                origin      INTEGER NOT NULL,
                para_que    INTEGER NOT NULL,
                created_ts  REAL    NOT NULL,
                state       TEXT    NOT NULL DEFAULT 'pending',
                listo       INTEGER,
                motivo      INTEGER,
                detail      TEXT,
                updated_ts  REAL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS config_read (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                origin      INTEGER NOT NULL,
                created_ts  REAL    NOT NULL,
                state       TEXT    NOT NULL DEFAULT 'pending',
                config      TEXT,
                detail      TEXT,
                updated_ts  REAL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS config_push (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                origin      INTEGER NOT NULL,
                config      TEXT    NOT NULL,
                created_ts  REAL    NOT NULL,
                state       TEXT    NOT NULL DEFAULT 'pending',
                detail      TEXT,
                updated_ts  REAL,
                apply_at    INTEGER NOT NULL DEFAULT 0
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS quiet_req (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                duration_s  INTEGER NOT NULL,
                created_ts  REAL    NOT NULL,
                state       TEXT    NOT NULL DEFAULT 'pending',
                detail      TEXT,
                updated_ts  REAL
            )
        """)

    def _network_migration(self) -> None:
        # La recuperación necesita ambos perfiles de radio incluso después de un reinicio.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS net_migration (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                apply_at    INTEGER NOT NULL,   -- T, epoch del salto
                old_profile TEXT    NOT NULL,   -- JSON, parámetros de partida
                new_profile TEXT    NOT NULL,   -- JSON, parámetros de destino
                state       TEXT    NOT NULL DEFAULT 'programada',
                recov_win_s INTEGER NOT NULL,   -- segundos en los viejos
                recov_per_s INTEGER NOT NULL,   -- cada cuánto se vuelve
                recov_until INTEGER NOT NULL,   -- epoch en que deja de alternar
                created_ts  REAL    NOT NULL,
                updated_ts  REAL,
                detail      TEXT
            )
        """)

        # Pase de lista de la operación: en qué mundo se ha oído a cada nodo
        # después del salto. Oído en los nuevos es que migró; oído en los
        # viejos es un rezagado que hay que recoger; no oído en ninguno es la
        # tercera respuesta, y es la que hace falta distinguir de las otras dos
        # para no dar por perdido a un nodo que solo estaba callado.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS net_migration_seen (
                migration_id INTEGER NOT NULL,
                node_id      INTEGER NOT NULL,
                profile      TEXT    NOT NULL,  -- 'nuevo' | 'viejo'
                ts           REAL    NOT NULL,
                PRIMARY KEY (migration_id, node_id, profile)
            )
        """)
        # Reparto de la configuración nueva a cada nodo, para el cambio
        # coordinado (§17.8). El gateway sabe el perfil nuevo, sabe qué nodos
        # hay y sabe la hora del salto: pedirle al operador que edite el JSON
        # de cada nodo a mano era lo contrario de un cambio coordinado, y con
        # veinte nodos, veinte ocasiones de equivocarse. Cada fila es un nodo
        # y su avance: leer su config, parchearla, devolvérsela con la cita.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS net_migration_reparto (
                migration_id INTEGER NOT NULL,
                origin       INTEGER NOT NULL,
                state        TEXT    NOT NULL DEFAULT 'pending',
                read_id      INTEGER,
                push_id      INTEGER,
                detail       TEXT,
                updated_ts   REAL,
                PRIMARY KEY (migration_id, origin)
            )
        """)

    def _firmware(self) -> None:
        # La primera pasada envía la imagen completa. Las demás solo reponen las partes que faltan.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS fw_bcast (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                xfer       INTEGER NOT NULL,
                path       TEXT    NOT NULL,
                version    TEXT    NOT NULL,
                total_len  INTEGER NOT NULL,
                sha256     TEXT    NOT NULL,
                block_k    INTEGER NOT NULL,
                block_r    INTEGER NOT NULL,
                state      TEXT    NOT NULL DEFAULT 'offering',
                pass_no    INTEGER NOT NULL DEFAULT 0,
                created_ts REAL    NOT NULL,
                updated_ts REAL,
                detail     TEXT,
                target     INTEGER,
                sent       INTEGER NOT NULL DEFAULT 0,
                hour_from  INTEGER,
                hour_to    INTEGER
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS fw_bcast_map (
                bcast_id INTEGER NOT NULL,
                node_id  INTEGER NOT NULL,
                bits     BLOB    NOT NULL,
                missing  INTEGER NOT NULL,
                ts       REAL    NOT NULL,
                PRIMARY KEY (bcast_id, node_id)
            )
        """)
        self.conn.execute("""CREATE TABLE IF NOT EXISTS fw_report (
            origin INTEGER PRIMARY KEY, report_id INTEGER NOT NULL,
            xfer INTEGER NOT NULL, sha256 TEXT NOT NULL,
            phase INTEGER NOT NULL, cause INTEGER NOT NULL,
            missing INTEGER NOT NULL, total INTEGER NOT NULL, ts REAL NOT NULL
        )""")

    def _upgrade_operations(self) -> None:
        self._migrate_fw_bcast_target()
        self._migrate_ota_operations()
        for table in ('config_push', 'config_read'):
            cols = {r[1] for r in self.conn.execute(f'PRAGMA table_info({table})')}
            for name, declaration in (('transport', "TEXT NOT NULL DEFAULT 'lora'"),
                                      ('route_json', 'TEXT'), ('publisher', 'INTEGER')):
                if name not in cols:
                    self.conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {declaration}')
        read_cols = {r[1] for r in self.conn.execute('PRAGMA table_info(config_read)')}
        for name in ('received_fragments', 'total_fragments'):
            if name not in read_cols:
                self.conn.execute(f'ALTER TABLE config_read ADD COLUMN {name} INTEGER')
        cols = {r[1] for r in self.conn.execute('PRAGMA table_info(fw_bcast)')}
        if 'allow_duty_override' not in cols:
            self.conn.execute('ALTER TABLE fw_bcast ADD COLUMN allow_duty_override INTEGER NOT NULL DEFAULT 0')
        import gateway_metrics
        from operational_events import initialize_history_indexes
        gateway_metrics.initialize(self.conn)
        initialize_history_indexes(self.conn)
        self._migrate_node_status_nbiot()
        self._migrate_node_health_details()
        self._migrate_config_push_apply_at()
        self._migrate_net_migration_rescue()
        # Se consultan las operaciones activas en cada vuelta de radio. Las
        # configuraciones completas y el historial de órdenes quedan en la tabla.
        for table in ('config_push', 'config_read', 'modbus_commands', 'node_maintenance',
                      'fw_bcast', 'fw_bcast_install'):
            self.conn.execute(f'CREATE INDEX IF NOT EXISTS {table}_by_state ON {table}(state)')
        for table in ('config_push', 'config_read'):
            self.conn.execute(f"""CREATE INDEX IF NOT EXISTS {table}_mesh_pending ON {table}(transport)
                WHERE transport='nbiot' AND state NOT IN ('done','failed')""")
        self.conn.execute('''CREATE INDEX IF NOT EXISTS config_read_by_node
            ON config_read(origin, state, updated_ts DESC, id DESC, created_ts)''')
        self.conn.execute('CREATE INDEX IF NOT EXISTS config_push_by_node ON config_push(origin, created_ts)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS commands_by_node ON modbus_commands(origin, id)')

    def _migrate_identity_buffer(self):
        # Un arranque sin incidencias antiguas no necesita un turno de escritura.
        retired = "kind IN ('legacy_pending','unverified') AND active<>0"
        if self.conn.execute(f"SELECT 1 FROM identity_incidents WHERE {retired} LIMIT 1").fetchone():
            with self.conn:
                self.conn.execute(f"UPDATE identity_incidents SET active=0 WHERE {retired}")
        columns=list(self.conn.execute('PRAGMA table_info(buffer)'))
        if columns and 'device_uid' not in {c[1] for c in columns}:
            self.conn.execute('ALTER TABLE buffer RENAME TO buffer_v3_identity_legacy')
            self.conn.execute("CREATE TABLE buffer (origin_id INTEGER NOT NULL,device_uid TEXT NOT NULL DEFAULT '',boot_id INTEGER NOT NULL DEFAULT 0,catalog_tag TEXT NOT NULL DEFAULT '',ts INTEGER NOT NULL,seq INTEGER NOT NULL,t_recv REAL NOT NULL,schema_version INTEGER,frame_type INTEGER,payload BLOB,reads_json TEXT,rssi REAL,snr REAL,hop_src INTEGER,ttl INTEGER,published INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(origin_id,device_uid,boot_id,ts,seq))")
            self.conn.commit()

    def _migrate_v20_if_needed(self) -> None:
        """Si existe la tabla buffer v2.0 (sin columna ts), la renombra a
        buffer_v20_legacy. Conserva los datos viejos (no se borra nada)."""
        cur = self.conn.execute("PRAGMA table_info(buffer)")
        cols = [row[1] for row in cur.fetchall()]
        if cols and 'ts' not in cols:
            self.conn.execute(
                "ALTER TABLE buffer RENAME TO buffer_v20_legacy")
            self.conn.commit()

    def _migrate_ota_operations(self) -> None:
        """Conserva hitos de OTA aunque el visor o el servicio cambien el estado."""
        cols = {r[1] for r in self.conn.execute('PRAGMA table_info(fw_bcast)')}
        if 'auto_install' not in cols:
            self.conn.execute('ALTER TABLE fw_bcast ADD COLUMN auto_install INTEGER NOT NULL DEFAULT 0')
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS fw_check (
                id INTEGER PRIMARY KEY AUTOINCREMENT, bcast_id INTEGER NOT NULL,
                origin INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                result TEXT, detail TEXT, created_ts REAL NOT NULL, updated_ts REAL);
            CREATE UNIQUE INDEX IF NOT EXISTS fw_check_pending ON fw_check(bcast_id,origin)
                WHERE state IN ('pending','checking');
            CREATE TABLE IF NOT EXISTS fw_event (
                id INTEGER PRIMARY KEY AUTOINCREMENT, bcast_id INTEGER NOT NULL,
                origin INTEGER, ts REAL NOT NULL, source TEXT NOT NULL,
                kind TEXT NOT NULL, detail TEXT, report_id INTEGER, phase INTEGER,
                cause INTEGER, missing INTEGER, total INTEGER);
            CREATE INDEX IF NOT EXISTS fw_event_operation ON fw_event(bcast_id,origin,id);
            CREATE UNIQUE INDEX IF NOT EXISTS fw_event_report ON fw_event(origin,report_id,bcast_id,phase,cause)
                WHERE report_id IS NOT NULL;
            CREATE TRIGGER IF NOT EXISTS ota_map_insert AFTER INSERT ON fw_bcast_map BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail,missing)
                VALUES(NEW.bcast_id,NEW.node_id,NEW.ts,'node','map','Respuesta de recepción',NEW.missing);
            END;
            CREATE TRIGGER IF NOT EXISTS ota_map_update AFTER UPDATE ON fw_bcast_map
            WHEN OLD.missing != NEW.missing BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail,missing)
                VALUES(NEW.bcast_id,NEW.node_id,NEW.ts,'node','map','Respuesta de recepción',NEW.missing);
            END;
            CREATE TRIGGER IF NOT EXISTS ota_running AFTER UPDATE OF fw_version,t_updated ON node_catalog BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                SELECT b.id,NEW.origin_id,NEW.t_updated,'node','running','Versión solicitada registrada; confirmación de arranque pendiente'
                FROM fw_bcast b WHERE b.version=NEW.fw_version AND instr(b.version,'+')>0
                    AND (b.target=NEW.origin_id OR b.target IS NULL)
                    AND (b.state='installing' AND NEW.t_updated>=b.updated_ts OR EXISTS(
                        SELECT 1 FROM fw_bcast_install i WHERE i.bcast_id=b.id AND i.origin=NEW.origin_id
                        AND i.state='installing' AND NEW.t_updated>=i.updated_ts))
                    AND NOT EXISTS(SELECT 1 FROM fw_event e WHERE e.bcast_id=b.id AND e.origin=NEW.origin_id AND e.kind='running');
            END;
            CREATE TRIGGER IF NOT EXISTS ota_created AFTER INSERT ON fw_bcast BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.id,NEW.target,NEW.created_ts,'gateway','offering','Envío solicitado');
            END;
            CREATE TRIGGER IF NOT EXISTS ota_state AFTER UPDATE OF state ON fw_bcast
            WHEN OLD.state != NEW.state BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.id,NEW.target,COALESCE(NEW.updated_ts,NEW.created_ts),'gateway',NEW.state,NEW.detail);
            END;
            CREATE TRIGGER IF NOT EXISTS ota_auto AFTER UPDATE OF auto_install ON fw_bcast
            WHEN OLD.auto_install != NEW.auto_install BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.id,NEW.target,CAST(strftime('%s','now') AS REAL),'operator','auto',
                    CASE WHEN NEW.auto_install=1 THEN 'Instalación automática activada' WHEN NEW.state='install_req' THEN 'Instalación automática solicitada' ELSE 'Instalación automática desactivada' END);
            END;
            CREATE TRIGGER IF NOT EXISTS ota_check_created AFTER INSERT ON fw_check BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.bcast_id,NEW.origin,NEW.created_ts,'operator','check_requested','Comprobación de recepción solicitada');
            END;
            CREATE TRIGGER IF NOT EXISTS ota_check_result AFTER UPDATE OF state ON fw_check
            WHEN NEW.state IN ('done','failed') AND OLD.state != NEW.state BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.bcast_id,NEW.origin,NEW.updated_ts,'gateway',NEW.result,NEW.detail);
            END;
            CREATE TRIGGER IF NOT EXISTS ota_install_created AFTER INSERT ON fw_bcast_install BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.bcast_id,NEW.origin,NEW.created_ts,'operator','install_req','Instalación solicitada');
            END;
            CREATE TRIGGER IF NOT EXISTS ota_install_state AFTER UPDATE OF state ON fw_bcast_install
            WHEN OLD.state != NEW.state BEGIN
                INSERT INTO fw_event(bcast_id,origin,ts,source,kind,detail)
                VALUES(NEW.bcast_id,NEW.origin,COALESCE(NEW.updated_ts,NEW.created_ts),'gateway',NEW.state,NEW.detail);
            END;
        """)

        self.conn.execute("""INSERT OR IGNORE INTO fw_event
            (bcast_id,origin,ts,source,kind,report_id,phase,cause,missing,total)
            SELECT b.id,r.origin,r.ts,'node','report',r.report_id,r.phase,r.cause,r.missing,r.total
            FROM fw_report r JOIN fw_bcast b ON b.id=(SELECT MAX(j.id) FROM fw_bcast j
                WHERE j.xfer=r.xfer AND j.sha256=r.sha256 AND (j.target=r.origin OR j.target IS NULL)
                  AND j.created_ts<=r.ts)
            WHERE NOT EXISTS(SELECT 1 FROM fw_event e WHERE e.origin=r.origin AND e.report_id=r.report_id
                             AND e.phase=r.phase AND e.cause=r.cause)""")

    def _migrate_fw_bcast_target(self) -> None:
        """Añade `target` a fw_bcast si falta. NULL significa toda la red, que
        era lo único que había antes de que el envío a un nodo pasara por este
        mismo transporte (§20.12)."""
        cur = self.conn.execute("PRAGMA table_info(fw_bcast)")
        cols = [row[1] for row in cur.fetchall()]
        if cols and "target" not in cols:
            self.conn.execute("ALTER TABLE fw_bcast ADD COLUMN target INTEGER")
        if cols and "sent" not in cols:
            self.conn.execute(
                "ALTER TABLE fw_bcast ADD COLUMN sent INTEGER NOT NULL DEFAULT 0")
        for col in ("hour_from", "hour_to"):
            if cols and col not in cols:
                self.conn.execute(
                    f"ALTER TABLE fw_bcast ADD COLUMN {col} INTEGER")

    def _migrate_config_push_apply_at(self) -> None:
        """Añade apply_at a config_push si falta (base anterior a §17.8). El
        cero por defecto es "ahora", que es el comportamiento de siempre."""
        cur = self.conn.execute("PRAGMA table_info(config_push)")
        cols = [row[1] for row in cur.fetchall()]
        if cols and "apply_at" not in cols:
            self.conn.execute(
                "ALTER TABLE config_push ADD COLUMN apply_at INTEGER NOT NULL DEFAULT 0")

    def _migrate_net_migration_rescue(self) -> None:
        """Añade el rescate a petición a net_migration si falta.

        La alternancia automática con los parámetros viejos se sustituye por
        un rescate que se pide desde el visor: ausentarse del mundo nuevo cada
        cinco minutos por si acaso deja sorda a la red buena el 5 % del tiempo
        para atender a nadie, y la ventana de quince segundos ni siquiera daba
        para volver a citar a un rezagado.
        """
        cur = self.conn.execute("PRAGMA table_info(net_migration)")
        cols = [row[1] for row in cur.fetchall()]
        if not cols:
            return
        if "rescate_hasta" not in cols:
            self.conn.execute(
                "ALTER TABLE net_migration ADD COLUMN rescate_hasta REAL")
        if "saltar_igual" not in cols:
            self.conn.execute(
                "ALTER TABLE net_migration ADD COLUMN saltar_igual INTEGER "
                "NOT NULL DEFAULT 0")

    def _migrate_node_status_nbiot(self) -> None:
        """Añade las columnas de estado NB-IoT/MQTT a node_status si faltan
        (DB anterior a la fase 2 del estado por nodo). No borra nada."""
        cur = self.conn.execute("PRAGMA table_info(node_status)")
        cols = [row[1] for row in cur.fetchall()]
        real_columns = ("nbiot_updated", "mqtt_seen", "mb_debug_updated",
                  "hl_updated", "parent_updated", "signal_at")
        for col in ("nbiot_flags", "nbiot_csq", "nbiot_updated", "mqtt_seen",
                    "mb_debug", "mb_debug_updated", "last_hop_src", "parent_updated", "signal_at",
                    # Salud del nodo (NODE_HEALTH, §16.1). Llegaba al gateway
                    # y solo se escribía en el log y en MQTT, así que quien
                    # miraba el visor no tenía forma de ver por qué un nodo se
                    # había reiniciado ni cuántas veces le había fallado la
                    # radio.
                    "hl_fault", "hl_reset_reason", "hl_boots", "hl_probes",
                    "hl_reinits", "hl_resets", "hl_reboots", "hl_updated"):
            if col not in cols:
                col_type = "REAL" if col in real_columns else "INTEGER"
                self.conn.execute(
                    f"ALTER TABLE node_status ADD COLUMN {col} {col_type}")

    def _migrate_node_health_details(self) -> None:
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(node_status)")}
        for name, declaration in (
            ("hl_counters_since", "INTEGER NOT NULL DEFAULT 0"),
            ("hl_device_uid", "TEXT"),
            ("hl_boot_id", "INTEGER"),
            ("hl_report_seq", "INTEGER"),
            ("hl_radio_boots_observed", "INTEGER"),
            ("hl_radio_boots_since", "INTEGER"),
            ("hl_radio_link_recovered_at", "INTEGER"),
            ("hl_radio_recovery", "TEXT"),
        ):
            if name not in columns:
                self.conn.execute(f"ALTER TABLE node_status ADD COLUMN {name} {declaration}")


class HealthOutbox:
    """Conserva el informe de radio hasta el acuse del broker."""

    PER_NODE = 128

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def enqueue(self, deployment_id: str, origin: int, wire: dict) -> int:
        # La asignación puede haber cambiado cuando se recupere el enlace.
        # Se conserva el mensaje completo en la transacción de set_health.
        uid, boot, gateway = wire['device_uid'], wire['boot_id'], wire['dest_uid']
        assignment = self.conn.execute("""SELECT operation_id FROM (
            SELECT operation_id,candidate_boot FROM identity_node_replacements
                WHERE deployment_id=? AND origin=? AND uid=? AND state='applied'
            UNION ALL SELECT operation_id,candidate_boot FROM identity_address_assignments
                WHERE origin=? AND uid=? AND state='confirmed')
            WHERE candidate_boot<=? ORDER BY candidate_boot DESC LIMIT 1""",
            (deployment_id, origin, uid, origin, uid, boot)).fetchone()
        payload = json.dumps({
            'schema_version': '4.0', 'deployment_id': deployment_id, 'node_id': origin,
            'device_uid': uid, 'boot_id': boot, 'assignment_id': assignment[0] if assignment else None,
            'fault': wire['hl_fault_name'], 'reset_reason': wire['hl_reset_reason'], 'boots': wire['hl_boots'],
            'recoveries': {'probe': wire['hl_probes'], 'reinit': wire['hl_reinits'],
                           'reset': wire['hl_resets'], 'reboot': wire['hl_reboots']},
            'radio': {'tx_psend': wire['hl_tx_psend'], 'tx_done': wire['hl_tx_done'],
                      'rx_valid': wire['hl_rx_valid']},
        }, separators=(',', ':'))
        if self.conn.execute("""SELECT 1 FROM mqtt_health_outbox
                WHERE origin=? AND deployment_id=? AND gateway_uid=? AND payload=?""",
                (origin, deployment_id, gateway, payload)).fetchone():
            return 0
        self.conn.execute("""INSERT INTO mqtt_health_outbox(origin,deployment_id,gateway_uid,payload)
            VALUES(?,?,?,?)""", (origin, deployment_id, gateway, payload))
        return self.conn.execute("""DELETE FROM mqtt_health_outbox WHERE id IN (
            SELECT id FROM mqtt_health_outbox WHERE origin=? ORDER BY id DESC LIMIT -1 OFFSET ?)""",
            (origin, self.PER_NODE)).rowcount

    def pending(self, deployment_id: str, gateway_uid: str) -> list:
        # Se publica como máximo un informe por tema hasta recibir su PUBACK.
        return self.conn.execute("""SELECT id,origin,payload FROM mqtt_health_outbox WHERE id IN (
            SELECT MIN(id) FROM mqtt_health_outbox WHERE deployment_id=? AND gateway_uid=? GROUP BY origin)
            ORDER BY id""", (deployment_id, gateway_uid)).fetchall()

    def confirm(self, deployment_id: str, gateway_uid: str, entry_id: int, payload: str) -> bool:
        with transaction(self.conn):
            return self.conn.execute("""DELETE FROM mqtt_health_outbox
                WHERE id=? AND deployment_id=? AND gateway_uid=? AND payload=?""",
                (entry_id, deployment_id, gateway_uid, payload)).rowcount == 1


def _buffer_write(method):
    @wraps(method)
    def write(self, *args, **kwargs):
        with transaction(self.conn):
            return method(self, *args, **kwargs)
    return write


class GatewayBuffer:
    def __init__(self, db_path: str, max_entries: int | None = None):
        if max_entries is not None and max_entries < 1:
            raise ValueError('buffer_capacity_invalid')
        self.db_path = db_path
        self._inbox = None
        self._pending_routes = None
        self._capacity_hours = None
        self._capacity_limit = 0
        self._capture_targets = {}
        self._last_capture = {}
        self._last_drop_warning = None
        self.conn = gateway_connect(db_path)
        try:
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=FULL")
            # Al crear varios índices se reutilizan las páginas recién leídas.
            # SQLite solo ocupa la memoria que necesita en esta conexión.
            cache_size = self.conn.execute("PRAGMA cache_size").fetchone()[0]
            self.conn.execute("PRAGMA cache_size=-16384")
            _BufferSchema(self.conn).initialize(max_entries)
            self.conn.execute(f"PRAGMA cache_size={cache_size}")
            self.health_outbox = HealthOutbox(self.conn)
            self.max_entries = self.conn.execute('SELECT capacity FROM buffer_runtime WHERE id=1').fetchone()[0]
            self._known_count = self.count()
            if max_entries is None and self._known_count > self.max_entries:
                self._set_capacity(max(self.max_entries, self.pending_publish()))
        except Exception:
            self.conn.close()
            raise

    def ota_blocks_radio(self, eligible=None) -> bool:
        """Reserva el turno hasta observar la imagen solicitada después de instalar."""
        rows = self.conn.execute("""SELECT id,state FROM (
            SELECT b.id,b.version,b.state,b.updated_ts,k.fw_version,k.t_updated
              FROM fw_bcast b LEFT JOIN node_catalog k ON k.origin_id=b.target
              WHERE b.state IN ('install_req','installing')
            UNION ALL
            SELECT b.id,b.version,i.state,i.updated_ts,k.fw_version,k.t_updated
              FROM fw_bcast_install i JOIN fw_bcast b ON b.id=i.bcast_id
              LEFT JOIN node_catalog k ON k.origin_id=i.origin
              WHERE i.state IN ('pending','installing'))
            WHERE state != 'installing' OR instr(COALESCE(version,''),'+')=0
               OR COALESCE(version=fw_version AND t_updated>=updated_ts,0)=0""").fetchall()
        # Una orden ya enviada conserva el turno aunque se pierda la conexión.
        return any(state == 'installing' or eligible is None or eligible(bid)
                   for bid, state in rows)

    @_buffer_write
    def nbiot_update(self, origin: int, flags: int, csq: int) -> None:
        """Guarda el estado NB-IoT/MQTT que un supernodo reporta en su
        heartbeat (frame-format.md §6). La fila del nodo ya existe: la crea
        status_update al oír esta misma trama, antes de este update."""
        self.conn.execute(
            """UPDATE node_status
                   SET nbiot_flags = ?, nbiot_csq = ?, nbiot_updated = ?
                 WHERE origin = ?""",
            (flags, csq, time.time(), origin))
        from operational_events import connectivity_report
        connectivity_report(self.conn, origin, flags, time.time())

    @_buffer_write
    def set_mb_debug(self, origin: int, mode: int) -> None:
        """Guarda el modo de depuración Modbus que el nodo reporta en su
        NODE_HEALTH (frame-format.md §16.1, v3.4). Lo consume el visor para
        decir cuál está activo: con el modo en `off` no llega ninguna trama
        MODBUS_DEBUG, y sin este dato una pestaña vacía era indistinguible
        de un bus limpio. Upsert por si el nodo aún no tiene fila, con
        last_seen a 0 por la misma razón que en mqtt_seen."""
        self.conn.execute(
            """INSERT INTO node_status (origin, last_seen, mb_debug, mb_debug_updated)
               VALUES (?, 0, ?, ?)
               ON CONFLICT(origin) DO UPDATE SET
                   mb_debug = excluded.mb_debug,
                   mb_debug_updated = excluded.mb_debug_updated""",
            (origin, mode, time.time()))

    def set_health(self, origin: int, fault: int, reset_reason: int,
                   boots: int, probes: int, reinits: int, resets: int,
                   reboots: int, counters_since: int = 0, *, wire: dict | None = None,
                   deployment_id: str | None = None) -> bool:
        """Guarda informes vigentes y confirmaciones de mantenimiento."""
        dropped = 0
        with transaction(self.conn):
            if not self.conn.in_transaction:
                self.conn.execute("BEGIN IMMEDIATE")
            previous = self.conn.execute(
                "SELECT hl_counters_since, hl_device_uid, hl_boot_id, hl_report_seq FROM node_status WHERE origin=?",
                (origin,),
            ).fetchone()
            if wire is not None:
                uid, boot, seq = wire['device_uid'], wire['boot_id'], wire['seq']
                binding = self.conn.execute(
                    "SELECT uid, boot, conflict FROM identity_bindings WHERE origin=?", (origin,)
                ).fetchone()
                if binding != (uid, boot, 0):
                    return False
                if previous and previous[1] is not None and previous[1] != uid:
                    previous = None
                if previous and previous[1:3] == (uid, boot) and previous[3] is not None and seq <= previous[3]:
                    return False
            if previous and previous[0] > counters_since:
                return False
            self.conn.execute(
                """INSERT INTO node_status (origin, last_seen, hl_fault,
                       hl_reset_reason, hl_boots, hl_probes, hl_reinits,
                       hl_resets, hl_reboots, hl_updated, hl_counters_since)
                   VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(origin) DO UPDATE SET
                       hl_fault = excluded.hl_fault,
                       hl_reset_reason = excluded.hl_reset_reason,
                       hl_boots = excluded.hl_boots,
                       hl_probes = excluded.hl_probes,
                       hl_reinits = excluded.hl_reinits,
                       hl_resets = excluded.hl_resets,
                       hl_reboots = excluded.hl_reboots,
                       hl_updated = excluded.hl_updated,
                       hl_counters_since = excluded.hl_counters_since""",
                (origin, fault, reset_reason, boots, probes, reinits, resets,
                 reboots, time.time(), counters_since))
            if wire is not None:
                recovery = wire.get('hl_radio_recovery')
                self.conn.execute(
                    """UPDATE node_status SET hl_device_uid=?, hl_boot_id=?, hl_report_seq=?,
                               hl_radio_boots_observed=?, hl_radio_boots_since=?,
                               hl_radio_link_recovered_at=?, hl_radio_recovery=?
                       WHERE origin=?""",
                    (uid, boot, seq, wire.get('hl_radio_boots_observed'), wire.get('hl_radio_boots_since') or None,
                     wire.get('hl_radio_link_recovered_at') or None, json.dumps(recovery) if recovery else None, origin),
                )
            elif previous and counters_since > previous[0]:
                # La respuesta de mantenimiento confirma la puesta a cero antes del informe completo.
                self.conn.execute(
                    "UPDATE node_status SET hl_radio_boots_observed=NULL, hl_radio_boots_since=NULL WHERE origin=?",
                    (origin,),
                )
            from operational_events import health_report
            health_report(self.conn, origin, dict(fault=fault, reset_reason=reset_reason, boots=boots,
                probes=probes, reinits=reinits, resets=resets, reboots=reboots, counters_since=counters_since), time.time())
            if wire is not None and deployment_id is not None:
                dropped = self.health_outbox.enqueue(deployment_id, origin, wire)
        if dropped:
            LOG.warning('event=mqtt.queue_overflow queue=health origin=%d capacity=%d dropped=%d retry=false',
                        origin, self.health_outbox.PER_NODE, dropped)
        return True

    def hop_for(self, origin: int) -> int:
        """Consulta el último salto verificado dentro de la vigencia del relé."""
        row = _lora_return_evidence(self.conn, origin)
        if _route_evidence_valid(self.conn, origin, row, time.time(), LORA_RETURN_HOP_TTL_S):
            return row.hop
        return origin

    @property
    def pending_routes(self):
        if self._pending_routes is None:
            self._pending_routes = self.inbox.queue('lora_return_routes', 8192, logger=LOG)
        return self._pending_routes

    def learn_lora_return_route(self, parsed: dict, received_at=None, *, preserve_current=False,
                                confirm_catalog=False) -> bool:
        """Anota una recepción admitida que acredita un retorno hacia el equipo."""
        received_at = time.time() if received_at is None else received_at
        origin, hop = parsed['origin_id'], parsed['hop_src']
        if (not parsed.get('identity_verified') or not 1 <= origin <= 254 or not 1 <= hop <= 254
                or parsed['hop_dst'] != 255 or parsed['dest_id'] != 255):
            return False
        sent_at = parsed.get('sec_ts', 0)
        if sent_at >= protocol.SEC_SALT_MAX and not 0 <= received_at - sent_at < LORA_COMMAND_ROUTE_TTL_S:
            return False
        if parsed.get('ts') is not None and not 0 <= received_at - parsed['ts'] < LORA_COMMAND_ROUTE_TTL_S:
            return False
        code = None
        if not self._pending_routes:
            try:
                previous = _lora_return_evidence(self.conn, origin)
                row = self._route_candidate(parsed, received_at, preserve_current, previous)
                if row is None:
                    return False
                with transaction(self.conn):
                    self._write_route(origin, row)
                    renewed = (confirm_catalog and origin == hop and sent_at >= protocol.SEC_SALT_MAX
                               and self._renew_catalog_session(parsed))
                if renewed:
                    LOG.info('event=catalog.session_renewed origin=%d session=%d', origin, row.device_boot)
                return True
            except sqlite3.Error as error:
                code = getattr(error, 'sqlite_errorcode', None)
                if not is_busy(error):
                    LOG.warning('event=route.observation_failed origin=%d error=%s sqlite_errorcode=%s retry=false',
                                origin, type(error).__name__, code)
                    return False

        # Se conserva el orden para poder comparar contadores y heredar la hora
        # del último recorrido completo. La cola no contiene medidas ni acuses.
        fields = ('origin_id', 'hop_src', 'device_uid', 'boot_id', 'tx_uid', 'tx_boot',
                  'tx_counter', 'path', 'ts', 'seq', 'network_id', 'dest_uid')
        observation = {key: parsed[key] for key in fields if key in parsed}
        try:
            relays = [(node, _route_binding(self.conn, node))
                      for node in (parsed.get('path') or [])[1:-1] if node != hop]
            if not self.pending_routes.append((received_at, preserve_current, observation, relays)):
                LOG.error('event=route.storage_full origin=%d retry=false', origin)
                return False
        except (sqlite3.Error, OSError) as error:
            LOG.error('event=route.storage_failed origin=%d error=%s sqlite_errorcode=%s retry=false',
                      origin, type(error).__name__, getattr(error, 'sqlite_errorcode', None))
            return False
        if code is not None:
            LOG.warning('event=route.observation_deferred origin=%d sqlite_errorcode=%d retry=true', origin, code)
        return False

    def _route_candidate(self, parsed, received_at, preserve_current, previous):
        origin, hop = parsed['origin_id'], parsed['hop_src']
        uid, boot = parsed['device_uid'], parsed['boot_id']
        hop_uid, hop_boot, counter = parsed['tx_uid'], parsed['tx_boot'], parsed['tx_counter']
        if (_route_binding(self.conn, origin) != (uid, boot)
                or _route_binding(self.conn, hop) != (hop_uid, hop_boot)):
            return None
        same_session = previous and (previous.device_uid, previous.device_boot) == (uid, boot)
        same_hop = same_session and (previous.hop, previous.hop_uid, previous.hop_boot) == (hop, hop_uid, hop_boot)
        if same_hop and counter <= previous.tx_counter:
            return None
        if (preserve_current and not same_hop
                and _route_evidence_valid(self.conn, origin, previous, received_at, LORA_COMMAND_ROUTE_TTL_S)):
            return None
        captured, seq = (previous.captured_ts, previous.capture_seq) if same_session else (None, None)
        sample_time = parsed.get('ts')
        if sample_time is not None:
            sample_seq = parsed['seq']
            if captured is not None and captured <= received_at:
                offset = (sample_seq - seq) % 65536
                if sample_time < captured or (sample_time == captured and offset >= 32768):
                    return None
                if (sample_time == captured and offset == 0 and not same_hop and hop != origin
                        and _route_evidence_valid(self.conn, origin, previous, received_at, LORA_COMMAND_ROUTE_TTL_S)):
                    return None
            captured, seq = sample_time, sample_seq
        path = parsed.get('path')
        if path:
            path_json, path_at = json.dumps(path), received_at
        else:
            path_json, path_at = (previous.path_json, previous.path_at) if same_hop else (None, None)
        return LoraReturnEvidence(hop, uid, boot, hop_uid, hop_boot, received_at, counter,
                                  path_json, path_at, captured, seq)

    def _renew_catalog_session(self, parsed):
        """Al agotarse la secuencia, el nodo renueva la sesión sin repetir el registro."""
        origin, uid, boot = parsed['origin_id'], parsed['device_uid'], parsed['boot_id']
        try:
            catalog = self.catalog_get(origin)
        except (json.JSONDecodeError, UnicodeDecodeError):
            LOG.warning('event=catalog.session_rejected origin=%d reason=invalid_catalog', origin)
            return False
        if not isinstance(catalog, dict) or catalog.get('boot_id') == boot:
            return False
        # La medida debe confirmar la configuración vigente. Una huella del histórico
        # permite interpretar lecturas anteriores, pero no autoriza órdenes.
        tag = parsed.get('catalog_tag')
        if (not isinstance(tag, str) or not identity.TAG.fullmatch(tag) or tag == '0' * 16
                or type(catalog.get('boot_id')) is not int or not 0 < catalog['boot_id'] < boot
                or catalog.get('catalog_node') != origin or catalog.get('device_uid') != uid
                or catalog.get('catalog_tag') != tag or not isinstance(catalog.get('reads'), list)
                or not parsed.get('reads') or len(catalog['reads']) != len(parsed['reads'])
                or (parsed['tx_uid'], parsed['tx_boot']) != (uid, boot)
                or _route_binding(self.conn, origin) != (uid, boot)
                or identity.operations_blocked(self.conn, origin)
                or identity.active_configuration_id(self.conn, origin, 'config_push') is not None
                or self.conn.execute("""SELECT 1 FROM identity_incidents WHERE origin=? AND active=1
                                      AND kind IN ('catalog_conflict','catalog_mismatch','catalog_missing','unverified')""",
                                     (origin,)).fetchone()):
            return False
        return self.catalog_upsert(origin, dict(catalog, boot_id=boot))

    def _write_route(self, origin, row):
        self.conn.execute('INSERT OR REPLACE INTO lora_return_routes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                          (origin, *row))

    def flush_lora_return_routes(self, network_id):
        """Revalida y guarda solo la última observación admisible por origen en el lote."""
        rows = self.pending_routes.batch(256)
        if not rows:
            return
        observations = [json.loads(payload) for _, payload in rows]
        updates = {}
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            now = time.time()
            for received_at, preserve, parsed, relays in observations:
                origin, hop = parsed['origin_id'], parsed['hop_src']
                if (not 0 <= now - received_at < LORA_RETURN_HOP_TTL_S
                        or parsed.get('network_id', network_id) != network_id):
                    continue
                if 'dest_uid' in parsed:
                    gateway = _route_binding(self.conn, 255)
                    if not gateway or gateway[0] != parsed['dest_uid']:
                        continue
                if (identity.blocked(self.conn, origin) or identity.blocked(self.conn, hop)
                        or any(not binding or _route_binding(self.conn, node) != tuple(binding)
                               or identity.blocked(self.conn, node) for node, binding in relays)):
                    continue
                previous = updates.get(origin) or _lora_return_evidence(self.conn, origin)
                if previous and received_at < previous.observed_at:
                    continue
                row = self._route_candidate(parsed, received_at, preserve, previous)
                if row is not None:
                    updates[origin] = row
            for origin, row in updates.items():
                self._write_route(origin, row)
        # Tras un corte entre las dos confirmaciones, el contador impide repetir el cambio.
        self.pending_routes.confirm(rows)
        LOG.info('event=route.observations_processed observations=%d recovered=%d pending=%d',
                 len(rows), len(updates), len(self.pending_routes))

    # ----- Cola de envíos de configuración por LoRa (spec §17) -----

    def bcast_install_next(self) -> dict | None:
        """Siguiente instalación de una imagen difundida, con los datos de su
        difusión (§20.12)."""
        row = self.conn.execute(
            """SELECT i.id, i.origin, b.xfer, b.sha256, b.version, b.id
                 FROM fw_bcast_install i
                 JOIN fw_bcast b ON b.id = i.bcast_id
                WHERE i.state = 'pending' ORDER BY i.id LIMIT 1""").fetchone()
        if row is None:
            return None
        return {"id": row[0], "origin": row[1], "xfer": row[2],
                "sha256": row[3], "version": row[4], "bcast_id": row[5]}

    def reserve_install(self, identifier, *, campaign=False):
        from firmware_campaigns import broadcast_downgrade

        if self.conn.in_transaction:
            raise sqlite3.OperationalError('install_transaction_active')
        with transaction(self.conn):
            self.conn.execute('BEGIN IMMEDIATE')
            if campaign:
                target = self.conn.execute('''SELECT b.version,i.origin FROM fw_bcast_install i
                    JOIN fw_bcast b ON b.id=i.bcast_id WHERE i.id=? AND i.state='pending' ''', (identifier,)).fetchone()
            else:
                target = self.conn.execute("SELECT version,target FROM fw_bcast WHERE id=? AND state='install_req'",
                                           (identifier,)).fetchone()
            if not target:
                return False
            if broadcast_downgrade(self.conn, *target):
                table = 'fw_bcast_install' if campaign else 'fw_bcast'
                self.conn.execute(f"UPDATE {table} SET state='failed',detail='downgrade_blocked',updated_ts=? WHERE id=?",
                                  (time.time(), identifier))
                return False
            if campaign:
                return self.conn.execute("""UPDATE fw_bcast_install SET state='installing', updated_ts=?
                    WHERE id=? AND state='pending'""", (time.time(), identifier)).rowcount == 1
            return self.conn.execute("""UPDATE fw_bcast SET state='installing', updated_ts=?
                WHERE id=? AND state='install_req'""", (time.time(), identifier)).rowcount == 1

    def finish_install_dispatch(self, identifier, accepted, *, campaign=False):
        with transaction(self.conn):
            if campaign:
                self.conn.execute("""UPDATE fw_bcast_install SET state=?,detail=?
                    WHERE id=? AND state='installing'""",
                    ('installing' if accepted else 'pending', 'orden enviada al nodo' if accepted else None, identifier))
            elif accepted:
                self.conn.execute("""UPDATE fw_bcast SET auto_install=0,detail='orden enviada al nodo'
                    WHERE id=? AND state='installing'""", (identifier,))
            else:
                self.conn.execute("""UPDATE fw_bcast SET state='install_req'
                    WHERE id=? AND state='installing'""", (identifier,))

    @_buffer_write
    def bcast_install_state(self, inst_id: int, state: str,
                            detail: str | None = None) -> None:
        self.conn.execute(
            """UPDATE fw_bcast_install SET state = ?, detail = ?,
                      updated_ts = ? WHERE id = ?""",
            (state, detail, time.time(), inst_id))

    def pending_broadcast_install_for_node(self, origin: int) -> dict | None:
        """La instalación de ese nodo que espera veredicto, si la hay."""
        row = self.conn.execute(
            """SELECT i.id, i.created_ts, b.version, b.xfer FROM fw_bcast_install i
                JOIN fw_bcast b ON b.id=i.bcast_id
                WHERE i.origin = ? AND i.state = 'installing'
             ORDER BY i.id DESC LIMIT 1""", (int(origin),)).fetchone()
        return None if row is None else {"id": row[0], "created_ts": row[1], "version": row[2], "xfer":row[3]}

    # ----- Sondeo de disponibilidad (spec §22) -----

    def probe_next(self) -> dict | None:
        """Siguiente sondeo por emitir, o None."""
        row = self.conn.execute(
            """SELECT id, origin, para_que FROM node_probe
                WHERE state = 'pending' ORDER BY id LIMIT 1""").fetchone()
        if row is None:
            return None
        return {"id": row[0], "origin": row[1], "para_que": row[2]}

    @_buffer_write
    def probe_state(self, probe_id: int, state: str, ready: int | None = None,
                    reason: int | None = None, detail: str | None = None) -> bool:
        if state == 'asking' and self.conn.in_transaction:
            raise sqlite3.OperationalError('probe_transaction_active')
        expected = 'pending' if state == 'asking' else 'asking'
        return self.conn.execute(
            """UPDATE node_probe SET state = ?, listo = ?, motivo = ?,
                      detail = ?, updated_ts = ? WHERE id = ? AND state = ?""",
            (state, ready, reason, detail, time.time(), probe_id, expected)).rowcount == 1

    @_buffer_write
    def expire_probes(self, timeout_s: float) -> list[tuple[int, int, str]]:
        """Cierra los sondeos vencidos y devuelve el estado anterior."""
        now = time.time()
        expired = self.conn.execute(
            """SELECT id, origin, state FROM node_probe
                 WHERE state IN ('pending','asking') AND created_ts < ?""",
            (now - timeout_s,)).fetchall()
        if expired:
            self.conn.executemany(
                """UPDATE node_probe SET state = 'timeout', listo = 0,
                          detail = 'el nodo no contesto al sondeo', updated_ts = ?
                     WHERE id = ? AND state = ?""",
                ((now, probe_id, state) for probe_id, _, state in expired))
        return expired

    def config_push_next(self) -> dict | None:
        """Siguiente petición que atender, o None. La toma el servicio del
        gateway; el visor solo inserta y consulta el estado.

        Incluye las que quedaron en `sending`: el estado de una transferencia vive en
        la memoria del servicio, así que un reinicio la deja huérfana, ni en
        memoria ni recogible. Y como el visor no deja encolar otra al mismo
        nodo mientras haya una viva, esa fila bloqueaba el canal de ese nodo
        para siempre. Medido el 2-ago-2026: un envío al supernodo se quedó en
        `sending` en uno de los reinicios de la noche y no había forma de
        mandar otro.

        Repetirla es inocuo: son unos pocos fragmentos, y el nodo reconoce la
        transferencia por el sha de su contenido, así que reanuda en vez de
        empezar de cero.
        """
        cur = self.conn.execute(
            """SELECT id, origin, config, apply_at FROM config_push
                WHERE transport='lora' AND state IN ('pending', 'sending') ORDER BY id LIMIT 1""")
        row = cur.fetchone()
        if row is None:
            return None
        return {"id": row[0], "origin": row[1], "config": row[2],
                "apply_at": row[3] or 0}

    def _capture_intervals(self, sample_limit: int):
        # El tiempo de recepción falsearía la frecuencia al vaciarse la cola del nodo.
        for (origin,) in self.conn.execute(BUFFER_ORIGINS + ' SELECT origin FROM origins WHERE origin IS NOT NULL'):
            rows = self.conn.execute(
                """SELECT ts FROM buffer WHERE origin_id=? AND ts>0
                   ORDER BY ts DESC LIMIT ?""", (origin, sample_limit + 1))
            times = [row[0] for row in rows]
            if len(times) < 3:
                continue
            intervals = sorted(a - b for a, b in zip(times, times[1:]) if a > b)
            if intervals:
                yield origin, times[0], intervals[len(intervals) // 2]

    def telemetry_interval_s(self, sample_limit: int = 10) -> float | None:
        """La ventana de silencio se calcula con el nodo de mayor frecuencia."""
        return min((interval for _, _, interval in self._capture_intervals(sample_limit)), default=None)

    def _set_capacity(self, capacity):
        if capacity != self.max_entries:
            with transaction(self.conn):
                self.conn.execute('UPDATE buffer_runtime SET capacity=? WHERE id=1', (capacity,))
            self.max_entries = capacity

    def adjust_capacity(self, hours: int, *, free_bytes: int | None = None) -> int:
        """Estima la capacidad conjunta sin recortar de golpe las entregas pendientes."""
        if hours < 1:
            raise ValueError('buffer_hours_invalid')
        self._capacity_hours = hours
        self._known_count = self.count()
        if free_bytes is None:
            try:
                free_bytes = shutil.disk_usage(Path(self.db_path).parent).free
            except OSError:
                self._capacity_limit = 0
                if self._known_count > self.max_entries:
                    self._set_capacity(max(self.max_entries, self.pending_publish()))
                LOG.warning('event=buffer.capacity_unavailable reason=disk_usage retry=true')
                return self.max_entries
        intervals = list(self._capture_intervals(10))
        self._last_capture = {origin: latest for origin, latest, _ in intervals}
        self._capture_targets = {origin: math.ceil(hours * 3600 / interval)
                                 for origin, _, interval in intervals}
        requested = sum(self._capture_targets.values())
        # Se presupuestan 2 KiB por captura con índices y se limita el crecimiento
        # a una décima parte del espacio libre para dejar margen al diario y al sistema.
        self._capacity_limit = (self._known_count + free_bytes // 2048) // 10
        capacity = max(1, self.pending_publish(), min(max(1000, requested), self._capacity_limit))
        if capacity != self.max_entries:
            self._set_capacity(capacity)
            LOG.info('event=buffer.capacity_changed hours=%d origins=%d requested=%d capacity=%d',
                     hours, len(intervals), requested, capacity)
        return capacity

    def _observe_capture_rate(self, origin, timestamp, count):
        # Si la cola se llena entre dos revisiones, se usa el último intervalo
        # de captura sin ampliar el presupuesto de disco. La revisión periódica
        # vuelve a calcular la mediana para que un intervalo aislado no perdure.
        previous = self._last_capture.get(origin)
        if not timestamp or (previous is not None and timestamp <= previous):
            return
        self._last_capture[origin] = timestamp
        if previous is None or count < self.max_entries or self.max_entries >= self._capacity_limit:
            return
        target = math.ceil(self._capacity_hours * 3600 / (timestamp - previous))
        if target <= self._capture_targets.get(origin, 0):
            return
        self._capture_targets[origin] = target
        capacity = min(sum(self._capture_targets.values()), self._capacity_limit)
        if capacity > self.max_entries:
            self._set_capacity(capacity)
            LOG.info('event=buffer.capacity_changed hours=%d origin=%d capacity=%d reason=faster_capture',
                     self._capacity_hours, origin, capacity)

    # ----- Ventanas de silencio pedidas desde el visor (spec §19) -----

    def quiet_req_next(self) -> dict | None:
        cur = self.conn.execute(
            """SELECT id, duration_s, state, COALESCE(updated_ts, created_ts)
                 FROM quiet_req WHERE state IN ('pending', 'running')
                ORDER BY state DESC, id LIMIT 1""")
        row = cur.fetchone()
        return None if row is None else {
            "id": row[0], "duration_s": row[1], "state": row[2], "updated_ts": row[3]}

    @_buffer_write
    def quiet_req_state(self, req_id: int, state: str,
                        detail: str | None = None) -> None:
        self.conn.execute(
            """UPDATE quiet_req SET state = ?, detail = ?, updated_ts = ?
                WHERE id = ?""", (state, detail, time.time(), req_id))

    # ----- Difusión de firmware (spec §20) -----

    def bcast_active(self, eligible=None) -> dict | None:
        """La difusión que el emisor tiene que atender, o None.

        `ready` cuenta como terminada aunque la imagen todavía no esté
        instalada en nadie: significa que ya está entregada, y a partir de ahí
        manda la orden de instalar, que va nodo a nodo. Sin excluirla aquí, el
        emisor la recogía otra vez en la vuelta siguiente y reemitía la imagen
        entera en bucle. Lo encontró la prueba de la máquina de estados.

        `install_req` e `installing` se excluyen por lo mismo, y se dejaron
        fuera la primera vez: son los estados que vienen JUSTO DESPUÉS de
        `ready`, así que la imagen está igual de entregada. Pulsar instalar
        escribía `install_req`, esta consulta lo leía como trabajo pendiente y
        el emisor relanzaba medio mega encima de una imagen ya verificada,
        borrando de paso la orden que acababa de darse. Se midió en banco el
        1-ago-2026: la operación volvió a arrancar catorce segundos después de
        darse por completa. La regla es que aquí solo entra lo que todavía no
        está en el nodo.
        """
        cur = self.conn.execute(
            """SELECT id, xfer, path, version, total_len, sha256, block_k,
                      block_r, state, pass_no, detail, target,
                      hour_from, hour_to, allow_duty_override
                 FROM fw_bcast
                WHERE state NOT IN ('ready', 'install_req', 'installing',
                                    'done', 'failed', 'cancelled')
             ORDER BY id ASC""")
        row = next((candidate for candidate in cur if eligible is None or eligible(candidate[0])), None)
        if row is None:
            return None
        field_names = ("id", "xfer", "path", "version", "total_len", "sha256",
                  "block_k", "block_r", "state", "pass_no", "detail", "target",
                  "hour_from", "hour_to", "allow_duty_override")
        return dict(zip(field_names, row))

    @_buffer_write
    def bcast_state(self, bcast_id: int, state: str,
                    detail: str | None = None, pass_no: int | None = None) -> None:
        if pass_no is None:
            self.conn.execute(
                """UPDATE fw_bcast SET state = ?, detail = ?, updated_ts = ?
                    WHERE id = ?""", (state, detail, time.time(), bcast_id))
        else:
            self.conn.execute(
                """UPDATE fw_bcast SET state = ?, detail = ?, pass_no = ?,
                          updated_ts = ? WHERE id = ?""",
                (state, detail, pass_no, time.time(), bcast_id))

    @_buffer_write
    def bcast_progress(self, bcast_id: int, sent: int) -> None:
        """Bytes ya emitidos, para que el visor pueda pintar una barra.

        Es lo que el gateway sabe: cuánto ha EMITIDO. Lo que el nodo tiene de
        verdad no se sabe hasta que se le pregunta al final de cada pasada, y
        eso es propio de este transporte, no una carencia (§20.12)."""
        self.conn.execute(
            "UPDATE fw_bcast SET sent = ?, updated_ts = ? WHERE id = ?",
            (int(sent), time.time(), int(bcast_id)))

    @_buffer_write
    def bcast_map_set(self, bcast_id: int, node_id: int, bits: bytes,
                      missing: int) -> None:
        self.conn.execute(
            """INSERT INTO fw_bcast_map (bcast_id, node_id, bits, missing, ts)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(bcast_id, node_id)
               DO UPDATE SET bits = excluded.bits, missing = excluded.missing,
                             ts = excluded.ts""",
            (int(bcast_id), int(node_id), bits, int(missing), time.time()))

    def bcast_maps(self, bcast_id: int) -> list[dict]:
        cur = self.conn.execute(
            """SELECT node_id, bits, missing, ts FROM fw_bcast_map
                WHERE bcast_id = ? ORDER BY node_id""", (int(bcast_id),))
        return [{"node_id": r[0], "bits": r[1], "missing": r[2], "ts": r[3]}
                for r in cur.fetchall()]

    @_buffer_write
    def bcast_maps_clear(self, bcast_id: int) -> None:
        """Antes de cada pasada de reparación: los mapas viejos describen un
        estado anterior, y mezclarlos con los nuevos reemitiría fragmentos que
        ya han llegado."""
        self.conn.execute("DELETE FROM fw_bcast_map WHERE bcast_id = ?",
                          (int(bcast_id),))

    # ----- Cambio de parámetros de red (spec §17.8) -----

    @_buffer_write
    def seed_migration_distribution(self, migration_id: int, origins: list) -> None:
        """Apunta a quién hay que repartirle la configuración nueva."""
        for o in origins:
            self.conn.execute(
                """INSERT OR IGNORE INTO net_migration_reparto
                       (migration_id, origin, state, updated_ts)
                   VALUES (?, ?, 'pending', ?)""",
                (int(migration_id), int(o), time.time()))

    def list_migration_distribution(self, migration_id: int) -> list[dict]:
        cur = self.conn.execute(
            """SELECT origin, state, read_id, push_id, detail
                 FROM net_migration_reparto
                WHERE migration_id = ? ORDER BY origin""", (int(migration_id),))
        return [{"origin": r[0], "state": r[1], "read_id": r[2],
                 "push_id": r[3], "detail": r[4]} for r in cur.fetchall()]

    @_buffer_write
    def update_migration_distribution(self, migration_id: int, origin: int, state: str,
                      read_id: int | None = None, push_id: int | None = None,
                      detail: str | None = None) -> None:
        field_names = ["state = ?", "updated_ts = ?"]
        vals: list = [state, time.time()]
        if read_id is not None:
            field_names.append("read_id = ?"); vals.append(read_id)
        if push_id is not None:
            field_names.append("push_id = ?"); vals.append(push_id)
        if detail is not None:
            field_names.append("detail = ?"); vals.append(detail)
        vals += [int(migration_id), int(origin)]
        self.conn.execute(
            f"UPDATE net_migration_reparto SET {', '.join(field_names)} "
            f"WHERE migration_id = ? AND origin = ?", vals)

    def migration_active(self) -> dict | None:
        """La operación viva, o None. Viva es todo lo que no está cerrado ni
        abortado: una operación pasada del salto sigue viva mientras dure su
        ventana de recuperación."""
        cur = self.conn.execute(
            """SELECT id, apply_at, old_profile, new_profile, state,
                      recov_win_s, recov_per_s, recov_until, detail,
                      rescate_hasta, saltar_igual
                 FROM net_migration
                WHERE state IN ('programada', 'saltada')
             ORDER BY id DESC LIMIT 1""")
        row = cur.fetchone()
        if row is None:
            return None
        return {
            "id": row[0], "apply_at": row[1],
            "old_profile": json.loads(row[2]), "new_profile": json.loads(row[3]),
            "state": row[4], "recov_win_s": row[5], "recov_per_s": row[6],
            "recov_until": row[7], "detail": row[8],
            # Hasta cuándo hay que estar en los parámetros viejos buscando
            # rezagados. Lo pone el botón del visor, no un temporizador.
            "rescate_hasta": row[9] or 0,
            # El operador ha dicho que se salte sin los que falten.
            "saltar_igual": bool(row[10]),
        }

    @_buffer_write
    def migration_create(self, apply_at: int, old_profile: dict,
                         new_profile: dict, recov_win_s: int,
                         recov_per_s: int, recov_until: int) -> int:
        """Programa una operación. Aborta cualquier otra viva: dos cambios de
        parámetros solapados no tienen lectura posible, y el último es el que
        el operador acaba de decidir."""
        self.conn.execute(
            """UPDATE net_migration SET state = 'abortada', updated_ts = ?,
                      detail = 'sustituida por una operación posterior'
                WHERE state IN ('programada', 'saltada')""", (time.time(),))
        cur = self.conn.execute(
            """INSERT INTO net_migration
                   (apply_at, old_profile, new_profile, state, recov_win_s,
                    recov_per_s, recov_until, created_ts)
               VALUES (?, ?, ?, 'programada', ?, ?, ?, ?)""",
            (int(apply_at), json.dumps(old_profile), json.dumps(new_profile),
             int(recov_win_s), int(recov_per_s), int(recov_until), time.time()))
        return int(cur.lastrowid)

    @_buffer_write
    def migration_state(self, mig_id: int, state: str,
                        detail: str | None = None) -> None:
        self.conn.execute(
            """UPDATE net_migration SET state = ?, detail = ?, updated_ts = ?
                WHERE id = ?""", (state, detail, time.time(), mig_id))

    @_buffer_write
    def migration_seen(self, mig_id: int, node_id: int, profile: str) -> None:
        """Anota que se ha oído a un nodo en uno de los dos mundos. Se refresca
        la marca de tiempo si ya estaba: interesa el último rastro."""
        self.conn.execute(
            """INSERT INTO net_migration_seen (migration_id, node_id, profile, ts)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(migration_id, node_id, profile)
               DO UPDATE SET ts = excluded.ts""",
            (int(mig_id), int(node_id), profile, time.time()))

    @_buffer_write
    def config_push_state(self, push_id: int, state: str,
                          detail: str | None = None) -> None:
        """Avanza el estado de una petición: sending, committing, done o
        failed, con el detalle que el nodo devuelva en su veredicto."""
        self.conn.execute(
            """UPDATE config_push
                  SET state = ?, detail = ?, updated_ts = ?
                WHERE id = ?""",
            (state, detail, time.time(), push_id))

    def config_read_next(self) -> dict | None:
        """Siguiente lectura pendiente, o None."""
        cur = self.conn.execute(
            """SELECT id, origin FROM config_read
                WHERE transport='lora' AND state = 'pending' ORDER BY id LIMIT 1""")
        row = cur.fetchone()
        return None if row is None else {"id": row[0], "origin": row[1]}

    @_buffer_write
    def config_read_state(self, read_id: int, state: str,
                          config: str | None = None,
                          detail: str | None = None) -> None:
        """Avanza el estado de una lectura: reading, done o failed."""
        self.conn.execute(
            """UPDATE config_read
                  SET state = ?, config = COALESCE(?, config),
                      detail = ?, updated_ts = ?
                WHERE id = ?""",
            (state, config, detail, time.time(), read_id))

    @_buffer_write
    def config_read_progress(self, read_id: int, received: int, total: int) -> None:
        if not 1 <= total <= 32 or not 0 <= received <= total:
            raise ValueError("Recuento de fragmentos de configuración inválido")
        self.conn.execute(
            """UPDATE config_read SET received_fragments=?, total_fragments=?, updated_ts=?
               WHERE id=? AND state IN ('pending','asking','reading','receiving')""",
            (received, total, time.time(), read_id))

    def mb_debug_all(self) -> dict:
        """Modo de depuración Modbus conocido de cada nodo, {origin: modo}.
        Lo lee el servicio al arrancar para no quedarse ciego hasta que
        llegue el primer NODE_HEALTH de cada nodo (que solo se emite al
        arrancar el nodo, no periódicamente)."""
        cur = self.conn.execute(
            """SELECT origin, mb_debug FROM node_status
                WHERE mb_debug IS NOT NULL""")
        return {row[0]: row[1] for row in cur.fetchall()}

    @_buffer_write
    def mqtt_seen(self, publisher: int, received_at: float = None) -> None:
        """Marca que un supernodo publicó en el broker cloud (lo oyó la
        suscripción del gateway): su NB-IoT y MQTT están operativos ahora.
        Upsert por si el nodo aún no tiene fila. En una fila nueva last_seen
        va a 0 (epoch): oírlo por MQTT no lo pone en línea por LoRa; solo una
        trama LoRa real (status_update) mueve last_seen."""
        self.conn.execute(
            """INSERT INTO node_status (origin, last_seen, mqtt_seen)
               VALUES (?, 0, ?)
               ON CONFLICT(origin) DO UPDATE SET mqtt_seen = excluded.mqtt_seen""",
            (publisher, time.time() if received_at is None else received_at))
        from operational_events import connectivity_report
        connectivity_report(self.conn, publisher, 3, time.time() if received_at is None else received_at, publication=True)

    @_buffer_write
    def observe_route(self, origin, captured_ts, seq, source, publisher, path, observed_at, received_at=None):
        self._observe_route(origin, captured_ts, seq, source, publisher, path, observed_at, received_at)

    def _observe_route(self, origin, captured_ts, seq, source, publisher, path, observed_at, received_at=None):
        received_at = time.time() if received_at is None else received_at
        if (source not in ("lora", "nbiot") or not isinstance(path,list)
                or not 1 <= len(path) <= 16 or any(type(i) is not int or not 1 <= i <= 255 for i in path)
                or len(set(path)) != len(path) or path[0] != origin or path[-1] != publisher
                or 255 in path[:-1] or not isinstance(observed_at,(int,float))
                or not 0 < observed_at <= received_at or not 0 < captured_ts <= received_at):
            return
        changed = self.conn.execute("""INSERT INTO delivery_routes VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(origin,source) DO UPDATE SET publisher=excluded.publisher,
            captured_ts=excluded.captured_ts, seq=excluded.seq, observed_at=excluded.observed_at,
            received_at=excluded.received_at, path_json=excluded.path_json
            WHERE delivery_routes.captured_ts > excluded.received_at
               OR excluded.captured_ts > delivery_routes.captured_ts
               OR (excluded.captured_ts = delivery_routes.captured_ts AND
                   ((excluded.seq - delivery_routes.seq + 65536) % 65536 BETWEEN 1 AND 32767
                    OR (excluded.seq = delivery_routes.seq AND
                        excluded.observed_at > delivery_routes.observed_at)))""",
            (origin,source,publisher,captured_ts,seq,observed_at,received_at,json.dumps(path)))
        if changed.rowcount:
            from operational_events import route_observed
            route_observed(self.conn, origin, source, publisher, path, captured_ts, observed_at, received_at)

    def _lora_sample(self, key):
        return self.conn.execute('''SELECT catalog_tag, reads_json FROM buffer
            WHERE origin_id=? AND device_uid=? AND boot_id=? AND ts=? AND seq=?''', key).fetchone()

    def _nbiot_sample_digest(self, key):
        row = self.conn.execute('''SELECT digest FROM nbiot_sample_evidence
            WHERE origin=? AND device_uid=? AND boot_id=? AND ts=? AND seq=?''', key).fetchone()
        if row is not None:
            return row[0]
        # El último dato puede proceder de una instalación anterior o seguir visible tras la purga.
        origin, uid, boot, ts, seq = key
        last = self.conn.execute('SELECT reads_json FROM nbiot_last WHERE origin=? AND captured_ts=?',
                                 (origin, ts)).fetchone()
        if last is not None:
            try:
                data = json.loads(last[0])
                if isinstance(data, dict) and (data.get('device_uid'), data.get('boot_id'), data.get('seq')) == (uid, boot, seq):
                    return _sample_digest(data['catalog_tag'], data['v'], data.get('st'))
            except (KeyError, TypeError, ValueError, OverflowError, struct.error):
                pass
        return None

    @_buffer_write
    def _sample_matches(self, key, digest, lora_row, nbiot_digest, candidate):
        previous = nbiot_digest
        if lora_row is not None:
            tag, encoded = lora_row
            try:
                data = json.loads(encoded)
                values = data.get('v') if isinstance(data, dict) else data
                statuses = data.get('st') if isinstance(data, dict) else None
                previous = _sample_digest(tag, values, statuses, lora=True)
            except (TypeError, ValueError, OverflowError, struct.error):
                pass
        if previous is None or previous == digest:
            return True
        self.conn.execute('INSERT OR IGNORE INTO sample_identity_conflicts VALUES (?,?,?,?,?,?)',
                          (*key, time.time()))
        self.conn.execute('''UPDATE modbus_commands SET verification_conflict=1
            WHERE origin=? AND device_uid=? AND verified_boot_id=? AND verified_ts=? AND verified_seq=?''', key)
        identity.incident(self.conn, 'sample_conflict', key[0],
                          'La misma identidad de muestra llegó con otro contenido.')
        identity.quarantine(self.conn, candidate, 'sample_conflict')
        return False

    def _prune_sample_conflicts(self):
        self.conn.execute('''DELETE FROM sample_identity_conflicts
            WHERE NOT EXISTS (SELECT 1 FROM buffer b WHERE
                (b.origin_id,b.device_uid,b.boot_id,b.ts,b.seq) =
                (sample_identity_conflicts.origin,sample_identity_conflicts.device_uid,
                 sample_identity_conflicts.boot_id,sample_identity_conflicts.ts,sample_identity_conflicts.seq))
            AND NOT EXISTS (SELECT 1 FROM nbiot_sample_evidence s WHERE
                (s.origin,s.device_uid,s.boot_id,s.ts,s.seq) =
                (sample_identity_conflicts.origin,sample_identity_conflicts.device_uid,
                 sample_identity_conflicts.boot_id,sample_identity_conflicts.ts,sample_identity_conflicts.seq))
            AND NOT EXISTS (SELECT 1 FROM nbiot_last n
                WHERE n.origin=sample_identity_conflicts.origin AND n.captured_ts=sample_identity_conflicts.ts
                  AND CASE WHEN json_valid(n.reads_json) THEN
                    (json_extract(n.reads_json,'$.device_uid'),json_extract(n.reads_json,'$.boot_id'),
                     json_extract(n.reads_json,'$.seq')) =
                    (sample_identity_conflicts.device_uid,sample_identity_conflicts.boot_id,
                     sample_identity_conflicts.seq) ELSE 0 END)''')

    @_buffer_write
    def nbiot_last_update(self, origin: int, captured_ts: int,
                          reads_json: str, via_publisher: int, received_at: float = None) -> bool:
        """Guarda el último dato de un nodo recibido por NB-IoT (batch del
        supernodo en el broker). Solo si es más reciente que lo guardado, por
        si un batch reordenado trae una muestra vieja."""
        received_at = time.time() if received_at is None else received_at
        if not 0 < captured_ts <= received_at:
            return False
        sample = json.loads(reads_json)
        pruned = False
        if isinstance(sample, dict) and sample.get('device_uid'):
            uid, boot, seq = sample['device_uid'], sample.get('boot_id'), sample.get('seq')
            if identity.inactive_device(self.conn, uid):
                return False
            if type(boot) is int and 0 < boot <= 0xFFFFFFFF and type(seq) is int and 0 <= seq <= 65535:
                try:
                    digest = _sample_digest(sample.get('catalog_tag'), sample.get('v'), sample.get('st'))
                except (ValueError, OverflowError, struct.error):
                    identity.quarantine(self.conn, dict(sample, origin=origin, ts=captured_ts), 'invalid_sample_content')
                    return False
                key = origin, uid, boot, captured_ts, seq
                candidate = dict(sample, origin=origin, ts=captured_ts)
                if not self._sample_matches(key, digest, self._lora_sample(key), self._nbiot_sample_digest(key), candidate):
                    return False
                tag = sample.get('catalog_tag')
                if not isinstance(tag, str) or not self.conn.execute(
                        'SELECT 1 FROM identity_catalogs WHERE uid=? AND tag=? AND origin=?', (uid, tag, origin)).fetchone():
                    identity.incident(self.conn, 'catalog_missing', origin, 'El dato celular anuncia un catálogo que todavía no se ha recibido.')
                    identity.quarantine(self.conn, candidate, 'catalog_missing')
                    return False
                inserted = self.conn.execute('INSERT OR IGNORE INTO nbiot_sample_evidence VALUES (?,?,?,?,?,?)',
                                             (*key, digest)).rowcount
                if inserted:
                    pruned = self.conn.execute('''DELETE FROM nbiot_sample_evidence WHERE rowid <= (
                        SELECT rowid FROM nbiot_sample_evidence ORDER BY rowid DESC LIMIT 1 OFFSET ?)''',
                        (self.max_entries,)).rowcount
            node_locations.store_sqlite(self.conn, origin, sample['device_uid'], sample.get('catalog_tag'),
                sample.get('boot_id'), sample.get('seq'), captured_ts, sample.get('v'), sample.get('st'), received_at)
        self.conn.execute(
            "INSERT OR IGNORE INTO nbiot_captures VALUES (?, ?)",
            (origin, captured_ts))
        self.conn.execute(
            """DELETE FROM nbiot_captures WHERE origin = ? AND captured_ts NOT IN
               (SELECT captured_ts FROM nbiot_captures WHERE origin = ?
                ORDER BY captured_ts DESC LIMIT 8)""", (origin, origin))
        self.conn.execute(
            """INSERT INTO nbiot_last
                   (origin, captured_ts, recv_ts, reads_json, via_publisher)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(origin) DO UPDATE SET
                   captured_ts   = excluded.captured_ts,
                   recv_ts       = excluded.recv_ts,
                   reads_json    = excluded.reads_json,
                   via_publisher = excluded.via_publisher
               WHERE excluded.captured_ts > nbiot_last.captured_ts""",
            (origin, captured_ts, received_at, reads_json, via_publisher))
        if pruned:
            self._prune_sample_conflicts()
        return True

    def accept(self, parsed: dict, rssi: float, snr: float) -> bool | None:
        """Devuelve True si la captura es nueva, False si es una copia y
        None si se rechaza. La clave incluye origen, UID, arranque, hora y secuencia."""
        data = None
        values = []
        statuses = parsed.get('st')
        if 'reads' in parsed:
            values = [None if isinstance(value, float) and not math.isfinite(value) else value
                      for value in parsed['reads']]
            data = values
            if parsed.get('path'):
                data = dict(v=values, st=statuses, path=parsed['path'], path_at=time.time())
            elif statuses and any(statuses):
                data = dict(v=values, st=statuses)

        previous = None
        key = (parsed['origin_id'], parsed.get('device_uid', ''), parsed.get('boot_id', 0),
               parsed.get('ts', 0), parsed['seq'])
        if parsed.get('identity_verified'):
            if identity.inactive_device(self.conn, parsed.get('device_uid')):
                return None
            if identity.blocked(self.conn,parsed['origin_id']):
                identity.quarantine(self.conn,parsed,'identity_conflict'); return None
            origin, uid, tag = parsed['origin_id'], parsed['device_uid'], parsed['catalog_tag']
            try:
                digest = _sample_digest(tag, values, statuses)
            except (ValueError, OverflowError, struct.error):
                identity.quarantine(self.conn, parsed, 'invalid_sample_content')
                return None
            previous = self._lora_sample(key)
            if not self._sample_matches(key, digest, previous, self._nbiot_sample_digest(key), parsed):
                return None
            if not self.conn.execute('SELECT 1 FROM identity_catalogs WHERE uid=? AND tag=? AND origin=?',
                                     (uid, tag, origin)).fetchone():
                with transaction(self.conn):
                    identity.incident(self.conn,'catalog_missing',origin,'La muestra anuncia un catálogo que todavía no se ha recibido.')
                    identity.quarantine(self.conn,parsed,'catalog_missing')
                return None
            if data is not None:
                if not isinstance(data, dict):
                    data = dict(v=data)
                data.update(device_uid=parsed['device_uid'], boot_id=parsed['boot_id'],
                            catalog_tag=parsed['catalog_tag'])
        reads_json = json.dumps(data) if data is not None else None
        path = parsed.get('path')
        storing_sample = False
        try:
            with transaction(self.conn):
                # La cadencia se calcula con las capturas anteriores. Una copia también puede cambiar de ruta.
                if path:
                    self._observe_route(parsed['origin_id'], parsed.get('ts', 0), parsed['seq'],
                                        'lora', 255, path, time.time())
                if previous is not None:
                    return False
                storing_sample = True
                inserted = self.conn.execute(
                    """INSERT INTO buffer
                       (origin_id, device_uid, boot_id, catalog_tag, ts, seq, t_recv, schema_version, frame_type,
                        payload, reads_json, rssi, snr, hop_src, ttl, published)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                       ON CONFLICT(origin_id,device_uid,boot_id,ts,seq) DO NOTHING""",
                    (
                        parsed['origin_id'], parsed.get('device_uid',''),parsed.get('boot_id',0),parsed.get('catalog_tag',''),
                        parsed.get('ts', 0),
                        parsed['seq'],
                        time.time(),
                        parsed['schema_version'],
                        parsed['frame_type'],
                        bytes(parsed.get('payload', b'')),
                        reads_json,
                        rssi,
                        snr,
                        parsed['hop_src'],
                        parsed['ttl'],
                    ),
                )
                if not inserted.rowcount:
                    existing = self._lora_sample(key)
                    if existing is None:
                        return None
                    if parsed.get('identity_verified') and not self._sample_matches(key, digest, existing, None, parsed):
                        return None
                    return False
                if parsed.get('identity_verified'):
                    node_locations.store_sqlite(self.conn, parsed['origin_id'], parsed['device_uid'], parsed['catalog_tag'],
                        parsed['boot_id'], parsed['seq'], parsed.get('ts', 0), parsed.get('reads'), parsed.get('st'), time.time())
            self._enforce_cap(parsed['origin_id'], parsed.get('ts'))
            return True
        except sqlite3.IntegrityError:
            if not storing_sample:
                raise
            # Si falla otra restricción, no se puede confirmar la custodia al nodo.
            LOG.error('event=buffer.store_failed origin=%s reason=integrity retry=true', key[0])
            return None

    # ----- Catálogo de nodos (v2.1, frame-format.md §13) -----

    def pending_catalog_recovery(self, deployment_id):
        return self.conn.execute('''SELECT operation_id,certificate_fingerprint,host,port
            FROM mqtt_catalog_recoveries WHERE deployment_id=? AND state='pending' ''', (deployment_id,)).fetchone()

    def consume_catalog_recovery(self, operation_id, deployment_id, fingerprint, host, port):
        with transaction(self.conn):
            claimed = self.conn.execute('''UPDATE mqtt_catalog_recoveries SET state='consumed'
                WHERE operation_id=? AND deployment_id=? AND certificate_fingerprint=? AND host=? AND port=?
                AND state='pending' ''', (operation_id, deployment_id, fingerprint, host, port)).rowcount
            if not claimed:
                return False
            self.conn.execute('''UPDATE identity_catalogs AS c SET published=0 WHERE c.published=1 AND EXISTS (
                SELECT 1 FROM buffer AS b WHERE b.published=0
                AND b.origin_id=c.origin AND b.device_uid=c.uid AND b.catalog_tag=c.tag)''')
            self.conn.execute("UPDATE mqtt_inplace_catalog_recoveries SET state='armed' WHERE state='pending'")
        return True

    def catalog_registration_state(self, origin_id: int, uid: Optional[str], boot: Optional[int], tag: Optional[str]) -> str:
        current = self.catalog_get(origin_id) or {}
        current_boot = current.get('boot_id')
        if current.get('device_uid') != uid or type(boot) is not int or type(current_boot) is not int:
            return 'current'
        if boot < current_boot:
            return 'historical'
        if boot == current_boot and tag != current.get('catalog_tag'):
            return 'conflicting'
        return 'current'

    @_buffer_write
    def catalog_upsert(self, origin_id: int, catalog: dict) -> bool:
        """Conserva el catálogo validado y marca si corresponde al registro vigente."""
        uid, tag = catalog.get('device_uid'), catalog.get('catalog_tag')
        if identity.inactive_device(self.conn, uid) or identity.pending_activation(self.conn, origin_id):
            return False
        binding = self.conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (origin_id,)).fetchone()
        if binding and uid and uid != binding[0]:
            identity.incident(self.conn, 'catalog_mismatch', origin_id,
                              'La configuración pertenece a otro equipo. Lee la configuración del Atom instalado por USB.')
            return False
        if binding and binding[1]:
            return False
        state = self.catalog_registration_state(origin_id, uid, catalog.get('boot_id'), tag)
        if state == 'conflicting':
            return False
        serialized = json.dumps(catalog)
        if state == 'current':
            self.conn.execute(
                """INSERT INTO node_catalog
                   (origin_id, fw_version, node_name, catalog_json, t_updated, published)
                   VALUES (?, ?, ?, ?, ?, 0)
                   ON CONFLICT(origin_id) DO UPDATE SET
                     fw_version   = excluded.fw_version,
                     node_name    = excluded.node_name,
                     catalog_json = excluded.catalog_json,
                     t_updated    = excluded.t_updated,
                     published    = 0""",
                (origin_id, catalog.get('fw_version'), catalog.get('node_name'), serialized, time.time()),
            )
        if uid and tag:
            self.conn.execute("INSERT OR IGNORE INTO identity_catalogs(uid,tag,origin,catalog_json) VALUES(?,?,?,?)",
                              (uid, tag, origin_id, serialized))
            if state == 'current':
                self.conn.execute("UPDATE identity_incidents SET active=0 WHERE origin=? AND kind IN ('unverified','catalog_missing','catalog_mismatch','catalog_conflict')", (origin_id,))
            if catalog.get('location') and not identity.blocked(self.conn, origin_id):
                pending = self.conn.execute("SELECT payload_json,received FROM identity_quarantine WHERE origin=? AND uid=? AND reason='catalog_missing'",
                                            (origin_id, catalog['device_uid'])).fetchall()
                for raw, received in pending:
                    sample = json.loads(raw)
                    if sample.get('catalog_tag') == catalog['catalog_tag']:
                        node_locations.store_sqlite(self.conn, origin_id, catalog['device_uid'], catalog['catalog_tag'],
                            sample.get('boot_id'), sample.get('seq'), sample.get('ts'), sample.get('reads', sample.get('v')),
                            sample.get('st'), received)
        return state == 'current'

    def catalog_get(self, origin_id: int) -> Optional[dict]:
        """Catálogo conocido de un nodo, o None si nunca se registró."""
        row = self.conn.execute(
            "SELECT catalog_json FROM node_catalog WHERE origin_id=?",
            (origin_id,),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def _enforce_cap(self, origin=None, timestamp=None, *, published_only=False) -> None:
        """Retira primero las muestras con acuse, por antigüedad dentro de cada grupo."""
        count, pending = buffer_totals(self.conn)
        # Cada captura añade una fila y un acuse no añade ninguna. Si hay más,
        # otra conexión ha incorporado muestras desde una copia.
        if self._capacity_hours is not None:
            expected = self._known_count if published_only else self._known_count + 1
            if count > expected:
                self.adjust_capacity(self._capacity_hours)
            elif origin is not None:
                self._observe_capture_rate(origin, timestamp, count)
        self._known_count = count
        if count <= self.max_entries:
            return
        to_drop = count - self.max_entries
        confirmed = count - pending
        # Un límite reducido o una restauración pueden dejar más pendientes
        # que plazas. Solo una nueva captura puede desplazar otra pendiente.
        lost = int(not published_only and to_drop > confirmed)
        to_drop = min(to_drop, confirmed + lost)
        if not to_drop:
            return
        with transaction(self.conn):
            if lost:
                self.conn.execute('UPDATE buffer_runtime SET dropped=dropped+?,last_drop=? WHERE id=1',
                                  (lost, time.time()))
                now = time.monotonic()
                if self._last_drop_warning is None or now - self._last_drop_warning >= 60:
                    total = self.conn.execute('SELECT dropped FROM buffer_runtime WHERE id=1').fetchone()[0]
                    LOG.warning('event=buffer.samples_dropped reason=capacity dropped_total=%d retry=false', total)
                    self._last_drop_warning = now
            eligible = 'WHERE published=1' if published_only else ''
            removed = self.conn.execute(
                f"""DELETE FROM buffer WHERE rowid IN (
                       SELECT rowid FROM buffer {eligible} ORDER BY published DESC, t_recv, rowid LIMIT ?
                   )""",
                (to_drop,),
            ).rowcount
            self._prune_sample_conflicts()
        self._known_count = count - removed

    def count(self) -> int:
        return buffer_totals(self.conn)[0]

    def pending_publish(self) -> int:
        return buffer_totals(self.conn)[1]

    # ----- Drenado a cloud (telemetría) -----

    def fetch_pending(self, limit: int = 100, verified_only: bool = False, *, ready_for_mqtt: bool = False) -> list[dict]:
        """Devuelve hasta `limit` muestras sin publicar, en orden de llegada
        (t_recv ascendente). Cada muestra trae lo necesario para armar el
        sample del batch-format: origin_id, ts, seq y la lista de valores
        `v` (de reads_json). El drenado las publica y luego marca con
        mark_published; nada se borra aquí."""
        rows = self.conn.execute(
            """SELECT origin_id, ts, seq, reads_json, device_uid, boot_id, catalog_tag,
                   CASE WHEN ?=1 THEN COALESCE((SELECT MAX(rowid) FROM mqtt_inplace_catalog_recoveries AS recovery
                       WHERE recovery.origin=buffer.origin_id AND recovery.uid=buffer.device_uid
                       AND recovery.tag=buffer.catalog_tag),0) END
               FROM buffer WHERE published=0 AND (?=0 OR device_uid<>'')
               AND (?=0 OR NOT EXISTS (SELECT 1 FROM mqtt_inplace_catalog_recoveries AS recovery
                   WHERE recovery.origin=buffer.origin_id AND recovery.uid=buffer.device_uid
                   AND recovery.tag=buffer.catalog_tag AND recovery.state<>'consumed'))
               ORDER BY t_recv ASC LIMIT ?""",
            (int(ready_for_mqtt), int(verified_only), int(ready_for_mqtt), limit),
        ).fetchall()
        out = []
        for origin_id, ts, seq, reads_json, device_uid, boot_id, catalog_tag, generation in rows:
            data = json.loads(reads_json) if reads_json else []
            # v3.2: objeto {"v", "st"} cuando hay estados; lista plana si no.
            if isinstance(data, dict):
                v, st = data.get("v", []), data.get("st")
            else:
                v, st = data, None
            entry = {
                "origin_id": origin_id,
                "device_uid":device_uid,"boot_id":boot_id,"catalog_tag":catalog_tag,
                "ts": ts,
                "seq": seq,
                "v": v,
            }
            if generation is not None:
                entry['mqtt_recovery_generation'] = generation
            if isinstance(data,dict) and data.get("path"):
                entry["path"] = data["path"]
                entry["path_at"] = data.get("path_at")
            if st:
                entry["st"] = st
            out.append(entry)
        return out

    def mark_published(self, keys: list[tuple]) -> int:
        """Marca published=1 las muestras cuya (origin_id, ts, seq) está en
        `keys`. Se llama SOLO tras el PUBACK del broker: hasta entonces la
        muestra sigue pendiente y sobrevive a un corte o a un reinicio del
        servicio (entrega al menos una vez; el consumidor cloud deduplica)."""
        if not keys:
            return 0
        with transaction(self.conn):
            published = 0
            for values in keys:
                if len(values) in (5, 6):
                    generation = values[5] if len(values) == 6 else None
                    published += self.conn.execute('''UPDATE buffer SET published=1
                        WHERE origin_id=? AND ts=? AND seq=? AND device_uid=? AND boot_id=?
                        AND NOT EXISTS (SELECT 1 FROM mqtt_inplace_catalog_recoveries AS recovery
                            WHERE recovery.origin=buffer.origin_id AND recovery.uid=buffer.device_uid
                            AND recovery.tag=buffer.catalog_tag AND recovery.state<>'consumed')
                        AND (? IS NULL OR ?=COALESCE((SELECT MAX(rowid) FROM mqtt_inplace_catalog_recoveries AS recovery
                            WHERE recovery.origin=buffer.origin_id AND recovery.uid=buffer.device_uid
                            AND recovery.tag=buffer.catalog_tag),0))''', (*values[:5], generation, generation)).rowcount
                else:
                    published += self.conn.execute('''UPDATE buffer SET published=1
                        WHERE origin_id=? AND ts=? AND seq=? AND device_uid='' AND boot_id=0''', values).rowcount
        # El recuento de la cola puede leer muchas páginas. El acuse ya es duradero.
        if published:
            self._enforce_cap(published_only=True)
        return published

    # ----- Drenado a cloud (catálogos) -----

    def mark_historical_catalog_published(self, origin, uid, tag, generation):
        with transaction(self.conn):
            matched = self.conn.execute('''UPDATE identity_catalogs SET published=1
                WHERE origin=? AND uid=? AND tag=? AND ?=COALESCE((SELECT MAX(rowid)
                    FROM mqtt_inplace_catalog_recoveries AS recovery WHERE recovery.origin=identity_catalogs.origin
                    AND recovery.uid=identity_catalogs.uid AND recovery.tag=identity_catalogs.tag),0)''',
                                        (origin, uid, tag, generation)).rowcount
            if not matched:
                return
            self.conn.execute('''UPDATE mqtt_inplace_catalog_recoveries SET state='consumed'
                WHERE origin=? AND uid=? AND tag=? AND state='armed' ''', (origin, uid, tag))

    def fetch_pending_catalogs(self) -> list[dict]:
        """Catálogos sin republicar al cloud (published=0). Cada uno con su
        origin_id y el catálogo decodificado (fw_version, node_name, reads,
        writes), para armar el mensaje register retenido de batch-format.md
        §10.2."""
        rows = self.conn.execute(
            """SELECT origin_id, catalog_json FROM node_catalog
               WHERE published=0 ORDER BY t_updated ASC"""
        ).fetchall()
        return [
            {"origin_id": origin_id, "catalog": json.loads(catalog_json)}
            for origin_id, catalog_json in rows
        ]

    @_buffer_write
    def mark_catalog_published(self, origin_id: int) -> None:
        """Marca published=1 el catálogo de un nodo, tras el PUBACK del
        mensaje register. Un re-registro posterior (reboot del nodo, cambio
        de config) vuelve a poner published=0 en catalog_upsert y se
        republica."""
        self.conn.execute(
            "UPDATE node_catalog SET published=1 WHERE origin_id=?",
            (origin_id,),
        )

    # ----- Estado de red por nodo (visor web) -----

    @_buffer_write
    def status_update(self, origin: int, frame_type: str,
                      rssi: Optional[float] = None,
                      snr: Optional[float] = None,
                      parent_id: Optional[int] = None,
                      hop_count: Optional[int] = None,
                      hop_src: Optional[int] = None, *,
                      relayed_origin: Optional[int] = None) -> None:
        """Upsert del estado de un nodo al oír una trama. Los campos None
        no pisan el valor anterior (COALESCE): una trama sin info de
        topología conserva el padre conocido, y una relayada conserva el
        RSSI del último contacto directo."""
        now = time.time()
        # Las tramas reenviadas actualizan la actividad del origen, pero no la hora de su señal.
        direct = rssi is not None or snr is not None
        rows = [(origin, now, frame_type, rssi, snr, parent_id, hop_count, hop_src, now if direct else None)]
        if relayed_origin is not None:
            rows.append((relayed_origin, now, frame_type, None, None, None, None, None, None))
        self.conn.executemany(
            """INSERT INTO node_status
                   (origin, last_seen, last_frame_type, rssi, snr,
                    parent_id, hop_count, last_hop_src, signal_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(origin) DO UPDATE SET
                   last_seen       = excluded.last_seen,
                   last_frame_type = excluded.last_frame_type,
                   rssi            = CASE WHEN excluded.signal_at IS NULL THEN rssi ELSE excluded.rssi END,
                   snr             = CASE WHEN excluded.signal_at IS NULL THEN snr ELSE excluded.snr END,
                   signal_at       = COALESCE(excluded.signal_at, signal_at),
                   parent_id       = COALESCE(excluded.parent_id, parent_id),
                   hop_count       = COALESCE(excluded.hop_count, hop_count),
                   last_hop_src    = COALESCE(excluded.last_hop_src, last_hop_src)""",
            rows)
        if parent_id is not None:
            self.conn.execute("UPDATE node_status SET parent_updated=? WHERE origin=?", (time.time(),origin))

    @_buffer_write
    def status_heartbeat(self, lora_link: bool, mqtt_enabled: bool,
                         mqtt_connected: bool) -> None:
        """Refresca el latido de estado del servicio (fila id=1). El visor
        lo lee en solo lectura: su t_updated marca si el servicio sigue
        vivo, lora_link si el puerto del módulo de radio LoRa está abierto y mqtt_* el
        estado de la conexión al broker cloud."""
        self.conn.execute(
            """INSERT INTO gateway_status
                   (id, t_updated, lora_link, mqtt_enabled, mqtt_connected)
               VALUES (1, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   t_updated      = excluded.t_updated,
                   lora_link      = excluded.lora_link,
                   mqtt_enabled   = excluded.mqtt_enabled,
                   mqtt_connected = excluded.mqtt_connected""",
            (time.time(), int(lora_link), int(mqtt_enabled),
             int(mqtt_connected)))

    # ----- Duty cycle por transmisor (v3.1) -----

    @_buffer_write
    def airtime_report(self, origin: int, tx_ms: int) -> None:
        """Guarda un valor del contador de aire de un transmisor y poda lo
        más viejo que 25 h (la ventana normativa es 1 h; el margen permite
        ventanas de análisis de un día)."""
        now = time.time()
        self.conn.execute(
            "INSERT INTO node_airtime (origin, t_recv, tx_ms) VALUES (?, ?, ?)",
            (origin, now, tx_ms))
        self.conn.execute(
            "DELETE FROM node_airtime WHERE t_recv < ?", (now - 25 * 3600,))

    @property
    def inbox(self):
        if self._inbox is None:
            try:
                from durable_queue import Inbox
            except ModuleNotFoundError as error:
                if error.name != 'durable_queue':
                    raise
                # En el árbol de fuentes el módulo se comparte con el Servidor.
                import sys
                root = str(Path(__file__).resolve().parents[2])
                if root not in sys.path:
                    sys.path.insert(0, root)
                from server.consumer.durable_queue import Inbox
            self._inbox = Inbox(self.db_path)
        return self._inbox

    def close(self) -> None:
        if self._inbox is not None:
            self._inbox.close()
        self.conn.close()
