import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api.equipment_recovery_checkpoint import verify_equipment_recovery_checkpoint
from api.equipment_registry_runtime import EquipmentRegistryRuntime
from api.errors import ApiError
from api.identities import IdentityRegistry, Principal
from api.node_replacement_authority import ReplacementAuthority
from shared.backup.equipment_registry_custody import EquipmentRegistryCustody, EquipmentRegistryCustodyError
from test_equipment_recovery_export import CURRENT, DEPLOYMENT, OTHER, ProjectionDatabase, point
from test_equipment_registry_publication import EPOCH, NOW, Writer


class EquipmentRegistryRuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        registry = IdentityRegistry(directory / 'identities.sqlite')
        authority = ReplacementAuthority(registry, directory / 'replacement.key')
        authority.public_key(Principal('f' * 64, DEPLOYMENT, DEPLOYMENT, 'gateway_api'))
        self.registry = registry
        self.database = ProjectionDatabase()
        self.database.holders = []
        config_root, state_root = directory / 'writers', directory / 'publication'
        config = config_root / DEPLOYMENT
        config.mkdir(parents=True, mode=0o700)
        manifest = config / 'publication.json'
        manifest.write_text(json.dumps(dict(epoch=EPOCH, initial_generation=0)), encoding='ascii')
        manifest.chmod(0o600)
        self.custody = EquipmentRegistryCustody.initialize(directory / 'custody', Ed25519PrivateKey.generate(),
                                                          clock=lambda: NOW)
        self.writer = Writer(self.custody, state_root / (DEPLOYMENT + '.sqlite'))
        self.enterContext(patch('api.equipment_registry_runtime.load_equipment_registry_writer',
                                return_value=self.writer))
        self.protect_floor = self.enterContext(patch('api.equipment_registry_runtime.ensure_protected_floor',
                                                     return_value=True))
        self.runtime = EquipmentRegistryRuntime(registry, self.database, authority, config_root, state_root)
        self.gateway = SimpleNamespace(deployment_id=DEPLOYMENT, device_uid=DEPLOYMENT)
        self.runtime.run(DEPLOYMENT, lambda: None)
        self.assertEqual(self.published().generation, 1)

    def published(self):
        scope = dict(deployment_id=DEPLOYMENT, operation_id='84' * 16, snapshot_id='ab' * 32,
                     challenge=b't' * 32)
        response = self.custody.attest(expires_at=NOW + 60, **scope)
        return verify_equipment_recovery_checkpoint(*(base64.b64decode(response[field], validate=True)
                                                      for field in ('checkpoint', 'attestation', 'signature')),
            pinned_public_key=self.custody.public_key, now=NOW, **scope)

    def assert_attestation_pending(self):
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, 'custody_pending'):
            self.published()

    def enroll(self, uid, node_id):
        self.assert_attestation_pending()
        with self.registry.connection() as conn:
            conn.execute('''INSERT INTO gateway_recovery_enrollments
                (device_uid,deployment_id,node_id,public_key,boot_id,first_generation) VALUES(?,?,?,?,?,?)''',
                         (uid, DEPLOYMENT, node_id, point(), 18, 0))
        return node_id

    def test_unsettled_postgres_inhibits_old_head_and_resumes_after_lost_commit_response(self):
        self.assertEqual(self.runtime.run(DEPLOYMENT, lambda: self.enroll(CURRENT, 7)), 7)
        self.assert_attestation_pending()
        publication = self.runtime._publication(DEPLOYMENT)
        pending = publication.pending()
        self.assertIsNotNone(pending)
        self.runtime.resume_pending()
        self.assert_attestation_pending()
        self.assertEqual(publication.pending(), pending)

        self.database.holders = [(7, CURRENT, False)]
        self.writer.drop_commit_response = True
        self.runtime.resume_pending()
        self.assertEqual(publication.pending(), pending)
        current = self.published()
        self.assertEqual((current.generation, [node.device_uid for node in current.nodes]), (2, [CURRENT]))
        self.runtime.resume_pending()
        self.assertIsNone(publication.pending())
        self.assertEqual(publication.confirmed_generation(), 2)

    def test_next_mutation_waits_until_frozen_checkpoint_is_published(self):
        self.database.holders = [(7, CURRENT, False), (8, OTHER, False)]
        self.writer.fail_commit = True
        self.assertEqual(self.runtime.run(DEPLOYMENT, lambda: self.enroll(CURRENT, 7)), 7)
        self.assert_attestation_pending()
        with self.assertRaisesRegex(ApiError, 'publication_unavailable'):
            self.runtime.run(DEPLOYMENT, lambda: self.fail('mutation executed while older bytes were frozen'))

        self.writer.fail_commit = False
        self.assertEqual(self.runtime.run(DEPLOYMENT, lambda: self.enroll(OTHER, 8)), 8)
        records = [json.loads(payload) for phase, payload in self.writer.requests if phase == 'commit']
        second = [record for record in records if record['generation'] == 2]
        self.assertEqual(len(second), 3)
        self.assertEqual(second, [second[0]] * 3)
        self.assertEqual([node['device_uid'] for node in second[0]['nodes']], [CURRENT])
        latest = self.published()
        self.assertEqual((latest.generation, [node.device_uid for node in latest.nodes]), (3, [CURRENT, OTHER]))

    def test_radio_keeps_old_head_inhibited_until_exact_applied_or_unchanged_profile(self):
        initial = '1c' * 32
        next_profile = '2a' * 32
        first = '96' * 16
        second = '97' * 16
        self.assertEqual(self.runtime.radio(self.gateway, action='reserve', operation_id=first, expected_generation=1,
                                            radio_profile_sha256=initial)['state'], 'reserved')
        self.runtime.resume_pending()
        self.assert_attestation_pending()
        with self.assertRaisesRegex(ApiError, 'publication_conflict'):
            self.runtime.radio(self.gateway, action='commit', operation_id=first, outcome='applied',
                               radio_profile_sha256=next_profile)
        self.assert_attestation_pending()
        self.assertEqual(self.runtime.radio(self.gateway, action='commit', operation_id=first, outcome='applied',
                                            radio_profile_sha256=initial)['state'], 'committed')
        self.assertEqual(self.published().radio_profile_sha256, initial)

        self.runtime.radio(self.gateway, action='reserve', operation_id=second, expected_generation=2,
                           radio_profile_sha256=next_profile)
        with self.assertRaisesRegex(ApiError, 'publication_conflict'):
            self.runtime.radio(self.gateway, action='commit', operation_id=second, outcome='unchanged',
                               radio_profile_sha256=next_profile)
        self.runtime.resume_pending()
        self.assert_attestation_pending()
        self.runtime.radio(self.gateway, action='commit', operation_id=second, outcome='unchanged',
                           radio_profile_sha256=initial)
        latest = self.published()
        self.assertEqual((latest.generation, latest.radio_profile_sha256), (3, initial))

    def test_radio_reserve_ack_loss_retains_exact_plan_until_gateway_retries(self):
        operation = 'a7' * 16
        intended = 'c2' * 32
        self.writer.drop_reserve_response = True
        with self.assertRaisesRegex(ApiError, 'publication_unavailable'):
            self.runtime.radio(self.gateway, action='reserve', operation_id=operation, expected_generation=1,
                               radio_profile_sha256=intended)
        self.runtime.resume_pending()
        self.assert_attestation_pending()
        self.assertEqual(self.runtime.radio(self.gateway, action='reserve', operation_id=operation,
                                            expected_generation=1, radio_profile_sha256=intended)['state'], 'reserved')
        self.runtime.radio(self.gateway, action='commit', operation_id=operation, outcome='applied',
                           radio_profile_sha256=intended)
        self.assertEqual(self.published().radio_profile_sha256, intended)

    def test_radio_status_does_not_report_unpublished_profile_as_confirmed(self):
        operation, intended = 'bc' * 16, 'ac' * 32
        self.runtime.radio(self.gateway, action='reserve', operation_id=operation, expected_generation=1,
                           radio_profile_sha256=intended)
        self.writer.fail_commit = True
        with self.assertRaisesRegex(ApiError, 'publication_unavailable'):
            self.runtime.radio(self.gateway, action='commit', operation_id=operation, outcome='applied',
                               radio_profile_sha256=intended)
        status = self.runtime.radio(self.gateway, action='status')
        self.assertEqual((status['generation'], status['radio_profile_sha256']), (1, None))
        self.writer.fail_commit = False
        self.runtime.resume_pending()
        status = self.runtime.radio(self.gateway, action='status')
        self.assertEqual((status['generation'], status['radio_profile_sha256']), (2, intended))

    def test_first_profile_waits_until_the_existing_radio_floor_is_protected(self):
        operation, intended = 'bc' * 16, 'ac' * 32
        self.runtime.radio(self.gateway, action='reserve', operation_id=operation, expected_generation=1,
                           radio_profile_sha256=intended)
        self.protect_floor.return_value = False
        with self.assertRaisesRegex(ApiError, 'gateway_radio_sessions_continuity_required'):
            self.runtime.radio(self.gateway, action='commit', operation_id=operation, outcome='applied',
                               radio_profile_sha256=intended)
        self.runtime.resume_pending()
        self.assert_attestation_pending()
        self.assertIsNone(self.runtime.radio(self.gateway, action='status')['radio_profile_sha256'])

        self.protect_floor.return_value = True
        self.runtime.radio(self.gateway, action='commit', operation_id=operation, outcome='applied',
                           radio_profile_sha256=intended)
        self.protect_floor.assert_called_with(self.registry, self.gateway, self.writer, operation)
        self.assertEqual(self.published().radio_profile_sha256, intended)

    def test_gateway_reenrollment_on_fresh_server_does_not_reserve_or_replace_live_checkpoint(self):
        existing = self.published()
        config = self.runtime.config_root / DEPLOYMENT / 'publication.json'
        config.write_text(json.dumps(dict(epoch=EPOCH, initial_generation=existing.generation)), encoding='ascii')
        fresh = EquipmentRegistryRuntime(self.registry, self.database, self.runtime.authority,
                                         self.runtime.config_root, self.runtime.state_root.parent / 'fresh')
        previous_calls = tuple(self.writer.requests)
        self.assertEqual(fresh.gateway_activation(DEPLOYMENT, lambda: 'reenrolled'), 'reenrolled')
        with self.assertRaisesRegex(ApiError, 'publication_conflict'):
            fresh.run(DEPLOYMENT, lambda: self.fail('trust mutated before the protected registry was restored'))
        self.assertEqual(tuple(self.writer.requests), previous_calls)
        self.assertEqual(self.published().checkpoint, existing.checkpoint)

    def test_existing_publication_cannot_be_bypassed_if_writer_configuration_disappears(self):
        with patch('api.equipment_registry_runtime.load_equipment_registry_writer', return_value=None):
            with self.assertRaisesRegex(ApiError, 'publication_unavailable'):
                self.runtime.run(DEPLOYMENT, lambda: self.fail('trust mutated without the protected writer'))
            with self.assertRaisesRegex(ApiError, 'publication_unavailable'):
                self.runtime.radio(self.gateway, action='status')

    def test_fresh_server_keeps_the_same_gateway_profile_on_the_next_generation(self):
        digest, operation = 'ae' * 32, '9a' * 16
        self.runtime.radio(self.gateway, action='reserve', operation_id=operation, expected_generation=1,
                           radio_profile_sha256=digest)
        self.runtime.radio(self.gateway, action='commit', operation_id=operation, outcome='applied',
                           radio_profile_sha256=digest)
        self.assertEqual(self.published().radio_profile_sha256, digest)

        config = self.runtime.config_root / DEPLOYMENT / 'publication.json'
        config.write_text(json.dumps(dict(epoch=EPOCH, initial_generation=2)), encoding='ascii')
        restored_state = self.runtime.state_root.parent / 'restored'
        restored = EquipmentRegistryRuntime(self.registry, self.database, self.runtime.authority,
                                            self.runtime.config_root, restored_state)
        receipt = dict(state='activated', deployment_id=DEPLOYMENT, epoch=EPOCH, generation=2,
                       gateway_uid=DEPLOYMENT, previous_gateway_uid=DEPLOYMENT, radio_profile_sha256=digest)
        with self.registry.connection() as conn:
            conn.execute('CREATE TABLE equipment_recovery_activations(deployment_id,operation_id,receipt)')
            conn.execute('INSERT INTO equipment_recovery_activations VALUES(?,?,?)',
                         (DEPLOYMENT, operation, json.dumps(receipt)))
        self.writer.local_path = restored_state / (DEPLOYMENT + '.sqlite')
        restored.run(DEPLOYMENT, lambda: None)
        latest = self.published()
        self.assertEqual((latest.generation, latest.radio_profile_sha256), (3, digest))
