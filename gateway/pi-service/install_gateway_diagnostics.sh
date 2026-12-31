#!/usr/bin/env bash
set -euo pipefail
[ "$EUID" -eq 0 ] || { printf 'Se requiere root.\n' >&2; exit 1; }
ml_source="$(cd "$(dirname "$0")" && pwd)"
ml_web_user="$(systemctl show modulinkr-web.service --property=User --value)"
ml_web_user="${ml_web_user:-root}"
ml_web_group="$(systemctl show modulinkr-web.service --property=Group --value)"
ml_web_group="${ml_web_group:-$(id -gn "$ml_web_user")}"
getent group "$ml_web_group" >/dev/null
/usr/bin/python3 -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$ml_source/gateway_diagnostics.py"
ml_backup="$(mktemp -d /var/tmp/modulinkr-diagnostics.XXXXXX)"
ml_unit=/etc/systemd/system/modulinkr-diagnostics.service
ml_directory=/opt/modulinkr/pi-service
ml_program="$ml_directory/gateway_diagnostics.py"
for directory in /opt /opt/modulinkr "$ml_directory"; do
    test -d "$directory" && test ! -L "$directory" || exit 1
    read -r owner mode < <(stat -c '%u %a' -- "$directory")
    [[ "$owner" == 0 ]] && (( (8#$mode & 022) == 0 )) || exit 1
done
ml_active=0
ml_enabled=0
systemctl is-active --quiet modulinkr-diagnostics.service && ml_active=1
systemctl is-enabled --quiet modulinkr-diagnostics.service && ml_enabled=1
for ml_file in "$ml_unit" "$ml_program"; do
    if [ -f "$ml_file" ]; then
        mkdir -p -- "$ml_backup${ml_file%/*}"
        cp -a -- "$ml_file" "$ml_backup$ml_file"
    fi
done
ml_done=0
restore() {
    if [ "$ml_done" = 0 ]; then
        systemctl stop modulinkr-diagnostics.service || true
        [ "$ml_enabled" = 1 ] || systemctl disable modulinkr-diagnostics.service || true
        for ml_file in "$ml_unit" "$ml_program"; do
            if [ -f "$ml_backup$ml_file" ]; then cp -a "$ml_backup$ml_file" "$ml_file"; else rm -f "$ml_file"; fi
        done
        systemctl daemon-reload
        [ "$ml_active" = 0 ] || systemctl start modulinkr-diagnostics.service || true
    fi
}
trap restore EXIT
install -d -o root -g "$ml_web_group" -m 2750 /var/lib/modulinkr-diagnostics
if [ "$ml_source" != "$ml_directory" ]; then
    install -o root -g root -m 0644 "$ml_source/gateway_diagnostics.py" "$ml_program"
fi
cat > "$ml_unit" <<EOF
[Unit]
Description=ModuLinkr local gateway diagnostics
After=systemd-journald.service
[Service]
Type=simple
User=root
Group=$ml_web_group
UMask=0027
WorkingDirectory=$ml_directory
ExecStart=/usr/bin/python3 -I $ml_program
Restart=always
RestartSec=3
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
PrivateNetwork=true
ReadWritePaths=/var/lib/modulinkr-diagnostics
RestrictAddressFamilies=AF_UNIX
[Install]
WantedBy=multi-user.target
EOF
systemd-analyze verify "$ml_unit"
systemctl daemon-reload
systemctl enable modulinkr-diagnostics.service
systemctl restart modulinkr-diagnostics.service
systemctl is-active --quiet modulinkr-diagnostics.service
ml_done=1
printf 'Servicio activo: modulinkr-diagnostics.service\nRetención: 7 días; 52428800 bytes\nRespaldo: %s\n' "$ml_backup"
