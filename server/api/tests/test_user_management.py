"""Regresiones de autorización, validación y concurrencia administrativa."""
import base64
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
import sqlite3
import tempfile
import threading
import time
import uuid
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from api.errors import ApiError
from api.user_validation import password
from api.user_management import UserManagement
from api.user_provider import KeycloakManagement
from api.user_store import UserStore
from api.user_policy import ADMIN_ROLE, USER_ROLE, FACTOR_ROLE, READ_ACCESS, defaults, effective_permissions, requires_factor
from api.user_policy import INTEGRATIONS, LOCKED, OPERATOR, PERMISSIONS, EXCLUSIVE, require_permissions
from api import user_validation as validate


class Provider:
    def __init__(self):
        self.people={subject:dict(id=subject,username=subject,enabled=True) for subject in ('admin_a','admin_b','viewer')}
        self.mapping={subject:({ADMIN_ROLE,USER_ROLE,FACTOR_ROLE} if subject.startswith('admin') else {USER_ROLE}) for subject in self.people}
        self.active={subject:[{'id':subject+'-session'}] for subject in self.people}
        self.settings = SimpleNamespace(issuer='https://server.example/realms/modulinkr', initial_admin_id='admin_a',
                                        gateway_clients={'gateway': {'deployment_id': 'test-deployment'}})
        self.login_protection = True
        self.login_locks = {}
        self.login_unlocks = []
    def verify(self,bearer,principal): return {'sub':bearer,'sid':bearer+'-session','azp':'gateway','auth_time':time.time()}
    def user_path(self,subject): return '/users/'+subject
    def roles(self,subject): return self.mapping[subject]
    def sessions(self,subject): return self.active[subject]
    def users(self): return deepcopy(list(self.people.values()))
    def credentials(self,subject): return []
    def email_available(self, client_id): return False
    def logout(self,subject): self.active[subject]=[]
    def brute_force_protected(self): return self.login_protection
    def login_failure(self, subject): return self.login_locks.get(subject)
    def clear_login_failure(self, subject):
        self.login_unlocks.append(subject)
        self.login_locks.pop(subject, None)
    def call(self,path,method='GET',data=None,expected=()):
        subject=path.split('/')[2]
        if subject not in self.people:
            raise ApiError(404, 'user_record_missing')
        if method == 'DELETE':
            del self.people[subject]
            return
        if method=='GET': return deepcopy(self.people[subject])
        if method=='PUT':
            if data.get('enabled') is True:
                self.login_locks.pop(subject, None)
            self.people[subject].update(data)
    def set_role(self,subject,role,enabled):
        if enabled: self.mapping[subject].add(role)
        else: self.mapping[subject].discard(role)


