# database.sh
# Se prepara PostgreSQL 16 con los roles de aplicación, las migraciones y
# los ajustes de memoria del Servidor. Se mantienen los datos al repetir la instalación.

PG_VERSION="${PG_VERSION:-16}"
MODULINKR_DB_NAME="${MODULINKR_DB_NAME:-modulinkr}"
MODULINKR_DB_USER="${MODULINKR_DB_USER:-modulinkr}"
MODULINKR_DB_PASSWORD="${MODULINKR_DB_PASSWORD:-}"

# Ajuste pensado para una VM de 1 GB de RAM compartida con Mosquitto
# (Plataformas V4 §despliegue). Todos configurables desde el config file.
PG_SHARED_BUFFERS="${PG_SHARED_BUFFERS:-128MB}"
PG_EFFECTIVE_CACHE_SIZE="${PG_EFFECTIVE_CACHE_SIZE:-512MB}"
PG_WORK_MEM="${PG_WORK_MEM:-4MB}"
PG_MAINTENANCE_WORK_MEM="${PG_MAINTENANCE_WORK_MEM:-32MB}"
PG_MAX_CONNECTIONS="${PG_MAX_CONNECTIONS:-20}"

SWAP_SIZE="${SWAP_SIZE:-2G}"
SWAP_FILE="${SWAP_FILE:-/swapfile}"

MODULINKR_ETC="${MODULINKR_ETC:-/etc/modulinkr}"
DB_ENV_FILE="$MODULINKR_ETC/database.env"

_psql_super() { sudo -u postgres psql -v ON_ERROR_STOP=1 -X -q "$@"; }

# Se añade el repositorio oficial de PostgreSQL si todavía no está configurado.
db_add_repos() {
    step "Repositorios de paquetes"
    apt-get install -y curl ca-certificates gnupg lsb-release >/dev/null
    install -d /usr/share/keyrings
    local codename; codename="$(lsb_release -cs)"

    if [ ! -f /usr/share/keyrings/pgdg.gpg ]; then
        curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
            | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg
    fi
    if [ ! -f /etc/apt/sources.list.d/pgdg.list ]; then
        echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] http://apt.postgresql.org/pub/repos/apt ${codename}-pgdg main" \
            > /etc/apt/sources.list.d/pgdg.list
        ok "Repositorio PGDG añadido"
    fi
    chmod 0644 /usr/share/keyrings/pgdg.gpg /etc/apt/sources.list.d/pgdg.list

    apt-get update >/dev/null
}

db_install_packages() {
    step "Instalación de PostgreSQL $PG_VERSION"
    local pkgs="postgresql-$PG_VERSION postgresql-client-$PG_VERSION"
    DEBIAN_FRONTEND=noninteractive apt-get install -y $pkgs >/dev/null
    ok "Paquetes instalados: $pkgs"
}

# db_ensure_swap: colchón de swap ante picos con MQTT y la base en 1 GB
# (Plataformas V4 §despliegue). No toca nada si ya hay swap activo.
db_ensure_swap() {
    step "Swap"
    if [ "$(swapon --show --noheadings | wc -l)" -gt 0 ]; then
        ok "Ya hay swap activo; sin cambios"
        return 0
    fi
    if [ ! -f "$SWAP_FILE" ]; then
        log "Creando $SWAP_FILE de $SWAP_SIZE"
        if ! fallocate -l "$SWAP_SIZE" "$SWAP_FILE" 2>/dev/null; then
            local mb; mb="$(numfmt --from=iec "$SWAP_SIZE")"; mb=$((mb / 1024 / 1024))
            dd if=/dev/zero of="$SWAP_FILE" bs=1M count="$mb" status=none
        fi
        chmod 600 "$SWAP_FILE"
        mkswap "$SWAP_FILE" >/dev/null
    fi
    swapon "$SWAP_FILE"
    grep -q "^$SWAP_FILE " /etc/fstab || echo "$SWAP_FILE none swap sw 0 0" >> /etc/fstab
    ok "Swap activo desde $SWAP_FILE"
}

db_ensure_running() {
    systemctl enable --now "postgresql@$PG_VERSION-main" >/dev/null 2>&1 || systemctl enable --now postgresql >/dev/null 2>&1 || true
    pg_isready >/dev/null 2>&1 || { systemctl restart postgresql; sleep 2; }
}

