"""Alta, renovación y delegaciones sin credenciales MQTT compartidas."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
import time
import unittest
from urllib.parse import quote
from uuid import uuid4
from unittest.mock import patch
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security
from api.errors import ApiError
from api.mqtt_policy import policy_snapshot, render_acl


class MqttIdentityTests(unittest.TestCase):
    setUpClass = classmethod(test_security.SecurityTests.setUpClass.__func__)

    def setUp(self):
        test_security.SecurityTests.setUp(self, initial_gateway=True)

    def enroll(self, uid='112233445566', publisher=7):
        _, csr = self.factory.request(uid, 'supernode_mqtt')
        body = {'request_id': uuid4().hex, 'device_uid': uid, 'publisher_id': publisher, 'csr': csr}
        result = self.client.post('/api/v1/devices/enrollments', headers=self.headers, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        return body, result.json()

    def assignment(self, device_uid='112233445566', previous_origin=7, node_id=8):
        return dict(operation_id=uuid4().hex, device_uid=device_uid, previous_origin=previous_origin,
                    node_id=node_id, state='prepared')

    def assign(self, body, headers=None):
        return self.client.post('/api/v1/devices/address-assignments', headers=headers or self.headers, json=body)

    def expire_assignment(self, operation):
        with self.registry.connection() as conn:
            conn.execute('UPDATE mqtt_address_assignments SET expires_at=? WHERE operation_id=?',
                         (int(time.time()) - 1, operation['operation_id']))

    def acl(self):
        bindings, delegations, _, _ = policy_snapshot(self.settings.registry_path)
        return render_acl(bindings, delegations)

    def policy_status(self, acl):
        path = Path(self.directory.name) / 'mqtt-policy.json'
        self.app.state.settings = replace(self.settings, mqtt_policy_status_file=str(path))
        path.write_text(json.dumps(dict(applied=True, digest=hashlib.sha256(acl.encode()).hexdigest())))

    def test_device_receives_public_trust_and_individual_identity_only(self):
        body, result = self.enroll()
        self.assertEqual(result['device_uid'], body['device_uid'])
        self.assertEqual(result['purpose'], 'supernode_mqtt')
        self.assertEqual(result['broker']['host'], 'broker.example.test')
        self.assertIn('BEGIN CERTIFICATE', result['issuer_root'])
        self.assertNotIn('PRIVATE KEY', str(result))
        self.assertEqual(self.database.calls, 0)
        mqtt_headers = {**self.headers, 'x-modulinkr-client-cert': quote(result['certificate'])}
        self.assertEqual(self.client.get('/api/v1/mqtt/endpoint', headers=mqtt_headers).status_code, 403)

    def test_gateway_mqtt_and_probe_have_distinct_purposes_and_own_uid(self):
        for purpose in ('gateway_mqtt', 'gateway_probe_mqtt'):
            _, csr = self.factory.request(self.uid, purpose)
            response = self.client.post('/api/v1/mqtt/enrollments', headers=self.headers,
                json={'request_id': uuid4().hex, 'purpose': purpose, 'csr': csr})
            self.assertEqual(response.status_code, 200, response.text)
            issued = self.registry.authenticate(response.json()['certificate'])
            self.assertEqual((issued.device_uid, issued.purpose), (self.uid, purpose))
        _, csr = self.factory.request('102030405060', 'gateway_mqtt')
        self.assertEqual(self.client.post('/api/v1/mqtt/enrollments', headers=self.headers,
            json={'request_id': uuid4().hex, 'purpose': 'gateway_mqtt', 'csr': csr}).status_code, 400)

    def test_numeric_assignment_cannot_be_taken_by_a_different_supernode(self):
        self.enroll()
        _, csr = self.factory.request('102030405060', 'supernode_mqtt')
        result = self.client.post('/api/v1/devices/enrollments', headers=self.headers,
            json={'request_id': uuid4().hex, 'device_uid': '102030405060', 'publisher_id': 7, 'csr': csr})
        self.assertEqual(result.status_code, 409)

    def test_legacy_replacement_cannot_transfer_an_existing_mqtt_owner(self):
        previous, original = self.enroll()
        candidate = '102030405060'
        _, csr = self.factory.request(candidate, 'supernode_mqtt')
        request = dict(request_id=uuid4().hex, device_uid=candidate, publisher_id=7, csr=csr,
                       replacement=dict(previous_device_uid=previous['device_uid'], resolution_id=5))
        response = self.client.post('/api/v1/devices/enrollments', headers=self.headers, json=request)
        self.assertEqual(response.json()['error']['code'], 'node_mqtt_replacement_authorization_required')
        self.registry.require_mqtt_binding(previous['device_uid'], self.deployment, 7)
        self.assertEqual(self.registry.authenticate(original['certificate']).device_uid, previous['device_uid'])
        self.assertEqual(self.issuer.calls, 1)

    def test_confirmed_replacement_of_a_lora_only_node_allows_initial_mqtt_enrollment(self):
        candidate = '102030405060'
        _, csr = self.factory.request(candidate, 'supernode_mqtt')
        result = self.client.post('/api/v1/devices/enrollments', headers=self.headers,
            json=dict(request_id=uuid4().hex, device_uid=candidate, publisher_id=7, csr=csr,
                      replacement=dict(previous_device_uid='112233445566', resolution_id=3)))
        self.assertEqual(result.status_code, 200, result.text)
        self.registry.require_mqtt_binding(candidate, self.deployment, 7)
        with self.registry.connection() as conn:
            self.assertIsNone(conn.execute('SELECT * FROM mqtt_supernode_replacements').fetchone())

    def test_network_renewal_requires_the_current_key_and_active_registration(self):
        body, result = self.enroll()
        body['request_id'] = uuid4().hex
        renewed = self.client.post('/api/v1/devices/identity-renewals', headers=self.headers, json=body)
        self.assertEqual(renewed.status_code, 200, renewed.text)
        _, foreign = self.factory.request(body['device_uid'], 'supernode_mqtt')
        self.assertEqual(self.client.post('/api/v1/devices/identity-renewals', headers=self.headers,
            json={**body, 'request_id': uuid4().hex, 'csr': foreign}).status_code, 403)
        self.registry.revoke(result['fingerprint'])
        self.registry.revoke(renewed.json()['fingerprint'])
        self.assertEqual(self.client.post('/api/v1/devices/identity-renewals', headers=self.headers,
            json={**body, 'request_id': uuid4().hex}).status_code, 403)

    def test_manual_renewal_pins_previous_fingerprint_and_replays_same_key(self):
        uid = '112233445566'
        key = ec.generate_private_key(ec.SECP256R1())
        request = x509.CertificateSigningRequestBuilder().subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-' + uid)]))
        def signed():
            return request.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()
        body = {'request_id': uuid4().hex, 'device_uid': uid, 'publisher_id': 7, 'csr': signed()}
        installed = self.client.post('/api/v1/devices/enrollments', headers=self.headers, json=body)
        self.assertEqual(installed.status_code, 200, installed.text)
        renewal = {**body, 'request_id': uuid4().hex, 'expected_fingerprint': installed.json()['fingerprint']}
        endpoint = '/api/v1/devices/identity-renewals'
        self.assertEqual(self.client.post(endpoint, headers=self.headers,
            json={**renewal, 'expected_fingerprint': '0'*64}).status_code, 403)
        initial = self.client.post(endpoint, headers=self.headers, json=renewal)
        self.assertEqual(initial.status_code, 200, initial.text)
        signings = self.issuer.calls
        second_csr = signed()
        self.assertNotEqual(second_csr, body['csr'])
        replayed = self.client.post(endpoint, headers=self.headers, json={**renewal, 'csr': second_csr})
        self.assertEqual(replayed.status_code, 200, replayed.text)
        self.assertEqual(initial.json()['fingerprint'], replayed.json()['fingerprint'])
        self.assertEqual(self.issuer.calls, signings)

        def described():
            result = self.client.get('/api/v1/certificates', headers=self.headers)
            self.assertEqual(result.status_code, 200, result.text)
            return next(row for row in result.json()['certificates'] if row['kind'] == 'supernode_mqtt')
        self.assertEqual((described()['fingerprint'], described()['evidence']),
                         (installed.json()['fingerprint'], 'issued'))
        confirmation = '/api/v1/devices/identity-renewal-confirmations'
        data = {key: renewal[key] for key in ('request_id', 'device_uid', 'publisher_id')}
        data['fingerprint'] = initial.json()['fingerprint']
        for invalid in ({'publisher_id': 8}, {'fingerprint': installed.json()['fingerprint']},
                        {'request_id': uuid4().hex}):
            self.assertEqual(self.client.post(confirmation, headers=self.headers, json={**data, **invalid}).status_code, 409)
        response = self.client.post(confirmation, headers=self.headers, json=data)
        self.assertEqual(response.status_code, 200, response.text)
        active = described()
        self.assertEqual((active['fingerprint'], active['evidence']), (initial.json()['fingerprint'], 'observed'))
        self.assertIsNotNone(active['observed_at'])
        self.assertEqual(self.client.post(confirmation, headers=self.headers, json=data).status_code, 200)
        self.assertEqual(described()['observed_at'], active['observed_at'])

    def test_operator_readdress_preserves_identity_and_network_renewal_cannot_readdress(self):
        body, result = self.enroll()
        changed = {**body, 'request_id': uuid4().hex, 'publisher_id': 8}
        self.assertEqual(self.client.post('/api/v1/devices/identity-renewals', headers=self.headers, json=changed).status_code,403)
        check = self.client.post('/api/v1/devices/identity-checks', headers=self.headers,
            json={'device_uid':body['device_uid'],'publisher_id':8,'fingerprint':result['fingerprint']})
        self.assertEqual(check.json()['state'],'reassignment_required')
        self.assertEqual(self.client.post('/api/v1/devices/enrollments',headers=self.headers,json=changed).status_code,409)
        self.registry.require_mqtt_binding(body['device_uid'],self.deployment,7)
        operation = self.assignment()
        old_acl = self.acl()
        self.policy_status(old_acl)
        signings = self.issuer.calls

        prepared = self.assign(operation)
        self.assertEqual(prepared.status_code, 200, prepared.text)
        self.assertEqual(prepared.json()['state'], 'prepared')
        self.assertFalse(prepared.json()['policy_applied'])
        self.assertAlmostEqual(prepared.json()['expires_at'], time.time() + 1800, delta=2)
        self.registry.require_mqtt_binding(body['device_uid'],self.deployment,7)
        prepared_acl = self.acl()
        new = f'modulinkr/v2/{self.deployment}/8'
        old = f'modulinkr/v2/{self.deployment}/7'
        self.assertIn(f'topic write {new}/register/+/+', prepared_acl)
        self.assertIn(f'topic write {new}/telemetry\n', prepared_acl)
        self.assertIn(f'topic read {new}/telemetry/receipt\n', prepared_acl)
        self.assertNotIn(f'topic read {new}/cmd', prepared_acl)
        self.assertIn(f'topic read {old}/cmd', prepared_acl)
        self.policy_status(prepared_acl)
        with patch('api.identities.time.time', return_value=time.time() + 25):
            current = self.assign(operation).json()
            self.assertTrue(current['policy_applied'])
            self.assertEqual(current['expires_at'], prepared.json()['expires_at'])
        self.assertEqual(self.assign({**operation, 'node_id': 9}).status_code, 409)
        self.assertEqual(self.assign(self.assignment(node_id=9)).status_code, 409)

        self.registry.delegate_catalog(self.deployment, body['device_uid'], 7, '102030405060', 3)
        confirmed = self.assign({**operation, 'state': 'confirmed'}).json()
        self.assertEqual(confirmed['state'], 'confirmed')
        self.assertFalse(confirmed['policy_applied'])
        self.registry.require_mqtt_binding(body['device_uid'],self.deployment,8)
        final_acl = self.acl()
        self.assertNotIn(f'{old}/', final_acl)
        self.assertNotIn(f'{self.deployment}/3/register', final_acl)
        self.assertIn(f'topic read {new}/cmd', final_acl)
        self.policy_status(final_acl)
        self.assertTrue(self.assign(operation).json()['policy_applied'])
        self.assertEqual(self.assign({**operation, 'state': 'cancelled'}).json()['state'], 'confirmed')
        self.assertEqual(self.issuer.calls, signings)
        check = self.client.post('/api/v1/devices/identity-checks', headers=self.headers,
            json={'device_uid':body['device_uid'],'publisher_id':8,'fingerprint':result['fingerprint']})
        self.assertEqual(check.json()['state'], 'valid')

    def test_cancel_and_expiry_release_candidate_without_moving_the_old_binding(self):
        body, _ = self.enroll()
        self.registry.delegate_catalog(self.deployment, body['device_uid'], 7, '102030405060', 3)
        operation = self.assignment()
        self.assertEqual(self.assign({**operation, 'state': 'confirmed'}).status_code, 409)
        self.assertEqual(self.assign(operation).json()['state'], 'prepared')
        _, replacement_csr = self.factory.request('102030405060', 'supernode_mqtt')
        replacement = dict(request_id=uuid4().hex, device_uid='102030405060', publisher_id=8, csr=replacement_csr)
        self.assertEqual(self.client.post('/api/v1/devices/enrollments', headers=self.headers, json=replacement).status_code, 409)
        self.assertEqual(self.assign({**operation, 'state': 'cancelled'}).json()['state'], 'cancelled')
        self.assertEqual(self.assign(operation).json()['state'], 'cancelled')
        self.assertEqual(self.assign({**operation, 'state': 'confirmed'}).json()['state'], 'cancelled')
        next_operation = self.assignment()
        self.assertEqual(self.assign(next_operation).json()['state'], 'prepared')
        self.expire_assignment(next_operation)
        self.assertNotIn(f'{self.deployment}/8/', self.acl())
        self.assertEqual(self.assign(next_operation).json()['state'], 'expired')
        self.assertEqual(self.assign({**next_operation, 'state': 'cancelled'}).json()['state'], 'cancelled')
        self.assertEqual(self.assign({**next_operation, 'state': 'confirmed'}).json()['state'], 'cancelled')
        self.registry.require_mqtt_binding(body['device_uid'],self.deployment,7)
        self.assertIn(f'{self.deployment}/3/register/+/+', self.acl())
        self.assertEqual(self.client.post('/api/v1/devices/enrollments', headers=self.headers, json=replacement).status_code, 200)

    def test_expired_assignment_can_complete_with_exact_original_gateway_and_live_identity(self):
        body, result = self.enroll()
        operation = self.assignment()
        self.assertEqual(self.assign(operation).json()['state'], 'prepared')
        self.expire_assignment(operation)
        self.assertNotIn(f'{self.deployment}/8/', self.acl())
        self.assertEqual(self.assign(operation).json()['state'], 'expired')
        self.registry.require_mqtt_binding(body['device_uid'], self.deployment, 7)

        other_uid = '020304050607'
        other = self.factory.identity(other_uid, 'gateway_api')
        self.registry.register(other, other_uid, self.deployment, 'gateway_api')
        foreign = {**self.headers, 'x-modulinkr-client-cert': quote(other)}
        confirmation = {**operation, 'state': 'confirmed'}
        refused = self.assign(confirmation, foreign)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()['error']['code'], 'gateway_identity_retired')
        self.assertEqual(self.assign({**confirmation, 'node_id': 9}).status_code, 409)
        signings = self.issuer.calls
        self.policy_status(self.acl())
        confirmed = self.assign(confirmation).json()
        self.assertEqual(confirmed['state'], 'confirmed')
        self.assertFalse(confirmed['policy_applied'])
        self.assertLess(confirmed['expires_at'], time.time())
        self.assertEqual(self.issuer.calls, signings)
        self.registry.require_mqtt_binding(body['device_uid'], self.deployment, 8)
        self.assertNotIn(f'{self.deployment}/7/', self.acl())
        self.policy_status(self.acl())
        self.assertTrue(self.assign(confirmation).json()['policy_applied'])
        self.assertEqual(self.registry.authenticate(result['certificate']).device_uid, body['device_uid'])

    def test_superseded_expired_assignment_stays_cancelled_if_later_reservation_is_cancelled(self):
        self.enroll()
        other_uid = '102030405060'
        self.enroll(other_uid, 9)
        for successor_uid, old_number, target in [('112233445566', 7, 10), (other_uid, 9, 8)]:
            with self.subTest(successor_uid=successor_uid):
                operation = self.assignment()
                self.assertEqual(self.assign(operation).json()['state'], 'prepared')
                self.expire_assignment(operation)
                successor = self.assignment(successor_uid, old_number, target)
                self.assertEqual(self.assign(successor).json()['state'], 'prepared')
                self.assertEqual(self.assign({**successor, 'state': 'cancelled'}).json()['state'], 'cancelled')
                self.assertEqual(self.assign({**operation, 'state': 'confirmed'}).json()['state'], 'cancelled')
                self.registry.require_mqtt_binding(operation['device_uid'], self.deployment, 7)

    def test_expired_assignment_cannot_take_a_number_claimed_by_enrollment_or_catalog_custody(self):
        self.enroll()
        number = self.assignment()
        self.assertEqual(self.assign(number).json()['state'], 'prepared')
        self.expire_assignment(number)
        self.enroll('102030405060', 8)
        self.assertEqual(self.assign({**number, 'state': 'confirmed'}).json()['state'], 'cancelled')

        delegated = self.assignment(node_id=9)
        self.assertEqual(self.assign(delegated).json()['state'], 'prepared')
        self.expire_assignment(delegated)
        self.registry.delegate_catalog(self.deployment, '102030405060', 8, '111111111111', 9)
        self.assertEqual(self.assign({**delegated, 'state': 'confirmed'}).json()['state'], 'cancelled')
        self.registry.require_mqtt_binding(number['device_uid'], self.deployment, 7)

    def test_assignment_requires_gateway_scope_and_a_live_supernode_identity(self):
        body, result = self.enroll()
        operation = self.assignment()
        supernode = {**self.headers, 'x-modulinkr-client-cert': quote(result['certificate'])}
        self.assertEqual(self.assign(operation, supernode).status_code, 403)
        other_uid = other_deployment = '030405060708'
        other = self.factory.identity(other_uid, 'gateway_api')
        self.registry.register(other, other_uid, other_deployment, 'gateway_api')
        headers = {**self.headers, 'x-modulinkr-client-cert': quote(other)}
        self.assertEqual(self.assign(operation, headers).status_code, 403)
        self.assertEqual(self.assign(operation).json()['state'], 'prepared')
        self.assertEqual(self.assign({**operation, 'state': 'confirmed'}, headers).status_code, 409)
        self.registry.revoke(result['fingerprint'])
        self.assertNotIn(f'{self.deployment}/8/', self.acl())
        self.assertEqual(self.assign(operation).status_code, 403)
        self.assertEqual(self.assign({**operation, 'state': 'confirmed'}).status_code, 403)
        self.expire_assignment(operation)
        self.assertEqual(self.assign(operation).json()['state'], 'expired')
        self.assertEqual(self.assign({**operation, 'state': 'confirmed'}).status_code, 403)
        self.assertEqual(self.assign({**operation, 'state': 'cancelled'}).json()['state'], 'cancelled')
        self.assertEqual(self.assign(self.assignment()).status_code, 403)
        self.registry.require_mqtt_binding(body['device_uid'],self.deployment,7)

    def test_assignment_explicit_topic_and_reserved_catalog_scope(self):
        self.enroll()
        for purpose, publisher in (('gateway_mqtt', 255), ('consumer_mqtt', 0), ('gateway_probe_mqtt', 0)):
            self.registry.register(self.factory.identity(self.uid, purpose), self.uid, self.deployment, purpose)
            self.registry.bind_mqtt(self.uid, self.deployment, purpose, publisher)
        self.registry.remember_retained_source('retained-catalog', self.deployment)
        bindings, delegations, _, _ = policy_snapshot(self.settings.registry_path)
        acl = render_acl(bindings, delegations, retained=[dict(username='retained-catalog', deployment_id=self.deployment)])
        assignment_topic = f'modulinkr/v2/{self.deployment}/255/assignment/+'
        receipt_topic = f'modulinkr/v2/{self.deployment}/255/assignment-receipt/+'
        sections = {entry.split('\n', 1)[0]: entry.split('\n', 1)[1] for entry in acl.split('\nuser ')[1:]}
        self.assertIn(f'topic write {assignment_topic}', sections[f'gateway-mqtt-{self.uid}'])
        self.assertIn(f'topic read {assignment_topic}', sections[f'consumer-mqtt-{self.uid}'])
        self.assertIn(f'topic read {receipt_topic}', sections[f'gateway-mqtt-{self.uid}'])
        self.assertNotIn(f'topic write {receipt_topic}', sections[f'gateway-mqtt-{self.uid}'])
        self.assertIn(f'topic write {receipt_topic}', sections[f'consumer-mqtt-{self.uid}'])
        self.assertNotIn(f'topic read {receipt_topic}', sections[f'consumer-mqtt-{self.uid}'])
        for user in ['retained-catalog', f'gateway-probe-mqtt-{self.uid}', 'supernode-mqtt-112233445566']:
            self.assertNotIn(assignment_topic, sections[user])
            self.assertNotIn(receipt_topic, sections[user])

        self.registry.delegate_catalog(self.deployment, '112233445566', 7, '102030405060', 8)
        self.assertEqual(self.assign(self.assignment()).status_code, 409)
        self.assertEqual(self.assign(self.assignment(node_id=9)).json()['state'], 'prepared')
        with self.assertRaises(ApiError):
            self.registry.delegate_catalog(self.deployment, '112233445566', 7, '102030405060', 9)

    def test_failed_issuance_can_retry_after_long_disconnection_without_a_new_key(self):
        _,csr=self.factory.request('112233445566','supernode_mqtt')
        body={'request_id':uuid4().hex,'device_uid':'112233445566','publisher_id':7,'csr':csr}
        with patch.object(self.client.app.state.issuer,'issue',side_effect=ApiError(503,'issuer_unavailable')):
            self.assertEqual(self.client.post('/api/v1/devices/enrollments',headers=self.headers,json=body).status_code,503)
        with self.registry.connection() as conn:conn.execute('UPDATE enrollments SET expires_at=0')
        self.assertEqual(self.client.post('/api/v1/devices/enrollments',headers=self.headers,json=body).status_code,200)

    def test_custody_permission_is_explicit_and_cannot_include_gateway_commands(self):
        body, _ = self.enroll()
        delegation = {'device_uid': body['device_uid'], 'publisher_id': 7, 'owner_uid': '102030405060', 'owner_id': 3}
        self.assertEqual(self.client.post('/api/v1/mqtt/delegations', headers=self.headers, json=delegation).status_code, 200)
        for changed in ({'owner_id': 255}, {'owner_id': 7}, {'publisher_id': 6}, {'owner_uid': '000000000000'}):
            result = self.client.post('/api/v1/mqtt/delegations', headers=self.headers, json={**delegation, **changed})
            self.assertIn(result.status_code, (400, 403, 422))


if __name__ == '__main__': unittest.main()
