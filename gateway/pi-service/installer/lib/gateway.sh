# gateway.sh
# Módulo del instalador del gateway ModuLinkr para Linux. Instala
# dependencias, crea un venv dedicado, recoge la configuración (serie, red LoRa,
# seguridad AES-CCM, broker MQTT), guarda todo (incluidos secretos) en
# /etc/modulinkr/gateway.env con permisos de root, y deja el servicio systemd
# corriendo. Se carga con source, no se ejecuta directamente.

MODULINKR_ETC="/etc/modulinkr"
GW_ENV_FILE="$MODULINKR_ETC/gateway.env"
GW_UNIT="/etc/systemd/system/modulinkr-gateway.service"

# run CMD...: muestra el comando antes de ejecutarlo y deja su salida a la vista.
# En los pasos largos (apt, pip) así se ve el avance, en vez de un silencio que
# parece colgado.
run() {
    printf "%b   \$ %s%b\n" "$C_STEP" "$*" "$C_RESET"
    "$@"
}

# gw_load_env: idempotencia de secretos. Si ya existe una instalación previa,
# carga sus valores para que ask/ask_secret no vuelvan a preguntar lo definido.
gw_load_env() {
    [ -f "$GW_ENV_FILE" ] || return 0
    # shellcheck disable=SC1090
    set -a; . "$GW_ENV_FILE"; set +a
    log "Configuración anterior cargada desde $GW_ENV_FILE"
}

# gw_port_label PATH: etiqueta legible de un puerto. Si es un enlace de
# /dev/serial/by-id (nombra el chip USB del aparato), muestra ese nombre y a qué
# dispositivo apunta; si es un tty crudo, muestra la ruta.
gw_port_label() {
    local p="$1"
    if [ -L "$p" ]; then
        printf "%s  (%s)" "$p" "$(readlink -f "$p" 2>/dev/null || echo '?')"
    else
        printf "%s" "$p"
    fi
}