# db_load_or_make_password: mantiene estable la contraseña entre reejecuciones.
# Si no viene del config, la lee del env guardado; si tampoco, la genera.
db_load_or_make_password() {
    if [ -z "$MODULINKR_DB_PASSWORD" ] && [ -f "$DB_ENV_FILE" ]; then
        # shellcheck disable=SC1090
        . "$DB_ENV_FILE"
        MODULINKR_DB_PASSWORD="${MODULINKR_DB_PASSWORD:-}"
    fi
    if [ -z "$MODULINKR_DB_PASSWORD" ]; then
        MODULINKR_DB_PASSWORD="$(rand_secret)"
        log "Contraseña de la base generada automáticamente"
    fi
}

db_set_role_password() {
    local role_name="$1" role_password="$2" encoded_password
    encoded_password="$(printf '%s' "$role_password" | base64 | tr -d '\n')"
    {
        printf '\\set role_secret %s\n' "$encoded_password"
        cat <<'SQL'
SELECT format('%s ROLE %I WITH LOGIN PASSWORD %L',
    CASE WHEN EXISTS (SELECT FROM pg_roles WHERE rolname = :'role_name') THEN 'ALTER' ELSE 'CREATE' END,
    :'role_name', convert_from(decode(:'role_secret', 'base64'), 'UTF8'))
\gexec
SQL
    } | _psql_super --set=role_name="$role_name"
}

db_create_role_and_db() {
    step "Rol y base de datos"
    local role_name="$MODULINKR_DB_USER" database_name="$MODULINKR_DB_NAME"
    db_set_role_password "$role_name" "$MODULINKR_DB_PASSWORD"
    ok "Rol '$role_name' preparado"

    if _psql_super -tAc "SELECT 1 FROM pg_database WHERE datname='$database_name'" | grep -q 1; then
        ok "Base '$database_name' ya existía"
    else
        _psql_super -c "CREATE DATABASE \"$database_name\" OWNER \"$role_name\""
        ok "Base '$database_name' creada"
    fi
}

# db_apply_tuning: escribe un drop-in en conf.d en vez de tocar el
# postgresql.conf principal, para no pisar la config base del paquete.
db_apply_tuning() {
    step "Ajuste de memoria"
    local confd="${PG_CONFD:-/etc/postgresql/$PG_VERSION/main/conf.d}"
    install -d "$confd"
    # Al repetir la instalación se respetan las bibliotecas de la base existente.
    local previous_preload=""
    if [ -f "$confd/99-modulinkr.conf" ]; then
        previous_preload="$(sed -n '/^[[:space:]]*shared_preload_libraries[[:space:]]*=/p' "$confd/99-modulinkr.conf")"
    fi
    {
        echo "# Generado por el instalador de ModuLinkr. Ajuste para VM de poca RAM."
        echo "# Editar aquí, no en postgresql.conf. El instalador regenera este archivo al ejecutarse de nuevo."
        if [ -n "$previous_preload" ]; then
            printf '%s\n' "$previous_preload"
        fi
        echo "shared_buffers = $PG_SHARED_BUFFERS"
        echo "effective_cache_size = $PG_EFFECTIVE_CACHE_SIZE"
        echo "work_mem = $PG_WORK_MEM"
        echo "maintenance_work_mem = $PG_MAINTENANCE_WORK_MEM"
        echo "max_connections = $PG_MAX_CONNECTIONS"
    } > "$confd/99-modulinkr.conf"
    chmod 0644 "$confd/99-modulinkr.conf"
    ok "Ajuste escrito en conf.d/99-modulinkr.conf"
    systemctl restart postgresql
    sleep 2
    pg_isready >/dev/null 2>&1 && ok "PostgreSQL reiniciado con el nuevo ajuste"
}

db_run_migrations() {
    step "Migraciones del esquema"
    MODULINKR_DB_NAME="$MODULINKR_DB_NAME" MODULINKR_PSQL="sudo -u postgres psql" \
        bash "$SERVER_DIR/db/apply_migrations.sh" --db "$MODULINKR_DB_NAME"
}

