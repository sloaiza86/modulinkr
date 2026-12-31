#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "${1:-}" == recover ]]; then
    [[ "${2:-}/${3:-}" == compose/server ]] || exit 2
    shift 3
    exec /usr/local/libexec/modulinkr-compose-updates/server/venv/bin/python -IB "$root/deploy/server/recover_update.py" "$@"
fi
if [[ "${1:-}" == refresh || "${1:-}" == restore ]]; then
    case "${2:-}/${3:-}" in
        native/gateway) python=/opt/modulinkr/pi-web/.venv/bin/python ;;
        native/server) python=/opt/modulinkr/api/.venv/bin/python ;;
        compose/gateway|compose/server) python="/usr/local/libexec/modulinkr-compose-updates/$3/venv/bin/python" ;;
        *) exit 2 ;;
    esac
    exec "$python" -IB "$root/tools/install_update_runtime.py" "$@"
fi
exec bash "$root/gateway/pi-service/install_package_updates.sh" "$@"
