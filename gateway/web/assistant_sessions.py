"""Sesiones privadas, recuperación y publicación atómica de cada fase."""
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from assistant_catalog_v3 import AnalysisError
from assistant_identity import digest, source_digest, sqlite_origin
from modbus_ai_provider import ProviderQuotaError

TTL = 86400
ACTIVE = {"queued", "running"}
CATALOG_PHASES = ("catalog", "catalog_review")


class SessionError(ValueError):
    def __init__(self, code, status=409):
        self.code, self.status = code, status
        super().__init__(code)


def event(code, details=None):
    return {"id": secrets.token_hex(6), "code": code, "at": time.time(), "details": details or {}}


class Sessions:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.worker = threading.Lock()
        self.interrupted = set()
        with self.lock, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            source = None
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone():
                    source = source_digest(self.path)
                    db.execute("ALTER TABLE sessions RENAME TO unattributed_sessions")
                db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, owner TEXT NOT NULL, updated REAL NOT NULL, payload TEXT NOT NULL, manual BLOB)")
            prefix = sqlite_origin(db, "catalog", ("SELECT * FROM unattributed_sessions ORDER BY id",), source)
            if prefix:
                db.create_function("subject_digest", 1, digest)
                db.execute("INSERT INTO sessions SELECT id,? || subject_digest(owner),updated,payload,manual "
                           "FROM unattributed_sessions", (prefix,))
                db.execute("DROP TABLE unattributed_sessions")
            for sid, payload in db.execute("SELECT id, payload FROM sessions"):
                doc = json.loads(payload)
                if doc["phase"] in CATALOG_PHASES and doc["status"] in ACTIVE:
                    doc.update(status="failed", error="execution_interrupted", run=None, revision=doc["revision"] + 1)
                    doc["events"].append(event("execution_interrupted"))
                    self.save(db, doc)
            self.clean(db)
        os.chmod(self.path, 0o600)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.execute("PRAGMA secure_delete=ON")
            return db
        except BaseException:
            db.close()
            raise

    def clean(self, db):
        cutoff = time.time() - TTL
        if db.execute("SELECT 1 FROM sessions WHERE updated < ? LIMIT 1", (cutoff,)).fetchone():
            db.execute("DELETE FROM sessions WHERE updated < ?", (cutoff,))

    def purge(self):
        with self.lock, closing(self.connect()) as db, db:
            self.clean(db)

    def save(self, db, doc):
        doc["updated"] = time.time()
        doc["events"] = doc["events"][-240:]
        db.execute("UPDATE sessions SET updated=?,payload=? WHERE id=?", (doc["updated"], json.dumps(doc, ensure_ascii=False, allow_nan=False), doc["id"]))

    def load(self, db, sid, owner):
        row = db.execute("SELECT updated,payload FROM sessions WHERE id=? AND owner=?", (sid, owner)).fetchone()
        if not row:
            raise SessionError("session_not_found", 404)
        if row[0] < time.time() - TTL:
            raise SessionError("session_expired", 410)
        doc = json.loads(row[1])
        if doc["phase"] not in CATALOG_PHASES:
            raise SessionError("session_not_found", 404)
        if doc.get("run") in self.interrupted and not db.in_transaction:
            # La ejecución ya terminó. Solo se recupera el registro local.
            run = doc["run"]
            doc.update(status="failed", error="execution_interrupted", run=None, revision=doc["revision"] + 1)
            doc["events"].append(event("execution_interrupted"))
            with db:
                self.save(db, doc)
            self.interrupted.discard(run)
        return doc

    def create(self, owner, name, manual, draft_id, device_key):
        with self.lock, closing(self.connect()) as db, db:
            self.clean(db)
            count, owned = db.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN owner=? THEN 1 END) FROM sessions "
                "WHERE json_extract(payload, '$.phase') IN (?, ?)", (owner, *CATALOG_PHASES)
            ).fetchone()
            if count >= 32 or owned >= 8:
                raise SessionError("session_limit", 429)
            sid = secrets.token_urlsafe(18)
            doc = {"id": sid, "status": "awaiting_input", "phase": "catalog", "revision": 1,
                   "run": None, "updated": time.time(), "error": None, "identity": {"model": name},
                   "draft_id": draft_id, "device_key": device_key, "events": [event("session_created")]}
            db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (sid, owner, doc["updated"], json.dumps(doc), manual))
            return doc

    def read(self, sid, owner):
        with self.lock, closing(self.connect()) as db:
            return self.load(db, sid, owner)

    def direct_result(self, sid, owner):
        with self.lock, closing(self.connect()) as db:
            doc = self.load(db, sid, owner)
            if not doc.get("direct_catalog"):
                raise SessionError("catalog_not_ready")
            if not doc["direct_catalog"].get("coordinates_checked"):
                for row in doc["direct_catalog"]["entries"]:
                    row["issue"] = row.get("issue") or "address_unconfirmed"
            return doc

    def catalog_manual(self, sid, owner):
        with self.lock, closing(self.connect()) as db:
            result = db.execute("SELECT manual FROM sessions WHERE id=? AND owner=?", (sid, owner)).fetchone()
            if not result:
                raise SessionError("session_not_found", 404)
            return result[0]

    def update(self, sid, owner, revision, change):
        with self.lock, closing(self.connect()) as db, db:
            doc = self.load(db, sid, owner)
            if revision != doc["revision"]:
                raise SessionError("session_changed")
            change(doc)
            doc["revision"] += 1
            self.save(db, doc)
            return doc

    def discard(self, sid, owner, revision):
        with self.lock, closing(self.connect()) as db, db:
            doc = self.load(db, sid, owner)
            if doc["revision"] != revision:
                raise SessionError("session_changed")
            db.execute("DELETE FROM sessions WHERE id=? AND owner=?", (sid, owner))

    def start(self, sid, owner, revision, phase, execute):
        if not self.worker.acquire(blocking=False):
            raise SessionError("analysis_busy")
        run = secrets.token_urlsafe(12)
        def begin(doc):
            if doc["status"] in ACTIVE:
                raise SessionError("analysis_busy")
            if phase not in CATALOG_PHASES:
                raise ValueError("invalid_catalog_phase")
            if phase == "catalog_review" and not doc.get("direct_catalog"):
                raise SessionError("catalog_not_ready")
            doc.update(run=run, phase=phase, status="queued", error=None, catalog_started=time.time())
            doc["events"].append(event("phase_queued", {"phase": phase}))
        def access(action=None):
            with self.lock, closing(self.connect()) as db, db:
                doc = self.load(db, sid, owner)
                if doc["run"] != run:
                    raise SessionError("analysis_cancelled")
                if action:
                    action(doc)
                    self.save(db, doc)
                return doc
        def notify(code, details):
            def record(doc):
                doc["events"].append(event(code, details))
            access(record)
        def work():
            try:
                def running(doc):
                    doc["status"] = "running"
                    doc["events"].append(event("phase_started", {"phase": phase}))
                snap = access(running)
                result = execute(snap, notify)
                def finish(doc):
                    doc.update(**result)
                    doc.update(run=None, error=None, revision=doc["revision"] + 1, status="ready")
                    doc["events"].append(event("phase_completed", {"phase": phase}))
                access(finish)
            except SessionError:
                pass
            except Exception as exc:
                code = ("provider_credit_exhausted" if isinstance(exc,ProviderQuotaError) else
                        str(exc) if isinstance(exc, AnalysisError) else "analysis_failed")
                def fail(doc):
                    doc.update(status="failed", error=code, run=None, revision=doc["revision"] + 1)
                    doc["events"].append(event("phase_failed", {"reason": code}))
                try:
                    access(fail)
                except SessionError:
                    pass
                except sqlite3.Error:
                    with self.lock:
                        self.interrupted.add(run)
                    logging.getLogger(__name__).exception("event=analysis.status_unavailable")
            finally:
                self.worker.release()
        try:
            result = self.update(sid, owner, revision, begin)
            threading.Thread(target=work, daemon=True, name="modbus-document-analysis").start()
            return result
        except BaseException:
            self.worker.release()
            raise

