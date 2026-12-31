#!/bin/bash -p
# set_net.sh
# Reescribe las claves LoRa de red de gateway.env con los pares KEY=VALUE
# que llegan por stdin (una por linea; solo se aceptan claves de la lista
# blanca) y reinicia el servicio del gateway. Lo invoca la pagina "Configurar
# red LoRa" del visor via la regla sudo acotada del instalador, o el operador
# por SSH. Al reiniciar, el servicio reempuja los parametros de radio al
# módulo de radio LoRa (comando serie RADIO), asi que un cambio de network_id, frecuencia,
# SF o BW se aplica en caliente sin reflashear.
#
# Solo se tocan las claves recibidas: las ausentes quedan como estaban (una
# clave omitida conserva su valor, util para cambiar el SF sin reescribir la
# clave de red).
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

test "$(id -u)" -eq 0 || { printf 'ERROR: root_required\n' >&2; exit 1; }
test "$#" -eq 0 || { printf 'ERROR: network_arguments_invalid\n' >&2; exit 1; }
exec /usr/bin/python3 -I -c '
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

target = Path("/etc/modulinkr/gateway.env")
if target.is_symlink() or not target.is_file():
    raise SystemExit("ERROR: gateway_environment_missing")

ranges = {
    "MODULINKR_LORA_FREQ_HZ": (100_000_000, 1_000_000_000),
    "MODULINKR_NETWORK_ID": (1, 254),
    "MODULINKR_SF": (7, 12),
    "MODULINKR_TX_POWER_DBM": (2, 22),
    "MODULINKR_MAX_TTL": (1, 15),
}
choices = {
    "MODULINKR_LORA_REGION": {"EU868", "US915", "CN470", "AS923"},
    "MODULINKR_LORA_BAND": {"HF", "LF"},
    "MODULINKR_BW_KHZ": {"125", "250", "500"},
    "MODULINKR_SEC_ENABLED": {"0", "1"},
}

def allowed(key, value):
    if key in ranges:
        low, high = ranges[key]
        return re.fullmatch(r"[0-9]{1,10}", value) is not None and low <= int(value) <= high
    if key in choices:
        return value in choices[key]
    return key == "MODULINKR_SEC_KEY" and re.fullmatch(r"(?:[a-fA-F0-9]{32})?", value) is not None

raw = sys.stdin.buffer.read(1025)
if len(raw) > 1024 or not raw.endswith(b"\n"):
    raise SystemExit("ERROR: network_configuration_invalid")
try:
    lines = raw.decode("ascii").split("\n")
except UnicodeDecodeError:
    raise SystemExit("ERROR: network_configuration_invalid")
updates = {}
for line in filter(None, lines):
    key, separator, value = line.partition("=")
    if not separator or key in updates or not allowed(key, value):
        raise SystemExit("ERROR: network_configuration_invalid")
    updates[key] = value
if not updates:
    raise SystemExit("ERROR: network_configuration_invalid")
if ("MODULINKR_LORA_BAND" in updates) != ("MODULINKR_TX_POWER_DBM" in updates):
    raise SystemExit("ERROR: network_configuration_invalid")

lines = [line for line in target.read_text().splitlines() if line.partition("=")[0] not in updates]
descriptor, temporary = tempfile.mkstemp(prefix=".network-", dir=target.parent)
try:
    with os.fdopen(descriptor, "w") as output:
        output.write("\n".join(lines + [key + "=" + value for key, value in updates.items()]) + "\n")
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, target)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
result = subprocess.run(["/usr/bin/systemctl", "restart", "modulinkr-gateway"], capture_output=True)
if result.returncode:
    raise SystemExit("ERROR: gateway_restart_failed_after_network_save")
print("Network configuration updated")
'
