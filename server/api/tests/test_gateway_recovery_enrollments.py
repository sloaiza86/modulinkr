import base64
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, utils
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import test_security
from shared.backup.equipment_registry_custody import EquipmentRegistryCustody, EquipmentRegistryCustodyError
from test_equipment_recovery_export import ProjectionDatabase
from test_equipment_registry_publication import EPOCH, NOW, Writer
from test_postgres_queries import PostgresAdapter, PostgresProcess, identity_ingest
from api import gateway_recovery_ticket as recovery
from api.errors import ApiError
from api.gateway_replacement import (PROOF_CONTEXT, ReplacementActivation, ReplacementPreparation,
                                     activate_replacement, prepare_replacement)


PATH = '/api/v1/devices/gateway-recovery-enrollments'
NODE_UID = '102030405060'
OTHER_UID = '102030405061'
OTHER_DEPLOYMENT = '010203040507'


def public_key(private_key=None):
    private_key = private_key or ec.generate_private_key(ec.SECP256R1())
    return private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()


class GatewayRecoveryFixtures:
    setUpClass = classmethod(test_security.SecurityTests.setUpClass.__func__)

    def setUp(self):
        test_security.SecurityTests.setUp(self)
        self.gateway = self.gateway_headers(self.deployment)
        self.bindings = {self.deployment: {7: NODE_UID}, OTHER_DEPLOYMENT: {7: NODE_UID}}
        self.database.connection = Mock(side_effect=self.deployment_connection)
        self.payload = dict(node_id=7, device_uid=NODE_UID, public_key=public_key(), boot_id=18)

    def gateway_headers(self, deployment):
        certificate = self.factory.identity(deployment, 'gateway_api')
        self.registry.register(certificate, deployment, deployment, 'gateway_api')
        return {key: value for key, value in self.headers.items() if key != 'x-modulinkr-actor'} | {
            'x-modulinkr-client-cert': quote(certificate)}

    def deployment_connection(self, deployment):
        cursor = Mock()

        def find_node(statement, parameters):
            self.assertEqual(statement, 'SELECT device_uid FROM nodes WHERE node_id=%s')
            uid = self.bindings[deployment].get(parameters[0])
            cursor.fetchone.return_value = (uid,) if uid is not None else None

        cursor.execute.side_effect = find_node
        return nullcontext(Mock(cursor=Mock(return_value=nullcontext(cursor))))

    def enroll(self, headers=None, **changes):
        return self.client.post(PATH, headers=headers if headers is not None else self.gateway,
                                json={**self.payload, **changes})

    def records(self):
        with self.registry.connection() as conn:
            return [tuple(row) for row in conn.execute('''SELECT deployment_id,device_uid,node_id,public_key,boot_id,first_generation
                FROM gateway_recovery_enrollments''')]


