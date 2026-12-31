# mosquitto.sh
# Prepara en loopback el broker y las credenciales de la VM. El certificado público
# se utiliza al activar la identidad individual mediante install_mqtt_security.sh.

MQTT_TLS_PORT="${MQTT_TLS_PORT:-8883}"
CERT_DIR="${CERT_DIR:-/etc/mosquitto/certs}"
PASSWD_FILE="${PASSWD_FILE:-/etc/mosquitto/passwd}"
CONF_FILE="${CONF_FILE:-/etc/mosquitto/conf.d/modulinkr.conf}"
RSA_BITS="${RSA_BITS:-2048}"
CA_DAYS="${CA_DAYS:-3650}"
CERT_DAYS="${CERT_DAYS:-3650}"
FORCE_CERTS="${FORCE_CERTS:-0}"
LE_DIR="${LE_DIR:-/etc/letsencrypt}"

MODULINKR_USE_DOMAIN="${MODULINKR_USE_DOMAIN:-}"
MODULINKR_BROKER_DOMAIN="${MODULINKR_BROKER_DOMAIN:-}"
MODULINKR_BROKER_IP="${MODULINKR_BROKER_IP:-}"
MODULINKR_LE_EMAIL="${MODULINKR_LE_EMAIL:-}"
MODULINKR_MQTT_USER="${MODULINKR_MQTT_USER:-}"
MODULINKR_MQTT_PASSWORD="${MODULINKR_MQTT_PASSWORD:-}"

MODULINKR_ETC="${MODULINKR_ETC:-/etc/modulinkr}"
BROKER_ENV_FILE="$MODULINKR_ETC/broker.env"

# Rellenadas por la provisión del certificado.
CERTFILE=""; KEYFILE=""; BROKER_CA_HINT=""

_detect_ip() { hostname -I 2>/dev/null | awk '{print $1}'; }

