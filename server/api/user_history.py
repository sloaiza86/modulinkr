"""Proyección administrativa del historial de seguridad de una instalación."""
import re

from .errors import ApiError

HISTORY_LIMIT = 100
AUDIT_ACTIONS = (
    'account', 'create', 'edit', 'permissions_changed', 'state', 'delete', 'password', 'sessions', 'invitation',
    'unlock', 'profile_create', 'profile_update', 'profile_delete', 'policy', 'security', 'verify_email',
)
ACCESS_TYPES = (
    'LOGIN', 'LOGIN_ERROR', 'UPDATE_CREDENTIAL', 'UPDATE_CREDENTIAL_ERROR',
    'RESET_PASSWORD', 'RESET_PASSWORD_ERROR',
)
IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,128}')
MAX_EPOCH_MS = 253402300799999


def safe_identifier(value):
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


def latest_access(provider, client_id, limit):
    try:
        configuration = provider.call('/events/config')
        if not isinstance(configuration, dict) or type(configuration.get('eventsEnabled')) is not bool:
            raise ApiError(503, 'user_provider_response_invalid')
        if not configuration['eventsEnabled']:
            return 'disabled', []
        events = provider.call('/events', params={'client': client_id, 'type': ACCESS_TYPES,
                                                  'direction': 'desc', 'max': limit})
        if not isinstance(events, list) or len(events) > limit:
            raise ApiError(503, 'user_provider_response_invalid')
        rows = {}
        for event in events:
            if not isinstance(event, dict):
                raise ApiError(503, 'user_provider_response_invalid')
            if event.get('clientId') != client_id or event.get('type') not in ACCESS_TYPES:
                continue
            identifier = safe_identifier(event.get('id'))
            timestamp = event.get('time')
            if not identifier or type(timestamp) is not int or not 0 < timestamp <= MAX_EPOCH_MS:
                raise ApiError(503, 'user_provider_response_invalid')
            rows[identifier] = {
                'id': 'access:' + identifier, 'time_ms': timestamp, 'source': 'access',
                'action': event['type'].lower(), 'actor_id': safe_identifier(event.get('userId')), 'target_id': None,
            }
        return 'available', list(rows.values())
    except ApiError:
        return 'unavailable', []


def load_history(management, bearer, principal):
    provider = management.provider
    with management.store.connection() as conn:
        actor = management.actor(bearer, principal, conn, admin=True)
        client_id = actor['claims']['azp']
        deployments = {binding['deployment_id'] for binding in provider.settings.gateway_clients.values()}
        local = management.store.history(conn, principal.deployment_id, len(deployments) == 1,
                                         AUDIT_ACTIONS, HISTORY_LIMIT + 1)
    items = [
        {'id': 'administration:' + str(row['id']), 'time_ms': int(row['occurred_at'] * 1000),
         'source': 'administration', 'action': row['action'], 'actor_id': safe_identifier(row['actor']),
         'target_id': safe_identifier(row['target'])}
        for row in local
        if 0 < row['occurred_at'] <= MAX_EPOCH_MS / 1000
    ]
    access_state, access = latest_access(provider, client_id, HISTORY_LIMIT + 1)
    items.extend(access)
    items.sort(key=lambda item: (item['time_ms'], item['source'],
                                int(item['id'].split(':')[1]) if item['source'] == 'administration' else item['id']),
               reverse=True)
    return {'items': items[:HISTORY_LIMIT], 'access_state': access_state,
            'limited': len(items) > HISTORY_LIMIT, 'limit': HISTORY_LIMIT}
