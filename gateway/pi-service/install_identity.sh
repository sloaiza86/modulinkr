#!/usr/bin/env bash
# Actualiza la identidad física y la separación de datos del gateway.
set -euo pipefail
ml_runtime_only=0
case "${1:-}" in --runtime-only) ml_runtime_only=1;; '') ;; *) printf 'Argumento no válido: %s\n' "$1" >&2; exit 2;; esac
ml_stage="$(cd "$(dirname "$0")/../.." && pwd)"
ml_service="$(systemctl show modulinkr-gateway.service --property=WorkingDirectory --value)"
ml_web="$(systemctl show modulinkr-web.service --property=WorkingDirectory --value)"
test -f "$ml_service/gateway_service.py"
test -f "$ml_web/web_service.py"
test "$(realpath "$ml_service/..")" = "$(realpath "$ml_web/..")"
ml_source_file() {
  if [ "$1" = pi-service/durable_queue.py ]; then
    printf '%s/server/consumer/durable_queue.py' "$ml_stage"
  else
    printf '%s/gateway/%s' "$ml_stage" "$1"
  fi
}
ml_files=(
  pi-service/nodo.bin pi-service/nodo.bin.version pi-service/nodo-app.bin pi-service/nodo-app.bin.sha256 pi-service/nodo-app.bin.version
  pi-service/identity.py pi-service/buffer.py pi-service/protocol.py pi-service/firmware_images.py pi-service/firmware_release.py
  pi-service/rak_policy.json pi-service/rak_firmware.py pi-service/rak_commission.py
  pi-service/gateway_service.py pi-service/mqtt_publisher.py pi-service/radio_rx_parser.py
  pi-service/operational_events.py pi-service/gateway_diagnostics.py pi-service/bacnet_service.py pi-service/backup_snapshot.py
  pi-service/mesh_config.py pi-service/gateway_metrics.py pi-service/node_locations.py pi-service/backup_radio_profile.py
  pi-service/sqlite_contention.py pi-service/durable_queue.py pi-service/node_commands.py pi-service/node_maintenance.py pi-service/modbus_command.py
  pi-web/identityapi.py pi-web/node_contract.py pi-web/web_service.py pi-web/gui_v2.py pi-web/configapi.py
  pi-web/otaapi.py pi-web/firmwaremeta.py pi-web/netstatus.py pi-web/mqttapi.py
  pi-web/debugapi.py pi-web/radioapi.py
  pi-web/node_backup_api.py pi-web/cloud_client.py pi-web/update_gateway.py pi-web/settingsapi.py pi-web/diagnosticsapi.py
  pi-web/setup_backup_restore.py pi-web/operating_gateway_recovery.py pi-web/gateway_replacement_access.py
  pi-web/systemapi.py pi-web/supervision.py pi-web/commandapi.py
  pi-web/assistant_identity.py pi-web/assistant_api.py pi-web/assistant_sessions.py
  pi-web/lirki_store.py pi-web/lirki_reports.py pi-web/lirki_cleanup.py pi-web/lirki_controls.py
  pi-web/host_resources.py pi-web/gateway_observations.py pi-web/event_observer.py pi-web/certificate_timing.py
  pi-web/dataapi.py pi-web/maintenanceapi.py pi-web/locationapi.py
  pi-web/static/rak-onboarding.js
)
if [ "$ml_runtime_only" -eq 1 ]; then
  ml_runtime_files=()
  for ml_file in "${ml_files[@]}"; do
    case "$ml_file" in pi-service/nodo.bin*|pi-service/nodo-app.bin*) ;; *) ml_runtime_files+=("$ml_file");; esac
  done
  ml_files=("${ml_runtime_files[@]}")
fi
python3 - "$ml_stage" "$ml_runtime_only" <<'PY'
import ast
from pathlib import Path
import sys
root=Path(sys.argv[1])
sys.path.insert(0,str(root/'gateway/pi-web'))
sys.path.insert(0,str(root/'gateway/pi-service'))
if sys.argv[2]!='1':
    from firmware_images import verify_node_pair
    try:
        version,digest=verify_node_pair(root/'gateway/pi-service')
    except (OSError,ValueError) as error:
        raise SystemExit(str(error)) from None
    print(f'node_package version={version} application_sha256={digest}')
for path in root.glob('gateway/*/*.py'):
    ast.parse(path.read_text(), filename=str(path))
    print('Sintaxis:', path.name)
PY

"$ml_web/.venv/bin/python" -B -I - "$ml_stage/gateway/pi-web" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import configapi
print('Importación comprobada: configapi, rak_commission y rak_firmware', flush=True)
PY

