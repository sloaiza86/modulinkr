#!/usr/bin/env bash
# apply_migrations.sh
# Aplica en orden las migraciones de db/migrations/*.sql que aún no constan en
# la tabla schema_migrations. Cada archivo se confirma junto con su registro.
#
# Uso:
#   MODULINKR_DB_NAME=modulinkr ./apply_migrations.sh
#   ./apply_migrations.sh --db modulinkr
#
# Conexión: por defecto usa `psql`. Para correr como superusuario del sistema
# (instalación en la VM) exportar MODULINKR_PSQL, p. ej.:
#   MODULINKR_PSQL="sudo -u postgres psql" ./apply_migrations.sh --db modulinkr
set -euo pipefail

DB=""
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIG_DIR="$SCRIPT_DIR/migrations"

while [ $# -gt 0 ]; do
    case "$1" in
        --db)  DB="$2"; shift 2 ;;
        --dir) MIG_DIR="$2"; shift 2 ;;
        *) echo "[ERROR] Argumento no reconocido: $1" >&2; exit 2 ;;
    esac
done

DB="${DB:-${MODULINKR_DB_NAME:-modulinkr}}"
PSQL_BASE="${MODULINKR_PSQL:-psql}"

# psql_run: ejecuta SQL en $DB, parando ante el primer error.
psql_run() { $PSQL_BASE -v ON_ERROR_STOP=1 -X -q -d "$DB" "$@"; }

# Tabla de control. IF NOT EXISTS, así el runner es idempotente desde cero.
psql_run <<'SQL'
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    filename    text        PRIMARY KEY,
    checksum    text        NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT now()
);
SQL

shopt -s nullglob
applied_count=0
migrations=("$MIG_DIR"/*.sql)
if [ "${#migrations[@]}" -eq 0 ]; then
    printf 'ERROR: migration_files_missing directory=%s\n' "$MIG_DIR" >&2
    exit 1
fi
for migration_path in "${migrations[@]}"; do
    migration_name="$(basename "$migration_path")"
    if [[ ! "$migration_name" =~ ^[0-9]{3}_[a-z0-9_]+\.sql$ ]]; then
        printf 'ERROR: migration_filename_invalid file=%s\n' "$migration_name" >&2
        exit 1
    fi
    migration_checksum="$(sha256sum "$migration_path" | awk '{print $1}')"

    applied_checksum="$(psql_run -t -A -c \
        "SELECT checksum FROM public.schema_migrations WHERE filename = '$migration_name'")"
    applied_checksum="$(printf '%s' "$applied_checksum" | tr -d '[:space:]')"

    if [ -n "$applied_checksum" ]; then
        if [ "$applied_checksum" != "$migration_checksum" ]; then
            printf 'ERROR: migration_checksum_mismatch file=%s\n' "$migration_name" >&2
            exit 1
        fi
        continue
    fi

    # Se valida el bloque completo antes de enviarlo. Si falla el registro o
    # se interrumpe psql antes del COMMIT, se revierte también el cambio de esquema.
    if ! transaction="$(awk '
        /^BEGIN;[[:space:]]*$/ { starts++ }
        /^COMMIT;[[:space:]]*$/ { commits++; next }
        commits && NF { exit 1 }
        { print }
        END { if (starts != 1 || commits != 1) exit 1 }
    ' "$migration_path")"; then
        printf 'ERROR: migration_transaction_invalid file=%s\n' "$migration_name" >&2
        exit 1
    fi
    echo "[INFO] Aplicando $migration_name..."
    psql_run <<SQL
$transaction
INSERT INTO public.schema_migrations (filename, checksum) VALUES ('$migration_name', '$migration_checksum');
COMMIT;
SQL
    applied_count=$((applied_count + 1))
done

# Las instalaciones existentes conservan permisos de ingesta sin poder modificar
# el registro de migraciones ni la lista de lectores de los despliegues.
psql_run <<'SQL'
DO $permissions$
DECLARE consumer name;
BEGIN
    FOR consumer IN SELECT rolname FROM pg_roles WHERE rolname IN ('modulinkr', 'modulinkr_consumer') LOOP
        EXECUTE format('REVOKE ALL ON public.schema_migrations FROM %I', consumer);
        IF to_regclass('public.deployment_readers') IS NOT NULL THEN
            EXECUTE format('REVOKE ALL ON public.deployment_readers FROM %I', consumer);
        END IF;
    END LOOP;
END $permissions$;
SQL

# Las vistas de lectura existentes se actualizan sin regenerar las credenciales.
# En el primer arranque el instalador prepara los roles después de las migraciones.
policy="$SCRIPT_DIR/../api/query_access.sql"
if [ -f "$policy" ] && [ "$(psql_run -t -A -c "SELECT to_regclass('modulinkr_queries.clients') IS NOT NULL")" = t ]; then
    psql_run < "$policy"
fi

# La actualización de MCP conserva el emisor, las concesiones y el estado del servicio.
mcp="$SCRIPT_DIR/../api/mcp_access.sql"
if [ -f "$mcp" ] && [ "$(psql_run -t -A -c "SELECT to_regclass('modulinkr_mcp.service') IS NOT NULL")" = t ]; then
    {
        cat <<'SQL'
BEGIN;
DO $binding$
BEGIN
    PERFORM set_config('modulinkr.mcp_deployment', deployment, true),
            set_config('modulinkr.mcp_issuer', issuer, true),
            set_config('modulinkr.mcp_resource', resource, true)
      FROM modulinkr_mcp.service WHERE singleton;
END $binding$;
SQL
        cat "$mcp"
        printf '\nCOMMIT;\n'
    } | psql_run
fi

if [ "$applied_count" -eq 0 ]; then
    echo "[ OK ] No hay migraciones pendientes. La base de datos está actualizada."
else
    echo "[ OK ] Migraciones aplicadas: $applied_count"
fi
