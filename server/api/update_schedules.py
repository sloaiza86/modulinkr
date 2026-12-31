"""Reserva y consumo de una autorización de instalación por el Gateway vigente."""
from contextlib import closing, contextmanager, nullcontext
import os
import sqlite3
import stat

from .errors import ApiError


@contextmanager
def transaction(path, *, poll=None, dispatch=None):
    # Las reservas son estado operativo local. Una restauración no importa tareas
    # de otra instalación ni devuelve vigencia a autorizaciones ya consumidas.
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise OSError('update_schedule_permissions')
        finally:
            os.close(fd)
        with closing(sqlite3.connect(path, timeout=4)) as db, (db if dispatch is None else nullcontext()):
            db.row_factory = sqlite3.Row
            if poll is not None and db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='reservations'").fetchone():
                # Un sondeo solo necesita escribir si hay una reserva que cancelar o vencer.
                gateway, clock = poll
                db.execute('BEGIN')
                if not db.execute("""SELECT 1 FROM reservations WHERE deployment=? AND state='scheduled'
                                     AND (gateway<>? OR scheduled_at<=?) LIMIT 1""",
                                  (gateway.deployment_id, gateway.device_uid, int(clock()) - 60)).fetchone():
                    yield db
                    return
                db.commit()
            db.execute('BEGIN IMMEDIATE')
            db.execute('''CREATE TABLE IF NOT EXISTS reservations (
                deployment TEXT NOT NULL, gateway TEXT NOT NULL, operation_id TEXT NOT NULL,
                subject TEXT NOT NULL, client TEXT NOT NULL, component TEXT NOT NULL,
                sha256 TEXT NOT NULL, scheduled_at INTEGER NOT NULL, state TEXT NOT NULL,
                PRIMARY KEY (deployment,operation_id))''')
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS pending_deployment
                ON reservations(deployment) WHERE state='scheduled'""")
            if poll is not None:
                gateway, clock = poll
                expire(db, gateway, int(clock()))
            if dispatch is not None:
                gateway, clock = dispatch
                expire(db, gateway, int(clock()))
                if pending(db, gateway.deployment_id):
                    raise ApiError(409, 'update_schedule_conflict')
                # Se confirma la caducidad antes del envío y se vuelve a comprobar si hay una reserva.
                db.commit()
                db.execute('PRAGMA busy_timeout=0')
                db.execute('BEGIN IMMEDIATE')
                if pending(db, gateway.deployment_id):
                    raise ApiError(409, 'update_schedule_conflict')
                # Solo se conserva la exclusión hasta el cierre, sin confirmar nada tras el envío.
                yield None
                return
            yield db
    except (OSError, sqlite3.Error):
        raise ApiError(503, 'update_schedule_unavailable') from None


def expire(db, gateway, now):
    db.execute("""UPDATE reservations SET state='cancelled'
        WHERE deployment=? AND gateway<>? AND state='scheduled'""", (gateway.deployment_id, gateway.device_uid))
    db.execute("""UPDATE reservations SET state='missed'
        WHERE deployment=? AND state='scheduled' AND scheduled_at<=?""", (gateway.deployment_id, now - 60))


def pending(db, deployment):
    return db.execute("SELECT 1 FROM reservations WHERE deployment=? AND state='scheduled'", (deployment,)).fetchone()


def lookup(db, gateway, operation_id):
    return db.execute('SELECT * FROM reservations WHERE deployment=? AND gateway=? AND operation_id=?',
                      (gateway.deployment_id, gateway.device_uid, operation_id)).fetchone()


def transition(db, gateway, operation_id, state):
    db.execute('UPDATE reservations SET state=? WHERE deployment=? AND gateway=? AND operation_id=?',
               (state, gateway.deployment_id, gateway.device_uid, operation_id))
    db.commit()
    return state


def change(db, gateway, body, actor, management, clock):
    now = int(clock())
    operation = body['operation_id']
    action = body['action']
    expire(db, gateway, now)
    row = lookup(db, gateway, operation)
    if row and any(row[key] != body[key] for key in ('component', 'sha256', 'scheduled_at')):
        raise ApiError(409, 'update_schedule_conflict')
    if action == 'reserve':
        if row and row['subject'] == actor['user']['id'] and row['state'] == 'scheduled':
            return 'scheduled'
        if row or pending(db, gateway.deployment_id) or body['scheduled_at'] <= now:
            raise ApiError(409, 'update_schedule_conflict')
        try:
            db.execute("""INSERT INTO reservations
                (deployment,gateway,operation_id,subject,client,component,sha256,scheduled_at,state)
                VALUES(?,?,?,?,?,?,?,?,'scheduled')""",
                (gateway.deployment_id, gateway.device_uid, operation, actor['user']['id'], actor['claims']['azp'],
                 body['component'], body['sha256'], body['scheduled_at']))
        except sqlite3.IntegrityError:
            raise ApiError(409, 'update_schedule_conflict') from None
        return 'scheduled'
    if row and row['state'] == 'missed':
        db.commit()
        raise ApiError(409, 'update_schedule_missed')
    if not row or row['state'] != 'scheduled':
        raise ApiError(409, 'update_schedule_conflict')
    if action == 'cancel':
        return transition(db, gateway, operation, 'cancelled')
    if now < row['scheduled_at']:
        raise ApiError(409, 'update_schedule_conflict')
    try:
        management.scheduled_administrator(row['subject'], row['client'], row['deployment'])
    except ApiError as error:
        if error.status_code >= 500:
            raise ApiError(503, 'update_schedule_unavailable') from None
        transition(db, gateway, operation, 'denied')
        raise ApiError(403, 'update_schedule_denied') from None
    if not row['scheduled_at'] <= clock() < row['scheduled_at'] + 60:
        transition(db, gateway, operation, 'missed')
        raise ApiError(409, 'update_schedule_missed')
    # El instalador puede detener esta misma API. Se consume el permiso antes
    # del envío para que una respuesta perdida no provoque dos instalaciones.
    return transition(db, gateway, operation, 'accepted')
