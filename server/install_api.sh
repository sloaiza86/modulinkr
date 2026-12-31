#!/usr/bin/env bash
# Instala la API en paralelo al acceso SQL vigente; no cambia PostgreSQL remoto ni MQTT.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
test -f /etc/os-release
. /etc/os-release
test "$ID" = ubuntu || { printf 'ERROR: ubuntu_required\n' >&2; exit 1; }
api_source="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = --refresh-runtime ]; then
    shift
    exec /opt/modulinkr/api/.venv/bin/python -I -B "$api_source/api/install_native_update.py" "$@"
fi
api_host=""
api_certificate=""
api_key=""
api_backup=""
api_backup_password=""
api_port=443
publish_certificate_inventory=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --host) api_host="$2"; shift 2 ;;
        --port) api_port="$2"; shift 2 ;;
        --root-backup-passphrase-file) api_backup_password="$2"; shift 2 ;;
        --certificate) api_certificate="$2"; shift 2 ;;
        --key) api_key="$2"; shift 2 ;;
        --root-backup-dir) api_backup="$2"; shift 2 ;;
        --certificate-inventory) publish_certificate_inventory=1; shift ;;
        *) printf 'ERROR: unknown_argument %s\n' "$1" >&2; exit 1 ;;
    esac
done
[[ "$api_port" =~ ^[1-9][0-9]{0,4}$ ]] && (( api_port <= 65535 )) ||
    { printf 'ERROR: api_https_port_invalid\n' >&2; exit 1; }
if [ -z "$api_host" ]; then read -r -p 'API DNS name or IP: ' api_host; fi
[[ "$api_host" =~ ^[a-zA-Z0-9][a-zA-Z0-9.:-]{0,252}$ ]] || { printf 'ERROR: api_hostname_invalid\n' >&2; exit 1; }
if [ -z "$api_certificate" ] && [ -z "$api_key" ]; then
    if [ -f "/etc/letsencrypt/live/$api_host/fullchain.pem" ]; then
        api_certificate="/etc/letsencrypt/live/$api_host/fullchain.pem"
        api_key="/etc/letsencrypt/live/$api_host/privkey.pem"
    elif [ -f /etc/mosquitto/certs/fullchain.pem ]; then
        api_certificate=/etc/mosquitto/certs/fullchain.pem
        api_key=/etc/mosquitto/certs/privkey.pem
    else
        api_certificate=/etc/mosquitto/certs/server.crt
        api_key=/etc/mosquitto/certs/server.key
    fi
fi
test -f "$api_certificate" && test -f "$api_key" || { printf 'ERROR: server_certificate_not_found\n' >&2; exit 1; }
test -f /etc/modulinkr/database.env
. /etc/modulinkr/database.env
test -n "${MODULINKR_DB_NAME:-}"
unset MODULINKR_DB_PASSWORD
api_ready="$(sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d "$MODULINKR_DB_NAME" -tAc \
    "SELECT to_regclass('public.deployment_readers') IS NOT NULL AND to_regclass('public.operational_events') IS NOT NULL")"
test "$api_ready" = t || { printf 'ERROR: database_migrations_required\n' >&2; exit 1; }
if [ ! -f /var/lib/modulinkr-pki/initialized.json ]; then
    test -n "$api_backup" && test -d "$api_backup" || { printf 'ERROR: protected_root_backup_directory_required\n' >&2; exit 1; }
fi
if [ -f /etc/nginx/conf.d/modulinkr-api.conf ]; then
    test -f /etc/modulinkr/api.env || { printf 'ERROR: existing_nginx_configuration_requires_review\n' >&2; exit 1; }
elif command -v nginx >/dev/null 2>&1; then
    # La configuración completa puede contener secretos; solo se analiza en memoria.
    python3 - "$api_host" <<'PY'
import re,subprocess,sys
result=subprocess.run(['nginx','-T'],capture_output=True,text=True,check=True)
for names in re.findall(r'\bserver_name\s+([^;]+);',result.stdout):
    if sys.argv[1] in names.split(): raise SystemExit('ERROR: existing_nginx_hostname_requires_review')
PY
fi
api_new_nginx=0
command -v nginx >/dev/null 2>&1 || api_new_nginx=1
api_nginx_mask=/run/modulinkr-api-nginx-mask
api_nginx_enabled="$(systemctl is-enabled nginx.service 2>/dev/null || true)"
if [[ "$api_nginx_enabled" = masked* ]] && [ ! -f "$api_nginx_mask" ]; then
    printf 'ERROR: nginx_administratively_masked\n' >&2
    exit 1
