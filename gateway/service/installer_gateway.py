"""Contenido de la actualización del Gateway y servicios de su proyecto Compose."""

from pathlib import PurePosixPath
import re

COMPOSE_SERVICES = ('gateway', 'communications', 'bacnet')
ADDED_SERVICES = ('bacnet',)


def permitted(name):
    path = PurePosixPath(name)
    return bool(re.fullmatch(r'(?:service|web)/[A-Za-z0-9_]+\.py', name)
                or name == 'service/rak_policy.json'
                or name == 'compose/compose.ai-origin.yml'
                or name == 'compose/container-entrypoint.sh'
                or name == 'web/firmware-attempts.es.json'
                or name.startswith('web/frontend/dist/') and path.name != 'bench-bar.js'
                or name == 'web/static/rak-onboarding.js'
                or re.fullmatch(r'web/static/locales/[A-Za-z0-9_.-]+\.json', name))
