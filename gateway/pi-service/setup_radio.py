"""Preparación de la radio LoRa por el servicio propietario del USB durante el alta."""

from contextlib import closing
import fcntl
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
import sys

import setup_state
from setup_state import SetupError

LOG = logging.getLogger('modulinkr.setup.radio')
# El asistente y comunicaciones comparten la sesión local, incluso en contenedores.
# Solo hay una petición. Una escritura reclamada nunca se repite al reiniciar.
LIMITS = {'queued': 10, 'checking': 50, 'writing': 180, 'verifying': 45}
IMAGE = Path(__file__).resolve().with_name('lora-radio.bin')


def _job(db, session, now):
    row = db.execute('SELECT * FROM setup_radio WHERE id=1').fetchone()
    if not row:
        return {}
    age = now - row['updated']
    job = json.loads(row['details'])
    if job['phase'] in LIMITS and 0 <= age < LIMITS[job['phase']]:
        if row['session'] != session:
            raise SetupError('setup_radio_retry')
        return job
    if row['session'] != session or age < 0 or job['phase'] in LIMITS:
        return {'phase': 'failed', 'error': 'setup_radio_retry'}
    if job['phase'] in ('install', 'update') and age >= 300:
        return {'phase': 'failed', 'error': 'setup_radio_retry'}
    return job


def _save(db, session, job, now):
    db.execute('INSERT OR REPLACE INTO setup_radio VALUES (1, ?, ?, ?)', (session, now, json.dumps(job)))


def request(state, token, action=None, confirmation=None):
    """El navegador no elige ni el puerto, ni la imagen, ni sus opciones de escritura."""
    with state._write() as db:
        access = state._state(db)
        state._require_session(access, token)
        if (state.directory / 'pending-identity.json').exists():
            raise SetupError('setup_closed')
        db.execute('''CREATE TABLE IF NOT EXISTS setup_radio (
            id INTEGER PRIMARY KEY CHECK(id=1), session TEXT NOT NULL, updated REAL NOT NULL, details TEXT NOT NULL)''')
        session, now = access['token_hash'], state.clock()
        job = _job(db, session, now)
        phase = job.get('phase')
        if action is None:
            if not job:
                raise SetupError('setup_radio_retry')
        elif phase not in LIMITS:
            if action == 'check' and confirmation is None:
                job = {'id': secrets.token_hex(16)}
            elif (action not in ('install', 'update') or action != phase
                  or not isinstance(confirmation, str) or confirmation != job.get('id')):
                raise SetupError('setup_radio_retry')
            job.update(phase='queued', action=action)
            _save(db, session, job, now)
        return {key: job[key] for key in ('phase', 'port', 'installed', 'available', 'error', 'id') if key in job}


def _claim(state):
    # La consulta en reposo no reserva el escritor ni crea tablas.
    if not state.path.is_file():
        return None
    with closing(state._connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='setup_radio'").fetchone():
            return None
        row = db.execute('SELECT details FROM setup_radio WHERE id=1').fetchone()
        if not row or json.loads(row[0])['phase'] != 'queued':
            return None
    with state._write() as db:
        access = state._state(db)
        now = state.clock()
        if not state._session_active(access, now):
            return None
        session = access['token_hash']
        row = db.execute('SELECT * FROM setup_radio WHERE id=1 AND session=?', (session,)).fetchone()
        if not row or not 0 <= now - row['updated'] < LIMITS['queued']:
            return None
        job = json.loads(row['details'])
        if job['phase'] != 'queued':
            return None
        job['phase'] = 'checking'
        _save(db, session, job, now)
        return session, job


def process(state, port, release):
    """Se ejecuta entre lecturas serie, únicamente antes de instalar la identidad."""
    if os.environ.get('MODULINKR_SETUP_AUTO_PORT') == '1':
        import setup_first_radio
        setup_first_radio.process(state, port, release)
    claimed = _claim(state)
    if not claimed:
        return
    session, job = claimed

    def report(phase, **data):
        with state._write() as db:
            access = state._state(db)
            now = state.clock()
            if (not state._session_active(access, now) or access['token_hash'] != session
                    or _job(db, session, now).get('id') != job['id']):
                raise SetupError('setup_session_required')
            if phase == 'writing' and (not setup_state.configured() or (state.directory / 'pending-identity.json').exists()):
                raise SetupError('setup_closed')
            job.update(phase=phase, **data)
            _save(db, session, job, now)

    web = str(IMAGE.parent.parent / 'pi-web')
    if web not in sys.path:
        sys.path.append(web)
    import radio_firmware
    try:
        # El instalador del Servidor y la restauración no pueden tomar la radio durante la escritura.
        fd = os.open(state.directory / 'deployment.lock', os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as lock, setup_state.runtime_write_access() as allowed:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not allowed or not setup_state.configured() or (state.directory / 'pending-identity.json').exists():
                raise SetupError('setup_radio_retry')
            release()
            radio_firmware.prepare_setup(IMAGE, port, job, report)
    except (radio_firmware.RadioUpdateError, OSError, SetupError) as error:
        code = getattr(error, 'code', 'setup_radio_retry')
        LOG.warning('event=setup.radio_preparation_failed reason=%s', code)
        report('failed', error=code)
