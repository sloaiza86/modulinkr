"""Contenido de la actualización del Servidor y alta de sus servicios."""

import json
import re

from update_catalog import UpdateError

REGISTRATION_FILES = frozenset('keycloak/' + name for name in (
    '__init__.py', 'activate.py', 'artifacts.py', 'https.py', 'installation.py', 'management.py',
    'mcp_client.py', 'mcp_registration.py', 'realm.py', 'release.json', 'security_events.py',
))
MQTT_UNIT = 'modulinkr-external-mqtt.service'
MCP_UNIT = 'modulinkr-external-mcp.service'
REGISTRATION_UNIT = 'modulinkr-mcp-registration.service'
QUERY_UNIT = 'modulinkr-query-access.service'
SERVER_OPTIONAL_UNITS = (MQTT_UNIT, QUERY_UNIT, 'modulinkr-monitor.service', MCP_UNIT, REGISTRATION_UNIT)
SERVER_OPTIONAL_PACKAGES = {'systemd/' + unit for unit in SERVER_OPTIONAL_UNITS}
COMPOSE_SERVICES = ('entry', 'database', 'authority', 'identity', 'proxy', 'broker', 'api',
                    'alarms', 'consumer', 'monitor', 'external-mqtt', 'external-mcp', 'mcp-registration',
                    'query-access', 'maintenance', 'tls-renewal', 'update-distribution')
ADDED_SERVICES = ('tls-renewal', 'monitor', 'external-mqtt', 'external-mcp', 'mcp-registration', 'query-access')


def permitted(name):
    from update_install import (SERVER_BACKUP_CAPTURE, SERVER_CORE_PACKAGES, SERVER_TLS_HELPERS,
                                SERVER_TLS_PACKAGE)

    return bool(name == 'container_runtime.py' or re.fullmatch(r'(?:consumer|api)/[A-Za-z0-9_]+\.py', name)
                or name in {'api/user-profile-labels.es.json', 'update_catalog.py', 'node_locations.py',
                            'db/apply_migrations.sh', 'server-backup/backup_restore.py', SERVER_BACKUP_CAPTURE}
                or name in SERVER_TLS_HELPERS or name == SERVER_TLS_PACKAGE
                or name in SERVER_OPTIONAL_PACKAGES or name in SERVER_CORE_PACKAGES or name in REGISTRATION_FILES
                or name in {'api/query_access.sql', 'api/mcp_access.sql'}
                or re.fullmatch(r'db/migrations/[0-9]{3}_[a-z0-9_]+\.sql', name))


def registration_plan(staging, files, installed, host_files):
    from update_install import IDENTITY_PROXY, external_command, host_target, service_database, systemctl

    if 'systemd/' + REGISTRATION_UNIT not in files:
        return ()
    if not REGISTRATION_FILES | {'api/mcp_connect.py', 'api/mcp_registration.py', 'api/mcp_install.py',
                                 'api/viewer_address.py', 'api/native_external.py', 'systemd/' + MCP_UNIT} <= files:
        raise UpdateError('update_archive_incomplete')
    if MCP_UNIT in installed:
        # Solo se amplía el sitio gestionado. Se conserva el emisor del servicio ya instalado.
        binding = service_database('postgres', 'SELECT deployment, issuer FROM modulinkr_mcp.service')
        match = re.fullmatch(r'([a-z0-9]+)\|https://([a-z0-9.-]+)/realms/modulinkr', binding)
        if not match:
            raise UpdateError('update_external_mcp_unprepared')
        plan = json.loads(external_command(staging, 'plan', MCP_UNIT, match.groups()))
        if host_target('server', IDENTITY_PROXY).read_text() != plan['proxy']:
            host_files[IDENTITY_PROXY] = (plan['proxy'].encode(), 0o644)
    if REGISTRATION_UNIT in installed:
        return ()
    if systemctl('show', REGISTRATION_UNIT, '--property=LoadState', '--value') != 'not-found':
        raise UpdateError('update_external_unit_conflict')
    return (REGISTRATION_UNIT,)