fi
if [ "$api_new_nginx" -eq 1 ] && [ ! -f "$api_nginx_mask" ]; then
    # Se evita que el paquete publique su sitio predeterminado antes de configurar HTTPS.
    systemctl mask --runtime nginx.service
    install -m 0600 /dev/null "$api_nginx_mask"
fi
printf 'Command: apt-get update\n'
apt-get update
printf 'Command: apt-get install -y python3-venv nginx curl gpg ca-certificates openssl openssh-client\n'
apt-get install -y python3-venv nginx curl gpg ca-certificates openssl openssh-client
if ! command -v step >/dev/null 2>&1 || ! command -v step-ca >/dev/null 2>&1; then
    install -d -m 0755 /etc/apt/keyrings
    curl --fail --silent --show-error --location https://packages.smallstep.com/keys/apt/repo-signing-key.gpg \
        -o /etc/apt/keyrings/smallstep.asc
    chmod 0644 /etc/apt/keyrings/smallstep.asc
    cat > /etc/apt/sources.list.d/smallstep.sources <<'EOF'
Types: deb
URIs: https://packages.smallstep.com/stable/debian
Suites: debs
Components: main
Signed-By: /etc/apt/keyrings/smallstep.asc
EOF
    printf 'Command: apt-get update\n'
    apt-get update
    printf 'Command: apt-get install -y step-cli step-ca\n'
    apt-get install -y step-cli step-ca
fi
test "$(command -v step-ca)" = /usr/bin/step-ca || { printf 'ERROR: unexpected_step_ca_binary_path\n' >&2; exit 1; }
for api_user in modulinkr-api modulinkr-pki; do
    if ! id -u "$api_user" >/dev/null 2>&1; then
        useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$api_user"
    fi
done
install -d -m 0755 /opt/modulinkr/api
python3 -I -B - "$api_source/lib" <<'PY'
import os
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from consumer_runtime import ensure_parent
os.umask(0o022)
ensure_parent(Path('/opt/modulinkr/consumer'), 0)
PY
install -v -m 0644 "$api_source/consumer/durable_queue.py" "$api_source/consumer/service_diagnostics.py" /opt/modulinkr/consumer/
install -d -m 0700 -o modulinkr-api -g modulinkr-api /var/lib/modulinkr-api /var/lib/modulinkr-api/step
install -d -m 0750 -o root -g modulinkr-api /etc/modulinkr
for api_file in "$api_source/api/"*.py "$api_source/api/requirements.txt" "$api_source/api/user-profile-labels.es.json" "$api_source/api/mcp_access.sql"; do
    install -v -m 0644 "$api_file" /opt/modulinkr/api/
done
install -v -m 0644 "$api_source/requirements-mcp.txt" /opt/modulinkr/
install -v -m 0644 "$api_source/../gateway/pi-service/node_locations.py" /opt/modulinkr/node_locations.py
install -v -m 0644 "$api_source/../gateway/pi-service/update_catalog.py" /opt/modulinkr/update_catalog.py
(
    umask 022
    if [ ! -x /opt/modulinkr/api/.venv/bin/python ]; then
        printf 'Command: python3 -m venv /opt/modulinkr/api/.venv\n'
        python3 -m venv /opt/modulinkr/api/.venv
    fi
    printf 'Command: /opt/modulinkr/api/.venv/bin/pip install -r /opt/modulinkr/requirements-mcp.txt\n'
    /opt/modulinkr/api/.venv/bin/pip install -r /opt/modulinkr/requirements-mcp.txt
)
cd /opt/modulinkr
/opt/modulinkr/api/.venv/bin/python - "$api_host" "$api_certificate" "$api_key" <<'PY'
import sys
from api.configure_proxy import server_identity
server_identity(*sys.argv[1:])
print('Server certificate: hostname and key verified')
PY
if [ ! -f /var/lib/modulinkr-pki/initialized.json ]; then
    api_pki_args=(--root-backup-dir "$api_backup")
    if [ -n "$api_backup_password" ]; then
        api_pki_args+=(--root-backup-passphrase-file "$api_backup_password")
    fi
    /opt/modulinkr/api/.venv/bin/python -m api.pki "${api_pki_args[@]}"
fi
test ! -f /var/lib/modulinkr-pki/secrets/root_ca_key
/opt/modulinkr/api/.venv/bin/python -m api.pki --configure-client-profile
/opt/modulinkr/api/.venv/bin/python -m api.viewer_provisioning --if-configured
chown -R modulinkr-pki:modulinkr-pki /var/lib/modulinkr-pki
chmod 0700 /var/lib/modulinkr-pki
chown root:modulinkr-api /etc/modulinkr/pki
chmod 0750 /etc/modulinkr/pki
chown modulinkr-api:modulinkr-api /etc/modulinkr/pki/provisioner-password
chmod 0600 /etc/modulinkr/pki/provisioner-password
if [ ! -f /etc/modulinkr/api-proxy-secret ]; then
    /opt/modulinkr/api/.venv/bin/python - <<'PY'
