"""Supervisión local del Servidor, independiente del enlace con el Gateway."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import socket
import sqlite3
import stat
import tempfile
import time
import subprocess

WINDOW = 86400
VALID_FOR = 45
COMPOSE_STATE = Path('/var/lib/modulinkr')
EXTERNAL_MQTT = Path('/run/modulinkr-external-mqtt/health.json')
EXTERNAL_DATABASE = Path('/var/lib/modulinkr-query/ready')
ALARM_DIRECTORY = Path('/run/modulinkr-alarms')
LOCAL_SUMMARY = Path('/run/modulinkr-monitor/summary.json')
CORE = ('api', 'database', 'mqtt', 'consumer')
UNITS = {
    'api': 'modulinkr-api.service',
    'consumer': 'modulinkr-consumer.service',
    'monitor': 'modulinkr-monitor.service',
    'mqtt': 'mosquitto.service',
    'proxy': 'nginx.service',
    'identity': 'modulinkr-keycloak.service',
    'authority': 'modulinkr-pki.service',
    'alarms': 'modulinkr-alarms.service',
    'mqtt_policy': 'modulinkr-mqtt-policy.timer',
    'consumer_identity': 'modulinkr-mqtt-consumer-identity.timer',
    'certificate_inventory': 'modulinkr-certificate-inventory.timer',
    'certificates': 'modulinkr-server-tls-renewal.service',
    'updates': 'modulinkr-update-distribution.service',
    'operations': 'modulinkr-server-operations.service',
    'external_mqtt': 'modulinkr-external-mqtt.service',
    'external_database': 'modulinkr-query-access.service',
}


def unit_states():
    try:
        snapshot = subprocess.run(
            ['systemctl', 'show', '-p', 'Id,LoadState,ActiveState,UnitFileState', '--', *UNITS.values()],
            capture_output=True, timeout=3, text=True, check=False)
    except (OSError, subprocess.SubprocessError):
        return {}
    by_unit = {unit: key for key, unit in UNITS.items()}
    result = {}
    for block in snapshot.stdout.split('\n\n'):
        fields = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
        key = by_unit.get(fields.get('Id'))
        if not key or fields.get('LoadState') == 'not-found':
            continue
        state = fields.get('ActiveState')
        if state == 'active':
            result[key] = 'up'
        elif state == 'failed' or state == 'inactive' and fields.get('UnitFileState') == 'enabled':
            result[key] = 'down'
        elif state == 'inactive' and fields.get('UnitFileState') in ('disabled', 'masked'):
            result[key] = 'disabled'
        else:
            result[key] = 'unknown'
    return result


def probe(port, path=None):
    try:
        if path is None:
            with socket.create_connection(('127.0.0.1', port), timeout=1):
                return 'up'
        with closing(HTTPConnection('127.0.0.1', port, timeout=2)) as client:
            client.request('GET', path)
            response = client.getresponse()
            body = json.loads(response.read(4096))
            if port == 8081:
                # La API interna siempre exige el proxy incluso desde el equipo local.
                ready = response.status == 401 and body.get('error', {}).get('code') == 'proxy_identity_required'
            else:
                ready = response.status == 200 and body.get('status') == 'UP'
            return 'up' if ready else 'down'
    except (OSError, ValueError, AttributeError, HTTPException):
        return 'down'


def heartbeat(path, now, lifetime=90):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            return 'unknown'
        return 'up' if 0 <= now - info.st_mtime < lifetime else 'down'
    except OSError:
        return 'unknown'


def alarms_ready(directory, now):
    return all(heartbeat(directory / ('heartbeat-' + task), now, 60) == 'up'
               for task in ('evaluation', 'delivery', 'projection'))


def external_mqtt(path, now):
    try:
        data = json.loads(path.read_text(encoding='ascii'))
        if (type(data['checked_at']) not in (int, float) or type(data['enabled']) is not bool
                or type(data['connected']) is not bool):
            return 'unknown'
        if not 0 <= now - data['checked_at'] < 15:
            return 'down'
        if not data['enabled']:
            return 'disabled'
        return 'up' if data['connected'] else 'down'
    except (OSError, KeyError, TypeError, ValueError):
        return 'unknown'


def external_database(path, now):
    state = heartbeat(path, now, 20)
    if state != 'up':
        return state
    try:
        value = path.read_text(encoding='ascii').strip()
        if value == 'enabled':
            return 'up' if probe(2222) == 'up' else 'down'
        return 'disabled' if value == 'disabled' else 'unknown'
    except (OSError, UnicodeError):
        return 'unknown'


def _port(name, default):
    try:
        port = int(os.environ.get(name, default))
        return port if 0 < port <= 65535 else None
    except ValueError:
        return None


def observe(db, consumer, now, platform=None):
    compose = (platform or os.getenv('MODULINKR_SERVER_PLATFORM')) == 'compose'
    statuses = {} if compose else unit_states()
    if compose:
        for service in ('alarms', 'mqtt_policy', 'certificates', 'operations', 'updates'):
            statuses[service] = heartbeat(COMPOSE_STATE / ('health-' + service), now)
    elif statuses.get('alarms') == 'up' and not alarms_ready(ALARM_DIRECTORY, now):
        statuses['alarms'] = 'down'
    statuses['monitor'] = 'up'
    management = 9180 if compose else _port('MODULINKR_KEYCLOAK_MANAGEMENT_PORT', 9180)
    for service, port, path in (('api', 8081, '/api/v1/system/status'),
                                ('identity', management, '/health/ready'),
                                ('authority', 9000, None), ('proxy', 8444, None),
                                ('mqtt', _port('MODULINKR_BROKER_TLS_PORT', 8883), None)):
        if compose or service in statuses or service in CORE:
            if statuses.get(service) not in ('down', 'disabled'):
                statuses[service] = probe(port, path) if port else 'unknown'
    if statuses.get('proxy') == 'up' and probe(443) != 'up':
        statuses['proxy'] = 'down'
    if compose or statuses.get('external_mqtt') == 'up':
        path = COMPOSE_STATE / 'external-mqtt/health.json' if compose else EXTERNAL_MQTT
        statuses['external_mqtt'] = external_mqtt(path, now)
    if compose or statuses.get('external_database') == 'up':
        path = COMPOSE_STATE / 'query/ready' if compose else EXTERNAL_DATABASE
        statuses['external_database'] = external_database(path, now)
    if statuses.get('consumer') not in ('down', 'disabled'):
        if not consumer:
            statuses['consumer'] = 'unknown'
        else:
            # El consumidor usa el puerto privado 8884. Su enlace no acredita el 8883 público.
            working = consumer.get('mqtt_connected') is True and consumer.get('write_error') is False
            statuses['consumer'] = 'up' if working else 'down'
    try:
        conn = db.conn()
        with conn.cursor() as cur:
            cur.execute('SELECT 1')
            statuses['database'] = 'up' if cur.fetchone()[0] == 1 else 'down'
        conn.commit()
    except Exception:
        db.rollback()
        statuses['database'] = 'down'
    return statuses


def publish_summary(services, availability):
    """La API solo necesita los estados y el cálculo de las últimas 24 horas si falla PostgreSQL."""
    compose = os.getenv('MODULINKR_SERVER_PLATFORM') == 'compose'
    path = COMPOSE_STATE / 'monitor/summary.json' if compose else LOCAL_SUMMARY
    handle, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, 'w') as stream:
            json.dump({'services': services, 'server_availability': availability}, stream, allow_nan=False)
            os.fchmod(stream.fileno(), 0o644)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def summary(rows, now):
    start = now - WINDOW
    known = available = 0.0
    for index, (at, up) in enumerate(rows):
        if up is None or at > now:
            continue
        end = min(now, at + VALID_FOR, rows[index + 1][0] if index + 1 < len(rows) else now)
        duration = max(0, end - max(start, at))
        known += duration
        if up:
            available += duration
    return dict(percentage=round(available * 100 / known, 2) if known else None,
                coverage=round(known * 100 / WINDOW, 2), unknown_seconds=round(WINDOW - known),
                available_seconds=round(available), unavailable_seconds=round(known - available),
                window_seconds=WINDOW, measured_at=now)


def availability_state(states):
    values = [states.get(key, 'unknown') for key in CORE]
    return 0 if set(values).intersection(('down', 'disabled')) else 1 if all(v == 'up' for v in values) else None


def record(path, states, now, *, delayed=()):
    # La traza local sigue disponible cuando PostgreSQL deja de responder.
    up = availability_state(states)
    delayed = tuple(delayed)
    with closing(sqlite3.connect(path, timeout=2)) as history, history:
        history.execute('BEGIN IMMEDIATE')
        history.execute('CREATE TABLE IF NOT EXISTS observations(at REAL PRIMARY KEY, up INTEGER, sent INTEGER NOT NULL DEFAULT 0)')
        # Se recuperan también las observaciones que ya estaban en la ventana local al actualizar.
        if 'sent' not in {column[1] for column in history.execute('PRAGMA table_info(observations)')}:
            history.execute('ALTER TABLE observations ADD COLUMN sent INTEGER NOT NULL DEFAULT 0')
        cutoff = now - WINDOW - VALID_FOR
        history.execute('DELETE FROM observations WHERE sent=1 AND (at < ? OR at > ?)', (cutoff, now))
        # Una observación aplazada mantiene su hora original y su estado de entrega.
        history.executemany('INSERT OR IGNORE INTO observations(at,up) VALUES(?, ?)', delayed)
        history.execute('INSERT OR IGNORE INTO observations(at,up) VALUES(?, ?)', (now, up))
        # Se libera el turno antes de leer la ventana completa de disponibilidad.
        history.commit()
        rows = history.execute('SELECT at, up FROM observations WHERE at BETWEEN ? AND ? ORDER BY at',
                               (cutoff, now)).fetchall()
    return summary(rows, now)


def pending(path):
    with closing(sqlite3.connect(path, timeout=2)) as history:
        return history.execute('SELECT at,up FROM observations WHERE sent=0 ORDER BY at LIMIT 4096').fetchall()


def acknowledge(path, rows):
    with closing(sqlite3.connect(path, timeout=2)) as history, history:
        history.executemany('UPDATE observations SET sent=1 WHERE at=? AND up IS ?', rows)


def compose_health(name, now):
    if name == 'api':
        if probe(8081, '/api/v1/system/status') != 'up':
            return False
        for service, endpoint in (('operations', os.getenv('MODULINKR_SERVER_UPDATE_SOCKET')),
                                  ('updates', '/run/modulinkr-updates/api.sock')):
            if not endpoint:
                continue
            try:
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(0.5)
                    client.connect(endpoint)
                (COMPOSE_STATE / ('health-' + service)).touch()
            except OSError:
                continue
        return True
    if name == 'alarms':
        if alarms_ready(COMPOSE_STATE / 'api', now):
            (COMPOSE_STATE / 'health-alarms').touch()
            return True
        return False
    if name == 'monitor':
        return heartbeat(COMPOSE_STATE / 'monitor/summary.json', now) == 'up'
    if name == 'maintenance':
        return heartbeat(COMPOSE_STATE / 'health-mqtt_policy', now) == 'up'
    if name == 'consumer':
        base = COMPOSE_STATE / 'consumer'
        try:
            status = json.loads((base / 'status.json').read_text())
            started = float((base / 'runtime-started').read_text())
            return (status['mqtt_connected'] is True and status['write_error'] is False
                    and status['started_at'] >= started and 0 <= now - status['checked_at'] <= 90)
        except (KeyError, OSError, TypeError, ValueError):
            return False
    return False


if __name__ == '__main__':
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == '--check':
        raise SystemExit(0 if compose_health(sys.argv[2], time.time()) else 1)
    if sys.argv[1:] != ['--configure-identity'] or os.geteuid() != 0:
        raise SystemExit('monitor_configuration_invalid')
    # Solo se copia el puerto. El monitor no accede al directorio privado de Keycloak.
    port = json.loads(Path('/var/lib/modulinkr-keycloak/install.json').read_text())['management_port']
    if type(port) is not int or not 1024 <= port <= 65535:
        raise SystemExit('monitor_identity_port_invalid')
    path = Path('/etc/modulinkr/monitor-identity.env')
    path.write_text(f'MODULINKR_KEYCLOAK_MANAGEMENT_PORT={port}\n')
    path.chmod(0o600)
