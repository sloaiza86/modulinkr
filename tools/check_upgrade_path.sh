#!/usr/bin/env bash
# El árbol publicado solo aporta las fuentes de la instalación de partida.
set -euo pipefail
tag=${1:?missing_previous_release}
[[ "$tag" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
if ! git rev-parse --verify --quiet "refs/tags/$tag^{commit}" >/dev/null; then
    git fetch --no-tags --depth=1 origin "refs/tags/$tag:refs/tags/$tag"
fi
previous=$(mktemp -d)
trap 'rm -rf -- "$previous"' EXIT
git archive "refs/tags/$tag" VERSION ':(glob)gateway/service/*.py' gateway/service/set_lora_port.sh \
    ':(glob)gateway/web/*.py' ':(glob)server/api/*.py' server/api/systemd/ | tar -xf - -C "$previous"
test "$(cat "$previous/VERSION")" = "${tag#v}"
export MODULINKR_PREVIOUS_SOURCE="$previous"
export PYTHONPATH="$PWD/tools/tests:$PWD:$PWD/server:$PWD/server/consumer:$PWD/gateway/service:$PWD/gateway/web"
python -B -m unittest -v test_upgrade_path
