"""Catálogo cerrado y cálculo de permisos de las cuentas humanas."""
from copy import deepcopy
import json
from pathlib import Path

LABELS = json.loads(Path(__file__).with_name('user-profile-labels.es.json').read_text())

ADMIN_ROLE = 'modulinkr-admin'
USER_ROLE = 'modulinkr-user'
FACTOR_ROLE = 'modulinkr-2fa-required'
AUDIENCE = 'modulinkr-management'
PERMISSION_GROUPS = (
    ('monitoring', ('readings.view', 'controls.write')),
    ('equipment', ('nodes.configure', 'nodes.restart', 'firmware.install')),
    ('network', ('lora.configure', 'gateway.configure')),
    ('administration', ('gateway.restart', 'data.manage', 'notifications.confirm', 'users.manage')),
)
PERMISSIONS = frozenset(value for _, values in PERMISSION_GROUPS for value in values)
DEFAULT_PROFILES = (
    dict(id='administrator', label=LABELS['administrator'], administrator=True, permissions=sorted(PERMISSIONS), twoFactorRequired=True),
    dict(id='operator', label=LABELS['operator'], administrator=False,
         permissions=['readings.view', 'controls.write', 'nodes.restart', 'notifications.confirm'], twoFactorRequired=False),
    dict(id='viewer', label=LABELS['viewer'], administrator=False, permissions=['readings.view'], twoFactorRequired=False),
)
DEFAULT_POLICY = dict(twoFactorRequired=False, idleMinutes=30, maximumHours=8)


def defaults():
    return deepcopy(DEFAULT_PROFILES), deepcopy(DEFAULT_POLICY)


def effective_permissions(profile, overrides):
    if profile['administrator']:
        return sorted(PERMISSIONS)
    allowed = set(profile['permissions']) - {'users.manage'}
    for operation, override in overrides.items():
        if override == 'allow' and operation != 'users.manage':
            allowed.add(operation)
        elif override == 'deny':
            allowed.discard(operation)
    return sorted(allowed & PERMISSIONS)


def requires_factor(profile, account, policy):
    return bool(profile['administrator'] or profile['twoFactorRequired'] or
                policy['twoFactorRequired'] or account.get('factorRequirement') == 'required')
