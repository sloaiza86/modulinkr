"""Conserva el catálogo y la prueba provisional recibidos del broker."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import hashlib
import json
import re


OPER = re.compile(r'[0-9a-f]{32}')
PHASES = frozenset(('probe', 'cutover'))
CHUNK_SIZE = 384
MAX_CATALOG_SIZE = 2048
MAX_PARTS = (MAX_CATALOG_SIZE + CHUNK_SIZE - 1) // CHUNK_SIZE


@dataclass(frozen=True)
class Attempt:
    operation_id: str
    deployment_id: str
    request_id: str
    boot: int
    catalog_tag: str
    fingerprint: str
    nonce: str
    expires: int


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS node_mqtt_replacement_attempts(
        operation_id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE,
        boot INTEGER NOT NULL, catalog_tag TEXT NOT NULL, fingerprint TEXT NOT NULL,
        nonce TEXT NOT NULL, expires INTEGER NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_mqtt_replacement_fragments(
        request_id TEXT NOT NULL, phase TEXT NOT NULL, part INTEGER NOT NULL, total INTEGER NOT NULL,
        signature TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY(request_id,phase,part))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS node_mqtt_replacement_commits(
        operation_id TEXT PRIMARY KEY, ticket BLOB NOT NULL)''')


def attempt(conn, operation_id):
    initialize(conn)
    row = conn.execute('SELECT * FROM node_mqtt_replacement_attempts WHERE operation_id=?', (operation_id,)).fetchone()
    return Attempt(*row) if row else None


def save_attempt(conn, scope):
    previous = attempt(conn, scope.operation_id)
    if previous is not None:
        if previous == scope:
            return True
        if ((scope.deployment_id, scope.request_id, scope.fingerprint) != (
                previous.deployment_id, previous.request_id, previous.fingerprint) or scope.boot < previous.boot
                or (scope.boot == previous.boot and scope.catalog_tag != previous.catalog_tag)):
            return False
        conn.execute('DELETE FROM node_mqtt_replacement_fragments WHERE request_id=?', (scope.request_id,))
    collision = conn.execute('SELECT 1 FROM node_mqtt_replacement_attempts WHERE request_id=? AND operation_id<>?',
                             (scope.request_id, scope.operation_id)).fetchone()
    if collision:
        return False
    conn.execute('''INSERT INTO node_mqtt_replacement_attempts VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(operation_id) DO UPDATE SET boot=excluded.boot,catalog_tag=excluded.catalog_tag,
            nonce=excluded.nonce,expires=excluded.expires''',
        (scope.operation_id, scope.deployment_id, scope.request_id, scope.boot,
         scope.catalog_tag, scope.fingerprint, scope.nonce, scope.expires))
    return True


def committed_ticket(conn, operation_id):
    initialize(conn)
    result = conn.execute('SELECT ticket FROM node_mqtt_replacement_commits WHERE operation_id=?', (operation_id,)).fetchone()
    return result[0] if result else None


def save_commit(conn, operation_id, ticket):
    previous = committed_ticket(conn, operation_id)
    if previous is not None:
        return previous == ticket
    conn.execute('INSERT INTO node_mqtt_replacement_commits VALUES(?,?)', (operation_id, ticket))
    return True


def decode_b64(value, size):
    if not isinstance(value, str) or not 1 <= len(value) <= 4 * ((size + 2) // 3):
        return None
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None
    return data if 0 < len(data) <= size and base64.b64encode(data).decode('ascii') == value else None


def parse_message(topic, payload, qos, retained, deployment):
    prefix = f'modulinkr/v2/{deployment}/replacement-probe/'
    if qos != 1 or retained or not topic.startswith(prefix) or len(payload) > 1024:
        return None
    request_id = topic[len(prefix):]
    if not OPER.fullmatch(request_id):
        return None
    try:
        value = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if not isinstance(value, dict) or set(value) != {'phase', 'signature', 'catalog', 'part', 'parts'}:
        return None
    phase, part, total, signature = (value[key] for key in ('phase', 'part', 'parts', 'signature'))
    data = decode_b64(value['catalog'], CHUNK_SIZE)
    if (not isinstance(phase, str) or phase not in PHASES or type(part) is not int or type(total) is not int
            or not 0 <= part < total <= MAX_PARTS or data is None or decode_b64(signature, 512) is None
            or (part < total - 1 and len(data) != CHUNK_SIZE) or part * CHUNK_SIZE + len(data) > MAX_CATALOG_SIZE):
        return None
    return deployment, request_id, phase, part, total, signature, data


def save_fragment(conn, message, now):
    deployment, request_id, phase, part, total, signature, data = message
    initialize(conn)
    scope = conn.execute('SELECT expires FROM node_mqtt_replacement_attempts WHERE deployment_id=? AND request_id=?',
                         (deployment, request_id)).fetchone()
    if not scope or scope[0] <= now:
        return False
    known = conn.execute('''SELECT total,signature FROM node_mqtt_replacement_fragments
        WHERE request_id=? AND phase=? LIMIT 1''', (request_id, phase)).fetchone()
    if known is not None and known != (total, signature):
        if part != 0:
            return False
        conn.execute('DELETE FROM node_mqtt_replacement_fragments WHERE request_id=? AND phase=?', (request_id, phase))
    existing = conn.execute('''SELECT data FROM node_mqtt_replacement_fragments WHERE request_id=? AND phase=? AND part=?''',
                            (request_id, phase, part)).fetchone()
    if existing is not None:
        return existing == (data,)
    conn.execute('INSERT INTO node_mqtt_replacement_fragments VALUES(?,?,?,?,?,?)',
                 (request_id, phase, part, total, signature, data))
    return True


def received_catalog(conn, scope, phase, signature=None):
    rows = conn.execute('''SELECT part,total,signature,data FROM node_mqtt_replacement_fragments
        WHERE request_id=? AND phase=? ORDER BY part''', (scope.request_id, phase)).fetchall()
    if not rows or len(rows) != rows[0][1] or any(row[0] != index or row[1:3] != rows[0][1:3]
                                                for index, row in enumerate(rows)):
        return None
    if signature is not None and rows[0][2] != signature:
        return None
    data = b''.join(row[3] for row in rows)
    return data if hashlib.sha256(data).hexdigest()[:16] == scope.catalog_tag else None
