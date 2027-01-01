"""Historial privado del chat y confirmaciones de un solo uso."""
from __future__ import annotations

from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from assistant_sessions import SessionError
from assistant_identity import source_digest, sqlite_origin

MAX_CHATS = 60
MAX_TURNS = 80
CONFIRM_SECONDS = 90


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def digest(session, token):
    return hashlib.sha256(session + token.encode('ascii')).hexdigest()


class Conversations:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self.transaction() as db:
            source = None
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if {'chats', 'turns', 'schedules', 'report_runs'} <= tables:
                    source = source_digest(self.path)
                db.execute("PRAGMA user_version=1")
            prefix = sqlite_origin(db, 'chat', (
                "SELECT * FROM chats WHERE length(actor)=64 ORDER BY id",
                "SELECT * FROM turns WHERE chat IN (SELECT id FROM chats WHERE length(actor)=64) ORDER BY chat,revision",
                "SELECT * FROM schedules WHERE length(actor)=64 ORDER BY id",
                "SELECT * FROM report_runs WHERE schedule IN (SELECT id FROM schedules WHERE length(actor)=64) "
                "ORDER BY schedule,due",
            ), source)
            if prefix:
                db.execute("UPDATE chats SET actor=? || actor WHERE length(actor)=64", (prefix,))
                # Si ya se ha programado el mismo informe, no se duplica su ejecución.
                db.execute("UPDATE OR IGNORE schedules SET actor=? || actor WHERE length(actor)=64", (prefix,))
            # executescript confirmaría la migración antes de terminar el esquema.
            for statement in (
                """CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY, actor TEXT NOT NULL, updated REAL NOT NULL,
                    title TEXT NOT NULL, access INTEGER NOT NULL, revision INTEGER NOT NULL)""",
                """CREATE INDEX IF NOT EXISTS private_chats ON chats(actor,updated DESC)""",
                """CREATE TABLE IF NOT EXISTS turns (
                    chat TEXT REFERENCES chats(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL, turn TEXT NOT NULL, PRIMARY KEY(chat,revision))""",
                """CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY, actor TEXT NOT NULL, point TEXT NOT NULL, label TEXT NOT NULL,
                    frequency TEXT NOT NULL, zone TEXT NOT NULL, hour INTEGER NOT NULL,
                    due INTEGER NOT NULL, claimed REAL, UNIQUE(actor,point,frequency,zone,hour))""",
                """CREATE INDEX IF NOT EXISTS scheduled_reports_due ON schedules(due)""",
                """CREATE TABLE IF NOT EXISTS report_runs (
                    schedule TEXT REFERENCES schedules(id) ON DELETE CASCADE,
                    due INTEGER NOT NULL, result TEXT NOT NULL, PRIMARY KEY(schedule,due))""",
                """CREATE TABLE IF NOT EXISTS drafts (
                    chat TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
                    owner TEXT NOT NULL, expires REAL NOT NULL, workflow TEXT NOT NULL)""",
                """CREATE TABLE IF NOT EXISTS proposals (
                    chat TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
                    digest TEXT NOT NULL, expires REAL NOT NULL, target TEXT NOT NULL)""",
            ):
                db.execute(statement)
        os.chmod(self.path, 0o600)

    @contextmanager
    def transaction(self, *, write=True):
        with closing(sqlite3.connect(self.path, timeout=4)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            if not write:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def _chat(db, actor, level, chat, revision=None):
        row = db.execute("SELECT id,title,revision,updated FROM chats WHERE actor=? AND access<=? AND id=?",
                         (actor, level, chat)).fetchone()
        if row is None:
            raise SessionError("chat_not_found", 404)
        if revision is not None and row["revision"] != revision:
            raise SessionError("chat_changed")
        return dict(row)

    def history(self, actor, level):
        with self.transaction(write=False) as db:
            return [dict(row) for row in db.execute(
                "SELECT id,title,updated FROM chats WHERE actor=? AND access<=? ORDER BY updated DESC LIMIT ?",
                (actor, level, MAX_CHATS))]

    def read(self, actor, level, chat, revision=None):
        with self.transaction(write=False) as db:
            result = self._chat(db, actor, level, chat, revision)
            result["turns"] = [json.loads(row[0]) for row in db.execute(
                "SELECT turn FROM turns WHERE chat=? ORDER BY revision", (chat,))]
            return result

    def draft(self, actor, level, session, chat, revision):
        with self.transaction(write=False) as db:
            self._chat(db, actor, level, chat, revision)
            row = db.execute("SELECT owner,expires,workflow FROM drafts WHERE chat=?", (chat,)).fetchone()
            if not row or row[1] <= time.time() or not secrets.compare_digest(row[0], digest(session, chat)):
                raise SessionError("chat_expired")
            return json.loads(row[2])

    def claim_equipment(self, actor, level, session, chat, revision, signature):
        with self.transaction() as db:
            self._chat(db, actor, level, chat, revision)
            row = db.execute("SELECT owner,expires,workflow FROM drafts WHERE chat=?", (chat,)).fetchone()
            if (not row or row[1] <= time.time() or not secrets.compare_digest(row[0], digest(session, chat))
                    or not secrets.compare_digest(signature, json.loads(row[2])['signature'])):
                raise SessionError("chat_expired")
            db.execute("DELETE FROM drafts WHERE chat=?", (chat,))
            # La confirmación del navegador no demuestra que el equipo haya aplicado el cambio.
            turn = json.loads(db.execute("SELECT turn FROM turns WHERE chat=? AND revision=?",
                                         (chat, revision)).fetchone()[0])
            turn['answer']['kind'] = 'native'
            db.execute("UPDATE turns SET turn=? WHERE chat=? AND revision=?", (encoded(turn), chat, revision))

    def append(self, actor, level, session, chat, revision, turn, required=0, target=None, *, replace=False):
        now = time.time()
        with self.transaction() as db:
            if required > level:
                raise SessionError("chat_forbidden", 403)
            if chat:
                self._chat(db, actor, level, chat, revision)
            elif revision:
                raise SessionError("chat_changed")
            else:
                chat = secrets.token_hex(16)
                db.execute("INSERT INTO chats VALUES(?,?,?,?,?,0)",
                           (chat, actor, now, turn["question"][:110], required))
            if replace:
                db.execute("DELETE FROM turns WHERE chat=? AND revision=?", (chat, revision))
            revision += 1
            turn.update(at=now, revision=revision)
            db.execute("UPDATE chats SET updated=?, revision=?, access=max(access,?) WHERE id=?",
                       (now, revision, required, chat))
            db.execute("DELETE FROM drafts WHERE chat=? OR expires<=?", (chat, now))
            answer = turn["answer"]
            live = answer.pop("_live", None)
            state = answer.pop("_workflow", None)
            if state is not None:
                draft = dict(state=state, signature=answer.pop("_signature"))
                db.execute("INSERT INTO drafts VALUES(?,?,?,?)", (chat, digest(session, chat),
                           state['created'] + 1800, encoded(draft)))
            db.execute("INSERT INTO turns VALUES(?,?,?)", (chat, revision, encoded(turn)))
            db.execute("DELETE FROM turns WHERE chat=? AND revision<=?", (chat, revision - MAX_TURNS))
            db.execute("DELETE FROM chats WHERE id IN (SELECT id FROM chats WHERE actor=? "
                       "ORDER BY updated DESC LIMIT -1 OFFSET ?)", (actor, MAX_CHATS))
            db.execute("DELETE FROM proposals WHERE chat=? OR expires<=?", (chat, now))
            # El historial no contiene la capacidad de confirmar ni el destino técnico.
            reply = {"id": chat, "revision": revision, "turn": turn}
            if live is not None:
                reply["form"] = live
            if target:
                token = secrets.token_urlsafe(32)
                db.execute("INSERT INTO proposals VALUES(?,?,?,?)",
                           (chat, digest(session, token), now + CONFIRM_SECONDS, encoded(target)))
                reply["confirmation"] = token
                reply["expires_in"] = CONFIRM_SECONDS
            return reply

    def consume(self, actor, level, session, chat, revision, token, cancel, *, workflow=False):
        with self.transaction() as db:
            self._chat(db, actor, level, chat, revision)
            row = db.execute("SELECT digest,expires,target FROM proposals WHERE chat=?", (chat,)).fetchone()
            if (not row or row[1] <= time.time() or
                    not secrets.compare_digest(row[0], digest(session, token))):
                raise SessionError("chat_expired")
            target = json.loads(row[2])
            if ("workflow" in target) != workflow:
                raise SessionError("chat_changed")
            db.execute("DELETE FROM proposals WHERE chat=?", (chat,))
            turn = json.loads(db.execute("SELECT turn FROM turns WHERE chat=? AND revision=?",
                                         (chat, revision)).fetchone()[0])
            turn["answer"]["kind"] = "cancelled" if cancel else "unconfirmed"
            db.execute("UPDATE turns SET turn=? WHERE chat=? AND revision=?", (encoded(turn), chat, revision))
            return turn, target

    def update(self, actor, level, chat, turn, previous):
        with self.transaction() as db:
            self._chat(db, actor, level, chat)
            # Una consulta de estado que termina tarde no puede borrar un resultado posterior.
            db.execute("UPDATE turns SET turn=? WHERE chat=? AND revision=? AND turn=?",
                       (encoded(turn), chat, turn["revision"], previous))
