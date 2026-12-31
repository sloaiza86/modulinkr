#!/usr/bin/env bash
# lib/web.sh
# Módulo del visor web (pi-web) para el Gateway Installer. Opcional: se
# ofrece tras instalar el gateway y se salta limpio si el operador no lo
# quiere o si el árbol pi-web no está junto a pi-service. Idempotente:
# reejecutar actualiza dependencias y assets, respeta el env existente y
# reinicia el servicio.
#
# Mismas convenciones que el resto: pregunta solo lo que el operador sabe
# (cliente de identidad y URL HTTPS de la API de la VM),
# secretos en /etc/modulinkr/web.env (solo root), unidad systemd generada
# con las rutas de esta instalación.

WEB_ENV_FILE="$MODULINKR_ETC/web.env"
WEB_UNIT="/etc/systemd/system/modulinkr-web.service"

: "${WEB_DIR:=$(dirname "$APP_DIR")/pi-web}"
: "${SOURCE_WEB_DIR:=$WEB_DIR}"
WEB_VENV="$WEB_DIR/.venv"

# Se conserva el par anterior. Las altas nuevas quedan en el estado del visor.
WEB_TLS_DIR="/var/lib/modulinkr-web/tls"
WEB_CERT="$WEB_DIR/.tls/web-cert.pem"
WEB_KEY="$WEB_DIR/.tls/web-key.pem"
WEB_TRUST_CERT=""

WEB_WANTED=0
WEB_GUI_DIST=""
WEB_GUI_SOURCE=""

web_select_gui() {
    local candidate="$SOURCE_WEB_DIR/frontend/dist"
    if [ ! -f "$candidate/index.html" ] || [ ! -d "$candidate/assets" ]; then
        printf '%s\n' 'identity_gui_build_required' >&2
        return 1
    fi
    /usr/bin/python3 -IB "$SOURCE_APP_DIR/verify_viewer_build.py" --check-dist "$candidate" || return 1
    WEB_GUI_SOURCE="$candidate"
    WEB_GUI_DIST="$WEB_DIR/frontend/dist"
}

web_load_env() {
    if [ -f "$WEB_ENV_FILE" ]; then
        # shellcheck disable=SC1090
        . "$WEB_ENV_FILE"
        ok "Configuración anterior del visor cargada desde $WEB_ENV_FILE"
    fi
}

web_ipv4_origin() {
    PYTHONPATH="$SOURCE_APP_DIR" /usr/bin/python3 -B -c \
        'import sys; from setup_state import ipv4_https_origin; print(ipv4_https_origin(sys.argv[1]))' "$1"
}

