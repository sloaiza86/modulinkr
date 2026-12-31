#!/usr/bin/env bash
# Instala la cola de eventos sin modificar credenciales ni borrar datos.
set -euo pipefail
ml_source="$(cd "$(dirname "$0")" && pwd)"
ml_target="$(systemctl show modulinkr-gateway.service --property=WorkingDirectory --value)"
ml_web="$(systemctl show modulinkr-web.service --property=WorkingDirectory --value)"
test -f "$ml_target/gateway_service.py"
test -f "$ml_web/web_service.py"
test "$(realpath "$ml_target/..")" = "$(realpath "$ml_web/..")"
ml_files=(operational_events.py gateway_metrics.py buffer.py gateway_service.py protocol.py firmware_release.py mesh_config.py wifi_recovery_client.py sqlite_contention.py)
python3 - "$ml_source" "${ml_files[@]}" <<'PY'
import ast
from pathlib import Path
import sys
for name in sys.argv[2:]:
    ast.parse((Path(sys.argv[1])/name).read_text(), filename=name)
    print('Sintaxis:', name)
PY
ml_backup="$(sudo mktemp -d /var/tmp/modulinkr-events.XXXXXXXX)"
for ml_file in "${ml_files[@]}"; do
    if [ -f "$ml_target/$ml_file" ]; then sudo cp -p "$ml_target/$ml_file" "$ml_backup/$ml_file"; fi
done
ml_changed=0
ml_ok=0
restore_event_log() {
    ml_exit=$?
    trap - EXIT
    if [ "$ml_ok" -eq 0 ] && [ "$ml_changed" -eq 1 ]; then
        sudo systemctl stop modulinkr-gateway.service || true
        for ml_file in "${ml_files[@]}"; do
            if sudo test -f "$ml_backup/$ml_file"; then sudo cp -p "$ml_backup/$ml_file" "$ml_target/$ml_file"; else sudo rm -f "$ml_target/$ml_file"; fi
        done
        sudo systemctl start modulinkr-gateway.service || true
        printf 'Restauración: %s\n' "$ml_backup"
    fi
    exit "$ml_exit"
}
trap restore_event_log EXIT
sudo systemctl stop modulinkr-gateway.service
ml_changed=1
for ml_file in "${ml_files[@]}"; do
    sudo install -v -m 0644 "$ml_source/$ml_file" "$ml_target/$ml_file"
done
sudo systemctl start modulinkr-gateway.service
sleep 3
sudo systemctl is-active --quiet modulinkr-gateway.service
ml_ok=1
printf 'Servicio activo: modulinkr-gateway.service\nRespaldo: %s\n' "$ml_backup"
