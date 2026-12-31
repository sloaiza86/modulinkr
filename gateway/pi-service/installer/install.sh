#!/usr/bin/env bash
# ModuLinkr Gateway Installer
# Instalador del gateway ModuLinkr en Linux. Instala dependencias,
# crea un venv dedicado, pregunta la configuración (serie, red, seguridad
# AES-CCM y broker MQTT, con las contraseñas confirmadas), guarda los secretos
# en /etc/modulinkr/gateway.env (solo root) y deja el servicio systemd
# corriendo. Ofrece además el visor web (pi-web, servicio modulinkr-web) si
# su árbol está junto a pi-service. Reejecutable sin romper una instalación
# previa.
#
# Uso:
#   sudo ./install.sh                       instalación interactiva
#   sudo ./install.sh -y                    sin preguntas (usa config y defaults)
#   sudo ./install.sh --config mi.conf      con un archivo de ajustes no sensibles
#   sudo ./install.sh --first-boot -y        instalación nueva con puesta en marcha web
set -euo pipefail

INSTALLER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export INSTALLER_DIR
SOURCE_APP_DIR="$(cd "$INSTALLER_DIR/.." && pwd)"
SOURCE_WEB_DIR="$(dirname "$SOURCE_APP_DIR")/pi-web"

CONFIG_FILE=""
export ASSUME_YES=0
FIRST_BOOT=0

usage() { sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --config)  CONFIG_FILE="$2"; shift 2 ;;
        -y|--yes)  ASSUME_YES=1; shift ;;
        --first-boot) FIRST_BOOT=1; shift ;;
        -h|--help) usage 0 ;;
        *) echo "[ERROR] Argumento no reconocido: $1" >&2; usage 2 ;;
    esac
done

# shellcheck source=lib/common.sh
. "$INSTALLER_DIR/lib/common.sh"
. "$INSTALLER_DIR/lib/runtime.sh"
# shellcheck source=lib/gateway.sh
. "$INSTALLER_DIR/lib/gateway.sh"
# shellcheck source=lib/web.sh
. "$INSTALLER_DIR/lib/web.sh"

load_config "$CONFIG_FILE"
require_ubuntu

banner() {
    printf "%b" "$C_STEP"
    cat <<'EOF'
  __  __         _       _    _       _
 |  \/  |___  __| |_  _ | |  (_)_ _ | |___ _ _
 | |\/| / _ \/ _` | || || |__| | ' \| / / '_|
 |_|  |_\___/\__,_|\_,_||____|_|_||_|_\_\_|
        Gateway Installer
EOF
    printf "%b\n" "$C_RESET"
}

main() {
    banner
    require_root
    runtime_check_installation
    local selected_port="${MODULINKR_PORT:-}"
    if [ "${MODULINKR_NATIVE_PC:-0}" = 1 ]; then
        # Se necesitan ip e iw para elegir la dirección de administración del PC.
        gw_install_packages
        /usr/bin/python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
            die "El Gateway requiere Python 3.11 o posterior."
    fi
    gw_load_env         # reusa secretos de una instalación previa
    if [ "${MODULINKR_NATIVE_PC:-0}" = 1 ]; then
        MODULINKR_PORT="$selected_port"
    fi
    runtime_check_database
    if [ "$FIRST_BOOT" = 1 ]; then
        [ ! -e /var/lib/modulinkr-web/identity.json ] && [ ! -L /var/lib/modulinkr-web/identity.json ] &&
            [ -z "${MODULINKR_MQTT_HOST:-}" ] || die "La puesta en marcha requiere un Gateway nuevo."
    fi
    gather_gateway      # pregunta lo que falte (contraseñas confirmadas)
    gather_web          # visor web opcional (pi-web junto a pi-service)
    if [ "$FIRST_BOOT" = 1 ] && [ "$WEB_WANTED" != 1 ]; then
        die "La puesta en marcha requiere el visor web."
    fi
    runtime_check_database
    if [ "${MODULINKR_NATIVE_PC:-0}" != 1 ]; then gw_install_packages; fi
    runtime_prepare
    if [ "${MODULINKR_NATIVE_PC:-0}" = 1 ]; then
        runuser -u "$GW_USER" -- test -r "$MODULINKR_PORT" &&
            runuser -u "$GW_USER" -- test -w "$MODULINKR_PORT" ||
            die "La cuenta $GW_USER necesita leer y escribir en $MODULINKR_PORT."
    fi
    install_gateway     # instala, configura y arranca
    install_web         # visor, si se pidió
}

main "$@"
