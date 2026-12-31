"""Catálogo cerrado y cálculo de permisos de las cuentas humanas."""
from copy import deepcopy
import json
from pathlib import Path

LABELS = json.loads(Path(__file__).with_name('user-profile-labels.es.json').read_text())

ADMIN_ROLE = 'modulinkr-admin'
USER_ROLE = 'modulinkr-user'
FACTOR_ROLE = 'modulinkr-2fa-required'
AUDIENCE = 'modulinkr-management'
# Las cinco acciones de integración se conceden por servicio, nunca mediante un comodín.
INTEGRATIONS = {
    'bacnet': ('view', 'toggle', 'configure', 'writes'),
    'mqtt': ('view', 'toggle', 'configure', 'credentials', 'writes'),
    'database': ('view', 'credentials'),
    'mcp': ('view', 'toggle', 'configure', 'credentials', 'writes'),
}
EXCLUSIVE = ('backups.restore', 'smtp.configure', 'users.manage', 'security.manage', 'system.reset')
PERMISSION_GROUPS = (
    ('monitoring', ('readings.view', 'data.export', 'controls.write', 'notifications.confirm')),
    ('equipment', ('nodes.configure', 'nodes.restart', 'firmware.install')),
    ('network', ('lora.configure', 'gateway.configure', 'gateway.restart')),
    *((name, tuple(f'integrations.{name}.{action}' for action in actions))
      for name, actions in INTEGRATIONS.items()),
    ('alarms', ('alarms.view', 'alarms.manage')),
    ('maintenance', ('diagnostics.view', 'diagnostics.run', 'data.manage', 'updates.install', 'backups.create')),
    ('administration', EXCLUSIVE),
)
PERMISSIONS = frozenset(value for _, values in PERMISSION_GROUPS for value in values)
LOCKED = frozenset(EXCLUSIVE) | {key for key in PERMISSIONS if key.endswith('.writes')}
READ_ACCESS = {'readings.view', 'data.export', 'diagnostics.view', 'alarms.view',
               *(f'integrations.{name}.view' for name in INTEGRATIONS)}
OPERATOR = {'controls.write', 'nodes.restart', 'notifications.confirm'}
DEFAULT_PROFILES = (
    dict(id='administrator', label=LABELS['administrator'], administrator=True, permissions=sorted(PERMISSIONS), twoFactorRequired=True),
    dict(id='operator', label=LABELS['operator'], administrator=False,
         permissions=sorted(READ_ACCESS | OPERATOR), twoFactorRequired=False),
    dict(id='viewer', label=LABELS['viewer'], administrator=False, permissions=sorted(READ_ACCESS), twoFactorRequired=False),
)
DEFAULT_POLICY = dict(twoFactorRequired=False, idleMinutes=30, maximumHours=8)


def defaults():
    return deepcopy(DEFAULT_PROFILES), deepcopy(DEFAULT_POLICY)


def effective_permissions(profile, overrides):
    if profile['administrator']:
        return sorted(PERMISSIONS)
    allowed = set(profile['permissions'])
    for operation, override in overrides.items():
        if override == 'allow':
            allowed.add(operation)
        elif override == 'deny':
            allowed.discard(operation)
    allowed &= PERMISSIONS - LOCKED
    for name in INTEGRATIONS:
        prefix = f'integrations.{name}.'
        if prefix + 'view' not in allowed:
            allowed = {key for key in allowed if not key.startswith(prefix)}
    if 'readings.view' not in allowed:
        allowed.discard('data.export')
    if 'diagnostics.view' not in allowed:
        allowed.discard('diagnostics.run')
    if 'alarms.view' not in allowed:
        allowed.discard('alarms.manage')
    return sorted(allowed)


def integration_status(request, service, status):
    """El estado de una integración no basta para consultar clientes o puntos."""
    if request.state.integration_admin:
        return status
    permissions = request.state.integration_permissions
    prefix = f'integrations.{service}.'
    clients = status.get('clients', [])
    status['has_writes'] = any(client.get('write_points') for client in clients)
    if prefix + 'credentials' not in permissions:
        status['clients'] = []
    if 'points' in status:
        status['points'] = ([point for point in status['points'] if point['direction'] == 'read']
                            if prefix + 'configure' in permissions else [])
    return status


def require_permissions(actor, *required):
    from .errors import ApiError
    profile = actor['profile']
    if not profile['administrator'] and not set(required).issubset(effective_permissions(profile, actor['metadata']['overrides'])):
        raise ApiError(403, 'user_operation_forbidden')


def upgrade_catalog(profiles):
    # La exportación y el diagnóstico ordinario formaban parte de la consulta de lecturas.
    for profile in profiles:
        if profile['administrator']:
            profile['permissions'] = sorted(PERMISSIONS)
            continue
        granted = set(profile['permissions'])
        if 'readings.view' in granted:
            granted.update(('data.export', 'diagnostics.view'))
        if profile['id'] in ('operator', 'viewer'):
            granted.update(READ_ACCESS - {'readings.view', 'data.export', 'diagnostics.view'})
        profile['permissions'] = sorted(granted - LOCKED)


def preserved_overrides(profile, overrides):
    if profile['administrator']:
        return {}
    # Se fijan solo las diferencias de la cuenta anterior respecto del perfil ampliado.
    result = {k: v for k, v in overrides.items() if k not in LOCKED}
    for key in profile['permissions']:
        if key == 'alarms.view' or key.startswith('integrations.'):
            result[key] = 'deny'
    if 'readings.view' in overrides:
        result.update({'data.export': overrides['readings.view'], 'diagnostics.view': overrides['readings.view']})
    return result


def requires_factor(profile, account, policy):
    return bool(profile['administrator'] or profile['twoFactorRequired'] or
                policy['twoFactorRequired'] or account.get('factorRequirement') == 'required')
