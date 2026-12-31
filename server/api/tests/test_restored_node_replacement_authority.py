from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from api.errors import ApiError
from api.identities import IdentityRegistry, Principal
from api.node_replacement_authority import ReplacementAuthority
from api.node_replacement_ticket import Phase, verify


DEPLOYMENT = '001122334455'
OTHER = '001122334456'
AUTHORITY_MISMATCH = 'node_replacement_authority_mismatch'


def gateway(deployment):
    return Principal('a' * 64, deployment, deployment, 'gateway_api')


class RestoredNodeReplacementAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.source = self.new_authority()
        self.destination = self.new_authority()
        self.original_public = self.source.public_key(gateway(DEPLOYMENT))
        self.archived_seed = self.source.seed.read()

    def new_authority(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        return ReplacementAuthority(IdentityRegistry(folder / 'identities.sqlite'), folder / 'node-replacement.key')

    def restore(self, authority=None, *, deployment=DEPLOYMENT, public=None, seed=None, wrapped=None):
        selected = self.destination if authority is None else authority
        with selected.registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            selected.restore_deployment_authority(conn, deployment, self.original_public if public is None else public,
                                                  self.archived_seed if seed is None else seed, wrapped)

    def wrapped(self, authority=None, deployment=DEPLOYMENT):
        selected = self.destination if authority is None else authority
        with selected.registry.connection() as conn:
            row = conn.execute('SELECT wrapped_scalar FROM node_replacement_scoped_keys WHERE deployment_id=?',
                               (deployment,)).fetchone()
        return row[0] if row is not None else None

    def stored_anchor(self, authority=None, deployment=DEPLOYMENT):
        selected = self.destination if authority is None else authority
        with selected.registry.connection() as conn:
            row = conn.execute('SELECT public_key FROM node_replacement_authorities WHERE deployment_id=?',
                               (deployment,)).fetchone()
        return row[0] if row is not None else None

    def test_existing_signing_paths_keep_the_old_anchor_and_the_other_deployment(self):
        other_public = self.destination.public_key(gateway(OTHER))
        local_seed = self.destination.seed.read()
        self.assertNotEqual(local_seed, self.archived_seed)
        self.restore()
        wrapped = self.wrapped()
        self.assertEqual(len(wrapped), 60)
        self.assertIsNone(self.wrapped(deployment=OTHER))
        self.assertEqual(self.destination.seed.read(), local_seed)
        self.assertEqual(self.destination.public_key(gateway(DEPLOYMENT)), self.original_public)
        self.assertEqual(self.destination.public_key(gateway(OTHER)), other_public)
        self.restore()
        self.assertEqual(self.wrapped(), wrapped)

        reopened = ReplacementAuthority(self.destination.registry, self.destination.seed.path)
        pinned = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), self.original_public)
        with reopened.registry.connection() as conn:
            signer = reopened.gateway_recovery_signer(conn, DEPLOYMENT)
            self.assertNotIn(signer.private_numbers().private_value.to_bytes(32, 'big'), wrapped)
            self.assertEqual(conn.execute('SELECT count(*) FROM certificates').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT count(*) FROM mqtt_bindings').fetchone()[0], 0)
        scope = b'gateway recovery evidence in a synthetic fixture'
        pinned.verify(signer.sign(scope, ec.ECDSA(hashes.SHA256())), scope, ec.ECDSA(hashes.SHA256()))
        now = 1_800_000_000
        previous = '102030405060'
        permit = reopened.prepare(gateway(DEPLOYMENT), 'f' * 64, 7, 'c' * 32, previous, '102030405061',
                                  'a' * 64, previous, now=now)
        claims = verify(pinned, permit, deployment_uid=bytes.fromhex(DEPLOYMENT),
                        gateway_uid=bytes.fromhex(DEPLOYMENT), now=now)
        self.assertEqual(claims.phase, Phase.PERMIT)

    def test_a_later_backup_rewraps_a_previously_restored_deployment(self):
        self.restore()
        archived_wrapped = self.wrapped()
        second_seed = self.destination.seed.read()
        third = self.new_authority()
        with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
            self.restore(third, seed=second_seed)
        with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
            self.restore(third, seed=self.archived_seed, wrapped=archived_wrapped)
        with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
            self.restore(third, deployment=OTHER, seed=second_seed, wrapped=archived_wrapped)
        self.restore(third, seed=second_seed, wrapped=archived_wrapped)
        self.assertNotEqual(third.seed.read(), second_seed)
        self.assertNotEqual(self.wrapped(third), archived_wrapped)
        self.assertEqual(third.public_key(gateway(DEPLOYMENT)), self.original_public)

    def test_missing_transaction_malformed_archive_and_existing_anchor_never_change_local_material(self):
        with self.destination.registry.connection() as conn:
            with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
                self.destination.restore_deployment_authority(conn, DEPLOYMENT, self.original_public, self.archived_seed)
        for kwargs in (dict(seed=b''), dict(public=b'\x04' + b'\x00' * 64), dict(wrapped=b'0' * 60),
                       dict(deployment='000000000000')):
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
                    self.restore(**kwargs)
        self.assertFalse(self.destination.seed.path.exists())
        self.assertIsNone(self.stored_anchor())
        self.assertIsNone(self.wrapped())

        local_public = self.destination.public_key(gateway(DEPLOYMENT))
        self.assertNotEqual(local_public, self.original_public)
        local_seed = self.destination.seed.read()
        with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
            self.restore()
        self.assertEqual(self.stored_anchor(), local_public)
        self.assertEqual(self.destination.seed.read(), local_seed)
        self.assertIsNone(self.wrapped())

    def test_rollback_removes_both_scoped_rows_and_a_later_retry_reuses_local_seed(self):
        with self.assertRaisesRegex(RuntimeError, 'fixture_rollback'):
            with self.destination.registry.connection() as conn:
                conn.execute('BEGIN IMMEDIATE')
                self.destination.restore_deployment_authority(conn, DEPLOYMENT, self.original_public, self.archived_seed)
                raise RuntimeError('fixture_rollback')
        self.assertIsNone(self.wrapped())
        self.assertIsNone(self.stored_anchor())
        local_seed = self.destination.seed.read()
        self.assertNotEqual(local_seed, self.archived_seed)
        self.restore()
        self.assertEqual(self.destination.seed.read(), local_seed)
        self.assertEqual(self.destination.public_key(gateway(DEPLOYMENT)), self.original_public)

    def test_tampered_wrapped_key_fails_closed_even_when_the_archived_material_still_matches(self):
        self.restore()
        sealed = self.wrapped()
        tampered = sealed[:-1] + bytes([sealed[-1] ^ 1])
        with self.destination.registry.connection() as conn:
            conn.execute('UPDATE node_replacement_scoped_keys SET wrapped_scalar=? WHERE deployment_id=?',
                         (tampered, DEPLOYMENT))
        with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
            self.destination.public_key(gateway(DEPLOYMENT))
        with self.assertRaisesRegex(ApiError, AUTHORITY_MISMATCH):
            self.restore()
        self.assertEqual(self.wrapped(), tampered)

    def test_missing_local_seed_is_never_recreated_when_another_deployment_depends_on_it(self):
        other_public = self.destination.public_key(gateway(OTHER))
        self.destination.seed.path.unlink()
        with self.assertRaisesRegex(ApiError, 'node_replacement_authority_unavailable'):
            self.restore()
        self.assertFalse(self.destination.seed.path.exists())
        self.assertEqual(self.stored_anchor(deployment=OTHER), other_public)
        self.assertIsNone(self.stored_anchor())