gather_web() {
    local operator_api_url="${MODULINKR_API_TRUSTED_ORIGIN:-${MODULINKR_API_URL:-}}"
    local previous_api_url
    step "Visor web (opcional)"
    if [ ! -d "$SOURCE_WEB_DIR" ]; then
        warn "No hay árbol pi-web junto a pi-service ($SOURCE_WEB_DIR); visor omitido"
        return 0
    fi
    if ! confirm "¿Instalar el visor web del gateway?" "y"; then
        log "Visor omitido a petición del operador"
        return 0
    fi
    web_select_gui
    WEB_WANTED=1
    web_load_env
    previous_api_url="${MODULINKR_API_URL:-}"
    MODULINKR_API_URL="$operator_api_url"

    MODULINKR_WEB_PORT=443
    ask MODULINKR_GATEWAY_NAME "Nombre del Gateway" "${MODULINKR_GATEWAY_NAME:-Gateway}"
    MODULINKR_IDENTITY_CONFIG="/var/lib/modulinkr-web/identity.json"
    local address default_origin
    MODULINKR_MANAGEMENT_IPV4="$(MODULINKR_MANAGEMENT_IPV4="${MODULINKR_MANAGEMENT_IPV4:-}" \
        PYTHONPATH="$SOURCE_APP_DIR" /usr/bin/python3 -B -c \
        'from setup_state import management_addresses, physical_addresses; print(",".join(management_addresses() or physical_addresses()))')" ||
        die "No se pudieron validar las direcciones de administración."
    address="${MODULINKR_MANAGEMENT_IPV4%%,*}"
    default_origin=""
    if [ -n "$address" ]; then default_origin="https://$address"; fi
    if [ "${FIRST_BOOT:-0}" = 1 ]; then
        MODULINKR_SETUP_DIRECTORY=/var/lib/modulinkr-web/setup
        MODULINKR_SETUP_ORIGIN="${MODULINKR_SETUP_ORIGIN:-$default_origin}"
        MODULINKR_SETUP_ORIGIN="$(web_ipv4_origin "$MODULINKR_SETUP_ORIGIN")" ||
            die "La puesta en marcha requiere una dirección HTTPS con IPv4."
    elif [ ! -f "$MODULINKR_IDENTITY_CONFIG" ]; then
        ask MODULINKR_IDENTITY_ISSUER "URL HTTPS del ámbito de identidad" ""
        ask MODULINKR_IDENTITY_CLIENT_ID "Identificador del cliente de este gateway" ""
        ask MODULINKR_IDENTITY_PUBLIC_ORIGIN "URL HTTPS del visor (nombre DNS o dirección IPv4)" "$default_origin"
        MODULINKR_IDENTITY_PUBLIC_ORIGIN="$(PYTHONPATH="$SOURCE_APP_DIR" /usr/bin/python3 -B -c \
            'import sys; from setup_state import viewer_origin; print(viewer_origin(sys.argv[1]))' "$MODULINKR_IDENTITY_PUBLIC_ORIGIN")" ||
            die "Indica la URL HTTPS del visor con un nombre DNS completo o una dirección IPv4."
        ask_secret MODULINKR_IDENTITY_CLIENT_SECRET "Secreto del cliente de este gateway"
    fi

    ask MODULINKR_API_URL "URL HTTPS de confianza de la API del histórico" "${MODULINKR_API_TRUSTED_ORIGIN:-}"
    if [ -z "$MODULINKR_API_URL" ] && [ -n "$previous_api_url" ]; then
        die "Indica la URL HTTPS de confianza de la API para actualizar el visor."
    fi
    if [ -n "${MODULINKR_API_URL:-}" ]; then
        MODULINKR_API_URL="$(/usr/bin/python3 -I - "$MODULINKR_API_URL" <<'PY'
import sys
from urllib.parse import urlsplit
import re
value = urlsplit(sys.argv[1].strip())
if (value.scheme != 'https' or not value.hostname or value.username is not None or value.password is not None
        or value.query or value.fragment or value.path not in ('','/','/api/v1','/api/v1/')
        or not re.fullmatch(r'[A-Za-z0-9_.:\[\]-]+', value.netloc)
        or value.port is not None and not 1 <= value.port <= 65535):
    raise SystemExit('api_url_invalid')
print('https://' + value.netloc + '/api/v1')
PY
)"
    fi
    export MODULINKR_WEB_PORT MODULINKR_GATEWAY_NAME MODULINKR_IDENTITY_CONFIG MODULINKR_API_URL
}

web_setup_venv() (
    umask 022
    step "Entorno Python del visor"
    if [ ! -d "$WEB_VENV" ]; then
        run /usr/bin/python3 -I -m venv "$WEB_VENV"
        ok "Entorno Python creado en $WEB_VENV"
    else
        ok "Entorno Python reutilizado en $WEB_VENV"
    fi
    local -a package_index=()
    if [ "${FIRST_BOOT:-0}" = 1 ] && [ -d "${MODULINKR_IMAGE_WHEELHOUSE:-/nonexistent}" ]; then
        package_index=(--no-index --find-links "$MODULINKR_IMAGE_WHEELHOUSE")
    fi
    run "$WEB_VENV/bin/python" -I -m pip --isolated install "${package_index[@]}" --upgrade pip
    run "$WEB_VENV/bin/python" -I -m pip --isolated install "${package_index[@]}" \
        fastapi uvicorn 'httpx>=0.28,<1' 'pydantic>=2.7,<3' \
        'cryptography>=44,<51' 'PyJWT>=2.15,<3' pyserial paho-mqtt 'paramiko==5.1.0' 'smbprotocol==1.17.0'
    ok "Dependencias instaladas en el entorno Python del visor"
)

