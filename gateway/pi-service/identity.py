"""Asignaciones físicas persistentes y reserva de sesiones de transmisión."""
from sqlite_contention import rollback_owned, transaction
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock
import time
from typing import NamedTuple, Optional
import uuid

from gateway_radio_sessions import RadioSessionLedger, RadioSessionUnavailable

UID = re.compile(r'^[0-9a-f]{12}$')
TAG = re.compile(r'^[0-9a-f]{16}$')
OPERATION_ID = re.compile(r'^[0-9a-f]{32}$')
CONFIG_HASH = re.compile(r'^[0-9a-f]{64}$')
ZERO = '000000000000'
ADDRESS_CHANGE_TTL = 1800
CATALOG_FRAGMENT_BYTES = 160
CATALOG_MAX_FRAGMENTS = 13
CATALOG_MAX_BYTES = 2048
CATALOG_ROUND_TTL = 1800
CATALOG_FRAGMENT_HEX = re.compile(r'[0-9a-fA-F]+')
REPLACED_NODE_OPERATION_DETAIL = 'La identidad física del destino cambió o no está verificada.'
REPLACEMENT_RESOLUTION = 'usb_configuration_replacement'


class NodeReplacement(NamedTuple):
    operation_id: str
    deployment_id: str
    origin: int
    previous_uid: str
    uid: str
    owner: str


class NodeReplacementPreparation(NamedTuple):
    config_hash: str
    previous_revision: int
    revision_uid: Optional[str]
    node_type: str
    revision_operation_id: Optional[str]
    revision_configuration_hash: Optional[str]
    candidate_catalog: Optional[str]


class ReplacementCatalog(NamedTuple):
    operation_id: str
    deployment_id: str
    origin: int
    previous_uid: str
    uid: str
    candidate_boot: int
    candidate_tag: str
    candidate_catalog: str


def valid_uid(value):
    return isinstance(value, str) and UID.fullmatch(value) is not None and value != ZERO


def host_uid(conn):
    row = conn.execute("SELECT value FROM identity_meta WHERE key='host_uid'").fetchone()
    for path in ('/proc/device-tree/serial-number', '/sys/class/dmi/id/product_uuid', '/etc/machine-id'):
        try:
            value = Path(path).read_text().strip().strip('\x00')
            if value:
                return hashlib.sha256(value.encode()).hexdigest()[:12]
        except OSError:
            pass
    if row:
        return row[0]
    value = uuid.uuid4().hex[:12]
    with transaction(conn):
        conn.execute("INSERT INTO identity_meta VALUES ('host_uid',?)", (value,))
    return value


