"""Comprueba la vigencia del registro frente al recibo de una restauración."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from deploy.server import backup_restore as backup
from server.api import admin
from server.api.equipment_recovery_checkpoint import ATTESTATION_DOMAIN


def canonical_json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')


def point():
    return ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()


def verify_attestation(_mode, **request):
    try:
        return admin._read_equipment_registry_proof(BytesIO(backup._json(request)))
    except ValueError:
        raise backup.BackupError(backup.EQUIPMENT_ERROR) from None


class EquipmentRegistryProofTests(unittest.TestCase):
    now = 1760000000
    snapshot_id = 'a' * 64
    deployment_id = 'f0' * 6
    operation_id = '1' * 32
    epoch = '2' * 32

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.control = root / 'control'
        self.pins = root / 'pins'
        self.control.mkdir(mode=0o700)
        self.pins.mkdir(mode=0o700)
        self.key = Ed25519PrivateKey.generate()
        self.authority = point()
        self.roots = [self.deployment_id, '102030405066']
        self.node = dict(node_id=7, device_uid='102030405060', public_key=point(), boot_id=18, first_generation=1)
        self.pin = self.pins / (self.deployment_id + '.pub')
        backup._write(self.pin, self.key.public_key().public_bytes_raw())
        self.settings = dict(CONTROL_DIR=self.control, BOOTSTRAP_STATE=self.control, EQUIPMENT_REGISTRY_PINS=self.pins,
                             NATIVE_UPDATE_STATE=root / 'native-update', COMPOSE_UPDATE_STATE=root / 'compose-update')
        self.enterContext(patch.multiple(backup, **self.settings))
        self.enterContext(patch.object(backup.time, 'time', return_value=self.now))

    def record_restore(self, mode, operation_id, *, committed=True):
        installation = 'compose-installation.json' if mode == 'compose' else 'installation.json'
        backup._write(self.control / installation, b'{}')
        pending = dict(state='equipment_pending', snapshot_id=self.snapshot_id, mode=mode)
        if committed:
            pending['data_restored'] = True
            checks = dict.fromkeys(backup.RUNTIME_CHECKS, True)
            receipt = backup._verified_receipt(self.snapshot_id, checks, backup.EQUIPMENT_SUSPENDED)
            backup._record_restored_operation(self.control, operation_id, receipt)
        backup._write(self.control / backup.EQUIPMENT_RECOVERY, backup._json(pending))
        return dict(deployment_id=self.deployment_id, operation_id=operation_id, snapshot_id=self.snapshot_id,
                    mode=mode)

    def signed_proof(self, challenge, *, generation=2, nodes=None, pending=False, **checkpoint_fields):
        checkpoint = canonical_json(dict(version=1, deployment_id=self.deployment_id, epoch=self.epoch,
                                         generation=generation, authority_public_key=self.authority,
                                         predecessor_roots=self.roots, nodes=[self.node] if nodes is None else list(nodes))
                                    | checkpoint_fields)
        attestation = canonical_json(dict(version=1, challenge=challenge['challenge'],
                                          deployment_id=self.deployment_id, operation_id=challenge['operation_id'],
                                          snapshot_id=self.snapshot_id, epoch=self.epoch, generation=generation,
                                          checkpoint_sha256=hashlib.sha256(checkpoint).hexdigest(),
                                          issued_at=self.now, expires_at=self.now + 60, pending=pending))
        signature = self.key.sign(ATTESTATION_DOMAIN + attestation)
        return {name: base64.b64encode(value).decode('ascii') for name, value in
                (('checkpoint', checkpoint), ('attestation', attestation), ('signature', signature))}

    def establish_gateway(self, mode, gateway='d0' * 6, api_fingerprint='4' * 64):
        receipt = backup._equipment_confirmation(mode, self.snapshot_id, self.deployment_id,
                                                 gateway, api_fingerprint, '5' * 64)
        directory = backup._private_dir(self.control / 'equipment-receipts', create=True)
        backup._write(directory / (self.snapshot_id + '.json'), backup._json(receipt))
        backup._write(directory / 'current.json', backup._json({'snapshot_id': self.snapshot_id}))
        (self.control / backup.EQUIPMENT_RECOVERY).unlink(missing_ok=True)
        return receipt

    def status(self, scope):
        return backup.equipment_status(**{field: scope[field] for field in ('operation_id', 'snapshot_id', 'mode')})

    def activation_reply(self, scope, proof, gateway='d0' * 6):
        raw = base64.b64decode(proof['checkpoint'])
        checkpoint = json.loads(raw)
        roots = checkpoint['predecessor_roots']
        return dict(state='activated', deployment_id=self.deployment_id, operation_id=scope['operation_id'],
                    snapshot_id=self.snapshot_id, gateway_uid=gateway, anchor_operation='6' * 32,
                    epoch=checkpoint['epoch'], generation=checkpoint['generation'], node_count=len(checkpoint['nodes']),
                    checkpoint_sha256=hashlib.sha256(raw).hexdigest(), previous_gateway_uid=roots[-1],
                    radio_generation=len(roots), radio_profile_sha256=checkpoint.get('radio_profile_sha256'),
                    gateway_uid_is_new=gateway not in roots)

    def test_current_attestation_rejects_historical_checkpoint_and_keeps_equipment_suspended(self):
        scope = self.record_restore('native', self.operation_id)
        challenge = backup.equipment_registry_challenge(**scope)
        previous = self.signed_proof(challenge, generation=1, nodes=[self.node])
        current = self.signed_proof(challenge)
        current_digest = hashlib.sha256(base64.b64decode(current['checkpoint'])).hexdigest()
        before = (self.control / backup.EQUIPMENT_RECOVERY).read_bytes()
        with patch.object(backup, '_verify_registry_attestation', side_effect=verify_attestation):
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.verify_equipment_registry(current | {'checkpoint': previous['checkpoint']}, **scope)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.verify_equipment_registry(self.signed_proof(challenge, pending=True), **scope)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                invalid = self.signed_proof(challenge, nodes=[self.node | {'first_generation': len(self.roots)}])
                backup.verify_equipment_registry(invalid, **scope)
            result = backup.verify_equipment_registry(current, **scope)
        self.assertEqual(result, scope | dict(registry_state='verified', epoch=self.epoch, generation=2,
                                              checkpoint_sha256=current_digest, expires_at=self.now + 60))
        self.assertEqual((self.control / backup.EQUIPMENT_RECOVERY).read_bytes(), before)
        self.assertEqual(backup.equipment_status(operation_id=scope['operation_id'], snapshot_id=scope['snapshot_id'],
                                                mode=scope['mode'])['equipment_state'], backup.EQUIPMENT_SUSPENDED)

    def test_proof_for_previous_operation_cannot_be_used_with_same_snapshot(self):
        previous = self.record_restore('compose', self.operation_id)
        old_proof = self.signed_proof(backup.equipment_registry_challenge(**previous), generation=1)
        current = self.record_restore('compose', '3' * 32)
        with patch.object(backup, '_verify_registry_attestation', side_effect=verify_attestation):
            with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
                backup.verify_equipment_registry(old_proof, **previous)
            challenge = backup.equipment_registry_challenge(**current)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.verify_equipment_registry(old_proof, **current)
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                old_attestation = self.signed_proof(challenge | {'operation_id': previous['operation_id']})
                backup.verify_equipment_registry(old_attestation, **current)
            self.assertEqual(backup.verify_equipment_registry(self.signed_proof(challenge), **current)['generation'], 2)

    def test_challenge_requires_committed_restore_and_independent_pin(self):
        scope = self.record_restore('native', self.operation_id, committed=False)
        with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
            backup.equipment_registry_challenge(**scope)
        self.record_restore('native', self.operation_id)
        self.pin.unlink()
        with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
            backup.equipment_registry_challenge(**scope)

    def test_activation_requires_matching_snapshot_and_current_gateway_in_both_modes(self):
        for mode, operation in (('native', self.operation_id), ('compose', '3' * 32)):
            with self.subTest(mode=mode):
                if mode == 'compose':
                    (self.control / 'installation.json').unlink()
                raw = f'archive-{mode}'.encode()
                self.snapshot_id = hashlib.sha256(raw).hexdigest()
                scope = self.record_restore(mode, operation)
                proof = self.signed_proof(backup.equipment_registry_challenge(**scope))
                stage = self.control / 'archive'
                args = dict(trusted_fingerprint='a' * 64, expected_host='server.example', **scope)
                with patch.object(backup, '_signed_manifest') as inspect:
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.activate_equipment_registry(stage, proof, **args)
                    inspect.assert_not_called()
                gateway = 'd0' * 6
                self.establish_gateway(mode, gateway)
                proof = self.signed_proof(backup.equipment_registry_challenge(**scope))
                activation = self.activation_reply(scope, proof, gateway)
                with (patch.object(backup, '_signed_manifest', return_value=({'mode': mode}, raw + b'other')) as inspect,
                      patch.object(backup, '_archived_equipment_authority', return_value=('7' * 64, '8' * 120)) as extract,
                      patch.object(backup, '_run_registry_activation', return_value=activation) as native,
                      patch.object(backup, '_compose', return_value=['compose']),
                      patch.object(backup, '_compose_job', return_value=activation) as compose):
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.activate_equipment_registry(stage, proof, **args)
                    extract.assert_not_called()
                    native.assert_not_called()
                    compose.assert_not_called()
                    inspect.return_value = ({'mode': mode}, raw)
                    self.assertEqual(backup.activate_equipment_registry(stage, proof, **args), activation)
                    worker = native.call_args.args[1] if mode == 'native' else compose.call_args.kwargs['options']
                    self.assertEqual(worker['gateway_uid'], gateway)
                    self.assertEqual(verify_attestation(mode, **worker['verification'])['checkpoint_sha256'],
                                     activation['checkpoint_sha256'])
                    self.assertEqual((worker['archived_seed'], worker['archived_scoped_key']), ('7' * 64, '8' * 120))
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.activate_equipment_registry(stage, proof, **args)
                recorded = (self.control / backup.EQUIPMENT_REGISTRY_PROOF).read_text()
                self.assertNotIn('7' * 64, recorded)
                self.assertNotIn('8' * 120, recorded)
                self.assertEqual(self.status(scope)['registry_state'], 'activated')
                self.assertIsNone(self.status(scope)['registry_radio']['radio_profile_sha256'])
                self.assertNotIn('registry_state', backup.equipment_status())

    def test_scoped_activation_survives_new_challenges_and_requires_the_same_gateway_receipt(self):
        raw = b'archive-native'
        self.snapshot_id = hashlib.sha256(raw).hexdigest()
        scope = self.record_restore('native', self.operation_id)
        self.establish_gateway('native')
        challenge = backup.equipment_registry_challenge(**scope)
        proof = self.signed_proof(challenge, generation=9, radio_profile_sha256='e1' * 32)
        result = self.activation_reply(scope, proof)
        radio = {key: result[key] for key in ('anchor_operation', 'previous_gateway_uid', 'radio_generation',
                                             'radio_profile_sha256', 'gateway_uid_is_new')}
        kwargs = dict(trusted_fingerprint='a' * 64, expected_host='server.example', **scope)
        with (patch.object(backup, '_signed_manifest', return_value=({'mode': 'native'}, raw)),
              patch.object(backup, '_archived_equipment_authority', return_value=('7' * 64, None)),
              patch.object(backup, '_run_registry_activation', return_value=result) as worker,
              patch.object(backup, '_verify_registry_attestation', side_effect=verify_attestation)):
            for alteration in (dict(checkpoint_sha256='a' * 64), dict(previous_gateway_uid='f0' * 6),
                               dict(radio_generation=result['generation']), dict(radio_profile_sha256=None),
                               dict(gateway_uid_is_new=False), dict(generation=result['radio_generation'])):
                with self.subTest(alteration=alteration):
                    worker.return_value = result | alteration
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.activate_equipment_registry(self.control, proof, **kwargs)
            self.assertNotIn('registry_state', self.status(scope))
            worker.return_value = result
            backup.activate_equipment_registry(self.control, proof, **kwargs)
            self.assertEqual(self.status(scope)['registry_state'], 'activated')
            self.assertEqual(self.status(scope)['registry_radio'], radio)
            same = self.signed_proof(backup.equipment_registry_challenge(**scope), generation=9,
                                     radio_profile_sha256=radio['radio_profile_sha256'])
            self.assertEqual(backup.activate_equipment_registry(self.control, same, **kwargs), result)
            refreshed = self.signed_proof(backup.equipment_registry_challenge(**scope), generation=9,
                                          radio_profile_sha256='e2' * 32)
            self.assertEqual(self.status(scope)['registry_state'], 'activated')
            backup.verify_equipment_registry(refreshed, **scope)
            self.assertEqual(self.status(scope)['registry_state'], 'activated')
            self.assertEqual(self.status(scope)['registry_radio'], radio)

        durable = self.control / backup.EQUIPMENT_REGISTRY_ACTIVATIONS / (self.operation_id + '.json')
        self.assertNotIn('7' * 64, durable.read_text())
        with patch.object(backup.time, 'time', return_value=self.now + backup.EQUIPMENT_REGISTRY_CHALLENGE_TTL + 1):
            self.assertEqual(self.status(scope)['registry_state'], 'activated')
        self.establish_gateway('native', api_fingerprint='9' * 64)
        self.assertNotIn('registry_state', self.status(scope))
        later = self.record_restore('native', '3' * 32)
        self.establish_gateway('native')
        self.assertNotIn('registry_state', self.status(later))
        with self.assertRaisesRegex(backup.BackupError, 'server_backup_operation_conflict'):
            self.status(scope)
        self.assertTrue(durable.is_file())

    def test_committed_activation_survives_a_cut_before_the_challenge_file_is_replaced(self):
        raw = b'archive-native'
        self.snapshot_id = hashlib.sha256(raw).hexdigest()
        scope = self.record_restore('native', self.operation_id)
        self.establish_gateway('native')
        proof = self.signed_proof(backup.equipment_registry_challenge(**scope))
        result = self.activation_reply(scope, proof)
        kwargs = dict(trusted_fingerprint='a' * 64, expected_host='server.example', **scope)
        write = backup._write

        def interrupted(path, content):
            if path.name == backup.EQUIPMENT_REGISTRY_PROOF:
                raise OSError('fixture_interruption')
            return write(path, content)

        with (patch.object(backup, '_signed_manifest', return_value=({'mode': 'native'}, raw)),
              patch.object(backup, '_archived_equipment_authority', return_value=('7' * 64, None)),
              patch.object(backup, '_run_registry_activation', return_value=result) as worker):
            with patch.object(backup, '_write', side_effect=interrupted):
                with self.assertRaisesRegex(OSError, 'fixture_interruption'):
                    backup.activate_equipment_registry(self.control, proof, **kwargs)
            self.assertEqual(self.status(scope)['registry_state'], 'activated')
            with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                backup.activate_equipment_registry(self.control, proof, **kwargs)
            with patch.object(backup, '_verify_registry_attestation') as verify:
                with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                    backup.verify_equipment_registry(proof, **scope)
                verify.assert_not_called()
            worker.assert_called_once()

    def test_archive_reads_only_requested_deployment_authority(self):
        stage = self.control / 'archive'
        prefix = backup.FILE_DIR + backup.MODE_CONFIG['native'][1] + '/'
        state = stage / prefix
        state.mkdir(mode=0o700, parents=True)
        seed, wrapped = b'\x11' * 32, b'\x22' * 60
        backup._write(state / 'node-replacement.key', seed)
        registry = state / 'identities.sqlite'
        with sqlite3.connect(registry) as conn:
            conn.execute('CREATE TABLE node_replacement_scoped_keys(deployment_id TEXT, wrapped_scalar BLOB)')
            conn.executemany('INSERT INTO node_replacement_scoped_keys VALUES (?,?)',
                             ((self.deployment_id, wrapped), ('f1' * 6, b'x' * 60)))
        registry.chmod(0o600)
        files = {prefix + path.name: dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                         size=path.stat().st_size, owner='modulinkr-api', group='modulinkr-api', mode=0o600)
                 for path in state.iterdir()}
        manifest = dict(mode='native', files=files)
        self.assertEqual(backup._archived_equipment_authority(stage, manifest, self.deployment_id),
                         (seed.hex(), wrapped.hex()))
        self.assertEqual(backup._archived_equipment_authority(stage, manifest, 'f2' * 6), (seed.hex(), None))
        backup._write(state / 'node-replacement.key', b'\xff' * 32)
        with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
            backup._archived_equipment_authority(stage, manifest, self.deployment_id)

    def test_export_requires_live_equipment_and_uses_existing_api_worker(self):
        options = dict(deployment_id=self.deployment_id, epoch=self.epoch, generation=2)
        for mode, operation in (('native', self.operation_id), ('compose', '3' * 32)):
            with self.subTest(mode=mode):
                if mode == 'compose':
                    (self.control / 'installation.json').unlink()
                self.record_restore(mode, operation)
                encoded = canonical_json(dict(version=1, **options))
                expected = {'checkpoint': base64.b64encode(encoded).decode('ascii')}
                with (patch.object(backup, '_run_registry_command', return_value=encoded) as command,
                      patch.object(backup, '_compose', return_value=['compose']),
                      patch.object(backup, '_compose_job', return_value=expected) as compose):
                    with self.assertRaisesRegex(backup.BackupError, backup.EQUIPMENT_ERROR):
                        backup.export_equipment_registry(mode=mode, **options)
                    command.assert_not_called()
                    compose.assert_not_called()
                    (self.control / backup.EQUIPMENT_RECOVERY).unlink()
                    self.assertEqual(backup.export_equipment_registry(mode=mode, **options), expected)
                    if mode == 'compose':
                        compose.assert_called_once_with(['compose'], 'export-equipment-registry', options=options,
                                                        timeout=75)
                    else:
                        command.assert_called_once_with(mode, 'export-equipment-registry', options)

    def test_only_one_parallel_verification_and_consumption_survives_reload(self):
        scope = self.record_restore('native', self.operation_id)
        proof = self.signed_proof(backup.equipment_registry_challenge(**scope))
        entered = Event()
        release = Event()

        def verify_while_holding_lock(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(5))
            return verify_attestation(*args, **kwargs)

        with patch.object(backup, '_verify_registry_attestation', side_effect=verify_while_holding_lock) as verify:
            with ThreadPoolExecutor(max_workers=1) as executor:
                request = executor.submit(backup.verify_equipment_registry, proof, **scope)
                try:
                    self.assertTrue(entered.wait(5))
                    with self.assertRaisesRegex(backup.BackupError, 'server_backup_busy'):
                        backup.verify_equipment_registry(proof, **scope)
                finally:
                    release.set()
                self.assertEqual(request.result(timeout=5)['registry_state'], 'verified')
            self.assertEqual(verify.call_count, 1)

        specification = importlib.util.spec_from_file_location('backup_restore_after_restart', backup.__file__)
        restarted = importlib.util.module_from_spec(specification)
        with patch.dict(sys.modules, {specification.name: restarted}):
            specification.loader.exec_module(restarted)
        with patch.multiple(restarted, **self.settings), patch.object(restarted, '_verify_registry_attestation') as verify:
            with self.assertRaisesRegex(restarted.BackupError, restarted.EQUIPMENT_ERROR):
                restarted.verify_equipment_registry(proof, **scope)
            verify.assert_not_called()


if __name__ == '__main__':
    unittest.main()
