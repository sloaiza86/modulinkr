import asyncio
import base64
from contextlib import closing, nullcontext
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import Mock, call, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backup_api
from backup_radio_profile import DEFAULTS, LoRaProfile, RadioBackupError, radio_profile_commitment
from cloud_client import CloudError, CloudSettings
import gateway_recovery_api as recovery
from gateway_recovery_link import CHALLENGES, JOBS, RadioRecovery, RestoreIntent
import identity
from keycloak_auth import AuthenticationError
from server.api.gateway_recovery_ticket import RecoveryChallenge, seal, sign_invitation
from test_user_management_api import Manager


DEPLOYMENT = '010203040506'
GATEWAY = '010203040507'
NODE = '102030405060'
OTHER_NODE = '102030405061'
OPERATION = 'a' * 32
PATH = '/api/backups/gateway-recovery'
ORIGIN = 'https://gateway.test'
HEADERS = {'origin': ORIGIN, 'x-modulinkr-csrf': 'synthetic-csrf'}


class GatewayRecoveryApiTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.database = root / 'gateway.sqlite'
        with closing(sqlite3.connect(self.database)) as conn, conn:
            identity.init(conn)
            conn.execute('CREATE TABLE node_catalog(origin_id INTEGER PRIMARY KEY,t_updated REAL,catalog_json TEXT)')
            conn.executemany('INSERT INTO identity_bindings VALUES(?,?,?,1,1,0)', [(255, GATEWAY, 1), (7, NODE, 3)])
        self.enterContext(patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(root / 'identity.json')}))
        self.enterContext(patch.object(recovery.netstatus, 'DB_PATH', self.database))
        configuration = CloudSettings('https://server.test', '', '', trusted_origin='https://server.test', deployment_id=DEPLOYMENT)
        self.enterContext(patch.object(recovery.cloud_runtime, 'settings', return_value=configuration))
        self.connection_id = self.enterContext(patch.object(recovery.cloud_runtime, 'connection_id',
                                                            return_value='fixture-connection'))
        self.enterContext(patch.object(recovery.netstatus, 'gateway_link_state', return_value={'lora_link': True}))
        self.original = LoRaProfile({**DEFAULTS, 'security_enabled': True}, '01' * 16)
        self.profile = self.original
        self.enterContext(patch.object(recovery, 'read_radio_profile', side_effect=lambda _: self.profile))

        def apply(profile, *, database, previous_uid, device_uid):
            self.assertEqual((database, previous_uid, device_uid), (self.database, DEPLOYMENT, GATEWAY))
            with recovery.setup_state.runtime_write_access() as allowed:
                self.assertFalse(allowed)
            self.profile = profile

        self.apply = self.enterContext(patch.object(recovery, 'restore_radio_profile', side_effect=apply))
        self.signer = ec.generate_private_key(ec.SECP256R1())
        self.authority = self.signer.public_key().public_bytes(serialization.Encoding.X962,
                                                            serialization.PublicFormat.UncompressedPoint)
        self.received_key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.remote = Mock()
        self.enterContext(patch.object(recovery.cloud_runtime, 'lease', side_effect=lambda _: nullcontext(self.remote)))
        self.session = Manager()
        self.session.item.access = {'canManage': True}

        def find(sid, *, authenticated, cleanup_expired):
            self.assertTrue(authenticated)
            self.assertFalse(cleanup_expired)
            if self.session.removed == sid:
                raise AuthenticationError('identity_session_expired')
            return self.session.require(sid)

        self.session.find = find
        application = FastAPI()
        application.include_router(backup_api.admin_router(lambda: self.session))
        self.browser = self.enterContext(TestClient(application, base_url=ORIGIN))
        self.browser.cookies.set('modulinkr_s', 'synthetic-session')

    def invitation(self, operation=OPERATION, committed_digest=None):
        issued = int(time())
        invitation = sign_invitation(self.signer, deployment_uid=bytes.fromhex(DEPLOYMENT), previous_uid=bytes.fromhex(DEPLOYMENT),
                                     replacement_uid=bytes.fromhex(GATEWAY), operation_id=bytes.fromhex(operation),
                                     generation=1, issued_at=issued, expires_at=issued + 600)
        return {'invitation': base64.b64encode(invitation).decode(), 'generation': 1, 'previous_gateway_uid': DEPLOYMENT,
                'committed_radio_key_sha256': committed_digest}

    def prepare_cloud(self, reply=None):
        self.remote.request.side_effect = [reply or self.invitation(), {'deployment_id': DEPLOYMENT, 'public_key': self.authority.hex()}]

    def begin(self, headers=HEADERS):
        return self.browser.post(PATH, headers=headers, json={'operation_id': OPERATION})

    def test_completed_restore_retries_and_renews_only_while_the_administrator_session_is_live(self):
        setup = self.database.parent / 'setup'
        setup.mkdir(mode=0o700)
        self.enterContext(patch.dict('os.environ', {'MODULINKR_SETUP_DIRECTORY': str(setup)}))
        state = recovery.setup_state.SetupState(setup)
        token = state.redeem(state.issue(), 'es')
        intent = RestoreIntent('c' * 32, OPERATION, DEPLOYMENT, GATEWAY, DEPLOYMENT)
        radio = RadioRecovery(self.database)
        radio.remember_restore(intent)
        scope = lambda: self.session
        resumer = recovery.RestoreInvitationResume(scope)
        clock = self.enterContext(patch.object(recovery, 'monotonic', return_value=100.0))

        def resume():
            asyncio.run(resumer.signed_in(scope, self.session, 'synthetic-session'))

        def retry(*, due=True):
            if due:
                clock.return_value = resumer.candidate.due + 1
            asyncio.run(resumer.retry_due())

        resume()
        self.remote.request.assert_not_called()
        installed_identity = self.database.parent / 'identity.json'
        payload = b'{"test":"restored-identity"}'
        installed_identity.write_bytes(payload)
        installed_identity.chmod(0o600)
        state.finish(token, restore_receipt=(intent.job_id, sha256(payload).hexdigest()))

        installed_identity.write_bytes(b'{"test":"another-identity"}')
        resume()
        self.remote.request.assert_not_called()
        installed_identity.write_bytes(payload)
        self.session.item.access = {'canManage': False}
        resume()
        self.remote.request.assert_not_called()
        self.session.item.access = {'canManage': True}
        self.remote.request.side_effect = CloudError('api_unavailable')
        resume()
        self.assertEqual(self.remote.request.call_count, 1)
        self.assertIsNotNone(resumer.candidate)
        retry(due=False)
        self.assertEqual(self.remote.request.call_count, 1)

        self.prepare_cloud()
        apply_profile = self.apply.side_effect
        self.apply.side_effect = RadioBackupError('gateway_backup_radio_unavailable')
        retry()
        self.assertEqual(radio.restore_intent(), intent)
        self.assertEqual(self.profile.key, self.original.key)

        self.prepare_cloud()
        self.apply.side_effect = apply_profile
        retry()
        self.assertTrue(radio.restore_intent().started)
        self.assertEqual(radio.status(GATEWAY)['operation_id'], OPERATION)
        self.assertNotEqual(self.profile.key, self.original.key)
        activated_key = self.profile.key
        self.remote.request.reset_mock()
        retry(due=False)
        self.remote.request.assert_not_called()
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(f'UPDATE {JOBS} SET expires=1')
        self.prepare_cloud()
        retry()
        self.assertEqual(self.remote.request.call_args_list, [
            call('POST', f'{recovery.ENROLLMENTS}/invitation', body={'operation_id': OPERATION},
                 bearer='synthetic-human-token', timeout=5),
            call('GET', recovery.AUTHORITY, timeout=5),
        ])
        self.assertEqual(self.profile.key, activated_key)
        self.assertEqual(radio.status(GATEWAY)['state'], 'recovering')
        self.remote.request.reset_mock()
        self.session.remove('synthetic-session')
        retry()
        self.assertIsNone(resumer.candidate)
        self.remote.request.assert_not_called()

    def test_pending_restore_cannot_authorize_an_invitation_for_a_different_predecessor(self):
        radio = RadioRecovery(self.database)
        intent = RestoreIntent('c' * 32, OPERATION, DEPLOYMENT, GATEWAY, OTHER_NODE)
        radio.remember_restore(intent)
        self.prepare_cloud()
        with self.assertRaisesRegex(recovery.GatewayRecoveryError, 'gateway_recovery_identity_changed'):
            recovery.start(OPERATION, 'synthetic-human-token', Mock(), intent=intent)
        self.apply.assert_not_called()
        self.assertEqual(radio.restore_intent(), intent)

    def test_requires_existing_admin_origin_and_csrf_before_contacting_server(self):
        self.assertEqual(self.begin({}).status_code, 403)
        self.assertEqual(self.begin({**HEADERS, 'x-modulinkr-csrf': 'wrong'}).status_code, 403)
        self.session.item.access = {'canManage': False}
        self.assertEqual(self.begin().status_code, 403)
        self.remote.request.assert_not_called()
        self.apply.assert_not_called()

    def test_validated_invitation_and_confirmed_profile_return_only_recovery_status(self):
        self.prepare_cloud()
        result = self.begin({**HEADERS, 'authorization': 'Bearer should-not-be-forwarded'})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertEqual(result.json(), self.browser.get(PATH).json())
        self.assertEqual(result.json()['operation_id'], OPERATION)
        self.assertEqual(result.json()['generation'], 1)
        self.assertNotEqual(self.profile.key, self.original.key)
        self.assertNotIn(self.profile.key, result.text)
        self.assertNotIn('synthetic-human-token', result.text)
        self.assertEqual(self.remote.request.call_args_list, [
            call('POST', f'{recovery.ENROLLMENTS}/invitation', body={'operation_id': OPERATION},
                 bearer='synthetic-human-token', timeout=5),
            call('GET', recovery.AUTHORITY, timeout=5),
        ])
        chosen = self.profile.key
        self.prepare_cloud()
        self.assertEqual(self.begin().status_code, 200)
        self.assertEqual(self.profile.key, chosen)

    def test_committed_generation_requires_the_original_local_key_pair(self):
        restored = LoRaProfile(self.original.values, '02' * 16)
        digest = sha256(bytes.fromhex(restored.key)).hexdigest()
        self.profile = restored
        self.prepare_cloud(self.invitation(committed_digest=digest))
        rejected = self.begin()
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()['detail'], 'gateway_recovery_profile_invalid')
        self.assertEqual(self.profile, restored)
        self.apply.assert_not_called()
        self.assertEqual(RadioRecovery(self.database).status(GATEWAY), {'state': 'not_started'})

        self.profile = self.original
        self.prepare_cloud()
        self.assertEqual(self.begin().status_code, 200)
        chosen = self.profile
        self.apply.reset_mock()
        self.prepare_cloud(self.invitation(committed_digest=digest))
        self.assertEqual(self.begin().status_code, 409)
        self.apply.assert_not_called()
        self.prepare_cloud(self.invitation(committed_digest=sha256(bytes.fromhex(chosen.key)).hexdigest()))
        self.assertEqual(self.begin().status_code, 200)
        self.assertEqual(self.profile, chosen)

    def test_invalid_commitment_fails_before_reading_authority_or_staging(self):
        self.prepare_cloud(self.invitation(committed_digest='not-a-digest'))
        rejected = self.begin()
        self.assertEqual(rejected.json()['detail'], 'gateway_recovery_response_invalid')
        self.remote.request.assert_called_once()
        self.apply.assert_not_called()

    def test_protected_invitation_requires_the_exact_completed_handoff_and_reuses_the_rotated_key(self):
        digest = radio_profile_commitment(self.original)
        reply = {**self.invitation(), 'previous_profile_sha256': digest}
        self.prepare_cloud(reply)
        self.assertEqual(self.begin().json()['detail'], 'gateway_recovery_profile_invalid')
        self.apply.assert_not_called()
        radio = RadioRecovery(self.database)
        intent = RestoreIntent('c' * 32, OPERATION, DEPLOYMENT, GATEWAY, DEPLOYMENT,
                               expected_generation=1, profile_sha256=digest)
        radio.remember_restore(intent)
        with patch('setup_backup_restore.completed_setup_restore', return_value=False):
            self.prepare_cloud(reply)
            self.assertEqual(self.begin().json()['detail'], 'gateway_recovery_profile_invalid')
        with patch('setup_backup_restore.completed_setup_restore', return_value=True):
            self.prepare_cloud({**reply, 'previous_profile_sha256': 'c' * 64})
            self.assertEqual(self.begin().json()['detail'], 'gateway_recovery_profile_invalid')
            obsolete = LoRaProfile(self.original.values, '02' * 16)
            self.profile = obsolete
            self.prepare_cloud(reply)
            self.assertEqual(self.begin().json()['detail'], 'gateway_recovery_profile_invalid')
            self.apply.assert_not_called()
            self.profile = self.original
            self.prepare_cloud(reply)
            accepted = self.begin()
            self.assertEqual(accepted.status_code, 200, accepted.text)
            active = self.profile
            self.assertNotEqual(active.key, self.original.key)
            self.prepare_cloud(reply)
            self.assertEqual(self.begin().status_code, 200)
            self.assertEqual(self.profile, active)

    def test_an_expired_session_or_wrong_signed_scope_does_not_stage_radio(self):
        self.prepare_cloud(self.invitation(operation='b' * 32))
        wrong_scope = self.begin()
        self.assertEqual(wrong_scope.json()['detail'], 'gateway_recovery_response_invalid')

        def expired(method, path, **kwargs):
            if method == 'POST':
                return self.invitation()
            self.session.remove('synthetic-session')
            return {'deployment_id': DEPLOYMENT, 'public_key': self.authority.hex()}

        self.remote.request.side_effect = expired
        self.assertEqual(self.begin().status_code, 401)
        self.apply.assert_not_called()
        self.assertEqual(RadioRecovery(self.database).status(GATEWAY), {'state': 'not_started'})

    def test_retry_reuses_staged_key_after_radio_confirmation_fails(self):
        self.prepare_cloud()
        apply = self.apply.side_effect
        self.apply.side_effect = RadioBackupError('gateway_backup_radio_profile_unconfirmed')
        failed = self.begin()
        self.assertEqual(failed.status_code, 409)
        self.assertEqual(failed.json()['detail'], 'gateway_backup_radio_profile_unconfirmed')
        staged = self.apply.call_args.args[0]
        self.assertNotIn(staged.key, failed.text)
        self.assertEqual(self.profile, self.original)

        self.prepare_cloud()
        self.apply.side_effect = apply
        self.assertEqual(self.begin().status_code, 200)
        self.assertEqual(self.profile, staged)

    def test_worker_waits_for_active_profile_and_consumes_signed_response_without_bearer(self):
        self.prepare_cloud()
        result = self.begin()
        self.assertEqual(result.status_code, 200, result.text)
        active = self.profile
        nonce = b'n' * 16
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(f'''INSERT INTO {CHALLENGES}
                (node_id, device_uid, boot, previous_gateway, previous_generation, nonce, hop, hop_uid, hop_boot, challenged, due)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)''', (7, NODE, 3, DEPLOYMENT, 0, nonce, 7, NODE, 3, 0, 0))
        self.remote.request.reset_mock()
        self.profile = self.original
        self.assertEqual(recovery.deliver_signatures(), 0)
        self.remote.request.assert_not_called()
        self.profile = active

        def sign(method, path, **kwargs):
            self.assertEqual((method, path), ('POST', f'{recovery.ENROLLMENTS}/7/transition'))
            self.assertNotIn('bearer', kwargs)
            self.assertEqual(kwargs['body'], dict(device_uid=NODE, previous_gateway_uid=DEPLOYMENT, operation_id=OPERATION,
                                                  previous_generation=0, boot_id=3, nonce=nonce.hex(), radio_key=active.key))
            challenge = RecoveryChallenge(bytes.fromhex(DEPLOYMENT), 7, bytes.fromhex(NODE), bytes.fromhex(DEPLOYMENT),
                                          bytes.fromhex(GATEWAY), bytes.fromhex(OPERATION), 0, 3, nonce)
            ticket, envelope = seal(self.signer, self.received_key, challenge, 1, bytes.fromhex(active.key))
            return dict(generation=1, ticket=base64.b64encode(ticket).decode(), envelope=base64.b64encode(envelope).decode())

        def switch_server(*args, **kwargs):
            self.connection_id.return_value = 'changed-connection'
            return sign(*args, **kwargs)

        self.remote.request.side_effect = switch_server
        self.assertEqual(recovery.deliver_signatures(), 0)
        self.assertEqual(len(RadioRecovery(self.database).pending(GATEWAY)), 1)

        self.connection_id.return_value = 'fixture-connection'
        self.remote.request.side_effect = sign
        self.assertEqual(recovery.deliver_signatures(), 1)
        self.assertEqual(RadioRecovery(self.database).pending(GATEWAY), [])

    def test_worker_confirms_only_matching_postgres_samples_after_invitation_expires(self):
        self.prepare_cloud()
        result = self.begin()
        self.assertEqual(result.status_code, 200, result.text)
        manager = RadioRecovery(self.database)
        sample = dict(node_id=7, device_uid=NODE, boot_id=4, ts=1780000000, seq=7)
        other = dict(sample, node_id=8, device_uid=OTHER_NODE, seq=8)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            key = bytes.fromhex(self.profile.key)
            self.assertTrue(manager.operational_key_ready(conn, GATEWAY, key))
            conn.execute(f'UPDATE {JOBS} SET expires=1')
            conn.execute('INSERT INTO identity_bindings VALUES(?,?,?,1,1,0)', (8, OTHER_NODE, 3))
            for item in (sample, other):
                node, uid = item['node_id'], item['device_uid']
                conn.execute(f'''INSERT INTO {CHALLENGES}
                    (node_id, device_uid, boot, previous_gateway, previous_generation, nonce, hop, hop_uid,
                     hop_boot, challenged, due, dispatched) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)''',
                             (node, uid, 3, DEPLOYMENT, 0, bytes([node]) * 16, node, uid, 3, 0, 0))
                receipt = manager.sample_receipt(conn, GATEWAY, node, uid, item['boot_id'], item['ts'], item['seq'], key)
                self.assertIsNotNone(receipt)
                self.assertTrue(manager.store_sample_receipt(conn, receipt, GATEWAY, key))
        self.assertEqual(manager.status(GATEWAY)['state'], 'expired')
        self.assertEqual(manager.status(GATEWAY)['confirmed'], 0)
        self.remote.request.reset_mock()

        def verify(method, path, **kwargs):
            self.assertEqual((method, path), ('POST', f'{recovery.ENROLLMENTS}/observations'))
            self.assertNotIn('bearer', kwargs)
            self.assertEqual(kwargs['body'], {'operation_id': OPERATION, 'samples': [sample, other]})
            return dict(operation_id=OPERATION, generation=1, confirmed=[dict(sample, seq=99)])

        self.remote.request.side_effect = verify
        self.assertEqual(recovery.deliver_observations(), 0)
        self.assertEqual(manager.status(GATEWAY)['confirmed'], 0)
        self.assertEqual(manager.pending_observations(GATEWAY), [])
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(f'UPDATE {CHALLENGES} SET observation_due=0')

        self.remote.request.side_effect = None
        self.remote.request.return_value = dict(operation_id=OPERATION, generation=1, confirmed=[sample])
        self.assertEqual(recovery.deliver_observations(), 1)
        self.assertEqual(manager.status(GATEWAY)['confirmed'], 1)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(f'UPDATE {CHALLENGES} SET observation_due=0')
        self.remote.request.return_value = dict(operation_id=OPERATION, generation=1, confirmed=[other])
        self.assertEqual(recovery.deliver_observations(), 1)
        self.assertEqual(manager.status(GATEWAY)['confirmed'], 2)
        self.assertEqual(recovery.deliver_observations(), 0)