web_fetch_vendor() (
    umask 022
    step "Recursos del visor"
    if [ "${MODULINKR_NATIVE_PC:-0}" = 1 ]; then
        test -s "$WEB_DIR/static/vendor/esptool-bundle.js"
        return
    fi
    if [ "${FIRST_BOOT:-0}" = 1 ] && [ -d "${MODULINKR_IMAGE_WHEELHOUSE:-/nonexistent}" ]; then
        ok "Recursos incluidos en la imagen."
        return
    fi
    local stage
    stage="$(mktemp -d)"
    trap 'rm -rf -- "$stage"' EXIT
    chown nobody "$stage"
    install -m 0644 "$WEB_DIR/get_vendor.sh" "$stage/get_vendor.sh"
    # La descarga de esptool se mantiene fuera del árbol instalado.
    if runuser -u nobody -- env HOME=/nonexistent PATH=/usr/bin:/bin /bin/bash "$stage/get_vendor.sh" --runtime-only; then
        /usr/bin/python3 -I -B - "$INSTALLER_DIR/lib" "$stage" "$WEB_DIR/static/vendor" <<'PYVENDOR'
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from install_runtime import install_vendor

install_vendor(Path(sys.argv[2]), Path(sys.argv[3]))
PYVENDOR
        ok "Recursos descargados en static/vendor"
    elif [ -f "$WEB_DIR/static/vendor/esptool-bundle.js" ]; then
        warn "No se pudieron descargar los recursos. Se utilizan los archivos ya presentes."
    else
        warn "Los recursos no están completos. Algunas funciones del visor no estarán disponibles."
        warn "Se conserva el contenido local de static/vendor."
    fi
)

web_make_cert() {
    step "Certificado TLS del visor"
    if [[ -n "${MODULINKR_WEB_CERT:-}" && -z "${MODULINKR_WEB_KEY:-}" ]] || \
       [[ -z "${MODULINKR_WEB_CERT:-}" && -n "${MODULINKR_WEB_KEY:-}" ]]; then
        die "La configuración HTTPS del visor está incompleta. Se conservan los archivos existentes."
    fi
    WEB_CERT="${MODULINKR_WEB_CERT:-$WEB_CERT}"
    WEB_KEY="${MODULINKR_WEB_KEY:-$WEB_KEY}"
    WEB_TRUST_CERT="${MODULINKR_VIEWER_TRUST_CERT:-}"
    if [ -f "$WEB_CERT" ] && [ -f "$WEB_KEY" ]; then
        runuser -u "$GW_USER" -- test -r "$WEB_CERT" && runuser -u "$GW_USER" -- test -r "$WEB_KEY" ||
            die "La cuenta $GW_USER requiere lectura del certificado y de la clave HTTPS."
        ok "Certificado ya presente en $WEB_CERT (se conserva)"
        return 0
    fi
    if [[ -e "$WEB_CERT" || -L "$WEB_CERT" || -e "$WEB_KEY" || -L "$WEB_KEY" ]]; then
        die "El par HTTPS del visor está incompleto. Se conservan los archivos existentes."
    fi
    if [[ -n "${MODULINKR_WEB_CERT:-}" || -n "${MODULINKR_WEB_KEY:-}" ]]; then
        die "Faltan los archivos HTTPS seleccionados. Se conserva la configuración existente."
    fi
    install -d -m 0700 -o "$GW_USER" -g "$(id -gn "$GW_USER")" "$(dirname "$WEB_TLS_DIR")"
    local -a origin_args bootstrap_args
    if [ -f "$MODULINKR_IDENTITY_CONFIG" ]; then
        origin_args=(--identity-config "$MODULINKR_IDENTITY_CONFIG")
    elif [ "${FIRST_BOOT:-0}" = 1 ]; then
        origin_args=(--origin "$MODULINKR_SETUP_ORIGIN")
    else
        origin_args=(--origin "$MODULINKR_IDENTITY_PUBLIC_ORIGIN")
    fi
    bootstrap_args=(bootstrap --san 127.0.0.1)
    local ip
    local -a addresses
    IFS=, read -r -a addresses <<< "$MODULINKR_MANAGEMENT_IPV4"
    for ip in "${addresses[@]}"; do bootstrap_args+=(--san "$ip"); done
    if [ -n "$WEB_TRUST_CERT" ]; then bootstrap_args+=(--issuer-root "$WEB_TRUST_CERT"); fi
    if ! run sudo -u "$GW_USER" -H "$WEB_VENV/bin/python" "$WEB_DIR/viewer_identity.py" \
            --directory "$WEB_TLS_DIR" --api-url "${MODULINKR_API_URL:-}" "${origin_args[@]}" "${bootstrap_args[@]}"; then
        die "No se pudo aprovisionar el certificado HTTPS del visor."
    fi
    WEB_CERT="$WEB_TLS_DIR/live/web-cert.pem"
    WEB_KEY="$WEB_TLS_DIR/live/web-key.pem"
    WEB_TRUST_CERT=""
    if [ -f "$WEB_TLS_DIR/live/issuer-root.pem" ]; then WEB_TRUST_CERT="$WEB_TLS_DIR/live/issuer-root.pem"; fi
    ok "Certificado HTTPS en $WEB_CERT"
}