class ManagementTests(unittest.TestCase):
    def test_matrix_each_operation_and_every_exception(self):
        admin, operator, viewer = defaults()[0]
        self.assertEqual(len(PERMISSIONS), 38)
        self.assertEqual(len(EXCLUSIVE), 5)
        self.assertEqual(len(LOCKED), 8)
        self.assertEqual(set(admin['permissions']), PERMISSIONS)
        self.assertEqual(set(operator['permissions']), READ_ACCESS | OPERATOR)
        self.assertEqual(set(viewer['permissions']), READ_ACCESS)
        for key in PERMISSIONS:
            with self.subTest(operation=key):
                self.assertIn(key, effective_permissions(admin, {key:'deny'}))
                grant = {key:'allow'}
                draft = dict(profileId='viewer', overrides=grant)
                profile = dict(viewer, permissions=sorted(READ_ACCESS | {key}))
                if key in LOCKED:
                    self.code('user_administration_exclusive', lambda: validate.access(draft, [viewer]))
                    self.code('user_permissions_invalid', lambda: validate.profile(dict(profile, label='Vega'), []))
                    self.assertNotIn(key, effective_permissions(profile, grant))
                    continue
                self.assertEqual(validate.access(draft, [viewer])['overrides'], grant)
                self.assertIn(key, effective_permissions(viewer, grant))
                self.assertNotIn(key, effective_permissions(profile, {key:'deny'}))
                actor = dict(profile=viewer, metadata=dict(overrides=grant))
                require_permissions(actor, key)
                actor['metadata']['overrides'] = {key:'deny'}
                self.code('user_operation_forbidden', lambda: require_permissions(actor, key))
        for service, actions in INTEGRATIONS.items():
            access = {f'integrations.{service}.{k}':'allow' for k in actions}
            grants = set(effective_permissions(viewer, access)) - READ_ACCESS
            self.assertTrue(all(k.startswith(f'integrations.{service}.') for k in grants))
            access[f'integrations.{service}.view'] = 'deny'
            self.assertFalse(any(k.startswith(f'integrations.{service}.') for k in effective_permissions(viewer, access)))
        self.assertEqual(INTEGRATIONS['database'], ('view', 'credentials'))

    def test_legacy_accounts_retain_rights_after_reopen_and_new_accounts_get_defaults(self):
        admin, operator, viewer = defaults()[0]
        viewer['permissions'] = ['readings.view']
        operator['permissions'] = sorted(OPERATOR | {'readings.view'})
        custom = dict(viewer, id='vega', permissions=['firmware.install', 'gateway.configure'])
        with self.store.connection(write=True) as conn:
            conn.execute('DELETE FROM permission_catalog')
            conn.execute('UPDATE management_state SET profiles=?', (json.dumps([admin, operator, viewer, custom]),))
            for subject, role, overrides in [('viewer','vega',{}), ('denied','operator',{'readings.view':'deny'}),
                                               ('staff','operator',{'nodes.restart':'deny'})]:
                self.store.save(conn, subject, dict(profileId=role, overrides=overrides, factorRequirement='inherit'))
        for _ in range(2):
            reopened = UserStore(self.store.filename)
            with reopened.connection() as conn:
                state = reopened.state(conn)
                self.assertEqual(state['revision'], 2)
                def rights(subject):
                    metadata = reopened.metadata(conn, subject)
                    return set(effective_permissions(self.service.profile(state, metadata['profileId']), metadata['overrides']))
                old = {'readings.view', 'data.export', 'diagnostics.view'}
                self.assertEqual(rights('without-metadata'), old)
                self.assertEqual(rights('denied'), OPERATOR)
                self.assertEqual(rights('staff'), old | (OPERATOR - {'nodes.restart'}))
                self.assertEqual(set(self.service.profile(state,'viewer')['permissions']), READ_ACCESS)
            self.assertEqual(set(self.service.access('viewer',self.principal)['permissions']),
                             {'firmware.install','gateway.configure','updates.gateway'})

    def test_audit_and_recheck_after_revocation_including_scheduled_install(self):
        values = dict(profileId='viewer', username='viewer', email='vega@example.invalid', mobile='+34600000000')
        for revision, decision in enumerate(('allow', 'deny'), 1):
            values['overrides'] = {'updates.install':decision}
            self.service.mutate('admin_a', self.principal, 'edit', dict(revision=revision, data=values), 'viewer')
            check = lambda: self.service.scheduled_administrator('viewer','gateway', self.principal.deployment_id)
            if decision == 'allow':
                check()
            else:
                self.code('user_operation_forbidden', check)
        with self.store.connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM management_audit WHERE action='permissions_changed' "
                                          "AND actor='admin_a' AND target='viewer'").fetchone()[0], 2)
        self.provider.active['viewer'] = [dict(id='viewer-session')]
        self.code('user_administration_required', lambda: self.service.mutate('viewer',self.principal,'edit',
                  dict(revision=3, data=dict(values,profileId='administrator')), 'viewer'))

    def enrollment(self, delivery, *, late=False, failure=False):
        original = self.provider.call
        sent = self.provider.email = Mock(side_effect=ApiError(502,'user_email_delivery_failed') if failure else None)
        self.provider.email_available = lambda client: True
        submitted = []
        def call_provider(path, method='GET', data=None, expected=(), params=None):
            if path == '/users':
                if method=='GET':
                    return [u for u in self.provider.users() if u['username']==params['username'].lower()]
                submitted.append(method)
                self.provider.people['created'] = dict(data, username=data['username'].lower(), id='created')
                self.provider.active['created'] = []
                self.provider.mapping['created'] = set()
                return {'id':'created'}
            if path.endswith('/reset-password'):
                return
            return original(path,method,data,expected)
        self.provider.call = call_provider
        payload = dict(revision=1,requestId=str(uuid.uuid4()),data=dict(username='VegaClara', name='Turno',
                    email='alta@example.invalid',mobile='+34600000000',profileId='viewer',delivery=delivery))
        if delivery == 'manual':
            payload['data']['password'] = secrets.token_urlsafe(16)
        def run(operation, actor='admin_a'):
            data = payload if operation=='create' else dict(payload, data={})
            return self.service.mutate(actor,self.principal,operation,data)
        self.assertTrue(run('create_status')['creationPending'])
        before = self.provider.users()
        with patch.object(self.provider,'users',return_value=before) if late else patch.object(
                self.provider,'users', wraps=self.provider.users):
            initial = run('create')
        self.assertEqual(initial['createdAccountId'], 'created')
        self.assertEqual(any(a['id']=='created' for a in initial['accounts']), not late)
        for op in ('create_status','create'):
            response = run(op)
            row = next(a for a in response['accounts'] if a['id']==response['createdAccountId'])
            self.assertEqual(row['username'],'vegaclara')
            self.assertEqual(row['initialDelivery'],'manual' if delivery=='manual' else 'failed' if failure else 'sent')
            self.assertEqual(response['revision'],2)
        self.code('user_request_conflict',lambda: run('create_status','admin_b'))
        self.code('user_administration_required',lambda: run('create_status','viewer'))
        self.assertEqual(sent.call_count, int(delivery=='email'))
        if failure:
            sent.side_effect = None
            result = self.service.mutate('admin_a', self.principal,'invitation',dict(revision=2,data={}), 'created')
            self.assertEqual(next(a for a in result['accounts'] if a['id']=='created')['initialDelivery'],'sent')
            self.assertEqual(sent.call_count,2)
        self.assertEqual(submitted,['POST'])

    def test_creation_normalized_username_late_directory_and_replay(self):
        self.enrollment('manual',late=True)

    def test_creation_sent_once(self):
        self.enrollment('email')

    def test_creation_failed_delivery_resends_only_the_link(self):
        self.enrollment('email',failure=True)

    def test_temporary_password_uses_the_initial_account_limits(self):
        for size in (12, 256):
            value = '🔐' * size
            self.assertEqual(password(value), value)
        for value in ('', '🔐' * 11, '🔐' * 257, '🔐' * 12 + '\t'):
            with self.assertRaises(ApiError):
                password(value)

    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(); self.addCleanup(self.folder.cleanup)
        self.store=UserStore(Path(self.folder.name)/'users.sqlite')
        self.provider = Provider()
        self.revoke_access = Mock()
        self.service = UserManagement(self.provider, self.store, revoke_access=self.revoke_access)
        self.principal=SimpleNamespace(deployment_id='test-deployment')
    def code(self,expected,action):
        with self.assertRaises(ApiError) as result: action()
        self.assertEqual(result.exception.detail,expected)
    def delete(self, subject='viewer', *, actor='admin_b', revision=1, username=None, request_id=None):
        data = dict(username=subject if username is None else username)
        payload = dict(data=data, revision=revision, requestId=request_id or str(uuid.uuid4()))
        return self.service.mutate(actor, self.principal, 'delete', payload, subject)

    def test_policy_waits_for_existing_reader_before_changing_roles_and_sessions(self):
        policy = dict(defaults()[1], twoFactorRequired=True)
        change = lambda: self.service.mutate('admin_a', self.principal, 'policy', dict(revision=1, data=policy))
        sessions = deepcopy(self.provider.active)
        roles = deepcopy(self.provider.mapping)
        with self.store.connection() as reader:
            reader.execute('BEGIN')
            self.assertEqual(self.store.state(reader)['revision'], 1)
            with patch.object(UserStore, '_WRITE_ATTEMPTS', 1):
                self.code('user_store_unavailable', change)
            self.assertEqual((self.provider.active, self.provider.mapping), (sessions, roles))
            self.assertEqual(self.store.state(reader)['revision'], 1)
            with patch('api.user_store.time.sleep', side_effect=lambda delay: reader.rollback()) as release:
                self.assertEqual(change()['revision'], 2)
            release.assert_called_once()
            self.assertEqual(self.store.state(reader)['policy'], policy)
            self.assertEqual(reader.execute('SELECT count(*) FROM management_audit').fetchone()[0], 1)
        self.assertIn(FACTOR_ROLE, self.provider.mapping['viewer'])
        self.assertFalse(any(self.provider.active.values()))

    def change_authority(self, operation='policy', actor='admin_a'):
        if operation == 'policy':
            data, subject = dict(defaults()[1], twoFactorRequired=True), None
        else:
            data, subject = dict(defaults()[0][2], twoFactorRequired=True, permissions=['controls.write']), 'viewer'
        return self.service.mutate(actor, self.principal, operation, dict(revision=1, data=data), subject)

    def restart_management(self):
        self.store = UserStore(self.store.filename)
        self.service = UserManagement(self.provider, self.store, revoke_access=self.revoke_access)

    def check_authority(self, operation, pending):
        with self.store.connection() as conn:
            state = self.store.state(conn, allow_pending=True)
            self.assertEqual('pending' in state, pending)
            self.assertEqual(state['revision'], 2)
            self.assertEqual([r[0] for r in conn.execute('SELECT action FROM management_audit')], [operation])

    def test_authority_commit_failure_never_changes_roles_or_ends_sessions(self):
        original = sqlite3.connect

        class RejectCommit(sqlite3.Connection):
            def commit(connection):
                error = sqlite3.OperationalError()
                error.sqlite_errorcode = sqlite3.SQLITE_IOERR
                raise error

        for operation in ('policy', 'profile_update'):
            with self.subTest(operation=operation), patch.object(self.provider, 'set_role') as roles, \
                    patch.object(self.provider, 'logout') as logout, \
                    patch('api.user_store.sqlite3.connect', side_effect=lambda *a, **k: original(
                        *a, factory=RejectCommit, **k)):
                self.code('user_store_unavailable', lambda: self.change_authority(operation))
                roles.assert_not_called()
                logout.assert_not_called()
            self.restart_management()
            with self.store.connection() as conn:
                self.assertEqual(self.store.state(conn)['revision'], 1)
                self.assertEqual(conn.execute('SELECT count(*) FROM management_audit').fetchone()[0], 0)

    def test_pending_profile_denies_access_and_rechecks_admin_after_restart(self):
        with patch.object(self.provider, 'set_role', side_effect=ApiError(503, 'user_provider_unavailable')):
            self.code('user_provider_unavailable', lambda: self.change_authority('profile_update'))
        self.restart_management()
        self.check_authority('profile_update', True)
        with patch.object(self.provider, 'logout', wraps=self.provider.logout) as logout:
            self.code('user_factor_policy_unsynchronized', lambda: self.service.access('viewer', self.principal))
            self.code('user_store_unavailable', lambda: self.service.scheduled_administrator(
                'admin_b', 'gateway', self.principal.deployment_id))
            self.provider.active['admin_a'] = []
            self.code('user_session_revoked', self.change_authority)
            logout.assert_not_called()
            self.code('user_session_revoked', lambda: self.change_authority(actor='admin_b'))
            self.assertEqual(logout.call_args_list, [call('admin_b'), call('viewer')])
        self.assertIn(FACTOR_ROLE, self.provider.mapping['viewer'])
        self.check_authority('profile_update', False)
        self.provider.active['viewer'] = [dict(id='viewer-session')]
        self.assertEqual(self.service.access('viewer', self.principal)['permissions'], ['controls.write'])

    def test_lost_role_response_is_recovered_once_for_the_same_issuer(self):
        assign = self.provider.set_role

        def interrupted(*args):
            assign(*args)
            raise ApiError(503, 'user_provider_unavailable')

        with patch.object(self.provider, 'set_role', side_effect=interrupted) as role:
            self.code('user_provider_unavailable', self.change_authority)
            self.restart_management()
            with patch.object(self.provider.settings, 'issuer', 'https://other.invalid'):
                self.code('user_store_unavailable', lambda: self.service.read('admin_b', self.principal))
            self.check_authority('policy', True)
            self.assertTrue(all(self.provider.active.values()))
            self.code('user_session_revoked', lambda: self.service.read('admin_b', self.principal))
            role.assert_called_once_with('viewer', FACTOR_ROLE, True)
        self.check_authority('policy', False)
        self.assertFalse(any(self.provider.active.values()))

    def test_unconfirmed_logout_does_not_close_a_replacement_session(self):
        close = self.provider.logout

        def interrupted(subject):
            close(subject)
            raise ApiError(503, 'user_provider_unavailable')

        with patch.object(self.provider, 'logout', side_effect=interrupted) as first:
            self.code('user_provider_unavailable', self.change_authority)
            first.assert_called_once_with('admin_a')
        self.restart_management()
        self.check_authority('policy', True)
        self.provider.active['admin_a'] = [dict(id='new-session')]
        verify = self.provider.verify
        with patch.object(self.provider, 'verify', side_effect=lambda *a: dict(verify(*a), sid='new-session')), \
                patch.object(self.provider, 'logout', wraps=close) as logout:
            for _ in range(2):
                self.assertEqual(self.service.access('admin_a', self.principal)['revision'], 2)
            self.assertEqual(logout.call_args_list, [call('admin_b'), call('viewer')])
            self.code('user_revision_conflict', self.change_authority)
        self.assertEqual(self.provider.active['admin_a'], [dict(id='new-session')])
        self.check_authority('policy', False)

    def test_unprivileged_request_cannot_start_or_recover_authority_changes(self):
        with patch.object(self.provider, 'users', side_effect=ApiError(503, 'user_provider_unavailable')) as users:
            self.code('user_administration_required', lambda: self.change_authority(actor='viewer'))
            users.assert_not_called()
            self.code('user_provider_unavailable', self.change_authority)
            self.provider.mapping['viewer'].add(FACTOR_ROLE)
            self.code('user_store_unavailable', lambda: self.service.access('viewer', self.principal))
            users.assert_called_once()
        self.check_authority('policy', True)

    def test_read_refuses_permissions_superseded_during_session_lookup(self):
        sessions = self.provider.sessions

        def change_during_lookup(subject):
            if subject == 'viewer':
                with patch.object(self.provider, 'users', side_effect=ApiError(503, 'user_provider_unavailable')):
                    self.code('user_provider_unavailable', lambda: self.change_authority('profile_update'))
            return sessions(subject)

        with patch.object(self.provider, 'sessions', side_effect=change_during_lookup):
            self.code('user_revision_conflict', lambda: self.service.access('viewer', self.principal))
        self.check_authority('profile_update', True)

    def test_concurrent_recovery_does_not_repeat_logout_or_apply_a_second_operation(self):
        with patch.object(self.provider, 'users', side_effect=ApiError(503, 'user_provider_unavailable')):
            self.code('user_provider_unavailable', self.change_authority)
        self.restart_management()
        ready = threading.Barrier(2)
        authorize = self.service.authority

        def simultaneous(*args):
            result = authorize(*args)
            if 'pending' in result['state']:
                ready.wait(timeout=5)
            return result

        def access(actor):
            self.code('user_session_revoked', lambda: self.service.access(actor, self.principal))

        with patch.object(self.service, 'authority', side_effect=simultaneous), \
                patch.object(self.provider, 'logout', wraps=self.provider.logout) as logout, \
                patch.object(self.provider, 'set_role', wraps=self.provider.set_role) as role, \
                ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(access, ('admin_a', 'admin_b')))
        self.assertCountEqual([c.args[0] for c in logout.call_args_list], self.provider.people)
        role.assert_called_once_with('viewer', FACTOR_ROLE, True)
        self.check_authority('policy', False)

    def test_provider_confirmation_is_required_before_granting_new_permissions(self):
        with patch.object(self.provider, 'set_role'), patch.object(self.provider, 'logout') as logout:
            self.code('user_provider_unavailable', lambda: self.change_authority('profile_update'))
            logout.assert_not_called()
        self.restart_management()
        with patch.object(self.provider, 'logout'):
            self.code('user_provider_unavailable', lambda: self.service.access('admin_b', self.principal))
        self.code('user_store_unavailable', lambda: self.service.access('viewer', self.principal))
        self.check_authority('profile_update', True)
        self.code('user_session_revoked', lambda: self.service.access('admin_b', self.principal))
        self.check_authority('profile_update', False)

    def test_profile_does_not_remove_factor_from_an_inconsistent_administrator(self):
        with self.store.connection(write=True) as conn:
            self.store.save(conn, 'admin_a', self.store.metadata(conn, 'viewer'))
        data = dict(defaults()[0][2], twoFactorRequired=False)
        self.service.mutate('admin_b', self.principal, 'profile_update', dict(data=data, revision=1), 'viewer')
        self.assertIn(FACTOR_ROLE, self.provider.mapping['admin_a'])
        self.assertIn(ADMIN_ROLE, self.provider.mapping['admin_a'])
        self.provider.active['admin_a'] = [dict(id='admin_a-session')]
        self.code('user_authority_inconsistent', lambda: self.service.access('admin_a', self.principal))

    def test_policy_does_not_restore_removed_roles(self):
        self.provider.mapping['viewer'].clear()
        result = self.change_authority()
        self.assertEqual(result, dict(requiresLogin=True, revision=2))
        self.assertEqual(self.provider.mapping['viewer'], set())
        self.code('user_session_revoked', lambda: self.service.access('viewer', self.principal))

    def test_deletion_protection_is_private_and_requires_the_initial_identity(self):
        for actor in ('admin_b', 'viewer'):
            account = self.service.read(actor, self.principal)
            self.assertNotIn('deletionProtection', account['accounts'][0])
            self.assertNotIn('pendingAccountCleanup', account)
        directory = self.service.read('admin_b', self.principal, True)
        self.assertEqual({row['id']: row['deletionProtection'] for row in directory['accounts']},
                         {'admin_a': 'initial', 'admin_b': 'self', 'viewer': None})
        for initial in (None, '', 'not-in-directory'):
            self.provider.settings.initial_admin_id = initial
            directory = self.service.read('admin_b', self.principal, True)
            self.assertTrue(all(row['deletionProtection'] == 'unavailable' for row in directory['accounts']))
            self.code('user_deletion_unavailable', self.delete)
        self.assertTrue(self.provider.people['viewer']['enabled'])

    def test_revocation_failure_keeps_the_account_disabled_until_a_confirmed_retry(self):
        request = str(uuid.uuid4())
        self.revoke_access.side_effect = [ApiError(503, 'external_mcp_unavailable'), None]
        self.code('external_mcp_unavailable', lambda: self.delete(request_id=request))
        self.assertFalse(self.provider.people['viewer']['enabled'])
        with self.store.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM account_cleanup').fetchone()[0], 0)
        self.delete(request_id=request)
        self.delete(request_id=request)
        expected = call(self.principal.deployment_id, self.provider.settings.issuer, 'viewer')
        self.assertEqual(self.revoke_access.call_args_list, [expected, expected])
        self.assertNotIn('viewer', self.provider.people)

    def test_delete_is_unavailable_without_revocation(self):
        self.service = UserManagement(self.provider, self.store)
        self.code('user_deletion_unavailable', self.delete)
        self.assertTrue(self.provider.people['viewer']['enabled'])

    def test_delete_requires_an_authorized_actor_exact_confirmation_and_current_revision(self):
        self.code('user_administration_required', lambda: self.delete(actor='viewer'))
        self.code('user_self_delete_forbidden', lambda: self.delete('admin_b'))
        self.code('user_initial_administrator', lambda: self.delete('admin_a'))
        self.code('user_username_mismatch', lambda: self.delete(username='Viewer'))
        self.code('user_username_invalid', lambda: self.delete(username='viewer '))
        self.code('user_revision_conflict', lambda: self.delete(revision=True))
        self.code('user_revision_conflict', lambda: self.delete(revision=2))
        self.code('user_request_identifier_required', lambda: self.delete(request_id='bad'))
        self.code('user_record_missing', lambda: self.delete('absent'))
        self.provider.people['viewer']['serviceAccountClientId'] = 'client'
        self.code('user_record_missing', self.delete)
        with self.store.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM account_deletions').fetchone()[0], 0)
        self.assertTrue(self.provider.people['viewer']['enabled'])

    def test_delete_checks_last_administrator_and_rechecks_after_persisting_intent(self):
        original = self.provider.users
        def changed():
            return [row for row in original() if row['id'] != 'admin_a']
        with patch.object(self.provider, 'users', side_effect=[original(), changed()]):
            self.code('user_deletion_unavailable', self.delete)
        self.assertTrue(self.provider.people['viewer']['enabled'])
        self.provider.settings.initial_admin_id = 'viewer'
        with patch.object(self.provider, 'users', side_effect=changed):
            self.code('user_last_administrator', lambda: self.delete('admin_b', actor='admin_a'))
        self.assertTrue(self.provider.people['admin_b']['enabled'])

    def test_delete_removes_only_target_and_replay_cannot_touch_a_new_account(self):
        for subject in ('admin_a', 'viewer'):
            with self.store.connection(write=True) as conn:
                metadata = self.store.metadata(conn, subject, subject == 'admin_a')
                self.store.save(conn, subject, dict(metadata, photo='private'))
        request = str(uuid.uuid4())
        result = self.delete(request_id=request)
        self.assertEqual((result['revision'], result['pendingAccountCleanup']), (2, 1))
        self.assertEqual({row['id'] for row in result['accounts']}, {'admin_a', 'admin_b'})
        self.assertFalse(self.provider.active['viewer'])
        self.code('user_session_revoked', lambda: self.service.read('viewer', self.principal))
        self.provider.people['other'] = dict(id='other', username='viewer', enabled=True)
        self.provider.mapping['other'] = {USER_ROLE}
        self.provider.active['other'] = []
        self.assertEqual(self.delete(request_id=request)['revision'], 2)
        self.assertTrue(self.provider.people['other']['enabled'])
        self.code('user_request_conflict', lambda: self.delete('other', username='viewer', request_id=request))
        self.code('user_request_conflict', lambda: self.delete(username='other', request_id=request))
        with self.store.connection() as conn:
            self.assertEqual([tuple(r) for r in conn.execute('SELECT subject,photo FROM user_metadata')],
                             [('admin_a', 'private')])
            self.assertEqual([tuple(r) for r in conn.execute('SELECT actor,action,target FROM management_audit')],
                             [('admin_b', 'delete', 'viewer')])

    def test_deletion_resumes_after_logout_or_lost_keycloak_response(self):
        request = str(uuid.uuid4())
        original = self.provider.call
        effects = []
        def interrupted(path, method='GET', data=None, expected=()):
            if method == 'GET':
                return original(path)
            effects.append(method)
            if method == 'DELETE' and effects.count(method) == 1:
                raise ApiError(503, 'user_provider_unavailable')
            original(path, method, data, expected)
            if method == 'DELETE':
                raise ApiError(503, 'user_provider_unavailable')
        with patch.object(self.provider, 'call', side_effect=interrupted), \
                patch.object(self.provider, 'logout', wraps=self.provider.logout) as logout:
            for _ in range(2):
                self.code('user_provider_unavailable', lambda: self.delete(request_id=request))
                self.service = UserManagement(self.provider, UserStore(self.store.filename), revoke_access=self.revoke_access)
                with self.store.connection() as conn:
                    self.assertEqual(conn.execute('SELECT count(*) FROM account_cleanup').fetchone()[0], 0)
            result = self.delete(request_id=request)
            self.assertEqual((result['revision'], result['pendingAccountCleanup']), (2, 1))
            self.assertEqual(effects, ['PUT', 'DELETE', 'DELETE'])
            logout.assert_called_once_with('viewer')

    def test_lost_local_commit_is_reconciled_without_another_remote_delete(self):
        original = self.store.complete_deletion
        def interrupted(conn, intent):
            original(conn, intent)
            raise ApiError(503, 'user_store_unavailable')
        with patch.object(self.store, 'complete_deletion', side_effect=interrupted):
            self.code('user_store_unavailable', self.delete)
        self.assertNotIn('viewer', self.provider.people)
        self.service = UserManagement(self.provider, UserStore(self.store.filename), revoke_access=self.revoke_access)
        for _ in range(2):
            result = self.service.read('admin_b', self.principal, True)
            self.assertEqual((result['revision'], result['pendingAccountCleanup']), (2, 1))

    def test_failed_logout_keeps_account_disabled_and_retries_before_delete(self):
        request = str(uuid.uuid4())
        with patch.object(self.provider, 'logout', side_effect=ApiError(503, 'user_provider_unavailable')):
            self.code('user_provider_unavailable', lambda: self.delete(request_id=request))
        self.assertFalse(self.provider.people['viewer']['enabled'])
        self.code('user_session_revoked', lambda: self.service.read('viewer', self.principal))
        self.service = UserManagement(self.provider, UserStore(self.store.filename), revoke_access=self.revoke_access)
        self.assertEqual(self.delete(request_id=request)['revision'], 2)
        self.assertEqual(self.provider.active['viewer'], [])

    def test_simultaneous_replays_commit_only_one_deletion(self):
        request = str(uuid.uuid4())
        gate = threading.Barrier(2)
        def run():
            gate.wait()
            return self.delete(request_id=request)['revision']
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(run) for _ in range(2)]
            self.assertEqual([job.result() for job in jobs], [2, 2])
        with self.store.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM management_audit').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT count(*) FROM account_cleanup').fetchone()[0], 1)

    def test_cleanup_is_bounded_and_only_for_a_bound_gateway(self):
        gateway = SimpleNamespace(purpose='gateway_api', deployment_id=self.principal.deployment_id)
        with self.store.connection(write=True) as conn:
            conn.executemany('INSERT INTO account_cleanup VALUES(?,?,?,?)',
                             [(str(uuid.uuid4()), self.provider.settings.issuer, gateway.deployment_id, str(i))
                              for i in range(101)])
        jobs = self.service.cleanup(gateway)['pending']
        self.assertEqual([job['subject'] for job in jobs], [str(i) for i in range(100)])
        self.service.cleanup(gateway, jobs[0]['id'])
        self.assertEqual(self.service.cleanup(gateway)['pending'][-1]['subject'], '100')
        gateway.purpose = 'gateway_mqtt'
        self.code('permission_denied', lambda: self.service.cleanup(gateway))
        self.code('permission_denied', lambda: self.service.cleanup(gateway, jobs[1]['id']))

    def test_profile_and_directory_only_fetch_each_users_roles_and_sessions_once(self):
        for directory in (False, True):
            with self.subTest(directory=directory), \
                    patch.object(self.provider, 'roles', wraps=self.provider.roles) as roles, \
                    patch.object(self.provider, 'sessions', wraps=self.provider.sessions) as sessions:
                result = self.service.read('admin_a', self.principal, directory)
                expected = sorted(self.provider.people) if directory else ['admin_a']
                for method in (roles, sessions):
                    self.assertEqual(sorted(call.args[0] for call in method.call_args_list), expected)
                self.assertTrue(result['canManage'])
                self.assertTrue(all(row['sessions'] == 1 for row in result['accounts']))
        self.provider.logout('admin_a')
        self.code('user_session_revoked', lambda: self.service.read('admin_a', self.principal))

    def test_access_preserves_permissions_without_loading_account_details(self):
        expected = self.service.read('admin_a', self.principal)
        with patch.object(self.provider, 'credentials', side_effect=AssertionError('credentials_not_needed')), \
                patch.object(self.provider, 'email_available', side_effect=AssertionError('smtp_not_needed')), \
                patch.object(self.provider, 'users', side_effect=AssertionError('directory_not_needed')), \
                patch.object(self.provider, 'roles', wraps=self.provider.roles) as roles, \
                patch.object(self.provider, 'sessions', wraps=self.provider.sessions) as sessions, \
                patch.object(self.provider, 'call', wraps=self.provider.call) as calls:
            result = self.service.access('admin_a', self.principal)
        self.assertEqual(set(result), {'revision', 'canManage', 'permissions', 'policy'})
        self.assertEqual(result['permissions'], expected['permissions'])
        self.assertTrue(result['canManage'])
        self.assertEqual(result['policy']['idleMinutes'], expected['policy']['idleMinutes'])
        self.assertEqual((roles.call_count, sessions.call_count, calls.call_count), (1, 1, 1))

    def test_access_rechecks_permissions_and_central_revocation_each_time(self):
        self.assertEqual(self.service.access('viewer', self.principal)['permissions'], sorted(READ_ACCESS))
        with self.store.connection(write=True) as conn:
            metadata = self.store.metadata(conn, 'viewer')
            metadata['overrides'] = {'controls.write': 'allow'}
            self.store.save(conn, 'viewer', metadata)
        self.assertIn('controls.write', self.service.access('viewer', self.principal)['permissions'])
        self.provider.logout('viewer')
        self.code('user_session_revoked', lambda: self.service.access('viewer', self.principal))

    def test_verify_email_uses_saved_own_address_and_reports_provider_state(self):
        account = self.provider.people['viewer']
        account['email'] = 'viewer@example.invalid'
        request = {'revision': 1, 'data': {}}
        with patch.object(self.provider, 'email_available', return_value=True), \
                patch.object(self.provider, 'email', create=True) as send:
            result = self.service.mutate('viewer', self.principal, 'verify_email', request, 'admin_a')
            send.assert_called_once_with('viewer', 'gateway', ['VERIFY_EMAIL'], account['email'])
            self.assertIs(result['accounts'][0]['emailVerified'], False)
            request['revision'] = result['revision']
            self.code('user_email_verification_rate_limited',
                      lambda: self.service.mutate('viewer', self.principal, 'verify_email', request))
            account['emailVerified'] = True
            self.assertIs(self.service.read('viewer', self.principal)['accounts'][0]['emailVerified'], True)
            self.code('user_email_already_verified',
                      lambda: self.service.mutate('viewer', self.principal, 'verify_email', request))
            send.assert_called_once()

    def test_email_recovery_requires_a_verified_managed_address(self):
        principal = SimpleNamespace(deployment_id='test-deployment', purpose='gateway_api')
        account = self.provider.people['viewer']
        account['email'] = 'viewer@example.invalid'
        request = {'clientId': 'gateway', 'email': account['email'], 'bucket': 'test-origin'}
        binding = SimpleNamespace(gateway_clients={'gateway': {'deployment_id': principal.deployment_id}})
        with patch.object(self.provider, 'settings', binding, create=True), \
                patch.object(self.provider, 'email_available', return_value=True), \
                patch.object(self.provider, 'call', return_value=[account]), \
                patch.object(self.provider, 'email', create=True) as send:
            self.service.recover(principal, request)
            send.assert_not_called()
            account['emailVerified'] = True
            self.service.recover(principal, request)
            send.assert_called_once_with('viewer', 'gateway', ['UPDATE_PASSWORD'], account['email'])

    def test_parallel_admin_disabling_never_removes_both(self):
        gate=threading.Barrier(2)
        def run(actor,target):
            gate.wait()
            try:
                self.service.mutate(actor,self.principal,'state',{'revision':1,'data':{'enabled':False}},target)
                return 'saved'
            except ApiError as error: return error.detail
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(run,'admin_a','admin_b'),pool.submit(run,'admin_b','admin_a')]
            results=[f.result() for f in futures]
        self.assertEqual(results.count('saved'),1)
        self.assertEqual(sum(p['enabled'] for key,p in self.provider.people.items() if key.startswith('admin')),1)
    def test_non_admin_cannot_change_profiles(self):
        self.code('user_administration_required',lambda:self.service.mutate('viewer',self.principal,'profile_create',{'revision':1,'data':{}}))
    def test_own_data_rejects_privilege_fields(self):
        self.code('user_request_invalid',lambda:self.service.mutate('viewer',self.principal,'account',{'revision':1,'data':{'profileId':'administrator'}}))
    def test_roles_and_metadata_must_agree(self):
        with self.store.connection(write=True) as conn:
            data=self.store.metadata(conn,'viewer');data['profileId']='administrator';self.store.save(conn,'viewer',data)
        self.code('user_authority_inconsistent',lambda:self.service.read('viewer',self.principal))
    def test_policy_cannot_be_bypassed_with_missing_factor_role(self):
        with self.store.connection(write=True) as conn:
            data=self.store.metadata(conn,'viewer');data['factorRequirement']='required';self.store.save(conn,'viewer',data)
        self.code('user_factor_policy_unsynchronized',lambda:self.service.read('viewer',self.principal))
    def test_disabled_user_is_rejected(self):
        self.provider.people['viewer']['enabled']=False
        self.code('user_session_revoked',lambda:self.service.read('viewer',self.principal))
    def test_stale_revision_does_not_mutate_provider(self):
        self.code('user_revision_conflict',lambda:self.service.mutate('admin_a',self.principal,'state',{'revision':0,'data':{'enabled':False}},'viewer'))
        self.assertTrue(self.provider.people['viewer']['enabled'])
    def test_policy_and_overrides_are_separate(self):
        profiles,policy=defaults(); viewer=profiles[2]
        self.assertEqual(effective_permissions(viewer,{'users.manage':'allow','firmware.install':'allow','readings.view':'deny'}),
                         sorted(READ_ACCESS - {'readings.view','data.export'} | {'firmware.install'}))
        self.assertTrue(requires_factor(viewer,{'factorRequirement':'required'},policy))
        self.assertTrue(requires_factor(profiles[0],{},policy))
    def test_photo_is_decoded_and_normalized(self):
        image=BytesIO();Image.new('RGB',(700,200)).save(image,'JPEG')
        encoded=validate.photo('data:image/jpeg;base64,'+base64.b64encode(image.getvalue()).decode())
        decoded=Image.open(BytesIO(base64.b64decode(encoded.split(',')[1])))
        self.assertEqual(decoded.format,'PNG');self.assertEqual(decoded.width,512)
        self.code('user_photo_invalid',lambda:validate.photo('data:image/png;base64,'+base64.b64encode(b'not image').decode()))
    def test_contact_and_session_inputs_are_closed(self):
        for value in (None,[],{},'',False):
            self.code('user_preferences_invalid',lambda:validate.preferences({'theme':'dark','timezone':value}))
        self.code('user_session_policy_invalid',lambda:validate.policy({'twoFactorRequired':False,'idleMinutes':61,'maximumHours':1}))
        self.code('user_mobile_invalid',lambda:validate.contacts({'name':'','email':'a@example.invalid','mobile':'123'}))
    def test_no_secrets_in_audit(self):
        self.service.mutate('viewer',self.principal,'preferences',{'revision':1,'data':{'theme':'dark','timezone':'UTC'}})
        with self.store.connection() as conn:
            rows=[dict(r) for r in conn.execute('SELECT * FROM management_audit')]
        self.assertEqual(set(rows[0]),{'id','occurred_at','actor','action','target','deployment_id'})
        self.assertEqual(rows[0]['deployment_id'], self.principal.deployment_id)
    def test_assigned_profile_cannot_be_deleted(self):
        self.code('user_profile_assigned',lambda:self.service.mutate('admin_a',self.principal,'profile_delete',{'revision':1,'data':{}},'viewer'))

    def test_profile_form_contract_and_malformed_payload(self):
        for value in (None,[],False):
            self.code('user_request_invalid',lambda:self.service.mutate('admin_a',self.principal,'profile_create',{'revision':1,'data':value}))
        result=self.service.mutate('admin_a',self.principal,'profile_create',{'revision':1,'data':dict(id='client-draft',label='Custom',administrator=False,permissions=['readings.view'],twoFactorRequired=False)})
        self.assertEqual(result['profiles'][-1]['label'],'Custom')
        self.assertNotEqual(result['profiles'][-1]['id'],'client-draft')

    def test_login_lock_queries_only_the_selected_managed_human(self):
        read = lambda subject: self.service.login_lock('admin_a', self.principal, subject)
        self.provider.login_locks['viewer'] = int(time.time()) + 60
        with patch.object(self.provider, 'users', side_effect=AssertionError('directory_not_needed')), \
                patch.object(self.provider, 'login_failure', wraps=self.provider.login_failure) as status:
            self.assertEqual(read('viewer'), {'state':'temporary', 'until':self.provider.login_locks['viewer'],
                                              'can_unlock':True})
        status.assert_called_once_with('viewer')
        self.assertEqual(read('admin_a'), {'state': 'clear', 'until': None, 'can_unlock': False})
        self.provider.login_locks['admin_a'] = int(time.time()) + 60
        self.assertEqual(read('admin_a'), {'state': 'temporary', 'until': self.provider.login_locks['admin_a'],
                                          'can_unlock': False})
        self.code('user_administration_required', lambda: self.service.login_lock('viewer', self.principal, 'admin_b'))
        self.provider.people['viewer']['serviceAccountClientId'] = 'service'
        self.code('user_record_missing', lambda: read('viewer'))
        self.provider.people['viewer'].pop('serviceAccountClientId')
        self.provider.mapping['viewer'].clear()
        self.code('user_record_missing', lambda: read('viewer'))

    def test_login_lock_distinguishes_off_clear_disabled_permanent_and_unavailable(self):
        def state(expected):
            self.assertEqual(self.service.login_lock('admin_a', self.principal, 'viewer'),
                             {'state':expected, 'until':None, 'can_unlock':False})

        self.provider.login_protection = False
        state('unprotected')
        self.provider.login_protection = True
        state('clear')
        self.provider.login_locks['viewer'] = int(time.time()) - 1
        state('clear')
        self.provider.people['viewer']['enabled'] = False
        state('unavailable')
        self.provider.login_locks['viewer'] = 2**63 - 1
        state('permanent')
        self.provider.login_locks.clear()
        self.provider.people['viewer']['attributes'] = {'disabledReason':['permanentLockout']}
        state('permanent')
        self.provider.people['viewer'].update(enabled=True, attributes={}, federationLink='identity-storage')
        state('unavailable')
        self.provider.people['viewer'].pop('federationLink')
        with patch.object(self.provider, 'login_failure', side_effect=ApiError(503, 'user_provider_unavailable')):
            state('unavailable')

    def test_unlock_only_clears_selected_temporary_lock_and_records_audit(self):
        until = int(time.time()) + 60
        self.provider.login_locks.update(viewer=until, admin_b=until)
        previous_people = deepcopy(self.provider.people)
        previous_sessions = deepcopy(self.provider.active)
        result = self.service.mutate('admin_a', self.principal, 'unlock', {'revision':1, 'data':{}}, 'viewer')
        self.assertEqual(result['revision'], 2)
        self.assertEqual(self.provider.login_locks, {'admin_b':until})
        self.assertEqual(self.provider.login_unlocks, ['viewer'])
        self.assertEqual(self.provider.people, previous_people)
        self.assertEqual(self.provider.active, previous_sessions)
        with self.store.connection() as conn:
            self.assertEqual(tuple(conn.execute('SELECT actor,action,target FROM management_audit').fetchone()),
                             ('admin_a', 'unlock', 'viewer'))

    def test_unlock_refuses_unauthorized_unknown_and_non_temporary_states(self):
        def unlock(actor='admin_a', subject='viewer', **payload):
            return self.service.mutate(actor, self.principal, 'unlock', {'revision':1, 'data':{}} | payload, subject)

        self.code('user_login_lock_self_forbidden', lambda: unlock(subject='admin_a'))
        self.code('user_administration_required', lambda: unlock(actor='viewer', subject='admin_b'))
        self.code('user_revision_conflict', lambda: unlock(revision=0))
        self.code('user_request_invalid', lambda: unlock(data={'enabled':True}))
        self.code('user_login_lock_not_temporary', unlock)
        self.provider.login_locks['viewer'] = 2**63 - 1
        self.code('user_login_lock_not_temporary', unlock)
        self.provider.login_locks['viewer'] = int(time.time()) + 60
        self.provider.people['viewer']['enabled'] = False
        self.code('user_login_lock_not_temporary', unlock)
        self.provider.people['viewer']['enabled'] = True
        with patch.object(self.provider, 'brute_force_protected', side_effect=ApiError(503, 'user_provider_unavailable')):
            self.code('user_login_lock_unavailable', unlock)
        self.assertEqual(self.provider.login_unlocks, [])

    def test_unlock_requires_post_delete_confirmation_and_refuses_disabled_race(self):
        until = int(time.time()) + 60
        self.provider.login_locks['viewer'] = until
        payload = {'revision':1, 'data':{}}
        unlock = lambda: self.service.mutate('admin_a', self.principal, 'unlock', payload, 'viewer')
        with patch.object(self.service, 'target', side_effect=[dict(id='viewer', enabled=True), {'enabled':False}]):
            self.code('user_login_lock_not_temporary', unlock)
        self.assertEqual(self.provider.login_unlocks, [])
        with patch.object(self.provider, 'clear_login_failure') as clear:
            self.code('user_login_unlock_unconfirmed', unlock)
        clear.assert_called_once_with('viewer')
        with self.store.connection() as conn:
            self.assertEqual(self.store.state(conn)['revision'], 1)
            self.assertIsNone(conn.execute('SELECT 1 FROM management_audit').fetchone())

    def test_profile_edit_and_redundant_activation_preserve_login_lock(self):
        until = int(time.time()) + 60
        contacts = {'name':'Cuenta de prueba', 'email':'fixture@example.invalid', 'mobile':'+34600100200'}
        self.provider.login_locks.update(viewer=until, admin_b=until)
        with patch.object(self.provider, 'call', wraps=self.provider.call) as request:
            self.service.mutate('admin_b', self.principal, 'account', {'revision':1, 'data':contacts})
            self.service.mutate('admin_a', self.principal, 'edit',
                {'revision':2, 'data':contacts | {'username':'viewer', 'profileId':'viewer'}}, 'viewer')
            self.service.mutate('admin_a', self.principal, 'state', {'revision':3, 'data':{'enabled':True}}, 'viewer')
        updates = [arguments.args for arguments in request.call_args_list
                   if len(arguments.args) > 1 and arguments.args[1] == 'PUT']
        self.assertEqual([update[0] for update in updates], ['/users/admin_b', '/users/viewer'])
        self.assertTrue(all('enabled' not in update[2] for update in updates))
        self.assertEqual(self.provider.login_locks, {'viewer':until, 'admin_b':until})


