#!/bin/bash
# Instalación inicial del Gateway en un PC con Debian o Ubuntu.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 022

fail() { printf 'ERROR: %s\n' "$1" >&2; exit 1; }

check_platform() {
    case "$1:$2:$3:$4" in
        Linux:debian:amd64:x86_64|Linux:ubuntu:amd64:x86_64|\
        Linux:debian:arm64:aarch64|Linux:ubuntu:arm64:aarch64) ;;
        *) fail "El Gateway requiere Debian o Ubuntu de 64 bits para amd64 o arm64." ;;
    esac
    [[ "$5" != *"Raspberry Pi"* ]] || fail "Para Raspberry Pi se utiliza la imagen del Gateway."
}

select_radio() {
    local requested="$1" port device
    local -a devices=()
    for port in /dev/ttyUSB* /dev/ttyACM*; do
        [[ -c "$port" ]] && devices+=("$port")
    done
    if [[ -z "$requested" ]]; then
        (( ${#devices[@]} )) ||
            fail "Conecta la antena a la radio LoRa y la radio al equipo por USB. Reanuda con sudo /usr/lib/modulinkr-gateway/install.sh."
        if (( ${#devices[@]} == 1 )); then
            requested="${devices[0]}"
        else
            printf '%s\n' "${devices[@]}" >&2
            [[ -t 0 ]] || fail "Hay varios puertos USB. Indica el de la radio con --radio."
            read -r -p "Escribe la ruta del puerto de la radio LoRa: " requested || fail "Falta el puerto de la radio."
        fi
    fi
    [[ "$requested" =~ ^/dev/(tty(USB|ACM)[0-9]+|serial/by-id/[A-Za-z0-9#+.:=@_-]{1,255})$ &&
       -c "$requested" ]] || fail "El puerto USB seleccionado no está disponible."
    device=$(readlink -f -- "$requested")
    [[ "$device" =~ ^/dev/tty(USB|ACM)[0-9]+$ ]] || fail "El puerto seleccionado no es USB-serie."
    for port in /dev/serial/by-id/*; do
        if [[ "$port" =~ ^/dev/serial/by-id/[A-Za-z0-9#+.:=@_-]{1,255}$ && "$port" -ef "$device" ]]; then
            printf '%s\n' "$port"
            return
        fi
    done
    printf '%s\n' "$device"
}

setup_code() {
    [[ -t 1 ]] || fail "Consulta el código desde una terminal privada."
    # systemd lee web.env sin ejecutar su contenido ni publicar el código en el diario.
    systemd-run --quiet --wait --pipe --collect --uid=modulinkr-svc \
        --property=EnvironmentFile=/etc/modulinkr/web.env --property=UMask=0077 \
        /opt/modulinkr/pi-web/.venv/bin/python -B /opt/modulinkr/pi-service/setup_state.py
}

main() {
    [[ "$EUID" == 0 ]] || fail "Ejecuta el instalador con sudo."
    if [[ $# == 1 && "$1" == --setup-code ]]; then
        setup_code
        return
    fi
    [[ $# == 0 || ( $# == 2 && "$1" == --radio && -n "$2" ) ]] ||
        fail "Uso: sudo /usr/lib/modulinkr-gateway/install.sh [--radio PUERTO | --setup-code]"
    local model="" port key stamp pending unit
    if [[ -r /proc/device-tree/model ]]; then model=$(tr -d '\0' </proc/device-tree/model); fi
    . /etc/os-release
    check_platform "$(uname -s)" "${ID:-}" "$(dpkg --print-architecture)" "$(uname -m)" "$model"
    [[ -d /run/systemd/system ]] || fail "Se requiere un sistema arrancado con systemd."
    port=$(select_radio "${2:-}") || exit 1
    cd "$(dirname "${BASH_SOURCE[0]}")"
    # Se comprueba el inventario completo instalado por APT.
    [[ -z "$(find . ! -type d ! -type f -print -quit)" ]] &&
        cmp -s <(cut -c67- SHA256SUMS) <(find . -type f ! -path ./SHA256SUMS -printf '%P\n' | LC_ALL=C sort) ||
        fail "El contenido del paquete ha cambiado. Repite la instalación con el mismo paquete verificado."
    sha256sum --strict --quiet -c SHA256SUMS
    stamp=$(sha256sum SHA256SUMS)
    pending=/var/lib/modulinkr-native.pending
    key=/etc/modulinkr-firmware-release.pem
    exec 9>/run/modulinkr-native.lock
    flock -n 9 || fail "Ya hay una instalación en curso."
    # Solo se permite reanudar el mismo paquete antes del alta inicial.
    [[ ! -e /var/lib/modulinkr-web/identity.json && ! -L /var/lib/modulinkr-web/identity.json ]] ||
        fail "El Gateway ya tiene una identidad. Se conserva la instalación."
    if [[ -e "$key" || -L "$key" ]]; then
        [[ -f "$key" && ! -L "$key" ]] && cmp -s firmware-release.pem "$key" ||
            fail "La clave de publicación del firmware no coincide. Se conserva la clave instalada."
    fi
    if [[ -e "$pending" ]]; then
        [[ ! -L "$pending" && "$(<"$pending")" == "$stamp" ]] ||
            fail "Hay una instalación pendiente de otro paquete."
    else
        local path
        for path in /opt/modulinkr /var/lib/modulinkr-{data,web} /etc/modulinkr "$pending"; do
            [[ ! -e "$path" && ! -L "$path" ]] || fail "Ya existe $path. Se conserva la instalación."
        done
        printf '%s\n' "$stamp" > "$pending"
    fi
    if [[ ! -e "$key" ]]; then
        install -o root -g root -m 0644 firmware-release.pem "$key"
    fi
    if [[ -d install-material ]]; then
        install -d -m 0755 /opt/modulinkr/install-material
        install -m 0644 install-material/server-install.{tar.gz,sig} /opt/modulinkr/install-material/
    fi
    env -i PATH="$PATH" HOME=/root LANG=C.UTF-8 MODULINKR_PORT="$port" MODULINKR_NATIVE_PC=1 \
        /bin/bash gateway/pi-service/installer/install.sh --first-boot --yes
    for unit in modulinkr-gateway modulinkr-web modulinkr-bacnet modulinkr-diagnostics modulinkr-package-recovery; do
        systemctl is-enabled --quiet "$unit"
        systemctl is-active --quiet "$unit"
    done
    install -o root -g root -m 0644 VERSION /opt/modulinkr/update-versions/gateway
    rm -- "$pending"
    if [[ -t 1 ]]; then setup_code; fi
}

main "$@"
