#!/usr/bin/env bash
# Prepara la identidad MQTT sin cortar el ingreso existente; la activación es explícita.
set -euo pipefail
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
test "$#" -eq 0 || { test "$#" -eq 1 && test "$1" = --activate; } || exit 2
security_source="$(cd "$(dirname "$0")" && pwd)"
test -f /etc/modulinkr/api.env
test -f /var/lib/modulinkr-pki/initialized.json
test -x /opt/modulinkr/api/.venv/bin/python
(
    . /etc/modulinkr/consumer.env
    MODULINKR_PSQL='sudo -u postgres psql' bash "$security_source/db/apply_migrations.sh" \
        --db "${MODULINKR_DB_NAME:-modulinkr}"
)
/usr/bin/python3 -I "$security_source/lib/consumer_runtime.py" "$security_source" /opt/modulinkr/consumer
chmod o+x /etc/modulinkr
for security_file in "$security_source/api/"*.py; do
    install -v -m 0644 "$security_file" /opt/modulinkr/api/
done
for security_file in "$security_source/consumer/"*.py; do
    install -v -m 0644 "$security_file" /opt/modulinkr/consumer/
done
for security_file in node_locations.py modbus_command.py; do
    install -v -m 0644 "$security_source/../gateway/pi-service/$security_file" /opt/modulinkr/consumer/
done
cd /opt/modulinkr
/opt/modulinkr/api/.venv/bin/python -m api.mqtt_installation "$@"
for security_unit in "$security_source/api/systemd/modulinkr-mqtt-"*; do
    install -v -m 0644 "$security_unit" /etc/systemd/system/
done
systemctl daemon-reload
systemctl enable --now modulinkr-mqtt-policy.timer modulinkr-mqtt-consumer-identity.timer
systemctl start modulinkr-mqtt-policy.service
printf 'MQTT identity timers: enabled\n'
if [ "$#" -eq 1 ] && [ "$1" = --activate ]; then
    bash "$security_source/install_external_mqtt.sh"
fi