class KeycloakCreationTests(unittest.TestCase):
    def test_creation_uses_the_identifier_from_the_matching_realm(self):
        provider = object.__new__(KeycloakManagement)
        provider.realm = 'vega'
        provider.http = Mock()
        provider.access_token = Mock(return_value=secrets.token_urlsafe(16))
        for location, expected in [
            ('https://identity.test/admin/realms/vega/users/user-1', {'id': 'user-1'}),
            ('/users/user-2/', {'id': 'user-2'}),
            ('/admin/realms/another/users/user-1', None),
            ('/admin/realms/vega/users/user-1/sessions', None),
            ('', None),
        ]:
            with self.subTest(location=location):
                provider.http.request.return_value = SimpleNamespace(
                    status_code=201, headers={'location': location})
                self.assertEqual(provider.call('/users', 'POST', {}, expected=(201,)), expected)


class KeycloakLoginLockTests(unittest.TestCase):
    def test_native_protection_status_and_clear_use_existing_selected_user_permissions(self):
        provider = object.__new__(KeycloakManagement)
        path = '/attack-detection/brute-force/users/user-1'
        with patch.object(provider, 'call', side_effect=[
            {'bruteForceProtected':False}, {'bruteForceProtected':True},
            {'disabled':False, 'lastIPFailure':'private'}, {'disabled':True, 'failedLoginNotBefore':2**63 - 1},
            None, {'disabled':True, 'failedLoginNotBefore':'tomorrow'},
        ]) as request:
            self.assertFalse(provider.brute_force_protected())
            self.assertTrue(provider.brute_force_protected())
            self.assertIsNone(provider.login_failure('user-1'))
            self.assertEqual(provider.login_failure('user-1'), 2**63 - 1)
            provider.clear_login_failure('user-1')
            with self.assertRaises(ApiError) as malformed:
                provider.login_failure('user-1')
            self.assertEqual(malformed.exception.detail, 'user_provider_response_invalid')
            with self.assertRaises(ApiError):
                provider.clear_login_failure('../other')
        self.assertEqual(request.call_args_list, [call(), call(), call(path), call(path),
                                                 call(path, 'DELETE', expected=(204,)), call(path)])


if __name__=='__main__': unittest.main()
