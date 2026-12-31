#!/usr/bin/python3 -I
"""Reinicios acotados y comprobación de recuperación del gateway."""
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

STATE = Path('/var/lib/modulinkr-maintenance/operation.json')
RECEIPT = STATE.with_name('oled-receipt')
BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
LOCK = '/run/lock/modulinkr-maintenance.lock'
HELPER = '/usr/local/libexec/modulinkr-maintenance'
DISPLAY_WAIT_S = 8
DISPLAY_LIFETIME_S = 30
SYSTEMCTL = '/usr/bin/systemctl'
TARGETS = {'web': 'modulinkr-web.service', 'communications': 'modulinkr-gateway.service'}
TIMEOUT = 180
LOG = logging.getLogger('modulinkr.maintenance')


def service(name):
    result = subprocess.run([SYSTEMCTL, 'show', name, '-p', 'InvocationID', '-p', 'ActiveState'],
                            capture_output=True, text=True, timeout=5, check=True)
    values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    return {'id': values.get('InvocationID', ''), 'active': values.get('ActiveState') == 'active'}


def snapshot():
    return {'boot': BOOT_ID.read_text().strip(),
            **{target: service(name) for target, name in TARGETS.items()}}


def outcome(operation, current, now):
    target = operation['target']
    before = operation['before']
    if target == 'gateway':
        recovered = current['boot'] != before['boot'] and all(current[t]['active'] for t in TARGETS)
    else:
        recovered = bool(current[target]['id']) and current[target]['id'] != before[target]['id'] and current[target]['active']
    if recovered:
        return 'completed'
    if operation.get('reboot_failed'):
        return 'timeout'
    return 'timeout' if now - operation['requested_at'] >= TIMEOUT else 'pending'


def status():
    current = snapshot()
    operation = json.loads(STATE.read_text()) if STATE.exists() else None
    if operation:
        operation['state'] = outcome(operation, current, time.time())
        operation.pop('display_until', None)
        operation.pop('reboot_failed', None)
    return {'operation': operation}


def display_request():
    try:
        op = json.loads(STATE.read_text())
        if (op['target'] == 'gateway' and not op.get('reboot_failed')
                and re.fullmatch(r'[0-9a-f]{32}', op['id'])
                and 0 < op['display_until'] - time.monotonic() <= DISPLAY_LIFETIME_S
                and op['before']['boot'] == BOOT_ID.read_text().strip()):
            return op['id']
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def write_receipt(operation_id):
    # El directorio pertenece a root. El servicio solo puede escribir en este archivo ya instalado.
    with RECEIPT.open('r+b') as receipt:
        receipt.write((operation_id + '\n').encode('ascii'))
        receipt.truncate()


def has_receipt(operation_id):
    try:
        with RECEIPT.open('rb') as receipt:
            return receipt.read(34) == (operation_id + '\n').encode('ascii')
    except OSError:
        return False


def stage_state(operation):
    temporary = STATE.with_suffix('.tmp')
    temporary.write_text(json.dumps(operation))
    temporary.chmod(0o644)
    return temporary


def finish_reboot(operation_id):
    if os.geteuid() != 0 or not re.fullmatch(r'[0-9a-f]{32}', operation_id):
        raise PermissionError('Reinicio no autorizado')
    deadline = time.monotonic() + DISPLAY_WAIT_S
    with open(LOCK, 'w') as lock:
        # La unidad puede arrancar antes de que systemd-run devuelva el control al programador.
        fcntl.flock(lock, fcntl.LOCK_EX)
        operation = json.loads(STATE.read_text())
        if (operation['id'] != operation_id or operation['target'] != 'gateway' or operation.get('reboot_failed')
                or operation['before']['boot'] != BOOT_ID.read_text().strip()):
            raise RuntimeError('La orden de reinicio ya no está vigente')
        confirmed = has_receipt(operation_id)
        while not confirmed and time.monotonic() < deadline:
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))
            confirmed = has_receipt(operation_id)
        LOG.info('event=maintenance.reboot_display operation_id=%s confirmed=%s', operation_id, str(confirmed).lower())
        try:
            subprocess.run([SYSTEMCTL, 'reboot'], timeout=10, check=True)
        except (OSError, subprocess.SubprocessError):
            operation['reboot_failed'] = True
            stage_state(operation).replace(STATE)
            raise


def restart(target):
    if target not in (*TARGETS, 'gateway'):
        raise ValueError('Acción no admitida')
    if os.geteuid() != 0:
        raise PermissionError('Se requieren permisos de mantenimiento')
    with open(LOCK, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = status()['operation']
        if previous and previous['state'] == 'pending':
            raise RuntimeError('Ya hay un reinicio pendiente')
        operation = {'id': uuid.uuid4().hex, 'target': target,
                     'requested_at': time.time(), 'before': snapshot()}
        STATE.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        command = [HELPER, 'finish-reboot', operation['id']] if target == 'gateway' else [SYSTEMCTL, 'restart', TARGETS[target]]
        if target == 'gateway':
            operation['display_until'] = time.monotonic() + DISPLAY_LIFETIME_S
        staged = stage_state(operation)
        try:
            subprocess.run(['/usr/bin/systemd-run', '--quiet', '--collect',
                            '--unit=modulinkr-maintenance-' + operation['id'],
                            '--on-active=3s', '--timer-property=AccuracySec=1s', *command],
                           capture_output=True, text=True, timeout=10, check=True)
            staged.replace(STATE)
        finally:
            staged.unlink(missing_ok=True)
        operation.pop('display_until', None)
        operation['state'] = 'pending'
        return {'operation': operation}


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s %(message)s')
    try:
        if len(sys.argv) == 3 and sys.argv[1] == 'finish-reboot':
            finish_reboot(sys.argv[2])
        elif len(sys.argv) == 2:
            result = status() if sys.argv[1] == 'status' else restart(sys.argv[1])
            print(json.dumps(result))
        else:
            raise ValueError('Se requiere una acción')
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
