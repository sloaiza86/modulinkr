#!/usr/bin/env bash
# Prepara el instalador local y su clave pública de confianza.
set -euo pipefail
if [[ "${EUID}" != 0 || "$#" != 2 ]]; then
    printf 'Usage: install_package_updates.sh gateway|server catalog_public_key\n' >&2
    exit 2
fi
service="$(cd "$(dirname "$0")" && pwd)"
runtime=/usr/local/libexec/modulinkr-updates
public_key="$(realpath -e -- "$2")"
case "$1" in
    gateway)
        python=/opt/modulinkr/web/.venv/bin/python
        test "$(systemctl show -p WorkingDirectory --value modulinkr-web.service)" = /opt/modulinkr/web
        test "$(systemctl show -p WorkingDirectory --value modulinkr-gateway.service)" = /opt/modulinkr/service
        user="$(systemctl show -p User --value modulinkr-web.service)"
        [[ "$user" =~ ^[a-z_][a-z0-9_-]*$ && "$(id -u "$user")" != 0 ]]
        ;;
    server)
        python=/opt/modulinkr/api/.venv/bin/python
        ;;
    *) exit 2 ;;
esac
test -x "$python"
"$python" -I - "$public_key" <<'PY'
from pathlib import Path
import sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
if not isinstance(load_pem_public_key(Path(sys.argv[1]).read_bytes()), Ed25519PublicKey):
    raise SystemExit('update_catalog_key_invalid')
PY
install -d -o root -g root -m 0755 "$runtime" /opt/modulinkr/update-versions /var/lib/modulinkr-package-update
if [ "$public_key" != /etc/modulinkr/update-catalog.pub ]; then
    install -v -o root -g root -m 0644 "$public_key" /etc/modulinkr/update-catalog.pub
fi
install -v -o root -g root -m 0644 "$service/verify_viewer_build.py" "$service/"update_{catalog,handoff,install,space}.py \
    "$service/installer_$1.py" "$runtime/"

if [ "$1" = gateway ]; then
    install -v -o root -g root -m 0644 "$service/systemd/"modulinkr-package-{update,recovery}.service /etc/systemd/system/
    helper="$(mktemp /usr/local/libexec/.modulinkr-start-update.XXXXXXXX)"
    sudoers="$(mktemp /etc/sudoers.d/.modulinkr-package-update.XXXXXXXX)"
    trap 'rm -f -- "$helper" "$sudoers"' EXIT
    cat > "$helper" <<'SH'
#!/bin/sh
[ "$#" = 0 ] || exit 2
exec /usr/bin/systemctl start --no-block modulinkr-package-update.service
SH
    chmod 0755 "$helper"
    mv -fT "$helper" /usr/local/libexec/modulinkr-start-update
    printf '%s ALL=(root) NOPASSWD: /usr/local/libexec/modulinkr-start-update ""\n' "$user" > "$sudoers"
    chmod 0440 "$sudoers"
    /usr/sbin/visudo -cf "$sudoers"
    mv -fT "$sudoers" /etc/sudoers.d/modulinkr-package-update
    recovery=modulinkr-package-recovery.service
    units=(modulinkr-gateway.service modulinkr-web.service)
    if [ "$(systemctl show -p LoadState --value modulinkr-bacnet.service)" = loaded ]; then
        units+=(modulinkr-bacnet.service)
    fi
else
    server_api="$service/../../server/api"
    install -v -o root -g root -m 0644 "$server_api/systemd/modulinkr-server-package-recovery.service" \
        "$server_api/systemd/modulinkr-server-operations.service" /etc/systemd/system/
    install -v -o root -g root -m 0644 "$server_api/server_update_worker.py" "$runtime/"
    recovery=modulinkr-server-package-recovery.service
    units=(modulinkr-api.service modulinkr-consumer.service modulinkr-alarms.service modulinkr-update-distribution.service)
    for unit in modulinkr-server-tls-renewal.service modulinkr-monitor.service modulinkr-external-mqtt.service modulinkr-external-mcp.service modulinkr-mcp-registration.service modulinkr-query-access.service; do
        if [ "$(systemctl show -p LoadState --value "$unit")" = loaded ]; then
            units+=("$unit")
        fi
    done
fi
for unit in "${units[@]}"; do
    dropin="/etc/systemd/system/$unit.d"
    install -d -o root -g root -m 0755 "$dropin"
    printf '[Unit]\nRequires=%s\nAfter=%s\n' "$recovery" "$recovery" > "$dropin/package-recovery.conf"
    if [ "$1" = server ]; then
        printf '[Service]\nExecCondition=/usr/bin/test ! -e /var/lib/modulinkr-package-update/postgres-review\n' \
            >> "$dropin/package-recovery.conf"
    fi
    chmod 0644 "$dropin/package-recovery.conf"
done
systemctl daemon-reload
systemctl enable --now "$recovery"
if [ "$1" = server ]; then
    systemctl enable --now modulinkr-server-operations.service
fi
