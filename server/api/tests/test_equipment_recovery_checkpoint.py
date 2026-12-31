import json
from hashlib import sha256
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api.equipment_recovery_checkpoint import (ATTESTATION_DOMAIN, MAX_ATTESTATION_BYTES, MAX_CHECKPOINT_BYTES,
                                               EquipmentRecoveryCheckpointError, VerifiedEquipmentNode,
                                               verify_equipment_recovery_checkpoint)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')


def point():
    return ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()


class EquipmentRecoveryCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.scope = dict(pinned_public_key=self.key.public_key().public_bytes_raw(), challenge=bytes(range(32)),
                          deployment_id='001122334455', operation_id='ab' * 16, snapshot_id='34' * 32,
                          now=1_800_000_100)
        self.epoch = 'ef' * 16
        self.authority = point()
        self.node = dict(node_id=7, device_uid='102030405060', public_key=point(), boot_id=18, first_generation=1)
        self.roots = [self.scope['deployment_id'], '102030405066']
        self.body = dict(version=1, deployment_id=self.scope['deployment_id'], epoch=self.epoch, generation=7,
                         authority_public_key=self.authority, predecessor_roots=self.roots, nodes=[self.node])
        self.checkpoint = canonical(self.body)

    def head(self, checkpoint, **changes):
        fields = {name: self.scope[name] for name in ('deployment_id', 'operation_id', 'snapshot_id')}
        return canonical({**fields, 'version': 1, 'challenge': self.scope['challenge'].hex(),
                          'epoch': self.epoch, 'generation': self.body['generation'], 'pending': False,
                          'checkpoint_sha256': sha256(checkpoint).hexdigest(),
                          'issued_at': self.scope['now'] - 10, 'expires_at': self.scope['now'] + 10, **changes})

    def verify(self, *, checkpoint=None, attestation=None, key=None, **context):
        contents = self.checkpoint if checkpoint is None else checkpoint
        head = self.head(contents) if attestation is None else attestation
        signature = (key or self.key).sign(ATTESTATION_DOMAIN + head)
        return verify_equipment_recovery_checkpoint(contents, head, signature, **{**self.scope, **context})

    def test_pinned_fresh_head_yields_only_bound_checkpoint_bytes_and_metadata(self):
        result = self.verify()
        self.assertEqual(result.checkpoint, self.checkpoint)
        self.assertEqual(result.checkpoint_sha256, sha256(self.checkpoint).hexdigest())
        self.assertEqual((result.deployment_id, result.operation_id, result.snapshot_id), (
            self.scope['deployment_id'], self.scope['operation_id'], self.scope['snapshot_id']))
        self.assertEqual((result.epoch, result.generation), (self.epoch, 7))
        self.assertEqual((result.issued_at, result.expires_at), (self.scope['now'] - 10, self.scope['now'] + 10))
        self.assertEqual(result.authority_public_key, bytes.fromhex(self.authority))
        self.assertEqual(result.predecessor_roots, tuple(self.roots))
        self.assertEqual(result.nodes, (VerifiedEquipmentNode(7, self.node['device_uid'],
                                                              bytes.fromhex(self.node['public_key']), 18, 1),))
        self.assertIsNone(result.radio_profile_sha256)
        self.assertNotIn('device_uid', repr(result))

    def test_radio_profile_commitment_is_optional_but_must_be_signed_and_canonical_when_present(self):
        commitment = 'ab' * 32
        checkpoint = canonical(self.body | {'radio_profile_sha256': commitment})
        self.assertEqual(self.verify(checkpoint=checkpoint).radio_profile_sha256, commitment)
        unknown = canonical(self.body | {'radio_profile_sha256': None})
        self.assertIsNone(self.verify(checkpoint=unknown).radio_profile_sha256)
        with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
            self.verify(checkpoint=unknown, attestation=self.head(checkpoint))
        for invalid in (commitment.upper(), commitment[:-1], 'xz' * 32, True, 0, {}):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(checkpoint=canonical(self.body | {'radio_profile_sha256': invalid}))

    def test_challenge_deployment_operation_snapshot_and_signing_pin_are_all_required(self):
        changes = [dict(challenge=b'x' * 32), dict(deployment_id='665544332211'),
                   dict(operation_id='12' * 16), dict(snapshot_id='12' * 32), dict(pinned_public_key=b''),
                   dict(key=Ed25519PrivateKey.generate())]
        for context in changes:
            with self.subTest(context=context):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(**context)
        signer = Ed25519PrivateKey.generate()
        self_signed = self.head(self.checkpoint, public_key=signer.public_key().public_bytes_raw().hex())
        with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
            self.verify(attestation=self_signed, key=signer)

    def test_pending_and_unusable_time_windows_do_not_authorize_recovery(self):
        with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_pending'):
            self.verify(attestation=self.head(self.checkpoint, pending=True))
        for now in (self.scope['now'] - 11, self.scope['now'] + 10):
            with self.subTest(now=now):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_expired'):
                    self.verify(now=now)
        for changes in (dict(expires_at=self.scope['now'] + 291), dict(expires_at=self.scope['now'] - 10),
                        dict(issued_at=True), dict(expires_at=1 << 63), dict(pending=0)):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(attestation=self.head(self.checkpoint, **changes))

    def test_missing_or_different_checkpoint_and_altered_signature_are_rejected(self):
        head = self.head(self.checkpoint)
        latest = canonical({**self.body, 'generation': self.body['generation'] + 1})
        latest_head = self.head(latest, generation=self.body['generation'] + 1)
        self.assertEqual(self.verify(checkpoint=latest, attestation=latest_head).generation, 8)
        for checkpoint, selected_head in ((b'', head), (self.checkpoint, latest_head), (latest, head),
                                          (b' ' * (MAX_CHECKPOINT_BYTES + 1), head)):
            with self.subTest(checkpoint_size=len(checkpoint)):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(checkpoint=checkpoint, attestation=selected_head)
        seal = self.key.sign(ATTESTATION_DOMAIN + head)
        for signature in (b'', bytes([seal[0] ^ 1]) + seal[1:], self.key.sign(head)):
            with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                verify_equipment_recovery_checkpoint(self.checkpoint, head, signature, **self.scope)

    def test_verified_epoch_generation_and_canonical_encoding_cannot_be_ambiguous(self):
        head = self.head(self.checkpoint)
        for altered in (head.replace(b'"generation":7', b'"generation":8,"generation":7'),
                        head.replace(b'"version":1', b'"version":true'), b' ' + head,
                        b' ' * MAX_ATTESTATION_BYTES + head):
            with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                self.verify(attestation=altered)
        malformed = self.checkpoint.replace(b'"node_id":7', b'"node_id":8,"node_id":7')
        cases = [(malformed, {}), (self.checkpoint + b'\n', {}),
                 (canonical({**self.body, 'deployment_id': '665544332211'}), {}),
                 (self.checkpoint, dict(epoch='ab' * 16)), (self.checkpoint, dict(epoch='0' * 32)),
                 (self.checkpoint, dict(generation=8)), (self.checkpoint, dict(generation=True)),
                 (self.checkpoint, dict(generation=-1)), (self.checkpoint, dict(generation=1 << 63)),
                 (canonical({**self.body, 'nodes': {}}), {}), (canonical({**self.body, 'credentials': {}}), {})]
        for checkpoint, changes in cases:
            with self.subTest(changes=changes, checkpoint_size=len(checkpoint)):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(checkpoint=checkpoint, attestation=self.head(checkpoint, **changes))

    def test_protected_authority_and_radio_roots_must_match_the_projected_deployment(self):
        valid = canonical({**self.body, 'predecessor_roots': [*self.roots, self.roots[0]]})
        self.assertEqual(self.verify(checkpoint=valid).predecessor_roots, (*self.roots, self.roots[0]))
        for changes in (dict(authority_public_key='04' + '00' * 64), dict(authority_public_key=self.authority.upper()),
                        dict(predecessor_roots=[]), dict(predecessor_roots=self.roots[::-1]),
                        dict(predecessor_roots=[*self.roots, self.roots[-1]]),
                        dict(predecessor_roots=[self.roots[0], '0' * 12])):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(checkpoint=canonical(self.body | changes))

    def test_node_enrollments_require_valid_bounds_and_unique_identity(self):
        another = dict(node_id=8, device_uid='102030405061', public_key=point(), boot_id=1, first_generation=0)
        invalid = [[self.node | changes] for changes in (
            dict(node_id=True), dict(node_id=255), dict(device_uid=self.roots[-1]), dict(boot_id=0),
            dict(boot_id=1 << 32), dict(first_generation=-1), dict(first_generation=len(self.roots)),
            dict(first_generation=True), dict(public_key='04' + '00' * 64), dict(public_key=self.authority),
            dict(credentials={}))]
        invalid += [[self.node, another | changes] for changes in (
            dict(node_id=self.node['node_id']), dict(device_uid=self.node['device_uid']),
            dict(public_key=self.node['public_key']))]
        invalid += [[self.node] * 255]
        for nodes in invalid:
            with self.subTest(nodes=nodes[:2], count=len(nodes)):
                with self.assertRaisesRegex(EquipmentRecoveryCheckpointError, 'equipment_recovery_checkpoint_invalid'):
                    self.verify(checkpoint=canonical({**self.body, 'nodes': nodes}))