web_write_env() (
    local gateway_name
    gateway_name="$(/usr/bin/python3 -I - "${MODULINKR_GATEWAY_NAME:-Gateway}" <<'PYNAME'
import sys
name = ' '.join(sys.argv[1].split())[:80] or 'Gateway'
quoted_characters = str.maketrans({'\\': '\\\\', '"': '\\"', '$': '\\$', chr(96): '\\' + chr(96)})
print(name.translate(quoted_characters))
PYNAME
)"
    step "Configuración y secretos del visor"
    umask 077
    install -d -m 700 -o "$GW_USER" -g "$(id -gn "$GW_USER")" /var/lib/modulinkr-web
    if [ "${FIRST_BOOT:-0}" = 1 ]; then
        [ ! -L "$MODULINKR_SETUP_DIRECTORY" ] || die "Directorio de puesta en marcha no válido."
        install -d -m 0700 -o "$GW_USER" -g "$GW_USER" "$MODULINKR_SETUP_DIRECTORY"
    elif [ ! -f "$MODULINKR_IDENTITY_CONFIG" ]; then
        export MODULINKR_IDENTITY_ISSUER MODULINKR_IDENTITY_CLIENT_ID MODULINKR_IDENTITY_CLIENT_SECRET MODULINKR_IDENTITY_PUBLIC_ORIGIN
        sudo -H -u "$GW_USER" \
            --preserve-env=MODULINKR_IDENTITY_ISSUER,MODULINKR_IDENTITY_CLIENT_ID,MODULINKR_IDENTITY_CLIENT_SECRET,MODULINKR_IDENTITY_PUBLIC_ORIGIN \
            -- "$WEB_VENV/bin/python" - "$WEB_DIR" "$MODULINKR_IDENTITY_CONFIG" <<'PYCONFIG'
import json
import os
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from identity_session import IdentitySettings
settings = IdentitySettings(issuer=os.environ['MODULINKR_IDENTITY_ISSUER'], client_id=os.environ['MODULINKR_IDENTITY_CLIENT_ID'], client_secret=os.environ['MODULINKR_IDENTITY_CLIENT_SECRET'], public_origin=os.environ['MODULINKR_IDENTITY_PUBLIC_ORIGIN'])
path = Path(sys.argv[2])
os.umask(0o077)
with path.open('x') as handle:
    json.dump(settings.__dict__, handle)
    handle.write('\n')