ml_db="$(sudo python3 - <<'PY'
from pathlib import Path
import subprocess
pid=subprocess.check_output(['systemctl','show','modulinkr-gateway.service','--property=MainPID','--value'],text=True).strip()
env=dict(item.split('=',1) for item in Path('/proc/'+pid+'/environ').read_bytes().decode().split('\0') if '=' in item)
path=Path(env.get('MODULINKR_DB','/home/practica/modulinkr_buffer.db'))
if not path.is_absolute() or not path.is_file(): raise SystemExit('No se pudo localizar la base operativa del gateway.')
print(path)
PY
)"
ml_backup="$(mktemp -d)"
for ml_file in "${ml_files[@]}"; do
  ml_relative="${ml_file#*/}"
  case "$ml_file" in pi-service/*) ml_target="$ml_service/$ml_relative";; *) ml_target="$ml_web/$ml_relative";; esac
  test -f "$(ml_source_file "$ml_file")"
  mkdir -p "$ml_backup/$(dirname "$ml_file")"
  if [ -f "$ml_target" ]; then cp -p "$ml_target" "$ml_backup/$ml_file"; fi
done
ml_copy_database() {
  sudo python3 - "$1" "$2" "$3" <<'PY'
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import time

source, target = map(Path, sys.argv[1:3])
restore = sys.argv[3] == 'restore'
output = target if restore else target.with_suffix('.partial')
os.umask(0o077)
deadline = time.monotonic() + 120

def check_deadline(status, remaining, total):
    if time.monotonic() >= deadline:
        raise TimeoutError('gateway_backup_database_busy')

with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as current:
    if restore and current.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
        raise RuntimeError('gateway_backup_database_invalid')
    with closing(sqlite3.connect(output.as_uri() + ('?mode=rw' if restore else '?mode=rwc'), uri=True)) as saved:
        current.backup(saved, pages=256, progress=check_deadline)
        if saved.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise RuntimeError('gateway_backup_database_invalid')
if not restore:
    # La reversión solo puede elegir una copia completa que haya pasado la comprobación.
    output.replace(target)
print('SQLite:', target)
PY
}
ml_installed=0
restore_identity() {
  ml_exit=$?
  trap - EXIT
  if [ "$ml_installed" -eq 0 ]; then
    sudo systemctl stop modulinkr-web.service modulinkr-gateway.service || true
    for ml_file in "${ml_files[@]}"; do
      ml_relative="${ml_file#*/}"
      case "$ml_file" in pi-service/*) ml_target="$ml_service/$ml_relative";; *) ml_target="$ml_web/$ml_relative";; esac
      case "$ml_file" in *.sh) ml_mode=0755;; *) ml_mode=0644;; esac
      if [ -f "$ml_backup/$ml_file" ]; then sudo install -v -m "$ml_mode" "$ml_backup/$ml_file" "$ml_target"; else sudo rm -f "$ml_target"; fi
    done
    if [ -f "$ml_backup/buffer.db" ]; then
      ml_copy_database "$ml_db" "$ml_backup/failed-buffer.db" save
      ml_copy_database "$ml_backup/buffer.db" "$ml_db" restore
    fi
    sudo systemctl start modulinkr-gateway.service modulinkr-web.service || true
  fi
  exit "$ml_exit"
}
trap restore_identity EXIT
sudo systemctl stop modulinkr-web.service modulinkr-gateway.service
ml_copy_database "$ml_db" "$ml_backup/buffer.db" save
for ml_file in "${ml_files[@]}"; do
  ml_relative="${ml_file#*/}"
  case "$ml_file" in pi-service/*) ml_target="$ml_service/$ml_relative";; *) ml_target="$ml_web/$ml_relative";; esac
  case "$ml_file" in *.sh) ml_mode=0755;; *) ml_mode=0644;; esac
  sudo install -v -m "$ml_mode" "$(ml_source_file "$ml_file")" "$ml_target"
done
sudo systemctl start modulinkr-gateway.service modulinkr-web.service
sudo python3 - <<'PY'
from pathlib import Path
import ssl
import subprocess
import time
from urllib.request import urlopen

def ready(timeout=60):
    deadline = time.monotonic() + timeout
    previous = None
    successes = 0
    attempts = 0
    print('Comprobando visor: plazo=' + str(timeout) + ' s, respuestas estables=3', flush=True)
    while time.monotonic() < deadline:
        attempts += 1
        pid = subprocess.check_output(['systemctl', 'show', 'modulinkr-web.service',
                                      '--property=MainPID', '--value'], text=True).strip()
        try:
            args = Path('/proc/' + pid + '/cmdline').read_bytes().decode().split('\0')
            if 'container_viewer' in args:
                values = Path('/proc/' + pid + '/environ').read_bytes().split(b'\0')
                port = int(next((item.partition(b'=')[2] for item in values if item.startswith(b'MODULINKR_WEB_PORT=')), b'443'))
                scheme = 'https'
            else:
                port = int(args[args.index('--port') + 1])
                scheme = 'https' if '--ssl-certfile' in args else 'http'
            if not 1 <= port <= 65535:
                raise ValueError('Puerto no válido')
            url = scheme + '://127.0.0.1:' + str(port) + '/login'
            context = ssl._create_unverified_context() if scheme == 'https' else None
            with urlopen(url, context=context, timeout=2) as response:
                if response.status != 200:
                    raise ValueError('Respuesta HTTP no válida')
            successes = successes + 1 if pid == previous else 1
            previous = pid
            print('Visor HTTP 200: PID=' + pid + ', respuestas=' + str(successes) + '/3', flush=True)
            if successes >= 3:
                print('Visor comprobado:', url, 'PID:', pid)
                return True
        except (OSError, ValueError) as error:
            print('Visor pendiente: intento=' + str(attempts) + ', PID=' + pid + ', error=' + str(error), flush=True)
            previous = None
            successes = 0
        time.sleep(2)
    return False

if not ready():
    subprocess.run(['journalctl', '-u', 'modulinkr-web.service', '-n', '40', '--no-pager'], check=False)
    raise SystemExit('El visor no respondió de forma estable dentro de 60 segundos.')
PY
sudo systemctl is-active --quiet modulinkr-gateway.service
sudo systemctl is-active --quiet modulinkr-web.service
ml_installed=1
printf 'Servicios activos: modulinkr-gateway.service, modulinkr-web.service\nCopia previa: %s\n' "$ml_backup"
