"""Asignación cerrada de operaciones del Gateway al catálogo autorizado."""
import re
from fastapi import HTTPException

READ_PREFIXES = ('/api/red','/api/topologia','/api/catalogos','/api/datos','/api/locations','/api/viewer-address',
                 '/api/debug','/api/logs','/api/sistema','/api/comandos','/api/mantenimiento',
                 '/api/identidad','/api/firmware/campaigns','/api/firmware/attempts','/api/modbus/raw','/api/updates')
CONFIG_PREFIXES = ('/api/server-address','/api/cloud','/api/mqtt','/api/conexiones/red','/api/conexiones/proxy','/api/wifi','/api/radio','/api/ajustes')
READ_NODE_CONFIGURATION = ('readings.view', 'nodes.configure')
WRITE_RULES = (
    (r'/api/updates/check', ('readings.view',)),
    (r'/api/updates/preferences', ('gateway.configure',)),
    (r'/api/updates/prepare/(nodes|radio)', ('firmware.install',)),
    (r'/api/updates/(?:(?:prepare|install)/(?:gateway|server)|schedules)', ('updates.install',)),
    (r'/api/logs/diagnostico/services', ('diagnostics.run',)),
    (r'/api/alarms/(?:preview|rules|rules/remove)', ('alarms.manage',)),
    (r'/api/backups/(?:create|access/source)', ('backups.create',)),
    (r'/api/certificates/operations(?:/[0-9a-f]{32}/candidate)?', ('gateway.configure',)),
    (r'/api/modbus/raw/nodes/\d+/requests', ('readings.view',)),
    (r'/api/mqtt/devices/(enrollments|identity-installations|identity-checks)', ('nodes.configure',)),
    (r'/api/radio/firmware/update', ('firmware.install',)),
    (r'/api/comandos/nodos/\d+', ('readings.view', 'controls.write')),
    (r'/api/identidad/(configurar|resolver)', ('nodes.configure',)),
    (r'/api/config/(lora|mesh)/enviar', ('nodes.configure','lora.configure')),
    (r'/api/config/(?:lora/leer|mesh/leer(?:/cancelar)?)', READ_NODE_CONFIGURATION),
    (r'/api/config/lora/firmware(?:/.*)?', ('firmware.install',)),
    (r'/api/firmware/campaigns(?:/.*)?', ('firmware.install',)),
    (r'/api/firmware/attempts/usb', ('firmware.install',)),
    (r'/api/config/lora/silencio', ('lora.configure',)),
    (r'/api/net/(guardar|migracion(?:/.*)?)', ('lora.configure',)),
    (r'/api/mantenimiento/reiniciar/(web|communications|gateway)', ('gateway.restart',)),
    (r'/api/mantenimiento/nodos/\d+/restart', ('nodes.restart',)),
    (r'/api/mantenimiento/nodos/\d+/reset-counters', ('data.manage',)),
    (r'/api/datos/cuarentena/borrado/(preparar|confirmar)', ('data.manage',)),
    (r'/api/sistema/notificaciones/leidas', ('notifications.confirm',)),
    (r'/api/sistema/notificaciones/clear-read', ('notifications.confirm',)),
    (r'/api/(cloud/connection(?:/test)?|mqtt/(guardar|probar)|radio/puerto|conexiones/red/[^/]+|ajustes)', ('gateway.configure',)),
    (r'/api/ai/provider', ('gateway.configure',)),
    (r'/api/ai/chat/ask', ()),
    (r'/api/ai/chat/(prepare|execute|equipment)', ('readings.view',)),
    (r'/api/ai/chat/decision', ('readings.view', 'controls.write')),
    (r'/api/conexiones/proxy(?:/test)?', ('gateway.configure',)),
    (r'/api/ai/catalogs(?:/[^/]+/(preview|review|discard))?', ('nodes.configure',)),
    (r'/api/logs/usb', ('nodes.configure',)),
)


def permits(access, *permissions):
    return bool(access and (access.get('canManage') is True or
                            set(permissions).issubset(access.get('permissions', ()))))