# gather_broker: identifica el broker por dominio o por IP, y recoge las
# credenciales MQTT. La IP es un camino de primera clase, no un apaño: no todo
# despliegue tiene dominio.
gather_broker() {
    ask MODULINKR_USE_DOMAIN "¿Configurar el broker con un dominio? (sí/no)" "no"
    case "${MODULINKR_USE_DOMAIN,,}" in
        y|yes|si|sí|s) MODULINKR_USE_DOMAIN="yes" ;;
        *)             MODULINKR_USE_DOMAIN="no" ;;
    esac

    if [ -n "${MODULINKR_BROKER_PRIVATE_NAME:-}" ]; then
        BROKER_ADDR="$MODULINKR_BROKER_PRIVATE_NAME"
        [[ "$BROKER_ADDR" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ ]] || die "Nombre del broker no válido."
        MODULINKR_USE_DOMAIN=no
        if [[ "$BROKER_ADDR" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
            CERT_SAN="IP:$BROKER_ADDR,DNS:localhost,IP:127.0.0.1"
        else
            CERT_SAN="DNS:$BROKER_ADDR,DNS:localhost,IP:127.0.0.1"
        fi
    elif [ "$MODULINKR_USE_DOMAIN" = "yes" ]; then
        ask MODULINKR_BROKER_DOMAIN "Dominio del broker (p. ej. broker.example.org)" ""
        [ -n "$MODULINKR_BROKER_DOMAIN" ] || die "Se eligió dominio pero no se indicó ninguno."
        ask MODULINKR_LE_EMAIL "Email para Let's Encrypt (avisos de expiración; vacío = sin email)" ""
        BROKER_ADDR="$MODULINKR_BROKER_DOMAIN"
    else
        ask MODULINKR_BROKER_IP "IP pública del broker" "$(_detect_ip)"
        [ -n "$MODULINKR_BROKER_IP" ] || die "No se indicó IP y no se pudo detectar una."
        BROKER_ADDR="$MODULINKR_BROKER_IP"
        CERT_SAN="IP:$MODULINKR_BROKER_IP,DNS:localhost,IP:127.0.0.1"
    fi

    ask MODULINKR_MQTT_USER "Usuario MQTT" "modulinkr"
    ask_secret MODULINKR_MQTT_PASSWORD "Contraseña MQTT"
    [ -n "$MODULINKR_MQTT_PASSWORD" ] || die "La contraseña MQTT no puede quedar vacía."

    export MODULINKR_USE_DOMAIN MODULINKR_BROKER_DOMAIN MODULINKR_BROKER_IP
    MODULINKR_BROKER_BOOTSTRAP_CA="$CERT_DIR/bootstrap-local.crt"
    export MODULINKR_LE_EMAIL MODULINKR_MQTT_USER MODULINKR_MQTT_PASSWORD BROKER_ADDR
}

broker_install_packages() {
    step "Instalación de Mosquitto"
    printf 'Command: apt-get update\n'
    apt-get update
    apt-get install -y mosquitto mosquitto-clients openssl >/dev/null
    ok "Mosquitto instalado"
}

# broker_letsencrypt: certificado real vía certbot en modo standalone (usa el
# puerto 80). Si ya existe, no lo reemite; el timer de certbot lo renueva.
broker_letsencrypt() {
    step "Certificado Let's Encrypt para $MODULINKR_BROKER_DOMAIN"
    apt-get install -y certbot >/dev/null
    local live="$LE_DIR/live/$MODULINKR_BROKER_DOMAIN"
    if [ ! -d "$live" ]; then
        local email_arg="--register-unsafely-without-email"
        [ -n "$MODULINKR_LE_EMAIL" ] && email_arg="-m $MODULINKR_LE_EMAIL"
        log "Solicitando certificado (requiere el puerto 80 accesible desde internet)"
        certbot certonly --standalone --non-interactive --agree-tos $email_arg \
            -d "$MODULINKR_BROKER_DOMAIN" \
            || die "Certbot no pudo emitir el certificado. Comprueba que el puerto 80 esté accesible en el NSG de Azure y que el dominio apunte a esta VM."
        ok "Certificado emitido"
    else
        ok "El certificado ya existe; certbot lo renueva por su timer"
    fi
    broker_deploy_le_cert
    broker_install_renewal_hook
    CERTFILE="$CERT_DIR/fullchain.pem"; KEYFILE="$CERT_DIR/privkey.pem"
    BROKER_CA_HINT="confianza pública (Let's Encrypt)"
    warn "Certbot necesita el puerto 80 accesible durante las renovaciones, aproximadamente cada 60 días."
    warn "Mantén abierto el puerto 80 en el NSG de Azure. Comprueba la renovación con: sudo certbot renew --dry-run"
}

# broker_deploy_le_cert: copia el cert de Let's Encrypt a la carpeta de
# Mosquitto con permisos que el usuario 'mosquitto' puede leer (la clave en
# /etc/letsencrypt es solo-root).
broker_deploy_le_cert() {
    install -d -m 755 "$CERT_DIR"
    local live="$LE_DIR/live/$MODULINKR_BROKER_DOMAIN"
    install -o root -g mosquitto -m 644 "$live/fullchain.pem" "$CERT_DIR/fullchain.pem"
    install -o root -g mosquitto -m 640 "$live/privkey.pem"  "$CERT_DIR/privkey.pem"
    ok "Certificado desplegado en $CERT_DIR"
}

# broker_install_renewal_hook: al renovar, certbot vuelve a copiar el cert a
# Mosquitto y reinicia el servicio. Sin esto, Mosquitto seguiría sirviendo el
# viejo. El hook se dispara tras CUALQUIER renovación de certbot, así que filtra
# por dominio ($RENEWED_DOMAINS) y usa la ruta que certbot renovó de verdad
# ($RENEWED_LINEAGE). Reinicia (no recarga): garantiza que carga el cert nuevo
# sea cual sea la versión de Mosquitto; la desconexión es de un instante y los
# nodos reconectan.
broker_install_renewal_hook() {
    local hookdir="$LE_DIR/renewal-hooks/deploy"
    install -d "$hookdir"
    cat > "$hookdir/modulinkr-mosquitto.sh" <<EOF
#!/usr/bin/env bash
# Redespliega el certificado renovado a Mosquitto. Generado por el instalador
# de ModuLinkr. Ejecutado por certbot como deploy-hook tras cada renovación.
set -e
DOMAIN="$MODULINKR_BROKER_DOMAIN"
DEST="$CERT_DIR"
# Actuar solo si la renovación incluye nuestro dominio.
case " \${RENEWED_DOMAINS:-} " in *" \$DOMAIN "*) ;; *) [ -z "\${RENEWED_DOMAINS:-}" ] || exit 0 ;; esac
LINEAGE="\${RENEWED_LINEAGE:-$LE_DIR/live/\$DOMAIN}"
install -o root -g mosquitto -m 644 "\$LINEAGE/fullchain.pem" "\$DEST/fullchain.pem"
install -o root -g mosquitto -m 640 "\$LINEAGE/privkey.pem"  "\$DEST/privkey.pem"
systemctl restart mosquitto
EOF
    chmod +x "$hookdir/modulinkr-mosquitto.sh"
    ok "Hook de renovación instalado"
}

