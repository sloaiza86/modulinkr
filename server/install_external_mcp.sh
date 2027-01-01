#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
source_dir="$(cd "$(dirname "$0")" && pwd)"
deployment="$1"
host="$2"
if ! id -u modulinkr-mcp >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin modulinkr-mcp
fi
test "$(id -nG modulinkr-mcp)" = modulinkr-mcp
test "$(getent passwd modulinkr-mcp | cut -d: -f7)" = /usr/sbin/nologin
. /etc/modulinkr/api.env
cd /opt/modulinkr
python=/opt/modulinkr/api/.venv/bin/python
runuser -u modulinkr-mcp -- "$python" -B -c 'import api.mcp_service'
"$python" -B -m api.mcp_install "$deployment" "$host" modulinkr |
    runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -h /var/run/postgresql -d "$MODULINKR_API_DB_NAME"
runuser -u modulinkr-mcp -- psql -X -v ON_ERROR_STOP=1 -h /var/run/postgresql -d "$MODULINKR_API_DB_NAME" \
    -c 'SELECT deployment,enabled FROM modulinkr_mcp.service'
umask 077
printf 'MODULINKR_API_DB_NAME=%s\nMODULINKR_MCP_PORT=%s\nMODULINKR_MCP_DEPLOYMENT=%s\n' \
    "$MODULINKR_API_DB_NAME" "$MODULINKR_MCP_PORT" "$deployment" > /etc/modulinkr/external-mcp.env
install -v -m 0644 "$source_dir/api/systemd/modulinkr-external-mcp.service" /etc/systemd/system/
install -d -m 0755 /opt/modulinkr/keycloak
install -v -m 0644 "$source_dir/keycloak/"{__init__,activate,artifacts,installation,management,mcp_client,mcp_registration,realm,security_events}.py \
    "$source_dir/keycloak/release.json" /opt/modulinkr/keycloak/
"$python" -EBs -c 'import keycloak.mcp_registration'
install -v -m 0644 "$source_dir/api/systemd/modulinkr-mcp-registration.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now modulinkr-mcp-registration.service
systemctl enable modulinkr-external-mcp.service
systemctl restart modulinkr-external-mcp.service
systemctl is-active --quiet modulinkr-external-mcp.service