class GatewayRecoveryEnrollmentTests(GatewayRecoveryFixtures, unittest.TestCase):
    def test_revision_list_reports_only_current_enrollment_for_this_gateway_and_node(self):
        def status(headers):
            response = self.client.get('/api/v1/node-configurations/7/revisions', headers=headers)
            self.assertEqual(response.status_code, 200)
            return response.json()

        self.app.state.node_config_store.list = Mock(return_value=[])
        empty = dict(revisions=[], recovery_enrollment=None)
        self.assertEqual(status(self.gateway), empty)
        self.assertEqual(self.enroll().status_code, 200)
        self.assertEqual(status(self.gateway), dict(revisions=[], recovery_enrollment={
            'device_uid': NODE_UID, 'state': 'enrolled'}))
        self.assertEqual(status(self.gateway_headers(OTHER_DEPLOYMENT)), empty)
        self.assertEqual(status(self.headers), empty)
        self.bindings[self.deployment][7] = OTHER_UID
        self.assertEqual(status(self.gateway), empty)
        self.bindings[self.deployment][7] = NODE_UID
        with self.registry.connection() as conn:
            conn.execute('INSERT INTO node_replacement_bindings VALUES(?,?,?,?)', (self.deployment, 7, OTHER_UID, 1))
        self.assertEqual(status(self.gateway), empty)

    def test_radio_registry_uses_current_gateway_and_is_optional(self):
        path = '/api/v1/devices/equipment-registry-radio'
        response = self.client.post(path, headers=self.gateway, json={'action': 'status'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'enabled': False})
        extra = self.client.post(path, headers=self.gateway, json={'action': 'status', 'operation_id': 'a' * 32})
        self.assertEqual(extra.status_code, 422, extra.text)

    def test_gateway_enrolls_without_operator_session_and_retries_the_same_identity(self):
        first = self.enroll()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json(), {'state': 'enrolled', **self.payload})
        self.assertEqual(self.enroll(boot_id=19).status_code, 200)
        self.assertEqual(self.enroll().json(), first.json())
        self.assertEqual(self.records(), [(self.deployment, NODE_UID, 7, bytes.fromhex(self.payload['public_key']), 19, 0)])
        self.bindings[self.deployment] = {8: NODE_UID}
        old = self.enroll()
        self.assertEqual(old.status_code, 409)
        self.assertEqual(old.json()['error']['code'], 'gateway_recovery_node_not_bound')
        current = self.enroll(node_id=8, boot_id=20)
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json(), {'state': 'enrolled', **self.payload, 'node_id': 8, 'boot_id': 20})
        self.assertEqual(self.records(), [(self.deployment, NODE_UID, 8, bytes.fromhex(self.payload['public_key']), 20, 0)])
        self.assertEqual(self.issuer.calls, 0)
        self.assertEqual([item.args for item in self.database.connection.call_args_list], [(self.deployment,)] * 5)

    def test_rejects_reuse_across_nodes_and_deployments_and_key_rotation(self):
        self.bindings[self.deployment][8] = OTHER_UID
        self.bindings[OTHER_DEPLOYMENT][8] = OTHER_UID
        other_gateway = self.gateway_headers(OTHER_DEPLOYMENT)
        self.assertEqual(self.enroll().status_code, 200)
        for headers, updates in ((self.gateway, {'public_key': public_key()}),
                                 (self.gateway, {'node_id': 8, 'device_uid': OTHER_UID}),
                                 (other_gateway, {'public_key': public_key()}),
                                 (other_gateway, {'node_id': 8, 'device_uid': OTHER_UID})):
            with self.subTest(updates=updates):
                result = self.enroll(headers, **updates)
                self.assertEqual(result.status_code, 409, result.text)
                self.assertEqual(result.json()['error']['code'], 'gateway_recovery_enrollment_conflict')
        self.assertEqual(len(self.records()), 1)

    def test_requires_binding_in_principal_schema_and_honors_confirmed_replacement(self):
        del self.bindings[self.deployment][7]
        result = self.enroll()
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json()['error']['code'], 'gateway_recovery_node_not_bound')
        self.database.connection.assert_called_once_with(self.deployment)
        self.bindings[self.deployment][7] = NODE_UID
        with self.registry.connection() as conn:
            conn.execute('INSERT INTO node_replacement_bindings VALUES(?,?,?,?)', (self.deployment, 7, OTHER_UID, 1))
        denied = self.enroll()
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(denied.json()['error']['code'], 'gateway_recovery_node_not_bound')
        self.assertEqual(self.records(), [])

    def test_rejects_invalid_public_key_and_non_authoritative_or_revoked_gateway(self):
        not_a_point = self.enroll(public_key='04' + '00' * 64)
        self.assertEqual(not_a_point.status_code, 422)
        self.assertEqual(not_a_point.json()['error']['code'], 'gateway_recovery_recipient_invalid')
        self.assertEqual(self.enroll(boot_id=True).status_code, 422)
        self.assertEqual(self.enroll({}).status_code, 401)
        self.assertEqual(self.enroll(self.headers).json()['error']['code'], 'gateway_identity_retired')

        authenticate = self.registry.authenticate

        def revoke_after_authentication(pem):
            owner = authenticate(pem)
            self.registry.revoke(owner.fingerprint)
            return owner

        with patch.object(self.registry, 'authenticate', side_effect=revoke_after_authentication):
            denied = self.enroll()
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()['error']['code'], 'gateway_identity_retired')
        self.database.connection.assert_not_called()
        self.assertEqual(self.records(), [])


