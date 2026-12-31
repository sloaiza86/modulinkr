#!/usr/bin/env bash
# Prepara Keycloak como servicio nativo de Ubuntu, sin cambiar el acceso del visor.
set -euo pipefail
keycloak_source="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$keycloak_source"
export PYTHONDONTWRITEBYTECODE=1
case "${1:-}" in
  management)
    shift
    exec python3 -m keycloak.management "$@"
    ;;
  embedded)
    shift
    exec python3 -m keycloak.embedded.install "$@"
    ;;
  mcp-client)
    shift
    exec python3 -m keycloak.mcp_client "$@"
    ;;
  gateway-client)
    shift
    exec python3 -m keycloak.embedded.client "$@"
    ;;
  https)
    shift
    exec python3 -m keycloak.https "$@"
    ;;
  realm)
    shift
    exec python3 -m keycloak.realm "$@"
    ;;
  recover)
    shift
    exec python3 -m keycloak.recovery "$@"
    ;;
  *)
    exec python3 -m keycloak.installation "$@"
    ;;
esac
