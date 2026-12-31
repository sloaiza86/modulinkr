#!/bin/bash -p
# Instala las acciones del visor fuera del árbol del servicio y reemplaza la regla anterior.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077

write_web_helpers_rule() {
    local service_user="$1" helper_dir="$2" helper
    for helper in set_lora_port.sh set_mqtt.sh set_db.sh set_ai.sh get_net.sh set_net.sh; do
        printf '%s ALL=(root) NOPASSWD:NOSETENV: %s/%s ""\n' "$service_user" "$helper_dir" "$helper"
    done
    printf '%s ALL=(root) NOPASSWD:NOSETENV: %s/set_wifi.sh scan\n' "$service_user" "$helper_dir"
}

if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then return 0; fi

test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
service_user="${1:-$(systemctl show modulinkr-web.service --property=User --value)}"
if [ "$#" -gt 1 ] || ! [[ "$service_user" =~ ^[a-z_][a-z0-9_-]*\$?$ ]] ||
        ! service_uid="$(id -u "$service_user")" || [ "$service_uid" -eq 0 ]; then
    printf 'ERROR: web_service_user_invalid\n' >&2
    exit 1
fi
source_dir="$(cd "$(dirname "$0")" && pwd)"
helper_dir=/usr/local/libexec/modulinkr-web
rule_path=/etc/sudoers.d/modulinkr-web
helpers=(set_lora_port.sh set_mqtt.sh set_db.sh set_ai.sh get_net.sh set_net.sh set_wifi.sh)

check_directory() {
    local directory="$1" owner mode
    [ -d "$directory" ] && [ ! -L "$directory" ] &&
        read -r owner mode < <(stat -c '%u %a' -- "$directory") &&
        [ "$owner" = 0 ] && (( (8#$mode & 022) == 0 ))
}

for directory in / /usr /usr/local /usr/local/libexec "$helper_dir" /etc /etc/sudoers.d; do
    if [ -e "$directory" ] || [ -L "$directory" ]; then
        check_directory "$directory" || { printf 'ERROR: unsafe_helper_directory %s\n' "$directory" >&2; exit 1; }
    fi
done
for helper in "${helpers[@]}"; do
    test -f "$source_dir/$helper" && test ! -L "$source_dir/$helper"
    /bin/bash -n "$source_dir/$helper"
done
install -d -o root -g root -m 0755 "$helper_dir"
stage="$(mktemp -d "$helper_dir/.install.XXXXXXXX")"
staged_rule=''
trap 'rm -rf -- "$stage"; if [ -n "$staged_rule" ]; then rm -f -- "$staged_rule"; fi' EXIT
staged_rule="$(mktemp /etc/sudoers.d/.modulinkr-web.XXXXXXXX)"
for helper in "${helpers[@]}"; do
    install -o root -g root -m 0755 "$source_dir/$helper" "$stage/$helper"
done
write_web_helpers_rule "$service_user" "$helper_dir" > "$staged_rule"
chown root:root "$staged_rule"
chmod 0440 "$staged_rule"
visudo -cf "$staged_rule"
for helper in "${helpers[@]}"; do
    mv -fT -- "$stage/$helper" "$helper_dir/$helper"
done
mv -fT -- "$staged_rule" "$rule_path"
printf 'web_helpers_installed user=%s directory=%s\n' "$service_user" "$helper_dir"
