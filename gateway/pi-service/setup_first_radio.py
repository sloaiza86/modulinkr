"""Preparación física de la radio LoRa antes del primer canje en Raspberry Pi."""

from contextlib import closing
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import time

import setup_state
from setup_state import SetupError

MODEL = 'Heltec WiFi LoRa 32 V3'
# La conexión y la desconexión comparten una sola ventana de tiempo.
RECONNECT_SECONDS = 90
LIMITS = {'queued': 12, 'arming': 12, 'checking': 65, 'confirm': 180, 'disconnect': RECONNECT_SECONDS,
          'reconnect': RECONNECT_SECONDS, 'validating': 65, 'writing': 170, 'verifying': 45}
PROCESS = secrets.token_hex(16)
DEVICE_ROOT = Path('/dev')
TTY_ROOT = Path('/sys/class/tty')
USB_ROOT = Path('/sys/bus/usb/devices')
ERRORS = ('missing', 'ambiguous', 'identity', 'changed', 'timeout', 'interrupted', 'failed', 'boot')


def enabled():
    return (os.environ.get('MODULINKR_SETUP_PLATFORM') == 'native'
            and os.environ.get('MODULINKR_SETUP_AUTO_PORT') == '1'
            and os.environ.get('MODULINKR_NATIVE_PC') != '1')


def _access(state, db):
    access = state._state(db)
    # El idioma queda registrado al canjear por primera vez, incluso tras renovar desde la consola.
    if (not enabled() or not setup_state.configured() or access['completed'] or access['token_hash']
            or access['locale'] is not None or access['session_issued'] is not None
            or state._welcome_digest(access) or not access['code'] or access['attempts'] >= setup_state.ATTEMPT_LIMIT
            or access['code_issued'] > state.clock() or (state.directory / 'pending-identity.json').exists()):
        raise SetupError('setup_closed')
    return access


def available(state):
    if not enabled() or not state.path.is_file():
        return False
    try:
        with closing(state._connect()) as db:
            _access(state, db)
            return True
    except (OSError, sqlite3.Error, SetupError):
        return False


