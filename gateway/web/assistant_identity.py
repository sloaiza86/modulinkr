"""Identidad de los datos privados de IA del visor."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading
from weakref import WeakSet


ORIGIN_FILE = Path('/etc/modulinkr-ai/ai-data-origin.json')
ORIGIN_OWNER = 0


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def issuer_prefix(issuer):
    return digest(issuer or '') + ':'


def principal(issuer, subject):
    return issuer_prefix(issuer) + digest(subject)


class AssistantAccess:
    """Vincula los datos del asistente al titular y las confirmaciones a su sesión."""

    _active = WeakSet()
    _lock = threading.Lock()

    def __init__(self, subject, session, issuer=None):
        self.issuer = issuer
        self.actor = principal(issuer, subject)
        self.log_actor = digest(self.actor)
        self.owner = (subject, hashlib.sha256(session.encode()).digest())
        self.closed = False
        with self._lock:
            self._active.add(self)

    def close(self):
        self.closed = True

    @classmethod
    def close_all(cls, actor):
        with cls._lock:
            for access in cls._active:
                if access.actor == actor:
                    access.close()


def original_prefix(kind, fingerprint):
    # La constancia de administración identifica una copia anterior concreta.
    # Ni la identidad actual ni el primer inicio de sesión acreditan su origen.
    try:
        parent = ORIGIN_FILE.parent.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != ORIGIN_OWNER or parent.st_mode & 0o022:
            return None
        fd = os.open(ORIGIN_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != ORIGIN_OWNER
                    or info.st_mode & 0o022 or info.st_size > 4096):
                return None
            proof = json.loads(stream.read())
        issuer = proof['issuer_sha256']
        expected = proof['files'][kind]
        if not all(re.fullmatch('[a-f0-9]{64}', value) for value in (issuer, expected)):
            return None
        return issuer + ':' if fingerprint == expected else None
    except (OSError, KeyError, TypeError, ValueError):
        return None


def source_digest(path):
    if any(os.path.lexists(str(path) + suffix) for suffix in ('-wal', '-journal')):
        return None
    with path.open('rb') as stream:
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
        return result.hexdigest()


def _records_digest(db, queries):
    result = hashlib.sha256()
    for sql in queries:
        result.update(b'table')
        for row in db.execute(sql):
            result.update(b'row')
            for value in row:
                data = value if isinstance(value, bytes) else json.dumps(value).encode()
                result.update(b'b' if isinstance(value, bytes) else b'j')
                result.update(len(data).to_bytes(8, 'big'))
                result.update(data)
    return result.hexdigest()


def sqlite_origin(db, kind, queries, source=None):
    # La prueba puede llegar tras la primera apertura. Se conservan la huella
    # del archivo cerrado y la de las filas apartadas, sin incluir las nuevas.
    if source:
        prefix = original_prefix(kind, source)
        if not prefix:
            db.execute("CREATE TABLE pending_ai_origin (source TEXT NOT NULL, records TEXT NOT NULL)")
            db.execute("INSERT INTO pending_ai_origin VALUES (?,?)", (source, _records_digest(db, queries)))
        return prefix
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending_ai_origin'").fetchone():
        row = db.execute("SELECT source,records FROM pending_ai_origin").fetchone()
        if row:
            prefix = original_prefix(kind, row[0])
            if prefix and _records_digest(db, queries) == row[1]:
                db.execute("DROP TABLE pending_ai_origin")
                return prefix
    return None
