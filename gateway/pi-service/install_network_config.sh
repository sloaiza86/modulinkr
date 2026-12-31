#!/usr/bin/env bash
# Instala el ayudante protegido sin aplicar perfiles de red.
set -euo pipefail
[ "$(id -u)" = 0 ] || { printf 'Se requiere root.\n' >&2; exit 1; }
ml_source=/opt/modulinkr/pi-service
ml_user="${1:-$(systemctl show modulinkr-web.service --property=User --value)}"
[[ "$ml_user" =~ ^[a-z_][a-z0-9_-]*$ ]] && [ "$(id -u "$ml_user")" -ne 0 ] || exit 1
command -v visudo >/dev/null
/usr/bin/python3 -I - "$ml_source" <<'PY'
import ast
from pathlib import Path
import stat
import sys
base = Path(sys.argv[1])
for path in (*base.parents, base):
    status = path.lstat()
    if not stat.S_ISDIR(status.st_mode) or status.st_uid or status.st_mode & 0o022:
        raise SystemExit('network_helper_directory_unsafe')
for name in ('network_config.py', 'network_profile.py', 'network_time.py'):
    status = (base/name).lstat()
    if not stat.S_ISREG(status.st_mode) or status.st_uid or status.st_mode & 0o022:
        raise SystemExit('network_helper_module_unsafe')
    ast.parse((base/name).read_text(), filename=name)
    print('Sintaxis:', name)
PY
if ! /usr/bin/python3 -I -c 'import dbus' >/dev/null 2>&1; then
    printf 'Comando: apt-get update\n'
    apt-get update
    printf 'Comando: apt-get install -y python3-dbus\n'
    apt-get install -y python3-dbus
fi
ml_backup="$(mktemp -d /var/tmp/modulinkr-network.XXXXXXXX)"
chmod 0700 "$ml_backup"
ml_paths=(/etc/sudoers.d/modulinkr-network)
for ml_index in "${!ml_paths[@]}"; do
    if [ -f "${ml_paths[$ml_index]}" ]; then cp -p "${ml_paths[$ml_index]}" "$ml_backup/$ml_index"; fi
done
ml_ok=0
restore_network_helper() {
    ml_code=$?
    trap - EXIT
    if [ "$ml_ok" = 0 ]; then
        for ml_index in "${!ml_paths[@]}"; do
            if [ -f "$ml_backup/$ml_index" ]; then
                cp -p "$ml_backup/$ml_index" "${ml_paths[$ml_index]}"
            else
                rm -f "${ml_paths[$ml_index]}"
            fi
        done
        printf 'Restauración: %s\n' "$ml_backup"
    fi
    exit "$ml_code"
}
trap restore_network_helper EXIT
install -d -o root -g root -m 0700 /run/modulinkr-network-change
ml_rule="$ml_backup/sudoers"
for ml_operation in inspect profile prepare activate confirm status time-status time-save; do
    printf '%s ALL=(root) NOPASSWD: /usr/bin/python3 -I %s/network_config.py %s\n' "$ml_user" "$ml_source" "$ml_operation" >> "$ml_rule"
done
visudo -cf "$ml_rule"
install -o root -g root -m 0440 "$ml_rule" /etc/sudoers.d/modulinkr-network
if systemctl is-active --quiet NetworkManager.service; then
/usr/bin/python3 -I "$ml_source/network_config.py" inspect <<<'{}' | /usr/bin/python3 -c '
import json, sys
value=json.load(sys.stdin)
if not value.get("ok"):
    raise SystemExit("El ayudante de red no está disponible.")
for interface in value["data"]["interfaces"]:
    print("Interfaz:", interface["name"], "tipo:", interface["kind"], "gestionada:", interface["managed"])
'
fi
ml_ok=1
printf 'Ayudante instalado: %s/network_config.py\n' "$ml_source"
printf 'Regla instalada: /etc/sudoers.d/modulinkr-network\n'
printf 'Respaldo: %s\n' "$ml_backup"
