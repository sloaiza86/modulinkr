"""Recuperación local del administrador inicial, con contraseña y MFA separados."""
from __future__ import annotations

import argparse
import json
import re
import sys

from .realm import (
    ADMIN_ROLE, INITIAL_ACTIONS, REALM, RECOVERY_CLIENT, LocalIdentity, identifier, temporary_password,
)


def recover(identity, operation):
    with identity.installer.lock():
        state = identity.state()
        if state['state'] != 'ready':
            raise ValueError('identity_prepared_realm_required')
        recovery = identity.recovery_secret(state)
        identity.connect(REALM, RECOVERY_CLIENT, recovery['secret'])
        user = identity.find_user(state['admin_username'])
        if not user or user['id'] != state['admin_user_id'] or not user.get('enabled') or user.get('serviceAccountClientId'):
            raise ValueError('identity_initial_administrator_changed')
        path = '/users/' + identifier(user['id'])
        roles = identity.call(path + '/role-mappings/realm')
        if ADMIN_ROLE not in {role['name'] for role in roles}:
            raise ValueError('identity_initial_administrator_role_missing')
        if not sys.stdin.isatty():
            raise ValueError('identity_interactive_terminal_required')
        confirmed = input('Verified identity, type administrator username: ').strip()
        if confirmed != state['admin_username']:
            raise ValueError('identity_recovery_confirmation_mismatch')
        if operation == 'reset-password':
            password = temporary_password()
            identity.call(path + '/logout', 'POST', expected=(204,))
            identity.call(path + '/reset-password', 'PUT',
                          {'type': 'password', 'value': password, 'temporary': True}, (204,))
        elif operation == 'reset-mfa':
            # Las acciones se guardan antes de retirar factores para evitar un acceso incompleto.
            actions = sorted(set(user.get('requiredActions', [])) | set(INITIAL_ACTIONS[1:]))
            identity.call(path, 'PUT', {'requiredActions': actions}, (204,))
            identity.call(path + '/logout', 'POST', expected=(204,))
            for credential in identity.call(path + '/credentials'):
                if credential['type'] in ('otp', 'recovery-authn-codes'):
                    identity.call(path + '/credentials/' + identifier(credential['id']), 'DELETE', expected=(204,))
        else:
            raise ValueError('identity_recovery_operation_invalid')
        identity.call(path + '/logout', 'POST', expected=(204,))
        return {'action': 'identity_administrator_recovered', 'realm': REALM,
                'admin_username': state['admin_username'], 'operation': operation,
                'password_change_required': operation == 'reset-password',
                'factor_setup_required': operation == 'reset-mfa', 'keycloak_sessions_closed': True,
                'modulinkr_session_revocation': 'pending'}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('reset-password', 'reset-mfa'))
    args = parser.parse_args(argv)
    try:
        print(json.dumps(recover(LocalIdentity(), args.operation), sort_keys=True), flush=True)
        return 0
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and re.fullmatch(r'identity_[a-z0-9_:]+', str(error)) else 'identity_administrator_recovery_failed'
        print(json.dumps({'error': {'code': code, 'type': type(error).__name__}}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
