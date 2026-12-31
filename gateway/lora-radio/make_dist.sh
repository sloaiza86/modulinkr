#!/usr/bin/env bash
# make_dist.sh
# Empaqueta el firmware del módulo de radio LoRa (ESP32-S3) en un binario ÚNICO flasheable
# desde la dirección 0x0, para que el Pi pueda subirlo por USB con esptool
# La imagen se programa por el USB del Gateway mediante su API.
#
# Flujo: compilar primero en VS Code (PlatformIO) y ejecutar este script.
# Toma los artefactos de .pio/build/, los funde con el merge_bin del esptool
# que PlatformIO ya trae, y deja el resultado en pi-service/lora-radio.bin
# (así viaja al Pi con el mismo scp del servicio).
#
# Un ESP32-S3 virgen necesita cuatro imágenes en sus offsets; merge_bin las
# convierte en un archivo que se escribe entero desde 0x0:
#   0x0     bootloader.bin
#   0x8000  partitions.bin
#   0xE000  boot_app0.bin   (del framework Arduino, no del build)
#   0x10000 firmware.bin
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_NAME="lora_radio_v3"
BUILD="$DIR/.pio/build/$ENV_NAME"
PREVIOUS="$DIR/../pi-service/lora-radio.bin"
OUT="${1:-$PREVIOUS}"
[ "$#" -le 1 ] || { printf '%s\n' 'Usage: make_dist.sh [OUTPUT]' >&2; exit 2; }

for f in bootloader.bin partitions.bin firmware.bin; do
    if [ ! -f "$BUILD/$f" ]; then
        echo "[ERROR] Falta $BUILD/$f. Compila primero en VS Code con PlatformIO." >&2
        exit 1
    fi
done

BOOT_APP0="$(find "$HOME/.platformio/packages" -path "*arduinoespressif32*" \
             -name boot_app0.bin 2>/dev/null | head -1)"
if [ -z "$BOOT_APP0" ]; then
    echo "[ERROR] No se encontró boot_app0.bin en ~/.platformio/packages." >&2
    exit 1
fi

# El esptool de PlatformIO (tool-esptoolpy) ejecutado con el Python PROPIO
# de PlatformIO (penv, que ya trae pyserial); el python3 del sistema en
# macOS es el de Xcode y no lo tiene. Si no hay PlatformIO, el del PATH.
ESPTOOL_PY="$(find "$HOME/.platformio/packages/tool-esptoolpy" -maxdepth 1 \
              -name esptool.py 2>/dev/null | head -1)"
PIO_PYTHON="$HOME/.platformio/penv/bin/python3"
[ -x "$PIO_PYTHON" ] || PIO_PYTHON="$HOME/.platformio/penv/bin/python"
if [ -n "$ESPTOOL_PY" ] && [ -x "$PIO_PYTHON" ]; then
    ESPTOOL=("$PIO_PYTHON" "$ESPTOOL_PY")
elif command -v esptool.py >/dev/null 2>&1; then
    ESPTOOL=(esptool.py)
else
    echo "[ERROR] No se encontró esptool en PlatformIO ni en PATH." >&2
    exit 1
fi

VER="$(python3 "$DIR/../pi-web/firmwaremeta.py" "$BUILD/firmware.bin" "$DIR/src/main.cpp" "$PREVIOUS")"

TARGET="$OUT"
if [ "$OUT" = "$PREVIOUS" ] || [ "$OUT" -ef "$PREVIOUS" ]; then
    # La imagen vigente se conserva hasta comprobar la mezcla y sus fuentes.
    STAGE="$(mktemp -d "$DIR/../pi-service/.radio.XXXXXXXX")"
    trap 'rm -f "$STAGE/lora-radio.bin" "$STAGE/distribution.json"; rmdir "$STAGE"' EXIT
    TARGET="$STAGE/lora-radio.bin"
fi

"${ESPTOOL[@]}" --chip esp32s3 merge_bin -o "$TARGET" \
    0x0     "$BUILD/bootloader.bin" \
    0x8000  "$BUILD/partitions.bin" \
    0xE000  "$BOOT_APP0" \
    0x10000 "$BUILD/firmware.bin"

if [ "$TARGET" != "$OUT" ]; then
    python3 "$DIR/../../tools/radio_package.py" record "$BUILD/firmware.bin" "$TARGET"
fi

echo
echo "[ OK ] Archivo generado: $OUT"
echo "  versión: $VER"
ls -lh "$OUT" | awk '{print "  tamaño:", $5}'
(shasum -a 256 "$OUT" 2>/dev/null || sha256sum "$OUT") | awk '{print "  sha256:", $1}'
