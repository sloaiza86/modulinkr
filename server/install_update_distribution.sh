#!/usr/bin/env bash
# Instala el lector de GitHub en un servicio separado de la API central.
set -euo pipefail
umask 077
directory="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = --compose ]; then
    shift
    compose=1
else
    compose=0
fi
if [[ "${EUID}" != 0 || "$#" -gt 1 || "${1:-}" = -* ]]; then
    printf 'Usage: install_update_distribution.sh [--compose] [catalog_public_key]\n' >&2
    exit 2
fi
if [ "$compose" -eq 1 ]; then
    source=/opt/modulinkr-container-source
    exec python3 -I "$source/deploy/install_compose_updates.py" server --preserve-layout \
        --compose-file "$source/deploy/server/compose.yml" --env-file /var/lib/modulinkr-bootstrap/compose.env \
        --public-key "${1:-$source/gateway/pi-service/update-catalog.pub}"
fi

test -x /opt/modulinkr/api/.venv/bin/python
test -f /opt/modulinkr/api/update_routes.py
getent group modulinkr-api >/dev/null
public_key="${1:-$directory/../gateway/pi-service/update-catalog.pub}"
bash "$directory/../tools/install_package_updates.sh" server "$public_key"
if ! id -u modulinkr-updates >/dev/null 2>&1; then
    useradd --system --gid modulinkr-api --no-create-home --shell /usr/sbin/nologin modulinkr-updates
fi
install -v -o root -g root -m 0644 "$directory/api/update_distribution.py" /opt/modulinkr/api/
install -v -o root -g root -m 0644 "$directory/../gateway/pi-service/update_catalog.py" /opt/modulinkr/
install -v -o root -g root -m 0644 "$directory/api/systemd/modulinkr-update-distribution.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable modulinkr-update-distribution.service
systemctl restart modulinkr-update-distribution.service
systemctl is-active modulinkr-update-distribution.service