def init(conn):
    columns = {row[1] for row in conn.execute('PRAGMA table_info(identity_catalog_fragments)')}
    if columns and 'origin' not in columns:
        # El ámbito de las rondas anteriores no se puede reconstruir.
        conn.execute('ALTER TABLE identity_catalog_fragments RENAME TO identity_catalog_fragments_unscoped')
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS identity_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS identity_bindings(
            origin INTEGER PRIMARY KEY,uid TEXT NOT NULL,boot INTEGER NOT NULL,
            first_seen REAL NOT NULL,last_seen REAL NOT NULL,conflict INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS identity_bindings_uid ON identity_bindings(uid);
        CREATE TABLE IF NOT EXISTS identity_node_activations(
            id INTEGER PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE, deployment_id TEXT NOT NULL,
            origin INTEGER NOT NULL CHECK(origin BETWEEN 1 AND 254), uid TEXT NOT NULL,
            active INTEGER NOT NULL CHECK(active IN (0,1)), changed_at INTEGER,
            CHECK(changed_at IS NULL OR changed_at > 0));
        CREATE UNIQUE INDEX IF NOT EXISTS identity_activation_pending_origin
            ON identity_node_activations(origin) WHERE changed_at IS NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS identity_activation_pending_uid
            ON identity_node_activations(uid) WHERE changed_at IS NULL;
        CREATE INDEX IF NOT EXISTS identity_activation_device ON identity_node_activations(uid,id);
        CREATE TABLE IF NOT EXISTS identity_sightings(
            origin INTEGER NOT NULL,uid TEXT NOT NULL,boot INTEGER NOT NULL,
            first_seen REAL NOT NULL,last_seen REAL NOT NULL,PRIMARY KEY(origin,uid));
        CREATE TABLE IF NOT EXISTS identity_incidents(
            id INTEGER PRIMARY KEY,kind TEXT NOT NULL,origin INTEGER NOT NULL,
            detail TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,UNIQUE(kind,origin));
        CREATE TABLE IF NOT EXISTS identity_quarantine(
            id INTEGER PRIMARY KEY,origin INTEGER,uid TEXT,reason TEXT NOT NULL,
            payload_json TEXT NOT NULL,received REAL NOT NULL,fingerprint TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS identity_catalogs(
            uid TEXT NOT NULL,tag TEXT NOT NULL,origin INTEGER NOT NULL,
            catalog_json TEXT NOT NULL,published INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(uid,tag));
        CREATE TABLE IF NOT EXISTS identity_catalog_fragments(
            origin INTEGER NOT NULL,uid TEXT NOT NULL,boot INTEGER NOT NULL,tag TEXT NOT NULL,
            idx INTEGER NOT NULL,total INTEGER NOT NULL,data BLOB NOT NULL,received REAL NOT NULL,
            PRIMARY KEY(origin,uid,boot,tag,idx));
        CREATE INDEX IF NOT EXISTS identity_catalog_fragments_received ON identity_catalog_fragments(received);
        CREATE TABLE IF NOT EXISTS identity_resolutions(
            id INTEGER PRIMARY KEY,origin INTEGER NOT NULL,uid TEXT NOT NULL,
            reason TEXT NOT NULL,created REAL NOT NULL,replaced_uid TEXT);
        CREATE INDEX IF NOT EXISTS identity_resolutions_origin_time
            ON identity_resolutions(origin,created);
        CREATE TABLE IF NOT EXISTS identity_address_assignments(
            operation_id TEXT PRIMARY KEY,uid TEXT NOT NULL,previous_origin INTEGER NOT NULL,
            origin INTEGER NOT NULL,previous_boot INTEGER NOT NULL,expires REAL NOT NULL,
            config_hash TEXT NOT NULL,supernode INTEGER NOT NULL,state TEXT NOT NULL,
            candidate_boot INTEGER,candidate_tag TEXT,catalog_json TEXT,previous_catalog_pending TEXT,
            usb_confirmed INTEGER NOT NULL DEFAULT 0,mqtt_pending INTEGER NOT NULL DEFAULT 0,
            published INTEGER NOT NULL DEFAULT 0);
        CREATE UNIQUE INDEX IF NOT EXISTS identity_address_assignments_pending_uid
            ON identity_address_assignments(uid) WHERE state='prepared';
        CREATE UNIQUE INDEX IF NOT EXISTS identity_address_assignments_pending_origin
            ON identity_address_assignments(origin) WHERE state='prepared';
        CREATE INDEX IF NOT EXISTS identity_address_assignments_retired
            ON identity_address_assignments(previous_origin,uid,previous_boot) WHERE state='confirmed';
    ''')
    if 'replaced_uid' not in {row[1] for row in conn.execute('PRAGMA table_info(identity_resolutions)')}:
        conn.execute('ALTER TABLE identity_resolutions ADD COLUMN replaced_uid TEXT')
    conn.execute('''CREATE INDEX IF NOT EXISTS identity_resolutions_retired
        ON identity_resolutions(origin,replaced_uid,id) WHERE replaced_uid IS NOT NULL''')
    _ensure_node_replacements(conn)


def incident(conn, kind, origin, detail):
    now = time.time()
    conn.execute('''INSERT INTO identity_incidents(kind,origin,detail,created,updated)
        VALUES(?,?,?,?,?) ON CONFLICT(kind,origin) DO UPDATE SET
        detail=excluded.detail,updated=excluded.updated,active=1''',
        (kind,origin,detail,now,now))


def quarantine(conn, parsed, reason):
    fields = ('origin_id','origin','device_uid','boot_id','catalog_tag','seq','ts',
              'frame_type','network_id','hop_src','hop_dst','dest_id','destination_uid',
              'transmitter_uid','transmitter_boot','transmitter_counter','v','values','reads','st',
              'frag_idx','frag_total','catalog_error','catalog_fragments','catalog_fragment_sha256')
    data = {k: parsed[k] for k in fields if k in parsed}
    for key, value in parsed.items():
        if isinstance(value, bytes):
            data[key + '_sha256'] = hashlib.sha256(value).hexdigest()
    serialized=json.dumps(data,allow_nan=True,separators=(',',':'),sort_keys=True)
    fingerprint=hashlib.sha256((reason+serialized).encode()).hexdigest()
    with transaction(conn):
        conn.execute('INSERT OR IGNORE INTO identity_quarantine(origin,uid,reason,payload_json,received,fingerprint) VALUES(?,?,?,?,?,?)',
                     (parsed.get('origin_id',parsed.get('origin')),parsed.get('device_uid'),reason,
                      serialized,time.time(),fingerprint))


def retired_capture(conn, origin, uid, boot):
    return conn.execute('''SELECT 1 FROM identity_address_assignments WHERE uid=? AND previous_origin=?
                       AND previous_boot>=? AND state='confirmed' LIMIT 1''', (uid, origin, boot)).fetchone() is not None


def retired_hardware(conn, origin, uid):
    return conn.execute('''SELECT 1 FROM identity_resolutions removed
        WHERE removed.origin=? AND removed.replaced_uid=? AND NOT EXISTS (
            SELECT 1 FROM identity_resolutions restored
            WHERE restored.origin=removed.origin AND restored.uid=removed.replaced_uid AND restored.id>removed.id)
        LIMIT 1''', (origin, uid)).fetchone() is not None


def pending_activation(conn, origin):
    return conn.execute('''SELECT operation_id,uid,active FROM identity_node_activations
        WHERE origin=? AND changed_at IS NULL''', (origin,)).fetchone()


def inactive_device(conn, uid):
    # Una respuesta interrumpida no autoriza a recibir ni a reasignar el equipo.
    row = conn.execute('''SELECT active,changed_at FROM identity_node_activations
        WHERE uid=? ORDER BY id DESC LIMIT 1''', (uid,)).fetchone()
    return row is not None and (not row[0] or row[1] is None)


ACTIVE_CONFIGURATION_STATES = {
    'config_push': ('pending', 'sending', 'committing'),
    'config_read': ('pending', 'asking', 'reading', 'receiving'),
}


def active_configuration_id(conn, origin, table):
    """Se consulta dentro de la reserva de escritura para evitar dos órdenes sobre el mismo nodo."""
    states = ACTIVE_CONFIGURATION_STATES[table]
    placeholders = ','.join('?' for _ in states)
    row = conn.execute(f'''SELECT id FROM {table} WHERE origin=? AND state IN ({placeholders})
                           ORDER BY id DESC LIMIT 1''', (origin, *states)).fetchone()
    return row[0] if row else None


def reserve_activation(conn, deployment, origin, uid, active, operation):
    previous = conn.execute('''SELECT deployment_id,origin,uid,active,changed_at
        FROM identity_node_activations WHERE operation_id=?''', (operation,)).fetchone()
    if previous:
        if previous[:4] != (deployment, origin, uid, int(active)):
            raise ValueError('node_activation_conflict')
        return previous[4]
    binding = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    if (blocked(conn, 255) or pending_activation(conn, origin)
            or conn.execute('SELECT 1 FROM identity_node_activations WHERE uid=? AND changed_at IS NULL', (uid,)).fetchone()
            or conn.execute('SELECT 1 FROM identity_bindings WHERE uid=? AND origin<>?', (uid, origin)).fetchone()
            or _overlapping_address_change(conn, origin, uid, uid)
            or _node_replacements(conn, 'origin=? OR previous_uid=? OR uid=?', (origin, uid, uid))
            or replacement_catalog_pending(conn, origin, uid=uid)
            or node_replacement_resume_pending(conn, origin)):
        raise ValueError('node_activation_conflict')
    if active:
        retired = conn.execute('''SELECT deployment_id,origin,active FROM identity_node_activations
            WHERE uid=? ORDER BY id DESC LIMIT 1''', (uid,)).fetchone()
        if binding or retired != (deployment, origin, 0):
            raise ValueError('node_activation_conflict')
    elif binding != (uid, 0) or any(
        active_configuration_id(conn, origin, table) is not None for table in ACTIVE_CONFIGURATION_STATES
    ):
        raise ValueError('node_activation_conflict')
    conn.execute('''INSERT INTO identity_node_activations(operation_id,deployment_id,origin,uid,active)
        VALUES(?,?,?,?,?)''', (operation, deployment, origin, uid, active))
    return None


def confirm_activation(conn, origin, uid, active, operation, changed_at):
    if pending_activation(conn, origin) != (operation, uid, int(active)):
        raise ValueError('node_activation_conflict')
    now = time.time()
    if active:
        # La reserva solo se verifica cuando llega un anuncio físico nuevo.
        if conn.execute('SELECT 1 FROM identity_bindings WHERE origin=? OR uid=?', (origin, uid)).fetchone():
            raise ValueError('node_activation_conflict')
        conn.execute('INSERT INTO identity_bindings(origin,uid,boot,first_seen,last_seen) VALUES(?,?,0,?,?)',
                     (origin, uid, now, now))
    else:
        if not conn.execute('DELETE FROM identity_bindings WHERE origin=? AND uid=? AND conflict=0',
                            (origin, uid)).rowcount:
            raise ValueError('node_activation_conflict')
        _retire_node(conn, origin, uid)
    conn.execute('UPDATE identity_node_activations SET changed_at=? WHERE operation_id=?', (changed_at, operation))


def _retire_node(conn, origin, uid):
    _retire_replaced_node_operations(conn, origin, time.time())
    conn.execute("""UPDATE modbus_commands SET state='unconfirmed',detail=?
        WHERE origin=? AND state IN ('queued','sent','accepted')""", (REPLACED_NODE_OPERATION_DETAIL, origin))
    # El catálogo activo se libera. Las muestras y sus catálogos históricos
    # se entregan por UID aunque el número se asigne después a otro equipo.
    conn.execute('DELETE FROM node_catalog WHERE origin_id=?', (origin,))
    _clear_node_routes(conn, origin, uid)


def reconcile_activation(conn, deployment, change):
    required = {'operation_id', 'node_id', 'device_uid', 'active', 'changed_at'}
    if not isinstance(change, dict) or set(change) not in (required, required | {'previous_operation_id'}):
        raise ValueError('node_activation_invalid')
    origin, uid, operation = change['node_id'], change['device_uid'], change['operation_id']
    active, changed = change['active'], change['changed_at']
    previous = change.get('previous_operation_id')
    if (type(origin) is not int or not 1 <= origin <= 254 or not valid_uid(uid)
            or type(active) is not bool or type(changed) is not int or not 0 < changed < 2**63
            or 'previous_operation_id' in change and (not active or not isinstance(previous, str)
                or not OPERATION_ID.fullmatch(previous) or previous == operation)
            or not isinstance(operation, str) or not OPERATION_ID.fullmatch(operation)):
        raise ValueError('node_activation_invalid')
    latest = conn.execute('''SELECT operation_id,active,changed_at,origin FROM identity_node_activations
        WHERE deployment_id=? AND uid=? ORDER BY id DESC LIMIT 1''', (deployment, uid)).fetchone()
    existing = conn.execute('''SELECT deployment_id,origin,uid,active,changed_at FROM identity_node_activations
        WHERE operation_id=?''', (operation,)).fetchone()
    if existing and (existing[:4] != (deployment, origin, uid, int(active)) or existing[4] not in (None, changed)):
        raise ValueError('node_activation_conflict')
    if latest and latest[0] != operation:
        # Si las marcas coinciden, solo la referencia a la última baja local
        # confirmada demuestra que la reactivación se produjo después.
        linked = latest == (previous, 0, changed, origin)
        if active and (not latest[2] or existing or changed <= latest[2] and not linked):
            return
        if existing:
            raise ValueError('node_activation_conflict')
    if not existing:
        conn.execute('''INSERT INTO identity_node_activations(operation_id,deployment_id,origin,uid,active,changed_at)
            VALUES(?,?,?,?,?,?)''', (operation, deployment, origin, uid, active, changed))
    elif existing[4] is None:
        conn.execute('UPDATE identity_node_activations SET changed_at=? WHERE operation_id=?', (changed, operation))
    elif active:
        return
    # Se conserva cualquier otro titular del número. La reactivación exige
    # volver a observar el equipo antes de permitirle recibir órdenes.
    for (bound,) in conn.execute('SELECT origin FROM identity_bindings WHERE uid=? AND origin<255', (uid,)).fetchall():
        if active and bound == origin:
            conn.execute('UPDATE identity_bindings SET boot=0 WHERE origin=? AND uid=?', (bound, uid))
        else:
            conn.execute('DELETE FROM identity_bindings WHERE origin=? AND uid=?', (bound, uid))
        _retire_node(conn, bound, uid)


def observe(conn, origin, uid, boot):
    if type(origin) is not int or not 1 <= origin <= 255 or not valid_uid(uid) or type(boot) is not int or not 0 < boot <= 0xFFFFFFFF:
        return False
    if node_replacement_candidate(conn, uid) or inactive_device(conn, uid) or pending_activation(conn, origin):
        return False
    now = time.time()
    if retired_capture(conn, origin, uid, boot) or retired_hardware(conn, origin, uid):
        return False
    owner = conn.execute('SELECT origin FROM identity_bindings WHERE uid=? AND origin<>? LIMIT 1', (uid, origin)).fetchone()
    reservation = pending_address_change(conn, origin)
    if (not conn.execute('SELECT 1 FROM identity_bindings WHERE origin=?', (origin,)).fetchone() and
            conn.execute('''SELECT 1 FROM identity_address_assignments WHERE previous_origin=?
                      AND state='confirmed' AND published=0 LIMIT 1''', (origin,)).fetchone()):
        return False
    if (owner is not None and not conn.execute('SELECT 1 FROM identity_bindings WHERE origin=? AND uid<>?',
                                               (origin, uid)).fetchone()) or reservation is not None:
        return False
    conn.execute('''INSERT INTO identity_sightings VALUES(?,?,?,?,?)
        ON CONFLICT(origin,uid) DO UPDATE SET boot=max(boot,excluded.boot),last_seen=excluded.last_seen''',
        (origin,uid,boot,now,now))
    conn.execute('INSERT OR IGNORE INTO identity_bindings(origin,uid,boot,first_seen,last_seen) VALUES(?,?,?,?,?)',
                 (origin,uid,boot,now,now))
    row=conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?',(origin,)).fetchone()
    if row[0] != uid:
        conn.execute('UPDATE identity_bindings SET conflict=1 WHERE origin=?',(origin,))
        incident(conn,'gateway_conflict' if origin==255 else 'node_conflict',origin,
                 f'Identificador {origin}: equipos {row[0]} y {uid}. Las operaciones están bloqueadas.')
        return False
    conn.execute('UPDATE identity_bindings SET boot=max(boot,?),last_seen=? WHERE origin=?',(boot,now,origin))
    prior = pending_address_change(conn, origin, include_previous=True)
    if prior and prior[1] == uid and prior[2] == origin and boot > prior[3]:
        if prior[4] is not None and boot > prior[4]:
            conn.execute("UPDATE identity_address_assignments SET state='cancelled',mqtt_pending=supernode WHERE operation_id=?", (prior[0],))
        elif prior[4] is None or boot < prior[4]:
            # Abrir USB puede reiniciar el Atom con el perfil todavía activo.
            conn.execute('UPDATE identity_address_assignments SET previous_boot=? WHERE operation_id=?', (boot, prior[0]))
    return not row[1]


def blocking_reason(conn, origin, require_verified=True) -> tuple[str | None, str]:
    """Devuelve el código y el detalle de la misma comprobación de identidad."""
    try:
        if pending_activation(conn, origin):
            return 'replacement_pending', REPLACED_NODE_OPERATION_DETAIL
        root = conn.execute('SELECT conflict FROM identity_bindings WHERE origin=255').fetchone()
        if root and root[0]:
            return 'gateway_conflict', 'Hay dos gateways con la misma autoridad de red.'
        row = conn.execute('SELECT conflict,boot FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        if row and row[0]:
            return 'identity_conflict', 'El identificador está asignado a varios equipos. Resuelve el conflicto de identidad.'
        if (not row or not row[1]) and require_verified:
            return 'identity_unverified', 'La identidad física no está verificada. Actualiza e identifica el equipo por USB.'
    except sqlite3.OperationalError as error:
        if not str(error).startswith('no such table:'):
            raise
        if require_verified:
            return 'identity_unavailable', 'Actualiza el servicio del gateway para comprobar la identidad física.'
    return None, ''


def blocked(conn, origin, require_verified=True):
    return blocking_reason(conn, origin, require_verified)[1]


def check_assignment(conn, origin, uid, *, reserve=True):
    if type(origin) is not int or not 1 <= origin <= 254 or not valid_uid(uid):
        raise ValueError('No se pudo verificar el identificador físico del equipo.')
    root=blocked(conn,255)
    if root:
        raise ValueError(root)
    if inactive_device(conn, uid) or pending_activation(conn, origin) or node_replacement_cutover_intent(conn, origin) is not None:
        raise ValueError(REPLACED_NODE_OPERATION_DETAIL)
    known=conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?',(origin,)).fetchone()
    if known and (known[0] != uid or known[1]):
        raise ValueError('El identificador pertenece a otro equipo o tiene un conflicto pendiente.')
    if pending_address_change(conn, origin) is not None:
        raise ValueError('Hay un cambio de identificador en curso para este número.')
    if conn.execute('''SELECT 1 FROM identity_address_assignments WHERE previous_origin=?
        AND state='confirmed' AND published=0 LIMIT 1''', (origin,)).fetchone():
        raise ValueError('La VM aún está confirmando que el número quedó disponible.')
    historical=conn.execute('SELECT 1 FROM node_catalog WHERE origin_id=?',(origin,)).fetchone()
    if historical and not known:
        raise ValueError('La asignación del ID está incompleta. Vuelve a identificar el equipo antes de configurarlo.')
    if reserve:
        if conn.execute('SELECT 1 FROM identity_bindings WHERE uid=? AND origin<>?', (uid, origin)).fetchone():
            raise ValueError('Identifica por USB el equipo que va a cambiar de número.')
        now=time.time()
        conn.execute('INSERT OR IGNORE INTO identity_bindings(origin,uid,boot,first_seen,last_seen) VALUES(?,?,0,?,?)',
                     (origin,uid,now,now))


def pending_address_change(conn, origin, *, include_previous=False):
    criteria = '(origin=? OR previous_origin=?)' if include_previous else 'origin=?'
    args = (origin, origin) if include_previous else (origin,)
    try:
        return conn.execute(f'''SELECT operation_id,uid,previous_origin,previous_boot,candidate_boot,candidate_tag
            FROM identity_address_assignments WHERE {criteria} AND state='prepared' AND expires>?''',
            (*args, time.time())).fetchone()
    except sqlite3.OperationalError as error:
        if 'no such table' not in str(error): raise
        return None


def _ensure_node_replacements(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS identity_node_replacements(
        operation_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, origin INTEGER NOT NULL,
        previous_uid TEXT NOT NULL, uid TEXT NOT NULL, owner TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'reserved', config_hash TEXT, previous_revision INTEGER,
        revision_uid TEXT, node_type TEXT, candidate_boot INTEGER, candidate_tag TEXT, candidate_catalog TEXT,
        resolution_id INTEGER, catalog_receipt_digest TEXT, revision_operation_id TEXT,
        revision_configuration_hash TEXT)''')
    columns = {row[1] for row in conn.execute('PRAGMA table_info(identity_node_replacements)')}
    if 'resolution_id' not in columns:
        conn.execute('ALTER TABLE identity_node_replacements ADD COLUMN resolution_id INTEGER')
    if 'catalog_receipt_digest' not in columns:
        conn.execute('ALTER TABLE identity_node_replacements ADD COLUMN catalog_receipt_digest TEXT')
    if 'revision_operation_id' not in columns:
        conn.execute('ALTER TABLE identity_node_replacements ADD COLUMN revision_operation_id TEXT')
    if 'revision_configuration_hash' not in columns:
        conn.execute('ALTER TABLE identity_node_replacements ADD COLUMN revision_configuration_hash TEXT')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS identity_node_replacements_resolution
        ON identity_node_replacements(resolution_id) WHERE resolution_id IS NOT NULL''')
    conn.execute('''CREATE INDEX IF NOT EXISTS identity_node_replacements_catalog_pending
        ON identity_node_replacements(deployment_id,origin,resolution_id)
        WHERE state='applied' AND resolution_id IS NOT NULL AND catalog_receipt_digest IS NULL''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS identity_node_replacements_open_origin
        ON identity_node_replacements(origin) WHERE state='reserved' ''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS identity_node_replacements_open_uid
        ON identity_node_replacements(uid) WHERE state='reserved' ''')
    conn.execute('''CREATE TABLE IF NOT EXISTS identity_node_replacement_permits(
        operation_id TEXT PRIMARY KEY, boot INTEGER NOT NULL, authority BLOB NOT NULL,
        permit BLOB NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS identity_node_replacement_cutover_intents(
        origin INTEGER PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE, attempt_json TEXT NOT NULL)''')
    _restore_replacement_catalog_order(conn)


def _restore_replacement_catalog_order(conn):
    if not conn.execute("""SELECT 1 FROM identity_node_replacements
            WHERE state='applied' AND resolution_id IS NULL LIMIT 1""").fetchone():
        return
    # Una sola reserva por ficha obliga a que las filas aplicadas y las resoluciones
    # del mismo par se hayan creado en el mismo orden dentro de esta base.
    rows = conn.execute('''WITH applied AS (
        SELECT operation_id,deployment_id,origin,previous_uid,uid,candidate_boot,candidate_tag,candidate_catalog,
               resolution_id, row_number() OVER (physical_pair ORDER BY rowid) AS step,
               count(*) OVER physical_pair AS total
        FROM identity_node_replacements WHERE state='applied'
        WINDOW physical_pair AS (PARTITION BY origin,previous_uid,uid)
    ), confirmed AS (
        SELECT id,origin,replaced_uid,uid, row_number() OVER (physical_pair ORDER BY id) AS step,
               count(*) OVER physical_pair AS total
        FROM identity_resolutions WHERE reason=? AND replaced_uid IS NOT NULL
        WINDOW physical_pair AS (PARTITION BY origin,replaced_uid,uid)
    )
    SELECT a.operation_id,a.deployment_id,a.origin,a.previous_uid,a.uid,a.candidate_boot,a.candidate_tag,
           a.candidate_catalog,c.id FROM applied a JOIN confirmed c
           ON (c.origin,c.replaced_uid,c.uid,c.step,c.total)=(a.origin,a.previous_uid,a.uid,a.step,a.total)
    WHERE a.resolution_id IS NULL AND NOT EXISTS (
        SELECT 1 FROM identity_node_replacements linked WHERE linked.resolution_id=c.id)''',
        (REPLACEMENT_RESOLUTION,)).fetchall()
    ticket_tables = {row[0] for row in conn.execute("""SELECT name FROM sqlite_master WHERE type='table'
        AND name IN ('node_mqtt_replacement_commits','node_replacement_radio_signatures')""")}
    for *fields, resolution_id in rows:
        replacement = ReplacementCatalog(*fields)
        permit = node_replacement_permit(conn, replacement.operation_id)
        if (permit is None or permit[0] != replacement.candidate_boot
                or not _has_replacement_commit(conn, replacement.operation_id, ticket_tables)
                or replacement_catalog_payload(replacement) is None):
            continue
        conn.execute('UPDATE identity_node_replacements SET resolution_id=? WHERE operation_id=?',
                     (resolution_id, replacement.operation_id))


def _has_replacement_commit(conn, operation_id, tables):
    if 'node_mqtt_replacement_commits' in tables and conn.execute('''SELECT 1 FROM node_mqtt_replacement_commits
            WHERE operation_id=? AND substr(ticket,2,1)=x'02' ''', (operation_id,)).fetchone():
        return True
    return 'node_replacement_radio_signatures' in tables and conn.execute('''SELECT 1
        FROM node_replacement_radio_signatures WHERE operation_id=? AND kind='commit' AND relay_uid=''
        AND substr(ticket,2,1)=x'02' ''', (operation_id,)).fetchone() is not None


def register_catalog_fields(deployment_id, origin, catalog):
    payload = dict(schema_version='4.0', deployment_id=deployment_id, node_id=origin,
                   device_uid=catalog.get('device_uid'), catalog_tag=catalog.get('catalog_tag'),
                   name=catalog.get('node_name'), fw_version=catalog.get('fw_version'),
                   reads=catalog.get('reads', []), writes=catalog.get('writes', []), location=catalog.get('location'))
    boot = catalog.get('boot_id')
    if type(boot) is int and 0 < boot <= 0xFFFFFFFF:
        payload['boot_id'] = boot
    return payload


def replacement_catalog_payload(replacement):
    if (not isinstance(replacement.operation_id, str) or not OPERATION_ID.fullmatch(replacement.operation_id)
            or not all(valid_uid(value) for value in (replacement.deployment_id, replacement.previous_uid, replacement.uid))
            or replacement.previous_uid == replacement.uid):
        return None
    try:
        catalog = json.loads(replacement.candidate_catalog)
        if not isinstance(catalog, dict) or catalog_scope(catalog) != (
                replacement.origin, replacement.uid, replacement.candidate_boot, replacement.candidate_tag):
            return None
        payload = register_catalog_fields(replacement.deployment_id, replacement.origin, catalog)
        payload.update(operation_id=replacement.operation_id, replaces_uid=replacement.previous_uid,
                       identity_resolution=REPLACEMENT_RESOLUTION)
        return json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None


def pending_replacement_catalogs(conn, deployment_id):
    rows = conn.execute('''SELECT operation_id,deployment_id,origin,previous_uid,uid,candidate_boot,candidate_tag,
               candidate_catalog
        FROM identity_node_replacements n WHERE deployment_id=? AND state='applied'
        AND resolution_id IS NOT NULL AND catalog_receipt_digest IS NULL AND NOT EXISTS (
            SELECT 1 FROM identity_node_replacements earlier WHERE earlier.deployment_id=n.deployment_id
            AND earlier.origin=n.origin AND earlier.state='applied' AND earlier.resolution_id<n.resolution_id
            AND earlier.catalog_receipt_digest IS NULL)
        ORDER BY resolution_id''', (deployment_id,))
    return [ReplacementCatalog(*row) for row in rows]


def replacement_catalog_pending(conn, origin, previous_origin=None, uid=None, *, deployment_id=None):
    return conn.execute('''SELECT 1 FROM identity_node_replacements WHERE state='applied'
        AND resolution_id IS NOT NULL AND catalog_receipt_digest IS NULL
        AND (origin IN (?,?) OR uid=? OR previous_uid=?) AND (? IS NULL OR deployment_id=?) LIMIT 1''',
        (origin, previous_origin, uid, uid, deployment_id, deployment_id)).fetchone() is not None


def confirm_replacement_catalog(conn, deployment_id, operation_id, digest):
    for replacement in pending_replacement_catalogs(conn, deployment_id):
        if replacement.operation_id != operation_id:
            continue
        payload = replacement_catalog_payload(replacement)
        if payload is None or hashlib.sha256(payload.encode('utf-8')).hexdigest() != digest:
            return False
        return conn.execute('''UPDATE identity_node_replacements SET catalog_receipt_digest=?
            WHERE operation_id=? AND catalog_receipt_digest IS NULL''', (digest, operation_id)).rowcount == 1
    return False


def _node_replacements(conn, condition, parameters):
    try:
        return [NodeReplacement(*row) for row in conn.execute(
            '''SELECT operation_id,deployment_id,origin,previous_uid,uid,owner
                FROM identity_node_replacements WHERE state='reserved' AND (''' + condition + ')', parameters)]
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: identity_node_replacements':
            raise
        return []


def node_replacement(conn, operation_id):
    if not isinstance(operation_id, str) or not OPERATION_ID.fullmatch(operation_id):
        return None
    return next(iter(_node_replacements(conn, 'operation_id=?', (operation_id,))), None)


def applied_node_replacement(conn, operation_id):
    row = conn.execute('''SELECT operation_id,deployment_id,origin,previous_uid,uid,owner
        FROM identity_node_replacements WHERE operation_id=? AND state='applied' ''', (operation_id,)).fetchone()
    return NodeReplacement(*row) if row else None


def current_node_replacement(conn, replacement):
    return conn.execute('''SELECT 1 FROM identity_node_replacements WHERE operation_id=? AND state='applied'
        AND resolution_id=(SELECT MAX(id) FROM identity_resolutions WHERE origin=? AND replaced_uid IS NOT NULL)''',
        (replacement.operation_id, replacement.origin)).fetchone() is not None


def node_replacement_resume_pending(conn, origin, previous_origin=None):
    try:
        return conn.execute('''SELECT 1 FROM node_replacement_radio_resumes
            WHERE origin IN (?,?) AND expires>? LIMIT 1''', (origin, previous_origin, time.time())).fetchone() is not None
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: node_replacement_radio_resumes':
            raise
        return False


def node_replacement_pending(conn, origin):
    return reserved_node_replacement(conn, origin) is not None


def reserved_node_replacement(conn, origin):
    return next(iter(_node_replacements(conn, 'origin=?', (origin,))), None)


def node_replacement_cutover_intent(conn, origin):
    try:
        return conn.execute('''SELECT operation_id,attempt_json
            FROM identity_node_replacement_cutover_intents WHERE origin=?''', (origin,)).fetchone()
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: identity_node_replacement_cutover_intents':
            raise
        return None


def record_node_replacement_cutover(conn, replacement, attempt_json):
    if not conn.in_transaction or node_replacement(conn, replacement.operation_id) != replacement:
        raise ValueError('node_replacement_conflict')
    intent = node_replacement_cutover_intent(conn, replacement.origin)
    if intent is not None:
        if intent != (replacement.operation_id, attempt_json):
            raise ValueError('node_replacement_conflict')
        return
    _ensure_node_replacements(conn)
    conn.execute('''INSERT INTO identity_node_replacement_cutover_intents(origin,operation_id,attempt_json)
        VALUES(?,?,?)''', (replacement.origin, replacement.operation_id, attempt_json))


def finish_node_replacement_cutover(conn, replacement, attempt_json):
    if not conn.in_transaction or applied_node_replacement(conn, replacement.operation_id) != replacement:
        raise ValueError('node_replacement_conflict')
    deleted = conn.execute('''DELETE FROM identity_node_replacement_cutover_intents
        WHERE origin=? AND operation_id=? AND attempt_json=?''',
        (replacement.origin, replacement.operation_id, attempt_json))
    if deleted.rowcount != 1:
        raise ValueError('node_replacement_conflict')


def cancel_node_replacement(conn, replacement):
    if (not conn.in_transaction or node_replacement(conn, replacement.operation_id) != replacement
            or node_replacement_cutover_intent(conn, replacement.origin) is not None):
        raise ValueError('node_replacement_conflict')
    conn.execute("UPDATE identity_node_replacements SET state='cancelled' WHERE operation_id=?",
                 (replacement.operation_id,))


def node_replacement_permit(conn, operation_id):
    return conn.execute('''SELECT boot,authority,permit FROM identity_node_replacement_permits
        WHERE operation_id=?''', (operation_id,)).fetchone()


def store_node_replacement_permit(conn, replacement, boot, authority, permit):
    if not conn.in_transaction or node_replacement(conn, replacement.operation_id) != replacement:
        raise ValueError('node_replacement_conflict')
    existing = node_replacement_permit(conn, replacement.operation_id)
    if node_replacement_cutover_intent(conn, replacement.origin) is not None:
        if existing != (boot, authority, permit):
            raise ValueError('node_replacement_conflict')
        return
    if existing is not None and (boot < existing[0] or authority != existing[1]):
        raise ValueError('node_replacement_conflict')
    conn.execute('''INSERT INTO identity_node_replacement_permits(operation_id,boot,authority,permit) VALUES(?,?,?,?)
        ON CONFLICT(operation_id) DO UPDATE SET boot=excluded.boot,permit=excluded.permit''',
        (replacement.operation_id, boot, authority, permit))


def node_replacement_preparation(conn, operation_id):
    row = conn.execute('''SELECT config_hash,previous_revision,revision_uid,node_type,
        revision_operation_id,revision_configuration_hash,candidate_catalog
        FROM identity_node_replacements WHERE operation_id=? AND config_hash IS NOT NULL''', (operation_id,)).fetchone()
    return NodeReplacementPreparation(*row) if row else None


def prepare_node_replacement(conn, operation_id, config_hash, previous_revision, revision_uid, node_type, *,
                             revision_operation_id=None, revision_configuration_hash=None):
    if (not isinstance(config_hash, str) or not CONFIG_HASH.fullmatch(config_hash)
            or type(previous_revision) is not int or previous_revision < 0
            or node_type not in ('node', 'super_node')):
        raise ValueError('node_replacement_invalid')
    if previous_revision == 0:
        if (revision_uid, revision_operation_id, revision_configuration_hash) != (None, None, None):
            raise ValueError('node_replacement_invalid')
    elif (not valid_uid(revision_uid)
          or not isinstance(revision_operation_id, str) or not OPERATION_ID.fullmatch(revision_operation_id)
          or not isinstance(revision_configuration_hash, str) or not CONFIG_HASH.fullmatch(revision_configuration_hash)):
        raise ValueError('node_replacement_invalid')
    if not conn.in_transaction or node_replacement(conn, operation_id) is None:
        raise ValueError('node_replacement_conflict')
    preparation = node_replacement_preparation(conn, operation_id)
    values = config_hash, previous_revision, revision_uid, node_type, revision_operation_id, revision_configuration_hash
    if preparation is not None:
        if preparation[:-1] != values:
            raise ValueError('node_replacement_conflict')
        return
    conn.execute('''UPDATE identity_node_replacements SET config_hash=?,previous_revision=?,revision_uid=?,node_type=?,
        revision_operation_id=?,revision_configuration_hash=? WHERE operation_id=?''', (*values, operation_id))


def node_replacement_registration(conn, origin, uid):
    try:
        return conn.execute('''SELECT operation_id,uid,candidate_boot,candidate_tag
            FROM identity_node_replacements WHERE state='reserved' AND origin=? AND uid=?''', (origin, uid)).fetchone()
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: identity_node_replacements':
            raise
        return None


def _retire_replaced_node_operations(conn, origin, now):
    legacy = ''
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='firmware_campaign_jobs'").fetchone():
        legacy = ' AND NOT EXISTS (SELECT 1 FROM firmware_campaign_jobs j WHERE j.bcast_id={bcast_id})'
    definitions = (
        ('node_maintenance', 'origin', "state IN ('queued','sent','accepted')", 'failed', ''),
        ('node_probe', 'origin', "state IN ('pending','asking')", 'timeout', ', listo=0'),
        ('config_push', 'origin', "state IN ('pending','sending','committing')", 'failed', ''),
        ('config_read', 'origin', "state IN ('pending','asking','reading','receiving')", 'failed', ''),
        ('net_migration_reparto', 'origin', "state NOT IN ('done','failed')", 'failed', ''),
        ('fw_bcast', 'target', "state NOT IN ('done','failed','cancelled')", 'cancelled', ', auto_install=0'),
        ('fw_bcast_install', 'origin', "state IN ('pending','installing')", 'failed', ''),
        ('fw_check', 'origin', "state IN ('pending','checking')", 'failed', ''),
    )
    for table, field, pending, terminal, extra in definitions:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        condition, arguments = f'{field}=?', (origin,)
        if table in ('config_push', 'config_read') and {'route_json', 'publisher'} <= columns:
            condition += ''' OR publisher=? OR EXISTS (SELECT 1 FROM json_each(
                CASE WHEN json_valid(route_json) THEN route_json ELSE '[]' END) WHERE value=?)'''
            arguments = (origin, origin, origin)
        if table in ('fw_bcast', 'fw_bcast_install', 'fw_check'):
            pending += legacy.format(bcast_id=f'{table}.{"id" if table == "fw_bcast" else "bcast_id"}')
        stamp = ', updated_ts=?' if 'updated_ts' in columns else ''
        params = (terminal, REPLACED_NODE_OPERATION_DETAIL, now) if stamp else (terminal, REPLACED_NODE_OPERATION_DETAIL)
        conn.execute(f'''UPDATE {table} SET state=?,detail=?{stamp}{extra}
            WHERE ({condition}) AND ({pending})''', (*params, *arguments))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fw_bcast_map'").fetchone():
        conn.execute('DELETE FROM fw_bcast_map WHERE node_id=?' + legacy.format(bcast_id='fw_bcast_map.bcast_id'),
                     (origin,))


def set_verified_replacement_catalog(conn, replacement, catalog):
    if not conn.in_transaction or node_replacement(conn, replacement.operation_id) != replacement:
        raise ValueError('node_replacement_conflict')
    scope = catalog_scope(catalog)
    permit = node_replacement_permit(conn, replacement.operation_id)
    if scope is None or permit is None or scope[:3] != (replacement.origin, replacement.uid, permit[0]):
        raise ValueError('node_replacement_conflict')
    conn.execute('''UPDATE identity_node_replacements SET candidate_boot=?,candidate_tag=?,candidate_catalog=?
        WHERE operation_id=?''', (scope[2], scope[3], json.dumps(catalog), replacement.operation_id))


def activate_node_replacement(conn, replacement, reason):
    if not conn.in_transaction or node_replacement(conn, replacement.operation_id) != replacement:
        raise ValueError('node_replacement_conflict')
    origin = replacement.origin
    intent = node_replacement_cutover_intent(conn, origin)
    if not intent or intent[0] != replacement.operation_id or not node_replacement_permit(conn, replacement.operation_id):
        raise ValueError('node_replacement_conflict')
    binding = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    if (binding != (replacement.previous_uid,) or blocked(conn, 255)
            or conn.execute('SELECT 1 FROM identity_bindings WHERE uid=?', (replacement.uid,)).fetchone()):
        raise ValueError('node_replacement_conflict')
    registration = node_replacement_registration(conn, origin, replacement.uid)
    preparation = node_replacement_preparation(conn, replacement.operation_id)
    if not registration or not preparation or not preparation.candidate_catalog:
        raise ValueError('node_replacement_conflict')
    catalog = json.loads(preparation.candidate_catalog)
    if catalog_scope(catalog) != (origin, replacement.uid, registration[2], registration[3]):
        raise ValueError('node_replacement_conflict')
    now = time.time()
    _retire_replaced_node_operations(conn, origin, now)
    conn.execute('UPDATE identity_bindings SET uid=?,boot=?,first_seen=?,last_seen=?,conflict=0 WHERE origin=?',
                 (replacement.uid, catalog['boot_id'], now, now, origin))
    conn.execute('''INSERT INTO identity_sightings VALUES(?,?,?,?,?)
        ON CONFLICT(origin,uid) DO UPDATE SET boot=excluded.boot,last_seen=excluded.last_seen''',
        (origin, replacement.uid, catalog['boot_id'], now, now))
    resolution = conn.execute('''INSERT INTO identity_resolutions(origin,uid,reason,created,replaced_uid)
        VALUES(?,?,?,?,?)''', (origin, replacement.uid, reason, now, replacement.previous_uid))
    conn.execute('''UPDATE identity_incidents SET active=0,updated=? WHERE origin=?
        AND kind IN ('node_conflict','unverified','catalog_missing','catalog_mismatch','catalog_conflict')''', (now, origin))
    serialized = json.dumps(catalog)
    conn.execute('''INSERT INTO node_catalog(origin_id,fw_version,node_name,catalog_json,t_updated,published)
        VALUES(?,?,?,?,?,0) ON CONFLICT(origin_id) DO UPDATE SET fw_version=excluded.fw_version,
        node_name=excluded.node_name,catalog_json=excluded.catalog_json,t_updated=excluded.t_updated,published=0''',
        (origin, catalog.get('fw_version'), catalog.get('node_name'), serialized, now))
    conn.execute('''INSERT OR IGNORE INTO identity_catalogs(uid,tag,origin,catalog_json)
        VALUES(?,?,?,?)''', (replacement.uid, catalog['catalog_tag'], origin, serialized))
    _clear_node_routes(conn, origin, replacement.previous_uid)
    conn.execute("""UPDATE identity_node_replacements SET state='applied',resolution_id=? WHERE operation_id=?""",
                 (resolution.lastrowid, replacement.operation_id))


def _clear_node_routes(conn, origin, uid):
    for table in ('node_status', 'nbiot_last', 'nbiot_captures', 'delivery_routes', 'lora_return_routes'):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            conn.execute(f'DELETE FROM {table} WHERE origin=?', (origin,))
    for table, field in (('delivery_routes', 'publisher'), ('lora_return_routes', 'hop')):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            conn.execute(f'''DELETE FROM {table} WHERE {field}=? OR EXISTS(
                SELECT 1 FROM json_each({table}.path_json) WHERE value=?)''', (origin, origin))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='firmware_network_routes'").fetchone():
        conn.execute('''DELETE FROM firmware_network_routes WHERE device_uid=? OR EXISTS(
            SELECT 1 FROM json_each(firmware_network_routes.path_json) WHERE value=?)''', (uid, origin))


def node_replacement_candidate(conn, uid):
    return bool(_node_replacements(conn, 'uid=?', (uid,)))


def _overlapping_address_change(conn, origin, previous_uid, uid):
    try:
        return conn.execute('''SELECT 1 FROM identity_address_assignments
            WHERE (origin=? OR previous_origin=? OR uid IN (?,?))
            AND ((state='prepared' AND expires>?) OR (state='confirmed' AND published=0))
            LIMIT 1''', (origin, origin, previous_uid, uid, time.time())).fetchone() is not None
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: identity_address_assignments':
            raise
        return False


def reserve_node_replacement(conn, *, deployment_id, origin, previous_uid, uid, owner):
    if (type(origin) is not int or not 1 <= origin <= 254
            or not all(valid_uid(value) for value in (deployment_id, previous_uid, uid))
            or previous_uid == uid or not isinstance(owner, str) or not owner):
        raise ValueError('node_replacement_invalid')
    if not conn.in_transaction:
        raise ValueError('node_replacement_transaction_required')
    binding = conn.execute('SELECT uid FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    if (binding is None or binding[0] != previous_uid or node_replacement_cutover_intent(conn, origin) is not None
            or inactive_device(conn, uid) or pending_activation(conn, origin)
            or node_replacement_resume_pending(conn, origin)
            or conn.execute('SELECT 1 FROM identity_bindings WHERE uid=?', (uid,)).fetchone()
            or _overlapping_address_change(conn, origin, previous_uid, uid)):
        raise ValueError('node_replacement_conflict')

    scope = deployment_id, origin, previous_uid, uid, owner
    existing = _node_replacements(conn, 'origin=? OR previous_uid IN (?,?) OR uid IN (?,?)',
                                  (origin, previous_uid, uid, previous_uid, uid))
    if existing:
        if len(existing) == 1 and existing[0][1:] == scope:
            return existing[0]
        raise ValueError('node_replacement_conflict')
    _ensure_node_replacements(conn)
    reserved = NodeReplacement(uuid.uuid4().hex, *scope)
    conn.execute('''INSERT INTO identity_node_replacements
        (operation_id,deployment_id,origin,previous_uid,uid,owner) VALUES(?,?,?,?,?,?)''', reserved)
    return reserved


def prepare_address_change(conn, operation_id, uid, previous_origin, origin, config_hash, supernode):
    if not isinstance(operation_id, str) or not OPERATION_ID.fullmatch(operation_id):
        raise ValueError('No se pudo identificar la operación USB.')
    if type(previous_origin) is int and type(origin) is int and valid_uid(uid):
        if (inactive_device(conn, uid) or pending_activation(conn, origin) or pending_activation(conn, previous_origin)
                or _node_replacements(conn, 'origin IN (?,?) OR previous_uid=? OR uid=?',
                               (previous_origin, origin, uid, uid))
                or replacement_catalog_pending(conn, origin, previous_origin, uid)
                or node_replacement_resume_pending(conn, origin, previous_origin)):
            raise ValueError('node_replacement_conflict')
    now = time.time()
    conn.execute("UPDATE identity_address_assignments SET state='expired' WHERE state='prepared' AND expires<=?", (now,))
    existing = conn.execute('''SELECT uid,previous_origin,origin,config_hash,supernode,state
        FROM identity_address_assignments WHERE operation_id=?''', (operation_id,)).fetchone()
    if existing:
        if existing != (uid, previous_origin, origin, config_hash, int(supernode), 'prepared'):
            raise ValueError('La operación de cambio de número ya no admite este guardado.')
        return
    if type(previous_origin) is not int or not 1 <= previous_origin <= 254 or previous_origin == origin:
        raise ValueError('El Atom conectado no tiene la asignación anterior requerida.')
    binding = conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=?', (previous_origin,)).fetchone()
    if not binding or binding[0] != uid or not binding[1] or binding[2]:
        raise ValueError('Confirma primero la identidad del Atom con su número actual.')
    check_assignment(conn, origin, uid, reserve=False)
    if conn.execute('SELECT 1 FROM identity_bindings WHERE origin=?', (origin,)).fetchone():
        raise ValueError('El nuevo número ya está asignado. Resuelve primero la asignación existente.')
    if conn.execute('''SELECT 1 FROM identity_address_assignments WHERE uid=?
        AND state='confirmed' AND published=0 LIMIT 1''', (uid,)).fetchone():
        raise ValueError('La VM aún está confirmando el cambio anterior de este equipo.')
    if pending_address_change(conn, previous_origin, include_previous=True) is not None:
        raise ValueError('El equipo ya tiene un cambio de número en curso.')
    previous_catalog = conn.execute('SELECT catalog_json,published FROM node_catalog WHERE origin_id=?', (previous_origin,)).fetchone()
    if not previous_catalog or json.loads(previous_catalog[0]).get('device_uid') != uid:
        raise ValueError('Falta el catálogo vigente del Atom con su número actual.')
    conn.execute('''INSERT INTO identity_address_assignments(operation_id,uid,previous_origin,origin,
        previous_boot,expires,config_hash,supernode,previous_catalog_pending,state) VALUES(?,?,?,?,?,?,?,?,?, 'prepared')''',
        (operation_id, uid, previous_origin, origin, binding[1], now + ADDRESS_CHANGE_TTL, config_hash, int(supernode),
         None if previous_catalog[1] else previous_catalog[0]))


def record_candidate_catalog(conn, origin, uid, boot, tag, catalog, *, confirm_usb=False):
    pending = pending_address_change(conn, origin)
    if pending is None or pending[1] != uid or boot <= pending[3]:
        return False
    if pending[4] is not None and (boot < pending[4] or (boot == pending[4] and tag != pending[5])):
        return False
    raw = json.dumps(catalog)
    conn.execute('''UPDATE identity_address_assignments SET candidate_boot=?, candidate_tag=?, catalog_json=?
                    WHERE operation_id=?''', (boot, tag, raw, pending[0]))
    if confirm_usb and conn.execute('SELECT usb_confirmed FROM identity_address_assignments WHERE operation_id=?',
                                    (pending[0],)).fetchone()[0]:
        confirm_address_change(conn, origin, uid, boot, tag)
    return True


def confirm_address_change(conn, origin, uid, boot, tag):
    pending = pending_address_change(conn, origin)
    if pending is None or (pending[1], pending[4], pending[5]) != (uid, boot, tag):
        return False
    operation, _, previous, previous_boot, _, _ = pending
    if replacement_catalog_pending(conn, origin, previous, uid):
        return False
    binding = conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=?', (previous,)).fetchone()
    if binding != (uid, previous_boot, 0) or conn.execute('SELECT 1 FROM identity_bindings WHERE origin=?', (origin,)).fetchone():
        return False
    catalog_raw, supernode = conn.execute('SELECT catalog_json,supernode FROM identity_address_assignments WHERE operation_id=?',
                                         (operation,)).fetchone()
    catalog = json.loads(catalog_raw)
    now = time.time()
    conn.execute('UPDATE identity_bindings SET origin=?,boot=?,last_seen=? WHERE origin=? AND uid=?', (origin, boot, now, previous, uid))
    conn.execute('DELETE FROM node_catalog WHERE origin_id IN (?,?)', (previous, origin))
    conn.execute('''INSERT INTO node_catalog(origin_id,fw_version,node_name,catalog_json,t_updated,published)
                    VALUES(?,?,?,?,?,0)''', (origin, catalog.get('fw_version'), catalog.get('node_name'), catalog_raw, now))
    conn.execute('''INSERT OR IGNORE INTO identity_catalogs(uid,tag,origin,catalog_json)
                    VALUES(?,?,?,?)''', (uid, tag, origin, catalog_raw))
    for table in ('node_status', 'nbiot_last', 'delivery_routes', 'lora_return_routes'):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            conn.execute(f'DELETE FROM {table} WHERE origin IN (?,?)', (previous, origin))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='delivery_routes'").fetchone():
        conn.execute('''DELETE FROM delivery_routes WHERE publisher IN (?,?) OR EXISTS(
            SELECT 1 FROM json_each(delivery_routes.path_json) WHERE value IN (?,?))''', (previous, origin, previous, origin))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lora_return_routes'").fetchone():
        conn.execute('''DELETE FROM lora_return_routes WHERE hop IN (?,?) OR EXISTS(
            SELECT 1 FROM json_each(lora_return_routes.path_json) WHERE value IN (?,?))''', (previous, origin, previous, origin))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='firmware_network_routes'").fetchone():
        conn.execute('''DELETE FROM firmware_network_routes WHERE device_uid=? OR EXISTS(
            SELECT 1 FROM json_each(firmware_network_routes.path_json) WHERE value IN (?,?))''', (uid, previous, origin))
    conn.execute('''UPDATE identity_address_assignments SET state='confirmed',mqtt_pending=?
                    WHERE operation_id=?''', (supernode, operation))
    return True


def cancel_address_change(conn, operation_id, uid, origin, config_hash):
    return conn.execute('''UPDATE identity_address_assignments SET state='cancelled',mqtt_pending=supernode
        WHERE operation_id=? AND uid=? AND origin=? AND config_hash=? AND state='prepared' ''',
        (operation_id, uid, origin, config_hash)).rowcount == 1


def record_address_receipt(conn, operation_id, uid, origin, config_hash, state):
    if state in ('failed', 'reverted'):
        cancel_address_change(conn, operation_id, uid, origin, config_hash)
    elif state == 'confirmed':
        result = conn.execute('''UPDATE identity_address_assignments SET usb_confirmed=1
             WHERE operation_id=? AND uid=? AND origin=? AND config_hash=? AND state='prepared' AND expires>?
             RETURNING candidate_boot,candidate_tag''', (operation_id, uid, origin, config_hash, time.time())).fetchone()
        if result and result[0] is not None:
            confirm_address_change(conn, origin, uid, *result)


def operations_blocked(conn, origin):
    reason=blocked(conn,origin)
    if reason or origin==255: return reason
    if node_replacement_cutover_intent(conn, origin) is not None:
        return REPLACED_NODE_OPERATION_DETAIL
    if pending_address_change(conn, origin, include_previous=True) is not None:
        return 'El equipo está comprobando un cambio de número. Espera a que confirme su nueva configuración.'
    pending=conn.execute('SELECT max(created) FROM identity_resolutions WHERE origin=?',(origin,)).fetchone()[0]
    row=conn.execute('SELECT t_updated,catalog_json FROM node_catalog WHERE origin_id=?',(origin,)).fetchone()
    uid=conn.execute('SELECT uid FROM identity_bindings WHERE origin=?',(origin,)).fetchone()[0]
    if row and json.loads(row[1]).get('device_uid') != uid:
        return 'La configuración pertenece a otro equipo. Lee la configuración del Atom instalado por USB.'
    if pending is not None:
        if not row or row[0]<pending:
            return 'El conflicto está resuelto. Falta recibir el catálogo del equipo conservado.'
    return ''


def catalog_scope(payload):
    origin, uid, boot, tag = (payload.get(field) for field in
                              ('node_id', 'device_uid', 'boot_id', 'catalog_tag'))
    if (type(origin) is int and 1 <= origin <= 254 and valid_uid(uid) and
            type(boot) is int and 0 < boot <= 0xFFFFFFFF and
            isinstance(tag, str) and TAG.fullmatch(tag)):
        return origin, uid, boot, tag
    return None


def expire_catalog_fragments(conn, now):
    if not conn.execute('SELECT 1 FROM identity_catalog_fragments WHERE received<=? LIMIT 1',
                        (now - CATALOG_ROUND_TTL,)).fetchone():
        return 0
    return conn.execute('''DELETE FROM identity_catalog_fragments
        WHERE (origin,uid,boot,tag) IN (
            SELECT origin,uid,boot,tag FROM identity_catalog_fragments WHERE received<=?
        )''', (now - CATALOG_ROUND_TTL,)).rowcount


def catalog_fragments(conn, scope):
    return conn.execute('''SELECT idx,total,data FROM identity_catalog_fragments
        WHERE origin=? AND uid=? AND boot=? AND tag=? ORDER BY idx''', scope).fetchall()


def clear_catalog_fragments(conn, scope):
    conn.execute('DELETE FROM identity_catalog_fragments WHERE origin=? AND uid=? AND boot=? AND tag=?',
                 scope)


def reject_catalog(conn, payload, scope, error):
    evidence = dict(origin=payload['node_id'], catalog_error=error)
    for key in ('boot_id', 'frag_idx', 'frag_total'):
        value = payload.get(key)
        if type(value) is int:
            evidence[key] = value
    for key, valid in (('device_uid', valid_uid), ('catalog_tag', TAG.fullmatch)):
        value = payload.get(key)
        if isinstance(value, str) and valid(value):
            evidence[key] = value
    data = payload.get('catalog_fragment')
    if isinstance(data, str):
        evidence['catalog_fragment_sha256'] = hashlib.sha256(data.encode('utf-8', 'surrogatepass')).hexdigest()
    if scope is not None:
        evidence['catalog_fragments'] = [
            dict(index=index, total=total, sha256=hashlib.sha256(fragment).hexdigest())
            for index, total, fragment in catalog_fragments(conn, scope)]
        clear_catalog_fragments(conn, scope)
    incident(conn, 'catalog_conflict', payload['node_id'], error)
    quarantine(conn, evidence, 'catalog_conflict')


def assemble_catalog(conn, scope, payload, now):
    index, total = payload.get('frag_idx'), payload.get('frag_total')
    if (type(index) is not int or type(total) is not int or
            not 0 <= index < total <= CATALOG_MAX_FRAGMENTS):
        raise ValueError('invalid_catalog_fragment_index')
    encoded = payload.get('catalog_fragment')
    if (not isinstance(encoded, str) or not 2 <= len(encoded) <= 2 * CATALOG_FRAGMENT_BYTES or
            len(encoded) % 2 or not CATALOG_FRAGMENT_HEX.fullmatch(encoded)):
        raise ValueError('invalid_catalog_fragment_data')
    data = bytes.fromhex(encoded)
    rows = catalog_fragments(conn, scope)
    if rows and rows[0][1] != total:
        raise ValueError('conflicting_catalog_fragment_total')
    previous = next((fragment for idx, _, fragment in rows if idx == index), None)
    if previous is not None:
        if previous != data:
            raise ValueError('conflicting_catalog_fragment_data')
        return None
    if sum(len(fragment) for _, _, fragment in rows) + len(data) > CATALOG_MAX_BYTES:
        raise ValueError('catalog_too_large')
    conn.execute('INSERT INTO identity_catalog_fragments VALUES(?,?,?,?,?,?,?,?)',
                 (*scope, index, total, data, now))
    if len(rows) + 1 < total:
        return None
    blob = b''.join(fragment for _, _, fragment in catalog_fragments(conn, scope))
    if hashlib.sha256(blob).hexdigest()[:16] != scope[3]:
        raise ValueError('catalog_hash_mismatch')
    return blob


class WireIdentity:
    def __init__(self, conn):
        init(conn)
        self.conn = conn
        self.uid = host_uid(conn)
        path = conn.execute('PRAGMA database_list').fetchone()[2]
        if not path:
            raise ValueError('La sesión de radio requiere almacenamiento persistente.')
        self._ledger = RadioSessionLedger(path)
        self._transmit_lock = Lock()
        self._start_session()
        self._observe_session()

    def _start_session(self, previous=None):
        if self.conn.in_transaction:
            raise RadioSessionUnavailable('gateway_radio_session_identity_busy')
        self._session = self._ledger.claim(self.uid, previous=previous)
        self.boot = self._session.boot
        self.counter = 0
        self._session_observed = False

    def _observe_session(self):
        if self.conn.in_transaction:
            raise RadioSessionUnavailable('gateway_radio_session_identity_busy')
        try:
            self.conn.execute('BEGIN IMMEDIATE')
            observe(self.conn, 255, self.uid, self.boot)
            self.conn.commit()
        except sqlite3.Error as error:
            rollback_owned(self.conn)
            raise RadioSessionUnavailable('gateway_radio_session_identity_unavailable') from error
        except BaseException as error:
            rollback_owned(self.conn, error)
            raise
        self._session_observed = True

    def refresh_reservation(self):
        with self._transmit_lock:
            if not self._ledger.is_current(self.uid, self._session):
                self._start_session(previous=self._session)
            if not self._session_observed:
                self._observe_session()
            return self._session.installation_id is not None

    def nonce(self):
        with self._transmit_lock:
            current = self._ledger.is_current(self.uid, self._session)
            if not current or self.counter >= 0xFFFFFF and self._session.installation_id is not None:
                self._start_session(previous=self._session)
            if not self._session_observed:
                self._observe_session()
            if self.counter >= 0xFFFFFF:
                raise ValueError('Se agotó el contador de transmisión de esta sesión.')
            self.counter += 1
            return self.boot, self.counter

    def destination(self, origin):
        if not origin:
            return ZERO
        reason=blocked(self.conn,origin)
        if reason:
            raise ValueError(reason)
        return self.conn.execute('SELECT uid FROM identity_bindings WHERE origin=?',(origin,)).fetchone()[0]

    def frame_destination(self, origin, frame_type):
        from protocol import FRAME_ACK, FRAME_WELCOME
        pending = pending_address_change(self.conn, origin, include_previous=True)
        if pending:
            if frame_type == FRAME_WELCOME and origin != pending[2] and pending[4] is not None and not blocked(self.conn, 255):
                return pending[1]
            if frame_type not in (FRAME_ACK, FRAME_WELCOME):
                raise ValueError('address_change_pending')
        return self.destination(origin)

    def candidate_transmitter(self, parsed):
        if not parsed.get('identity_verified') or parsed.get('dest_uid') != self.uid:
            return False
        if parsed['hop_src'] == parsed['origin_id']:
            return (parsed['tx_uid'], parsed['tx_boot']) == (parsed['device_uid'], parsed['boot_id'])
        return self.conn.execute('SELECT 1 FROM identity_bindings WHERE origin=? AND uid=? AND boot=? AND conflict=0',
                                 (parsed['hop_src'], parsed['tx_uid'], parsed['tx_boot'])).fetchone() is not None

    def candidate_catalog(self, parsed, catalog):
        origin, uid, boot, tag = (parsed[key] for key in ('origin_id', 'device_uid', 'boot_id', 'catalog_tag'))
        return self.candidate_transmitter(parsed) and record_candidate_catalog(self.conn, origin, uid, boot, tag, catalog)

    def accept(self, parsed):
        if not parsed.get('identity_verified'):
            return False
        if inactive_device(self.conn, parsed.get('device_uid')) or inactive_device(self.conn, parsed.get('tx_uid')):
            return False
        if parsed['dest_id']==255 and parsed['dest_uid']!=self.uid:
            quarantine(self.conn,parsed,'wrong_gateway')
            return False
        if (retired_capture(self.conn, parsed['origin_id'], parsed['device_uid'], parsed['boot_id']) or
                parsed['hop_src'] != parsed['origin_id'] and
                retired_capture(self.conn, parsed['hop_src'], parsed['tx_uid'], parsed['tx_boot'])):
            return False
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            from protocol import FRAME_HEARTBEAT, FRAME_TELEMETRY, FRAME_TELEMETRY_ROUTE
            target, boot, uid = parsed['origin_id'], parsed['boot_id'], parsed['device_uid']
            if (node_replacement_candidate(self.conn, uid)
                    or node_replacement_candidate(self.conn, parsed['tx_uid'])):
                rollback_owned(self.conn)
                return False
            pending = pending_address_change(self.conn, target)
            if pending and parsed['hop_dst'] == parsed['dest_id'] == 255:
                frame_type = parsed['frame_type']
                proof = frame_type == FRAME_HEARTBEAT
                if frame_type in (FRAME_TELEMETRY, FRAME_TELEMETRY_ROUTE) and 0 < parsed.get('ts', 0) <= time.time():
                    stored = self.conn.execute('''SELECT catalog_json FROM identity_address_assignments
                        WHERE operation_id=? AND uid=? AND candidate_tag=?''', (pending[0], uid, parsed['catalog_tag'])).fetchone()
                    proof = stored is not None and stored[0] and len(json.loads(stored[0])['reads']) == len(parsed.get('reads', []))
                if proof and self.candidate_transmitter(parsed) and confirm_address_change(self.conn, target, uid, boot, parsed['catalog_tag']):
                    self.conn.commit()
                    return True
            sender=observe(self.conn,parsed['hop_src'],parsed['tx_uid'],parsed['tx_boot'])
            origin=observe(self.conn,parsed['origin_id'],parsed['device_uid'],parsed['boot_id'])
            self.conn.commit()
        except BaseException as error:
            rollback_owned(self.conn, error)
            raise
        if not sender or not origin or blocked(self.conn,parsed['origin_id']):
            quarantine(self.conn,parsed,'identity_conflict')
            return False
        return True
