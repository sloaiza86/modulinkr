#!/usr/bin/env bash
# Instala la recuperación Wi-Fi sin cambiar ahora la conexión activa.
set -euo pipefail
[ "$(id -u)" = 0 ] || { printf 'Se requiere root.\n' >&2; exit 1; }
ml_source="$(cd "$(dirname "$0")" && pwd)"
ml_target="$(systemctl show modulinkr-gateway.service --property=WorkingDirectory --value)"
ml_user="$(systemctl show modulinkr-gateway.service --property=User --value)"
test -f "$ml_target/gateway_service.py"
id "$ml_user" >/dev/null
ml_radio_version="$(python3 "$ml_source/../pi-web/firmwaremeta.py" "$ml_source/lora-radio.bin")"
python3 - "$ml_radio_version" <<'PYCODE'
import sys
value = tuple(int(part) for part in sys.argv[1].split('+')[0].split('.'))
if value < (0, 4, 0):
    raise SystemExit('La imagen de la radio no contiene la función de recuperación Wi-Fi.')
print('Imagen de radio:', sys.argv[1])
PYCODE
ml_group="$(id -gn "$ml_user")"
ml_uid="$(id -u "$ml_user")"
ml_web_user="$(systemctl show modulinkr-web.service --property=User --value 2>/dev/null || true)"
ml_web_uid="$(id -u "${ml_web_user:-$ml_user}")"
ml_web_group="$(systemctl show modulinkr-web.service --property=Group --value 2>/dev/null || true)"
ml_web_override=0
if [ "$ml_web_uid" != "$ml_uid" ] || { [ -n "$ml_web_group" ] && [ "$ml_web_group" != "$ml_group" ]; }; then
    ml_web_override=1
fi
ml_interface="$(python3 "$ml_source/wifi_recovery.py" --check)"
if [ -z "$ml_interface" ]; then
    printf 'event=wifi.recovery.skipped reason=no_usable_wifi_interface\n'
    exit 0
fi
python3 - "$ml_source" <<'PY'
import ast
from pathlib import Path
import sys
for name in ('wifi_recovery.py', 'wifi_recovery_client.py', 'network_config.py', 'network_profile.py', 'gateway_service.py', 'firmware_release.py', 'mesh_config.py', 'protocol.py'):
    ast.parse((Path(sys.argv[1])/name).read_text(), filename=name)
    print('Sintaxis:', name)
PY
if ! command -v dnsmasq >/dev/null 2>&1 || ! command -v nft >/dev/null 2>&1 || ! command -v iw >/dev/null 2>&1 ||
   ! command -v ip >/dev/null 2>&1 || ! /usr/bin/python3 -I -c 'import dbus' >/dev/null 2>&1; then
    printf 'Comando: apt-get update\n'
    apt-get update
    printf 'Command: apt-get install -y dnsmasq-base nftables iw iproute2 python3-dbus\n'
    apt-get install -y dnsmasq-base nftables iw iproute2 python3-dbus
fi
ml_backup="$(mktemp -d /var/tmp/modulinkr-wifi.XXXXXXXX)"
ml_group_override=/etc/systemd/system/modulinkr-gateway.service.d/wifi-recovery.conf
ml_web_group_override=/etc/systemd/system/modulinkr-web.service.d/wifi-recovery.conf
ml_network_runtime=/etc/tmpfiles.d/modulinkr-network-change.conf
ml_paths=(/usr/local/lib/modulinkr/wifi_recovery.py /etc/modulinkr/wifi-recovery.json /etc/systemd/system/modulinkr-wifi-recovery.service "$ml_target/wifi_recovery_client.py" "$ml_target/gateway_service.py" "$ml_target/lora-radio.bin" "$ml_group_override" "$ml_target/firmware_release.py" "$ml_target/mesh_config.py" "$ml_target/protocol.py"
          /usr/local/lib/modulinkr/network_config.py /usr/local/lib/modulinkr/network_profile.py "$ml_network_runtime")
if [ "$ml_web_override" = 1 ]; then ml_paths+=("$ml_web_group_override"); fi
for ml_index in "${!ml_paths[@]}"; do
    if [ -e "${ml_paths[$ml_index]}" ]; then cp -p "${ml_paths[$ml_index]}" "$ml_backup/$ml_index"; fi