def _load(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='first_radio'").fetchone():
        row = db.execute('SELECT details FROM first_radio WHERE id=1').fetchone()
        if row:
            return json.loads(row[0])
    return {}


def _expired(job, now):
    return not (job['started'] <= now < job['expires'] and
                0 <= time.monotonic() - job['tick'] < job['expires'] - job['started'])


def _save(db, job, phase, now, **fields):
    if phase in ('ready', 'failed'):
        job = {'owner': job['owner'], 'id': job['id']}
    if phase != 'reconnect':
        job.update(started=now, expires=now + LIMITS.get(phase, 30), tick=time.monotonic())
    job.update(phase=phase, **fields)
    db.execute('INSERT OR REPLACE INTO first_radio VALUES (1, ?)', (json.dumps(job),))
    return job


def _result(job):
    # La respuesta nunca contiene el código, el puerto, la identificación del chip ni datos del servicio.
    phase = job['phase']
    if phase in ('queued', 'arming', 'validating'):
        phase = 'checking'
    if phase == 'failed':
        return {'phase': phase, 'error': job.get('error', 'failed')}
    return {'phase': phase}


def request(state, owner, action=None):
    """El navegador solo inicia la comprobación, confirma el modelo o cancela la espera."""
    with state._write() if action else closing(state._connect()) as db:
        access = _access(state, db)
        job = _load(db)
        now = state.clock()
        ours = bool(job and owner and job['owner'] == owner)
        active = (job and job['phase'] in LIMITS and not _expired(job, now)
                  and job['issued'] == access['code_issued'])
        if action == 'check':
            if active:
                if not ours:
                    raise SetupError('setup_radio_retry')
                return _result(job)
            db.execute('CREATE TABLE IF NOT EXISTS first_radio (id INTEGER PRIMARY KEY CHECK(id=1), details TEXT NOT NULL)')
            return _result(_save(db, {'owner': owner, 'id': secrets.token_hex(16), 'issued': access['code_issued']}, 'queued', now))
        if action is None:
            if not ours:
                return {'phase': 'idle'}
            if job['phase'] in LIMITS and not active:
                return {'phase': 'failed', 'error': 'timeout'}
            if _expired(job, now):
                return {'phase': 'idle'}
            return _result(job)
        if ours and job['phase'] in LIMITS and not active:
            return {'phase': 'failed', 'error': 'timeout'}
        if not active or not ours:
            raise SetupError('setup_radio_retry')
        if action == 'confirm' and job['phase'] == 'confirm':
            return _result(_save(db, job, 'arming', now))
        if action == 'cancel' and job['phase'] in ('queued', 'checking', 'confirm', 'arming', 'disconnect', 'reconnect', 'validating'):
            db.execute('DELETE FROM first_radio')
            return {'phase': 'idle'}
        raise SetupError('setup_radio_retry')


def _current(state, db, job):
    access = _access(state, db)
    latest = _load(db)
    if (latest.get('id') != job['id'] or latest.get('phase') != job['phase']
            or access['code_issued'] != job['issued'] or _expired(latest, state.clock())):
        raise SetupError('timeout')
    return access


def _move(state, job, phase, **fields):
    with state._write() as db:
        _current(state, db, job)
        return _save(db, job, phase, state.clock(), **fields)


def _firmware():
    import setup_radio
    web = str(setup_radio.IMAGE.parent.parent / 'pi-web')
    if web not in sys.path:
        sys.path.append(web)
    import radio_firmware
    return radio_firmware


def _device(port):
    """Se distingue la ruta física del USB de la enumeración que cambia al reconectar."""
    ports = [p for pattern in ('ttyUSB*', 'ttyACM*') for p in DEVICE_ROOT.glob(pattern) if p.is_char_device()]
    if not ports:
        return None
    if len(ports) != 1:
        raise SetupError('ambiguous')
    device = Path(port).resolve()
    if device != ports[0] or not device.name.startswith('ttyUSB'):
        raise SetupError('identity')
    try:
        return _usb_identity(port, device)
    except (OSError, ValueError, _firmware().RadioUpdateError) as error:
        raise SetupError('identity') from error


def _usb_identity(port, device):
    bus = (TTY_ROOT / device.name / 'device').resolve(strict=True)
    usb = next((p for p in bus.parents if (p / 'idVendor').is_file()), None)
    if usb is None:
        raise SetupError('identity')

    def attr(name):
        return (usb / name).read_text(encoding='ascii').strip()

    if (attr('idVendor'), attr('idProduct')) != ('10c4', 'ea60'):
        raise SetupError('identity')
    serial = attr('serial')
    number = int(attr('devnum'))
    if not serial or number <= 0 or not (USB_ROOT / usb.name).samefile(usb):
        raise SetupError('identity')
    return {'socket': usb.name, 'adapter': hashlib.sha256(serial.encode()).hexdigest(),
            'device': _firmware().setup_device(port), 'number': number}


def _same_usb(port, expected):
    if _device(port) != expected:
        raise SetupError('changed')


def _image():
    from setup_radio import IMAGE
    fw = _firmware()
    data = IMAGE.read_bytes()
    version = fw.firmwaremeta.content_version(IMAGE, data)
    if not fw.firmwaremeta.release_number(version):
        raise SetupError('failed')
    return fw.image_parts(data), version, hashlib.sha256(data).hexdigest()


def _send_code(state, job, port, connection, version):
    fw = _firmware()
    if not 0 < len(version) <= 40 or not fw.firmwaremeta.release_number(version):
        raise SetupError('identity')
    if job['phase'] == 'verifying' and version != job['version']:
        raise SetupError('boot')
    _same_usb(port, job['usb'])
    current = setup_state.configured()
    if not current:
        raise SetupError('setup_closed')
    origin = setup_state.display_origin(current[1], setup_state.physical_addresses())
    if not origin:
        raise SetupError('failed')
    with state._write() as db:
        access = _current(state, db, job)
        now = state.clock()
        if now >= access['code_expires']:
            state._issue_code(db, now)
            access = state._state(db)
        if not state._code_active(access, now):
            raise SetupError('setup_closed')
        remaining = math.ceil(access['code_expires'] - now)
        data = f"OLED_SETUP {origin} {access['code']} {remaining}\n".encode('ascii')
        # Tras recibir una versión, un fallo en la pantalla nunca autoriza sondear el cargador.
        try:
            if connection.write(data) != len(data):
                raise SetupError('boot')
        except OSError as error:
            raise SetupError('boot') from error
        _save(db, job, 'ready', now)


def _responds(state, job, port):
    fw = _firmware()
    try:
        fw.read_version(port, fw.RADIO_BOOT_CONFIRMATION_TIMEOUT_S,
                        on_version=lambda link, version: _send_code(state, job, port, link, version))
        return True
    except fw.RadioUpdateError as error:
        if error.code == 'radio_boot_unconfirmed':
            return False
        raise SetupError('interrupted') from None


def _chip(state, job, port, tool):
    """Se coteja la identidad del chip y se escribe por la misma conexión abierta."""
    _same_usb(port, job['usb'])
    with tool.detect_chip(port, connect_attempts=2) as esp:
        try:
            if esp.CHIP_NAME != 'ESP32-S3' or esp.secure_download_mode:
                raise SetupError('identity')
            mac = bytes(esp.read_mac())
            if len(mac) != 6 or not any(mac) or mac[0] & 1:
                raise SetupError('identity')
            chip = hashlib.sha256(mac).hexdigest()
            _same_usb(port, job['usb'])
            try:
                parts, version, digest = _image()
            except (OSError, _firmware().RadioUpdateError) as error:
                raise SetupError('failed') from error
            if job['phase'] == 'checking':
                _move(state, job, 'confirm', chip=chip, image=digest, version=version)
                return
            if (job['phase'] != 'validating' or job['chip'] != chip or digest != job['image']
                    or job['version'] != version):
                raise SetupError('changed')
            writer = tool.run_stub(esp)
            writer.change_baud(460800)
            tool.attach_flash(writer)
            _same_usb(port, job['usb'])
            _move(state, job, 'writing')
            tool.write_flash(writer, parts, flash_size='keep')
            _move(state, job, 'verifying')
        finally:
            tool.reset_chip(esp)


def _worker():
    # El proceso hijo solo recibe el identificador de un trabajo ya reclamado por comunicaciones.
    import esptool.cmds as tool
    configured = setup_state.configured()
    if not configured or not enabled():
        return 1
    state, _, _ = configured
    with closing(state._connect()) as db:
        job = _load(db)
        if (job.get('id') != sys.stdin.readline().strip() or job.get('phase') not in ('checking', 'validating')):
            return 1
        _current(state, db, job)
    try:
        _chip(state, job, os.environ.get('MODULINKR_PORT', '/dev/ttyUSB0'), tool)
    except SetupError as error:
        return {'changed': 2, 'failed': 3, 'timeout': 4}.get(str(error), 1)
    return 0


def _probe(state, job, port):
    # El límite termina también el acceso al puerto si el cargador deja de responder.
    limit = 25 if job['phase'] == 'checking' else 175
    try:
        result = subprocess.run(['/usr/bin/timeout', '--kill-after=3s', f'{limit}s', sys.executable, '-B', __file__],
                                input=job['id'].encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=limit + 6)
    except subprocess.TimeoutExpired:
        raise SetupError('timeout') from None
    if result.returncode:
        raise SetupError({2: 'changed', 3: 'failed', 4: 'timeout', 124: 'timeout'}.get(result.returncode, 'identity'))
    with closing(state._connect()) as db:
        next_job = _load(db)
        if next_job.get('id') != job['id']:
            raise SetupError('interrupted')
    if next_job['phase'] == 'verifying' and not _responds(state, next_job, port):
        raise SetupError('boot')


def _advance(state, job, port, release):
    phase = job['phase']
    if phase != 'queued' and job.get('process') != PROCESS:
        raise SetupError('interrupted')
    device = _device(port)
    if phase == 'queued':
        if not device:
            raise SetupError('missing')
        job = _move(state, job, 'checking', usb=device, process=PROCESS)
    elif phase == 'arming':
        if device != job['usb']:
            raise SetupError('changed')
        _move(state, job, 'disconnect')
        return
    elif phase == 'disconnect':
        if not device:
            # La desaparición del nombre tty por sí sola no acredita una desconexión física.
            try:
                (USB_ROOT / job['usb']['socket']).stat()
            except FileNotFoundError:
                _move(state, job, 'reconnect')
        elif device != job['usb']:
            raise SetupError('changed')
        return
    elif phase == 'reconnect':
        if not device:
            return
        before = job['usb']
        if (any(before[k] != device[k] for k in ('socket', 'adapter'))
                or before['number'] == device['number'] or before['device'] == device['device']):
            raise SetupError('changed')
        job = _move(state, job, 'validating', usb=device)
    else:
        return
    release()
    if phase == 'reconnect':
        # Si responde tras la reconexión no se sustituye ningún firmware.
        fw = _firmware()
        try:
            fw.read_version(port, fw.RADIO_BOOT_CONFIRMATION_TIMEOUT_S)
        except fw.RadioUpdateError as error:
            if error.code != 'radio_boot_unconfirmed':
                raise SetupError('interrupted') from None
        else:
            raise SetupError('changed')
    elif _responds(state, job, port):
        return
    _probe(state, job, port)


def process(state, port, release):
    """La tarea de comunicaciones observa el USB. El navegador no certifica ningún cambio físico."""
    if not enabled() or not state.path.is_file():
        return
    with closing(state._connect()) as db:
        job = _load(db)
        if not job or job['phase'] not in LIMITS or _expired(job, state.clock()):
            return
        try:
            _current(state, db, job)
        except SetupError:
            return
    if job['phase'] not in ('queued', 'arming', 'disconnect', 'reconnect'):
        return
    try:
        fd = os.open(state.directory / 'deployment.lock', os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as lock, setup_state.runtime_write_access() as allowed:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not allowed:
                raise SetupError('interrupted')
            _advance(state, job, port, release)
    except (OSError, sqlite3.Error, ValueError, _firmware().RadioUpdateError) as error:
        reason = str(error) if isinstance(error, SetupError) else 'interrupted'
        with state._write() as db:
            current = _load(db)
            if current.get('id') == job['id'] and current['phase'] in LIMITS:
                if current['phase'] in ('writing', 'verifying'):
                    reason = 'boot' if current['phase'] == 'verifying' else 'failed'
                _save(db, current, 'failed', state.clock(), error=reason if reason in ERRORS else 'failed')


if __name__ == '__main__':
    sys.exit(_worker())
