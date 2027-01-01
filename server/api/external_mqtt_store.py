"""Concesiones y correlación persistente de las solicitudes MQTT externas."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from .external_mqtt import (assign_paths, available_id, check_command, client_routes, compact, gateway_command,
                            password_hash, result_state)
from .errors import ApiError

SCHEMA = """
CREATE TABLE IF NOT EXISTS service (
    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
    applied INTEGER, checked_at INTEGER, connected INTEGER NOT NULL DEFAULT 0);
INSERT OR IGNORE INTO service(id,revision) VALUES(1,0);
CREATE TABLE IF NOT EXISTS deployments (
    deployment TEXT PRIMARY KEY, enabled INTEGER NOT NULL, enabled_at REAL NOT NULL,
    last_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS clients (
    client_id TEXT PRIMARY KEY, deployment TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL,
    read_points TEXT NOT NULL, write_points TEXT NOT NULL, created_at REAL NOT NULL, revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS client_topics (
    client_id TEXT PRIMARY KEY, reference TEXT NOT NULL UNIQUE, paths TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS commands (
    command_id TEXT PRIMARY KEY, deployment TEXT NOT NULL, client_id TEXT NOT NULL, request_id TEXT NOT NULL,
    digest TEXT NOT NULL, point_key TEXT NOT NULL, origin INTEGER, value TEXT NOT NULL,
    created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, state TEXT NOT NULL, updated_at INTEGER NOT NULL,
    UNIQUE(client_id,request_id));
CREATE INDEX IF NOT EXISTS pending_commands ON commands(deployment,state,created_at);
CREATE INDEX IF NOT EXISTS recent_commands ON commands(client_id,created_at);
CREATE INDEX IF NOT EXISTS old_commands ON commands(created_at);
CREATE INDEX IF NOT EXISTS expiring_commands ON commands(state,expires_at);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT, command_id TEXT NOT NULL, state TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS outstanding_results ON results(command_id,state);
CREATE TABLE IF NOT EXISTS latest (
    deployment TEXT, point_key TEXT, captured INTEGER, boot INTEGER, seq INTEGER,
    PRIMARY KEY(deployment,point_key));
"""


CLIENTS = 'SELECT c.*,t.paths FROM clients c LEFT JOIN client_topics t USING(client_id)'


def client_json(row, *, internal=False):
    reads, writes = json.loads(row['read_points']), json.loads(row['write_points'])
    paths = json.loads(row['paths']) if row['paths'] is not None else None
    extra = dict(paths=paths) if internal else client_routes(row['client_id'], reads, writes, paths)
    return dict(client_id=row['client_id'], name=row['name'], read_points=reads,
                write_points=writes, created_at=int(row['created_at']), **extra)


def next_client_id(conn, name):
    return available_id(name, lambda candidate: conn.execute(
        'SELECT 1 FROM clients WHERE client_id=?', (candidate,)).fetchone())


def transition(conn, command, state, now):
    conn.execute('UPDATE commands SET state=?,updated_at=? WHERE command_id=?', (state, now, command))
    conn.execute('INSERT INTO results(command_id,state,created_at) VALUES(?,?,?)', (command, state, now))


def expire(conn, now):
    for row in conn.execute("""SELECT command_id,state FROM commands WHERE
        (state='pending' AND expires_at<=?) OR (state IN ('claimed','queued') AND expires_at<=?)""",
                            (now, now - 30)).fetchall():
        transition(conn, row['command_id'], 'expired' if row['state'] == 'pending' else 'uncertain', now)


class ExternalStore:
    def __init__(self, path):
        self.path = Path(path)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            if os.fstat(fd).st_mode & 0o077:
                raise PermissionError('external_mqtt_store_permissions')
        finally:
            os.close(fd)
        with self.connection() as conn:
            conn.executescript('BEGIN IMMEDIATE;\n' + SCHEMA)
        self._published = None

    @contextmanager
    def connection(self, write=False):
        conn = sqlite3.connect(self.path, timeout=3)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield conn
            conn.commit()
        finally:
            conn.close()

    def status(self, deployment):
        with self.connection() as conn:
            service = conn.execute('SELECT * FROM service').fetchone()
            available = service['checked_at'] is not None and 0 <= time.time() - service['checked_at'] < 15
            settings = conn.execute('SELECT enabled FROM deployments WHERE deployment=?', (deployment,)).fetchone()
            enabled = bool(settings and settings[0])
            return dict(enabled=enabled, available=available, connected=bool(
                enabled and available and service['applied'] == service['revision'] and service['connected']),
                clients=[client_json(row) for row in conn.execute(
                    CLIENTS + ' WHERE deployment=? AND revoked_at IS NULL ORDER BY created_at', (deployment,))])

    def configure(self, deployment, enabled, *, allow_writes=True):
        with self.connection(True) as conn:
            # La comprobación y el cambio comparten la transacción que serializa las altas.
            if enabled and not allow_writes and conn.execute("""
                    SELECT 1 FROM clients WHERE deployment=? AND revoked_at IS NULL
                    AND write_points!='[]' LIMIT 1""", (deployment,)).fetchone():
                raise ApiError(403, 'user_operation_forbidden')
            changed = conn.execute("""INSERT INTO deployments(deployment,enabled,enabled_at) VALUES(?,?,?)
                ON CONFLICT(deployment) DO UPDATE SET enabled=excluded.enabled,enabled_at=excluded.enabled_at
                WHERE deployments.enabled!=excluded.enabled""", (deployment, enabled, time.time())).rowcount
            if changed:
                conn.execute('UPDATE service SET revision=revision+1')
            if not enabled:
                conn.execute("UPDATE commands SET state='rejected',updated_at=? WHERE deployment=? AND state='pending'",
                             (int(time.time()), deployment))
                conn.execute('DELETE FROM results WHERE command_id IN (SELECT command_id FROM commands WHERE deployment=?)',
                             (deployment,))

    def preview(self, name):
        if not name.strip() or not name.isprintable():
            raise ApiError(422, 'external_mqtt_permissions_invalid')
        with self.connection() as conn:
            return next_client_id(conn, name)

    def add(self, deployment, name, reads, writes, points, *, expected_client_id=None):
        if (not name.strip() or not name.isprintable() or not reads and not writes
                or len(set(reads + writes)) != len(reads + writes)
                or any(points.get(key, {}).get('direction') != direction
                       for direction, keys in (('read', reads), ('write', writes)) for key in keys)):
            raise ApiError(422, 'external_mqtt_permissions_invalid')
        # El Gateway conserva la referencia opaca que identifica el origen de la orden.
        reference = 'ext_' + secrets.token_hex(12)
        try:
            # El visor anterior omite el ID previsto y construye los temas a partir de la referencia.
            paths = assign_paths(points, reads, writes) if expected_client_id is not None else None
        except ValueError:
            raise ApiError(422, 'external_mqtt_permissions_invalid') from None
        password = secrets.token_urlsafe(32)
        digest = password_hash(password)
        with self.connection(True) as conn:
            if conn.execute('SELECT count(*) FROM clients WHERE deployment=? AND revoked_at IS NULL',
                            (deployment,)).fetchone()[0] >= 64:
                raise ApiError(409, 'external_mqtt_client_limit')
            client_id = reference if paths is None else next_client_id(conn, name)
            if expected_client_id is not None and client_id != expected_client_id:
                raise ApiError(409, 'external_mqtt_client_id_changed')
            conn.execute('INSERT INTO clients VALUES(?,?,?,?,?,?,?,NULL)',
                         (client_id, deployment, name.strip(), digest, compact(reads), compact(writes), time.time()))
            if paths is not None:
                conn.execute('INSERT INTO client_topics VALUES(?,?,?)', (client_id, reference, compact(paths)))
            conn.execute('UPDATE service SET revision=revision+1')
        return client_id, password

    def revoke(self, deployment, client_id):
        now = int(time.time())
        with self.connection(True) as conn:
            changed = conn.execute("""UPDATE clients SET revoked_at=?,digest='' WHERE deployment=?
                AND client_id=? AND revoked_at IS NULL""", (now, deployment, client_id)).rowcount
            if not changed:
                raise ApiError(404, 'external_mqtt_client_unknown')
            conn.execute("UPDATE commands SET state='rejected',updated_at=? WHERE client_id=? AND state='pending'",
                         (now, client_id))
            conn.execute('DELETE FROM results WHERE command_id IN (SELECT command_id FROM commands WHERE client_id=?)',
                         (client_id,))
            conn.execute('UPDATE service SET revision=revision+1')

    def policy(self):
        with self.connection() as conn:
            revision = conn.execute('SELECT revision FROM service').fetchone()[0]
            enabled = {d['deployment']: d for d in conn.execute('SELECT * FROM deployments WHERE enabled')}
            clients = {c['client_id']: dict(client_json(c, internal=True), deployment=c['deployment'], digest=c['digest'],
                                            start=max(c['created_at'], enabled[c['deployment']]['enabled_at']))
                       for c in conn.execute(CLIENTS + ' WHERE revoked_at IS NULL') if c['deployment'] in enabled}
            return revision, enabled, clients

    def heartbeat(self, revision, connected):
        now = int(time.time())
        clean = now - getattr(self, '_cleaned', 0) >= 300
        with self.connection(True) as conn:
            conn.execute('UPDATE service SET checked_at=?,applied=?,connected=?', (now, revision, connected))
            expire(conn, now)
            conn.execute('DELETE FROM results WHERE created_at<?', (now - 300,))
            if clean:
                conn.execute('DELETE FROM commands WHERE created_at<?', (now - 7 * 86400,))
                conn.execute('DELETE FROM latest WHERE captured<?', (now - 600,))
        if clean:
            self._cleaned = now

    def accept(self, client, key, payload, point, now, *, received=None):
        request_id = payload['request_id']
        digest = hashlib.sha256(compact([key, payload]).encode()).hexdigest()
        with self.connection(True) as conn:
            row = conn.execute("""SELECT c.*,d.enabled_at FROM clients c JOIN deployments d USING(deployment)
                WHERE c.client_id=? AND c.revoked_at IS NULL AND d.enabled""", (client,)).fetchone()
            if not row or key not in json.loads(row['write_points']):
                return None
            if received is not None and received < max(row['created_at'], row['enabled_at']):
                return None
            previous = conn.execute('SELECT * FROM commands WHERE client_id=? AND request_id=?',
                                    (client, request_id)).fetchone()
            if previous:
                if previous['digest'] != digest:
                    return 'conflict'
                state = previous['state']
                if state not in ('pending', 'claimed'):
                    conn.execute('INSERT OR IGNORE INTO results(command_id,state,created_at) VALUES(?,?,?)',
                                 (previous['command_id'], state, now))
                return state
            if conn.execute('SELECT count(*) FROM commands WHERE client_id=? AND created_at>=?',
                            (client, now - 60)).fetchone()[0] >= 30:
                return 'busy'
            deployment = row['deployment']
            state = check_command(point, payload, now)
            origin = point['origin'] if point else None
            if not state and conn.execute("""SELECT 1 FROM commands WHERE deployment=? AND origin=?
                    AND state IN ('pending','claimed','queued') LIMIT 1""", (deployment, origin)).fetchone():
                state = 'rejected'
            command_id = secrets.token_hex(16)
            conn.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                         (command_id, deployment, client, request_id, digest, key, origin, compact(payload['value']),
                          now, payload['expires_at'] if not state else now, 'pending', now))
            if state:
                transition(conn, command_id, state, now)
            return state or 'pending'

    def writes_enabled(self, deployment):
        with self.connection() as conn:
            return conn.execute("""SELECT 1 FROM clients JOIN deployments USING(deployment)
                WHERE deployment=? AND enabled AND revoked_at IS NULL AND write_points!='[]' LIMIT 1""",
                (deployment,)).fetchone() is not None

    def pending(self, deployment):
        with self.connection() as conn:
            return conn.execute("SELECT 1 FROM commands WHERE deployment=? AND state='pending' LIMIT 1",
                                (deployment,)).fetchone() is not None

    def claim(self, deployment, points, now):
        with self.connection(True) as conn:
            expire(conn, now)
            pending = conn.execute("""SELECT c.*,u.write_points,t.reference FROM commands c JOIN clients u USING(client_id)
                LEFT JOIN client_topics t ON t.client_id=c.client_id
                JOIN deployments d ON d.deployment=c.deployment WHERE d.enabled AND c.deployment=?
                AND u.deployment=c.deployment AND u.revoked_at IS NULL AND c.state='pending'
                ORDER BY c.created_at,c.rowid""", (deployment,)).fetchall()
            for row in pending:
                point = points.get(row['point_key'])
                value = json.loads(row['value'])
                state = check_command(point, dict(value=value, expires_at=row['expires_at']), now)
                if state or row['point_key'] not in json.loads(row['write_points']):
                    transition(conn, row['command_id'], state or 'rejected', now)
                    continue
                # Si se pierde la respuesta HTTP, se informa incertidumbre y nunca se repite el envío físico.
                conn.execute("UPDATE commands SET state='claimed',updated_at=? WHERE command_id=?", (now, row['command_id']))
                return gateway_command(row['command_id'], row['reference'] or row['client_id'],
                                       point, value, row['expires_at'])
        return None

    def result(self, deployment, command, state, now, *, verification_conflict=False):
        with self.connection(True) as conn:
            row = conn.execute('SELECT state FROM commands WHERE deployment=? AND command_id=?',
                               (deployment, command)).fetchone()
            if not row:
                raise ApiError(404, 'external_mqtt_command_unknown')
            previous = row[0]
            updated = result_state(previous, state, verification_conflict=verification_conflict)
            if updated is None:
                raise ApiError(409, 'external_mqtt_result_invalid')
            if updated != previous:
                if verification_conflict:
                    # Se sustituye el acuse pendiente para publicar la corrección después de la verificación.
                    conn.execute("DELETE FROM results WHERE command_id=? AND state='confirmed'", (command,))
                transition(conn, command, updated, now)
            return updated

    def results(self):
        # Si la publicación terminó, se reintenta el acuse local antes de leer otro lote.
        if self._published is not None:
            self.sent(self._published)
        with self.connection() as conn:
            return conn.execute("""SELECT r.*,c.request_id,c.point_key,c.client_id FROM results r
                JOIN commands c USING(command_id) JOIN clients u USING(client_id)
                JOIN deployments d ON c.deployment=d.deployment WHERE d.enabled AND u.revoked_at IS NULL
                ORDER BY r.id LIMIT 64""").fetchall()

    def sent(self, row):
        self._published = row
        with self.connection(True) as conn:
            conn.execute('DELETE FROM results WHERE id=? AND command_id=? AND state=?',
                         (row['id'], row['command_id'], row['state']))
        self._published = None

    def reserve(self, revision, deployment, sample_id, records):
        """Reserva cada muestra antes de publicar para evitar repetirla después de un reinicio."""
        with self.connection(True) as conn:
            if conn.execute('SELECT revision FROM service').fetchone()[0] != revision:
                return []
            changed = conn.execute("""UPDATE deployments SET last_sample=? WHERE deployment=?
                AND enabled AND last_sample<?""", (sample_id, deployment, sample_id)).rowcount
            if not changed:
                return []
            batch = []
            for item in records:
                changed = conn.execute("""INSERT INTO latest VALUES(?,?,?,?,?)
                    ON CONFLICT(deployment,point_key) DO UPDATE SET captured=excluded.captured,boot=excluded.boot,
                    seq=excluded.seq WHERE excluded.captured>captured OR
                    (excluded.captured=captured AND excluded.boot=boot AND
                     ((excluded.seq-seq+65536)%65536) BETWEEN 1 AND 32767)""",
                    (deployment, item['point_key'], item['captured_at'], item['boot_id'], item['seq'])).rowcount
                if changed:
                    batch.append(item)
            return batch
