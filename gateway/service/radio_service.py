#!/usr/bin/python3 -I
"""Pausa acotada y restauración del servicio durante la programación de radio."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

RUNTIME = Path('/run/modulinkr-radio-update')
HELPER = '/usr/local/libexec/modulinkr-radio-service'
UNIT = 'modulinkr-radio-restore'


def control(action, runtime=RUNTIME, run=subprocess.run):
    runtime.mkdir(mode=0o700, exist_ok=True)
    with (runtime / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = runtime / 'state.json'
        if action == 'pause':
            if state.exists():
                raise RuntimeError('radio_maintenance_active')
            active = run(['/usr/bin/systemctl', 'is-active', '--quiet', 'modulinkr-gateway.service'], timeout=5).returncode == 0
            state.write_text(json.dumps(dict(active=active)))
            state.chmod(0o600)
            try:
                run(['/usr/bin/systemd-run', '--quiet', '--collect', '--unit=' + UNIT, '--on-active=300s',
                     '--timer-property=AccuracySec=1s', HELPER, 'resume'], check=True, timeout=15)
                run(['/usr/bin/systemctl', 'stop', 'modulinkr-gateway.service'], check=True, timeout=20)
            except Exception:
                run(['/usr/bin/systemctl', 'stop', UNIT + '.timer'], timeout=15)
                if active:
                    run(['/usr/bin/systemctl', 'start', 'modulinkr-gateway.service'], check=True, timeout=20)
                state.unlink()
                raise
        elif action == 'resume':
            if state.exists():
                if json.loads(state.read_text())['active']:
                    run(['/usr/bin/systemctl', 'start', 'modulinkr-gateway.service'], check=True, timeout=20)
                state.unlink()
                run(['/usr/bin/systemctl', 'stop', UNIT + '.timer'], timeout=15)
        else:
            raise ValueError('radio_service_action_invalid')


if __name__ == '__main__':
    if os.geteuid() != 0 or len(sys.argv) != 2 or sys.argv[1] not in ('pause', 'resume'):
        raise SystemExit('radio_service_action_denied')
    try:
        control(sys.argv[1])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print('radio_service_control_failed', type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
