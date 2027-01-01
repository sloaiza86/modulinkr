"""Acceso inicial del Gateway y código temporal compartido con consola y OLED."""

from argparse import ArgumentParser
from contextlib import closing, contextmanager
import fcntl
from hashlib import sha256
import hmac
from ipaddress import IPv4Address
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import stat
import time
from urllib.parse import urlsplit

from protocol import valid_oled_locale


CODE_LIFETIME = 15 * 60
SESSION_LIFETIME = 60 * 60
ATTEMPT_LIMIT = 6
PLATFORMS = frozenset(('native', 'container'))
CODE_PATTERN = re.compile(r'[0-9]{8}\Z')
TOKEN_PATTERN = re.compile(r'[A-Za-z0-9_-]{43}\Z')
DEFAULT_IDENTITY = '/var/lib/modulinkr-web/identity.json'


class SetupError(ValueError):
    pass


def restore_jobs_directory():
    identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    return identity.parent / 'backups/jobs'


def open_restore_lock(directory, mode, *, create=False):
    flags = os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
    descriptor = os.open(directory / 'restore.lock', flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise SetupError('backup_storage_unavailable')
        fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
        return os.fdopen(descriptor, 'rb')
    except BaseException:
        os.close(descriptor)
        raise


@contextmanager
def runtime_write_access(*, exclusive=False):
    jobs = restore_jobs_directory()
    try:
        jobs.parent.parent.lstat()
    except FileNotFoundError:
        # La instalación de solo comunicaciones no tiene visor ni restaurador.
        yield True
        return
    except OSError:
        yield False
        return

    try:
        for directory in (jobs.parent, jobs):
            try:
                directory.mkdir(mode=0o700)
            except FileExistsError:
                pass
            else:
                parent = os.open(directory.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(parent)
                finally:
                    os.close(parent)
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise SetupError('backup_storage_unavailable')
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        lock = open_restore_lock(jobs, mode, create=True)
    except (OSError, SetupError):
        yield False
        return
    with lock:
        yield True


def https_origin(value):
    if not isinstance(value, str):
        raise ValueError('setup_origin_invalid')
    try:
        url = urlsplit(value)
        if (url.scheme != 'https' or not url.hostname or url.username is not None
                or url.path or url.query or url.fragment or url.port == 0
                or not re.fullmatch(r'[a-z0-9.\[\]:-]+', url.netloc)
                or value != f'https://{url.netloc}'):
            raise ValueError
    except ValueError:
        raise ValueError('setup_origin_invalid') from None
    return value


def ipv4_https_origin(value):
    origin = https_origin(value)
    parsed = urlsplit(origin)
    try:
        address = IPv4Address(parsed.hostname)
        if (address.is_unspecified or address.is_multicast or address.is_link_local
                or address == IPv4Address('255.255.255.255')):
            raise ValueError
    except ValueError:
        raise ValueError('setup_origin_invalid') from None
    return f'https://{address}:{parsed.port}' if parsed.port not in (None, 443) else f'https://{address}'


def viewer_origin(value):
    """Normaliza el origen del visor ya configurado. El arranque conserva su IPv4."""
    origin = https_origin(value)
    parsed = urlsplit(origin)
    host = parsed.hostname
    if re.fullmatch(r'[0-9.]+', host):
        return ipv4_https_origin(origin)
    from setup_tls import normalize_host
    if ('.' not in host or host.endswith('.localhost') or re.fullmatch(r'[0-9]+|0x[0-9a-f]*', host.rsplit('.', 1)[1])
            or normalize_host(host) != host or parsed.netloc.endswith(':')):
        raise ValueError('setup_origin_invalid')
    return 'https://' + host + (f':{parsed.port}' if parsed.port not in (443, None) else '')


def management_addresses():
    """IPv4 de administración explícitas, validadas antes de usarlas como SAN o autoridad."""
    value = os.environ.get('MODULINKR_MANAGEMENT_IPV4', '')
    addresses = []
    for item in value.split(',') if value else ():
        address = IPv4Address(item.strip())
        if (address.is_loopback or address.is_reserved or address.is_unspecified or address.is_multicast
                or address.is_link_local or address.packed[0] == 0):
            raise ValueError('setup_origin_invalid')
        if str(address) not in addresses:
            addresses.append(str(address))
    return tuple(addresses)


def physical_addresses(interfaces=None):
    """Una dirección principal por interfaz con enlace, primero las de Ethernet."""
    if interfaces is None:
        from bacnet_network import HostNetworkError, host_network
        try:
            interfaces = host_network()
        except HostNetworkError:
            return ()
    return tuple(dict.fromkeys(row['addresses'][0]['address']
                               for kind in ('ethernet', 'wifi') for row in interfaces
                               if row['kind'] == kind and row['connected'] and row['addresses']))


def management_origins(primary):
    parsed = urlsplit(https_origin(primary))
    suffix = f':{parsed.port}' if parsed.port not in (443, None) else ''
    hosts = [parsed.hostname, *management_addresses()]
    provisioned = os.environ.get('MODULINKR_SETUP_ORIGIN')
    if provisioned:
        initial = urlsplit(ipv4_https_origin(provisioned))
        if (initial.port or 443) == (parsed.port or 443):
            hosts.append(initial.hostname)
    return tuple(dict.fromkeys(f'https://{host}{suffix}' for host in hosts))


def display_origin(primary, addresses):
    origins = management_origins(primary)
    return next((origin for address in addresses for origin in origins if urlsplit(origin).hostname == address), None)


def request_origin(request, primary):
    """La autoridad HTTPS de cada petición determina el único origen admisible."""
    if request.url.scheme != 'https':
        return None
    hosts = request.headers.getlist('host')
    state = getattr(getattr(request, 'scope', {}).get('app'), 'state', None)
    change = getattr(state, 'viewer_address', None)
    origins = change.origins(primary) if change else management_origins(primary)
    for origin in origins:
        authority = urlsplit(origin).netloc
        if hosts == [authority] or (':' not in authority and hosts == [authority + ':443']):
            return origin
    return None


def configured():
    directory = os.environ.get('MODULINKR_SETUP_DIRECTORY')
    platform = os.environ.get('MODULINKR_SETUP_PLATFORM')
    identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    if not directory or platform not in PLATFORMS or os.path.lexists(identity):
        return None
    root = Path(directory)
    if not root.is_absolute():
        return None
    try:
        origin = ipv4_https_origin(os.environ.get('MODULINKR_SETUP_ORIGIN'))
    except ValueError:
        return None
    return SetupState(root), origin, platform


def _digest(token):
    return sha256(token.encode('ascii')).hexdigest()


class SetupState:
    def __init__(self, directory, *, clock=None):
        self.directory = Path(directory)
        self.path = self.directory / 'access.db'
        self.clock = clock or time.time

    def _connect(self, *, create=False):
        try:
            owner = self.directory.lstat()
        except FileNotFoundError:
            raise SetupError('setup_storage_unavailable') from None
        if (not stat.S_ISDIR(owner.st_mode) or owner.st_uid != os.geteuid()
                or owner.st_mode & 0o077):
            raise SetupError('setup_storage_unavailable')

        if create:
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        try:
            file = self.path.lstat()
        except FileNotFoundError:
            raise SetupError('setup_code_required') from None
        if (not stat.S_ISREG(file.st_mode) or file.st_uid != os.geteuid()
                or file.st_mode & 0o077 or file.st_nlink != 1):
            raise SetupError('setup_storage_unavailable')
        connection = sqlite3.connect(self.path, timeout=3)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _write(self, *, create=False):
        with closing(self._connect(create=create)) as connection, connection:
            connection.execute('BEGIN IMMEDIATE')
            if create:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS setup_access (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        code TEXT, code_issued REAL, code_expires REAL, attempts INTEGER NOT NULL,
                        token_hash TEXT, session_issued REAL, session_expires REAL, locale TEXT,
                        completed INTEGER NOT NULL, welcome_digest TEXT
                    )
                """)
                connection.execute('INSERT OR IGNORE INTO setup_access (id, attempts, completed) VALUES (1, 0, 0)')
            yield connection

    def _state(self, connection):
        try:
            row = connection.execute('SELECT * FROM setup_access WHERE id = 1').fetchone()
        except sqlite3.OperationalError as error:
            if 'no such table: setup_access' in str(error):
                raise SetupError('setup_code_required') from None
            raise
        if row is None:
            raise SetupError('setup_code_required')
        return row

    @staticmethod
    def _code_active(row, now):
        return (not row['completed'] and row['code'] and row['attempts'] < ATTEMPT_LIMIT
                and row['code_issued'] <= now < row['code_expires'])

    @staticmethod
    def _session_active(row, now):
        return (not row['completed'] and row['token_hash']
                and row['session_issued'] <= now < row['session_expires'])

    @staticmethod
    def _welcome_digest(row):
        return row['welcome_digest'] if 'welcome_digest' in row.keys() and not row['completed'] else None

    def prepare_welcome(self, token, identity_digest):
        """Retira el acceso de instalación y conserva solo la bienvenida de la identidad verificada."""
        if not re.fullmatch(r'[0-9a-f]{64}', identity_digest):
            raise SetupError('setup_request_invalid')
        with self._write() as connection:
            row = self._state(connection)
            self._require_session(row, token)
            if 'welcome_digest' not in row.keys():
                connection.execute('ALTER TABLE setup_access ADD COLUMN welcome_digest TEXT')
            connection.execute("""
                UPDATE setup_access SET welcome_digest = ?, code = NULL, code_issued = NULL,
                code_expires = NULL, token_hash = NULL, session_issued = NULL, session_expires = NULL
                WHERE id = 1
            """, (identity_digest,))

    def welcome(self):
        with closing(self._connect()) as connection:
            row = self._state(connection)
            digest = self._welcome_digest(row)
            return (row['locale'], digest) if digest else None

    def finish_welcome(self, identity_digest):
        with self._write() as connection:
            digest = self._welcome_digest(self._state(connection))
            if not digest or not hmac.compare_digest(digest, identity_digest):
                raise SetupError('setup_activation_required')
            connection.execute('UPDATE setup_access SET completed = 1, welcome_digest = NULL WHERE id = 1')

    def issue(self, *, renew=False):
        with self._write(create=True) as connection:
            row = self._state(connection)
            now = self.clock()
            if row['completed']:
                raise SetupError('setup_closed')
            if self._welcome_digest(row) or (not renew and self._session_active(row, now)):
                raise SetupError('setup_session_active')
            if not renew and self._code_active(row, now):
                return row['code']
            return self._issue_code(connection, now)

    @staticmethod
    def _issue_code(connection, now):
        code = f'{secrets.randbelow(100_000_000):08d}'
        connection.execute("""
            UPDATE setup_access SET code = ?, code_issued = ?, code_expires = ?, attempts = 0,
            token_hash = NULL, session_issued = NULL, session_expires = NULL WHERE id = 1
        """, (code, now, now + CODE_LIFETIME))
        return code

    def display(self):
        return self.display_status()[0]

    def display_status(self):
        with closing(self._connect()) as connection:
            row = self._state(connection)
            now = self.clock()
            if self._code_active(row, now):
                return (row['code'], math.ceil(row['code_expires'] - now)), False
            return None, bool(self._welcome_digest(row) or self._session_active(row, now))

    def completed(self):
        with closing(self._connect()) as connection:
            return bool(self._state(connection)['completed'])

    def redeem(self, code, locale):
        if (not isinstance(code, str) or not CODE_PATTERN.fullmatch(code)
                or not valid_oled_locale(locale)):
            raise SetupError('setup_request_invalid')
        with self._write() as connection:
            row = self._state(connection)
            now = self.clock()
            if row['completed']:
                raise SetupError('setup_closed')
            if not self._code_active(row, now):
                raise SetupError('setup_code_required')
            if hmac.compare_digest(code, row['code']):
                token = secrets.token_urlsafe(32)
                connection.execute("""
                    UPDATE setup_access SET code = NULL, token_hash = ?, session_issued = ?,
                    session_expires = ?, locale = ? WHERE id = 1
                """, (_digest(token), now, now + SESSION_LIFETIME, locale))
                return token
            connection.execute("""
                UPDATE setup_access SET attempts = attempts + 1,
                code = CASE WHEN attempts + 1 >= ? THEN NULL ELSE code END WHERE id = 1
            """, (ATTEMPT_LIMIT,))
        raise SetupError('setup_code_invalid')

    def session(self, token):
        with closing(self._connect()) as connection:
            return self._require_session(self._state(connection), token)

    def select_locale(self, token, locale):
        if not valid_oled_locale(locale):
            raise SetupError('setup_request_invalid')
        with self._write() as connection:
            self._require_session(self._state(connection), token)
            connection.execute('UPDATE setup_access SET locale = ? WHERE id = 1', (locale,))

    @contextmanager
    def _host_trust(self, token):
        with self._write() as connection:
            self._require_session(self._state(connection), token)
            connection.execute('CREATE TABLE IF NOT EXISTS setup_ssh_hosts (host TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)')
            yield connection

    @staticmethod
    def _host_fingerprint(connection, host):
        row = connection.execute('SELECT fingerprint FROM setup_ssh_hosts WHERE host = ?', (host,)).fetchone()
        return row['fingerprint'] if row else None

    def ssh_fingerprint(self, token, host):
        with self._host_trust(token) as connection:
            return self._host_fingerprint(connection, host)

    def trust_ssh_host(self, token, host, fingerprint, *, verified):
        with self._host_trust(token) as connection:
            previous = self._host_fingerprint(connection, host)
            if previous and previous != fingerprint and not verified:
                raise SetupError('setup_host_changed')
            connection.execute('INSERT OR REPLACE INTO setup_ssh_hosts (host, fingerprint) VALUES (?, ?)',
                               (host, fingerprint))

    def finish(self, token, *, restore_receipt=None):
        with self._write() as connection:
            locale = self._require_session(self._state(connection), token)
            if restore_receipt is not None:
                job_id, identity_digest = restore_receipt
                if not re.fullmatch(r'[0-9a-f]{32}', job_id) or not re.fullmatch(r'[0-9a-f]{64}', identity_digest):
                    raise SetupError('setup_request_invalid')
                connection.execute('''CREATE TABLE IF NOT EXISTS setup_restore_completion (
                    id INTEGER PRIMARY KEY CHECK(id=1), job_id TEXT NOT NULL, identity_digest TEXT NOT NULL
                )''')
                connection.execute('INSERT INTO setup_restore_completion VALUES (1,?,?)', (job_id, identity_digest))
            connection.execute("""
                UPDATE setup_access SET completed = 1, code = NULL, token_hash = NULL,
                code_issued = NULL, code_expires = NULL, session_issued = NULL, session_expires = NULL
                WHERE id = 1
            """)
            return locale

    def restore_completed(self, job_id, identity_digest):
        with closing(self._connect()) as connection:
            if not self._state(connection)['completed']:
                return False
            if not connection.execute("SELECT 1 FROM sqlite_schema WHERE name='setup_restore_completion' AND type='table'").fetchone():
                return False
            return connection.execute('''SELECT 1 FROM setup_restore_completion
                WHERE id=1 AND job_id=? AND identity_digest=?''', (job_id, identity_digest)).fetchone() is not None

    def _require_session(self, row, token):
        if (not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token)
                or not self._session_active(row, self.clock())
                or not hmac.compare_digest(_digest(token), row['token_hash'])):
            raise SetupError('setup_session_required')
        return row['locale']


def main():
    parser = ArgumentParser()
    parser.add_argument('--renew', action='store_true')
    parser.add_argument('--boot', action='store_true')
    args = parser.parse_args()
    current = configured()
    if current is None:
        parser.exit(1, 'setup_unavailable\n')
    state, origin, _ = current
    certificate = os.environ.get('MODULINKR_VIEWER_TRUST_CERT') or os.environ.get('MODULINKR_WEB_CERT')
    try:
        if not certificate:
            raise SetupError('setup_certificate_unavailable')
        public = Path(certificate).read_text(encoding='ascii').split('-----END CERTIFICATE-----', 1)[0]
        digest = sha256(ssl.PEM_cert_to_DER_cert(public + '-----END CERTIFICATE-----')).hexdigest()
        code = state.issue(renew=args.renew)
    except (OSError, ValueError, sqlite3.Error) as error:
        reason = str(error) if isinstance(error, SetupError) else 'setup_storage_unavailable'
        if args.boot and reason in {'setup_session_active', 'setup_closed'}:
            return
        parser.exit(1, f'{reason}\n')
    print(f'URL {origin}/setup')
    print(f'TLS SHA-256 {digest}')
    print(f'CODE {code}')


if __name__ == '__main__':
    main()
