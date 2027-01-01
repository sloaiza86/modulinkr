#!/bin/bash
# Se publica el mismo instalador hasta que se generen paquetes nuevos de Linux.
set -euo pipefail

output="$RUNNER_TEMP/linux-installer"
mkdir "$output"
if [[ "$INSTALLERS" == true ]]; then
    version=$(cat VERSION)
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$RELEASE_TAG" == "v$version" ]]
    sed "s/^version=@VERSION@$/version=$version/" deploy/gateway/bootstrap.sh > "$output/install.sh"
    grep -Fxq "version=$version" "$output/install.sh"
else
    key="$PWD/gateway/service/update-catalog.pub"
    cd "$output"
    gh release download --repo "$GITHUB_REPOSITORY" -p install.sh -p SHA256SUMS -p SHA256SUMS.sig
    openssl pkeyutl -verify -rawin -pubin -inkey "$key" -in SHA256SUMS -sigfile SHA256SUMS.sig
    grep -E '^[0-9a-f]{64}  install\.sh$' SHA256SUMS | sha256sum --strict -c -
fi
bash -n "$output/install.sh"
