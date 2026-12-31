import base64
import unittest

from api.errors import ApiError
from api.gateway_recovery_ticket import INVITATION_SCOPE
from api.gateway_replacement import (activate_replacement, current_radio_recovery_generation,
                                     install_radio_recovery_lineage, radio_recovery_invitation_target)
from api.identities import gateway_uid_for_deployment
from test_gateway_recovery_enrollments import GatewayRecoveryTransitionFixture


LINEAGE_ERROR = 'gateway_recovery_lineage_incomplete'


class GatewayRecoveryLineageTests(GatewayRecoveryTransitionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.previous_root = '102030405066'
        self.roots = [self.deployment, self.previous_root]

    def activate(self, previous, target, operation):
        headers, proof = self.prepare_target(previous, target, operation)
        activate_replacement(self.registry, self.settings, proof)
        return headers

    def install(self, roots, operation=None, deployment=None):
        with self.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            install_radio_recovery_lineage(conn, deployment or self.deployment, operation or self.operation, roots)

    def test_protected_prefix_preserves_the_previous_root_without_reintroducing_credential_history(self):
        self.authority()
        recovered = self.activate(self.deployment, self.target, self.operation)
        self.install(self.roots)
        with self.registry.connection() as conn:
            self.assertEqual(current_radio_recovery_generation(conn, self.deployment, self.target), 2)
            self.assertEqual(gateway_uid_for_deployment(conn, self.deployment), self.target)
            self.assertEqual([tuple(row) for row in conn.execute('''SELECT previous_device_uid,device_uid
                FROM gateway_replacements WHERE deployment_id=?''', (self.deployment,))],
                             [(self.deployment, self.target)])
            self.assertIsNone(conn.execute('SELECT 1 FROM certificates WHERE device_uid=?', (self.previous_root,)).fetchone())
            self.assertIsNone(conn.execute('SELECT 1 FROM mqtt_bindings WHERE device_uid=?', (self.previous_root,)).fetchone())
            enrollment = self.payload
            conn.execute('''INSERT INTO gateway_recovery_enrollments
                (device_uid,deployment_id,node_id,public_key,boot_id,first_generation) VALUES(?,?,?,?,?,?)''',
                         (enrollment['device_uid'], self.deployment, enrollment['node_id'],
                          bytes.fromhex(enrollment['public_key']), enrollment['boot_id'], 1))
        invitation = self.invite(recovered)
        self.assertEqual(invitation.status_code, 200, invitation.text)
        payload = invitation.json()
        self.assertEqual((payload['generation'], payload['previous_gateway_uid']), (2, self.previous_root))
        scope = INVITATION_SCOPE.unpack_from(base64.b64decode(payload['invitation'], validate=True))
        self.assertEqual(scope[2:6], (bytes.fromhex(self.previous_root), bytes.fromhex(self.target),
                                      bytes.fromhex(self.operation), 2))
        self.assert_error(self.transition(recovered, previous_generation=1), 409, 'gateway_recovery_generation_invalid')
        issued = self.transition(recovered, previous_gateway_uid=self.previous_root, previous_generation=1)
        self.assertEqual(issued.status_code, 200, issued.text)
        self.assertEqual(issued.json()['generation'], 2)
        self.assertIsNotNone(self.invite(recovered).json()['committed_radio_key_sha256'])

        rotated_operation = 'c' * 32
        rotated = self.activate(self.target, self.target, rotated_operation)
        self.install(tuple(self.roots))
        self.assert_error(self.invite(recovered), 403, 'client_certificate_not_authorized')
        self.assert_error(self.invite(rotated, operation_id=rotated_operation), 409, 'gateway_recovery_target_changed')
        renewed = self.invite(rotated)
        self.assertEqual(renewed.status_code, 200, renewed.text)
        self.assertEqual(renewed.json()['generation'], 2)
        next_target, next_operation = '102030405068', 'd' * 32
        successor = self.activate(self.target, next_target, next_operation)
        advanced = self.invite(successor, operation_id=next_operation)
        self.assertEqual(advanced.status_code, 200, advanced.text)
        self.assertEqual((advanced.json()['generation'], advanced.json()['previous_gateway_uid']), (3, self.target))

    def test_original_hardware_can_return_as_a_new_radio_root(self):
        self.activate(self.deployment, self.deployment, self.operation)
        self.install(self.roots)
        with self.registry.connection() as conn:
            self.assertEqual(radio_recovery_invitation_target(conn, self.deployment, self.operation, self.deployment),
                             (self.previous_root, 2))

    def test_nonconsecutive_reuse_of_an_earlier_root_is_valid(self):
        self.activate(self.deployment, self.target, self.operation)
        self.install([*self.roots, self.deployment])
        with self.registry.connection() as conn:
            self.assertEqual(radio_recovery_invitation_target(conn, self.deployment, self.operation, self.target),
                             (self.deployment, 3))

    def test_same_hardware_keeps_the_existing_radio_root_and_generation(self):
        recovered = self.activate(self.deployment, self.deployment, self.operation)
        self.install([self.deployment])
        with self.registry.connection() as conn:
            self.assertEqual(current_radio_recovery_generation(conn, self.deployment, self.deployment), 0)
        self.assert_error(self.invite(recovered), 409, 'gateway_recovery_generation_invalid')

    def test_install_rejects_invalid_scope_and_order(self):
        with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
            self.install(self.roots)
        self.activate(self.deployment, self.target, self.operation)
        self.activate(self.target, self.target, 'c' * 32)
        invalid = [([], self.operation, self.deployment),
                   (self.roots, 'c' * 32, self.deployment),
                   (self.roots, self.operation, self.previous_root),
                   ([self.previous_root, self.deployment], self.operation, self.deployment),
                   ([*self.roots, self.previous_root], self.operation, self.deployment),
                   ([self.deployment, '000000000000'], self.operation, self.deployment)]
        for roots, operation, deployment in invalid:
            with self.subTest(roots=roots, operation=operation, deployment=deployment):
                with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
                    self.install(roots, operation, deployment)
        with self.registry.connection() as conn:
            with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
                install_radio_recovery_lineage(conn, self.deployment, self.operation, self.roots)

    def test_corrupt_or_retired_anchor_fails_closed_at_runtime(self):
        self.authority()
        recovered = self.activate(self.deployment, self.target, self.operation)
        self.install(self.roots)
        with self.registry.connection() as conn:
            conn.execute('UPDATE gateway_recovery_lineage_bases SET predecessor_roots=?', ('{"invalid":true}',))
        self.assert_error(self.invite(recovered), 409, LINEAGE_ERROR)
        with self.registry.connection() as conn:
            conn.execute('UPDATE gateway_recovery_lineage_bases SET predecessor_roots=?,anchor_operation_id=?',
                         (f'["{self.deployment}","{self.previous_root}"]', 'c' * 32))
        self.assert_error(self.invite(recovered), 409, LINEAGE_ERROR)
        with self.registry.connection() as conn:
            conn.execute('UPDATE gateway_recovery_lineage_bases SET anchor_operation_id=?', (self.operation,))
            conn.execute('UPDATE gateway_replacements SET activated_at=NULL WHERE operation_id=?', (self.operation,))
            with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
                radio_recovery_invitation_target(conn, self.deployment, self.operation, self.target)

    def test_base_cannot_be_replaced_or_first_installed_after_radio_authorization(self):
        self.authority()
        recovered = self.activate(self.deployment, self.target, self.operation)
        self.assertEqual(self.invite(recovered).status_code, 200)
        with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
            self.install(self.roots)
        with self.registry.connection() as conn:
            conn.execute('DELETE FROM gateway_recovery_operators WHERE deployment_id=?', (self.deployment,))
        self.install(self.roots)
        with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
            self.install([self.deployment, '102030405069'])
        with self.registry.connection() as conn:
            self.assertEqual(radio_recovery_invitation_target(conn, self.deployment, self.operation, self.target),
                             (self.previous_root, 2))

    def test_existing_enrollment_blocks_first_install_without_any_issued_invitations(self):
        self.assertEqual(self.enroll().status_code, 200)
        self.activate(self.deployment, self.target, self.operation)
        with self.assertRaisesRegex(ApiError, LINEAGE_ERROR):
            self.install(self.roots)
