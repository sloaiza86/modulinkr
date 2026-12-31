#!/usr/bin/env bash
# Prepara el temporizador sin incluir la renovación en el servicio de consultas.
set -euo pipefail

write_api_identity_units() {
    local service_user="$1" web_directory="$2" environment_file="$3" unit_directory="$4"
    cat > "$unit_directory/modulinkr-api-identity.service" <<EOF
[Unit]
Description=ModuLinkr API client certificate renewal
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$service_user
WorkingDirectory=$web_directory
EnvironmentFile=$environment_file
ExecStart="$web_directory/.venv/bin/python" "$web_directory/cloud_renewal.py" --with-mqtt
TimeoutStartSec=180
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=/etc/modulinkr/api-client /etc/modulinkr/mqtt-client
UMask=0077
EOF
    cat > "$unit_directory/modulinkr-api-identity.timer" <<'EOF'
[Unit]
Description=ModuLinkr API client certificate renewal schedule

[Timer]
OnBootSec=5min
OnCalendar=hourly
RandomizedDelaySec=5min
Persistent=true
Unit=modulinkr-api-identity.service

[Install]
WantedBy=timers.target
EOF
    chmod 0644 "$unit_directory/modulinkr-api-identity.service" "$unit_directory/modulinkr-api-identity.timer"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
    test "$#" -eq 3 || { printf 'ERROR: identity_install_arguments_invalid\n' >&2; exit 1; }
    id "$1" >/dev/null
    test -f "$2/cloud_renewal.py"
    test -x "$2/.venv/bin/python"
    test -f "$3"
    install -d -m 0700 -o "$1" -g "$(id -gn "$1")" /etc/modulinkr/api-client /etc/modulinkr/mqtt-client
    write_api_identity_units "$1" "$2" "$3" /etc/systemd/system
    systemctl daemon-reload
    systemctl enable --now modulinkr-api-identity.timer
    printf 'Timer: modulinkr-api-identity.timer\n'
fi
