"""Comprueba los permisos y la conservación del historial del realm durante la instalación."""
from copy import deepcopy
import unittest

from keycloak.security_events import DEFAULT_RETENTION_SECONDS, EVENT_TYPES, configure_event_capture, grant_event_reader


class EventIdentity:
    def __init__(self):
        self.config = {'eventsEnabled': False, 'eventsExpiration': 0, 'adminEventsEnabled': False,
                       'adminEventsDetailsEnabled': False, 'eventsListeners': ['jboss-logging'],
                       'enabledEventTypes': ['LOGOUT', *EVENT_TYPES]}
        self.realm = {'enabledEventTypes': []}
        self.role = {'id': 'reader', 'name': 'view-events', 'containerId': 'realm-roles'}
        self.rows = {'/events?max=1': [], '/admin-events?max=1': [],
                     '/users/technical/role-mappings/clients/realm-roles': [],
                     '/clients/management/scope-mappings/clients/realm-roles': []}
        self.writes = []

    def call(self, path, method='GET', data=None, expected=(200,)):
        if method == 'GET':
            if path == '/events/config':
                return deepcopy(self.config)
            if path == '/clients/realm-roles/roles/view-events':
                return self.role.copy()
            return deepcopy(self.rows[path])
        self.writes.append((method, path))
        if method == 'PUT' and path == '/events/config':
            self.config = deepcopy(data)
        elif method == 'POST' and path in self.rows:
            self.rows[path].extend(deepcopy(data))
        else:
            raise AssertionError(path)


class SecurityEventTests(unittest.TestCase):
    def test_new_realm_limits_capture_and_second_install_preserves_settings(self):
        identity = EventIdentity()
        configure_event_capture(identity, identity.realm)
        configure_event_capture(identity, identity.realm)
        self.assertEqual(identity.writes, [('PUT', '/events/config')])
        self.assertEqual(set(identity.config['enabledEventTypes']), set(EVENT_TYPES))
        self.assertEqual(identity.config['eventsExpiration'], DEFAULT_RETENTION_SECONDS)
        self.assertEqual(identity.config['eventsListeners'], ['jboss-logging'])
        self.assertFalse(identity.config['adminEventsEnabled'])
        self.assertFalse(identity.config['adminEventsDetailsEnabled'])

    def test_explicit_selected_types_and_positive_retention_survive_activation(self):
        identity = EventIdentity()
        identity.realm['enabledEventTypes'] = ['LOGOUT']
        identity.config['eventsExpiration'] = 777
        configure_event_capture(identity, identity.realm)
        self.assertEqual(identity.config['eventsExpiration'], 777)
        self.assertEqual(set(identity.config['enabledEventTypes']), {'LOGOUT', *EVENT_TYPES})

    def test_existing_disabled_custom_policy_keeps_unlimited_retention(self):
        identity = EventIdentity()
        identity.realm['enabledEventTypes'] = ['LOGOUT']
        configure_event_capture(identity, identity.realm)
        self.assertEqual(identity.config['eventsExpiration'], 0)

    def test_active_policy_preserves_effective_defaults_and_unlimited_retention(self):
        identity = EventIdentity()
        identity.config.update(eventsEnabled=True, enabledEventTypes=['LOGOUT'], eventsListeners=['custom'],
                               adminEventsEnabled=True, adminEventsDetailsEnabled=True)
        configure_event_capture(identity, identity.realm)
        self.assertEqual(identity.config['eventsExpiration'], 0)
        self.assertEqual(identity.config['eventsListeners'], ['custom'])
        self.assertTrue(identity.config['adminEventsEnabled'])
        self.assertTrue(identity.config['adminEventsDetailsEnabled'])
        self.assertEqual(set(identity.config['enabledEventTypes']), {'LOGOUT', *EVENT_TYPES})

    def test_historical_user_or_administrative_events_keep_unlimited_retention(self):
        for path in ('/events?max=1', '/admin-events?max=1'):
            with self.subTest(path=path):
                identity = EventIdentity()
                identity.rows[path] = [{'id': 'old'}]
                configure_event_capture(identity, identity.realm)
                self.assertEqual(identity.config['eventsExpiration'], 0)
        identity = EventIdentity()
        identity.config['adminEventsEnabled'] = True
        configure_event_capture(identity, identity.realm)
        self.assertEqual(identity.config['eventsExpiration'], 0)

    def test_service_and_client_scope_gain_only_reader_and_preserve_existing_grants(self):
        identity = EventIdentity()
        service_mapping = '/users/technical/role-mappings/clients/realm-roles'
        client_mapping = '/clients/management/scope-mappings/clients/realm-roles'
        identity.rows[service_mapping] = [{'id': 'existing'}]
        for _ in range(2):
            grant_event_reader(identity, {'id': 'management'}, {'id': 'technical'}, {'id': 'realm-roles'})
        self.assertEqual(identity.rows[service_mapping], [{'id': 'existing'}, identity.role])
        self.assertEqual(identity.rows[client_mapping], [identity.role])
        self.assertEqual(identity.writes, [('POST', service_mapping), ('POST', client_mapping)])
