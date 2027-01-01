#!/usr/bin/env bash
# get_vendor.sh
# Descarga los assets de terceros a static/vendor/. Se ejecuta con Internet
# durante la instalación o antes del despliegue. El visor funciona después
# sin conexión y el repositorio no versiona copias de dependencias externas.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/static/vendor"
mkdir -p "$DIR"
temporary="$(mktemp -d "$DIR/.vendor.XXXXXXXX")"
trap 'rm -rf -- "$temporary"' EXIT

download_asset() {
    local url="$1" name="$2" expected="$3"
    curl --proto '=https' --proto-redir '=https' -fsSL -o "$temporary/$name" "$url"
    (
        cd "$temporary"
        if command -v sha256sum >/dev/null; then
            printf '%s  %s\n' "$expected" "$name" | sha256sum -c -
        else
            printf '%s  %s\n' "$expected" "$name" | shasum -a 256 -c -
        fi
    )
    chmod 0644 "$temporary/$name"
    mv -f "$temporary/$name" "$DIR/$name"
}

# vis-network para la maqueta de topología.
if [ "${1:-}" != "--runtime-only" ]; then
    VIS_VERSION="9.1.9"
    download_asset "https://unpkg.com/vis-network@$VIS_VERSION/standalone/umd/vis-network.min.js" \
        vis-network.min.js f53f833ddb9bf97efe856bb0637d4fe88f39e39999c7e94a4b8afc8de8a1a2e5
fi

# esptool-js (flasheo del nodo por Web Serial desde el navegador, camino A).
# Bundle ESM autocontenido en un solo archivo: se sirve local y funciona sin
# Internet. Versión fijada. Escribe solo el firmware (eraseAll:false), así
# conserva el config.json del nodo.
ESPTOOL_VERSION="0.4.5"
download_asset "https://unpkg.com/esptool-js@$ESPTOOL_VERSION/bundle.js" \
    esptool-bundle.js ac4fab0d5613f4ee784f62b666c03d3d94572d5aa9f8c52ac6fb704208a2c911

echo "[ OK ] Recursos descargados en $DIR:"
ls -lh "$DIR"
