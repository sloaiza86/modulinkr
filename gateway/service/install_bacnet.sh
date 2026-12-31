#!/usr/bin/env bash
# Instala el servicio BACnet/IP junto al Gateway, con su biblioteca separada del visor.
set -euo pipefail

test "$(id -u)" = 0
test "$#" = 3
ml_user="$1"
ml_web="$2"
ml_database="$3"
ml_source="$(cd -- "$(dirname -- "$0")" && pwd)"
ml_library_root=/opt/modulinkr-bacnet
ml_library=$ml_library_root/bacpypes3-0.1.0
ml_unit=/etc/systemd/system/modulinkr-bacnet.service
test -x "$ml_web/.venv/bin/python"
test -f "$ml_web/commandapi.py"
test -f "$ml_source/bacnet_service.py"
test -f "$ml_source/bacnet_points.py"
# El Gateway incluye el módulo incluso si solo hay Ethernet y no se instala el punto de acceso.
test -f "$ml_source/wifi_recovery.py"
test -f "$ml_database"
for ml_path in "$ml_web" "$ml_source" "$ml_database"; do
    [[ "$ml_path" =~ ^/[A-Za-z0-9._/-]+$ ]]
done
[[ "$ml_user" =~ ^[a-z_][a-z0-9_-]*$ ]]
id "$ml_user" >/dev/null

verify_bacnet_library() {
    local directory="$1" invalid
    shift
    invalid="$(find "$directory" "$@" \( ! -user root -o -perm -0020 -o -perm -0002 \
        -o -perm -4000 -o -perm -2000 -o ! \( -type d -o -type f \) \) -print -quit)"
    if [ -n "$invalid" ]; then
        printf 'ERROR: bacnet_library_path_unsafe %s\n' "$invalid" >&2
        return 1
    fi
}

if [ -e "$ml_library_root" ] || [ -L "$ml_library_root" ]; then
    test -d "$ml_library_root"
    verify_bacnet_library "$ml_library_root" -maxdepth 0
fi
install -d -o root -g root -m 0755 "$ml_library_root"
ml_stage="$(mktemp -d "$ml_library_root/.install.XXXXXXXX")"
trap 'rm -rf -- "$ml_stage"' EXIT
if [ ! -d "$ml_library" ]; then
    ml_index=()
    if [ -n "${MODULINKR_BACNET_WHEELHOUSE:-}" ]; then
        ml_index=(--no-index --find-links "$MODULINKR_BACNET_WHEELHOUSE")
    fi
    (umask 022; "$ml_web/.venv/bin/python" -m pip --isolated install --disable-pip-version-check \
        --no-deps --only-binary=:all: --require-hashes --no-compile "${ml_index[@]}" \
        --target "$ml_stage/lib" -r "$ml_source/bacnet-requirements.txt")
    verify_bacnet_library "$ml_stage/lib"
    chmod -R a+rX "$ml_stage/lib"
    mv -T -- "$ml_stage/lib" "$ml_library"
else
    verify_bacnet_library "$ml_library"
    chmod -R a+rX "$ml_library"
fi
ml_pythonpath="$ml_library:$ml_source:$ml_web"
runuser -u "$ml_user" -- env PYTHONPATH="$ml_pythonpath" MODULINKR_DB="$ml_database" \
    "$ml_web/.venv/bin/python" -B -c \
    'from importlib.metadata import version; from bacnet_service import main; from commandapi import bacnet_write; from bacnet_points import snapshot; assert version("bacpypes3") == "0.1.0"'

cat > "$ml_stage/modulinkr-bacnet.service" <<EOF
[Unit]
Description=ModuLinkr BACnet/IP gateway
After=network-online.target modulinkr-gateway.service
Wants=network-online.target

[Service]
Type=simple
User=$ml_user
WorkingDirectory=$ml_source
Environment=PYTHONPATH=$ml_pythonpath
Environment=MODULINKR_DB=$ml_database
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=$ml_web/.venv/bin/python $ml_source/bacnet_service.py --database $ml_database
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$(dirname -- "$ml_database")
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK

[Install]
WantedBy=multi-user.target
EOF
if [ ! -f "$ml_unit" ] || ! cmp -s "$ml_stage/modulinkr-bacnet.service" "$ml_unit"; then
    install -v -m 0644 "$ml_stage/modulinkr-bacnet.service" "$ml_unit"
    systemctl daemon-reload
fi
systemctl enable modulinkr-bacnet.service
systemctl restart modulinkr-bacnet.service
systemctl is-active modulinkr-bacnet.service
