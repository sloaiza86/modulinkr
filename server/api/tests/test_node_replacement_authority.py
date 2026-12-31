from contextlib import contextmanager, nullcontext
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from api.app import create_app
from api.configuration import Settings
from api.node_replacement_authority import ReplacementAuthority
from api.node_replacement_ticket import BootChallenge, Phase, verify
from api.errors import ApiError
from api.identities import IdentityRegistry, Principal
from test_security import CertificateFactory, LocalIssuer


class ReplacementAuthorityTests(unittest.TestCase):
    deployment = '001122334455'
    previous = 'aabbccddee01'
    candidate = 'aabbccddee02'
    operator = '8' * 64
    now = 1796000100
    evidence = BootChallenge(91, bytes.fromhex('e1' * 8), bytes.fromhex('c2' * 16))

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        self.registry = IdentityRegistry(folder / 'identities.sqlite')
        self.key = folder / 'node-replacement.key'
        self.authority = ReplacementAuthority(self.registry, self.key)
        self.gateway = Principal('b' * 64, self.deployment, self.deployment, 'gateway_api')

    def verify(self, token, now=None):
        public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), self.authority.public_key(self.gateway))
        return verify(public_key, token, deployment_uid=bytes.fromhex(self.deployment),
                      gateway_uid=bytes.fromhex(self.gateway.device_uid), now=self.now if now is None else now)

    def prepare(self, operation='d' * 32, *, previous=None, candidate=None, now=None):
        return self.authority.prepare(self.gateway, self.operator, 7, operation, previous or self.previous,
                                      candidate or self.candidate, 'e' * 64, self.previous,
                                      now=self.now if now is None else now)

    def test_exact_attempt_is_durable_and_a_network_probe_does_not_change_the_binding(self):
        operation = 'd' * 32
        permit = self.prepare()
        self.assertEqual(self.verify(permit).phase, Phase.PERMIT)
        reopened = ReplacementAuthority(self.registry, self.key)
        self.assertEqual(reopened.public_key(self.gateway), self.authority.public_key(self.gateway))
        self.assertEqual(self.prepare(), permit)
        with self.assertRaises(ApiError):
            self.authority.commit(self.gateway, self.operator, operation, self.evidence, 'e' * 64, now=self.now)
        welcome = reopened.welcome(self.gateway, self.operator, operation, self.evidence, now=self.now)
        self.assertEqual(self.verify(welcome).phase, Phase.WELCOME)
        with self.registry.connection() as conn:
            self.assertIsNone(conn.execute('SELECT device_uid FROM node_replacement_bindings').fetchone())
        with self.assertRaises(ApiError):
            reopened.commit(self.gateway, self.operator, operation, self.evidence, 'f' * 64, now=self.now)
        with self.assertRaises(ApiError):
            reopened.commit(self.gateway, 'c' * 64, operation, self.evidence, 'e' * 64, now=self.now)
        commit = reopened.commit(self.gateway, self.operator, operation, self.evidence, 'e' * 64, now=self.now)
        claims = self.verify(commit)
        self.assertEqual((claims.phase, claims.evidence, claims.generation), (Phase.COMMIT, self.evidence, 1))
        self.assertEqual(reopened.commit(self.gateway, self.operator, operation, self.evidence, 'e' * 64,
                                         now=self.now), commit)
        with self.registry.connection() as conn:
            self.assertEqual(tuple(conn.execute('SELECT device_uid,generation FROM node_replacement_bindings').fetchone()),
                             (self.candidate, 1))
        second = 'c' * 32
        self.assertEqual(self.verify(self.prepare(second, previous=self.candidate, candidate='aabbccddee03')).generation, 2)
        reopened.welcome(self.gateway, self.operator, second, self.evidence, now=self.now)
        reopened.commit(self.gateway, self.operator, second, self.evidence, 'e' * 64, now=self.now)
        with self.assertRaises(ApiError):
            reopened.commit(self.gateway, self.operator, operation, self.evidence, 'e' * 64, now=self.now)

    def test_relay_nonce_is_authorized_separately_and_cannot_finalize_an_attempt(self):
        operation = 'd' * 32
        permit = self.verify(self.prepare())
        relay = 'aabbccddee77'
        challenge = BootChallenge(18, b'r' * 8, b'2' * 16)
        incumbent = permit.origin, self.previous
        admit = self.authority.relay_admission(self.gateway, self.operator, operation, relay, challenge,
                                               incumbent, now=self.now + 5)
        decoded = self.verify(admit, now=self.now + 6)
        self.assertEqual((decoded.phase, decoded.evidence, decoded.expires_at),
                         (Phase.RELAY_ADMISSION, challenge, permit.expires_at))
        self.assertEqual(self.authority.relay_admission(self.gateway, self.operator, operation, relay, challenge, incumbent,
                                                        now=self.now + 6), admit)
        with self.assertRaises(ApiError):
            self.authority.relay_admission(self.gateway, self.operator, operation, self.previous, challenge,
                                           incumbent, now=self.now)
        with self.assertRaises(ApiError) as changed:
            self.authority.relay_admission(self.gateway, self.operator, operation, relay, challenge,
                                           (permit.origin, self.candidate), now=self.now + 7)
        self.assertEqual(changed.exception.detail, 'node_replacement_incumbent_changed')
        with self.assertRaises(ApiError):
            self.authority.commit(self.gateway, self.operator, operation, challenge, 'e' * 64, now=self.now + 6)

    def test_dedicated_anchor_stays_fixed_and_missing_seed_fails_closed(self):
        public = self.authority.public_key(self.gateway)
        self.assertEqual(len(public), 65)
        self.assertEqual(os.stat(self.key).st_mode & 0o777, 0o600)
        self.key.unlink()
        with self.assertRaises(ApiError):
            self.authority.public_key(self.gateway)
        self.assertFalse(self.key.exists())
        self.key.write_bytes(b'0' * 32)
        self.key.chmod(0o600)
        with self.assertRaises(ApiError):
            self.authority.public_key(self.gateway)

    def test_expired_permit_can_be_renewed_without_carrying_over_old_network_evidence(self):
        operation = 'd' * 32
        first = self.prepare()
        self.authority.welcome(self.gateway, self.operator, operation, self.evidence, now=self.now)
        renewed_at = self.now + 601
        with self.assertRaises(ApiError):
            self.authority.commit(self.gateway, self.operator, operation, self.evidence, 'e' * 64, now=renewed_at)
        second = self.prepare(now=renewed_at)
        self.assertNotEqual(first, second)
        with self.assertRaises(ApiError):
            self.authority.commit(self.gateway, self.operator, operation, self.evidence, 'e' * 64, now=renewed_at)
        new_evidence = BootChallenge(92, b'c' * 8, b'4' * 16)
        self.authority.welcome(self.gateway, self.operator, operation, new_evidence, now=renewed_at)
        committed = self.authority.commit(self.gateway, self.operator, operation, new_evidence, 'e' * 64, now=renewed_at)
        self.assertEqual(self.verify(committed, now=renewed_at).evidence, new_evidence)

    def test_expired_ticket_for_same_node_keeps_audit_and_cannot_commit_after_replacement(self):
        authority, gateway, actor = self.authority, self.gateway, self.operator
        initial, expired, replacement = 'd' * 32, 'c' * 32, 'b' * 32
        config_hash = 'e' * 64
        self.prepare(initial)
        authority.welcome(gateway, actor, initial, self.evidence, now=self.now)
        authority.commit(gateway, actor, initial, self.evidence, config_hash, now=self.now)
        old_permit = self.prepare(expired, previous=self.candidate, candidate='aabbccddee03')
        authority.welcome(gateway, actor, expired, self.evidence, now=self.now)
        expires = self.verify(old_permit).expires_at
        with self.registry.connection() as conn:
            old_row = dict(conn.execute('SELECT * FROM node_replacement_tickets WHERE operation_id=?', (expired,)).fetchone())

        def reserve(at):
            return self.prepare(replacement, previous=self.candidate, candidate='aabbccddee04', now=at)

        with self.assertRaises(ApiError) as pending:
            reserve(expires - 1)
        self.assertEqual(pending.exception.detail, 'node_replacement_ticket_conflict')
        permit = self.verify(reserve(expires), now=expires)
        self.assertEqual(permit.generation, 2)
        with self.registry.connection() as conn:
            retired = dict(conn.execute('SELECT * FROM node_replacement_tickets WHERE operation_id=?', (expired,)).fetchone())
            self.assertEqual(retired, {**old_row, 'state': 'expired'})
            self.assertEqual(tuple(conn.execute('SELECT device_uid,generation FROM node_replacement_bindings').fetchone()),
                             (self.candidate, 1))

        with self.assertRaises(ApiError) as withdrawn:
            authority.commit(gateway, actor, expired, self.evidence, config_hash, now=expires - 1)
        self.assertEqual(withdrawn.exception.detail, 'node_replacement_ticket_expired')
        authority.welcome(gateway, actor, replacement, self.evidence, now=expires)
        new_receipt = authority.commit(gateway, actor, replacement, self.evidence, config_hash, now=expires)
        with self.assertRaises(ApiError) as superseded:
            authority.commit(gateway, actor, expired, self.evidence, config_hash, now=expires + 1)
        self.assertEqual(superseded.exception.detail, 'node_replacement_ticket_expired')
        self.assertEqual(authority.commit(gateway, actor, replacement, self.evidence, config_hash, now=expires), new_receipt)
        self.assertTrue(authority.applied(gateway, actor, replacement)['is_current'])

    def test_expired_ticket_releases_same_candidate_for_another_node(self):
        old_permit = self.prepare()
        expires = self.verify(old_permit).expires_at
        authority, gateway, actor = self.authority, self.gateway, self.operator
        previous = 'aabbccddee77'

        def reserve(at):
            return authority.prepare(gateway, actor, 8, 'c' * 32, previous, self.candidate, 'e' * 64, previous, now=at)

        with self.assertRaises(ApiError) as pending:
            reserve(expires - 1)
        self.assertEqual(pending.exception.detail, 'node_replacement_ticket_conflict')
        permit = self.verify(reserve(expires), now=expires)
        self.assertEqual((permit.origin, permit.candidate_uid), (8, bytes.fromhex(self.candidate)))
        self.assertEqual(authority.applied(gateway, actor, 'd' * 32)['state'], 'expired')
        self.assertEqual(authority.applied(gateway, actor, 'c' * 32, now=expires)['state'], 'prepared')

    def test_resume_reuses_scope_and_retains_the_original_commit_through_restarts(self):
        authority, gateway, actor = self.authority, self.gateway, self.operator
        operation, configuration_hash, relay_uid = 'd' * 32, 'e' * 64, 'aabbccddee77'
        original_wire = self.prepare()
        original_digest = hashlib.sha256(original_wire).hexdigest()
        original_permit = self.verify(original_wire)
        original_relay = BootChallenge(18, b'r' * 8, b'2' * 16)
        authority.relay_admission(gateway, actor, operation, relay_uid, original_relay, (7, self.previous), now=self.now)
        authority.welcome(gateway, actor, operation, self.evidence, now=self.now)
        original = authority.commit(gateway, actor, operation, self.evidence, configuration_hash, now=self.now)
        with self.registry.connection() as conn:
            original_row = dict(conn.execute('SELECT * FROM node_replacement_tickets').fetchone())
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'node_replacement_applied_immutable'):
                conn.execute("UPDATE node_replacement_tickets SET state='prepared'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'node_replacement_applied_immutable'):
                conn.execute('DELETE FROM node_replacement_tickets')
        summary = authority.applied(gateway, actor, operation)
        self.assertEqual(summary, dict(operation_id=operation, node_id=7, device_uid=self.candidate,
            configuration_hash=configuration_hash, generation=1, state='applied', is_current=True,
            commit_digest=hashlib.sha256(original).hexdigest()))

        def resume(at, boot=self.evidence.boot_id):
            return authority.resume(gateway, actor, operation, self.candidate, boot, configuration_hash, now=at)

        with self.assertRaises(ApiError) as pending:
            resume(original_permit.expires_at - 1)
        self.assertEqual(pending.exception.detail, 'node_replacement_resume_pending')
        begin = original_permit.expires_at
        resumed_permit = resume(begin)
        scope = {'permit_digest': hashlib.sha256(resumed_permit).hexdigest()}
        decoded = self.verify(resumed_permit, now=begin)
        self.assertEqual((decoded.phase, decoded.operation_id, decoded.generation, decoded.issued_at),
                         (Phase.PERMIT, original_permit.operation_id, original_permit.generation, begin))
        authority = ReplacementAuthority(self.registry, self.key)
        self.assertEqual(resume(begin + 1), resumed_permit)
        with self.assertRaises(ApiError) as changed_boot:
            resume(begin + 1, self.evidence.boot_id + 1)
        self.assertEqual(changed_boot.exception.detail, 'node_replacement_resume_pending')

        with self.assertRaises(ApiError) as old_relay:
            authority.relay_admission(gateway, actor, operation, relay_uid, original_relay, (7, self.candidate),
                                      now=begin, **scope)
        self.assertEqual(old_relay.exception.detail, 'node_replacement_evidence_mismatch')
        fresh_relay = BootChallenge(original_relay.boot_id, original_relay.catalog_tag, b'3' * 16)
        for missing_or_earlier in (None, original_digest):
            with self.assertRaises(ApiError) as wrong_permit:
                authority.relay_admission(gateway, actor, operation, relay_uid, fresh_relay, (7, self.candidate),
                                          now=begin, permit_digest=missing_or_earlier)
            self.assertEqual(wrong_permit.exception.detail, 'node_replacement_evidence_mismatch')
        admit = authority.relay_admission(gateway, actor, operation, relay_uid, fresh_relay, (7, self.candidate),
                                          now=begin, **scope)
        self.assertEqual(self.verify(admit, now=begin).evidence, fresh_relay)
        self.assertEqual(authority.relay_admission(gateway, actor, operation, relay_uid, fresh_relay,
                                                   (7, self.candidate), now=begin + 1, **scope), admit)
        with self.assertRaises(ApiError):
            authority.welcome(gateway, actor, operation, self.evidence, now=begin, **scope)
        fresh = BootChallenge(self.evidence.boot_id, self.evidence.catalog_tag, b'3' * 16)
        with self.assertRaises(ApiError):
            authority.welcome(gateway, actor, operation, BootChallenge(fresh.boot_id + 1, fresh.catalog_tag, fresh.nonce),
                              now=begin, **scope)
        with self.assertRaises(ApiError):
            authority.commit(gateway, actor, operation, fresh, configuration_hash, now=begin, **scope)
        welcome = authority.welcome(gateway, actor, operation, fresh, now=begin, **scope)
        self.assertEqual(self.verify(welcome, now=begin).evidence, fresh)
        self.assertEqual(authority.welcome(gateway, actor, operation, fresh, now=begin + 1, **scope), welcome)
        resumed = authority.commit(gateway, actor, operation, fresh, configuration_hash, now=begin + 1, **scope)
        self.assertEqual(self.verify(resumed, now=begin + 1).evidence, fresh)
        self.assertNotEqual(resumed, original)
        authority = ReplacementAuthority(self.registry, self.key)
        self.assertEqual(authority.commit(gateway, actor, operation, fresh, configuration_hash, now=begin + 2, **scope),
                         resumed)
        self.assertEqual(authority.applied(gateway, actor, operation), summary)
        with self.registry.connection() as conn:
            self.assertEqual(dict(conn.execute('SELECT * FROM node_replacement_tickets').fetchone()), original_row)
            self.assertEqual(tuple(conn.execute('SELECT device_uid,generation FROM node_replacement_bindings').fetchone()),
                             (self.candidate, 1))

        renew_at = decoded.expires_at
        with self.assertRaises(ApiError) as expired:
            authority.commit(gateway, actor, operation, fresh, configuration_hash, now=renew_at, **scope)
        self.assertEqual(expired.exception.detail, 'node_replacement_ticket_expired')
        renewed_permit = resume(renew_at)
        self.assertEqual(self.verify(renewed_permit, now=renew_at).issued_at, renew_at)
        renewed_digest = hashlib.sha256(renewed_permit).hexdigest()
        new_evidence = BootChallenge(fresh.boot_id, fresh.catalog_tag, b'4' * 16)
        with self.assertRaises(ApiError) as prior_permit:
            authority.welcome(gateway, actor, operation, new_evidence, now=renew_at, **scope)
        self.assertEqual(prior_permit.exception.detail, 'node_replacement_evidence_mismatch')
        with self.assertRaises(ApiError) as prior_nonce:
            authority.welcome(gateway, actor, operation, fresh, now=renew_at, permit_digest=renewed_digest)
        self.assertEqual(prior_nonce.exception.detail, 'node_replacement_evidence_mismatch')
        with self.assertRaises(ApiError):
            authority.relay_admission(gateway, actor, operation, relay_uid, fresh_relay, (7, self.candidate),
                                      now=renew_at, permit_digest=renewed_digest)
        self.assertEqual(self.verify(authority.welcome(gateway, actor, operation, new_evidence, now=renew_at,
                                                       permit_digest=renewed_digest), now=renew_at).evidence,
                         new_evidence)

    def test_resume_and_prepare_are_mutually_exclusive_and_supersession_stays_visible(self):
        authority, gateway, actor = self.authority, self.gateway, self.operator
        operation, next_operation, configuration_hash = 'd' * 32, 'c' * 32, 'e' * 64
        original = self.verify(self.prepare())
        authority.welcome(gateway, actor, operation, self.evidence, now=self.now)
        authority.commit(gateway, actor, operation, self.evidence, configuration_hash, now=self.now)
        following_uid = 'aabbccddee03'
        next_permit = self.prepare(next_operation, previous=self.candidate, candidate=following_uid,
                                   now=original.expires_at)
        next_expires = self.verify(next_permit, original.expires_at).expires_at
        with self.assertRaises(ApiError) as blocked:
            authority.resume(gateway, actor, operation, self.candidate, self.evidence.boot_id + 1, configuration_hash,
                             now=next_expires - 1)
        self.assertEqual(blocked.exception.detail, 'node_replacement_ticket_conflict')
        resumed = authority.resume(gateway, actor, operation, self.candidate, self.evidence.boot_id + 1,
                                   configuration_hash, now=next_expires)
        with self.assertRaises(ApiError) as renewal_blocked:
            self.prepare(next_operation, previous=self.candidate, candidate=following_uid, now=next_expires)
        self.assertEqual(renewal_blocked.exception.detail, 'node_replacement_resume_pending')
        after = self.verify(resumed, next_expires).expires_at
        self.prepare(next_operation, previous=self.candidate, candidate=following_uid, now=after)
        authority.welcome(gateway, actor, next_operation, self.evidence, now=after)
        authority.commit(gateway, actor, next_operation, self.evidence, configuration_hash, now=after)
        self.assertFalse(authority.applied(gateway, actor, operation)['is_current'])
        self.assertTrue(authority.applied(gateway, actor, next_operation)['is_current'])
        with self.assertRaises(ApiError) as superseded:
            authority.resume(gateway, actor, operation, self.candidate, self.evidence.boot_id + 2, configuration_hash,
                             now=after)
        self.assertEqual(superseded.exception.detail, 'node_replacement_incumbent_changed')


class ActiveNodeDatabase:
    def __init__(self, nodes):
        self.nodes = nodes

    @contextmanager
    def connection(self, deployment):
        yield self

    @contextmanager
    def cursor(self):
        yield self

    def execute(self, query, values):
        if query.startswith('SELECT device_uid'):
            uid = self.nodes.get(values[0])
            self.result = (uid,) if uid else None
        elif len(values) == 1:
            self.result = (1,) if values[0] in self.nodes.values() else None
        else:
            candidate, origin = values
            self.result = (1,) if any(uid == candidate and node != origin for node, uid in self.nodes.items()) else None

    def fetchone(self):
        return self.result

    def close(self):
        pass


class ReplacementAuthorityHttpTests(unittest.TestCase):
    def test_gateway_with_admin_session_prepares_and_finalizes_the_registered_candidate(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        scope, current, candidate, relay = '001122334455', 'aabbccddee01', 'aabbccddee02', 'aabbccddee03'
        config_digest, operation = 'a' * 64, '4' * 32
        settings = Settings(str(folder / 'identities.sqlite'), secrets.token_urlsafe(36))
        registry = IdentityRegistry(settings.registry_path)
        factory = CertificateFactory()
        certificate = factory.identity(scope, 'gateway_api')
        registry.register(certificate, scope, scope, 'gateway_api')
        management = Mock()
        management.store.connection.side_effect = nullcontext
        claims = {'iss': 'https://identity.example.test/realms/modulinkr', 'sub': 'test-operator'}
        management.actor.return_value = {'claims': claims}
        app = create_app(settings, ActiveNodeDatabase({7: current, 9: relay}), registry, LocalIssuer(factory),
                         user_management=management)
        client = self.enterContext(TestClient(app))
        auth = {'x-modulinkr-proxy-key': settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                'x-modulinkr-client-cert': quote(certificate)}
        owner = hashlib.sha256(json.dumps([claims['iss'], claims['sub']], separators=(',', ':')).encode()).hexdigest()
        admin = {**auth, 'authorization': 'Bearer test-admin'}
        runtime = {**auth, 'x-modulinkr-actor': owner}
        base = '/api/v1/node-replacement-tickets'
        authority_path = base + '/authority'
        self.assertEqual(client.get(authority_path).status_code, 401)
        authority = client.get(authority_path, headers=auth)
        self.assertEqual(authority.status_code, 200, authority.text)
        self.assertEqual(authority.headers['cache-control'], 'no-store')
        anchor = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), bytes.fromhex(authority.json()['public_key']))

        prepare = dict(operation_id=operation, previous_device_uid=current, device_uid=candidate,
                       configuration_hash=config_digest)
        self.assertEqual(client.post(base + '/nodes/7', headers=auth, json=prepare).status_code, 401)
        reserved = client.post(base + '/nodes/7', headers=admin, json=prepare)
        self.assertEqual(reserved.status_code, 200, reserved.text)

        def verify_response(response, phase, now=None):
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            verified = verify(anchor, base64.b64decode(response.json()['ticket']),
                              deployment_uid=bytes.fromhex(scope), gateway_uid=bytes.fromhex(scope),
                              now=int(time.time()) if now is None else now)
            self.assertEqual(verified.phase, phase)
            return verified

        original_permit = verify_response(reserved, Phase.PERMIT)
        path = base + '/operations/' + operation
        prepared = client.get(path + '/applied', headers=admin)
        self.assertEqual(prepared.status_code, 200, prepared.text)
        self.assertEqual((prepared.json()['state'], prepared.json()['is_current'], prepared.json()['commit_digest']),
                         ('prepared', False, None))
        proof = dict(boot_id=10, catalog_tag='c' * 16, nonce='b' * 32)
        final = {**proof, 'configuration_hash': config_digest}
        self.assertEqual(client.post(path + '/commit', headers=admin, json=final).status_code, 409)
        original_digest = hashlib.sha256(base64.b64decode(reserved.json()['ticket'])).hexdigest()
        admission = client.post(path + '/relay-admission', headers=runtime,
                                json={**proof, 'relay_device_uid': relay, 'node_id': 7, 'permit_digest': original_digest})
        verify_response(admission, Phase.RELAY_ADMISSION)
        self.assertEqual(client.post(path + '/welcome', headers=auth, json=proof).status_code, 403)
        verify_response(client.post(path + '/welcome', headers=runtime, json=proof), Phase.WELCOME)
        self.assertEqual(client.post(path + '/commit', headers=runtime, json=final).status_code, 401)
        commit_response = client.post(path + '/commit', headers=admin, json=final)
        committed = verify_response(commit_response, Phase.COMMIT)
        self.assertEqual(committed.candidate_uid, bytes.fromhex(candidate))

        self.assertEqual(client.get(path + '/applied').status_code, 401)
        self.assertEqual(client.get(path + '/applied', headers=runtime).status_code, 401)
        applied = client.get(path + '/applied', headers=admin)
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.headers['cache-control'], 'no-store')
        self.assertEqual(applied.json(), dict(operation_id=operation, node_id=7, device_uid=candidate,
            configuration_hash=config_digest, generation=1, state='applied', is_current=True,
            commit_digest=hashlib.sha256(base64.b64decode(commit_response.json()['ticket'])).hexdigest()))
        body = dict(device_uid=candidate, boot_id=proof['boot_id'] + 1, configuration_hash=config_digest)
        self.assertEqual(client.post(path + '/resume', json=body, headers=runtime).status_code, 401)
        self.assertEqual(client.post(path + '/resume', json=body, headers=admin).status_code, 409)
        later = original_permit.expires_at
        with patch('api.node_replacement_routes.time', SimpleNamespace(time=lambda: later)):
            self.assertEqual(client.post(path + '/resume', json={**body, 'configuration_hash': 'f' * 64},
                                         headers=admin).status_code, 409)
            management.actor.return_value = {'claims': {**claims, 'sub': 'another-admin'}}
            self.assertEqual(client.get(path + '/applied', headers=admin).status_code, 403)
            self.assertEqual(client.post(path + '/resume', json=body, headers=admin).status_code, 403)
            management.actor.return_value = {'claims': claims}
            new_permit = client.post(path + '/resume', json=body, headers=admin)
            verified = verify_response(new_permit, Phase.PERMIT, now=later)
            self.assertEqual((verified.operation_id, verified.generation), (committed.operation_id, committed.generation))
            self.assertEqual(client.post(path + '/resume', json=body, headers=admin).json(), new_permit.json())
            self.assertEqual(client.post(path + '/commit', json=final, headers=admin).status_code, 409)
            fresh = {**proof, 'boot_id': body['boot_id'], 'nonce': 'd' * 32}
            missing = client.post(path + '/welcome', json=fresh, headers=runtime)
            self.assertEqual(missing.status_code, 409)
            self.assertEqual(missing.json()['error']['code'], 'node_replacement_evidence_mismatch')
            invalid = client.post(path + '/welcome', json={**fresh, 'permit_digest': 'malformed'}, headers=runtime)
            self.assertEqual(invalid.status_code, 422)
            fresh['permit_digest'] = hashlib.sha256(base64.b64decode(new_permit.json()['ticket'])).hexdigest()
            verify_response(client.post(path + '/welcome', json=fresh, headers=runtime), Phase.WELCOME, now=later)
            wrong_commit = {**fresh, 'configuration_hash': config_digest, 'permit_digest': '1' * 64}
            self.assertEqual(client.post(path + '/commit', json=wrong_commit, headers=admin).json()['error']['code'],
                             'node_replacement_evidence_mismatch')
            verify_response(client.post(path + '/commit', json={**fresh, 'configuration_hash': config_digest},
                                        headers=admin), Phase.COMMIT, now=later)
            self.assertEqual(client.get(path + '/applied', headers=admin).json(), applied.json())
