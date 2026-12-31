#!/usr/bin/env bash
# Construye los artefactos de cada destino en el ejecutor de Actions.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
mode="$1"
destination="$2"
shift 2
mkdir -p "$destination"
components=" $* "
if [[ "$components" == *' gateway '* ]]; then
    bash "$root/gateway/pi-web/get_vendor.sh"
    npm --prefix "$root/gateway/pi-web/frontend" ci
    npm --prefix "$root/gateway/pi-web/frontend" test
    npm --prefix "$root/gateway/pi-web/frontend" run build
fi
if [[ "$components" == *' nodes '* || "$components" == *' radio '* ]]; then
    pio="$HOME/.platformio/penv/bin"
    python -m venv "$HOME/.platformio/penv"
    "$pio/python" -m pip install 'platformio==6.1.19' pyserial
    if [[ "$components" == *' nodes '* ]]; then
        "$pio/pio" pkg install --project-dir "$root/nodo" --environment atom-lite
        # La versión 1.0.0 de M5-LoRaWAN-RAK tiene una inclusión con mayúsculas incorrectas.
        python - "$root/nodo/.pio/libdeps/atom-lite/M5-LoRaWAN-RAK/src/rak3172_rf.hpp" <<'PY'
from pathlib import Path
import sys

source = Path(sys.argv[1])
original = source.read_bytes()
corrected = original.replace(b'"rak3172_common.hPP"', b'"rak3172_common.hpp"')
if corrected != original:
    source.write_bytes(corrected)
PY
        "$pio/pio" run --project-dir "$root/nodo" --environment atom-lite
        if [ "$mode" = candidate ]; then
            install -m 0644 "$root/nodo/.pio/build/atom-lite/firmware.bin" "$destination/atom-lite-candidate.bin"
        else
            mkdir "$destination/atom-build"
            for name in firmware.bin partitions.bin bootloader.bin; do
                install -m 0644 "$root/nodo/.pio/build/atom-lite/$name" "$destination/atom-build/$name"
            done
            boot="$(find "$HOME/.platformio/packages" -path '*arduinoespressif32*' -name boot_app0.bin -print -quit)"
            install -m 0644 "$boot" "$destination/atom-build/boot_app0.bin"
        fi
    fi
    if [[ "$components" == *' radio '* ]]; then
        "$pio/pio" run --project-dir "$root/gateway/lora-radio" --environment lora_radio_v3
        python "$root/tools/radio_package.py" prepare \
            "$root/gateway/lora-radio/.pio/build/lora_radio_v3/firmware.bin"
    fi
fi
for component in "$@"; do
    if [ "$component" != nodes ]; then
        python "$root/tools/release_packages.py" package "$destination" "$component"
    fi
done
