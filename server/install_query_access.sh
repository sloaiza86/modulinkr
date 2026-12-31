#!/usr/bin/env bash
# El acceso externo utiliza una cuenta propia y conserva PostgreSQL en la interfaz local.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
source_dir="$(cd "$(dirname "$0")" && pwd)"
test -f /etc/modulinkr/api.env
. /etc/modulinkr/api.env
test -n "$MODULINKR_API_DB_NAME"
if ! id -u modulinkr-query >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin modulinkr-query
fi
test "$(id -nG modulinkr-query)" = modulinkr-query
test "$(getent passwd modulinkr-query | cut -d: -f7)" = /usr/sbin/nologin
install -d -m 0711 -o modulinkr-query -g modulinkr-query /var/lib/modulinkr-query
runtime=/opt/modulinkr/api
test -x "$runtime/.venv/bin/python"
for file in external_database.py query_access.py query_access.sql; do
    if ! cmp -s "$source_dir/api/$file" "$runtime/$file"; then
        install -v -m 0644 "$source_dir/api/$file" "$runtime/"
    fi
done
if ! "$runtime/.venv/bin/python" -B -c 'import asyncssh'; then
    printf 'Command: /opt/modulinkr/api/.venv/bin/pip install -r %s/api/requirements.txt\n' "$source_dir"
    "$runtime/.venv/bin/pip" install -r "$source_dir/api/requirements.txt"
fi
runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -h /var/run/postgresql -d "$MODULINKR_API_DB_NAME" < "$runtime/query_access.sql"
runuser -u modulinkr-query -- psql -X -v ON_ERROR_STOP=1 -h /var/run/postgresql -d "$MODULINKR_API_DB_NAME" -c 'SELECT current_user'
install -v -m 0644 "$source_dir/api/systemd/modulinkr-query-access.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable modulinkr-query-access.service
systemctl restart modulinkr-query-access.service
systemctl is-active --quiet modulinkr-query-access.service
