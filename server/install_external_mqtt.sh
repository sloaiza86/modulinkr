#!/usr/bin/env bash
# Instala el supervisor sin abrir el listener hasta que se habilite en el despliegue.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
source_dir="$(cd "$(dirname "$0")" && pwd)"
test -f /etc/modulinkr/mqtt-mtls.enabled
test -f /etc/modulinkr/mqtt-endpoint.json
test -x /usr/sbin/mosquitto
test -f /opt/modulinkr/consumer/modbus_command.py
test -x /opt/modulinkr/api/.venv/bin/python
(
    . "$source_dir/lib/mosquitto.sh"
    broker_protect_signing_key /etc/mosquitto/certs/ca.key
)
if ! id -u modulinkr-external >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin --groups mosquitto modulinkr-external
fi
test "$(id -gn modulinkr-external)" = modulinkr-external
test "$(getent passwd modulinkr-external | cut -d: -f7)" = /usr/sbin/nologin
case "$(id -nG modulinkr-external)" in
    "modulinkr-external mosquitto"|"mosquitto modulinkr-external") ;;
    *) printf 'ERROR: external_mqtt_group_invalid\n' >&2; exit 1 ;;
esac
install -v -m 0644 "$source_dir/consumer/durable_queue.py" /opt/modulinkr/consumer/
for file in "$source_dir/api/external_mqtt"*.py; do
    install -v -m 0644 "$file" /opt/modulinkr/api/
done
cd /opt/modulinkr
if ! /opt/modulinkr/api/.venv/bin/python -B -c 'from api.external_mqtt_worker import Bridge; from paho.mqtt.client import CallbackAPIVersion'; then
    printf 'Command: /opt/modulinkr/api/.venv/bin/pip install -r /opt/modulinkr/api/requirements.txt\n'
    install -v -m 0644 "$source_dir/api/requirements.txt" /opt/modulinkr/api/
    /opt/modulinkr/api/.venv/bin/pip install -r /opt/modulinkr/api/requirements.txt
fi
/opt/modulinkr/api/.venv/bin/python -B - <<'PY'
from api.external_mqtt_service import prepare_native_policy
prepare_native_policy()
PY
install -v -m 0644 "$source_dir/api/systemd/modulinkr-external-mqtt.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable modulinkr-external-mqtt.service
systemctl restart modulinkr-external-mqtt.service
systemctl is-active --quiet modulinkr-external-mqtt.service
/opt/modulinkr/api/.venv/bin/python -B - <<'PY'
import time
from api.external_mqtt_service import HEALTH, health_ok
for _ in range(75):
    if health_ok(HEALTH, time.time()):
        break
    time.sleep(0.2)
else:
    raise SystemExit('ERROR: external_mqtt_not_ready')
PY
printf 'External MQTT supervisor: active\n'

