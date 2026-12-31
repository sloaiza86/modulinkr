#!/usr/bin/env bash
# Actualiza la publicación de observaciones sin sustituir configuración operativa.
set -euo pipefail
ml_source="$(cd "$(dirname "$0")" && pwd)"
ml_target="$(systemctl show modulinkr-gateway.service --property=WorkingDirectory --value)"
test -f "$ml_target/gateway_metrics.py"
python3 - "$ml_source/gateway_metrics.py" <<'PY'
import ast,sys
from pathlib import Path
ast.parse(Path(sys.argv[1]).read_text())
print('Sintaxis:',sys.argv[1])
PY
ml_backup="$(sudo mktemp -d /var/tmp/modulinkr-observations.XXXXXXXX)"
sudo cp -p "$ml_target/gateway_metrics.py" "$ml_backup/gateway_metrics.py"
ml_ok=0
restore_observations() {
    ml_exit=$?
    trap - EXIT
    if [ "$ml_ok" -eq 0 ]; then
        sudo systemctl stop modulinkr-gateway.service || true
        sudo cp -p "$ml_backup/gateway_metrics.py" "$ml_target/gateway_metrics.py"
        sudo systemctl start modulinkr-gateway.service || true
    fi
    exit "$ml_exit"
}
trap restore_observations EXIT
sudo systemctl stop modulinkr-gateway.service
sudo install -v -m 0644 "$ml_source/gateway_metrics.py" "$ml_target/gateway_metrics.py"
sudo systemctl start modulinkr-gateway.service
sleep 2
systemctl is-active modulinkr-gateway.service
ml_ok=1
printf 'Respaldo: %s\n' "$ml_backup"
