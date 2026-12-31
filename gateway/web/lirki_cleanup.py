"""Limpieza local de la identidad indicada por el Servidor."""
from contextlib import closing, nullcontext
import sqlite3
import time
import uuid

import assistant_api as ai
from assistant_identity import principal
from assistant_sessions import SessionError
import lirki_api


def _delete(path, actor, statements, legacy):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    if path.is_symlink() or not path.is_file():
        raise OSError("invalid_assistant_store")
    with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=rw', uri=True, timeout=4)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA secure_delete=ON')
        db.execute('BEGIN IMMEDIATE')
        if db.execute('PRAGMA user_version').fetchone()[0] != 1:
            raise SessionError('chat_data_unavailable', 503)
        # Una acreditación posterior podría devolver datos apartados al titular.
        # Sin emisor acreditado no se borran ni se da por terminada la orden.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='pending_ai_origin'").fetchone():
            sql, value = legacy
            if db.execute(sql, (value,)).fetchone():
                raise SessionError('chat_data_unavailable', 503)
        for sql in statements:
            db.execute(sql, (actor,))


def _purge_notices(actor):
    import systemapi

    store = systemapi.supervisor.store
    with store.lock:
        previous = store.data
        if any(event.get('recipient') == actor.partition(':')[2]
               for event in previous['meta'].get('unattributed_notifications', ())):
            raise SessionError('chat_data_unavailable', 503)
        events = []
        for item in previous['events']:
            if 'recipient' in item:
                if item.get('recipient') == actor:
                    continue
                if actor in item.get('receipts', {}):
                    receipts = dict(item['receipts'])
                    del receipts[actor]
                    item = dict(item, receipts=receipts)
            events.append(item)
        if events == previous['events']:
            return
        store.data = dict(previous, events=events, meta=dict(previous['meta'], inbox_revision=uuid.uuid4().hex))
        try:
            store.save(time.time())
            if store.storage_error:
                raise OSError('notification_save_failed')
        except BaseException:
            store.data = previous
            raise


def purge_account(issuer: str, subject: str) -> None:
    if not all(isinstance(value, str) and value.strip() for value in (issuer, subject)):
        raise ValueError('invalid_principal')
    actor = principal(issuer, subject)
    # Si hay una consulta activa, la orden queda pendiente hasta que termine.
    with lirki_api.exclusive(actor):
        path = ai.session_path()
        ai.AssistantAccess.close_all(actor)
        # No se abre Sessions para limpiar. Su inicio recupera trabajos de otras cuentas.
        with ai._store_lock, ai._store.lock if ai._store is not None else nullcontext():
            _delete(path, actor, ('DELETE FROM sessions WHERE owner=?',),
                    ('SELECT 1 FROM unattributed_sessions WHERE owner=? LIMIT 1', subject))
        _delete(lirki_api.chat_path(), actor, (
            'DELETE FROM chats WHERE actor=?',
            'DELETE FROM schedules WHERE actor=?',
        ), ('SELECT 1 FROM chats WHERE actor=?1 UNION ALL SELECT 1 FROM schedules WHERE actor=?1 LIMIT 1',
            actor.partition(':')[2]))
        _purge_notices(actor)
