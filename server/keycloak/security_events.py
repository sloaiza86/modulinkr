"""Prepara el historial de acceso del realm y su consulta por el servicio de gestión."""

from .realm import identifier


EVENT_TYPES = ('LOGIN', 'LOGIN_ERROR', 'UPDATE_CREDENTIAL', 'UPDATE_CREDENTIAL_ERROR',
               'RESET_PASSWORD', 'RESET_PASSWORD_ERROR')
DEFAULT_RETENTION_SECONDS = 30 * 24 * 60 * 60


def configure_event_capture(identity, realm):
    current = identity.call('/events/config')
    # Keycloak muestra tipos predeterminados aunque el realm nuevo carezca de una selección.
    if current['eventsEnabled']:
        previous_types = current['enabledEventTypes']
    else:
        previous_types = realm.get('enabledEventTypes') or []
    desired = dict(current, eventsEnabled=True)
    desired['enabledEventTypes'] = list(dict.fromkeys([*previous_types, *EVENT_TYPES]))
    if (not current['eventsEnabled'] and not current['adminEventsEnabled'] and not previous_types
            and not current.get('eventsExpiration') and not identity.call('/events?max=1')
            and not identity.call('/admin-events?max=1')):
        desired['eventsExpiration'] = DEFAULT_RETENTION_SECONDS
    if (not current['eventsEnabled'] or set(desired['enabledEventTypes']) != set(current['enabledEventTypes'])):
        identity.call('/events/config', 'PUT', desired, (204,))


def grant_event_reader(identity, client, service, realm_management):
    role_owner = identifier(realm_management['id'])
    role = identity.call('/clients/' + role_owner + '/roles/view-events')
    if role.get('name') != 'view-events' or role.get('containerId') != role_owner:
        raise ValueError('identity_event_reader_role_invalid')
    routes = ('/users/' + identifier(service['id']) + '/role-mappings/clients/' + role_owner,
              '/clients/' + identifier(client['id']) + '/scope-mappings/clients/' + role_owner)
    for route in routes:
        if not any(item['id'] == role['id'] for item in identity.call(route)):
            identity.call(route, 'POST', [role], (204,))