PYCONFIG
        unset MODULINKR_IDENTITY_CLIENT_SECRET
    fi
    {
        echo "# Configuración del visor web ModuLinkr. Generada por el instalador."
        echo "# Solo root. No versionar."
        echo "MODULINKR_DB=$MODULINKR_DB"
        echo "MODULINKR_WEB_PORT=$MODULINKR_WEB_PORT"
        echo "MODULINKR_MANAGEMENT_IPV4=$MODULINKR_MANAGEMENT_IPV4"
        printf 'MODULINKR_GATEWAY_NAME="%s"\n' "$gateway_name"
        echo "MODULINKR_IDENTITY_CONFIG=$MODULINKR_IDENTITY_CONFIG"
        if [ "${FIRST_BOOT:-0}" = 1 ]; then
            echo "MODULINKR_SETUP_DIRECTORY=$MODULINKR_SETUP_DIRECTORY"
            echo "MODULINKR_SETUP_ORIGIN=$MODULINKR_SETUP_ORIGIN"
            echo "MODULINKR_SETUP_PLATFORM=native"
        fi
        echo "MODULINKR_GUI_V2_DIST=$WEB_GUI_DIST"
        echo "MODULINKR_WEB_ONLINE_S=${MODULINKR_WEB_ONLINE_S:-30}"
        # El visor lee el par TLS y sirve el certificado público en /cert.
        echo "MODULINKR_WEB_CERT=$WEB_CERT"
        echo "MODULINKR_WEB_KEY=$WEB_KEY"
        if [ -n "$WEB_TRUST_CERT" ]; then echo "MODULINKR_VIEWER_TRUST_CERT=$WEB_TRUST_CERT"; fi
        # El proveedor se configura después desde el visor. La credencial se
        # conserva si ya fue guardada en una instalación anterior.
        echo "MODULINKR_AI_PROVIDER=${MODULINKR_AI_PROVIDER:-openai}"
        echo "MODULINKR_AI_MODEL=${MODULINKR_AI_MODEL:-}"
        echo "MODULINKR_AI_BASE_URL=${MODULINKR_AI_BASE_URL:-https://api.openai.com/v1}"
        echo "MODULINKR_AI_ALLOW_INSECURE_DEV=${MODULINKR_AI_ALLOW_INSECURE_DEV:-0}"
        if [ -n "${MODULINKR_AI_API_KEY_B64:-}" ]; then
            echo "MODULINKR_AI_API_KEY_B64=$MODULINKR_AI_API_KEY_B64"
        fi
        if [ -n "${MODULINKR_AI_VERIFIED_SHA256:-}" ]; then
            echo "MODULINKR_AI_VERIFIED_SHA256=$MODULINKR_AI_VERIFIED_SHA256"
        fi
        # Puerto serie del módulo de radio LoRa: el comisionamiento por USB lo excluye
        # de la detección (abrirlo resetearía la radio del gateway).
        if [ -n "${MODULINKR_PORT:-}" ]; then
            echo "MODULINKR_GATEWAY_PORT=$MODULINKR_PORT"
        fi
        echo "MODULINKR_API_URL=${MODULINKR_API_URL:-}"
        echo "MODULINKR_API_TRUSTED_ORIGIN=${MODULINKR_API_URL%/api/v1}"
    } > "$WEB_ENV_FILE"
    chmod 600 "$WEB_ENV_FILE"
    ok "Guardado en $WEB_ENV_FILE (solo root)"
)

web_prepare_api_identity() {
    install -d -m 0700 -o "$GW_USER" -g "$(id -gn "$GW_USER")" "$MODULINKR_ETC/api-client"
    install -d -m 0700 -o "$GW_USER" -g "$(id -gn "$GW_USER")" "$MODULINKR_ETC/mqtt-client"
    if [ -n "${MODULINKR_API_URL:-}" ]; then
        printf 'MODULINKR_API_URL=%s\n' "$MODULINKR_API_URL" | /usr/local/libexec/modulinkr-web/set_db.sh
    fi
    if [ -f "$MODULINKR_DB" ]; then
        if ! sudo -u "$GW_USER" -H "$WEB_VENV/bin/python" "$WEB_DIR/cloud_identity.py" \
                --database "$MODULINKR_DB" --directory "$MODULINKR_ETC/api-client" create-request; then
            warn "event=api.identity_pending"
        fi
    else
        log "event=api.identity_pending reason=gateway_database_unavailable"
    fi
}

web_write_sudoers() {
    step "Permisos sudo acotados del visor"
    /bin/bash -p "$APP_DIR/install_web_helpers.sh" "$GW_USER"
    bash "$APP_DIR/install_network_config.sh" "$GW_USER"
    bash "$APP_DIR/install_maintenance.sh" "$GW_USER"
    bash "$APP_DIR/install_radio_firmware.sh" "$GW_USER"
}

web_write_unit() {
    step "Servicio systemd del visor"
    cat > "$WEB_UNIT" <<EOF
[Unit]
# Generado por el instalador de ModuLinkr. El visor es independiente del
# servicio del gateway: lee su buffer en solo lectura, así que puede caerse
# o reiniciarse sin tocar la red LoRa.
Description=ModuLinkr web viewer (network state, topology, data charts)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
StateDirectory=modulinkr-ai
StateDirectoryMode=0700
User=$GW_USER
Group=$GW_USER
WorkingDirectory=$WEB_DIR
Environment=HOME=$GW_HOME
Environment=PYTHONDONTWRITEBYTECODE=1
EnvironmentFile=$WEB_ENV_FILE
AmbientCapabilities=CAP_NET_BIND_SERVICE
ExecStart=$WEB_VENV/bin/python -m container_viewer
UMask=0077
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    install -d -m 755 /etc/systemd/system/modulinkr-web.service.d
    printf '[Service]\nEnvironment="MODULINKR_GUI_V2_DIST=%s"\n' "$WEB_GUI_DIST" > /etc/systemd/system/modulinkr-web.service.d/gui-v2-bench.conf
    chmod 644 /etc/systemd/system/modulinkr-web.service.d/gui-v2-bench.conf
    ok "Unidad escrita en $WEB_UNIT"
}

