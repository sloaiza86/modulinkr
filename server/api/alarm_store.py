"""Persistencia de reglas, episodios y entregas de alarmas en la VM."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
from uuid import uuid4

from .errors import ApiError

RULE_LIMIT = 100
HISTORY_LIMIT = 100
DELIVERY_LEASE_SECONDS = 90
EVALUATION_CONTINUITY_SECONDS = 90
DELIVERY_TERMINAL_STATES = {'accepted', 'failed', 'unconfirmed', 'unconfigured', 'skipped'}

SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS rules (
        id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL, revision INTEGER NOT NULL, specification TEXT NOT NULL,
        enabled_at INTEGER
    )''',
    '''CREATE INDEX IF NOT EXISTS alarm_rules_deployment ON rules(deployment_id,id)''',
    '''CREATE TABLE IF NOT EXISTS evaluations (
        rule_id TEXT PRIMARY KEY REFERENCES rules(id), checked_at INTEGER NOT NULL, pending_since INTEGER,
        status TEXT, reason TEXT
    )''',
    '''CREATE TABLE IF NOT EXISTS episodes (
        id TEXT PRIMARY KEY, rule_id TEXT NOT NULL REFERENCES rules(id), specification TEXT NOT NULL,
        opened_at INTEGER NOT NULL, closed_at INTEGER, close_reason TEXT, opening_reason TEXT NOT NULL,
        reason TEXT NOT NULL, observed_at INTEGER, value REAL
    )''',
    '''CREATE UNIQUE INDEX IF NOT EXISTS alarm_episode_open ON episodes(rule_id) WHERE closed_at IS NULL''',
    '''CREATE INDEX IF NOT EXISTS alarm_episode_history ON episodes(rule_id,opened_at DESC,id)''',
    '''CREATE INDEX IF NOT EXISTS alarm_episode_closed ON episodes(rule_id,closed_at DESC,id DESC)
       WHERE closed_at IS NOT NULL''',
    '''CREATE TABLE IF NOT EXISTS deliveries (
        id INTEGER PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes(id), recipient_id TEXT NOT NULL,
        transition TEXT NOT NULL, occurred_at INTEGER NOT NULL, status TEXT NOT NULL, reason TEXT,
        attempts INTEGER NOT NULL DEFAULT 0, next_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
        UNIQUE (episode_id,recipient_id,transition)
    )''',
    '''CREATE INDEX IF NOT EXISTS alarm_delivery_pending ON deliveries(status,next_at,id)''',
)


@dataclass(frozen=True)
class AlarmObservation:
    matched: bool | None
    reason: str
    observed_at: int | None = None
    value: float | None = None


class AlarmStore:
    def __init__(self, filename):
        self.path = Path(filename).absolute()

    @contextmanager
    def connection(self, *, write=False, create=False):
        try:
            flags = os.O_RDWR if write else os.O_RDONLY
            if create:
                flags |= os.O_CREAT
            try:
                descriptor = os.open(self.path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
                    raise OSError('alarm_store_permissions_invalid')
            finally:
                os.close(descriptor)
            mode = 'rw' if write else 'ro'
            conn = sqlite3.connect(self.path.as_uri() + '?mode=' + mode, uri=True, timeout=3)
            conn.row_factory = sqlite3.Row
            try:
                with conn:
                    conn.execute('PRAGMA foreign_keys=ON')
                    if write:
                        conn.execute('BEGIN IMMEDIATE')
                        for statement in SCHEMA:
                            conn.execute(statement)
                        if 'status' not in {row[1] for row in conn.execute('PRAGMA table_info(evaluations)')}:
                            conn.execute('ALTER TABLE evaluations ADD COLUMN status TEXT')
                            conn.execute('ALTER TABLE evaluations ADD COLUMN reason TEXT')
                    elif conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rules'").fetchone() is None:
                        yield None
                        return
                    else:
                        conn.execute('BEGIN')
                    yield conn
            finally:
                conn.close()
        except (OSError, sqlite3.Error):
            raise ApiError(503, 'alarm_store_unavailable') from None

    @staticmethod
    def rule(row):
        return dict(json.loads(row['specification']), id=row['id'], revision=row['revision'])

    def save_rule(self, deployment, rule_id, revision, specification, now):
        encoded = json.dumps(specification, sort_keys=True, allow_nan=False)
        with self.connection(write=True, create=rule_id is None) as conn:
            if conn is None:
                raise ApiError(404, 'alarm_rule_missing')
            if rule_id is None:
                if revision != 0:
                    raise ApiError(409, 'alarm_rule_revision_conflict')
                count = conn.execute("""SELECT count(*) FROM rules WHERE deployment_id=?
                                     AND json_extract(specification,'$.removed') IS NULL""", (deployment,)).fetchone()[0]
                if count >= RULE_LIMIT:
                    raise ApiError(409, 'alarm_rule_limit')
                rule_id, new_revision = uuid4().hex, 1
                enabled_at = now if specification['enabled'] else None
                conn.execute('INSERT INTO rules VALUES (?,?,?,?,?)', (rule_id, deployment, new_revision, encoded, enabled_at))
            else:
                row = conn.execute('SELECT * FROM rules WHERE id=? AND deployment_id=?', (rule_id, deployment)).fetchone()
                if row is None or json.loads(row['specification']).get('removed'):
                    raise ApiError(404, 'alarm_rule_missing')
                if revision != row['revision']:
                    raise ApiError(409, 'alarm_rule_revision_conflict')
                previous = json.loads(row['specification'])
                if previous == specification:
                    return self.rule(row)
                new_revision = revision + 1
                condition_changed = previous['condition'] != specification['condition']
                enabled_at = row['enabled_at']
                if not specification['enabled']:
                    enabled_at = None
                elif condition_changed or not previous['enabled']:
                    enabled_at = now
                conn.execute('UPDATE rules SET revision=?,specification=?,enabled_at=? WHERE id=?',
                             (new_revision, encoded, enabled_at, rule_id))
                if condition_changed or previous['pending_seconds'] != specification['pending_seconds'] or not specification['enabled']:
                    conn.execute('DELETE FROM evaluations WHERE rule_id=?', (rule_id,))
                if condition_changed or not specification['enabled']:
                    reason = 'rule_changed' if specification['enabled'] else 'rule_disabled'
                    conn.execute('UPDATE episodes SET closed_at=?,close_reason=? WHERE rule_id=? AND closed_at IS NULL',
                                 (now, reason, rule_id))
                    conn.execute('''UPDATE deliveries SET status='skipped',reason=?,updated_at=?
                                    WHERE status IN ('pending','retry') AND episode_id IN
                                      (SELECT id FROM episodes WHERE rule_id=?)''', (reason, now, rule_id))
            return dict(specification, id=rule_id, revision=new_revision)

    def remove_rule(self, deployment, rule_id, revision, now):
        """Conserva el vínculo con los episodios sin volver a ofrecer la regla."""
        with self.connection(write=True) as conn:
            row = conn.execute('SELECT * FROM rules WHERE id=? AND deployment_id=?',
                               (rule_id, deployment)).fetchone() if conn is not None else None
            if row is None or json.loads(row['specification']).get('removed'):
                raise ApiError(404, 'alarm_rule_missing')
            if revision != row['revision']:
                raise ApiError(409, 'alarm_rule_revision_conflict')
            conn.execute('DELETE FROM evaluations WHERE rule_id=?', (rule_id,))
            if conn.execute('SELECT 1 FROM episodes WHERE rule_id=? LIMIT 1', (rule_id,)).fetchone():
                conn.execute('''UPDATE rules SET enabled_at=NULL,revision=revision+1,specification=?
                                WHERE id=?''', (json.dumps(dict(removed=True, enabled=False)), rule_id))
                conn.execute("""UPDATE episodes SET closed_at=?,close_reason='rule_disabled'
                                WHERE rule_id=? AND closed_at IS NULL""", (now, rule_id))
                conn.execute("""UPDATE deliveries SET status='skipped',reason='rule_disabled',updated_at=?
                                WHERE status IN ('pending','retry') AND episode_id IN
                                  (SELECT id FROM episodes WHERE rule_id=?)""", (now, rule_id))
            else:
                conn.execute('DELETE FROM rules WHERE id=?', (rule_id,))
            return dict(id=rule_id, removed=True)

    def enabled_rules(self):
        with self.connection() as conn:
            if conn is None:
                return []
            rows = conn.execute('SELECT * FROM rules ORDER BY deployment_id,id').fetchall()
            active = {row[0] for row in conn.execute('SELECT rule_id FROM episodes WHERE closed_at IS NULL')}
            return [(row['deployment_id'], dict(self.rule(row), enabled_at=row['enabled_at']), row['id'] in active)
                    for row in rows if row['enabled_at'] is not None]

    @staticmethod
    def queue(conn, episode_id, recipients, transition, now):
        conn.executemany('''INSERT INTO deliveries(episode_id,recipient_id,transition,occurred_at,status,next_at,updated_at)
                            VALUES (?,?,?,?,'pending',?,?)''',
                         [(episode_id, recipient, transition, now, now, now) for recipient in recipients])

    def record(self, deployment, rule_id, revision, observation, now):
        if observation.value is not None and not math.isfinite(observation.value):
            raise ValueError('alarm_non_finite_observation')
        with self.connection(write=True) as conn:
            if conn is None:
                return
            row = conn.execute('SELECT * FROM rules WHERE id=? AND deployment_id=? AND revision=?',
                               (rule_id, deployment, revision)).fetchone()
            if row is None:
                return
            rule = self.rule(row)
            if not rule['enabled']:
                return
            evaluation = conn.execute('SELECT * FROM evaluations WHERE rule_id=?', (rule_id,)).fetchone()
            if evaluation is not None and now <= evaluation['checked_at']:
                return
            episode = conn.execute('SELECT * FROM episodes WHERE rule_id=? AND closed_at IS NULL', (rule_id,)).fetchone()
            pending = None
            if episode is not None:
                self.update_episode(conn, episode, observation, now)
            elif observation.matched is True:
                previous = None
                if evaluation and now - evaluation['checked_at'] <= EVALUATION_CONTINUITY_SECONDS:
                    previous = evaluation['pending_since']
                pending = now if previous is None else previous
                if now - pending >= rule['pending_seconds']:
                    episode_id = uuid4().hex
                    conn.execute('''INSERT INTO episodes
                        (id,rule_id,specification,opened_at,opening_reason,reason,observed_at,value)
                        VALUES (?,?,?,?,?,?,?,?)''',
                                 (episode_id, rule_id, row['specification'], now, observation.reason, observation.reason,
                                  observation.observed_at, observation.value))
                    self.queue(conn, episode_id, rule['recipient_ids'], 'opened', now)
                    pending = None
            if observation.matched is None:
                status = 'unavailable'
            elif observation.matched:
                status = 'pending' if pending is not None else 'active'
            else:
                status = 'normal'
            conn.execute('''INSERT INTO evaluations(rule_id,checked_at,pending_since,status,reason)
                            VALUES (?,?,?,?,?) ON CONFLICT(rule_id) DO UPDATE SET
                            checked_at=excluded.checked_at,pending_since=excluded.pending_since,
                            status=excluded.status,reason=excluded.reason''',
                         (rule_id, now, pending, status, observation.reason))

    def update_episode(self, conn, episode, observation, now):
        ident = episode['id']
        observed_at = episode['observed_at'] if observation.matched is None else observation.observed_at
        value = episode['value'] if observation.matched is None else observation.value
        conn.execute('UPDATE episodes SET reason=?,observed_at=?,value=? WHERE id=?',
                     (observation.reason, observed_at, value, ident))
        if observation.matched is False:
            conn.execute("UPDATE episodes SET closed_at=?,close_reason='recovered' WHERE id=?", (now, ident))
            specification = json.loads(episode['specification'])
            if specification['notify_recovery']:
                self.queue(conn, ident, specification['recipient_ids'], 'recovered', now)

    @staticmethod
    def episode_summary(conn, row, delivery_counts=None):
        specification = json.loads(row['specification'])
        if delivery_counts is None:
            delivery_counts = dict(conn.execute('''SELECT status,COUNT(*) FROM deliveries WHERE episode_id=?
                                                  GROUP BY status ORDER BY status''', (row['id'],)))
        props = ('id', 'rule_id', 'opened_at', 'closed_at', 'close_reason', 'opening_reason',
                 'reason', 'observed_at', 'value')
        return dict({key: row[key] for key in props}, name=specification['name'],
                    kind=specification['condition']['kind'], condition=specification['condition'],
                    delivery_statuses=list(delivery_counts), delivery_counts=delivery_counts)

    def snapshot(self, deployment):
        with self.connection() as conn:
            if conn is None:
                return {'rules': [], 'active': [], 'history': []}
            rules = conn.execute("""SELECT * FROM rules WHERE deployment_id=?
                                    AND json_extract(specification,'$.removed') IS NULL ORDER BY id""", (deployment,))
            base = '''SELECT e.* FROM episodes e JOIN rules r ON e.rule_id=r.id WHERE r.deployment_id=?'''
            active = conn.execute(base + ' AND e.closed_at IS NULL ORDER BY e.opened_at DESC,e.id DESC',
                                  (deployment,)).fetchall()
            # Se ordenan primero las claves para leer solo las especificaciones de los episodios visibles.
            history = conn.execute('''SELECT * FROM episodes WHERE rowid IN (
                SELECT e.rowid FROM episodes e JOIN rules r ON e.rule_id=r.id
                WHERE r.deployment_id=? AND e.closed_at IS NOT NULL
                ORDER BY e.closed_at DESC,e.id DESC LIMIT ?)
                ORDER BY closed_at DESC,id DESC''', (deployment, HISTORY_LIMIT)).fetchall()
            counts = {row['id']: {} for row in active + history}
            if counts:
                for episode_id, status, count in conn.execute('''SELECT episode_id,status,COUNT(*) FROM deliveries
                        WHERE episode_id IN (SELECT value FROM json_each(?))
                        GROUP BY episode_id,status ORDER BY episode_id,status''', (json.dumps(list(counts)),)):
                    counts[episode_id][status] = count
            result = {'rules': [self.rule(row) for row in rules],
                      'active': [self.episode_summary(conn, row, counts[row['id']]) for row in active],
                      'history': [self.episode_summary(conn, row, counts[row['id']]) for row in history]}
            # La primera consulta puede preceder a la actualización de la base por el evaluador.
            if 'status' in {row[1] for row in conn.execute('PRAGMA table_info(evaluations)')}:
                rows = conn.execute('''SELECT e.* FROM evaluations e JOIN rules r ON e.rule_id=r.id
                                       WHERE r.deployment_id=? AND e.status IS NOT NULL''', (deployment,))
                for row in rows:
                    result.setdefault('evaluations', {})[row['rule_id']] = {
                        key: row[key] for key in ('status', 'reason', 'checked_at', 'pending_since')}
            return result

    def episode(self, deployment, episode_id):
        with self.connection() as conn:
            if conn is None:
                return None
            row = conn.execute('''SELECT e.* FROM episodes e JOIN rules r ON e.rule_id=r.id
                                  WHERE r.deployment_id=? AND e.id=?''', (deployment, episode_id)).fetchone()
            if row is None:
                return None
            details = conn.execute('''SELECT recipient_id,transition,status AS state,reason,attempts,updated_at
                                      FROM deliveries WHERE episode_id=? ORDER BY id''', (episode_id,))
            return dict(self.episode_summary(conn, row), deliveries=[dict(item) for item in details])

    def claim_delivery(self, now):
        # Solo las entregas pendientes o con una reserva vencida requieren una escritura.
        with self.connection() as conn:
            if conn is None:
                return None
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deliveries'").fetchone():
                if not conn.execute("""SELECT 1 FROM deliveries WHERE status='pending'
                                       OR (status IN ('retry','sending') AND next_at<=?) LIMIT 1""",
                                    (now,)).fetchone():
                    return None
        with self.connection(write=True) as conn:
            if conn is None:
                return None
            conn.execute('''UPDATE deliveries SET status='unconfirmed',reason='smtp_delivery_unconfirmed',updated_at=?
                            WHERE status='sending' AND next_at<=?''', (now, now))
            conn.execute('''UPDATE deliveries AS recovery SET status='skipped',reason='alarm_open_not_accepted',updated_at=?
                            WHERE recovery.transition='recovered' AND recovery.status='pending' AND EXISTS
                                  (SELECT 1 FROM deliveries AS opened WHERE opened.episode_id=recovery.episode_id
                                     AND opened.recipient_id=recovery.recipient_id AND opened.transition='opened'
                                     AND opened.status IN ('failed','unconfirmed','unconfigured','skipped'))''', (now,))
            row = conn.execute('''SELECT d.*,r.deployment_id,e.specification FROM deliveries d
                                  JOIN episodes e ON e.id=d.episode_id JOIN rules r ON r.id=e.rule_id
                                  WHERE d.status IN ('pending','retry') AND d.next_at<=?
                                  AND (d.transition='opened' OR EXISTS (
                                      SELECT 1 FROM deliveries o WHERE o.episode_id=d.episode_id AND
                                             o.recipient_id=d.recipient_id AND o.transition='opened' AND o.status='accepted'))
                                  ORDER BY d.next_at,d.id LIMIT 1''', (now,)).fetchone()
            if row is None:
                return None
            attempts = row['attempts'] + 1
            conn.execute("UPDATE deliveries SET status='sending',attempts=?,updated_at=?,next_at=? WHERE id=?",
                         (attempts, now, now + DELIVERY_LEASE_SECONDS, row['id']))
            specification = json.loads(row['specification'])
            keys = ('id', 'deployment_id', 'episode_id', 'recipient_id', 'transition', 'occurred_at')
            return dict({key: row[key] for key in keys}, attempts=attempts, name=specification['name'],
                        kind=specification['condition']['kind'], condition=specification['condition'])

    def finish_delivery(self, delivery_id, now, state, reason, retry_at=None):
        if state not in DELIVERY_TERMINAL_STATES:
            if state != 'retry' or type(retry_at) is not int or retry_at <= now:
                raise ValueError('invalid_alarm_delivery_state')
        with self.connection(write=True) as conn:
            if conn is not None:
                conn.execute("""UPDATE deliveries SET status=?,reason=?,updated_at=?,next_at=?
                                WHERE id=? AND status='sending'""",
                             (state, reason, now, retry_at if retry_at is not None else now, delivery_id))