# Los dos brokers solo necesitan leer la clave TLS del Servidor.
broker_protect_signing_key() {
    local key="$1"
    if [ -L "$key" ] || { [ -e "$key" ] && [ ! -f "$key" ]; }; then
        printf 'ERROR: mqtt_signing_key_invalid\n' >&2
        return 1
    fi
    if [ -f "$key" ]; then
        chmod 0600 "$key"
        chown root:root "$key"
    fi
}

# broker_selfsigned: CA autofirmada RSA y certificado de servidor RSA cuando no
# hay dominio. Server-auth: la identidad del cliente va por usuario y
# contraseña, no por certificado de cliente.
broker_selfsigned() {
    warn "Sin dominio: se generará un certificado AUTOFIRMADO. No es de confianza pública;"
    warn "La CA de la instalación debe estar disponible para los clientes al activar mTLS."
    step "Certificado autofirmado (RSA)"
    install -d -m 755 "$CERT_DIR"
    local ca_key="$CERT_DIR/ca.key" ca_crt="$CERT_DIR/ca.crt"
    local srv_key="$CERT_DIR/server.key" srv_crt="$CERT_DIR/server.crt"
    local srv_csr="$CERT_DIR/server.csr" srv_ext="$CERT_DIR/server.ext"

    if [ -f "$srv_crt" ] && [ "$FORCE_CERTS" != "1" ]; then
        warn "Ya existe $srv_crt; no se regenera (FORCE_CERTS=1 para rehacerlo)."
    else
        openssl genrsa -out "$ca_key" "$RSA_BITS" 2>/dev/null
        openssl req -x509 -new -nodes -key "$ca_key" -sha256 -days "$CA_DAYS" \
            -addext 'basicConstraints=critical,CA:TRUE' \
            -addext 'keyUsage=critical,keyCertSign,cRLSign' \
            -addext 'subjectKeyIdentifier=hash' \
            -subj "/O=ModuLinkr/CN=ModuLinkr Root CA" -out "$ca_crt" 2>/dev/null
        openssl genrsa -out "$srv_key" "$RSA_BITS" 2>/dev/null
        openssl req -new -key "$srv_key" -subj "/O=ModuLinkr/CN=$BROKER_ADDR" \
            -out "$srv_csr" 2>/dev/null
        cat > "$srv_ext" <<EOF
subjectAltName = $CERT_SAN
basicConstraints = CA:FALSE
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
EOF
        openssl x509 -req -in "$srv_csr" -CA "$ca_crt" -CAkey "$ca_key" \
            -CAcreateserial -out "$srv_crt" -days "$CERT_DAYS" -sha256 \
            -extfile "$srv_ext" 2>/dev/null
        rm -f "$srv_csr" "$srv_ext"
        ok "CA y certificado de servidor generados (SAN: $CERT_SAN)"
    fi
    chown -R root:mosquitto "$CERT_DIR" 2>/dev/null || true
    chmod 644 "$ca_crt" "$srv_crt" 2>/dev/null || true
    broker_protect_signing_key "$ca_key"
    chmod 0640 "$srv_key"
    CERTFILE="$srv_crt"; KEYFILE="$srv_key"
    BROKER_CA_HINT="$ca_crt (autofirmada; para clientes que quieran validar)"
}

broker_provision_cert() {
    if [ "$MODULINKR_USE_DOMAIN" = "yes" ]; then
        broker_letsencrypt
    else
        broker_selfsigned
    fi
}

