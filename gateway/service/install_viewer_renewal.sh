#!/usr/bin/env bash
# Instala el temporizador y autoriza únicamente el reinicio del visor.
set -euo pipefail

write_viewer_renewal_units() {
    local service_user="$1" web_directory="$2" environment_file="$3" unit_directory="$4"
    cat > "$unit_directory/modulinkr-viewer-renewal.service" <<EOF
[Unit]
Description=ModuLinkr managed public viewer certificate renewal
After=modulinkr-web.service
ConditionPathExists=/var/lib/modulinkr-web/tls/live/mode

[Service]
Type=oneshot
User=$service_user
WorkingDirectory=$web_directory
EnvironmentFile=$environment_file
ExecStart="$web_directory/.venv/bin/python" "$web_directory/viewer_renewal.py"
ExecStopPost="$web_directory/.venv/bin/python" "$web_directory/viewer_renewal.py" --recover
TimeoutStartSec=240
TimeoutStopSec=70
UMask=0077
EOF
    cat > "$unit_directory/modulinkr-viewer-renewal.timer" <<'EOF'
[Unit]
Description=ModuLinkr public viewer certificate renewal schedule

[Timer]
OnBootSec=1min
OnCalendar=hourly
RandomizedDelaySec=5min
Persistent=true
Unit=modulinkr-viewer-renewal.service

[Install]
WantedBy=timers.target
EOF
    chmod 0644 "$unit_directory/modulinkr-viewer-renewal.service" "$unit_directory/modulinkr-viewer-renewal.timer"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
    test "$#" -eq 3 || { printf 'ERROR: viewer_renewal_install_arguments_invalid\n' >&2; exit 1; }
    if [[ ! "$1" =~ ^[a-z_][a-z0-9_-]*$ ]] || ! test "$(id -u "$1")" -ne 0; then
        printf 'ERROR: viewer_renewal_service_user_invalid\n' >&2
        exit 1
    fi
    test -f "$3"
    live=/var/lib/modulinkr-web/tls/live
    if ! grep -Fxq "MODULINKR_WEB_CERT=$live/web-cert.pem" "$3" ||
       ! grep -Fxq "MODULINKR_WEB_KEY=$live/web-key.pem" "$3" ||
       grep -Eq '^MODULINKR_VIEWER_TRUST_CERT=.' "$3"; then
        exit 0
    fi
    test -f "$2/viewer_renewal.py"
    test -x "$2/.venv/bin/python"
    mode=$(sudo -u "$1" -H env MODULINKR_WEB_CERT="$live/web-cert.pem" MODULINKR_WEB_KEY="$live/web-key.pem" \
        MODULINKR_VIEWER_TRUST_CERT= "$2/.venv/bin/python" -c \
        'import sys; sys.path.insert(0, sys.argv[1]); from viewer_renewal import managed_pair; print("managed" if managed_pair() else "unmanaged")' "$2")
    if [ "$mode" != managed ] && ! grep -Eq '^MODULINKR_SETUP_PLATFORM=native$' "$3"; then
        exit 0
    fi
    test -x /usr/bin/systemctl
    rule=$(mktemp)
    trap 'rm -f "$rule"' EXIT
    printf '%s ALL=(root) NOPASSWD: /usr/bin/systemctl restart modulinkr-web.service\n' "$1" > "$rule"
    visudo -cf "$rule"
    install -o root -g root -m 0440 "$rule" /etc/sudoers.d/modulinkr-viewer-renewal
    write_viewer_renewal_units "$1" "$2" "$3" /etc/systemd/system
    systemctl daemon-reload
    systemctl enable --now modulinkr-viewer-renewal.timer
    printf 'Timer: modulinkr-viewer-renewal.timer\n'
fi
