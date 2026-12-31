#!/usr/bin/env bash
# Incorpora recursos cloud y observaciones de nodos con una migración aditiva.
set -euo pipefail
test "$(id -u)" -eq 0
ml_source="$(cd "$(dirname "$0")" && pwd)"
ml_target="$(systemctl show modulinkr-consumer.service --property=WorkingDirectory --value)"
ml_user="$(systemctl show modulinkr-consumer.service --property=User --value)"
/usr/bin/python3 -I "$ml_source/lib/consumer_runtime.py" "$ml_source" "$ml_target" --check
test -f "$ml_target/consumer_service.py"
test -f /etc/modulinkr/consumer.env
test -n "$ml_user"
set -a
. /etc/modulinkr/consumer.env
set +a
ml_backup="$(mktemp -d /var/tmp/modulinkr-resources.XXXXXXXX)"
ml_files=(gateway_metrics_ingest.py resource_observations.py monitor_service.py server_health.py durable_queue.py host_resources.py)
for ml_file in "${ml_files[@]}"; do
    if [ -f "$ml_target/$ml_file" ]; then cp -p "$ml_target/$ml_file" "$ml_backup/$ml_file"; fi
done
ml_shared="$ml_source/host_resources.py"
if [ ! -f "$ml_shared" ]; then ml_shared="$ml_source/../gateway/pi-web/host_resources.py"; fi
python3 - "$ml_source" "$ml_shared" <<'PY'
import ast,sys
from pathlib import Path
root=Path(sys.argv[1])
for p in [root/'consumer'/n for n in ('gateway_metrics_ingest.py','resource_observations.py','monitor_service.py','server_health.py','durable_queue.py')]+[Path(sys.argv[2])]:
    ast.parse(p.read_text()); print('Sintaxis:',p.name)
PY
sudo -u postgres pg_dump -Fc "$MODULINKR_DB_NAME" > "$ml_backup/database.dump"
chmod 600 "$ml_backup/database.dump"
mkdir "$ml_backup/migrations"
cp "$ml_source/db/migrations/008_resource_observations.sql" "$ml_backup/migrations/"
MODULINKR_PSQL='sudo -u postgres psql' bash "$ml_source/db/apply_migrations.sh" --db "$MODULINKR_DB_NAME" --dir "$ml_backup/migrations"
sudo -u postgres psql -X -v ON_ERROR_STOP=1 -d "$MODULINKR_DB_NAME" --set=app_role="$MODULINKR_DB_USER" <<'SQL'
GRANT SELECT, INSERT ON public.cloud_resources TO :"app_role";
GRANT EXECUTE ON FUNCTION public.ensure_modulinkr_deployment(text) TO :"app_role";
SELECT set_config('modulinkr.resource_role', :'app_role', false);
DO $$ DECLARE scope name; target name; BEGIN
    FOR scope IN SELECT nspname FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$' LOOP
        FOREACH target IN ARRAY ARRAY['gateway_resources','node_availability_observations'] LOOP
            EXECUTE format('GRANT SELECT,INSERT ON %I.%I TO %I',scope,target,current_setting('modulinkr.resource_role'));
        END LOOP;
    END LOOP;
END $$;
SQL
ml_ok=0
restore_resources() {
    ml_exit=$?
    trap - EXIT
    if [ "$ml_ok" -eq 0 ]; then
        systemctl stop modulinkr-consumer.service modulinkr-monitor.service || true
        for ml_file in "${ml_files[@]}"; do
            if [ -f "$ml_backup/$ml_file" ]; then cp -p "$ml_backup/$ml_file" "$ml_target/$ml_file"; else rm -f "$ml_target/$ml_file"; fi
        done
        systemctl start modulinkr-consumer.service modulinkr-monitor.service || true
    fi
    exit "$ml_exit"
}
trap restore_resources EXIT
systemctl stop modulinkr-consumer.service modulinkr-monitor.service
for ml_file in gateway_metrics_ingest.py resource_observations.py monitor_service.py server_health.py durable_queue.py; do
    install -v -m 0644 -o root -g root "$ml_source/consumer/$ml_file" "$ml_target/$ml_file"
done
install -v -m 0644 -o root -g root "$ml_shared" "$ml_target/host_resources.py"
systemctl start modulinkr-consumer.service modulinkr-monitor.service
sleep 2
systemctl is-active modulinkr-consumer.service modulinkr-monitor.service
ml_ok=1
printf 'Respaldo: %s\n' "$ml_backup"
