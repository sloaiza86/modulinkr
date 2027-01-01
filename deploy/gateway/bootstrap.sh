#!/bin/bash
# Instalación nueva desde el dominio oficial. APT se ejecuta tras verificar el paquete.
set -euo pipefail

fail() { printf '%s\n' "$1" >&2; exit 1; }

[[ -r /etc/os-release ]] || fail "Se requiere Debian o Ubuntu de 64 bits."
. /etc/os-release
arch=$(dpkg --print-architecture)
case "${ID:-}:$arch:$(uname -m)" in
    debian:amd64:x86_64|ubuntu:amd64:x86_64|debian:arm64:aarch64|ubuntu:arm64:aarch64) ;;
    *) fail "Se requiere Debian o Ubuntu de 64 bits para amd64 o arm64." ;;
esac
[[ -d /run/systemd/system ]] || fail "Se requiere un sistema arrancado con systemd."
if [[ -r /proc/device-tree/model ]] && grep -aq 'Raspberry Pi' /proc/device-tree/model; then
    fail "Para Raspberry Pi se utiliza la imagen del Gateway."
fi
for path in /opt/modulinkr /var/lib/modulinkr-{data,web} /etc/modulinkr /var/lib/modulinkr-native.pending /usr/lib/modulinkr-gateway/install.sh; do
    [[ ! -e "$path" && ! -L "$path" ]] || fail "Ya existe $path. Se conserva la instalación."
done
for tool in curl openssl sha256sum sudo apt-get; do
    command -v "$tool" >/dev/null || fail "Falta $tool."
done

releases=https://github.com/sloaiza86/modulinkr/releases
tag=$(curl -q -fsSIL --proto '=https' --proto-redir '=https' -o /dev/null -w '%{url_effective}' "$releases/latest")
version=${tag#"$releases/tag/v"}
[[ "$tag" == "$releases/tag/v$version" && "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
    fail "No se pudo identificar la última versión estable."
file="modulinkr-gateway_${version}_$arch.deb"
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
cat > update-catalog.pub <<'KEY'
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAyyKeLC52tpDYGX7DoyBewMe5v+M7HBspCc3gZaGML9E=
-----END PUBLIC KEY-----
KEY

download() {
    curl -q -fL --proto '=https' --proto-redir '=https' --progress-bar -o "$1" "$releases/download/v$version/$1"
}
download SHA256SUMS
download SHA256SUMS.sig
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub -in SHA256SUMS -sigfile SHA256SUMS.sig ||
    fail "La firma de la lista de sumas no es válida."
digest=$(awk -v file="$file" '$2 == file { print $1 }' SHA256SUMS)
[[ "$digest" =~ ^[a-f0-9]{64}$ ]] || fail "No se pudo identificar el paquete en la lista firmada."
download "$file"
printf '%s  %s\n' "$digest" "$file" | sha256sum --strict -c -
sudo apt-get update
sudo apt-get install --no-install-recommends --no-remove "./$file"
sudo /usr/lib/modulinkr-gateway/install.sh
