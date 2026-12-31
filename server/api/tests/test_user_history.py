"""Comprueba el alcance y la proyección del historial de seguridad en la API."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from urllib.parse import quote

from fastapi.testclient import TestClient

from test_security import CertificateFactory, LocalIssuer, NoDatabase
from test_user_management import Provider as AccountProvider
from api.app import create_app
from api.configuration import Settings
from api.errors import ApiError
from api.identities import IdentityRegistry
from api.user_history import ACCESS_TYPES, HISTORY_LIMIT
from api.user_management import UserManagement
from api.user_store import UserStore


PRIMARY = '112233445566'
SECONDARY = '112233445599'
CLIENT = 'gateway-a'
ALIAS = 'gateway-alternate'
OTHER_CLIENT = 'gateway-b'
PATH = '/api/v1/identity/history'
SECONDS = 1_850_000_000
FIELDS = {'id', 'time_ms', 'source', 'action', 'actor_id', 'target_id'}


class HistoryProvider(AccountProvider):
    def __init__(self):
        super().__init__()
        self.settings = SimpleNamespace(issuer=self.settings.issuer, initial_admin_id='admin_a', gateway_clients={CLIENT: {'deployment_id': PRIMARY},
                                                        ALIAS: {'deployment_id': PRIMARY}})
        self.event_configuration = {'eventsEnabled': True}
        self.events = []
        self.event_calls = []
        self.event_error = None

    def verify(self, bearer, principal):
        actor, _, client = bearer.partition('.')
        binding = self.settings.gateway_clients.get(client)
        if (not binding or binding['deployment_id'] != principal.deployment_id
                or principal.purpose != 'gateway_api' or actor not in self.people):
            raise ApiError(401, 'user_identity_invalid')
        return dict(sub=actor, sid=actor + '-session', azp=client)

    def call(self, path, method='GET', data=None, params=None, expected=(200,)):
        if path in ('/events/config', '/events'):
            self.event_calls.append((path, params))
            if path == '/events/config':
                return deepcopy(self.event_configuration)
            if self.event_error:
                raise self.event_error
            return deepcopy(self.events)
        return super().call(path, method, data, expected)

    def close(self):
        pass


def event(identifier, *, client=CLIENT, kind='LOGIN_ERROR', actor='viewer', time_ms=SECONDS * 1000):
    return dict(id=identifier, clientId=client, type=kind, userId=actor, time=time_ms)


class UserHistoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        factory = CertificateFactory()
        root = self.directory / 'root.pem'
        root.write_text(factory.root())
        settings = Settings(str(self.directory / 'registry.sqlite'), 'fixture-proxy-' * 4, ca_root=str(root))
        registry = IdentityRegistry(settings.registry_path)
        self.headers = {}
        for deployment in (PRIMARY, SECONDARY):
            certificate = factory.identity(deployment, 'gateway_api')
            registry.register(certificate, deployment, deployment, 'gateway_api')
            self.headers[deployment] = {'x-modulinkr-proxy-key': settings.proxy_secret,
                                        'x-modulinkr-client-verify': 'SUCCESS',
                                        'x-modulinkr-client-cert': quote(certificate)}
        self.provider = HistoryProvider()
        self.revocations = []
        self.service = UserManagement(self.provider, UserStore(self.directory / 'users.sqlite'),
                                      revoke_access=lambda *args: self.revocations.append(args))
        app = create_app(settings, NoDatabase(), registry, LocalIssuer(factory), user_management=self.service)
        self.client = self.enterContext(TestClient(app))

    def read(self, actor='admin_a', client=CLIENT, deployment=PRIMARY):
        headers = dict(self.headers[deployment])
        if actor is not None:
            headers['authorization'] = f'Bearer {actor}.{client}'
        return self.client.get(PATH, headers=headers)

    def assert_error(self, reply, status, code):
        self.assertEqual(reply.status_code, status, reply.text)
        self.assertEqual(reply.json(), {'error': {'code': code}})

    def insert(self, deployment=PRIMARY, action='policy', actor='admin_a', target='installation', when=SECONDS):
        with self.service.store.connection(write=True) as conn:
            return conn.execute('''INSERT INTO management_audit(occurred_at,actor,action,target,deployment_id)
                VALUES(?,?,?,?,?)''', (when, actor, action, target, deployment)).lastrowid

    def test_report_permission_uses_the_current_account_and_bound_gateway_without_a_session(self):
        path = '/api/v1/identity/report-access'
        issuer = hashlib.sha256(self.provider.settings.issuer.encode()).hexdigest()
        subject = hashlib.sha256(b'viewer').hexdigest()
        def check(actor=issuer + ':' + subject, deployment=PRIMARY):
            return self.client.post(path, headers=self.headers[deployment], json={'actor': actor})
        self.assert_error(check(deployment=SECONDARY), 403, 'permission_denied')
        self.assert_error(check('viewer'), 400, 'user_request_invalid')
        self.assertEqual(check('a' * 64 + ':' + subject).json(), {'allowed': False})
        self.provider.active['viewer'] = []
        self.assertEqual(check().json(), {'allowed': True})
        with self.service.store.connection(write=True) as db:
            data = self.service.store.metadata(db, 'viewer')
            data['overrides']['readings.view'] = 'deny'
            self.service.store.save(db, 'viewer', data)
        self.assertEqual(check().json(), {'allowed': False})
        self.provider.people['admin_a']['enabled'] = False
        self.assertEqual(check(issuer + ':' + hashlib.sha256(b'admin_a').hexdigest()).json(), {'allowed': False})

    def test_delete_queues_one_cleanup_per_binding_and_requires_scoped_gateway_for_ack(self):
        path = '/api/v1/identity/account-cleanup'
        operation = '/api/v1/identity/operations/delete'
        payload = dict(subject='viewer', requestId='2441cc25-0b41-4cf9-8093-6cdeded21bab',
                       revision=1, data=dict(username='viewer'))
        self.assertIn(self.client.get(path).status_code, (401, 403))
        self.assert_error(self.client.get(path, headers=self.headers[SECONDARY]), 403, 'permission_denied')
        self.provider.settings.gateway_clients[OTHER_CLIENT] = {'deployment_id': SECONDARY}
        self.assert_error(self.client.post(operation, headers=self.headers[PRIMARY], json=payload),
                          401, 'user_identity_required')
        headers = dict(self.headers[PRIMARY], authorization='Bearer admin_b.' + CLIENT)
        response = self.client.post(operation, headers=headers, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['pendingAccountCleanup'], 1)
        self.assertCountEqual(self.revocations, [(key, self.provider.settings.issuer, 'viewer')
                                                for key in (PRIMARY, SECONDARY)])
        history = self.read().json()['items']
        self.assertEqual([(row['action'], row['actor_id'], row['target_id']) for row in history],
                         [('delete', 'admin_b', 'viewer')])
        jobs = {}
        for deployment in (PRIMARY, SECONDARY):
            reply = self.client.get(path, headers=self.headers[deployment]).json()
            self.assertEqual(set(reply), {'issuer', 'pending'})
            self.assertEqual(reply['issuer'], self.provider.settings.issuer)
            self.assertEqual(len(reply['pending']), 1)
            job = reply['pending'][0]
            self.assertEqual(set(job), {'id', 'subject'})
            self.assertEqual(job['subject'], 'viewer')
            jobs[deployment] = job['id']
        self.assertNotEqual(jobs[PRIMARY], jobs[SECONDARY])
        for bad in ({}, {'id': None}, {'id': jobs[PRIMARY], 'subject': 'viewer'}):
            self.assert_error(self.client.post(path, headers=self.headers[PRIMARY], json=bad), 400, 'user_request_invalid')
        for deployment in (SECONDARY, PRIMARY, PRIMARY):
            result = self.client.post(path, headers=self.headers[deployment], json={'id': jobs[PRIMARY]})
            self.assertEqual(result.json(), {'accepted': True})
            left = self.client.get(path, headers=self.headers[PRIMARY]).json()['pending']
            self.assertEqual(len(left), int(deployment == SECONDARY))
        self.assertEqual(self.client.post(operation, headers=headers, json=payload).json()['pendingAccountCleanup'], 1)
        self.assertEqual(self.client.get(path, headers=self.headers[SECONDARY]).json()['pending'],
                         [dict(id=jobs[SECONDARY], subject='viewer')])
        self.client.post(path, headers=self.headers[SECONDARY], json={'id': jobs[SECONDARY]})
        self.assertEqual(self.client.post(operation, headers=headers, json=payload).json()['pendingAccountCleanup'], 0)
        self.provider.settings.issuer = 'https://other.invalid/realms/modulinkr'
        self.assertEqual(self.client.get(path, headers=self.headers[SECONDARY]).json()['pending'], [])

    def test_only_current_administrators_with_gateway_identity_can_read(self):
        self.assert_error(self.client.get(PATH), 401, 'proxy_identity_required')
        self.assert_error(self.read(actor=None), 401, 'user_identity_required')
        self.assert_error(self.read(actor='viewer'), 403, 'user_administration_required')
        self.assert_error(self.read(deployment=SECONDARY), 401, 'user_identity_invalid')
        self.assertEqual(self.provider.event_calls, [])
        self.assertEqual(self.read().status_code, 200)
        self.provider.event_calls.clear()
        self.provider.logout('admin_a')
        self.assert_error(self.read(), 401, 'user_session_revoked')
        self.assertEqual(self.provider.event_calls, [])

    def test_access_query_filters_exact_oidc_client_and_never_projects_raw_details(self):
        private = dict(ipAddress='192.0.2.42', sessionId='synthetic-private-session',
                       details={'username': 'unconfirmed-name', 'email': 'private@example.invalid',
                                'secret': 'synthetic-hidden-value'}, email='wrong@example.invalid')
        self.provider.events = [
            dict(event('without-subject', actor=None), **private),
            dict(event('known-subject', kind='LOGIN'), **private),
            event('other-same-install', client=ALIAS),
            event('other-install', client=OTHER_CLIENT),
            event('unapproved', kind='LOGOUT'),
            event('invalid-subject', actor='private@example.invalid'),
        ]
        self.insert(action='permissions_changed')
        self.insert(action='unmapped_callback')
        reply = self.read()
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(self.provider.event_calls, [('/events/config', None), ('/events', {
            'client': CLIENT, 'type': ACCESS_TYPES, 'direction': 'desc', 'max': HISTORY_LIMIT + 1,
        })])
        result = reply.json()
        self.assertEqual(result['access_state'], 'available')
        rows = {row['id']: row for row in result['items'] if row['source'] == 'access'}
        self.assertEqual(set(rows), {'access:without-subject', 'access:known-subject', 'access:invalid-subject'})
        self.assertIsNone(rows['access:without-subject']['actor_id'])
        self.assertIsNone(rows['access:invalid-subject']['actor_id'])
        self.assertEqual(rows['access:known-subject']['actor_id'], 'viewer')
        self.assertTrue(all(set(row) == FIELDS for row in result['items']))
        self.assertEqual([row['action'] for row in result['items'] if row['source'] == 'administration'],
                         ['permissions_changed'])
        serialized = json.dumps(result)
        for value in ('unconfirmed-name', '192.0.2.42', 'synthetic-private-session', 'private@example.invalid',
                      'wrong@example.invalid', 'synthetic-hidden-value'):
            self.assertNotIn(value, serialized)

    def test_account_edit_records_when_permissions_change(self):
        headers = dict(self.headers[PRIMARY], authorization=f'Bearer admin_a.{CLIENT}')
        account = {'username': 'viewer', 'name': 'Test View', 'email': 'viewer@example.invalid',
                   'mobile': '+34612345678', 'profileId': 'viewer', 'overrides': {'firmware.install': 'allow'}}
        edit = PATH.rsplit('/', 1)[0] + '/operations/edit'
        changed = self.client.post(edit, headers=headers, json={'revision': 1, 'subject': 'viewer', 'data': account})
        self.assertEqual(changed.status_code, 200, changed.text)
        updated_contact = self.client.post(edit, headers=headers, json={
            'revision': changed.json()['revision'], 'subject': 'viewer', 'data': dict(account, name='New Test View'),
        })
        self.assertEqual(updated_contact.status_code, 200, updated_contact.text)
        rows = self.read().json()['items']
        self.assertEqual([(row['action'], row['actor_id'], row['target_id']) for row in rows],
                         [('edit', 'admin_a', 'viewer'), ('permissions_changed', 'admin_a', 'viewer')])

    def test_migrates_legacy_rows_without_leaking_them_between_deployments(self):
        filename = self.directory / 'legacy.sqlite'
        with sqlite3.connect(filename) as conn:
            conn.execute('''CREATE TABLE management_audit(id INTEGER PRIMARY KEY, occurred_at REAL NOT NULL,
                actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL)''')
            conn.execute('INSERT INTO management_audit VALUES(?,?,?,?,?)', (45, SECONDS, 'admin_a', 'edit', 'old-user'))
        self.service.store = UserStore(filename)
        self.service.store = UserStore(filename)
        with self.service.store.connection(write=True) as conn:
            old = conn.execute('SELECT * FROM management_audit WHERE id=45').fetchone()
            self.assertEqual(tuple(old), (45, SECONDS, 'admin_a', 'edit', 'old-user', None))
            self.service.store.changed(conn, 'admin_a', 'policy', 'primary-config', PRIMARY)
            self.service.store.changed(conn, 'admin_b', 'permissions_changed', 'secondary-user', SECONDARY)
        self.provider.events = [event('primary-event'), event('secondary-event', client=OTHER_CLIENT)]
        self.assertEqual({row['id'] for row in self.read().json()['items']},
                         {'administration:45', 'administration:46', 'access:primary-event'})
        self.provider.settings.gateway_clients[OTHER_CLIENT] = {'deployment_id': SECONDARY}
        self.assertEqual({row['id'] for row in self.read().json()['items']},
                         {'administration:46', 'access:primary-event'})
        foreign = self.read(actor='admin_b', client=OTHER_CLIENT, deployment=SECONDARY)
        self.assertEqual(foreign.status_code, 200, foreign.text)
        self.assertEqual({row['id'] for row in foreign.json()['items']},
                         {'administration:47', 'access:secondary-event'})
        with self.service.store.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM management_audit').fetchone()[0], 3)

    def test_bounded_combined_history_orders_equal_times_and_dedupes_native_ids(self):
        local_ids = [self.insert() for _ in range(HISTORY_LIMIT + 1)]
        timestamp = (SECONDS + 1) * 1000
        first, second = event('event-a', time_ms=timestamp), event('event-b', time_ms=timestamp)
        self.provider.events = [first, second, first, second]
        original = self.read().json()
        identifiers = [row['id'] for row in original['items']]
        self.assertEqual(original['limit'], HISTORY_LIMIT)
        self.assertEqual(len(identifiers), HISTORY_LIMIT)
        self.assertEqual(len(set(identifiers)), HISTORY_LIMIT)
        self.assertTrue(original['limited'])
        self.assertEqual(set(identifiers[:2]), {'access:event-a', 'access:event-b'})
        self.assertEqual(identifiers[2:], [f'administration:{identifier}'
                                          for identifier in list(reversed(local_ids))[:HISTORY_LIMIT - 2]])
        self.provider.events = [second, first, second, first]
        self.assertEqual(self.read().json(), original)

    def test_disabled_unavailable_and_oversized_native_sources_preserve_local_history(self):
        self.insert(action='password')
        self.provider.event_configuration = {'eventsEnabled': False}
        disabled = self.read().json()
        self.assertEqual(disabled['access_state'], 'disabled')
        self.assertEqual(self.provider.event_calls, [('/events/config', None)])
        self.assertEqual([row['action'] for row in disabled['items']], ['password'])
        self.provider.event_configuration = {'eventsEnabled': True}
        self.provider.event_error = ApiError(503, 'fixture_private_provider_error')
        unavailable = self.read()
        self.assertEqual(unavailable.status_code, 200, unavailable.text)
        self.assertEqual(unavailable.json(), disabled | {'access_state': 'unavailable'})
        self.provider.event_error = None
        self.provider.events = [event(f'overflow-{index}') for index in range(HISTORY_LIMIT + 2)]
        self.assertEqual(self.read().json(), unavailable.json())
        self.provider.events = []
        self.assertEqual(self.read().json(), disabled | {'access_state': 'available'})


if __name__ == '__main__':
    unittest.main()
