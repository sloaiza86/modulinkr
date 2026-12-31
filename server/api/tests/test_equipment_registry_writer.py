"""Comprueba la publicación del Servidor y la configuración efectiva de OpenSSH."""

import base64
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api import equipment_registry_writer as writer
from shared.backup.equipment_registry_command import (COMMIT_COMMAND, RADIO_SESSIONS_COMMAND, REQUEST_INVALID,
                                                     RESERVE_COMMAND, handle_request)
from shared.backup.equipment_registry_custody import EquipmentRegistryCustody, EquipmentRegistryCustodyError


class EquipmentRegistryWriterTests(unittest.TestCase):
    deployment = '102030405060'
    folder = "/Copias de O'Connor"
    port = 23456

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / 'protected writers'
        self.profile = self.root / self.deployment
        self.root.mkdir(mode=0o700)
        self.profile.mkdir(mode=0o700)
        self.put('writer.json', json.dumps(dict(host='Storage.Example', port=self.port, path=self.folder + '/',
                                                username='registry-writer')).encode('ascii'))
        key = Ed25519PrivateKey.generate()
        self.put('identity', key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                               serialization.NoEncryption()))
        self.public = Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.OpenSSH,
                                                                             serialization.PublicFormat.OpenSSH)
        self.put('known_hosts', f'[storage.example]:{self.port} '.encode('ascii') + self.public + b'\n')
        self.scope = dict(deployment_id=self.deployment, epoch='a' * 32, operation_id='b' * 32, expected_generation=0)

    def put(self, name, data):
        path = self.profile / name
        path.touch(mode=0o600)
        path.write_bytes(data)
        return path

    def load(self):
        return writer.load_equipment_registry_writer(self.root, self.deployment)

    def test_absence_disables_and_present_configuration_fails_closed(self):
        self.assertIsNone(writer.load_equipment_registry_writer(None, self.deployment))
        self.assertIsNone(writer.load_equipment_registry_writer(self.root / 'absent', self.deployment))
        self.assertIsNone(writer.load_equipment_registry_writer(self.root, '102030405061'))
        self.assertIsNotNone(self.load())
        self.put('known_hosts', f'[another.example]:{self.port} '.encode('ascii') + self.public + b'\n')
        with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.CONFIG_INVALID):
            self.load()
        self.put('known_hosts', f'[storage.example]:{self.port} '.encode('ascii') + self.public + b'\n')
        identity = self.profile / 'identity'
        identity.chmod(0o644)
        with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.CONFIG_INVALID):
            self.load()
        identity.unlink()
        with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.CONFIG_INVALID):
            self.load()
        identity.symlink_to(self.profile / 'known_hosts')
        with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.CONFIG_INVALID):
            self.load()

    def test_scoped_reserve_and_commit_interoperate_with_the_real_custody_command(self):
        client = self.load()
        now = 1800000000
        custody = EquipmentRegistryCustody.initialize(self.root / 'custody', Ed25519PrivateKey.generate(),
                                                       clock=lambda: now)
        authority = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()
        checkpoint = json.dumps(dict(version=1, deployment_id=self.deployment, epoch=self.scope['epoch'], generation=1,
            authority_public_key=authority, predecessor_roots=[self.deployment], nodes=[]),
                                sort_keys=True, separators=(',', ':')).encode('ascii')

        def exchange(arguments, document):
            self.assertEqual(arguments[-2], 'storage.example')
            self.assertEqual(document['destination_path'], self.folder)
            self.assertNotIn(self.folder, arguments)
            self.assertIn(arguments[-1], (RESERVE_COMMAND, COMMIT_COMMAND))
            reply = handle_request(custody, BytesIO(json.dumps(document).encode('ascii')), role='writer',
                                   original_command=arguments[-1], destination_path=self.folder,
                                   deployment_id=self.deployment)
            return json.dumps(reply).encode('ascii')

        with patch.object(writer, '_exchange', side_effect=exchange):
            self.assertEqual(client.reserve(**self.scope), dict(generation=1, committed=False))
            self.assertEqual(client.commit(checkpoint, **self.scope), 1)
            self.assertEqual(client.reserve(**self.scope), dict(generation=1, committed=True))
            self.assertEqual(client.commit(checkpoint, **self.scope), 1)
        proof = custody.attest(deployment_id=self.deployment, operation_id='e' * 32, snapshot_id='c' * 64,
                               challenge=b'd' * 32, expires_at=now + 30)
        self.assertEqual(base64.b64decode(proof['checkpoint']), checkpoint)

    def test_wrong_scope_or_digest_cannot_report_success(self):
        client = self.load()
        with patch.object(writer, '_exchange') as exchange:
            for wrong_scope in (dict(deployment_id='102030405061'), dict(expected_generation=False)):
                with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.SCOPE_INVALID):
                    client.reserve(**(self.scope | wrong_scope))
            exchange.assert_not_called()
            receipt = self.scope | dict(destination_path=self.folder, generation=1)
            for changed in (dict(operation_id='e' * 32), dict(generation=2), dict(destination_path='/other'),
                            dict(expected_generation=False)):
                exchange.return_value = json.dumps(receipt | dict(committed=False) | changed).encode('ascii')
                with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.REPLY_INVALID):
                    client.reserve(**self.scope)
            exchange.return_value = json.dumps(receipt | dict(checkpoint_sha256='0' * 64)).encode('ascii')
            with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.REPLY_INVALID):
                client.commit(b'checkpoint', **self.scope)

    def test_radio_sessions_use_scoped_writer_command_and_preserve_exact_retries(self):
        client = self.load()
        custody = EquipmentRegistryCustody.initialize(self.root / 'custody', Ed25519PrivateKey.generate())
        scope = dict(deployment_id=self.deployment, device_uid='102030405061', installation_id='a' * 32,
                     request_id='b' * 32, mode='normal', minimum_boot=8)

        def dispatch(document, role):
            return handle_request(custody, BytesIO(json.dumps(document).encode('ascii')), role=role,
                                  original_command=RADIO_SESSIONS_COMMAND, destination_path=self.folder,
                                  deployment_id=self.deployment)

        request = scope | dict(destination_path=self.folder, known_local_floor=500)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, REQUEST_INVALID):
            dispatch(request, 'reader')
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, REQUEST_INVALID):
            dispatch(request | dict(destination_path='/other'), 'writer')
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, REQUEST_INVALID):
            dispatch(request | dict(deployment_id='102030405062'), 'writer')

        def exchange(arguments, document):
            self.assertEqual(arguments[-2:], ['storage.example', RADIO_SESSIONS_COMMAND])
            reply = dispatch(document, 'writer')
            self.assertEqual(reply['minimum_boot'], document['minimum_boot'])
            self.assertEqual(reply['mode'], document['mode'])
            self.assertNotIn('known_local_floor', reply)
            return json.dumps(reply).encode('ascii')

        with patch.object(writer, '_exchange', side_effect=exchange):
            first = client.reserve_radio_sessions(**scope, known_local_floor=500)
            self.assertEqual((first['first_boot'], first['last_boot'], first['floor_known']), (501, 756, True))
            self.assertEqual(client.reserve_radio_sessions(**scope, known_local_floor=756), first)
            recovered = client.reserve_radio_sessions(**(scope | dict(mode='restore', installation_id='c' * 32,
                                                                       request_id='d' * 32)))
        self.assertEqual((recovered['first_boot'], recovered['last_boot'], recovered['floor_known']), (757, 1012, True))

    def test_radio_session_scope_and_boot_limits_fail_closed(self):
        client = self.load()
        scope = dict(deployment_id=self.deployment, device_uid='102030405061', installation_id='a' * 32,
                     request_id='b' * 32, mode='normal', minimum_boot=8)
        with patch.object(writer, '_exchange') as exchange:
            for change in (dict(mode='continue'), dict(known_local_floor=True), dict(mode='restore', known_local_floor=90),
                           dict(deployment_id='102030405062'), dict(minimum_boot=False)):
                with self.subTest(change=change), self.assertRaisesRegex(writer.EquipmentRegistryWriterError,
                                                                         writer.SCOPE_INVALID):
                    client.reserve_radio_sessions(**(scope | change))
            exchange.assert_not_called()
            grant = dict(destination_path=self.folder, first_boot=9, last_boot=264, floor_known=True)
            for change in (dict(device_uid='102030405062'), dict(installation_id='c' * 32), dict(request_id='d' * 32),
                           dict(mode='restore'), dict(minimum_boot=9), dict(floor_known=False), dict(first_boot=8),
                           dict(last_boot=265), dict(known_local_floor=0)):
                exchange.return_value = json.dumps(scope | grant | change).encode('ascii')
                with self.subTest(change=change), self.assertRaisesRegex(writer.EquipmentRegistryWriterError,
                                                                         writer.REPLY_INVALID):
                    client.reserve_radio_sessions(**scope)
            maximum = 0xFFFFFFFF
            terminal = scope | dict(minimum_boot=maximum - 1)
            exchange.return_value = json.dumps(terminal | grant | dict(first_boot=maximum,
                                                                      last_boot=maximum)).encode('ascii')
            self.assertEqual(client.reserve_radio_sessions(**terminal)['last_boot'], maximum)

    @unittest.skipUnless(Path(writer._SSH).is_file(), 'OpenSSH no está instalado')
    def test_openssh_accepts_effective_pin_identity_and_disabled_fallback(self):
        client = self.load()
        args = client._ssh_args
        effective = subprocess.run([args[0], '-G', *args[1:]], check=True, capture_output=True, text=True, timeout=5)
        options = dict(line.split(' ', 1) for line in effective.stdout.splitlines())
        self.assertEqual(options['hostname'], 'storage.example')
        self.assertEqual(options['port'], str(self.port))
        self.assertEqual(options['user'], 'registry-writer')
        self.assertEqual(options['identityfile'], str(self.profile / 'identity'))
        self.assertEqual(options['userknownhostsfile'], str(self.profile / 'known_hosts'))
        self.assertEqual(options['globalknownhostsfile'], '/dev/null')
        self.assertEqual(options['identityagent'], 'none')
        for name in ('batchmode', 'identitiesonly', 'stricthostkeychecking', 'clearallforwardings'):
            self.assertIn(options[name], ('true', 'yes'))
        for name in ('passwordauthentication', 'kbdinteractiveauthentication', 'forwardagent', 'forwardx11',
                     'updatehostkeys'):
            self.assertIn(options[name], ('false', 'no'))

    def test_subprocess_uses_stdin_and_bounds_output_and_time(self):
        self.assertEqual(writer._exchange([sys.executable, '-c', 'import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())'],
                                          {'fixture': 'payload'}), b'{"fixture":"payload"}\n')
        with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.REPLY_INVALID):
            writer._exchange([sys.executable, '-c', 'print("x" * 9000)'], {})
        with patch.object(writer, '_TIMEOUT', 0.1):
            with self.assertRaisesRegex(writer.EquipmentRegistryWriterError, writer.UNAVAILABLE):
                writer._exchange([sys.executable, '-c', 'import time; time.sleep(10)'], {})


if __name__ == '__main__':
    unittest.main()
