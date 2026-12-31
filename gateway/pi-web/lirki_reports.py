"""Generación local de informes privados sin intervención del proveedor de IA."""
import asyncio
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
import secrets
import sqlite3
import time
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from assistant_identity import issuer_prefix
from assistant_sessions import SessionError
from cloud_client import CloudError, REPORT_ACCESS_PATH
import cloud_runtime
import lirki_data as data
from lirki_store import Conversations, encoded

LOG = logging.getLogger('modulinkr.lirki.reports')


def due_at(instant, zone, frequency, hour, previous=False):
    local = datetime.fromtimestamp(instant, ZoneInfo(zone))
    due = local.replace(hour=hour, minute=0, second=0, microsecond=0, fold=0)
    if frequency == 'weekly':
        due -= timedelta(days=due.weekday())
    interval = timedelta(days=7 if frequency == 'weekly' else 1)
    if previous:
        due -= interval
    elif due.timestamp() <= instant:
        due += interval
    return int(due.timestamp())


def scheduled_at(store, actor, point, frequency, zone, hour):
    with store.transaction(write=False) as db:
        row = db.execute('SELECT due FROM schedules WHERE actor=? AND point=? AND frequency=? AND zone=? AND hour=?',
                         (actor, point['key'], frequency, zone, hour)).fetchone()
        return row[0] if row else None


def schedule(store, actor, point, frequency, zone, hour):
    due = due_at(time.time(), zone, frequency, hour)
    with store.transaction() as db:
        existing = db.execute('SELECT id FROM schedules WHERE actor=? AND point=? AND frequency=? AND zone=? AND hour=?',
                              (actor, point['key'], frequency, zone, hour)).fetchone()
        if existing or db.execute('SELECT count(*) FROM schedules WHERE actor=?', (actor,)).fetchone()[0] >= 32:
            raise SessionError('chat_changed')
        identifier = secrets.token_hex(16)
        db.execute('INSERT INTO schedules VALUES(?,?,?,?,?,?,?,?,NULL)',
                   (identifier, actor, point['key'], encoded(point['label']), frequency, zone, hour, due))
    return dict(kind='scheduled', due=due)


def remove(store, actor, identifier):
    with store.transaction() as db:
        if not db.execute('DELETE FROM schedules WHERE id=? AND actor=?', (identifier, actor)).rowcount:
            raise SessionError('chat_changed')
    return dict(kind='completed')


def summaries(store, actor, include_runs=True):
    with store.transaction(write=False) as db:
        rows = db.execute('SELECT * FROM schedules WHERE actor=? ORDER BY due,id', (actor,)).fetchall()
        result = []
        for row in rows:
            runs = [] if not include_runs else [json.loads(item[0]) for item in db.execute(
                'SELECT result FROM report_runs WHERE schedule=? ORDER BY due DESC LIMIT 5', (row['id'],))]
            result.append(dict(id=row['id'], due=row['due'], label=json.loads(row['label']),
                               frequency=row['frequency'], zone=row['zone'], hour=row['hour'], runs=runs))
        return result


def report_allowed(actor):
    reply = cloud_runtime.request('POST', REPORT_ACCESS_PATH, body={'actor': actor}, timeout=10)
    if not isinstance(reply, dict) or type(reply.get('allowed')) is not bool:
        raise CloudError('user_access_unavailable')
    return reply['allowed']


def generate_one(store, gateway, now, *, issuer=None):
    with store.transaction(write=False) as db:
        row = db.execute("""SELECT * FROM schedules WHERE due<=? AND (claimed IS NULL OR claimed<?)
                             AND actor GLOB ? ORDER BY due,id LIMIT 1""",
                         (now, now - 300, issuer_prefix(issuer) + '*')).fetchone()
        if not row:
            return False
    # Otra ejecución puede reservar la misma tarea entre la consulta y la escritura.
    with store.transaction() as db:
        if not db.execute("""UPDATE schedules SET claimed=? WHERE id=? AND actor=? AND due=?
                             AND claimed IS ?""",
                          (now, row['id'], row['actor'], row['due'], row['claimed'])).rowcount:
            return False
    # Al recuperar el servicio solo se genera el último periodo cerrado.
    zone, frequency, hour = row['zone'], row['frequency'], row['hour']
    following = due_at(now, zone, frequency, hour)
    end = due_at(following, zone, frequency, hour, True)
    start = due_at(end, zone, frequency, hour, True)
    result = None
    if report_allowed(row['actor']):
        try:
            point = next((p for p in data.inventory(gateway) if p['key'] == row['point']), None)
            if not point:
                raise SessionError('chat_changed')
            values = data.history(gateway, [point], [start, end], False)['rows'][0]
        except (HTTPException, SessionError, OSError, KeyError, ValueError):
            values = None
        # La lectura puede coincidir con una retirada de permisos.
        if report_allowed(row['actor']):
            result = dict(period=[start, end], row=values)
    with store.transaction() as db:
        if not db.execute('UPDATE schedules SET due=?,claimed=NULL WHERE id=? AND claimed=? AND due=?',
                      (following, row['id'], now, row['due'])).rowcount:
            return False
        if result is None:
            return False
        db.execute('INSERT OR IGNORE INTO report_runs VALUES(?,?,?)', (row['id'], end, encoded(result)))
        db.execute('''DELETE FROM report_runs WHERE schedule=? AND due NOT IN
                       (SELECT due FROM report_runs WHERE schedule=? ORDER BY due DESC LIMIT 5)''',
                       (row['id'], row['id']))
    return True


async def run(path: Path, current_issuer):
    store = None
    gateway = data.Gateway()
    while True:
        try:
            if store is None and path.is_file():
                store = await asyncio.to_thread(Conversations, path)
            issuer = current_issuer()
            if store is not None and issuer and await asyncio.to_thread(
                    generate_one, store, gateway, time.time(), issuer=issuer):
                await asyncio.sleep(1)
                continue
        except (CloudError, sqlite3.Error, OSError, ValueError, SessionError, KeyError) as error:
            LOG.warning('event=report.unavailable type=%s', type(error).__name__)
        await asyncio.sleep(30)
