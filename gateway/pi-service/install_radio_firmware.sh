#!/usr/bin/env bash
# Instala el control acotado del servicio y el programador de la radio.
set -euo pipefail
[ "$(id -u)" = 0 ] || { printf '%s\n' 'root_required' >&2; exit 1; }
ml_source="$(cd "$(dirname "$0")" && pwd)"
ml_user="${1:-$(systemctl show modulinkr-web.service --property=User --value)}"
[[ "$ml_user" =~ ^[a-z_][a-z0-9_-]*\$?$ ]] || { printf '%s\n' 'web_service_user_invalid' >&2; exit 1; }
id "$ml_user" >/dev/null
ml_web="$(systemctl show modulinkr-web.service --property=WorkingDirectory --value 2>/dev/null || true)"
ml_web="${ml_web:-$(cd "$ml_source/.." && pwd)/pi-web}"
ml_python="$ml_web/.venv/bin/python"
test -x "$ml_python"
for ml_binary in /usr/bin/systemctl /usr/bin/systemd-run /usr/bin/timeout /usr/bin/python3; do test -x "$ml_binary"; done
if [ "$ml_web" = /opt/modulinkr/pi-web ]; then
    for ml_directory in /opt /opt/modulinkr "$ml_web" "$ml_web/.venv" "$ml_web/.venv/bin"; do
        test -d "$ml_directory" && test ! -L "$ml_directory"
        read -r ml_owner ml_mode < <(stat -c '%u %a' -- "$ml_directory")
        test "$ml_owner" = 0 && (( (8#$ml_mode & 022) == 0 ))
    done
    test "$(realpath -e "$ml_python")" = "$(realpath -e /usr/bin/python3)"
    ml_package_index=()
    if [ -d "${MODULINKR_IMAGE_WHEELHOUSE:-/nonexistent}" ]; then
        ml_package_index=(--no-index --find-links "$MODULINKR_IMAGE_WHEELHOUSE")
    fi
    (umask 022; "$ml_python" -I -m pip --isolated install "${ml_package_index[@]}" 'esptool==5.6.0')
else
    sudo -u "$ml_user" "$ml_python" -m pip install 'esptool==5.6.0'
fi
ml_rule="$(mktemp)"
trap 'rm -f "$ml_rule"' EXIT
printf '%s ALL=(root) NOPASSWD: /usr/local/libexec/modulinkr-radio-service pause, /usr/local/libexec/modulinkr-radio-service resume\n' "$ml_user" > "$ml_rule"
visudo -cf "$ml_rule"
install -d -o root -g root -m 0755 /usr/local/libexec
install -o root -g root -m 0755 "$ml_source/radio_service.py" /usr/local/libexec/modulinkr-radio-service
install -o root -g root -m 0440 "$ml_rule" /etc/sudoers.d/modulinkr-radio-service
printf 'radio_firmware_installed user=%s python=%s\n' "$ml_user" "$ml_python"
