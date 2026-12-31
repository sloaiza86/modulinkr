"""Administración humana delegada por el Gateway y autorizada en cada operación."""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from .errors import ApiError
from .user_policy import ADMIN_ROLE, USER_ROLE, FACTOR_ROLE, LOCKED, PERMISSION_GROUPS, effective_permissions, require_permissions, requires_factor
from . import user_validation as check


PERMANENT_LOCKOUT = 2**63 - 1
EMAIL_VERIFICATION_INTERVAL = 60


def login_lock_state(state, until=None):
    return dict(state=state, until=until, can_unlock=state == 'temporary')


class UserManagement:
    def __init__(self, provider, store, *, revoke_access=None):
        self.provider, self.store = provider, store
        self.revoke_access = revoke_access

    def actor(self, bearer, principal, conn, admin=False, *, resume=True, permissions=()):
        claims = self.provider.verify(bearer, principal)
        state = self.store.state(conn, allow_pending=resume)
        try:
            user = self.provider.call(self.provider.user_path(claims['sub']))
            roles = self.provider.roles(user['id'])
        except ApiError as error:
            if error.status_code == 404:
                raise ApiError(401, 'user_session_revoked') from None
            raise
        if (user['id'] != claims['sub'] or not user.get('enabled') or user.get('serviceAccountClientId')
                or not {ADMIN_ROLE, USER_ROLE} & roles):
            raise ApiError(401, 'user_session_revoked')
        sessions = self.provider.sessions(user['id'])
        if not any(s['id'] == claims['sid'] for s in sessions):
            raise ApiError(401, 'user_session_revoked')
        authority = self.authority(conn, user, roles, admin, state)
        if 'pending' in state:
            if not authority['profile']['administrator']:
                raise ApiError(503, 'user_store_unavailable')
            if conn.in_transaction:
                self.synchronize_pending(conn, state['revision'])
                if not conn.in_transaction:
                    self.store.begin_write(conn)
            else:
                with self.store.connection(write=True) as writer:
                    self.synchronize_pending(writer, state['revision'])
            # La sincronización puede haber cerrado la sesión que autorizó la recuperación.
            return self.actor(bearer, principal, conn, admin, resume=False, permissions=permissions)
        if permissions:
            require_permissions(authority, *permissions)
        return dict(claims=claims, deployment_id=principal.deployment_id, session_count=len(sessions),
                    permissions=effective_permissions(authority['profile'], authority['metadata']['overrides']), **authority)

    def scheduled_administrator(self, subject, client, deployment):
        binding = self.provider.settings.gateway_clients.get(client)
        if not binding or binding['deployment_id'] != deployment:
            raise ApiError(403, 'update_schedule_denied')
        user = self.target(subject)
        if user.get('id') != subject or user.get('enabled') is not True:
            raise ApiError(403, 'update_schedule_denied')
        roles = self.provider.roles(subject)
        if not {ADMIN_ROLE, USER_ROLE} & roles:
            raise ApiError(403, 'update_schedule_denied')
        with self.store.connection() as conn:
            authority = self.authority(conn, user, roles, False, self.store.state(conn))
            require_permissions(authority, 'updates.install')

    def authority(self, conn, user, roles, admin, state):
        metadata = self.store.metadata(conn, user['id'], ADMIN_ROLE in roles)
        profile = self.profile(state, metadata['profileId'])
        if profile['administrator'] != (ADMIN_ROLE in roles):
            raise ApiError(403, 'user_authority_inconsistent')
        if requires_factor(profile, metadata, state['policy']) and FACTOR_ROLE not in roles:
            raise ApiError(403, 'user_factor_policy_unsynchronized')
        if admin and not profile['administrator']:
            raise ApiError(403, 'user_administration_required')
        # Una lectura sin reserva puede coincidir con una modificación durante la consulta de la sesión.
        if not conn.in_transaction:
            self.store.expect(conn, state['revision'])
        return dict(user=user, metadata=metadata, profile=profile, state=state)

    @staticmethod
    def profile(state, identifier):
        profile = next((p for p in state['profiles'] if p['id'] == identifier), None)
        if profile is None:
            raise ApiError(409, 'user_profile_unknown')
        return profile

    @staticmethod
    def photo_url(subject, revision):
        return '/api/identity/users/' + subject + '/photo?revision=' + str(revision)

    @staticmethod
    def grants(conn, subject, profile, overrides):
        # El permiso anterior solo cubre la instalación inmediata del Gateway.
        permissions = effective_permissions(profile, overrides)
        if ('updates.install' not in permissions and {'firmware.install', 'gateway.configure'} <= set(permissions)
                and conn.execute('SELECT 1 FROM gateway_install_grants WHERE subject=?', (subject,)).fetchone()):
            permissions.append('updates.gateway')
        return permissions

    def account(self, conn, user, state, *, actor=None):
        subject = user['id']
        if actor is None:
            data = self.store.metadata(conn, subject, ADMIN_ROLE in self.provider.roles(subject))
            count = len(self.provider.sessions(subject))
        else:
            data = actor['metadata']
            count = actor['session_count']
        photo = self.photo_url(subject, state['revision']) if data.get('photo') else ''
        credentials = self.provider.credentials(subject)
        granted = self.grants(conn, subject, self.profile(state, data['profileId']), data['overrides'])
        return dict(data, effectivePermissions=granted, id=subject, username=user['username'],
                    name=' '.join(v for v in (user.get('firstName'), user.get('lastName')) if v),
                    email=user.get('email', ''), emailVerified=user.get('emailVerified') is True,
                    mobile=(user.get('attributes', {}).get('phone_number') or [''])[0],
                    enabled=bool(user.get('enabled')), photo=photo,
                    factorConfigured=any(c['type'] == 'otp' for c in credentials),
                    passwordChangeRequired='UPDATE_PASSWORD' in user.get('requiredActions', []),
                    sessions=count)

    def result(self, conn, actor, directory=False, *, after_change=False):
        # Solo la lectura puede usar los datos ya comprobados en esta misma petición.
        state = self.store.state(conn) if after_change else actor['state']
        data = self.account(conn, actor['user'], state, actor=None if after_change else actor)
        profile = self.profile(state, data['profileId'])
        can_manage = profile['administrator'] and (not after_change or ADMIN_ROLE in self.provider.roles(data['id']))
        accounts = [data]
        extra = {}
        if directory and can_manage:
            accounts = [data if user['id'] == data['id'] else self.account(conn, user, state)
                        for user in self.provider.users()]
            initial = self.initial_admin(accounts)
            admins = {row['id'] for row in accounts if row['enabled']
                      and self.profile(state, row['profileId'])['administrator']}
            for row in accounts:
                subject = row['id']
                row['deletionProtection'] = (
                    'unavailable' if not initial else 'initial' if subject == initial else
                    'last' if admins == {subject} else 'self' if subject == data['id'] else None)
            extra['pendingAccountCleanup'] = conn.execute(
                'SELECT count(DISTINCT subject) FROM account_cleanup WHERE issuer=?',
                (self.provider.settings.issuer,)).fetchone()[0]
        policy = dict(state['policy'],
                      emailDelivery='available' if self.provider.email_available(actor['claims']['azp']) else 'unavailable')
        return dict(revision=state['revision'], actorId=data['id'], accounts=accounts,
                    profiles=state['profiles'], policy=policy, canManage=can_manage,
                    permissions=data['effectivePermissions'],
                    lockedPermissions=sorted(LOCKED),
                    permissionGroups=[dict(id=name, permissions=list(values)) for name, values in PERMISSION_GROUPS], **extra)

    def access(self, bearer, principal):
        with self.store.connection() as conn:
            actor = self.actor(bearer, principal, conn)
            return dict(revision=actor['state']['revision'], canManage=actor['profile']['administrator'],
                        permissions=self.grants(conn, actor['user']['id'], actor['profile'], actor['metadata']['overrides']),
                        policy=dict(actor['state']['policy']))

    def read(self, bearer, principal, directory=False):
        with self.store.connection() as conn:
            actor = self.actor(bearer, principal, conn, admin=directory)
            if directory and self.reconcile_deletions(conn):
                actor['state'] = self.store.state(conn)
            return self.result(conn, actor, directory)

    def initial_admin(self, accounts):
        initial = self.provider.settings.initial_admin_id
        if self.revoke_access is not None and isinstance(initial, str) and initial and any(row['id'] == initial for row in accounts):
            return initial
        return None

    def deployments(self):
        return {binding['deployment_id'] for binding in self.provider.settings.gateway_clients.values()}

    def report_access(self, gateway, actor):
        if gateway.purpose != 'gateway_api' or gateway.deployment_id not in self.deployments():
            raise ApiError(403, 'permission_denied')
        # La tarea conserva solo las huellas del emisor y del titular, sin sesión humana.
        issuer = hashlib.sha256(self.provider.settings.issuer.encode()).hexdigest()
        if not actor.startswith(issuer + ':'):
            return False
        subject = actor.split(':', 1)[1]
        user = next((item for item in self.provider.users()
                     if hashlib.sha256(item['id'].encode()).hexdigest() == subject), None)
        if not user or user.get('enabled') is not True or user.get('serviceAccountClientId'):
            return False
        roles = self.provider.roles(user['id'])
        if not {ADMIN_ROLE, USER_ROLE} & roles:
            return False
        with self.store.connection() as conn:
            data = self.authority(conn, user, roles, False, self.store.state(conn))
            return 'readings.view' in effective_permissions(data['profile'], data['metadata']['overrides'])

    def cleanup(self, gateway, job_id=None):
        deployment = gateway.deployment_id
        if gateway.purpose != 'gateway_api' or deployment not in self.deployments():
            raise ApiError(403, 'permission_denied')
        issuer = self.provider.settings.issuer
        with self.store.connection(write=job_id is not None) as conn:
            if job_id is not None:
                self.validate_request_id(job_id)
                conn.execute('DELETE FROM account_cleanup WHERE issuer=? AND deployment_id=? AND id=?',
                             (issuer, deployment, job_id))
                return {'accepted': True}
            rows = conn.execute('SELECT id,subject FROM account_cleanup WHERE issuer=? AND deployment_id=? '
                                'ORDER BY rowid LIMIT 100', (issuer, deployment))
            return dict(issuer=issuer, pending=[dict(row) for row in rows])

    def target(self, subject, *, missing_ok=False):
        try:
            user = self.provider.call(self.provider.user_path(subject))
        except ApiError as error:
            if missing_ok and error.status_code == 404:
                return None
            raise
        if not isinstance(user, dict) or user.get('id') != subject or user.get('serviceAccountClientId'):
            raise ApiError(404, 'user_record_missing')
        return user

    def reconcile_deletions(self, conn):
        # Si se perdió la respuesta de Keycloak, solo se completa la parte local de una baja ya efectiva.
        issuer = self.provider.settings.issuer
        query = 'SELECT * FROM account_deletions WHERE issuer=? AND recipients IS NOT NULL'
        if not conn.execute(query, (issuer,)).fetchone():
            return False
        conn.execute('BEGIN IMMEDIATE')
        for intent in conn.execute(query, (issuer,)).fetchall():
            if self.target(intent['subject'], missing_ok=True) is None:
                self.store.complete_deletion(conn, intent)
        conn.commit()
        return True

    def check_deletion(self, conn, actor, user, username):
        subject = user['id']
        if subject == actor['user']['id']:
            raise ApiError(409, 'user_self_delete_forbidden')
        if user.get('username') != username:
            raise ApiError(409, 'user_username_mismatch')
        accounts = self.provider.users()
        initial = self.initial_admin(accounts)
        if not initial:
            raise ApiError(409, 'user_deletion_unavailable')
        if subject == initial:
            raise ApiError(409, 'user_initial_administrator')
        self.protect(conn, actor, user, None, False, accounts=accounts)

    def delete_account(self, conn, actor, bearer, principal, subject, payload):
        request_id = payload.get('requestId')
        self.validate_request_id(request_id)
        data = check.fields(payload['data'], ('username',), ('username',))
        username = data['username']
        if not isinstance(subject, str) or not subject:
            raise ApiError(400, 'user_identifier_invalid')
        if check.username(username) != username:
            raise ApiError(400, 'user_username_invalid')
        issuer = self.provider.settings.issuer
        deployment = principal.deployment_id
        actor_id = actor['user']['id']
        revision = payload['revision']
        scope = [request_id, issuer, deployment, actor_id, subject, username, revision]
        confirmation = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        query = 'SELECT * FROM account_deletions WHERE request_id=?'
        intent = conn.execute(query, (request_id,)).fetchone()
        if intent and intent['confirmation'] != confirmation:
            raise ApiError(409, 'user_request_conflict')
        if intent and intent['recipients'] is None:
            return self.result(conn, actor, directory=True)
        if not intent:
            self.store.expect(conn, revision)
            self.check_deletion(conn, actor, self.target(subject), username)
            # El intento debe sobrevivir a una interrupción entre Keycloak y SQLite.
            conn.execute('DELETE FROM account_deletions WHERE issuer=? AND subject=? AND recipients IS NOT NULL',
                         (issuer, subject))
            conn.execute('INSERT INTO account_deletions VALUES(?,?,?,?,?,?,?)',
                         (request_id, issuer, subject, actor_id, deployment, confirmation,
                          json.dumps(sorted(self.deployments()))))
            conn.commit()
            self.store.begin_write(conn)
            actor = self.actor(bearer, principal, conn, admin=True)
            intent = conn.execute(query, (request_id,)).fetchone()
            if not intent or intent['confirmation'] != confirmation:
                raise ApiError(409, 'user_request_conflict')
            if intent['recipients'] is None:
                return self.result(conn, actor, directory=True)
        user = self.target(subject, missing_ok=True)
        if user is not None:
            self.store.expect(conn, revision)
            self.check_deletion(conn, actor, user, username)
            path = self.provider.user_path(subject)
            if user.get('enabled'):
                self.provider.call(path, 'PUT', {'enabled': False}, expected=(204,))
            if user.get('enabled') or self.provider.sessions(subject):
                self.provider.logout(subject)
            for recipient in json.loads(intent['recipients']):
                self.revoke_access(recipient, issuer, subject)
            self.provider.call(path, 'DELETE', expected=(204,))
        self.store.complete_deletion(conn, intent)
        conn.commit()
        return self.result(conn, actor, directory=True, after_change=True)

    def login_lock_target(self, subject):
        user = self.target(subject)
        if not {ADMIN_ROLE, USER_ROLE} & self.provider.roles(subject):
            raise ApiError(404, 'user_record_missing')
        return user

    def login_lock_status(self, user):
        if user.get('federationLink') or user.get('federatedIdentities'):
            return login_lock_state('unavailable')
        enabled = user.get('enabled')
        attributes = user.get('attributes') or {}
        if enabled is False and isinstance(attributes, dict) and attributes.get('disabledReason') == ['permanentLockout']:
            return login_lock_state('permanent')
        try:
            if not self.provider.brute_force_protected():
                return login_lock_state('unprotected')
            until = self.provider.login_failure(user['id'])
        except ApiError:
            return login_lock_state('unavailable')
        if until == PERMANENT_LOCKOUT:
            return login_lock_state('permanent')
        if enabled is not True:
            return login_lock_state('unavailable')
        if until is not None and until > time.time():
            return login_lock_state('temporary', until)
        return login_lock_state('clear')

    def login_lock(self, bearer, principal, subject):
        with self.store.connection() as conn:
            actor = self.actor(bearer, principal, conn, admin=True)
            status = self.login_lock_status(self.login_lock_target(subject))
            if subject == actor['user']['id']:
                status['can_unlock'] = False
            return status

    def unlock(self, actor, subject, data):
        check.fields(data, ())
        if subject == actor['user']['id']:
            raise ApiError(403, 'user_login_lock_self_forbidden')
        user = self.login_lock_target(subject)
        if user.get('enabled') is not True:
            raise ApiError(409, 'user_login_lock_not_temporary')
        status = self.login_lock_status(user)
        if status['state'] == 'unavailable':
            raise ApiError(503, 'user_login_lock_unavailable')
        if not status['can_unlock'] or self.target(subject).get('enabled') is not True or status['until'] <= time.time():
            raise ApiError(409, 'user_login_lock_not_temporary')
        try:
            self.provider.clear_login_failure(subject)
            confirmed = self.login_lock_status(self.target(subject))
        except ApiError:
            raise ApiError(503, 'user_login_unlock_unconfirmed') from None
        if confirmed['state'] != 'clear':
            raise ApiError(503, 'user_login_unlock_unconfirmed')

    def protect(self, conn, actor, target, new_profile, enabled, *, accounts=None):
        roles = self.provider.roles(target['id'])
        if not enabled and target['id'] == actor['user']['id']:
            raise ApiError(409, 'user_self_disable_forbidden')
        if ADMIN_ROLE in roles and target.get('enabled') and (not enabled or not new_profile['administrator']):
            if accounts is None:
                accounts = self.provider.users()
            others = [u for u in accounts if u['id'] != target['id'] and u.get('enabled')]
            if not any(ADMIN_ROLE in self.provider.roles(u['id']) and
                       self.profile(actor['state'], self.store.metadata(conn, u['id'], True)['profileId'])['administrator']
                       for u in others):
                raise ApiError(409, 'user_last_administrator')

    def synchronize(self, subject, metadata, state):
        profile = self.profile(state, metadata['profileId'])
        self.provider.set_role(subject, FACTOR_ROLE, requires_factor(profile, metadata, state['policy']))
        self.provider.set_role(subject, USER_ROLE, True)
        self.provider.set_role(subject, ADMIN_ROLE, profile['administrator'])

    def update_contact(self, user, values):
        attributes = dict(user.get('attributes') or {})
        attributes['phone_number'] = [values['mobile']]
        result = dict(user, firstName=values['name'], lastName='', email=values['email'], attributes=attributes)
        if values['email'] != user.get('email'):
            result['emailVerified'] = False
        return result

    def creation_result(self, conn, actor, operation, payload):
        """Reconcilia el alta por solicitud y ámbito antes de comprobar la revisión de escritura."""
        request_id = payload.get('requestId')
        self.validate_request_id(request_id)
        row = conn.execute('SELECT * FROM account_creations WHERE request_id=?', (request_id,)).fetchone()
        if row is None:
            if operation == 'create_status':
                return dict(creationPending=True)
            return None
        if (row['issuer'] != self.provider.settings.issuer or row['actor'] != actor['user']['id']
                or row['deployment_id'] != actor['deployment_id']
                or operation == 'create' and row['username'] != check.username(payload['data'].get('username'))):
            raise ApiError(409, 'user_request_conflict')
        result = self.result(conn, actor, directory=True, after_change=True)
        return dict(result, createdAccountId=row['subject'])

    def mutate(self, bearer, principal, operation, payload, subject=None):
        check.fields(payload, ('revision', 'data', 'requestId'), ('revision', 'data'))
        own = operation in ('account', 'preferences', 'security', 'verify_email')
        with self.store.connection(write=True) as conn:
            actor = self.actor(bearer, principal, conn, admin=not own)
            if operation in ('create', 'create_status'):
                if not isinstance(payload['data'], dict) or operation == 'create_status' and payload['data']:
                    raise ApiError(400, 'user_request_invalid')
                previous = self.creation_result(conn, actor, operation, payload)
                if previous is not None:
                    return previous
            if operation == 'delete':
                return self.delete_account(conn, actor, bearer, principal, subject, payload)
            self.store.expect(conn, payload['revision'])
            state, data = actor['state'], payload['data']
            target_id = actor['user']['id'] if own else subject
            audit_action = operation
            if operation == 'security':
                self.security_complete(conn, actor, data)
            elif operation == 'verify_email':
                self.check_verification(conn, actor, data)
            elif operation == 'create':
                target_id = self.create(conn, actor, data, payload['requestId'])
                conn.execute('INSERT INTO account_creations VALUES(?,?,?,?,?,?)',
                             (payload['requestId'], self.provider.settings.issuer, principal.deployment_id,
                              actor['user']['id'], check.username(data['username']), target_id))
            elif operation in ('edit', 'account'):
                permitted = ('name', 'email', 'mobile', 'photo') if own else ('name', 'email', 'mobile', 'photo', 'username', 'profileId', 'overrides', 'factorRequirement')
                check.fields(data, permitted)
                user = self.target(target_id)
                previous = self.store.metadata(conn, target_id, ADMIN_ROLE in self.provider.roles(target_id))
                metadata = dict(previous)
                if not own:
                    metadata.update(check.access(data, state['profiles']))
                    if any(metadata[key] != previous[key] for key in ('profileId', 'overrides', 'factorRequirement')):
                        audit_action = 'permissions_changed'
                    if any(metadata[key] != previous[key] for key in ('profileId', 'overrides')):
                        conn.execute('DELETE FROM gateway_install_grants WHERE subject=?', (target_id,))
                    self.protect(conn, actor, user, self.profile(state, metadata['profileId']), user.get('enabled'))
                    if check.username(data.get('username')) != user['username']:
                        raise ApiError(400,'user_username_immutable')
                metadata['photo'] = check.photo(data.get('photo'), previous.get('photo'), self.photo_url(target_id, state['revision']))
                user = self.update_contact(user, check.contacts(data))
                if not own:
                    self.synchronize(target_id, metadata, state)
                    self.provider.logout(target_id)
                # Enviar enabled=true en una edición ordinaria puede liberar un bloqueo temporal.
                update = {key: value for key, value in user.items() if key != 'enabled'}
                self.provider.call(self.provider.user_path(target_id), 'PUT', update, expected=(204,))
                self.store.save(conn, target_id, metadata)
                if target_id == actor['user']['id']:
                    actor['user'] = user
            elif operation == 'preferences':
                metadata = dict(actor['metadata'], preferences=check.preferences(data))
                self.store.save(conn, target_id, metadata)
            elif operation == 'unlock':
                self.unlock(actor, target_id, data)
            elif operation in ('state', 'password', 'sessions', 'invitation'):
                self.account_action(conn, actor, operation, target_id, data)
            elif operation in ('profile_create', 'profile_update', 'profile_delete'):
                target_id = self.profile_action(conn, actor, operation, subject, data)
                if (operation == 'profile_update'
                        and set(data['permissions']) != set(self.profile(state, target_id)['permissions'])):
                    conn.execute('DELETE FROM gateway_install_grants WHERE subject IN '
                                 '(SELECT subject FROM user_metadata WHERE profile_id=?)', (target_id,))
            elif operation == 'policy':
                policy = check.policy(data)
                conn.execute('UPDATE management_state SET policy=? WHERE id=1', (json.dumps(policy),))
                target_id = 'installation'
            else:
                raise ApiError(404, 'user_operation_unknown')
            self.store.changed(conn, actor['user']['id'], audit_action, target_id, principal.deployment_id)
            # Los cambios de autoridad cierran sesiones. El cliente vuelve al acceso sin fingir una sesión vigente.
            revoked = operation in ('edit', 'state', 'password', 'sessions') and target_id == actor['user']['id']
            synchronize = operation in ('policy', 'profile_update')
            if synchronize:
                conn.execute('INSERT INTO authority_sync(id,issuer) VALUES(1,?)', (self.provider.settings.issuer,))
            conn.commit()
            if synchronize:
                self.store.begin_write(conn)
                revision = state['revision'] + 1
                self.synchronize_pending(conn, revision)
                return dict(requiresLogin=True, revision=revision)
            if operation == 'verify_email':
                # Se registra la solicitud y su límite antes del envío.
                user = actor['user']
                try:
                    self.provider.email(user['id'], actor['claims']['azp'], ['VERIFY_EMAIL'], user['email'])
                except ApiError:
                    raise ApiError(502, 'user_email_delivery_failed') from None
            if revoked:
                return dict(requiresLogin=True, revision=self.store.state(conn)['revision'])
            result = self.result(conn, actor, directory=actor['profile']['administrator'], after_change=True)
            if operation == 'create':
                result['createdAccountId'] = target_id
            return result

    @staticmethod
    def validate_request_id(request_id):
        try:
            if str(uuid.UUID(request_id)) != request_id:
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise ApiError(400, 'user_request_identifier_required') from None

    def create(self, conn, actor, data, request_id):
        check.fields(data, ('username','name','email','mobile','photo','profileId','overrides','factorRequirement','delivery','password'))
        self.validate_request_id(request_id)
        username = check.username(data.get('username'))
        contacts = check.contacts(data)
        metadata = dict(check.access(data, actor['state']['profiles']), photo=check.photo(data.get('photo')),
                        preferences={'theme':'system','timezone':'UTC'}, initialDelivery=data.get('delivery'), resetEmailStatus=None)
        delivery = data.get('delivery')
        if delivery not in ('manual','email'):
            raise ApiError(400,'user_delivery_invalid')
        if delivery == 'email' and not self.provider.email_available(actor['claims']['azp']):
            raise ApiError(409,'user_email_unavailable')
        secret = check.password(data.get('password')) if delivery == 'manual' else None
        existing = self.provider.call('/users', params={'username':username, 'exact':'true'})
        if existing:
            user = existing[0]
            if (user.get('attributes',{}).get('modulinkr_request_id') != [request_id]
                    or user.get('enabled')):
                raise ApiError(409, 'user_record_duplicate')
        else:
            actions = ['UPDATE_PASSWORD']
            if requires_factor(self.profile(actor['state'], metadata['profileId']), metadata, actor['state']['policy']):
                actions += ['CONFIGURE_TOTP','CONFIGURE_RECOVERY_AUTHN_CODES']
            user = self.update_contact(dict(username=username, enabled=False, requiredActions=actions), contacts)
            user['attributes']['modulinkr_request_id'] = [request_id]
            created = self.provider.call('/users', 'POST', user, expected=(201,))
            # El directorio puede tardar en reflejar un alta ya identificada por el proveedor.
            matches = [created] if created else self.provider.call('/users', params={'username':username, 'exact':'true'})
            if (len(matches) != 1 or not matches[0].get('id') or
                    not created and matches[0].get('attributes', {}).get('modulinkr_request_id') != [request_id]):
                raise ApiError(503,'user_provider_response_invalid')
            user = matches[0]
        subject = user['id']
        self.synchronize(subject, metadata, actor['state'])
        if secret is not None:
            self.provider.call(self.provider.user_path(subject)+'/reset-password', 'PUT',
                               {'type':'password','value':secret,'temporary':True}, expected=(204,))
        self.store.save(conn, subject, metadata)
        self.provider.call(self.provider.user_path(subject), 'PUT', {'enabled':True}, expected=(204,))
        if delivery == 'email':
            self.send_email(conn, actor, dict(id=subject, email=contacts['email']), metadata, invitation=True)
        return subject

    def check_verification(self, conn, actor, data):
        check.fields(data, ())
        user = actor['user']
        client_id = actor['claims']['azp']
        if not user.get('email'):
            raise ApiError(409, 'user_email_address_unavailable')
        if user.get('emailVerified') is True:
            raise ApiError(409, 'user_email_already_verified')
        if not self.provider.email_available(client_id):
            raise ApiError(409, 'user_email_unavailable')
        if self.store.recent_action(conn, user['id'], 'verify_email', EMAIL_VERIFICATION_INTERVAL):
            raise ApiError(429, 'user_email_verification_rate_limited')

    def send_email(self, conn, actor, user, metadata, *, invitation=False):
        actions = ['VERIFY_EMAIL', 'UPDATE_PASSWORD'] if invitation else ['UPDATE_PASSWORD']
        try:
            self.provider.email(user['id'], actor['claims']['azp'], actions, user.get('email', ''))
            result = 'sent'
        except ApiError:
            result = 'failed'
        metadata['resetEmailStatus'] = result
        if invitation:
            metadata['initialDelivery'] = result
        self.store.save(conn, user['id'], metadata)

    def account_action(self, conn, actor, operation, subject, data):
        user = self.target(subject)
        metadata = self.store.metadata(conn, subject, ADMIN_ROLE in self.provider.roles(subject))
        if operation == 'state':
            check.fields(data, ('enabled',), ('enabled',))
            if type(data['enabled']) is not bool:
                raise ApiError(400,'user_request_invalid')
            self.protect(conn, actor, user, self.profile(actor['state'], metadata['profileId']), data['enabled'])
            if data['enabled'] is user.get('enabled'):
                return
            self.provider.call(self.provider.user_path(subject), 'PUT', {'enabled':data['enabled']}, expected=(204,))
            self.provider.logout(subject)
        elif operation == 'password':
            check.fields(data, ('delivery','password'), ('delivery',))
            if data['delivery'] == 'manual':
                self.provider.call(self.provider.user_path(subject)+'/reset-password', 'PUT',
                                   dict(type='password', value=check.password(data.get('password')), temporary=True), expected=(204,))
                self.provider.logout(subject)
                metadata['resetEmailStatus'] = None
                self.store.save(conn, subject, metadata)
            elif data['delivery'] == 'email' and self.provider.email_available(actor['claims']['azp']):
                if user.get('emailVerified') is not True:
                    raise ApiError(409, 'user_email_verification_required')
                self.send_email(conn, actor, user, metadata)
            else:
                raise ApiError(409,'user_email_unavailable')
        elif operation == 'sessions':
            check.fields(data, ())
            self.provider.logout(subject)
        else:
            check.fields(data, ())
            if not self.provider.email_available(actor['claims']['azp']):
                raise ApiError(409,'user_email_unavailable')
            if (metadata.get('initialDelivery') not in ('email', 'sent', 'failed')
                    or 'UPDATE_PASSWORD' not in user.get('requiredActions', [])):
                raise ApiError(409, 'user_invitation_unavailable')
            self.send_email(conn, actor, user, metadata, invitation=True)

    def session_keys(self, subject):
        # Solo se conservan huellas para distinguir las sesiones nuevas tras una interrupción.
        try:
            sessions = self.provider.sessions(subject)
        except ApiError as error:
            if error.status_code == 404 and self.target(subject, missing_ok=True) is None:
                return set()
            raise
        if not isinstance(sessions, list) or not all(isinstance(s, dict) and isinstance(s.get('id'), str)
                                                    and s['id'] for s in sessions):
            raise ApiError(503, 'user_provider_response_invalid')
        return {hashlib.sha256(session['id'].encode()).hexdigest() for session in sessions}

    def synchronize_pending(self, conn, revision):
        while True:
            state = self.store.state(conn, allow_pending=True)
            if state['revision'] != revision or 'pending' not in state:
                return
            issuer, sessions = state['pending']
            if issuer != self.provider.settings.issuer:
                raise ApiError(503, 'user_store_unavailable')
            if sessions is not None:
                for subject, previous in json.loads(sessions).items():
                    if self.session_keys(subject).intersection(previous):
                        self.provider.logout(subject)
                        if self.session_keys(subject).intersection(previous):
                            raise ApiError(503, 'user_provider_unavailable')
                conn.execute('DELETE FROM authority_sync WHERE id=1')
                conn.commit()
                return

            # La política y los perfiles editables solo modifican el requisito de segundo factor.
            pending = {}
            for user in self.provider.users():
                subject = user['id']
                roles = self.provider.roles(subject)
                if not {ADMIN_ROLE, USER_ROLE} & roles:
                    continue
                metadata = self.store.metadata(conn, subject, ADMIN_ROLE in roles)
                profile = self.profile(state, metadata['profileId'])
                required = ADMIN_ROLE in roles or requires_factor(profile, metadata, state['policy'])
                if required != (FACTOR_ROLE in roles):
                    self.provider.set_role(subject, FACTOR_ROLE, required)
                    if required != (FACTOR_ROLE in self.provider.roles(subject)):
                        raise ApiError(503, 'user_provider_unavailable')
                keys = self.session_keys(subject)
                if keys:
                    pending[subject] = sorted(keys)
            conn.execute('UPDATE authority_sync SET sessions=? WHERE id=1', (json.dumps(pending),))
            conn.commit()
            self.store.begin_write(conn)

    def profile_action(self, conn, actor, operation, subject, data):
        state = actor['state']
        previous = self.profile(state, subject) if operation != 'profile_create' else None
        if previous and previous['administrator']:
            raise ApiError(403, 'user_administrator_profile_protected')
        profiles = [dict(p) for p in state['profiles']]
        if operation == 'profile_delete':
            check.fields(data, ())
            if any(self.store.metadata(conn,u['id'],ADMIN_ROLE in self.provider.roles(u['id']))['profileId'] == subject for u in self.provider.users()):
                raise ApiError(409,'user_profile_assigned')
            profiles = [p for p in profiles if p['id'] != subject]
        else:
            check.fields(data, ('id', 'label', 'administrator', 'permissions', 'twoFactorRequired'))
            value = check.profile(dict(data, id=subject), profiles)
            subject = subject or str(uuid.uuid4())
            profiles = [p for p in profiles if p['id'] != subject] + [dict(value, id=subject)]
        conn.execute('UPDATE management_state SET profiles=? WHERE id=1', (json.dumps(profiles),))
        return subject

    def photo(self, bearer, principal, subject):
        with self.store.connection() as conn:
            actor = self.actor(bearer, principal, conn)
            if subject != actor['user']['id'] and not actor['profile']['administrator']:
                raise ApiError(403,'user_administration_required')
            self.target(subject)
            return {'photo':self.store.metadata(conn, subject).get('photo','')}

    def security_context(self, bearer, principal):
        with self.store.connection() as conn:
            actor = self.actor(bearer, principal, conn)
            return dict(revision=actor['state']['revision'], username=actor['user']['username'],
                        otp=[c['id'] for c in self.provider.credentials(actor['user']['id']) if c['type']=='otp'])

    def security_complete(self, conn, actor, data):
        check.fields(data, ('action','previousOtp'), ('action','previousOtp'))
        if time.time()-actor['claims']['auth_time']>600:
            raise ApiError(403,'user_reauthentication_required')
        action, previous = data['action'], data['previousOtp']
        if action not in ('password','setup','codes','remove') or not isinstance(previous,list) or any(not isinstance(v,str) for v in previous):
            raise ApiError(400,'user_request_invalid')
        subject = actor['user']['id']
        credentials = self.provider.credentials(subject)
        otp = {c['id'] for c in credentials if c['type']=='otp'}
        if action=='remove' and requires_factor(actor['profile'],actor['metadata'],actor['state']['policy']):
            raise ApiError(403,'user_factor_required')
        if action=='setup' and not otp-set(previous):
            raise ApiError(409,'user_new_factor_required')
        if action in ('setup','remove'):
            remove = (otp & set(previous)) | ({c['id'] for c in credentials if c['type']=='recovery-authn-codes'} if action=='remove' else set())
            for credential in remove:
                self.provider.call(self.provider.user_path(subject)+'/credentials/'+self.provider.user_path(credential).split('/')[-1], 'DELETE', expected=(204,))

    def recovery_policy(self, principal, client_id):
        binding = self.provider.settings.gateway_clients.get(client_id)
        if not binding or binding['deployment_id'] != principal.deployment_id or principal.purpose!='gateway_api':
            raise ApiError(403,'user_gateway_binding_invalid')
        return dict(emailDelivery='available' if self.provider.email_available(client_id) else 'unavailable')

    def recover(self, principal, data):
        check.fields(data, ('clientId','email','bucket'), ('clientId','email','bucket'))
        client_id = check.text(data['clientId'],64,'user_request_invalid')
        if self.recovery_policy(principal, client_id)['emailDelivery'] != 'available':
            return
        email = check.text(data['email'],254,'user_request_invalid')
        bucket = check.text(data['bucket'],64,'user_request_invalid')
        if not self.store.recovery_allowed(principal.deployment_id+':'+bucket):
            return
        if not self.store.recovery_allowed(principal.deployment_id+':mail'):
            return
        # La respuesta HTTP ya es genérica; no se registran direcciones ni resultados de búsqueda.
        try:
            users = self.provider.call('/users',params={'email':email,'exact':'true','max':2})
            if (len(users) == 1 and users[0].get('enabled') and users[0].get('emailVerified') is True
                    and not users[0].get('serviceAccountClientId')):
                subject = users[0]['id']
                if {ADMIN_ROLE,USER_ROLE} & self.provider.roles(subject):
                    self.provider.email(subject, client_id, ['UPDATE_PASSWORD'], users[0]['email'])
        except ApiError:
            pass