def integration_permissions(service, operation):
    prefix = f'integrations.{service}.'
    actions = ['view']
    if operation == 'settings':
        actions.append('toggle')
    if operation in ('directory', 'clients', 'preview', 'connect', 'revoke'):
        actions.append('credentials')
        if operation != 'revoke' and service != 'database':
            actions.append('configure')
    return tuple(prefix + key for key in actions)


def required_permissions(method, path):
    route = re.fullmatch(r'/api/integrations/(mqtt|mcp|database)(?:/(directory|settings|preview|connect|clients|clients/[a-z0-9_]+/revoke))?', path)
    if route:
        service, operation = route.groups()
        if operation and operation.endswith('/revoke'):
            operation = 'revoke'
        if ((method == 'GET' and (not operation or operation == 'directory' and service == 'mcp')) or
                (method == 'POST' and (operation in ('clients', 'revoke') or
                                       operation == 'preview' and service in ('mqtt', 'mcp') or
                                       operation == 'connect' and service == 'mcp' or
                                       operation == 'settings' and service != 'database'))):
            return integration_permissions(service, operation)
        return None
    if path == '/api/bacnet' and method == 'GET':
        return ('integrations.bacnet.view',)
    if method == 'GET':
        if path in ('/api/backups', '/api/backups/access/source') or re.fullmatch(r'/api/backups/[a-zA-Z0-9_-]+/download', path):
            return ('backups.create',)
        if path == '/api/alarms' or re.fullmatch(r'/api/alarms/episodes/[a-f0-9]{32}', path):
            return ('alarms.view',)
        if path == '/api/alarms/options':
            return ('alarms.view',)
        if path == '/api/datos/csv':
            return ('readings.view', 'data.export')
        if path == '/api/logs/diagnostico/services':
            return ('diagnostics.run',)
        if path.startswith(('/api/logs/', '/api/debug/')):
            return ('diagnostics.view',)
    if path == '/':
        return ()
    if method == 'GET':
        if path == '/api/ai/provider/me' or re.fullmatch(r'/api/ai/chat(?:/[a-f0-9]{32})?', path):
            return ()
        if path in ('/api/certificates', '/api/ai/provider') or re.fullmatch(r'/api/certificates/operations/[0-9a-f]{32}/(csr|trust)', path):
            return ('gateway.configure',)
        if path == '/api/ai/status' or re.fullmatch(r'/api/ai/catalogs/[^/]+(?:/result)?', path):
            return ('nodes.configure',)
        if path in ('/api/radio/firmware/status','/api/radio/firmware-bin'):
            return ('firmware.install',)
        if any(path==p or path.startswith(p+'/') for p in CONFIG_PREFIXES):
            return ('gateway.configure',)
        if path == '/api/config/lora/leer/estado':
            return READ_NODE_CONFIGURATION
        if path == '/api/config/lora/silencio/estado':
            return ('lora.configure',)
        if path.startswith('/api/config/'):
            return ('firmware.install',) if any(v in path for v in ('firmware','-bin','/image')) else ('nodes.configure',)
        if path.startswith('/api/net/'):
            return ('lora.configure',)
        if any(path==p or path.startswith(p+'/') for p in READ_PREFIXES):
            return ('readings.view',)
    if method == 'POST':
        for pattern, required in WRITE_RULES:
            if re.fullmatch(pattern,path):
                return required
    return None


def authorize(method, path, access):
    if access.get('canManage'):
        return
    permissions = set(access.get('permissions', ()))
    if method == 'GET' and path == '/api/config/rak' and 'firmware.install' in permissions:
        return
    if (method == 'POST' and path in ('/api/updates/prepare/gateway', '/api/updates/install/gateway')
            and 'updates.gateway' in permissions):
        return
    if method == 'POST' and path == '/api/bacnet':
        if ('integrations.bacnet.view' in permissions and
                permissions.intersection({'integrations.bacnet.toggle', 'integrations.bacnet.configure'})):
            return
    required = required_permissions(method,path)
    if required is None or not set(required).issubset(permissions):
        raise HTTPException(403,'user_operation_forbidden')