web_enable() {
    step "Arranque del visor"
    systemctl daemon-reload
    systemctl enable modulinkr-web >/dev/null 2>&1 || true
    systemctl restart modulinkr-web
    /usr/bin/python3 -I "$APP_DIR/verify_viewer_build.py" "$WEB_GUI_SOURCE" ||
        die "No se pudo verificar la compilación publicada. Revisa el servicio modulinkr-web y el paquete de instalación."
    ok "modulinkr-web activo en el puerto $MODULINKR_WEB_PORT"
    local origin="${MODULINKR_SETUP_ORIGIN:-${MODULINKR_IDENTITY_PUBLIC_ORIGIN:-}}"
    if [ -z "$origin" ] && [ -f "$MODULINKR_IDENTITY_CONFIG" ]; then
        origin="$(runuser -u "$GW_USER" -- "$WEB_VENV/bin/python" -c \
            'import json, sys; print(json.load(open(sys.argv[1]))["public_origin"])' "$MODULINKR_IDENTITY_CONFIG")"
    fi
    if [ -n "$origin" ]; then log "Visor: $origin"; fi
}

web_prepare_setup_radio() {
    if [ "${SETUP_RADIO_PORT_AMBIGUOUS:-0}" = 1 ]; then
        warn 'event=radio.first_boot_skipped code=radio_usb_ambiguous'
        return 0
    fi
    if ! runuser -u "$GW_USER" -- "$WEB_VENV/bin/python" -EsB "$WEB_DIR/radio_firmware.py" \
            --first-boot "$APP_DIR/lora-radio.bin" "$MODULINKR_PORT"; then
        warn 'event=radio.first_boot_pending'
    fi
}

web_enable_setup_console() {
    cat > /etc/systemd/system/modulinkr-setup-console.service <<EOF
[Unit]
Description=ModuLinkr first-run code on the local console
After=modulinkr-web.service getty@tty1.service
ConditionPathExists=!$MODULINKR_IDENTITY_CONFIG

[Service]
Type=oneshot
User=$GW_USER
Group=$GW_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$WEB_ENV_FILE
ExecStart=$WEB_VENV/bin/python $APP_DIR/setup_state.py --boot
UMask=0077
StandardOutput=tty
StandardError=null
TTYPath=/dev/tty1

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable --now modulinkr-setup-console.service
}

install_web() {
    [ "$WEB_WANTED" = "1" ] || return 0
    [ "$(id -u "$GW_USER")" -ne 0 ] || die "El visor requiere una cuenta de servicio sin privilegios."
    web_setup_venv
    web_fetch_vendor
    web_make_cert
    web_write_env
    web_write_sudoers
    web_prepare_api_identity
    web_write_unit
    web_enable
    bash "$APP_DIR/install_api_identity.sh" "$GW_USER" "$WEB_DIR" "$WEB_ENV_FILE"
    bash "$APP_DIR/install_viewer_renewal.sh" "$GW_USER" "$WEB_DIR" "$WEB_ENV_FILE"
    bash "$APP_DIR/install_bacnet.sh" "$GW_USER" "$WEB_DIR" "$MODULINKR_DB"
    bash "$APP_DIR/install_gateway_diagnostics.sh"
    local catalog_key=/etc/modulinkr/update-catalog.pub
    if [ ! -f "$catalog_key" ]; then
        catalog_key="$SOURCE_APP_DIR/update-catalog.pub"
    fi
    bash "$SOURCE_APP_DIR/install_package_updates.sh" gateway "$catalog_key"
    # En PC se usa una radio ya programada y la terminal privada del administrador.
    if [ "${FIRST_BOOT:-0}" = 1 ] && [ "${MODULINKR_NATIVE_PC:-0}" != 1 ]; then
        web_prepare_setup_radio
        web_enable_setup_console
    fi
}
