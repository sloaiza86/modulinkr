# Prepara una cuenta sin inicio de sesión y separa código y datos del gateway.

readonly GW_USER=modulinkr-svc
readonly GW_HOME=/var/lib/modulinkr-data
readonly INSTALL_ROOT=/opt/modulinkr
readonly APP_DIR=$INSTALL_ROOT/pi-service
readonly WEB_DIR=$INSTALL_ROOT/pi-web

runtime_check_installation() {
    local unit directory load_state
    for unit in modulinkr-gateway.service modulinkr-web.service; do
        if ! load_state="$(systemctl show "$unit" --property=LoadState --value)" && [ "$load_state" != not-found ]; then
            die "No se pudo comprobar la unidad $unit."
        fi
        [ "$load_state" != not-found ] || continue
        directory="$APP_DIR"
        [ "$unit" != modulinkr-web.service ] || directory="$WEB_DIR"
        if [ "$load_state" != loaded ] ||
                [ "$(systemctl show "$unit" --property=User --value)" != "$GW_USER" ] ||
                [ "$(systemctl show "$unit" --property=WorkingDirectory --value)" != "$directory" ]; then
            die "La unidad $unit pertenece a una instalación anterior que requiere migración. Se conserva la configuración existente."
        fi
    done
}

runtime_check_database() {
    local database="$GW_HOME/modulinkr_buffer.db"
    if [ -n "${MODULINKR_DB:-}" ] && [ "$MODULINKR_DB" != "$database" ]; then
        die "El buffer existente requiere migración a $database. Se conservan los datos originales."
    fi
    MODULINKR_DB="$database"
}

runtime_prepare_account() {
    local account uid home shell shadow password group groups system_max_uid
    if ! getent passwd "$GW_USER" >/dev/null; then
        useradd --system --user-group --home-dir /nonexistent --no-create-home \
            --shell /usr/sbin/nologin --password '!' --groups dialout,systemd-journal "$GW_USER"
    fi
    account="$(getent passwd "$GW_USER")"
    IFS=: read -r _ _ uid _ _ home shell <<< "$account"
    shadow="$(getent shadow "$GW_USER")"
    IFS=: read -r _ password _ <<< "$shadow"
    system_max_uid="$(awk '$1 == "UID_MIN" { min = $2 } $1 == "SYS_UID_MAX" { max = $2 } END { print max ? max : (min ? min : 1000) - 1 }' /etc/login.defs)"
    if [[ ! "$uid" =~ ^[0-9]+$ || "$uid" -eq 0 || "$uid" -gt "$system_max_uid" ||
          "$home" != /nonexistent || "$shell" != /usr/sbin/nologin ||
          "$password" != '!'* && "$password" != '*'* ]] || [ "$(id -gn "$GW_USER")" != "$GW_USER" ]; then
        die "La cuenta $GW_USER existe con una configuración incompatible."
    fi
    groups="$(id -Gn "$GW_USER")"
    for group in $groups; do
        case "$group" in
            "$GW_USER"|dialout|systemd-journal) ;;
            *) die "La cuenta $GW_USER pertenece al grupo no autorizado $group." ;;
        esac
    done
    for group in dialout systemd-journal; do
        [[ " $groups " == *" $group "* ]] || die "Falta el grupo operativo $group en $GW_USER."
    done
}

runtime_prepare() {
    step "Cuenta y rutas de servicio"
    local directory owner mode environments
    [ -f "$SOURCE_WEB_DIR/firmwaremeta.py" ] || die "Falta pi-web/firmwaremeta.py en el paquete de instalación."
    for directory in /opt "$INSTALL_ROOT" "$APP_DIR" "$WEB_DIR" "$APP_DIR/.venv" "$WEB_DIR/.venv" "$MODULINKR_ETC"; do
        [ -e "$directory" ] || [ -L "$directory" ] || continue
        [ -d "$directory" ] && [ ! -L "$directory" ] || die "Ruta de instalación no válida: $directory"
        read -r owner mode < <(stat -c '%u %a' -- "$directory")
        [[ "$owner" == 0 ]] && (( (8#$mode & 022) == 0 )) || die "Ruta de instalación sin protección: $directory"
    done
    for directory in "$APP_DIR" "$WEB_DIR"; do
        [ ! -d "$directory/.venv" ] || runtime_check_venv "$directory/.venv"
    done
    runtime_prepare_account
    environments=("$GW_HOME")
    if [ "$WEB_WANTED" = 1 ]; then
        environments+=(/var/lib/modulinkr-web "$MODULINKR_ETC/api-client" "$MODULINKR_ETC/mqtt-client")
    fi
    for directory in "${environments[@]}"; do
        [ -e "$directory" ] || [ -L "$directory" ] || continue
        [[ -d "$directory" && ! -L "$directory" && "$(stat -c '%u' -- "$directory")" == "$(id -u "$GW_USER")" ]] ||
            die "El directorio de datos existente requiere migración: $directory"
    done
    install -d -o "$GW_USER" -g "$GW_USER" -m 0700 "$GW_HOME"
    install -d -o root -g "$GW_USER" -m 0710 "$MODULINKR_ETC"
    install -d -o root -g root -m 0755 "$INSTALL_ROOT"
    /usr/bin/python3 -IB "$INSTALLER_DIR/lib/install_runtime.py" "$SOURCE_APP_DIR" "$APP_DIR" "$WEB_GUI_SOURCE"
    ok "Cuenta: $GW_USER. Código: $INSTALL_ROOT. Datos: $GW_HOME."
}

runtime_check_venv() {
    local directory="$1/bin" owner mode
    [ -d "$directory" ] && [ ! -L "$directory" ] || die "Directorio Python no válido: $directory"
    read -r owner mode < <(stat -c '%u %a' -- "$directory")
    [[ "$owner" == 0 ]] && (( (8#$mode & 022) == 0 )) &&
        [ "$(realpath -e "$directory/python")" = "$(realpath -e /usr/bin/python3)" ] ||
        die "Entorno Python sin protección: $1"
}
