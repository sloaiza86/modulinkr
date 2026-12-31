"""Comprueba la persistencia, la vigencia y los reintentos del custodio."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from server.api.equipment_recovery_checkpoint import (
    EquipmentRecoveryCheckpointError,
    verify_equipment_recovery_checkpoint,
)
from shared.backup.equipment_registry_custody import (
    CONFLICT,
    PENDING,
    SCOPE_INVALID,
    STATE_INVALID,
    UNAVAILABLE,
    EquipmentRegistryCustody,
    EquipmentRegistryCustodyError,
    RegistryReservation,
)
from shared.backup.equipment_registry_command import READ_COMMAND, REQUEST_INVALID, attest_request, main


def point():
    return ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()


class EquipmentRegistryCustodyTests(unittest.TestCase):
    deployment = '102030405060'
    epoch = 'a' * 32
    mutation = 'b' * 32
    restore = 'c' * 32
    snapshot = 'd' * 64
    challenge = b'\x11' * 32
    now = 1800000000

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())) / 'protected'
        self.key = Ed25519PrivateKey.generate()
        self.clock = lambda: self.now
        self.custody = EquipmentRegistryCustody.initialize(self.directory, self.key, clock=self.clock)
        self.authority = point()
        self.node = dict(node_id=7, device_uid='102030405067', public_key=point(), boot_id=42, first_generation=0)
        self.scope = dict(deployment_id=self.deployment, epoch=self.epoch, expected_generation=0,
                          operation_id=self.mutation)
        self.restore_scope = dict(deployment_id=self.deployment, operation_id=self.restore, snapshot_id=self.snapshot,
                                  challenge=self.challenge)

    def checkpoint(self, generation=1, **changes):
        value = dict(version=1, deployment_id=self.deployment, epoch=self.epoch, generation=generation,
                     authority_public_key=self.authority, predecessor_roots=[self.deployment], nodes=[self.node])
        return json.dumps(value | changes, sort_keys=True, separators=(',', ':')).encode('ascii')

    def attest(self, **changes):
        return self.custody.attest(**(self.restore_scope | dict(expires_at=self.now + 30) | changes))

    def verified(self, proof, **changes):
        return verify_equipment_recovery_checkpoint(
            **{name: base64.b64decode(value, validate=True) for name, value in proof.items()},
            pinned_public_key=self.custody.public_key, now=self.now, **(self.restore_scope | changes))

    def commit_first(self):
        checkpoint = self.checkpoint()
        self.assertEqual(self.custody.reserve(**self.scope), RegistryReservation(1, committed=False))
        self.assertEqual(self.custody.commit(checkpoint, **self.scope), 1)
        return checkpoint

    def test_reservation_and_commit_retries_survive_restart(self):
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, UNAVAILABLE):
            self.attest()
        self.assertEqual(self.custody.reserve(**self.scope), RegistryReservation(1, committed=False))
        self.custody = EquipmentRegistryCustody(self.directory, self.key, clock=self.clock)
        self.assertEqual(self.custody.reserve(**self.scope), RegistryReservation(1, committed=False))
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, PENDING):
            self.attest()
        checkpoint = self.checkpoint()
        self.assertEqual(self.custody.commit(checkpoint, **self.scope), 1)
        self.custody = EquipmentRegistryCustody(self.directory, self.key, clock=self.clock)
        self.assertEqual(self.custody.reserve(**self.scope), RegistryReservation(1, committed=True))
        self.assertEqual(self.custody.commit(checkpoint, **self.scope), 1)
        verified = self.verified(self.attest())
        self.assertEqual((verified.checkpoint, verified.generation, verified.epoch), (checkpoint, 1, self.epoch))
        self.assertEqual(verified.nodes[0].device_uid, self.node['device_uid'])

    def test_forced_reader_is_scoped_to_the_configured_path_and_deployment(self):
        self.commit_first()
        scope = dict(destination_path='/backups/field', deployment_id=self.deployment)
        request = dict(**scope, mode='compose', operation_id=self.restore, snapshot_id=self.snapshot,
                       challenge=self.challenge.hex(), expires_at=self.now + 30)

        def verify(value):
            return attest_request(self.custody, BytesIO(value), **scope)

        self.assertEqual(self.verified(verify(json.dumps(request).encode())).generation, 1)
        for invalid in (dict(destination_path='/another'), dict(deployment_id='102030405069'),
                        dict(mode='other'), dict(command='reserve'), dict(challenge='bad')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(EquipmentRegistryCustodyError, REQUEST_INVALID):
                verify(json.dumps(request | invalid).encode())
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, REQUEST_INVALID):
            verify(json.dumps(request).encode()[:-1] + b',"mode":"native"}')

    def test_pending_generation_blocks_attestation_and_does_not_accept_old_requests(self):
        old = self.commit_first()
        old_proof = self.attest()
        self.assertEqual(self.verified(old_proof).generation, 1)
        next_scope = self.scope | dict(expected_generation=1, operation_id='e' * 32)
        self.assertEqual(self.custody.reserve(**next_scope), RegistryReservation(2, committed=False))
        self.custody = EquipmentRegistryCustody(self.directory, self.key, clock=self.clock)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, PENDING):
            self.attest()
        for conflict in (self.scope, next_scope | dict(operation_id='f' * 32),
                         next_scope | dict(expected_generation=2), next_scope | dict(epoch='f' * 32)):
            with self.subTest(conflict=conflict), self.assertRaisesRegex(EquipmentRegistryCustodyError, CONFLICT):
                self.custody.reserve(**conflict)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, CONFLICT):
            self.custody.commit(old, **self.scope)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, SCOPE_INVALID):
            self.custody.commit(old, **next_scope)
        current = self.checkpoint(2, nodes=[])
        self.assertEqual(self.custody.commit(current, **next_scope), 2)
        new_challenge = b'\x22' * 32
        with self.assertRaises(EquipmentRecoveryCheckpointError):
            self.verified(old_proof, challenge=new_challenge)
        verified = self.verified(self.attest(challenge=new_challenge), challenge=new_challenge)
        self.assertEqual((verified.generation, verified.nodes), (2, ()))
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, UNAVAILABLE):
            self.attest(deployment_id='102030405069')
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, CONFLICT):
            self.custody.reserve(**(self.scope | dict(expected_generation=2)))
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, CONFLICT):
            self.custody.commit(self.checkpoint(2), **next_scope)

    def test_parallel_competing_mutations_cannot_reserve_the_same_generation_twice(self):
        self.commit_first()
        barrier = Barrier(2, timeout=5)

        def reserve(operation):
            custody = EquipmentRegistryCustody(self.directory, self.key, clock=self.clock)
            barrier.wait()
            try:
                return custody.reserve(**(self.scope | dict(expected_generation=1, operation_id=operation)))
            except EquipmentRegistryCustodyError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(reserve, ('e' * 32, 'f' * 32)))
        self.assertCountEqual(results, [RegistryReservation(2, committed=False), CONFLICT])
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, PENDING):
            self.attest()

    def test_failed_sqlite_commit_preserves_pending_reservation_until_real_retry(self):
        self.custody.reserve(**self.scope)
        checkpoint = self.checkpoint()
        with closing(sqlite3.connect(self.custody.path)) as connection, connection:
            connection.execute('''CREATE TRIGGER reject_fixture_commit BEFORE UPDATE OF checkpoint ON registry_heads BEGIN
                SELECT RAISE(ABORT,'fixture_failure'); END''')
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, UNAVAILABLE):
            self.custody.commit(checkpoint, **self.scope)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, PENDING):
            self.attest()
        with closing(sqlite3.connect(self.custody.path)) as connection, connection:
            connection.execute('DROP TRIGGER reject_fixture_commit')
        self.assertEqual(self.custody.commit(checkpoint, **self.scope), 1)
        self.assertEqual(self.verified(self.attest()).checkpoint, checkpoint)

    def test_wrong_state_key_missing_file_and_invalid_checkpoint_fail_closed(self):
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, STATE_INVALID):
            EquipmentRegistryCustody.initialize(self.directory, self.key)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, STATE_INVALID):
            EquipmentRegistryCustody(self.directory, Ed25519PrivateKey.generate())
        self.custody.reserve(**self.scope)
        for invalid in (b'', b'{}', self.checkpoint(2), self.checkpoint() + b'\n',
                        self.checkpoint(nodes=[self.node, self.node])):
            with self.subTest(invalid_size=len(invalid)), self.assertRaisesRegex(EquipmentRegistryCustodyError,
                                                                              SCOPE_INVALID):
                self.custody.commit(invalid, **self.scope)
        self.custody.commit(self.checkpoint(), **self.scope)
        for invalid in (dict(challenge=b'\0' * 32), dict(snapshot_id='1' * 63), dict(expires_at=self.now),
                        dict(expires_at=self.now + 301)):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(EquipmentRegistryCustodyError, SCOPE_INVALID):
                self.attest(**invalid)
        self.custody.path.unlink()
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, UNAVAILABLE):
            EquipmentRegistryCustody(self.directory, self.key)
        self.assertFalse(self.custody.path.exists())

    def initialize_command(self, state, signing_key, environment=None):
        output, error = StringIO(), StringIO()
        with patch.dict(os.environ, environment or {}, clear=True), redirect_stdout(output), redirect_stderr(error):
            code = main(['initialize', '--state', str(state), '--signing-key', str(signing_key),
                         '--destination-path', '/backups', '--deployment-id', self.deployment])
        return code, output.getvalue(), error.getvalue()

    def test_local_command_initializes_once_and_keeps_registry_and_signing_key(self):
        state = self.directory.parent / 'new-custody'
        state.mkdir(mode=0o700)
        key_path = state / 'signing.key'
        code, output, error = self.initialize_command(state, key_path)
        self.assertEqual((code, error), (0, ''))
        key_bytes = key_path.read_bytes()
        key = Ed25519PrivateKey.from_private_bytes(key_bytes)
        receipt = json.loads(output)
        self.assertEqual(receipt, dict(state=str(state), destination_path='/backups', deployment_id=self.deployment,
                                      public_key=key.public_key().public_bytes_raw().hex(), created=True))
        self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
        self.custody = EquipmentRegistryCustody(state, key, clock=self.clock)
        self.commit_first()
        code, output, error = self.initialize_command(state, key_path)
        self.assertEqual((code, error, json.loads(output)), (0, '', {**receipt, 'created': False}))
        self.assertEqual(key_path.read_bytes(), key_bytes)
        self.assertEqual(self.verified(self.attest()).generation, 1)

    def test_initialize_is_inaccessible_through_ssh_and_refuses_partial_state(self):
        state = self.directory.parent / 'another-custody'
        state.mkdir(mode=0o700)
        key_path = state / 'signing.key'
        for original_command in (READ_COMMAND, 'modulinkr-equipment-registry initialize', ''):
            with self.subTest(command=original_command):
                code, output, _ = self.initialize_command(state, key_path, {'SSH_ORIGINAL_COMMAND': original_command})
                self.assertEqual((code, output, list(state.iterdir())), (1, '', []))

        alternate_key = self.directory / 'missing.key'
        self.assertTrue(self.custody.path.exists())
        self.assertEqual(self.initialize_command(self.directory, alternate_key)[:2], (1, ''))
        self.assertFalse(alternate_key.exists())

        self.assertEqual(self.initialize_command(state, key_path)[0], 0)
        key_bytes = key_path.read_bytes()
        database = EquipmentRegistryCustody(state, Ed25519PrivateKey.from_private_bytes(key_bytes)).path
        database.unlink()
        self.assertEqual(self.initialize_command(state, key_path)[:2], (1, ''))
        self.assertEqual(key_path.read_bytes(), key_bytes)
        self.assertFalse(database.exists())


if __name__ == '__main__':
    unittest.main()