import secrets
from api.pki import write_new
write_new('/etc/modulinkr/api-proxy-secret',secrets.token_hex(32))
PY
fi
chown modulinkr-api:modulinkr-api /etc/modulinkr/api-proxy-secret
chmod 0600 /etc/modulinkr/api-proxy-secret
sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d "$MODULINKR_DB_NAME" < "$api_source/api/database_role.sql"
# Se comprueba peer antes de habilitar un servicio que dependa de ese acceso local.
runuser -u modulinkr-api -- psql -X -h /var/run/postgresql -d "$MODULINKR_DB_NAME" -v ON_ERROR_STOP=1 -c 'SELECT current_user'
python3 - "$MODULINKR_DB_NAME" <<'PY'
import os,re,sys
name=sys.argv[1]
if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,62}',name): raise SystemExit('ERROR: database_name_invalid')
path='/etc/modulinkr/api.env'
descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
with os.fdopen(descriptor,'w') as output:
    output.write('MODULINKR_API_DB_NAME='+name+'\nMODULINKR_API_DB_USER=modulinkr-api\n')
    output.write('MODULINKR_MCP_PORT=8082\n')
os.chmod(path,0o600)
PY
bash "$api_source/install_query_access.sh"
install -v -m 0644 "$api_source/api/systemd/modulinkr-api.service" /etc/systemd/system/
install -v -m 0644 "$api_source/api/systemd/modulinkr-pki.service" /etc/systemd/system/
install -v -m 0644 "$api_source/api/systemd/modulinkr-alarms.service" /etc/systemd/system/
api_candidate="$(mktemp /etc/nginx/conf.d/.modulinkr-api.XXXXXXXX)"
api_previous=""
if [ -f /etc/nginx/conf.d/modulinkr-api.conf ]; then
    api_previous="$(mktemp /etc/nginx/conf.d/.modulinkr-api-backup.XXXXXXXX)"
    cp /etc/nginx/conf.d/modulinkr-api.conf "$api_previous"
fi
trap 'rm -f "$api_candidate"; if [ -n "$api_previous" ]; then rm -f "$api_previous"; fi' EXIT
/opt/modulinkr/api/.venv/bin/python -m api.configure_proxy --host "$api_host" --port "$api_port" \
    --certificate "$api_certificate" --key "$api_key" --output "$api_candidate"
mv "$api_candidate" /etc/nginx/conf.d/modulinkr-api.conf
if ! nginx -t; then
    if [ -n "$api_previous" ]; then mv "$api_previous" /etc/nginx/conf.d/modulinkr-api.conf
    else rm -f /etc/nginx/conf.d/modulinkr-api.conf; fi
    exit 1
fi
if [ "$api_new_nginx" -eq 1 ] || [ -f "$api_nginx_mask" ]; then rm -f /etc/nginx/sites-enabled/default; fi
if [ -f "$api_nginx_mask" ]; then
    systemctl unmask --runtime nginx.service
    rm -f "$api_nginx_mask"
fi
systemctl daemon-reload
systemctl enable --now modulinkr-pki.service
systemctl restart modulinkr-pki.service
systemctl enable --now modulinkr-api.service
systemctl restart modulinkr-api.service
systemctl enable --now modulinkr-alarms.service
systemctl restart modulinkr-alarms.service
systemctl enable --now nginx.service
systemctl reload nginx.service
if [ -d /etc/letsencrypt/renewal-hooks/deploy ]; then
    cat > /etc/letsencrypt/renewal-hooks/deploy/61-modulinkr-api.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if systemctl is-active --quiet nginx.service; then nginx -t && systemctl reload nginx.service; fi
EOF
    chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/61-modulinkr-api.sh
fi
systemctl is-active modulinkr-api.service modulinkr-pki.service modulinkr-alarms.service nginx.service
if [ "$publish_certificate_inventory" -eq 1 ]; then
    for inventory_unit in modulinkr-certificate-inventory.service modulinkr-certificate-inventory.timer; do
        install -v -m 0644 "$api_source/api/systemd/$inventory_unit" /etc/systemd/system/
    done
    systemctl daemon-reload
    systemctl enable --now modulinkr-certificate-inventory.timer
fi
api_authority="$api_host"
if [ "$api_port" -ne 443 ]; then api_authority="$api_host:$api_port"; fi
printf 'API endpoint: https://%s/api/v1/\n' "$api_authority"
printf 'PostgreSQL listener: unchanged\nMQTT listener: unchanged\n'
