from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from server.api.equipment_registry_publication import EquipmentRegistryPublication, EquipmentRegistryPublicationError
from shared.backup.equipment_registry_custody import EquipmentRegistryCustody, EquipmentRegistryCustodyError


DEPLOYMENT = 'abc123456789'
EPOCH = '01' * 16
FIRST = '02' * 16
SECOND = '03' * 16
NOW = 1_800_000_000
P256 = ec.derive_private_key(42, ec.SECP256R1()).public_key().public_bytes(
    serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()


def checkpoint(generation, radio_profile_sha256=None):
    return json.dumps(dict(version=1, deployment_id=DEPLOYMENT, epoch=EPOCH, generation=generation,
                           authority_public_key=P256, predecessor_roots=[DEPLOYMENT], nodes=[],
                           radio_profile_sha256=radio_profile_sha256),
                      sort_keys=True, separators=(',', ':')).encode('ascii')


class Writer:
    def __init__(self, custody, local_path):
        self.custody = custody
        self.local_path = local_path
        self.drop_reserve_response = False
        self.drop_commit_response = False
        self.fail_commit = False
        self.requests = []

    def reserve(self, **scope):
        with sqlite3.connect(self.local_path) as connection:
            recorded = connection.execute('SELECT generation,operation_id FROM publication_state WHERE id=1').fetchone()
        assert recorded == (scope['expected_generation'], scope['operation_id'])
        self.requests.append(('reserve', scope))
        reservation = self.custody.reserve(**scope)
        if self.drop_reserve_response:
            self.drop_reserve_response = False
            raise OSError('reserve response lost')
        return asdict(reservation)

    def commit(self, payload, **scope):
        with sqlite3.connect(self.local_path) as connection:
            saved = connection.execute('SELECT checkpoint FROM publication_state WHERE id=1').fetchone()
        assert saved == (payload,)
        self.requests.append(('commit', payload))
        if self.fail_commit:
            raise OSError('connection closed without a commit')
        generation = self.custody.commit(payload, **scope)
        if self.drop_commit_response:
            self.drop_commit_response = False
            raise OSError('commit response lost')
        return generation


class EquipmentRegistryPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.local_path = directory / 'publication.sqlite'
        self.custody = EquipmentRegistryCustody.initialize(directory / 'custody', Ed25519PrivateKey.generate(),
                                                          clock=lambda: NOW)
        self.writer = Writer(self.custody, self.local_path)

    def coordinator(self, *, deployment=DEPLOYMENT, epoch=EPOCH, initial_generation=0):
        return EquipmentRegistryPublication(self.local_path, self.writer, deployment_id=deployment, epoch=epoch,
                                            initial_generation=initial_generation)

    def attest(self):
        return self.custody.attest(deployment_id=DEPLOYMENT, operation_id='04' * 16, snapshot_id='05' * 32,
                                   challenge=b'c' * 32, expires_at=NOW + 60)

    def unexpected_capture(self, _):
        self.fail('checkpoint unexpectedly captured again')

    def test_recovers_reservation_ack_loss_and_keeps_old_generation_inhibited(self):
        local = self.coordinator()
        self.assertEqual(local.confirmed_generation(), 0)
        with local.using() as session:
            first = session.begin(FIRST)
            self.assertEqual((first.generation, first.committed, first.checkpoint_saved), (1, False, False))
            self.assertEqual(session.finish(FIRST, checkpoint), 1)
        self.assertTrue(self.attest())

        self.writer.drop_reserve_response = True
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'unavailable'):
            local.begin(SECOND)
        restarted = self.coordinator()
        self.assertEqual(restarted.pending(), SECOND)
        self.assertEqual(restarted.confirmed_generation(), 1)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, 'custody_pending'):
            self.attest()
        self.assertEqual(restarted.begin(SECOND).generation, 2)
        self.assertEqual(restarted.finish(SECOND, checkpoint), 2)
        self.assertEqual(restarted.confirmed_generation(), 2)
        self.assertIsNone(restarted.pending())
        self.assertTrue(self.attest())

    def test_recovers_commit_ack_loss_without_recapturing_or_reapplying(self):
        local = self.coordinator()
        local.begin(FIRST)
        self.writer.drop_commit_response = True
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'unavailable'):
            local.finish(FIRST, checkpoint)
        self.assertTrue(self.attest())
        restarted = self.coordinator()
        self.assertEqual(restarted.pending(), FIRST)
        resumed = restarted.begin(FIRST)
        self.assertEqual((resumed.generation, resumed.committed, resumed.checkpoint_saved), (1, True, True))
        self.assertEqual(restarted.finish(FIRST, self.unexpected_capture), 1)
        restarted.begin(SECOND)
        self.writer.drop_commit_response = True
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'unavailable'):
            restarted.finish(SECOND, checkpoint)
        self.assertEqual(self.coordinator().finish(SECOND, self.unexpected_capture), 2)

        previous_requests = list(self.writer.requests)
        self.assertTrue(restarted.begin(FIRST).committed)
        self.assertEqual(restarted.finish(FIRST, self.unexpected_capture), 1)
        self.assertEqual(self.writer.requests, previous_requests)
        self.assertEqual(restarted.confirmed_generation(), 2)

    def test_uncertain_commit_reuses_checkpoint_bytes_and_excludes_other_operations(self):
        local = self.coordinator()
        local.begin(FIRST)
        self.writer.fail_commit = True
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'unavailable'):
            local.finish(FIRST, lambda generation: checkpoint(generation, '4a' * 32))
        self.writer.fail_commit = False
        restarted = self.coordinator()
        resumed = restarted.begin(FIRST)
        self.assertTrue(resumed.checkpoint_saved)
        self.assertFalse(resumed.committed)
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'conflict'):
            restarted.begin(SECOND)
        self.assertEqual(restarted.finish(FIRST, self.unexpected_capture), 1)
        self.assertIn(('commit', checkpoint(1, '4a' * 32)), self.writer.requests)
        self.assertEqual([payload for phase, payload in self.writer.requests if phase == 'commit'],
                         [checkpoint(1, '4a' * 32)] * 2)

    def test_mutation_failure_leaves_remote_pending_and_releases_local_lease(self):
        local = self.coordinator()
        with self.assertRaisesRegex(OSError, 'mutation failed'):
            with local.using() as session:
                session.begin(FIRST)
                with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'busy'):
                    self.coordinator().begin(FIRST)
                raise OSError('mutation failed')
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, 'custody_pending'):
            self.attest()
        with local.using() as session:
            self.assertFalse(session.begin(FIRST).checkpoint_saved)
            self.assertEqual(session.finish(FIRST, checkpoint), 1)

    def test_invalid_checkpoint_and_scope_do_not_finalize_publication(self):
        local = self.coordinator()
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'conflict'):
            local.finish(FIRST, self.unexpected_capture)
        local.begin(FIRST)
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'scope_invalid'):
            local.finish(FIRST, lambda _: checkpoint(2))
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'state_invalid'):
            self.coordinator(epoch='a2' * 16).pending()
        self.assertEqual(local.pending(), FIRST)
        self.assertEqual(local.confirmed_generation(), 0)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, 'custody_pending'):
            self.attest()
        local.finish(FIRST, checkpoint)

    def test_insecure_or_damaged_local_state_fails_closed(self):
        local = self.coordinator()
        self.assertIsNone(local.pending())
        self.local_path.chmod(0o644)
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'state_invalid'):
            local.begin(FIRST)
        self.local_path.chmod(0o600)
        with sqlite3.connect(self.local_path) as connection:
            connection.execute('DELETE FROM publication_state')
        with self.assertRaisesRegex(EquipmentRegistryPublicationError, 'state_invalid'):
            local.begin(FIRST)
        self.assertEqual(self.writer.requests, [])
