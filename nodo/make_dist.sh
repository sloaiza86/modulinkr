#!/usr/bin/env bash
# Se parte de la compilación de PlatformIO en VS Code. El paquete completo
# incluye la misma aplicación firmada para la red y para el USB. El visor
# verifica ambas imágenes y omite la partición NVS al escribir por Web Serial.
# La opción --usb-only prepara una imagen de recuperación sin firmar.
#
# Un ESP32 clásico virgen necesita cuatro imágenes en sus offsets; merge_bin
# las funde en un archivo que se escribe entero desde 0x0 (rellena de 0xFF
# el hueco 0x0-0xFFF). Offsets del ESP32 clásico (distintos del S3 del
# módulo de radio LoRa, cuyo bootloader va en 0x0):
#   0x1000  bootloader.bin
#   0x8000  partitions.bin
#   0xE000  boot_app0.bin   (del framework Arduino, no del build)
#   0x10000 firmware.bin
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_NAME="atom-lite"
BUILD="$DIR/.pio/build/$ENV_NAME"
OUT="$DIR/../gateway/pi-service/nodo.bin"
USB_ONLY=0
case "${1:-}" in
    '') ;;
    --usb-only) USB_ONLY=1 ;;
    *) printf '%s\n' 'usage: make_dist.sh [--usb-only]' >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then exit 2; fi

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

# El esptool de PlatformIO ejecutado con su Python propio (penv, que ya trae
# pyserial); el python3 del sistema en macOS es el de Xcode y no lo tiene.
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

VER="$(python3 "$DIR/../gateway/pi-web/firmwaremeta.py" "$BUILD/firmware.bin" "$DIR/src/main.cpp" "$OUT")"
APP_IMAGE="$BUILD/firmware.bin"
if [ "$USB_ONLY" -eq 0 ]; then
    ESPSECURE_PY="${ESPTOOL_PY%/*}/espsecure.py"
    if [ ! -f "$ESPSECURE_PY" ] || [ ! -x "$PIO_PYTHON" ]; then
        printf '%s\n' 'firmware_release_espsecure_unavailable' >&2
        exit 1
    fi
    SIGNED_WORK="$(mktemp -d "${TMPDIR:-/tmp}/modulinkr-release.XXXXXXXX")"
    trap 'rm -f "$SIGNED_WORK/nodo-app.bin"; rmdir "$SIGNED_WORK"' EXIT
    APP_IMAGE="$SIGNED_WORK/nodo-app.bin"
    python3 "$DIR/tools/firmware_release.py" "$ESPSECURE_PY" "$PIO_PYTHON" "$BUILD/firmware.bin" "$APP_IMAGE"
fi

"${ESPTOOL[@]}" --chip esp32 merge_bin -o "$OUT" \
    0x1000  "$BUILD/bootloader.bin" \
    0x8000  "$BUILD/partitions.bin" \
    0xE000  "$BOOT_APP0" \
    0x10000 "$APP_IMAGE"

# La identidad se obtiene del binario compilado, no del código fuente.
printf '%s' "$VER" > "$OUT.version"

echo
echo "[ OK ] Archivo generado: $OUT"
ls -lh "$OUT" | awk '{print "  tamaño:", $5}'
(shasum -a 256 "$OUT" 2>/dev/null || sha256sum "$OUT") | awk '{print "  sha256:", $1}'
[ -n "$VER" ] && echo "  versión: $VER (en $OUT.version)"
if [ "$USB_ONLY" -eq 1 ]; then exit 0; fi

# Segunda salida: la aplicación sola, para la actualización en caliente.
#
# La imagen USB incluye el gestor de arranque y la tabla de particiones.
# Por radio se entrega solo la aplicación para la partición inactiva.
#
# El sha256 cubre la imagen y su bloque de firma. El nodo valida por separado
# la firma con la clave pública compilada en su aplicación.
APP_OUT="$DIR/../gateway/pi-service/nodo-app.bin"
cp "$APP_IMAGE" "$APP_OUT"
APP_SHA="$( (shasum -a 256 "$APP_OUT" 2>/dev/null || sha256sum "$APP_OUT") \
            | awk '{print $1}')"
printf '%s' "$APP_SHA" > "$APP_OUT.sha256"
[ -n "$VER" ] && printf '%s' "$VER" > "$APP_OUT.version"

APP_BYTES="$(wc -c < "$APP_OUT" | tr -d ' ')"
echo
echo "[ OK ] Archivo generado: $APP_OUT"
echo "  tamaño: $APP_BYTES B ($((APP_BYTES / 1024)) kB, $((APP_BYTES * 100 / 1310720))% de app1)"
echo "  sha256: $APP_SHA"
echo "  fragmentos por radio: $(( (APP_BYTES + 211) / 212 ))"