# db_grant_app: las migraciones corren como 'postgres', así que las tablas
# quedan a su nombre. El rol de la aplicación (el que usará el consumidor
# cloud) necesita permisos sobre el esquema. Idempotente. ALTER DEFAULT
# PRIVILEGES cubre los objetos que creen futuras migraciones.
db_grant_app() {
    step "Permisos del rol de aplicación"
    local role_name="$MODULINKR_DB_USER"
    _psql_super -d "$MODULINKR_DB_NAME" <<SQL
BEGIN;
GRANT USAGE ON SCHEMA public TO "$role_name";
GRANT ALL ON ALL TABLES IN SCHEMA public TO "$role_name";
REVOKE ALL ON public.schema_migrations, public.deployment_readers FROM "$role_name";
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO "$role_name";
GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_deployment(text) TO "$role_name";
GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_events(text) TO "$role_name";
GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_locations(text) TO "$role_name";
GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_assignments(text) TO "$role_name";
GRANT USAGE ON SCHEMA modulinkr_configuration TO "$role_name";
GRANT SELECT ON modulinkr_configuration.node_activation_changes TO "$role_name";
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO "$role_name";
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO "$role_name";
COMMIT;
SQL
    ok "Permisos concedidos a '$role_name' sobre el esquema public"
}

db_save_env() {
    [ -d "$MODULINKR_ETC" ] || install -d -m 700 "$MODULINKR_ETC"
    write_private_environment "$DB_ENV_FILE" \
        MODULINKR_DB_NAME "$MODULINKR_DB_NAME" \
        MODULINKR_DB_USER "$MODULINKR_DB_USER" \
        MODULINKR_DB_PASSWORD "$MODULINKR_DB_PASSWORD" \
        MODULINKR_DB_RO_PASSWORD "$MODULINKR_DB_RO_PASSWORD"
    ok "Credenciales guardadas en $DB_ENV_FILE (solo root)"
}

# db_load_or_make_ro_password: contraseña del rol del visor, con la
# misma política que la del rol de aplicación (estable entre reejecuciones).
db_load_or_make_ro_password() {
    if [ -z "${MODULINKR_DB_RO_PASSWORD:-}" ] && [ -f "$DB_ENV_FILE" ]; then
        # shellcheck disable=SC1090
        . "$DB_ENV_FILE"
        MODULINKR_DB_RO_PASSWORD="${MODULINKR_DB_RO_PASSWORD:-}"
    fi
    if [ -z "${MODULINKR_DB_RO_PASSWORD:-}" ]; then
        MODULINKR_DB_RO_PASSWORD="$(rand_secret)"
        log "Contraseña del rol del visor generada automáticamente"
    fi
}

# El visor accede al histórico mediante la API. El rol mantiene los permisos locales.
db_configure_viewer() {
    step "Acceso local del visor y borrado de cuarentena"
    local role_name="modulinkr_ro" database_name="$MODULINKR_DB_NAME"
    db_set_role_password "$role_name" "$MODULINKR_DB_RO_PASSWORD"

    _psql_super -d "$database_name" <<SQL
GRANT CONNECT ON DATABASE "$database_name" TO "$role_name";
GRANT USAGE ON SCHEMA public TO "$role_name";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO "$role_name";
GRANT DELETE ON TABLE public.quarantine TO "$role_name";
INSERT INTO public.deployment_readers(role_name) VALUES('$role_name') ON CONFLICT DO NOTHING;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO "$role_name";
SQL
    ok "Lectura de tablas y borrado de quarantine concedidos a '$role_name'"

    local confd="${PG_CONFD:-/etc/postgresql/$PG_VERSION/main/conf.d}"
    local hba="${PG_HBA_FILE:-/etc/postgresql/$PG_VERSION/main/pg_hba.conf}"
    python3 -I "$SERVER_DIR/lib/postgres_local.py" "$confd/98-modulinkr-remote.conf" "$hba" "$database_name"
    systemctl restart "postgresql@$PG_VERSION-main" 2>/dev/null || systemctl restart postgresql
}

# install_database: orquesta el módulo completo.
install_database() {
    require_root
    db_load_or_make_password
    db_load_or_make_ro_password
    db_add_repos
    db_install_packages
    db_ensure_swap
    db_ensure_running
    db_create_role_and_db
    db_apply_tuning
    db_run_migrations
    db_grant_app
    db_configure_viewer
    db_save_env
    step "Base de datos lista"
    log "Base '$MODULINKR_DB_NAME', rol '$MODULINKR_DB_USER'. Conexión local:"
    log "  psql -h localhost -U $MODULINKR_DB_USER -d $MODULINKR_DB_NAME"
}
