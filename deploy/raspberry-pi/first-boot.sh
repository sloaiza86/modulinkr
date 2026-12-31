#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
image=/usr/local/lib/modulinkr-image
marker=/var/lib/modulinkr-image/initialized
stage=/run/modulinkr-first-boot-stage
failure=/run/modulinkr-first-boot-failure
if [ "${1:-}" = --report-failure ]; then
    [ "${SERVICE_RESULT:-success}" != success ] || exit 0
    current=$(cat "$stage" 2>/dev/null || true)
    case "$current" in
        prepare|install|web|communications) ;;
        *) current=prepare ;;
    esac
    message="event=gateway.first_boot_failed stage=$current result=$SERVICE_RESULT unit=modulinkr-first-boot.service"
    pending=$(mktemp /run/modulinkr-first-boot-failure.XXXXXX)
    printf '%s\n' "$current" > "$pending"
    chmod 0644 "$pending"
    mv -f "$pending" "$failure"
    printf '%s\n' "$message" >&2
    if [ -c /dev/tty1 ]; then
        printf '\n%s\n' "$message" > /dev/tty1 || true
    fi
    exit 0
fi
export MODULINKR_IMAGE_WHEELHOUSE="$image/wheels"
export MODULINKR_BACNET_WHEELHOUSE="$MODULINKR_IMAGE_WHEELHOUSE"
rm -f "$failure"
printf '%s\n' prepare > "$stage"
install -d -m 0700 "$(dirname "$marker")"
[ ! -e "$marker" ] || exit 0

printf '%s\n' install > "$stage"
/bin/bash "$image/gateway/pi-service/installer/install.sh" --first-boot --yes
printf '%s\n' web > "$stage"
systemctl is-active --quiet modulinkr-web.service
printf '%s\n' communications > "$stage"
systemctl is-active --quiet modulinkr-gateway.service
install -m 0600 /dev/null "$marker"
rm -f "$stage"
