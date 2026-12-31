"""Comprueba la lectura SSH con la huella y el destino del archivo importado."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr, redirect_stdout, suppress
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backup_destinations import AUTHENTICATION, INVALID, TRUST, UNAVAILABLE, BackupDestinationError, validate_destination
from backup_registry_ssh import (COMMAND, COMMIT_COMMAND, RESERVE_COMMAND, SftpRegistryWriter, _proof,
                                 create_sftp_registry_reader, create_sftp_registry_writer)
from server.api.equipment_recovery_checkpoint import verify_equipment_recovery_checkpoint
from server_backup_transport import REGISTRY_PROOF_LIMIT
from shared.backup.equipment_registry_command import (COMMIT_COMMAND as CUSTODY_COMMIT, READ_COMMAND,
                                                     RESERVE_COMMAND as CUSTODY_RESERVE, handle_request,
                                                     main as custody_main)
from shared.backup.equipment_registry_custody import EquipmentRegistryCustody, EquipmentRegistryCustodyError

try:
    import paramiko
except ImportError:
    paramiko = None


CHALLENGE = dict(deployment_id='102030405060', operation_id='b' * 32, snapshot_id='c' * 64, mode='compose',
                 challenge='d' * 64, expires_at=1800000030)
PATH = "/Copias de O'Connor"


def key_text():
    return Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                                       serialization.NoEncryption()).decode('ascii')


def proof_fixture(changes=None):
    checkpoint = b'fixture checkpoint'
    names = ('deployment_id', 'operation_id', 'snapshot_id', 'challenge', 'expires_at')
    fields = {name: CHALLENGE[name] for name in names} | dict(version=1, epoch='a' * 32, generation=2,
        checkpoint_sha256=sha256(checkpoint).hexdigest(), issued_at=1800000000, pending=False)
    attestation = json.dumps(fields | (changes or {}), separators=(',', ':'), sort_keys=True).encode('ascii')
    return {name: base64.b64encode(value).decode('ascii') for name, value in
            (('checkpoint', checkpoint), ('attestation', attestation), ('signature', b'x' * 64))}


class RegistryResponseTests(unittest.TestCase):
    def test_strict_proof_scope_and_encoding(self):
        valid = proof_fixture()
        self.assertEqual(_proof(json.dumps(valid).encode('ascii'), CHALLENGE), valid)
        for changes in (dict(deployment_id='a' * 12), dict(operation_id='a' * 32), dict(snapshot_id='a' * 64),
                        dict(challenge='a' * 64), dict(checkpoint_sha256='a' * 64), dict(pending=True),
                        dict(expires_at=CHALLENGE['expires_at'] + 1), dict(generation=True)):
            with self.subTest(changes=changes), self.assertRaisesRegex(BackupDestinationError, TRUST):
                _proof(json.dumps(proof_fixture(changes)).encode('ascii'), CHALLENGE)
        bad = (b'{}', b'\xff', json.dumps(valid | dict(signature='abcd')).encode('ascii'),
               b'{"signature":"abcd",' + json.dumps(valid).encode('ascii')[1:])
        for raw in bad:
            with self.assertRaisesRegex(BackupDestinationError, TRUST):
                _proof(raw, CHALLENGE)

    def test_forced_cli_checks_role_original_command_and_checkpoint_encoding(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        key = Ed25519PrivateKey.generate()
        key_path = root / 'signing-key'
        key_path.touch(mode=0o600)
        key_path.write_bytes(key.private_bytes_raw())
        EquipmentRegistryCustody.initialize(root / 'protected', key)
        scope = dict(destination_path=PATH, deployment_id=CHALLENGE['deployment_id'], epoch='a' * 32,
                     expected_generation=0, operation_id='e' * 32)
        arguments = ['--state', str(root / 'protected'), '--signing-key', str(key_path), '--destination-path', PATH,
                     '--deployment-id', scope['deployment_id']]

        def call(command, request, *options):
            stdin = SimpleNamespace(buffer=BytesIO(json.dumps(request).encode('ascii')))
            stdout = StringIO()
            with patch.dict('os.environ', {'SSH_ORIGINAL_COMMAND': command}), patch('sys.stdin', stdin), \
                    redirect_stdout(stdout), redirect_stderr(StringIO()):
                result = custody_main([*arguments, *options])
            return result, stdout.getvalue()

        for command, options in ((RESERVE_COMMAND, ()), (COMMAND, ('--role', 'writer')),
                                 (RESERVE_COMMAND, ('--role', 'writer', 'commit'))):
            self.assertEqual(call(command, scope, *options), (1, ''))
        result, response = call(RESERVE_COMMAND, scope, '--role', 'writer')
        self.assertEqual((result, json.loads(response)), (0, scope | dict(generation=1, committed=False)))
        for changes in (dict(checkpoint='YQ==\n'), dict(checkpoint='YR=='),
                        dict(checkpoint='YQ==', destination_path='/other')):
            self.assertEqual(call(COMMIT_COMMAND, scope | changes, '--role', 'writer'), (1, ''))
        result, response = call(RESERVE_COMMAND, scope, '--role', 'writer')
        self.assertEqual((result, json.loads(response)), (0, scope | dict(generation=1, committed=False)))


@unittest.skipUnless(paramiko is not None, 'Paramiko no está instalado')
class SftpRegistryReaderTests(unittest.TestCase):
    def setUp(self):
        self.host_key = paramiko.Ed25519Key.from_private_key(StringIO(key_text()))
        self.reader_key = key_text()
        self.public = paramiko.Ed25519Key.from_private_key(StringIO(self.reader_key)).asbytes()
        self.writer_key = key_text()
        self.writer_public = paramiko.Ed25519Key.from_private_key(StringIO(self.writer_key)).asbytes()
        fingerprint = base64.b64encode(sha256(self.host_key.asbytes()).digest()).decode('ascii').rstrip('=')
        self.destination = validate_destination(dict(kind='sftp', host='Storage.Example', port=23456, path=PATH + '/',
            username='archive-writer', credential='fixture archive password', host_fingerprint='SHA256:' + fingerprint))
        self.destination.pop('credential')
        self.events = []

    @contextmanager
    def peer(self, payload, *, role='reader', host_key=None, auth_key=None, status=0, stalled=False):
        test = self
        ready = Event()
        stop = Event()
        key = (self.public if role == 'reader' else self.writer_public) if auth_key is None else auth_key
        original_command = []

        class Peer(paramiko.ServerInterface):
            def get_allowed_auths(self, username):
                return 'publickey'

            def check_auth_publickey(self, username, public):
                test.events.append(('auth', username, public.asbytes()))
                if username == 'registry-' + role and public.asbytes() == key:
                    return paramiko.AUTH_SUCCESSFUL
                return paramiko.AUTH_FAILED

            def check_auth_password(self, username, password):
                test.events.append(('password', username))
                return paramiko.AUTH_FAILED

            def check_channel_request(self, kind, chanid):
                return paramiko.OPEN_SUCCEEDED if kind == 'session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

            def check_channel_exec_request(self, channel, command):
                test.events.append(('exec', command))
                original_command.append(command.decode('ascii'))
                ready.set()
                return original_command[-1] in (READ_COMMAND, CUSTODY_RESERVE, CUSTODY_COMMIT)

        def serve(server_socket):
            with paramiko.Transport(server_socket) as transport:
                transport.add_server_key(host_key or self.host_key)
                try:
                    transport.start_server(server=Peer())
                    channel = transport.accept(4)
                    if channel is None:
                        return
                    with channel:
                        channel.settimeout(4)
                        if not ready.wait(4):
                            return
                        with channel.makefile('rb') as request:
                            raw = request.read(8193)
                            self.events.append(('request', json.loads(raw)))
                        if stalled:
                            stop.wait(4)
                            return
                        if callable(payload):
                            try:
                                reply = json.dumps(payload(raw, role, original_command[-1])).encode('ascii')
                            except EquipmentRegistryCustodyError:
                                channel.send_exit_status(1)
                            else:
                                channel.sendall(reply)
                                channel.send_exit_status(status)
                        else:
                            channel.sendall(payload)
                            channel.send_exit_status(status)
                        channel.shutdown_write()
                except EOFError:
                    return
                stop.wait(2)

        original = paramiko.SSHClient.connect

        def connect(client, host, port, **kwargs):
            self.events.append(('endpoint', host, port))
            self.assertFalse(kwargs['allow_agent'])
            self.assertFalse(kwargs['look_for_keys'])
            self.assertNotIn('password', kwargs)
            self.assertNotIn('key_filename', kwargs)
            return original(client, host, port, sock=client_socket, **kwargs)

        left, right = socket.socketpair()
        with left as client_socket, right as server_socket, ThreadPoolExecutor(max_workers=1) as executor:
            worker = executor.submit(serve, server_socket)
            try:
                with patch.object(paramiko.SSHClient, 'connect', new=connect):
                    yield
            finally:
                stop.set()
                with suppress(OSError):
                    client_socket.shutdown(socket.SHUT_RDWR)
                worker.result(timeout=6)

    def reader(self):
        return create_sftp_registry_reader(self.destination, username='registry-reader', private_key=self.reader_key)

    def custody_fixture(self):
        directory = Path(self.enterContext(TemporaryDirectory())) / 'protected'
        now = CHALLENGE['expires_at'] - 30
        custody = EquipmentRegistryCustody.initialize(directory, Ed25519PrivateKey.generate(), clock=lambda: now)
        scope = dict(deployment_id=CHALLENGE['deployment_id'], epoch='a' * 32, operation_id='e' * 32,
                     expected_generation=0)
        authority = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()
        checkpoint = json.dumps(dict(version=1, deployment_id=scope['deployment_id'], epoch=scope['epoch'],
            generation=1, authority_public_key=authority, predecessor_roots=[scope['deployment_id']], nodes=[]),
                                sort_keys=True, separators=(',', ':')).encode('ascii')

        def proof_for(raw, role, command):
            return handle_request(custody, BytesIO(raw), role=role, original_command=command, destination_path=PATH,
                                  deployment_id=scope['deployment_id'])

        return custody, scope, checkpoint, proof_for

    def test_real_ssh_uses_pinned_destination_and_explicit_read_only_key(self):
        self.assertEqual(COMMAND, READ_COMMAND)
        custody, scope, checkpoint, handler = self.custody_fixture()
        custody.reserve(**scope)
        custody.commit(checkpoint, **scope)
        with self.peer(handler):
            proof = self.reader()(CHALLENGE)
        verified = verify_equipment_recovery_checkpoint(
            **{name: base64.b64decode(value, validate=True) for name, value in proof.items()},
            pinned_public_key=custody.public_key, deployment_id=scope['deployment_id'], operation_id=CHALLENGE['operation_id'],
            snapshot_id=CHALLENGE['snapshot_id'], challenge=bytes.fromhex(CHALLENGE['challenge']),
            now=CHALLENGE['expires_at'] - 30)
        self.assertEqual((verified.generation, verified.checkpoint), (1, checkpoint))
        self.assertEqual(self.events, [('endpoint', 'storage.example', 23456), ('auth', 'registry-reader', self.public),
                                       ('exec', COMMAND.encode('ascii')),
                                       ('request', CHALLENGE | dict(destination_path=PATH))])
        self.destination['path'] = '/Otra carpeta'
        with self.peer(handler), self.assertRaisesRegex(BackupDestinationError, TRUST):
            self.reader()(CHALLENGE)

    def test_real_ssh_publishes_reserved_generation_with_writer_key_and_scoped_receipts(self):
        self.assertEqual((RESERVE_COMMAND, COMMIT_COMMAND), (CUSTODY_RESERVE, CUSTODY_COMMIT))
        _, scope, checkpoint, handler = self.custody_fixture()
        writer = create_sftp_registry_writer(self.destination, username='registry-writer', private_key=self.writer_key)
        with self.peer(handler, role='writer'):
            self.assertEqual(writer.reserve(**scope), {'generation': 1, 'committed': False})
        with self.peer(handler), self.assertRaisesRegex(BackupDestinationError, TRUST):
            self.reader()(CHALLENGE)
        with self.peer(handler, role='writer'):
            self.assertEqual(writer.commit(checkpoint, **scope), 1)
        self.assertEqual(self.events[-4:], [
            ('endpoint', 'storage.example', 23456), ('auth', 'registry-writer', self.writer_public),
            ('exec', COMMIT_COMMAND.encode('ascii')),
            ('request', scope | dict(destination_path=PATH, checkpoint=base64.b64encode(checkpoint).decode('ascii'))),
        ])
        with self.peer(handler, role='writer'):
            self.assertEqual(writer.reserve(**scope), {'generation': 1, 'committed': True})
        with self.peer(handler, role='writer'):
            self.assertEqual(writer.commit(checkpoint, **scope), 1)
        with self.peer(handler):
            self.assertEqual(base64.b64decode(self.reader()(CHALLENGE)['checkpoint']), checkpoint)

    def test_real_ssh_reader_role_cannot_reserve_or_commit_even_with_valid_reader_key(self):
        custody, scope, checkpoint, handler = self.custody_fixture()
        writer = create_sftp_registry_writer(self.destination, username='registry-reader', private_key=self.reader_key)
        with self.peer(handler), self.assertRaisesRegex(BackupDestinationError, TRUST):
            writer.reserve(**scope)
        custody.reserve(**scope)
        with self.peer(handler), self.assertRaisesRegex(BackupDestinationError, TRUST):
            writer.commit(checkpoint, **scope)
        with self.peer(handler), self.assertRaisesRegex(BackupDestinationError, TRUST):
            self.reader()(CHALLENGE)

    def test_writer_rejects_receipts_for_a_different_mutation_or_checkpoint(self):
        _, scope, checkpoint, _ = self.custody_fixture()

        def reply(command, fields, limit):
            request = fields | dict(destination_path=PATH)
            receipt = scope | dict(destination_path=PATH, generation=1)
            if command == RESERVE_COMMAND:
                receipt.update(operation_id='f' * 32, committed=False)
            else:
                receipt['checkpoint_sha256'] = 'f' * 64
            return json.dumps(receipt).encode('ascii'), request

        writer = SftpRegistryWriter(reply)
        with self.assertRaisesRegex(BackupDestinationError, TRUST):
            writer.reserve(**scope)
        with self.assertRaisesRegex(BackupDestinationError, TRUST):
            writer.commit(checkpoint, **scope)

    def test_real_ssh_rejects_another_host_before_sending_credentials(self):
        different_host = paramiko.Ed25519Key.from_private_key(StringIO(key_text()))
        with self.peer(b'{}', host_key=different_host), self.assertRaisesRegex(BackupDestinationError, TRUST):
            self.reader()(CHALLENGE)
        self.assertEqual(self.events, [('endpoint', 'storage.example', 23456)])

    def test_auth_failure_and_bad_challenge_never_issue_the_command(self):
        with self.peer(b'{}', auth_key=b'other reader key'), self.assertRaisesRegex(BackupDestinationError, AUTHENTICATION):
            self.reader()(CHALLENGE)
        self.assertEqual(self.events, [('endpoint', 'storage.example', 23456), ('auth', 'registry-reader', self.public)])
        with patch.object(paramiko.SSHClient, 'connect') as connect:
            with self.assertRaisesRegex(BackupDestinationError, INVALID):
                self.reader()(CHALLENGE | dict(destination_path='/unrelated'))
            for kind in ('ftps', 'smb'):
                with self.assertRaisesRegex(BackupDestinationError, INVALID):
                    create_sftp_registry_reader(self.destination | dict(kind=kind), username='registry-reader',
                                                private_key=self.reader_key)
            connect.assert_not_called()

    def test_no_proof_from_nonzero_status_oversized_output_or_stalled_command(self):
        encoded = json.dumps(proof_fixture()).encode('ascii')
        for payload, status in ((encoded, 1), (b'0' * (REGISTRY_PROOF_LIMIT + 1), 0)):
            with self.peer(payload, status=status), self.assertRaisesRegex(BackupDestinationError, TRUST):
                self.reader()(CHALLENGE)
        with self.peer(b'', stalled=True), patch('backup_registry_ssh.REQUEST_TIMEOUT', 0.2):
            with self.assertRaisesRegex(BackupDestinationError, f'{UNAVAILABLE}|{TRUST}'):
                self.reader()(CHALLENGE)


if __name__ == '__main__':
    unittest.main()
