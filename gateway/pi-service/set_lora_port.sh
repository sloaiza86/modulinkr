#!/bin/bash -p
# set_lora_port.sh recibe la ruta del puerto por stdin.
# Fija el puerto serie del módulo de radio LoRa: MODULINKR_PORT en gateway.env, su copia
# de exclusión MODULINKR_GATEWAY_PORT en web.env, y reinicio del servicio
# del gateway. Lo invoca la página "Configurar radio LoRa" del visor (vía
# la regla sudo acotada del instalador) o el operador por SSH.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

GW_ENV=/etc/modulinkr/gateway.env
WEB_ENV=/etc/modulinkr/web.env

[ "$(id -u)" = "0" ] || { echo "[ERROR] Este comando requiere permisos de root. Vuelve a ejecutarlo con sudo." >&2; exit 1; }
[ "$#" -eq 0 ] || { printf 'ERROR: serial_arguments_invalid\n' >&2; exit 1; }
serial_id='^/dev/serial/by-id/[A-Za-z0-9#+.:=@_-]{1,255}$'
serial_device='^/dev/tty(ACM|USB)[0-9]+$'
if ! IFS= read -r -n 280 PORT || IFS= read -r -n 1 extra ||
        ! [[ "$PORT" =~ $serial_id || "$PORT" =~ $serial_device ]]; then
    printf 'ERROR: serial_port_invalid\n' >&2
    exit 1
fi
[ -c "$PORT" ] || { echo "[ERROR] El puerto $PORT no está disponible." >&2; exit 1; }
[ -f "$GW_ENV" ] || { echo "[ERROR] No existe $GW_ENV. Ejecuta primero el instalador." >&2; exit 1; }

if grep -q '^MODULINKR_PORT=' "$GW_ENV"; then
    sed -i "s|^MODULINKR_PORT=.*|MODULINKR_PORT=$PORT|" "$GW_ENV"
else
    echo "MODULINKR_PORT=$PORT" >> "$GW_ENV"
fi

if [ -f "$WEB_ENV" ]; then
    if grep -q '^MODULINKR_GATEWAY_PORT=' "$WEB_ENV"; then
        sed -i "s|^MODULINKR_GATEWAY_PORT=.*|MODULINKR_GATEWAY_PORT=$PORT|" "$WEB_ENV"
    else
        echo "MODULINKR_GATEWAY_PORT=$PORT" >> "$WEB_ENV"
    fi
fi

if ! systemctl restart modulinkr-gateway 2>/dev/null; then
    printf 'ERROR: gateway_restart_failed_after_port_save\n' >&2
    exit 1
fi

echo "[ OK ] Puerto serie configurado: $PORT"
echo "[ OK ] gateway.env: MODULINKR_PORT actualizado"
[ -f "$WEB_ENV" ] && echo "[ OK ] web.env: MODULINKR_GATEWAY_PORT actualizado"
echo "[ OK ] Servicio reiniciado: modulinkr-gateway"