done
ml_active=0
ml_enabled=0
systemctl is-active --quiet modulinkr-wifi-recovery.service && ml_active=1
systemctl is-enabled --quiet modulinkr-wifi-recovery.service && ml_enabled=1
ml_ok=0
restore_wifi() {
    ml_code=$?
    trap - EXIT
    if [ "$ml_ok" = 0 ]; then
        systemctl stop modulinkr-wifi-recovery.service modulinkr-gateway.service || true
        if [ "$ml_enabled" = 0 ]; then systemctl disable modulinkr-wifi-recovery.service || true; fi
        for ml_index in "${!ml_paths[@]}"; do
            if [ -e "$ml_backup/$ml_index" ]; then cp -p "$ml_backup/$ml_index" "${ml_paths[$ml_index]}"; else rm -f "${ml_paths[$ml_index]}"; fi
        done
        systemctl daemon-reload
        if [ "$ml_active" = 1 ]; then systemctl start modulinkr-wifi-recovery.service || true; fi
        systemctl start modulinkr-gateway.service || true
        if [ "$ml_web_override" = 1 ]; then systemctl try-restart modulinkr-web.service || true; fi
        printf 'Restauración: %s\n' "$ml_backup"
    fi
    exit "$ml_code"
}
trap restore_wifi EXIT
install -d -o root -g root -m 0755 /usr/local/lib/modulinkr
install -d -o root -g root -m 0755 /etc/tmpfiles.d
printf 'd /run/modulinkr-network-change 0700 root root - -\n' > "$ml_network_runtime"
chmod 0644 "$ml_network_runtime"
systemd-tmpfiles --create "$ml_network_runtime"
[ -d /etc/modulinkr ] || install -d -o root -g root -m 0755 /etc/modulinkr
install -d -o root -g root -m 0700 /var/lib/modulinkr-wifi
[ -d /run/NetworkManager/system-connections ] || install -d -m 0700 /run/NetworkManager/system-connections
install -m 0644 "$ml_source/wifi_recovery.py" /usr/local/lib/modulinkr/wifi_recovery.py
install -m 0644 "$ml_source/network_config.py" /usr/local/lib/modulinkr/network_config.py
install -m 0644 "$ml_source/network_profile.py" /usr/local/lib/modulinkr/network_profile.py
install -d -o root -g root -m 0755 "$(dirname "$ml_group_override")"
cat > "$ml_group_override" <<EOF
[Service]
SupplementaryGroups=$ml_group
EOF
chmod 0644 "$ml_group_override"
if [ "$ml_web_override" = 1 ]; then
    install -d -o root -g root -m 0755 "$(dirname "$ml_web_group_override")"
    printf '[Service]\nSupplementaryGroups=%s\n' "$ml_group" > "$ml_web_group_override"
    chmod 0644 "$ml_web_group_override"
fi
python3 - "$ml_interface" "$ml_uid" "$ml_group" "$ml_web_uid" <<'PY'
import json
from pathlib import Path
import sys
config = dict(interface=json.loads(sys.argv[1])['interface'], uid=int(sys.argv[2]), group=sys.argv[3], provision_uid=int(sys.argv[4]))
path = Path('/etc/modulinkr/wifi-recovery.json')
path.write_text(json.dumps(config) + '\n')
path.chmod(0o644)
print('Interfaz:', config['interface'])
PY
cat > /etc/systemd/system/modulinkr-wifi-recovery.service <<EOF
[Unit]
Description=ModuLinkr Wi-Fi recovery hotspot
After=NetworkManager.service systemd-tmpfiles-setup.service
Requires=NetworkManager.service

[Service]
Type=simple
User=root
Group=$ml_group
Environment="MODULINKR_MANAGEMENT_IPV4=${MODULINKR_MANAGEMENT_IPV4:-}"
ExecStart=/usr/bin/python3 -I /usr/local/lib/modulinkr/wifi_recovery.py
Restart=on-failure
RestartSec=3
RuntimeDirectory=modulinkr-wifi
RuntimeDirectoryMode=0750
RuntimeDirectoryPreserve=restart
StateDirectory=modulinkr-wifi
StateDirectoryMode=0700
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/run/NetworkManager/system-connections /run/modulinkr-wifi /run/modulinkr-network-change /var/lib/modulinkr-wifi

[Install]
WantedBy=multi-user.target
EOF
systemctl stop modulinkr-gateway.service
for ml_file in wifi_recovery_client.py gateway_service.py firmware_release.py mesh_config.py protocol.py lora-radio.bin; do
    if [ "$(realpath "$ml_source/$ml_file")" != "$(realpath -m "$ml_target/$ml_file")" ]; then
        install -v -m 0644 "$ml_source/$ml_file" "$ml_target/$ml_file"
    fi
done
systemctl daemon-reload
systemctl enable modulinkr-wifi-recovery.service
systemctl restart modulinkr-wifi-recovery.service
systemctl start modulinkr-gateway.service
if [ "$ml_web_override" = 1 ]; then systemctl try-restart modulinkr-web.service; fi
sleep 3
systemctl is-active --quiet modulinkr-wifi-recovery.service
systemctl is-active --quiet modulinkr-gateway.service
python3 - "$ml_group" <<'PY'
import grp
from pathlib import Path
import subprocess
import sys
pid = subprocess.check_output(['systemctl', 'show', 'modulinkr-gateway.service', '--property=MainPID', '--value'], text=True).strip()
status = dict(line.split(':', 1) for line in Path('/proc/' + pid + '/status').read_text().splitlines() if ':' in line)
groups = {int(value) for value in status['Groups'].split()} | {int(value) for value in status['Gid'].split()}
if grp.getgrnam(sys.argv[1]).gr_gid not in groups:
    raise SystemExit('gateway_wifi_group_missing')
print('Gateway Wi-Fi control group: verified')
PY
ml_ok=1
printf 'Servicios activos: modulinkr-wifi-recovery.service, modulinkr-gateway.service\nRespaldo: %s\n' "$ml_backup"
