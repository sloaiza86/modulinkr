from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api.equipment_recovery_checkpoint import ATTESTATION_DOMAIN, verify_equipment_recovery_checkpoint
from api.equipment_recovery_export import CONFLICT, export_equipment_registry
from api.errors import ApiError
from api.identities import IdentityRegistry, Principal
from api.node_replacement_authority import ReplacementAuthority


DEPLOYMENT = '102030405060'
REPLACEMENT_ROOT = '102030405061'
CURRENT = '102030405067'
PREVIOUS = '102030405068'
OTHER = '102030405069'
OPERATION = 'a' * 32


def point():
    return ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')


class ProjectionDatabase:
    def __init__(self):
        self.holders = [(7, CURRENT, False), (8, OTHER, False)]
        self.retired = []
        self.calls = []

    @contextmanager
    def connection(self, deployment):
        self.calls.append(deployment)
        yield self

    def set_session(self, **options):
        self.calls.append(options)

    @contextmanager
    def cursor(self):
        yield self

    def execute(self, query, parameters=None):
        if 'FROM identity_node_replacements' in query:
            self.result = [row for row in self.retired if row[1] in parameters[0]]
        else:
            if 'FROM nodes WHERE device_uid IS NOT NULL' not in query:
                raise AssertionError(query)
            self.result = self.holders

    def fetchall(self):
        return self.result


class EquipmentRecoveryExportTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.registry = IdentityRegistry(directory / 'identities.sqlite')
        self.authority = ReplacementAuthority(self.registry, directory / 'replacement.key')
        self.public = self.authority.public_key(Principal('f' * 64, DEPLOYMENT, DEPLOYMENT, 'gateway_api'))
        self.database = ProjectionDatabase()
        self.epoch = 'e' * 32
        self.node_key = point()
        self.enroll(CURRENT, 7, self.node_key)

    def enroll(self, uid, origin, public=None, *, first_generation=0):
        with self.registry.connection() as conn:
            conn.execute('''INSERT INTO gateway_recovery_enrollments
                (device_uid,deployment_id,node_id,public_key,boot_id,first_generation) VALUES(?,?,?,?,?,?)''',
                         (uid, DEPLOYMENT, origin, point() if public is None else public, 18, first_generation))

    def project(self, **parameters):
        return export_equipment_registry(self.registry, self.database, self.authority, deployment_id=DEPLOYMENT,
                                         epoch=self.epoch, generation=9, **parameters)

    def replacement(self, *, state='applied', expires=None):
        expiry = int(time.time()) + 600 if expires is None else expires
        with self.registry.connection() as conn:
            conn.execute('''INSERT INTO node_replacement_tickets
                (deployment_id,operation_id,node_id,gateway_uid,actor,previous_uid,candidate_uid,config_hash,
                 generation,issued_at,expires_at,state,permit) VALUES(?,?,7,?,?,?,?,?,1,?,?,?,?)''',
                         (DEPLOYMENT, OPERATION, DEPLOYMENT, 'f' * 64, PREVIOUS, CURRENT, '1' * 64,
                          expiry - 600, expiry, state, b'fixture'))
            if state == 'applied':
                conn.execute('INSERT INTO node_replacement_bindings VALUES(?,7,?,1)', (DEPLOYMENT, CURRENT))

    def test_canonical_projection_can_be_verified_with_the_pinned_authority_and_lineage(self):
        with self.registry.connection() as conn:
            conn.execute('''INSERT INTO gateway_replacements
                (operation_id,deployment_id,previous_device_uid,device_uid,api_csr_hash,mqtt_csr_hash,challenge,
                 expires_at,activated_at,state) VALUES(?,?,?,?,?,?,?,?,?,'activated')''',
                         (OPERATION, DEPLOYMENT, DEPLOYMENT, REPLACEMENT_ROOT, 'e' * 64, 'f' * 64, 'x', 2, 1))
        checkpoint = self.project()
        self.assertEqual(self.project(), checkpoint)
        self.assertEqual(self.database.calls[:2], [DEPLOYMENT, dict(readonly=True, isolation_level='REPEATABLE READ')])
        key = Ed25519PrivateKey.generate()
        scope = dict(deployment_id=DEPLOYMENT, operation_id='b' * 32, snapshot_id='c' * 64)
        nonce = b'\x08' * 32
        head = canonical(dict(version=1, challenge=nonce.hex(), epoch=self.epoch, generation=9, issued_at=500,
                              expires_at=600, pending=False, checkpoint_sha256=sha256(checkpoint).hexdigest(), **scope))
        verified = verify_equipment_recovery_checkpoint(checkpoint, head, key.sign(ATTESTATION_DOMAIN + head),
            pinned_public_key=key.public_key().public_bytes_raw(), challenge=nonce, now=550, **scope)
        self.assertEqual(verified.predecessor_roots, (DEPLOYMENT, REPLACEMENT_ROOT))
        self.assertEqual(verified.authority_public_key, self.public)
        self.assertEqual([(node.node_id, node.device_uid, node.public_key, node.boot_id) for node in verified.nodes],
                         [(7, CURRENT, self.node_key, 18)])
        self.assertNotIn('certificate', json.loads(checkpoint))

    def test_export_binds_the_profile_commitment_only_to_the_live_gateway(self):
        with self.assertRaisesRegex(ApiError, 'equipment_recovery_export_invalid'):
            self.project(radio_profile_sha256='f' * 64)
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project(gateway_uid=REPLACEMENT_ROOT, radio_profile_sha256='f' * 64)
        exported = json.loads(self.project(gateway_uid=DEPLOYMENT, radio_profile_sha256='f' * 64))
        self.assertEqual(exported['radio_profile_sha256'], 'f' * 64)
        self.assertNotIn('radio_profile_sha256', json.loads(self.project()))

    def test_retired_row_can_only_be_omitted_with_matching_applied_receipts(self):
        self.enroll(PREVIOUS, 7)
        self.replacement()
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project()
        self.database.retired.append((7, PREVIOUS, CURRENT, 'b' * 32))
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project()
        self.database.retired.append((7, PREVIOUS, CURRENT, OPERATION))
        self.assertEqual([row['device_uid'] for row in json.loads(self.project())['nodes']], [CURRENT])
        with self.registry.connection() as conn:
            conn.execute('DELETE FROM gateway_recovery_enrollments WHERE device_uid=?', (CURRENT,))
        self.assertEqual(json.loads(self.project())['nodes'], [])
        self.database.holders.append((9, PREVIOUS, False))
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project()

    def test_active_conflict_and_unconfirmed_renumbering_are_not_valid_projections(self):
        for holders in ([(7, CURRENT, True)], [(9, CURRENT, False)], [(7, CURRENT, False), (9, CURRENT, False)],
                        [(7, OTHER, False)]):
            with self.subTest(holders=holders):
                self.database.holders = holders
                with self.assertRaisesRegex(ApiError, CONFLICT):
                    self.project()

    def test_pending_replacement_and_applied_sqlite_ahead_of_postgres_block_export(self):
        self.replacement(state='prepared')
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project()
        with self.registry.connection() as conn:
            conn.execute('UPDATE node_replacement_tickets SET expires_at=1 WHERE operation_id=?', (OPERATION,))
        self.assertEqual([row['device_uid'] for row in json.loads(self.project())['nodes']], [CURRENT])
        with self.registry.connection() as conn:
            conn.execute("UPDATE node_replacement_tickets SET state='applied' WHERE operation_id=?", (OPERATION,))
            conn.execute('INSERT INTO node_replacement_bindings VALUES(?,7,?,1)', (DEPLOYMENT, CURRENT))
        self.database.holders = [(7, PREVIOUS, False)]
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project()

    def test_only_a_transport_revocation_without_a_live_successor_is_ambiguous(self):
        now = time.time()
        with self.registry.connection() as conn:
            conn.execute('INSERT INTO certificates VALUES(?,?,?,?,?,?,?,?)',
                         ('1' * 64, '1', CURRENT, DEPLOYMENT, 'supernode_mqtt', 'fixture-old', now + 60, now))
        with self.assertRaisesRegex(ApiError, CONFLICT):
            self.project()
        with self.registry.connection() as conn:
            conn.execute('INSERT INTO certificates VALUES(?,?,?,?,?,?,?,?)',
                         ('2' * 64, '2', CURRENT, DEPLOYMENT, 'supernode_mqtt', 'fixture-current', now + 60, None))
        self.assertEqual([row['device_uid'] for row in json.loads(self.project())['nodes']], [CURRENT])

    def test_explicit_revocation_omits_the_node_without_removing_its_history(self):
        now = time.time()
        with self.registry.connection() as conn:
            conn.execute('CREATE TABLE mqtt_certificate_revocations(deployment_id,device_uid,fingerprint,revoked_at)')
            conn.execute('INSERT INTO certificates VALUES(?,?,?,?,?,?,?,?)',
                         ('1' * 64, '1', CURRENT, DEPLOYMENT, 'supernode_mqtt', 'fixture-old', now + 60, now))
            conn.execute('INSERT INTO mqtt_certificate_revocations VALUES(?,?,?,?)',
                         (DEPLOYMENT, CURRENT, '1' * 64, now))
        self.assertEqual(json.loads(self.project())['nodes'], [])
        with self.registry.connection() as conn:
            self.assertIsNotNone(conn.execute('SELECT 1 FROM gateway_recovery_enrollments WHERE device_uid=?',
                                              (CURRENT,)).fetchone())

    @unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PostgreSQL temporal no configurado')
    def test_existing_postgres_reader_can_verify_a_committed_retirement(self):
        from test_postgres_queries import PostgresAdapter, PostgresProcess

        self.enroll(PREVIOUS, 7)
        self.replacement()
        postgres = PostgresProcess()
        self.addCleanup(postgres.close)
        postgres.query('SELECT public.ensure_modulinkr_assignments($1)', (DEPLOYMENT,))
        postgres.query(f'INSERT INTO ml_{DEPLOYMENT}.nodes(node_id,name,device_uid) VALUES(7,$1,$2)',
                       ('Node', CURRENT))
        postgres.query(f'''INSERT INTO ml_{DEPLOYMENT}.identity_node_replacements
            (origin,retired_uid,replacement_uid,operation_id,catalog_digest) VALUES(7,$1,$2,$3,$4)''',
                       (PREVIOUS, CURRENT, OPERATION, 'd' * 64))
        postgres.execute_script('RESET SESSION AUTHORIZATION; SET SESSION AUTHORIZATION modulinkr_ro')
        self.database = PostgresAdapter(postgres)
        exported = json.loads(self.project())
        self.assertEqual([node['device_uid'] for node in exported['nodes']], [CURRENT])
