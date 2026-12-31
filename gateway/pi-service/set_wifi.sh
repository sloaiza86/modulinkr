#!/bin/bash -p
# set_wifi.sh {scan|connect}
# El visor solo puede solicitar el escaneo. La conexión directa queda
# reservada al operador con privilegios en el propio Gateway.
#
#   scan     imprime las redes visibles tras un rescan, en formato terse de
#            nmcli (IN-USE:SIGNAL:SECURITY:SSID); el visor lo parsea.
#   connect  lee dos líneas de stdin, el SSID y la contraseña (vacía = red
#            abierta), y conecta. La contraseña entra por stdin (nmcli
#            --ask), nunca por argumentos, para que no asome en la lista de
#            procesos. NetworkManager guarda el perfil (persiste a reinicios);
#            este script no escribe la contraseña en ningún archivo propio.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

[ "$(id -u)" = "0" ] || { echo "[ERROR] Este comando requiere permisos de root. Vuelve a ejecutarlo con sudo." >&2; exit 1; }
[ "$#" -eq 1 ] || { printf 'ERROR: wifi_arguments_invalid\n' >&2; exit 1; }
command -v nmcli >/dev/null 2>&1 || { echo "[ERROR] nmcli no está disponible. Instala NetworkManager." >&2; exit 1; }

MODE="${1:-}"
case "$MODE" in
    scan)
        nmcli --terse --fields IN-USE,SIGNAL,SECURITY,SSID \
              device wifi list --rescan yes
        ;;
    connect)
        # Primera línea SSID, segunda contraseña. IFS vacío conserva
        # espacios; el SSID puede llevarlos.
        IFS= read -r SSID || true
        IFS= read -r PASS || true
        [ -n "${SSID:-}" ] || { echo "[ERROR] El SSID no puede quedar vacío." >&2; exit 1; }
        if [ -n "${PASS:-}" ]; then
            printf '%s\n' "$PASS" | nmcli --ask device wifi connect "$SSID"
        else
            nmcli device wifi connect "$SSID"
        fi
        ;;
    *)
        echo "[ERROR] Uso: set_wifi.sh {scan|connect}" >&2
        exit 1
        ;;
esac