class GatewayRecoveryTransitionFixture(GatewayRecoveryFixtures):
    def setUp(self):
        super().setUp()
        self.target = '102030405067'
        self.operation = 'a' * 32
        self.recipient = ec.generate_private_key(ec.SECP256R1())
        self.payload['public_key'] = public_key(self.recipient)
        self.challenge = dict(device_uid=NODE_UID, previous_gateway_uid=self.deployment, operation_id=self.operation,
                              previous_generation=0, boot_id=18, nonce='b' * 32, radio_key='01' * 16)
        self.management = Mock()
        self.management.store.connection.side_effect = nullcontext

        def actor(token, gateway, conn, *, admin):
            self.assertTrue(admin)
            if token not in ('operator-token', 'renewed-token', 'other-operator'):
                raise ApiError(403, 'user_administration_required')
            return {'claims': {'iss': 'https://identity.example.test',
                               'sub': 'other' if token == 'other-operator' else 'operator'}}

        self.management.actor.side_effect = actor
        self.app.state.user_management = self.management

    def authority(self):
        reply = self.client.get('/api/v1/node-replacement-tickets/authority', headers=self.gateway)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()['public_key']

    def prepare_target(self, previous, target, operation):
        api_key, api_csr = self.factory.request(target, 'gateway_api')
        mqtt_key, mqtt_csr = self.factory.request(target, 'gateway_mqtt')
        identity = dict(deployment_id=self.deployment, previous_device_uid=previous, device_uid=target,
                        operation_id=operation)
        candidate = prepare_replacement(self.registry, self.settings, self.issuer,
                                        ReplacementPreparation(**identity, api_csr=api_csr, mqtt_csr=mqtt_csr))
        challenge = base64.b64decode(candidate['challenge'])

        def sign(key, purpose):
            material = PROOF_CONTEXT + purpose + b'\0' + challenge
            return base64.b64encode(key.sign(material, padding.PKCS1v15(), hashes.SHA256())).decode('ascii')

        proof = ReplacementActivation(**identity, api_signature=sign(api_key, b'gateway_api'),
                                      mqtt_signature=sign(mqtt_key, b'gateway_mqtt'))
        return {**self.gateway, 'x-modulinkr-client-cert': quote(candidate['api_certificate'])}, proof

    def transition(self, gateway, *, node_id=7, token='operator-token', **changes):
        headers = gateway if token is None else {**gateway, 'authorization': f'Bearer {token}'}
        return self.client.post(f'{PATH}/{node_id}/transition', headers=headers, json={**self.challenge, **changes})

    def invite(self, gateway, *, token='operator-token', operation_id=None):
        headers = gateway if token is None else {**gateway, 'authorization': f'Bearer {token}'}
        return self.client.post(f'{PATH}/invitation', headers=headers, json={'operation_id': operation_id or self.operation})

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json(), {'error': {'code': code}})


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PostgreSQL temporal no configurado')
class GatewayRecoveryPostgresTests(GatewayRecoveryTransitionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.pg = PostgresProcess()
        self.addCleanup(self.pg.close)
        self.adapter = PostgresAdapter(self.pg)
        self.database.connection = self.adapter.connection
        self.stats = dict.fromkeys(('reg_bad', 'reg_ok', 'reg_synced', 'materialized',
                                    'inserted', 'dup', 'quarantined', 'msg_bad'), 0)
        self.catalogs = {}
        for deployment, node, uid in ((self.deployment, 7, NODE_UID), (self.deployment, 8, OTHER_UID),
                                      (OTHER_DEPLOYMENT, 8, OTHER_UID)):
            catalog = dict(schema_version='4.0', deployment_id=deployment, node_id=node, device_uid=uid,
                           catalog_tag='0011223344556677', name='Sensor', reads=[dict(id='temp', name='Temperatura', unit='C', scale=1)])
            identity_ingest.register(self.pg, node, catalog, self.stats)
            self.catalogs[deployment, node] = catalog
        self.authority()
        self.assertEqual(self.enroll().status_code, 200)
        self.assertEqual(self.enroll(node_id=8, device_uid=OTHER_UID, public_key=public_key()).status_code, 200)
        self.target_headers, replacement = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, replacement)

    def record(self, reading, *, deployment=None, lora=True):
        deployment = deployment or self.deployment
        catalog = self.catalogs[deployment, reading['node_id']]
        payload = dict(origin=reading['node_id'], catalog_tag=catalog['catalog_tag'], v=[21],
                       **{key: reading[key] for key in ('boot_id', 'device_uid', 'ts', 'seq')})
        identity_ingest.telemetry(self.pg, 255 if lora else reading['node_id'],
                                  dict(deployment_id=deployment, samples=[payload]), self.stats)

    def check(self, *samples, headers=None, operation=None):
        return self.client.post(f'{PATH}/observations', headers=self.target_headers if headers is None else headers,
                                json={'operation_id': operation or self.operation, 'samples': samples})

    def test_exact_published_readings_and_lineage_are_verified_in_active_postgres_schema(self):
        sample = dict(node_id=7, device_uid=NODE_UID, boot_id=19, ts=1780000000, seq=7)
        other = dict(sample, node_id=8, device_uid=OTHER_UID, seq=8)
        early = dict(sample, seq=5)
        before_reboot = dict(sample, boot_id=18, seq=6)
        supernode_only = dict(other, seq=9)
        self.record(early)
        self.assertEqual(self.transition(self.target_headers).status_code, 200)
        self.assertEqual(self.transition(self.target_headers, node_id=8, device_uid=OTHER_UID).status_code, 200)
        self.record(before_reboot)
        self.record(sample)
        self.record(other, deployment=OTHER_DEPLOYMENT)
        self.record(supernode_only, lora=False)
        with self.registry.connection() as conn:
            conn.execute('UPDATE gateway_recovery_operators SET authorized_until=1')

        with patch('api.enrollment_routes.policy_applied', return_value=False):
            self.assert_error(self.check(sample), 503, 'gateway_recovery_broker_pending')
        with patch('api.enrollment_routes.policy_applied', return_value=True) as ready:
            result = self.check(sample, other)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.headers['cache-control'], 'no-store')
            self.assertEqual(result.json(), {'operation_id': self.operation, 'generation': 1, 'confirmed': [sample]})
            self.assertTrue(ready.call_args.kwargs['confirmed_revocations'])
            self.assertTrue(ready.call_args.kwargs['since'] > 0)
            for candidate in (early, before_reboot, supernode_only, dict(sample, seq=99)):
                self.assertEqual(self.check(candidate).json()['confirmed'], [], candidate)
            self.assert_error(self.check(sample, sample), 422, 'gateway_recovery_observations_invalid')
            self.assert_error(self.check(sample, headers=self.gateway), 403, 'client_certificate_not_authorized')
            self.assert_error(self.check(sample, operation='c' * 32), 409, 'gateway_recovery_target_changed')

            old_activation = ready.call_args.kwargs['since']
            reinstall_operation = 'd' * 32
            reinstalled, proof = self.prepare_target(self.target, self.target, reinstall_operation)
            activate_replacement(self.registry, self.settings, proof)
            with self.registry.connection() as conn:
                conn.execute('UPDATE gateway_replacements SET activated_at=? WHERE operation_id=?',
                             (old_activation + 1, reinstall_operation))
            self.assert_error(self.check(sample), 403, 'client_certificate_not_authorized')
            self.assertEqual(self.check(sample, headers=reinstalled).json()['confirmed'], [sample])
            self.assertEqual(ready.call_args.kwargs['since'], old_activation + 1)

            self.pg.query(f'UPDATE ml_{self.deployment}.nodes SET device_uid=$1 WHERE node_id=7', ('102030405062',))
            self.assertEqual(self.check(sample, headers=reinstalled).json()['confirmed'], [])
        self.assertEqual(self.adapter.active, 0)


