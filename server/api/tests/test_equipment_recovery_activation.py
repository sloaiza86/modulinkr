"""Comprueba la activación del registro firmado y el alcance de su transacción."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api.equipment_recovery_activation import CONFLICT, activate_equipment_registry
from api.equipment_recovery_checkpoint import ATTESTATION_DOMAIN, verify_equipment_recovery_checkpoint
from api.errors import ApiError
from api.gateway_replacement import radio_recovery_invitation_target
from api.identities import IdentityRegistry
from api.node_replacement_authority import ReplacementAuthority


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii')


def public_point(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


class HolderDatabase:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []
        self.on_release = None

    @contextmanager
    def connection(self, deployment_id):
        self.calls.append(deployment_id)
        yield self
        if self.on_release is not None:
            self.on_release()

    @contextmanager
    def cursor(self):
        yield self

    def set_session(self, **options):
        self.calls.append(options)

    def execute(self, query, parameters):
        self.calls.append((' '.join(query.split()), parameters))
        self.results = [(node_id, self.rows[node_id]) for node_id in parameters[0] if node_id in self.rows]

    def fetchall(self):
        return self.results


class EquipmentRecoveryActivationTests(unittest.TestCase):
    deployment = '102030405060'
    old_gateway = '102030405061'
    gateway = '102030405062'
    node_uid = '102030405067'
    retired_uid = '102030405068'
    anchor_operation = 'a' * 32
    operation = 'b' * 32
    snapshot = 'c' * 64
    epoch = 'd' * 32
    now = 1800000000

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = IdentityRegistry(root / 'source.sqlite')
        source_authority = ReplacementAuthority(source, root / 'source.key')
        with source.connection() as conn:
            _, self.public = source_authority._private_key(conn, self.deployment)
        self.archived_seed = source_authority.seed.read()
        self.registry = IdentityRegistry(root / 'target.sqlite')
        self.authority = ReplacementAuthority(self.registry, root / 'target.key')
        self.local_seed = self.authority.seed.read(create=True)
        self.database = HolderDatabase({7: self.node_uid, 8: self.retired_uid})
        self.signer = Ed25519PrivateKey.generate()
        self.node_key = public_point(ec.generate_private_key(ec.SECP256R1()))
        self.node = dict(node_id=7, device_uid=self.node_uid, public_key=self.node_key.hex(), boot_id=42,
                         first_generation=1)
        with self.registry.connection() as conn:
            self.add_gateway(conn, self.gateway, self.anchor_operation, self.deployment)
            conn.executemany('INSERT INTO certificates VALUES(?,?,?,?,?,?,?,?)', (
                ('1' * 64, '1', self.gateway, self.deployment, 'gateway_api', 'fixture-c-api', self.now + 600, None),
                ('2' * 64, '2', self.gateway, self.deployment, 'gateway_mqtt', 'fixture-c-mqtt', self.now + 600, None),
                ('3' * 64, '3', self.retired_uid, self.deployment, 'supernode_mqtt', 'fixture-old',
                 self.now + 400, self.now - 200),
            ))
            conn.execute('INSERT INTO mqtt_bindings VALUES(?,?,?,?)', (self.gateway, 'gateway_mqtt', self.deployment, 255))

    def add_gateway(self, conn, uid, operation, previous):
        conn.execute('''INSERT INTO gateway_replacements(operation_id,deployment_id,previous_device_uid,device_uid,
            api_csr_hash,mqtt_csr_hash,challenge,expires_at,activated_at,state) VALUES(?,?,?,?,?,?,?,?,?,'activated')''',
                     (operation, self.deployment, previous, uid, 'f' * 64, 'e' * 64, 'f' * 32,
                      self.now + 60, self.now - 100))

    def signed_checkpoint(self, **changes):
        scope = dict(deployment_id=self.deployment, operation_id=self.operation, snapshot_id=self.snapshot)
        generation = 9
        checkpoint = canonical(dict(version=1, deployment_id=self.deployment, epoch=self.epoch, generation=generation,
                                    authority_public_key=self.public.hex(), predecessor_roots=[self.deployment,
                                                                                               self.old_gateway],
                                    nodes=[self.node]) | changes)
        nonce = b'\x08' * 32
        raw = canonical(dict(version=1, challenge=nonce.hex(), epoch=self.epoch, generation=generation,
                             checkpoint_sha256=sha256(checkpoint).hexdigest(), issued_at=self.now - 1,
                             expires_at=self.now + 60, pending=False) | scope)
        return verify_equipment_recovery_checkpoint(checkpoint, raw, self.signer.sign(ATTESTATION_DOMAIN + raw),
            pinned_public_key=self.signer.public_key().public_bytes_raw(), challenge=nonce, now=self.now, **scope)

    def activate(self, proof, **changes):
        arguments = dict(deployment_id=self.deployment, operation_id=self.operation, snapshot_id=self.snapshot,
                         gateway_uid=self.gateway, anchor_operation=self.anchor_operation,
                         archived_seed=self.archived_seed, clock=lambda: self.now)
        return activate_equipment_registry(self.registry, self.database, self.authority, proof, **(arguments | changes))

    @staticmethod
    def rows(conn, table):
        return [tuple(row) for row in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]

    def assert_no_activation(self):
        with self.registry.connection() as conn:
            for table in ('gateway_recovery_enrollments', 'gateway_recovery_lineage_bases',
                          'node_replacement_authorities', 'node_replacement_scoped_keys'):
                self.assertEqual(self.rows(conn, table), [])
            table = conn.execute("SELECT 1 FROM sqlite_master WHERE name='equipment_recovery_activations'").fetchone()
            if table is not None:
                self.assertEqual(self.rows(conn, 'equipment_recovery_activations'), [])

    def test_exact_allowlist_lineage_and_authority_commit_before_holder_lock_release(self):
        proof = self.signed_checkpoint(radio_profile_sha256='e1' * 32)
        with self.registry.connection() as conn:
            credentials = {table: self.rows(conn, table) for table in ('certificates', 'mqtt_bindings',
                                                                      'gateway_replacements')}

        def verify_commit():
            with self.registry.connection() as conn:
                self.assertEqual(self.rows(conn, 'gateway_recovery_enrollments'),
                                 [(self.node_uid, self.deployment, 7, self.node_key, 42, 1)])
                self.assertEqual(radio_recovery_invitation_target(conn, self.deployment, self.anchor_operation,
                                                                  self.gateway), (self.old_gateway, 2))
                self.assertEqual(public_point(self.authority.gateway_recovery_signer(conn, self.deployment)),
                                 self.public)
                self.assertEqual({table: self.rows(conn, table) for table in credentials}, credentials)

        self.database.on_release = verify_commit
        result = self.activate(proof)
        self.assertEqual(result, dict(state='activated', deployment_id=self.deployment, operation_id=self.operation,
                                      snapshot_id=self.snapshot, gateway_uid=self.gateway,
                                      anchor_operation=self.anchor_operation, epoch=self.epoch, generation=9,
                                      checkpoint_sha256=proof.checkpoint_sha256, node_count=1,
                                      previous_gateway_uid=self.old_gateway, radio_generation=2,
                                      radio_profile_sha256=proof.radio_profile_sha256, gateway_uid_is_new=True))
        self.assertEqual(self.database.calls, [self.deployment, dict(readonly=False, isolation_level='REPEATABLE READ'),
            ('SELECT node_id,device_uid FROM nodes WHERE node_id=ANY(%s) ORDER BY node_id FOR SHARE', ([7],))])
        self.assertEqual(self.authority.seed.read(), self.local_seed)
        self.registry = IdentityRegistry(self.registry.filename)
        self.database.calls.clear()
        self.assertEqual(self.activate(proof), result)
        self.assertEqual(self.database.calls, [])
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.activate(self.signed_checkpoint(nodes=[]))
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.activate(self.signed_checkpoint(radio_profile_sha256='e2' * 32))
        verify_commit()

    def test_historical_target_and_unknown_profile_are_reported_without_assuming_radio_continuity(self):
        proof = self.signed_checkpoint(radio_profile_sha256=None,
                                       predecessor_roots=[self.deployment, self.gateway, self.old_gateway])
        receipt = self.activate(proof)
        self.assertEqual((receipt['generation'], receipt['radio_generation']), (9, 3))
        self.assertEqual(receipt['previous_gateway_uid'], self.old_gateway)
        self.assertIsNone(receipt['radio_profile_sha256'])
        self.assertIs(receipt['gateway_uid_is_new'], False)
        self.assertEqual(self.activate(proof), receipt)

    def test_same_gateway_keeps_the_protected_profile_and_radio_generation(self):
        proof = self.signed_checkpoint(radio_profile_sha256='e1' * 32,
                                       predecessor_roots=[self.deployment, self.gateway])
        receipt = self.activate(proof)
        self.assertEqual(receipt['previous_gateway_uid'], self.gateway)
        self.assertEqual(receipt['radio_generation'], 1)
        self.assertEqual(receipt['radio_profile_sha256'], proof.radio_profile_sha256)
        self.assertIs(receipt['gateway_uid_is_new'], False)
        self.assertEqual(self.activate(proof), receipt)

    def test_conflicting_postgres_or_sqlite_holder_fails_without_activating_any_node(self):
        proof = self.signed_checkpoint()
        self.database.rows[7] = self.retired_uid
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.activate(proof)
        self.assert_no_activation()
        self.database.rows[7] = self.node_uid
        with self.registry.connection() as conn:
            conn.execute('INSERT INTO node_replacement_bindings VALUES(?,?,?,?)', (self.deployment, 7, self.retired_uid, 2))
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.activate(proof)
        self.assert_no_activation()

    def test_write_failure_rolls_back_authority_lineage_and_receipt(self):
        with self.registry.connection() as conn:
            conn.execute('''CREATE TRIGGER reject_fixture_node BEFORE INSERT ON gateway_recovery_enrollments BEGIN
                SELECT RAISE(ABORT,'fixture_failure'); END''')
        proof = self.signed_checkpoint()
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.activate(proof)
        self.assert_no_activation()
        with self.registry.connection() as conn:
            conn.execute('DROP TRIGGER reject_fixture_node')
        self.assertEqual(self.activate(proof)['node_count'], 1)

    def test_live_proof_scope_and_current_gateway_are_required_on_every_call(self):
        proof = self.signed_checkpoint()
        for value, options in ((proof.checkpoint, {}), (proof, dict(operation_id='e' * 32)),
                               (proof, dict(snapshot_id='1' * 64)), (proof, dict(clock=lambda: proof.expires_at)),
                               (proof, dict(anchor_operation='f' * 32)), (proof, dict(gateway_uid=self.old_gateway))):
            with self.subTest(options=options), self.assertRaisesRegex(ApiError, CONFLICT):
                self.activate(value, **options)
        self.assert_no_activation()
        self.activate(proof)
        with self.registry.connection() as conn:
            self.add_gateway(conn, '102030405069', 'e' * 32, self.gateway)
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.activate(proof)


if __name__ == '__main__':
    unittest.main()
