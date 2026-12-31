#!/usr/bin/env bash
# Prepara una distribución verificada fuera del repositorio, sin activar servicios.
set -euo pipefail
keycloak_source="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$keycloak_source"
export PYTHONDONTWRITEBYTECODE=1
exec python3 -m keycloak.prepare "$@"