# gw_pick_serial_port: fija MODULINKR_PORT. Si viene del config lo respeta. Si no,
# detecta los puertos USB (prefiere /dev/serial/by-id, que da nombres estables e
# identifica el chip). La detección NO es fiable por sí sola (cualquier adaptador
# USB-serie aparece igual), así que siempre confirma con el usuario.
gw_pick_serial_port() {
    if [ -n "${MODULINKR_PORT:-}" ]; then ok "Puerto (de config): $MODULINKR_PORT"; return 0; fi
    local cands=() c
    if [ -d /dev/serial/by-id ]; then
        for c in /dev/serial/by-id/*; do [ -e "$c" ] && cands+=("$c"); done
    fi
    if [ "${#cands[@]}" -eq 0 ]; then
        for c in /dev/ttyUSB* /dev/ttyACM*; do [ -e "$c" ] && cands+=("$c"); done
    fi

    if [ "${#cands[@]}" -eq 0 ]; then
        warn "No se detectó ningún puerto serie. Conecta el módulo de radio LoRa y vuelve a intentarlo."
        gw_ask_required MODULINKR_PORT "Ruta del puerto serie del módulo de radio LoRa" "/dev/ttyUSB0"
        return 0
    fi

    if [ "${ASSUME_YES:-0}" = "1" ]; then
        if [ "${FIRST_BOOT:-0}" = 1 ]; then
            local usb_count=0
            for c in /dev/ttyUSB* /dev/ttyACM*; do
                if [ -c "$c" ]; then usb_count=$((usb_count + 1)); fi
            done
            if [ "$usb_count" -gt 1 ]; then SETUP_RADIO_PORT_AMBIGUOUS=1; fi
        fi
        MODULINKR_PORT="${cands[0]}"; ok "Puerto: $MODULINKR_PORT"; return 0
    fi

    if [ "${#cands[@]}" -eq 1 ]; then
        echo "Se detectó un puerto USB-serie:"
        printf "  %s\n" "$(gw_port_label "${cands[0]}")"
        local r
        read -r -p "¿Usar este puerto para el módulo de radio LoRa? [S/n]: " r || true
        case "${r:-s}" in
            [nN]*) gw_ask_required MODULINKR_PORT "Escribe la ruta del puerto del módulo de radio LoRa" "" ;;
            *)     MODULINKR_PORT="${cands[0]}" ;;
        esac
    else
        echo "Se detectaron varios puertos serie. Selecciona el módulo de radio LoRa:"
        local i=1; for c in "${cands[@]}"; do printf "  %d) %s\n" "$i" "$(gw_port_label "$c")"; i=$((i+1)); done
        local choice
        read -r -p "Selección [1]: " choice || true
        choice="${choice:-1}"
        MODULINKR_PORT="${cands[$((choice-1))]:-${cands[0]}}"
    fi
    ok "Puerto del módulo de radio LoRa: $MODULINKR_PORT"
}

# gw_ask_key: fija MODULINKR_SEC_ENABLED y MODULINKR_SEC_KEY. Pregunta primero si
# se activa el cifrado de radio (AES-CCM) y, solo si se activa, pide la clave (32
# hex, idéntica en el gateway y en los nodos) sin eco y confirmada. Reutiliza la
# guardada de una instalación previa.
gw_ask_key() {
    local cur k1 k2 r
    cur="${MODULINKR_SEC_KEY:-}"
    if [ -n "$cur" ]; then
        printf '%s' "$cur" | grep -Eq '^[0-9A-Fa-f]{32}$' \
            || die "La clave MODULINKR_SEC_KEY guardada no contiene 32 caracteres hexadecimales. Corrige $GW_ENV_FILE."
        MODULINKR_SEC_ENABLED=1
        ok "Clave de red reutilizada de la configuración previa"
        return 0
    fi
    if [ "${ASSUME_YES:-0}" = "1" ]; then
        MODULINKR_SEC_ENABLED=0; MODULINKR_SEC_KEY=""; return 0
    fi
    echo "Cifrado de radio (AES-CCM): protege las tramas LoRa entre gateway y nodos."
    read -r -p "¿Activar el cifrado de radio en el gateway y los nodos? [S/n]: " r || true
    case "${r:-s}" in
        [nN]*) MODULINKR_SEC_ENABLED=0; MODULINKR_SEC_KEY=""
               warn "Cifrado de radio desactivado."
               return 0 ;;
    esac
    echo "La clave es un secreto de 32 caracteres hexadecimales, idéntico en el"
    echo "gateway y en todos los nodos."
    while :; do
        read -r -s -p "Clave de red: " k1 || true; echo
        if ! printf '%s' "$k1" | grep -Eq '^[0-9A-Fa-f]{32}$'; then
            warn "La clave debe tener 32 caracteres hexadecimales (0-9, A-F)."; continue
        fi
        read -r -s -p "Repite la clave para confirmar: " k2 || true; echo
        if [ "$k1" = "$k2" ]; then
            MODULINKR_SEC_KEY="$k1"; MODULINKR_SEC_ENABLED=1
            ok "Cifrado de radio activado"
            return 0
        fi
        warn "Las claves no coinciden. Vuelve a intentarlo."
    done
}

# gw_ask_required VAR "PREGUNTA" [DEFAULT]: como ask, pero no acepta vacío.
gw_ask_required() {
    local __var="$1" prompt="$2" def="${3:-}" cur
    ask "$__var" "$prompt" "$def"
    eval "cur=\${$__var:-}"
    while [ -z "$cur" ]; do
        [ "${ASSUME_YES:-0}" = "1" ] && die "Falta '$__var' en el modo no interactivo. Defínelo en el archivo de configuración."
        warn "Este dato es obligatorio."
        read -r -p "$prompt: " cur || true
        eval "$__var=\"\$cur\""
    done
}

# La identidad del broker se obtiene de la API autenticada del despliegue.
gw_ask_tls() {
    MODULINKR_MQTT_TLS=1
    MODULINKR_MQTT_TLS_INSECURE=0
    MODULINKR_MQTT_CAFILE=/etc/modulinkr/mqtt-client/gateway/broker-ca.pem
    MODULINKR_MQTT_AUTHENTICATION=client_certificate
    export MODULINKR_MQTT_TLS MODULINKR_MQTT_CAFILE MODULINKR_MQTT_TLS_INSECURE
    export MODULINKR_MQTT_AUTHENTICATION
}

# gather_gateway: pregunta SOLO lo que el usuario conoce (broker, credenciales,
# clave de red, cifrado). Lo demás (usuario, venv, buffer) se deriva o detecta.
gather_gateway() {
    GW_VENV="$APP_DIR/.venv"
    export GW_USER GW_HOME GW_VENV MODULINKR_DB
    log "El servicio correrá como '$GW_USER'; entorno Python en $GW_VENV"

    step "Módulo de radio LoRa"
    echo "El gateway se comunica con la radio LoRa por USB."
    gw_pick_serial_port
    echo
    ask MODULINKR_NETWORK_ID "Identificador de red (debe coincidir con los nodos)" "1"
    gw_ask_key

    step "Broker MQTT"
    echo "Servidor al que el gateway publica la telemetría."
    if [ "${FIRST_BOOT:-0}" != 1 ]; then
        gw_ask_required MODULINKR_MQTT_HOST "Dirección del broker (host o IP)"
    fi
    ask        MODULINKR_MQTT_PORT "Puerto del broker" "8883"
    gw_ask_tls
}

# gw_install_packages: dependencias del sistema. python3-serial y
# python3-cryptography vienen de apt a propósito, para no compilar cryptography
# en el Pi (el venv las verá con --system-site-packages).
gw_install_packages() {
    step "Dependencias del sistema"
    echo "Instalando paquetes del sistema. La primera instalación puede tardar unos minutos."
    if [ "${FIRST_BOOT:-0}" = 1 ] && [ -d "${MODULINKR_IMAGE_WHEELHOUSE:-/nonexistent}" ]; then
        dpkg-query -W -f='${db:Status-Status}\n' python3 python3-venv python3-pip python3-serial \
            python3-cryptography network-manager dnsmasq-base nftables iw iproute2 python3-dbus |
            awk '$0 != "installed" { exit 1 }'
        return
    fi
    export DEBIAN_FRONTEND=noninteractive
    run apt-get update
    if [ "${MODULINKR_NATIVE_PC:-0}" = 1 ]; then
        run apt-get install --no-install-recommends -y python3 python3-venv python3-serial python3-cryptography \
            network-manager dnsmasq-base nftables iw iproute2 python3-dbus ca-certificates openssh-client sudo curl unzip
        return
    fi
    run apt-get install -y python3 python3-venv python3-pip \
                           python3-serial python3-cryptography network-manager dnsmasq-base nftables
    ok "Paquetes base instalados (python3, venv, pyserial, cryptography)"
}

# gw_setup_venv: crea el venv dedicado (propio del gateway) y le pone paho-mqtt.
gw_setup_venv() (
    umask 022
    step "Entorno Python dedicado"
    if [ ! -d "$GW_VENV" ]; then
        # --system-site-packages: el venv ve pyserial y cryptography de apt
        # (evita compilar cryptography en el Pi) y añade paho-mqtt encima.
        run /usr/bin/python3 -I -m venv --system-site-packages "$GW_VENV"
        ok "Entorno Python creado en $GW_VENV"
    else
        ok "Entorno Python reutilizado en $GW_VENV"
    fi
    local -a package_index=()
    if [ "${FIRST_BOOT:-0}" = 1 ] && [ -d "${MODULINKR_IMAGE_WHEELHOUSE:-/nonexistent}" ]; then
        package_index=(--no-index --find-links "$MODULINKR_IMAGE_WHEELHOUSE")
    fi
    run "$GW_VENV/bin/python" -I -m pip --isolated install "${package_index[@]}" --upgrade pip
    run "$GW_VENV/bin/python" -I -m pip --isolated install "${package_index[@]}" paho-mqtt pyserial 'esptool==5.6.0' 'httpx>=0.28,<1' 'cryptography>=44,<51'
    ok "paho-mqtt y esptool instalados en el entorno Python"
)

# gw_write_env: escribe la config y los secretos en un archivo solo-root.
gw_write_env() (
    step "Configuración y secretos"
    umask 077
    {
        echo "# Configuración del gateway ModuLinkr. Generada por el instalador."
        echo "# Solo root. No versionar (está en .gitignore)."
        echo "MODULINKR_PORT=$MODULINKR_PORT"
        echo "MODULINKR_NETWORK_ID=$MODULINKR_NETWORK_ID"
        # La primera puesta en marcha mantiene la radio en espera hasta confirmar la banda.
        if [ -n "${MODULINKR_LORA_BAND:-}" ]; then
            echo "MODULINKR_LORA_BAND=$MODULINKR_LORA_BAND"
            echo "MODULINKR_TX_POWER_DBM=${MODULINKR_TX_POWER_DBM:-10}"
        elif [ "${FIRST_BOOT:-0}" = 1 ]; then
            echo "MODULINKR_LORA_BAND=UNCONFIRMED"
        fi
        echo "MODULINKR_LORA_REGION=${MODULINKR_LORA_REGION:-EU868}"
        echo "MODULINKR_LORA_FREQ_HZ=${MODULINKR_LORA_FREQ_HZ:-869525000}"
        echo "MODULINKR_SF=${MODULINKR_SF:-7}"
        echo "MODULINKR_BW_KHZ=${MODULINKR_BW_KHZ:-125}"
        echo "MODULINKR_MAX_TTL=${MODULINKR_MAX_TTL:-4}"
        echo "MODULINKR_DB=$MODULINKR_DB"
        echo "MODULINKR_WEB_PORT=${MODULINKR_WEB_PORT:-443}"
        echo "MODULINKR_MANAGEMENT_IPV4=${MODULINKR_MANAGEMENT_IPV4:-}"
        echo "MODULINKR_IDENTITY_CONFIG=${MODULINKR_IDENTITY_CONFIG:-/var/lib/modulinkr-web/identity.json}"
        echo "MODULINKR_SEC_ENABLED=$MODULINKR_SEC_ENABLED"
        echo "MODULINKR_SEC_KEY=$MODULINKR_SEC_KEY"
        if [ "${FIRST_BOOT:-0}" = 1 ]; then
            echo "MODULINKR_SETUP_DIRECTORY=$MODULINKR_SETUP_DIRECTORY"
            echo "MODULINKR_SETUP_ORIGIN=$MODULINKR_SETUP_ORIGIN"
            echo "MODULINKR_SETUP_PLATFORM=native"
        fi
        if [ -n "${MODULINKR_MQTT_HOST:-}" ]; then
            echo "MODULINKR_MQTT_HOST=$MODULINKR_MQTT_HOST"
            echo "MODULINKR_MQTT_PORT=${MODULINKR_MQTT_PORT:-8883}"
            echo "MODULINKR_MQTT_AUTHENTICATION=client_certificate"
            echo "MODULINKR_MQTT_CERTFILE=/etc/modulinkr/mqtt-client/gateway/client.pem"
            echo "MODULINKR_MQTT_KEYFILE=/etc/modulinkr/mqtt-client/gateway/client.key"
            echo "MODULINKR_MQTT_TLS=${MODULINKR_MQTT_TLS:-1}"
            echo "MODULINKR_MQTT_CAFILE=${MODULINKR_MQTT_CAFILE:-}"
            echo "MODULINKR_MQTT_TLS_INSECURE=${MODULINKR_MQTT_TLS_INSECURE:-0}"
        fi
    } > "$GW_ENV_FILE"
    chmod 600 "$GW_ENV_FILE"
    ok "Guardado en $GW_ENV_FILE (solo root)"
)

# gw_write_unit: genera la unidad systemd con las rutas de esta instalación.
# Sin secretos: todo viene del EnvironmentFile.
gw_write_unit() {
    step "Servicio systemd"
    cat > "$GW_UNIT" <<EOF
[Unit]
# Generado por el instalador de ModuLinkr. El beacon del árbol de rutas depende
# de este proceso: si se cae, la red LoRa se queda sin raíz hasta que systemd lo
# relanza. Por eso Restart=always.
Description=ModuLinkr gateway service (LoRa mesh root, ACK and beacon)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$GW_USER
Group=dialout
SupplementaryGroups=$GW_USER
WorkingDirectory=$APP_DIR
Environment=HOME=$GW_HOME
Environment=PYTHONDONTWRITEBYTECODE=1
EnvironmentFile=$GW_ENV_FILE
ExecStart=$GW_VENV/bin/python3 $APP_DIR/gateway_service.py
UMask=0077
Restart=always
RestartSec=2
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    ok "Unidad escrita en $GW_UNIT"
}

gw_enable() {
    step "Arranque del servicio"
    systemctl daemon-reload
    systemctl enable modulinkr-gateway >/dev/null 2>&1 || true
    systemctl restart modulinkr-gateway
    sleep 1
    if systemctl is-active --quiet modulinkr-gateway; then
        ok "modulinkr-gateway activo"
    else
        warn "El servicio no quedó activo. Revisa el registro con: journalctl -u modulinkr-gateway -n 40"
    fi
}

# install_gateway: orquesta el módulo completo.
install_gateway() {
    require_root
    gw_setup_venv
    gw_write_env
    gw_write_unit
    gw_enable
    MODULINKR_MANAGEMENT_IPV4="${MODULINKR_MANAGEMENT_IPV4:-}" bash "$APP_DIR/install_wifi_recovery.sh"
    step "Gateway listo"
    log "App: $APP_DIR   venv: $GW_VENV   usuario: $GW_USER"
    log "Configuración y secretos: $GW_ENV_FILE"
    if [ -n "${MODULINKR_MQTT_HOST:-}" ]; then
        log "Broker: $MODULINKR_MQTT_HOST:${MODULINKR_MQTT_PORT:-8883} (usuario '${MODULINKR_MQTT_USER:-}')"
    else
        log "Sin broker MQTT: la telemetría se acumula en el buffer local."
    fi
    log "Logs en vivo: journalctl -u modulinkr-gateway -f"
}
