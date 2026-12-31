"""Metadatos privados y serialización de la administración de cuentas."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import time
import uuid

from .errors import ApiError
from .user_policy import effective_permissions, defaults, preserved_overrides, upgrade_catalog


class UserStore:
    _WRITE_ATTEMPTS = 20

    def __init__(self, filename):
        self.filename = str(filename)
        path = Path(filename)
        if path.is_symlink():
            raise ValueError('user_store_symlink_rejected')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connection() as conn:
            conn.executescript('''
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS management_state(
                    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
                    profiles TEXT NOT NULL, policy TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS permission_catalog(
                    id INTEGER PRIMARY KEY CHECK(id=1), fallback TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gateway_install_grants(subject TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS account_creations(
                    request_id TEXT PRIMARY KEY, issuer TEXT NOT NULL, deployment_id TEXT NOT NULL,
                    actor TEXT NOT NULL, username TEXT NOT NULL, subject TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS authority_sync(
                    id INTEGER PRIMARY KEY CHECK(id=1), issuer TEXT NOT NULL, sessions TEXT);
                CREATE TABLE IF NOT EXISTS user_metadata(
                    subject TEXT PRIMARY KEY, profile_id TEXT NOT NULL,
                    overrides TEXT NOT NULL, factor_requirement TEXT NOT NULL,
                    photo TEXT NOT NULL, preferences TEXT NOT NULL,
                    initial_delivery TEXT, reset_email_status TEXT);
                CREATE TABLE IF NOT EXISTS management_audit(
                    id INTEGER PRIMARY KEY, occurred_at REAL NOT NULL, actor TEXT NOT NULL,
                    action TEXT NOT NULL, target TEXT NOT NULL, deployment_id TEXT);
                CREATE TABLE IF NOT EXISTS account_deletions(
                    request_id TEXT PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL,
                    actor TEXT NOT NULL, deployment_id TEXT NOT NULL, confirmation TEXT NOT NULL,
                    recipients TEXT, UNIQUE(issuer,subject));
                CREATE INDEX IF NOT EXISTS pending_deletions ON account_deletions(issuer)
                    WHERE recipients IS NOT NULL;
                CREATE TABLE IF NOT EXISTS account_cleanup(
                    id TEXT PRIMARY KEY, issuer TEXT NOT NULL, deployment_id TEXT NOT NULL,
                    subject TEXT NOT NULL, UNIQUE(issuer,deployment_id,subject));
                CREATE TABLE IF NOT EXISTS recovery_limits(
                    bucket TEXT PRIMARY KEY, started_at REAL NOT NULL, attempts INTEGER NOT NULL);
            ''')
            audit_columns = {row['name'] for row in conn.execute('PRAGMA table_info(management_audit)')}
            if 'deployment_id' not in audit_columns:
                conn.execute('ALTER TABLE management_audit ADD COLUMN deployment_id TEXT')
            conn.execute('CREATE INDEX IF NOT EXISTS management_audit_deployment_time '
                         'ON management_audit(deployment_id, occurred_at DESC, id DESC)')
            conn.execute('CREATE INDEX IF NOT EXISTS management_email_verification_time '
                         "ON management_audit(actor, occurred_at) WHERE action='verify_email'")
            if not conn.execute('SELECT 1 FROM permission_catalog').fetchone():
                self.upgrade_permissions(conn)
            profiles, policy = defaults()
            conn.execute('INSERT OR IGNORE INTO management_state VALUES(1,1,?,?)',
                         (json.dumps(profiles), json.dumps(policy)))
        path.chmod(0o600)

    @staticmethod
    def upgrade_permissions(conn):
        # La reserva de escritura cubre tanto los perfiles como todas las excepciones.
        row = conn.execute('SELECT profiles FROM management_state WHERE id=1').fetchone()
        fallback = {}
        if row:
            profiles = json.loads(row['profiles'])
            upgrade_catalog(profiles)
            index = {profile['id']: profile for profile in profiles}
            if 'viewer' in index:
                fallback = preserved_overrides(index['viewer'], {})
            for metadata in conn.execute('SELECT subject,profile_id,overrides FROM user_metadata').fetchall():
                profile = index[metadata['profile_id']]
                frozen = preserved_overrides(profile, json.loads(metadata['overrides']))
                if not profile['administrator'] and {'firmware.install', 'gateway.configure'} <= set(
                        effective_permissions(profile, frozen)):
                    conn.execute('INSERT INTO gateway_install_grants VALUES(?)', (metadata['subject'],))
                conn.execute('UPDATE user_metadata SET overrides=? WHERE subject=?',
                             (json.dumps(frozen), metadata['subject']))
            conn.execute('UPDATE management_state SET profiles=?,revision=revision+1 WHERE id=1',
                         (json.dumps(profiles),))
        # Las cuentas anteriores sin metadatos conservan el acceso de consulta original.
        conn.execute('INSERT INTO permission_catalog VALUES(1,?)', (json.dumps(fallback),))

    @contextmanager
    def connection(self, write=False):
        try:
            with closing(sqlite3.connect(self.filename, timeout=0.75 if write else 20)) as conn, conn:
                conn.row_factory = sqlite3.Row
                if write:
                    self.begin_write(conn)
                yield conn
        except sqlite3.Error:
            raise ApiError(503, 'user_store_unavailable') from None

    @classmethod
    def begin_write(cls, conn):
        # Se espera a los lectores antes de cambiar roles o sesiones en Keycloak.
        # Solo se repite la reserva, nunca una operación enviada al proveedor.
        for attempt in range(cls._WRITE_ATTEMPTS):
            try:
                conn.execute('BEGIN EXCLUSIVE')
                return
            except sqlite3.OperationalError as error:
                code = getattr(error, 'sqlite_errorcode', 0) & 0xff
                if code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or attempt + 1 == cls._WRITE_ATTEMPTS:
                    raise
                time.sleep(0.25)

    @staticmethod
    def state(conn, *, allow_pending=False):
        row = conn.execute('''SELECT m.*, s.issuer, s.sessions FROM management_state m
            LEFT JOIN authority_sync s ON s.id=m.id WHERE m.id=1''').fetchone()
        state = dict(revision=row['revision'], profiles=json.loads(row['profiles']), policy=json.loads(row['policy']))
        if row['issuer'] is not None:
            if not allow_pending:
                raise ApiError(503, 'user_store_unavailable')
            state['pending'] = (row['issuer'], row['sessions'])
        return state

    @staticmethod
    def expect(conn, revision):
        actual = conn.execute('SELECT revision FROM management_state WHERE id=1').fetchone()[0]
        if type(revision) is not int or revision != actual:
            raise ApiError(409, 'user_revision_conflict')

    @staticmethod
    def changed(conn, actor, action, target, deployment_id):
        conn.execute('UPDATE management_state SET revision=revision+1 WHERE id=1')
        conn.execute('INSERT INTO management_audit(occurred_at,actor,action,target,deployment_id) VALUES(?,?,?,?,?)',
                     (time.time(), actor, action, target, deployment_id))

    def complete_deletion(self, conn, intent):
        subject = intent['subject']
        conn.execute('DELETE FROM gateway_install_grants WHERE subject=?', (subject,))
        conn.execute('DELETE FROM account_creations WHERE issuer=? AND subject=?', (intent['issuer'], subject))
        conn.execute('DELETE FROM user_metadata WHERE subject=?', (subject,))
        conn.executemany('INSERT INTO account_cleanup VALUES(?,?,?,?)',
                         [(str(uuid.uuid4()), intent['issuer'], deployment, subject)
                          for deployment in json.loads(intent['recipients'])])
        self.changed(conn, intent['actor'], 'delete', subject, intent['deployment_id'])
        conn.execute('UPDATE account_deletions SET recipients=NULL WHERE request_id=?', (intent['request_id'],))

    @staticmethod
    def history(conn, deployment_id, include_unscoped, actions, limit):
        placeholders = ','.join('?' for _ in actions)
        columns = 'SELECT id,occurred_at,actor,action,target FROM management_audit'
        query = f'{columns} WHERE deployment_id=? AND action IN ({placeholders})'
        parameters = (deployment_id, *actions)
        if include_unscoped:
            # Se combinan los dos recorridos ordenados del índice antes de aplicar el límite.
            query += f' UNION ALL {columns} WHERE deployment_id IS NULL AND action IN ({placeholders})'
            parameters += tuple(actions)
        return conn.execute(query + ' ORDER BY occurred_at DESC,id DESC LIMIT ?', (*parameters, limit)).fetchall()

    @staticmethod
    def recent_action(conn, actor, action, seconds):
        return conn.execute('''SELECT 1 FROM management_audit
            WHERE actor=? AND action=? AND occurred_at>? LIMIT 1''',
                            (actor, action, time.time() - seconds)).fetchone() is not None

    @staticmethod
    def metadata(conn, subject, administrator=False):
        row = conn.execute('SELECT * FROM user_metadata WHERE subject=?', (subject,)).fetchone()
        if row is None:
            fallback = {} if administrator else json.loads(conn.execute(
                'SELECT fallback FROM permission_catalog WHERE id=1').fetchone()[0])
            return dict(profileId='administrator' if administrator else 'viewer', overrides=fallback,
                        factorRequirement='inherit', photo='', preferences={'theme':'system','timezone':'UTC'},
                        initialDelivery=None, resetEmailStatus=None)
        return dict(profileId=row['profile_id'], overrides=json.loads(row['overrides']),
                    factorRequirement=row['factor_requirement'], photo=row['photo'],
                    preferences=json.loads(row['preferences']), initialDelivery=row['initial_delivery'],
                    resetEmailStatus=row['reset_email_status'])

    @staticmethod
    def save(conn, subject, data):
        conn.execute('''INSERT INTO user_metadata VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(subject) DO UPDATE SET profile_id=excluded.profile_id, overrides=excluded.overrides,
            factor_requirement=excluded.factor_requirement, photo=excluded.photo, preferences=excluded.preferences,
            initial_delivery=excluded.initial_delivery, reset_email_status=excluded.reset_email_status''',
            (subject, data['profileId'], json.dumps(data['overrides']), data['factorRequirement'], data.get('photo',''),
             json.dumps(data.get('preferences', {'theme':'system','timezone':'UTC'})),
             data.get('initialDelivery'), data.get('resetEmailStatus')))

    def recovery_allowed(self, bucket):
        now = time.time()
        with self.connection(write=True) as conn:
            conn.execute('DELETE FROM recovery_limits WHERE started_at<?', (now-3600,))
            row = conn.execute('SELECT * FROM recovery_limits WHERE bucket=?', (bucket,)).fetchone()
            if row and row['attempts'] >= 20:
                return False
            conn.execute('INSERT INTO recovery_limits VALUES(?,?,1) ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1', (bucket,now))
            return True