class GatewayRecoveryTransitionTests(GatewayRecoveryTransitionFixture, unittest.TestCase):
    def store_protected_receipt(self, **changes):
        receipt = dict(state='activated', deployment_id=self.deployment, anchor_operation=self.operation,
                       gateway_uid=self.target, previous_gateway_uid=self.deployment, radio_generation=1,
                       gateway_uid_is_new=True, radio_profile_sha256=None, **changes)
        with self.registry.connection() as conn:
            conn.execute('CREATE TABLE equipment_recovery_activations(deployment_id TEXT PRIMARY KEY, receipt TEXT)')
            conn.execute('INSERT INTO equipment_recovery_activations VALUES (?,?)', (self.deployment, json.dumps(receipt)))
        return receipt

    def test_protected_recovery_requires_the_verified_profile_and_a_fresh_gateway_uid(self):
        self.authority()
        self.assertEqual(self.enroll().status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        receipt = self.store_protected_receipt()
        self.assert_error(self.invite(target), 409, 'gateway_recovery_profile_invalid')
        self.assert_error(self.transition(target), 409, 'gateway_recovery_profile_invalid')
        for changes in (dict(gateway_uid_is_new=False), dict(radio_generation=2), dict(previous_gateway_uid=OTHER_UID)):
            with self.subTest(changes=changes), self.registry.connection() as conn:
                conn.execute('UPDATE equipment_recovery_activations SET receipt=?',
                             (json.dumps(receipt | {'radio_profile_sha256': 'c' * 64} | changes),))
            self.assert_error(self.invite(target), 409, 'gateway_recovery_profile_invalid')
        with self.registry.connection() as conn:
            conn.execute('UPDATE equipment_recovery_activations SET receipt=?',
                         (json.dumps(receipt | {'radio_profile_sha256': 'c' * 64}),))
        reply = self.invite(target)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()['previous_profile_sha256'], 'c' * 64)
        self.assert_error(self.transition(target), 503, 'equipment_registry_publication_unavailable')
        with self.registry.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_transitions').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_radio_generations').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_issues').fetchone()[0], 0)

    def test_first_protected_ticket_inhibits_old_profile_before_signing_and_reuses_reservation(self):
        anchor = self.authority()
        self.assertEqual(self.enroll().status_code, 200)
        self.bindings[self.deployment][8] = OTHER_UID
        self.assertEqual(self.enroll(node_id=8, device_uid=OTHER_UID, public_key=public_key()).status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        receipt = self.store_protected_receipt(epoch=EPOCH, generation=1)
        profile = 'c' * 64
        with self.registry.connection() as conn:
            conn.execute('UPDATE equipment_recovery_activations SET receipt=?',
                         (json.dumps(receipt | {'radio_profile_sha256': profile}),))

        runtime = self.app.state.equipment_registry
        config = runtime.config_root / self.deployment
        runtime.config_root.mkdir(mode=0o700)
        config.mkdir(mode=0o700)
        manifest = config / 'publication.json'
        manifest.write_text(json.dumps(dict(epoch=EPOCH, initial_generation=1)), encoding='ascii')
        manifest.chmod(0o600)
        custody = EquipmentRegistryCustody.initialize(config / 'custody', Ed25519PrivateKey.generate(), clock=lambda: NOW)
        writer = Writer(custody, runtime.state_root / (self.deployment + '.sqlite'))
        checkpoint = dict(version=1, deployment_id=self.deployment, epoch=EPOCH, generation=1,
                          authority_public_key=anchor, predecessor_roots=[self.deployment], nodes=[],
                          radio_profile_sha256=profile)
        previous = dict(deployment_id=self.deployment, epoch=EPOCH, expected_generation=0, operation_id='ed' * 16)
        custody.reserve(**previous)
        custody.commit(json.dumps(checkpoint, sort_keys=True, separators=(',', ':')).encode('ascii'), **previous)
        request = dict(deployment_id=self.deployment, operation_id='ad' * 16, snapshot_id='bd' * 32,
                       challenge=b'e' * 32, expires_at=NOW + 60)
        runtime.database = ProjectionDatabase()
        runtime.database.holders = [(7, NODE_UID, False), (8, OTHER_UID, False)]

        def verify_reservation(*args, **kwargs):
            with self.assertRaisesRegex(EquipmentRegistryCustodyError, 'custody_pending'):
                custody.attest(**request)
            return recovery.seal(*args, **kwargs)

        with patch('api.equipment_registry_runtime.load_equipment_registry_writer', return_value=writer), \
                patch('api.enrollment_routes.seal', side_effect=verify_reservation) as signer:
            self.assert_error(self.transition(target, nonce='0' * 32), 422, 'gateway_recovery_ticket_invalid')
            self.assertEqual(writer.requests, [])
            self.assertEqual(self.transition(target).status_code, 200)
            signer.assert_called_once()
        published = json.loads(base64.b64decode(custody.attest(**request)['checkpoint'], validate=True))
        self.assertEqual((published['generation'], published['predecessor_roots']), (2, [self.deployment, self.target]))
        self.assertNotIn('radio_profile_sha256', published)

        with patch('api.equipment_registry_runtime.load_equipment_registry_writer', return_value=writer) as loader:
            renewed = self.transition(target, node_id=8, device_uid=OTHER_UID)
            self.assertEqual(renewed.status_code, 200, renewed.text)
            loader.assert_not_called()
        self.assertEqual(json.loads(base64.b64decode(custody.attest(**request)['checkpoint'])), published)

    def test_only_active_target_with_same_operator_and_key_can_issue_across_nodes(self):
        anchor = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(self.authority()))
        self.assertEqual(self.enroll().status_code, 200)
        self.bindings[self.deployment][8] = OTHER_UID
        self.assertEqual(self.enroll(node_id=8, device_uid=OTHER_UID, public_key=public_key()).status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        self.assert_error(self.transition(self.gateway), 409, 'gateway_recovery_target_changed')
        self.assert_error(self.transition(target), 403, 'client_certificate_not_authorized')
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.transition(self.gateway), 403, 'client_certificate_not_authorized')
        self.assert_error(self.transition(target, token=None), 403, 'gateway_recovery_invitation_required')
        self.assert_error(self.transition(target, token='normal-user'), 403, 'user_administration_required')
        self.assert_error(self.transition(target, device_uid=OTHER_UID), 409, 'gateway_recovery_node_not_bound')
        self.assert_error(self.transition(target, boot_id=17), 409, 'gateway_recovery_enrollment_not_current')
        self.assert_error(self.transition(target, operation_id='d' * 32), 409, 'gateway_recovery_target_changed')

        issued = self.transition(target)
        self.assertEqual(issued.status_code, 200, issued.text)
        self.assertEqual(issued.headers['cache-control'], 'no-store')
        self.assertEqual(set(issued.json()), {'ticket', 'envelope', 'generation'})
        self.assertEqual(issued.json()['generation'], 1)
        ticket = base64.b64decode(issued.json()['ticket'], validate=True)
        envelope = base64.b64decode(issued.json()['envelope'], validate=True)
        signature = utils.encode_dss_signature(int.from_bytes(ticket[-64:-32], 'big'), int.from_bytes(ticket[-32:], 'big'))
        anchor.verify(signature, recovery.DOMAIN + ticket[:-64], ec.ECDSA(hashes.SHA256()))
        ephemeral = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), envelope[:65])
        shared = self.recipient.exchange(ec.ECDH(), ephemeral)
        context = recovery.ENVELOPE_DOMAIN + ticket[:recovery.SCOPE.size]
        key = HKDF(algorithm=hashes.SHA256(), length=16, salt=bytes.fromhex(self.challenge['nonce']), info=context).derive(shared)
        self.assertEqual(AESGCM(key).decrypt(envelope[65:77], envelope[77:], context + envelope[:65]),
                         bytes.fromhex(self.challenge['radio_key']))
        self.assertEqual(self.transition(target, token='renewed-token', node_id=8, device_uid=OTHER_UID).status_code, 200)
        self.assert_error(self.transition(target, node_id=8, device_uid=OTHER_UID, radio_key='02' * 16),
                          409, 'gateway_recovery_transition_conflict')
        self.assert_error(self.transition(target, token='other-operator'), 409, 'gateway_recovery_transition_conflict')
        with self.registry.connection() as conn:
            rows = conn.execute('SELECT radio_key_digest FROM gateway_recovery_transitions').fetchall()
        self.assertEqual([row[0] for row in rows], [sha256(bytes.fromhex(self.challenge['radio_key'])).digest()])

    def test_signing_requires_existing_anchor_and_seed_and_does_not_create_either(self):
        self.assertEqual(self.enroll().status_code, 200)
        seed = Path(self.settings.registry_path).with_name('node-replacement.key')
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.invite(target), 503, 'node_replacement_authority_unavailable')
        self.assert_error(self.transition(target), 503, 'node_replacement_authority_unavailable')
        self.assertFalse(seed.exists())
        self.assertEqual(self.client.get('/api/v1/node-replacement-tickets/authority', headers=target).status_code, 200)
        seed.unlink()
        self.assert_error(self.invite(target), 503, 'node_replacement_authority_unavailable')
        self.assert_error(self.transition(target), 503, 'node_replacement_authority_unavailable')
        self.assertFalse(seed.exists())
        with self.registry.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM node_replacement_authorities').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_transitions').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_operators').fetchone()[0], 0)

    def test_invitation_grants_only_the_current_gateway_a_bounded_machine_authorization(self):
        anchor = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(self.authority()))
        self.assertEqual(self.enroll().status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        self.assert_error(self.invite(self.gateway), 409, 'gateway_recovery_target_changed')
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.invite(self.gateway), 403, 'client_certificate_not_authorized')
        self.assert_error(self.invite(target, token=None), 401, 'user_identity_required')
        self.assert_error(self.invite(target, token='normal-user'), 403, 'user_administration_required')
        self.assert_error(self.transition(target, token=None), 403, 'gateway_recovery_invitation_required')

        utc = 1_800_000_000
        with patch('api.enrollment_routes.time', return_value=utc):
            invited = self.invite(target)
            self.assertEqual(invited.status_code, 200, invited.text)
            self.assertEqual(invited.headers['cache-control'], 'no-store')
            response = invited.json()
            self.assertEqual(set(response), {'invitation', 'generation', 'previous_gateway_uid',
                                            'committed_radio_key_sha256'})
            self.assertEqual((response['generation'], response['previous_gateway_uid']), (1, self.deployment))
            self.assertIsNone(response['committed_radio_key_sha256'])
            invitation = base64.b64decode(response['invitation'], validate=True)
            self.assertEqual(len(invitation), 111)
            self.assertEqual(recovery.INVITATION_SCOPE.unpack(invitation[:-64]), (
                1, bytes.fromhex(self.deployment), bytes.fromhex(self.deployment), bytes.fromhex(self.target),
                bytes.fromhex(self.operation), 1, utc, utc + 600))
            signature = utils.encode_dss_signature(int.from_bytes(invitation[-64:-32], 'big'), int.from_bytes(invitation[-32:], 'big'))
            anchor.verify(signature, recovery.INVITATION_DOMAIN + invitation[:-64], ec.ECDSA(hashes.SHA256()))
            with self.registry.connection() as conn:
                self.assertEqual(conn.execute('SELECT authorized_until FROM gateway_recovery_operators').fetchone()[0], utc + 600)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_transitions').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_recovery_radio_generations').fetchone()[0], 0)
            self.assert_error(self.invite(target, token='other-operator'), 409, 'gateway_recovery_transition_conflict')
            self.assert_error(self.transition(target, token='other-operator'), 409, 'gateway_recovery_transition_conflict')
            self.assert_error(self.transition(target, token='normal-user'), 403, 'user_administration_required')
            self.assert_error(self.transition({**target, 'authorization': ''}, token=None), 401, 'user_identity_required')
            actor_calls = self.management.actor.call_count
            accepted = self.transition(target, token=None)
            self.assertEqual(accepted.status_code, 200, accepted.text)
            self.assertEqual(self.management.actor.call_count, actor_calls)

        with patch('api.enrollment_routes.time', return_value=utc + 600):
            self.assert_error(self.transition(target, token=None), 403, 'gateway_recovery_invitation_required')
            renewed = self.invite(target, token='renewed-token')
            self.assertEqual(renewed.status_code, 200, renewed.text)
            self.assertEqual(renewed.json()['committed_radio_key_sha256'],
                             sha256(bytes.fromhex(self.challenge['radio_key'])).hexdigest())
            self.assertEqual(self.transition(target, token=None).status_code, 200)

        with self.registry.connection() as conn:
            conn.execute('UPDATE certificates SET revoked_at=0 WHERE device_uid=? AND purpose=?', (self.target, 'gateway_api'))
        self.assert_error(self.invite(target), 403, 'client_certificate_not_authorized')
        self.assert_error(self.transition(target, token=None), 403, 'client_certificate_not_authorized')

    def test_invitation_rejects_an_inconsistent_radio_key_commitment(self):
        self.authority()
        self.assertEqual(self.enroll().status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assertEqual(self.transition(target).status_code, 200)
        with self.registry.connection() as conn:
            conn.execute('UPDATE gateway_recovery_radio_generations SET radio_key_digest=?', ('x' * 32,))
        self.assert_error(self.invite(target), 409, 'gateway_recovery_transition_conflict')
        with self.registry.connection() as conn:
            conn.execute('UPDATE gateway_recovery_radio_generations SET radio_key_digest=?', (b'x' * 32,))
        self.assert_error(self.invite(target), 409, 'gateway_recovery_transition_conflict')
        with self.registry.connection() as conn:
            conn.execute('DELETE FROM gateway_recovery_radio_generations')
        self.assert_error(self.invite(target), 409, 'gateway_recovery_transition_conflict')

    def test_invitation_rejects_an_activated_reinstallation_without_physical_change(self):
        self.authority()
        reinstalled, proof = self.prepare_target(self.deployment, self.deployment, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.invite(reinstalled), 409, 'gateway_recovery_generation_invalid')

    def test_invitation_after_reinstallation_identifies_the_previous_physical_gateway(self):
        self.authority()
        self.assertEqual(self.enroll().status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assertEqual(self.transition(target).status_code, 200)
        next_target = '102030405068'
        _, proof = self.prepare_target(self.target, next_target, 'c' * 32)
        activate_replacement(self.registry, self.settings, proof)
        reinstall_operation = 'd' * 32
        reinstalled, proof = self.prepare_target(next_target, next_target, reinstall_operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.invite(reinstalled, operation_id=reinstall_operation), 409, 'gateway_recovery_target_changed')
        result = self.invite(reinstalled, operation_id='c' * 32)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual((result.json()['generation'], result.json()['previous_gateway_uid']), (2, self.target))
        self.assertIsNone(result.json()['committed_radio_key_sha256'])

    def test_same_gateway_reinstallation_preserves_original_radio_operation_and_operator(self):
        self.authority()
        self.assertEqual(self.enroll().status_code, 200)
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        first = self.transition(target)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()['generation'], 1)

        other_operation = 'd' * 32
        reinstalled, proof = self.prepare_target(self.target, self.target, other_operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.transition(reinstalled, operation_id=other_operation), 409, 'gateway_recovery_target_changed')
        self.assert_error(self.transition(target), 403, 'client_certificate_not_authorized')
        self.assert_error(self.transition(reinstalled, token='other-operator'), 409, 'gateway_recovery_transition_conflict')
        self.assert_error(self.transition(reinstalled, radio_key='02' * 16), 409, 'gateway_recovery_transition_conflict')
        renewed = self.invite(reinstalled)
        self.assertEqual(renewed.status_code, 200, renewed.text)
        self.assertEqual(renewed.json()['committed_radio_key_sha256'],
                         sha256(bytes.fromhex(self.challenge['radio_key'])).hexdigest())
        retry = self.transition(reinstalled)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json()['generation'], 1)
        with self.registry.connection() as conn:
            generations = conn.execute('SELECT generation,radio_key_digest FROM gateway_recovery_radio_generations').fetchall()
            operations = conn.execute('SELECT operation_id FROM gateway_recovery_transitions ORDER BY rowid').fetchall()
        self.assertEqual([tuple(row) for row in generations], [(1, sha256(bytes.fromhex(self.challenge['radio_key'])).digest())])
        self.assertEqual([row[0] for row in operations], [self.operation])

    def test_late_enrollment_cannot_claim_a_root_that_predates_its_enrollment(self):
        self.authority()
        target, proof = self.prepare_target(self.deployment, self.target, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assertEqual(self.enroll(target).status_code, 200)
        self.assertEqual(self.records()[0][-1], 1)
        self.assert_error(self.transition(target), 409, 'gateway_recovery_enrollment_not_current')

        next_operation = 'c' * 32
        next_target, proof = self.prepare_target(self.target, '102030405068', next_operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assertEqual(self.enroll(next_target, boot_id=20).status_code, 200)
        self.assertEqual(self.records()[0][-1], 1)
        accepted = self.transition(next_target, previous_gateway_uid=self.target, previous_generation=1,
                                   operation_id=next_operation, boot_id=20)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()['generation'], 2)