broker_write_config() {
    step "Configuración de Mosquitto"
    local local_cert="$CERT_DIR/bootstrap-local.crt" local_key="$CERT_DIR/bootstrap-local.key"
    if [ ! -r "$local_cert" ] || [ ! -r "$local_key" ]; then
        openssl req -x509 -newkey rsa:2048 -nodes -days "$CERT_DAYS" \
            -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
            -keyout "$local_key" -out "$local_cert" 2>/dev/null
        chown root:mosquitto "$local_key"
        chmod 0640 "$local_key"
        chmod 0644 "$local_cert"
    fi
    backup_once "$CONF_FILE"
    cat > "$CONF_FILE" <<EOF
# Preparación local del broker antes de activar los certificados individuales.
per_listener_settings false
allow_anonymous false
password_file $PASSWD_FILE

listener $MQTT_TLS_PORT 127.0.0.1
certfile $local_cert
keyfile $local_key
tls_version tlsv1.2
EOF
    ok "Listener TLS local en 127.0.0.1:$MQTT_TLS_PORT"
}

# La conversión opera sobre una sola entrada para conservar los hashes de los demás usuarios.
broker_set_password() (
    set -e
    step "Credenciales MQTT"
    case "$MODULINKR_MQTT_USER" in ''|*:*|*$'\r'*|*$'\n'*) die "mqtt_username_invalid" ;; esac
    case "$MODULINKR_MQTT_PASSWORD" in ''|*$'\r'*|*$'\n'*) die "mqtt_password_invalid" ;; esac
    local stage
    umask 077
    stage="$(mktemp -d "$(dirname "$PASSWD_FILE")/.modulinkr-password.XXXXXXXX")"
    trap 'rm -rf -- "$stage"' EXIT
    printf '%s:%s\n' "$MODULINKR_MQTT_USER" "$MODULINKR_MQTT_PASSWORD" > "$stage/entry"
    mosquitto_passwd -U "$stage/entry"
    if [ -f "$PASSWD_FILE" ]; then
        MODULINKR_PASSWORD_ACCOUNT="$MODULINKR_MQTT_USER" awk -F: '$1 != ENVIRON["MODULINKR_PASSWORD_ACCOUNT"]' "$PASSWD_FILE" > "$stage/merged"
    else
        : > "$stage/merged"
    fi
    cat "$stage/entry" >> "$stage/merged"
    chown root:mosquitto "$stage/merged"
    chmod 640 "$stage/merged"
    mv -f "$stage/merged" "$PASSWD_FILE"
    ok "Usuario MQTT '$MODULINKR_MQTT_USER' listo"
)

broker_enable() {
    step "Servicio"
    systemctl enable mosquitto >/dev/null 2>&1 || true
    systemctl restart mosquitto
    sleep 1
    if systemctl is-active --quiet mosquitto; then
        ok "Mosquitto activo"
    else
        warn "Mosquitto no quedó activo. Revisa el servicio con: journalctl -u mosquitto -n 40"
    fi
}

broker_save_env() {
    [ -d "$MODULINKR_ETC" ] || install -d -m 700 "$MODULINKR_ETC"
    write_private_environment "$BROKER_ENV_FILE" \
        MODULINKR_BROKER_ADDR "$BROKER_ADDR" \
        MODULINKR_BROKER_TLS_PORT "$MQTT_TLS_PORT" \
        MODULINKR_BROKER_CERT "$CERTFILE" \
        MODULINKR_BROKER_KEY "$KEYFILE" \
        MODULINKR_BROKER_BOOTSTRAP_CA "$CERT_DIR/bootstrap-local.crt" \
        MODULINKR_MQTT_USER "$MODULINKR_MQTT_USER" \
        MODULINKR_MQTT_PASSWORD "$MODULINKR_MQTT_PASSWORD"
    ok "Parámetros guardados en $BROKER_ENV_FILE (solo root)"
}

# install_broker: orquesta el módulo completo.
install_broker() {
    require_root
    [ ! -f /etc/modulinkr/mqtt-mtls.enabled ] || die "mqtt_security_installer_required"
    broker_install_packages
    broker_provision_cert
    broker_write_config
    broker_set_password
    broker_enable
    broker_save_env
    step "Broker listo"
    log "Endpoint TLS de preparación: 127.0.0.1:$MQTT_TLS_PORT"
    log "Certificado: $CERTFILE"
    log "El acceso remoto requiere activar la identidad individual con install_mqtt_security.sh --activate"
}
