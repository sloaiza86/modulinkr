#!/bin/sh
set -eu
umask 077

case "${1:-}" in
    web)
        export MODULINKR_AI_SESSION_DB=/var/lib/modulinkr-web/ai/sessions.sqlite3
        stage=configuration
        trap 'status=$?; if [ "$status" -ne 0 ]; then printf "event=gateway.container_boot_failed stage=%s exit=%s\n" "$stage" "$status" >&2; fi' EXIT
        if [ -z "${MODULINKR_SETUP_ORIGIN:-}" ]; then
            printf '%s\n' 'setup_origin_required' >&2
            exit 1
        fi
        if [ ! -e "$MODULINKR_IDENTITY_CONFIG" ]; then
            MODULINKR_SETUP_ORIGIN="$(PYTHONPATH=/opt/modulinkr/pi-service python -c \
                'import os; from setup_state import ipv4_https_origin; print(ipv4_https_origin(os.environ["MODULINKR_SETUP_ORIGIN"]))')"
            export MODULINKR_SETUP_ORIGIN
        fi
        install -d -m 0700 "$MODULINKR_SETUP_DIRECTORY" /etc/modulinkr/api-client /etc/modulinkr/mqtt-client
        stage=certificate
        if [ ! -e "$MODULINKR_WEB_CERT" ] && [ ! -e "$MODULINKR_WEB_KEY" ]; then
            set -- bootstrap-local
            management="$(PYTHONPATH=/opt/modulinkr/pi-service python -c \
                'from setup_state import management_addresses; print(*management_addresses())')"
            for ip in $management; do
                set -- "$@" --san "$ip"
            done
            env -u MODULINKR_IDENTITY_CONFIG -u MODULINKR_WEB_CERT -u MODULINKR_WEB_KEY \
                python /opt/modulinkr/pi-web/viewer_identity.py \
                --directory /var/lib/modulinkr-web/tls --origin "$MODULINKR_SETUP_ORIGIN" "$@"
        fi
        test -r "$MODULINKR_WEB_CERT"
        test -r "$MODULINKR_WEB_KEY"
        stage=setup_code
        if [ ! -e "$MODULINKR_IDENTITY_CONFIG" ]; then
            python - <<'PYTHON'
import sys
sys.path.insert(0, '/opt/modulinkr/pi-service')
from setup_state import SetupError, configured
current = configured()
if current is None:
    raise SystemExit('setup_environment_invalid')
try:
    current[0].issue()
except SetupError as error:
    if str(error) not in {'setup_session_active', 'setup_closed'}:
        raise
PYTHON
        fi
        stage=web
        cd /opt/modulinkr/pi-web
        exec python -m container_viewer
        ;;
    communications)
        exec python /opt/modulinkr/pi-service/gateway_service.py
        ;;
    bacnet)
        export PYTHONPATH=/opt/modulinkr/pi-web
        exec python /opt/modulinkr/pi-service/bacnet_service.py
        ;;
    code)
        shift
        exec python /opt/modulinkr/pi-service/setup_state.py "$@"
        ;;
    *)
        printf '%s\n' 'gateway_entrypoint_invalid' >&2
        exit 2
        ;;
esac
